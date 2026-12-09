//! Intel XeSS Frame Generation (`libxess_fg.dll`) swapchain backend.
//!
//! Opt-in via `LARP_FRAME_GENERATOR=xefg` (or `LARP_FG_BACKEND=xefg`).
//! Wraps the host DXGI swapchain via `xefgSwapChainD3D12InitFromSwapChainDesc`,
//! binds the active Intel XeLL context ([`crate::reflex::xell_context`]) for
//! latency reduction/pacing, and tags depth + motion vectors + camera constants
//! from [`crate::dlssfg::for_streamline`] before every `IDXGISwapChain::Present`.

use std::ffi::c_void;
use std::sync::atomic::{AtomicBool, AtomicU32, AtomicU64, Ordering::Relaxed};
use std::sync::{Mutex, OnceLock};

use windows::Win32::Foundation::HWND;
use windows::Win32::Graphics::Direct3D12::{
    D3D12_RESOURCE_STATE_COMMON, D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE,
    D3D12_RESOURCE_STATE_PIXEL_SHADER_RESOURCE, ID3D12CommandQueue, ID3D12Device, ID3D12Resource,
};
use windows::Win32::Graphics::Dxgi::{DXGI_SWAP_CHAIN_DESC1, IDXGIFactory2, IDXGISwapChain3};
use windows::core::{GUID, Interface};

/// `xefg_swapchain_result_t` success code.
const XEFG_SUCCESS: i32 = 0;

/// `xefg_swapchain_init_flags_t`.
const INIT_FLAG_INVERTED_DEPTH: u32 = 1 << 0;
const INIT_FLAG_JITTERED_MV: u32 = 1 << 4;

/// `xefg_swapchain_resource_type_t`.
const RES_HUDLESS_COLOR: u32 = 0;
const RES_DEPTH: u32 = 1;
const RES_MOTION_VECTOR: u32 = 2;

/// `xefg_swapchain_resource_validity_t`.
const RV_UNTIL_NEXT_PRESENT: u32 = 0;

/// `xefg_swapchain_ui_mode_t`.
const UI_MODE_AUTO: u32 = 0;

/// `xefg_swapchain_ui_composition_state_t`.
const UI_COMP_DISABLED: u32 = 0;
const UI_COMP_ENABLED: u32 = 1;

const INPUT_STATE: u32 =
    (D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE.0 | D3D12_RESOURCE_STATE_PIXEL_SHADER_RESOURCE.0) as u32;

#[repr(C)]
#[derive(Clone, Copy, Default)]
struct Xefg2d {
    x: u32,
    y: u32,
}

#[repr(C)]
#[derive(Clone, Copy, Default)]
struct XefgProperties {
    required_descriptor_count: u32,
    temp_buffer_heap_size: u64,
    temp_texture_heap_size: u64,
    constant_buffer_size: u64,
    max_supported_interpolations: u32,
}

#[repr(C)]
struct XefgD3d12InitParams {
    application_swap_chain: *mut c_void,
    init_flags: u32,
    max_interpolated_frames: u32,
    creation_node_mask: u32,
    visible_node_mask: u32,
    temp_buffer_heap: *mut c_void,
    buffer_heap_offset: u64,
    temp_texture_heap: *mut c_void,
    texture_heap_offset: u64,
    pipeline_library: *mut c_void,
    ui_mode: u32,
}

#[repr(C)]
struct XefgD3d12ResourceData {
    res_type: u32,
    validity: u32,
    resource_base: Xefg2d,
    resource_size: Xefg2d,
    resource: *mut c_void,
    incoming_state: u32,
}

#[repr(C)]
struct XefgFrameConstants {
    view_matrix: [f32; 16],
    projection_matrix: [f32; 16],
    jitter_offset_x: f32,
    jitter_offset_y: f32,
    motion_vector_scale_x: f32,
    motion_vector_scale_y: f32,
    reset_history: u32,
    frame_render_time: f32,
}

#[repr(C)]
#[derive(Default)]
struct XefgPresentStatus {
    frames_presented: u32,
    frame_gen_result: i32,
    is_frame_gen_enabled: u32,
}

struct XefgApi {
    create_context: unsafe extern "C" fn(*mut c_void, *mut *mut c_void) -> i32,
    get_properties: unsafe extern "C" fn(*mut c_void, *mut XefgProperties) -> i32,
    set_latency_reduction: Option<unsafe extern "C" fn(*mut c_void, *mut c_void) -> i32>,
    init_from_desc: unsafe extern "C" fn(
        *mut c_void,
        *mut c_void,
        *const DXGI_SWAP_CHAIN_DESC1,
        *const c_void,
        *mut c_void,
        *mut c_void,
        *const XefgD3d12InitParams,
    ) -> i32,
    get_swap_chain_ptr: unsafe extern "C" fn(*mut c_void, *const GUID, *mut *mut c_void) -> i32,
    tag_constants: unsafe extern "C" fn(*mut c_void, u32, *const XefgFrameConstants) -> i32,
    tag_resource: unsafe extern "C" fn(*mut c_void, *mut c_void, u32, *const XefgD3d12ResourceData) -> i32,
    set_enabled: unsafe extern "C" fn(*mut c_void, u32) -> i32,
    set_present_id: unsafe extern "C" fn(*mut c_void, u32) -> i32,
    get_last_present_status: unsafe extern "C" fn(*mut c_void, *mut XefgPresentStatus) -> i32,
    set_num_interpolated: Option<unsafe extern "C" fn(*mut c_void, u32) -> i32>,
    set_ui_comp_state: Option<unsafe extern "C" fn(*mut c_void, u32) -> i32>,
}

struct XefgState {
    context: usize,
    max_interpolated: u32,
    current_interpolated: u32,
    enabled: bool,
    ui_comp_enabled: bool,
    previous_sizes: Option<[[u32; 2]; 3]>,
    kept: Vec<Box<dyn std::any::Any + Send>>,
    last_present: Option<std::time::Instant>,
    logged_first_tag: bool,
    logged_first_gen: bool,
    logged_hudless: bool,
    frame_counter: u32,
}

static API: OnceLock<Result<XefgApi, String>> = OnceLock::new();
static STATE: Mutex<Option<XefgState>> = Mutex::new(None);
static LIVE: AtomicBool = AtomicBool::new(false);
static SHOWN_PER_FRAME: AtomicU32 = AtomicU32::new(1);
static ERRORS_LOGGED: AtomicU64 = AtomicU64::new(0);

/// Returns true when the user requested Intel XeFG via `LARP_FRAME_GENERATOR=xefg`
/// or `LARP_FG_BACKEND=xefg`.
pub fn wanted() -> bool {
    static WANTED: OnceLock<bool> = OnceLock::new();
    *WANTED.get_or_init(|| {
        let is_xefg = |var: &str| {
            std::env::var(var)
                .ok()
                .is_some_and(|v| v.trim().eq_ignore_ascii_case("xefg"))
        };
        is_xefg("LARP_FRAME_GENERATOR") || is_xefg("LARP_FG_BACKEND")
    })
}

/// True once the XeFG proxy swap chain is active.
pub(crate) fn live() -> bool {
    LIVE.load(Relaxed)
}

/// Number of frames shown per title present (for the FPS overlay).
pub fn shown_per_frame() -> u32 {
    SHOWN_PER_FRAME.load(Relaxed).max(1)
}

fn load_api() -> Result<XefgApi, String> {
    use windows_sys::Win32::System::LibraryLoader::{GetProcAddress, LoadLibraryW};

    let mut candidates: Vec<String> = Vec::new();
    if let Ok(p) = std::env::var("LARP_XEFG_PATH") {
        let p = p.trim();
        if !p.is_empty() {
            if p.to_ascii_lowercase().ends_with(".dll") {
                candidates.push(p.to_owned());
            } else {
                candidates.push(format!(r"{}\libxess_fg.dll", p.trim_end_matches(['\\', '/'])));
            }
        }
    }
    if let Ok(p) = std::env::var("LARP_XESS_PATH") {
        let p = p.trim();
        if !p.is_empty() {
            candidates.push(format!(r"{}\libxess_fg.dll", p.trim_end_matches(['\\', '/'])));
        }
    }
    if let Ok(exe) = std::env::current_exe()
        && let Some(dir) = exe.parent()
    {
        candidates.push(dir.join("xess").join("libxess_fg.dll").to_string_lossy().into_owned());
        candidates.push(dir.join("libxess_fg.dll").to_string_lossy().into_owned());
    }
    candidates.push("libxess_fg.dll".to_owned());

    let mut module = std::ptr::null_mut();
    let mut loaded_from = String::new();
    for path in &candidates {
        let wide: Vec<u16> = path.encode_utf16().chain(std::iter::once(0)).collect();
        // SAFETY: NUL-terminated path passed to LoadLibraryW.
        let m = unsafe { LoadLibraryW(wide.as_ptr()) };
        if !m.is_null() {
            module = m;
            loaded_from = path.clone();
            break;
        }
    }
    if module.is_null() {
        return Err("libxess_fg.dll not found (run linux/setup.sh or set LARP_XESS_PATH)".into());
    }

    // SAFETY: loaded module and NUL-terminated C symbol names from `xefg_swapchain.h` / `xefg_swapchain_d3d12.h`.
    unsafe {
        let req = |sym: &std::ffi::CStr| {
            GetProcAddress(module, sym.as_ptr().cast())
                .ok_or_else(|| format!("libxess_fg.dll missing {}", sym.to_string_lossy()))
        };
        let opt = |sym: &std::ffi::CStr| GetProcAddress(module, sym.as_ptr().cast());

        let api = XefgApi {
            create_context: std::mem::transmute(req(c"xefgSwapChainD3D12CreateContext")?),
            get_properties: std::mem::transmute(req(c"xefgSwapChainGetProperties")?),
            set_latency_reduction: opt(c"xefgSwapChainSetLatencyReduction").map(|p| std::mem::transmute(p)),
            init_from_desc: std::mem::transmute(req(c"xefgSwapChainD3D12InitFromSwapChainDesc")?),
            get_swap_chain_ptr: std::mem::transmute(req(c"xefgSwapChainD3D12GetSwapChainPtr")?),
            tag_constants: std::mem::transmute(req(c"xefgSwapChainTagFrameConstants")?),
            tag_resource: std::mem::transmute(req(c"xefgSwapChainD3D12TagFrameResource")?),
            set_enabled: std::mem::transmute(req(c"xefgSwapChainSetEnabled")?),
            set_present_id: std::mem::transmute(req(c"xefgSwapChainSetPresentId")?),
            get_last_present_status: std::mem::transmute(req(c"xefgSwapChainGetLastPresentStatus")?),
            set_num_interpolated: opt(c"xefgSwapChainSetNumInterpolatedFrames").map(|p| std::mem::transmute(p)),
            set_ui_comp_state: opt(c"xefgSwapChainSetUiCompositionState").map(|p| std::mem::transmute(p)),
        };
        tracing::info!(path = %loaded_from, "XeFG: loaded Intel XeSS Frame Generation library");
        if unlock_mfg_enabled() {
            unlock_mfg(module);
        }
        Ok(api)
    }
}

/// Creates a XeFG-wrapped DXGI swap chain when `wanted()` is true.
/// Returns `None` on failure so `host.rs` falls back cleanly to the normal swap chain.
pub(crate) fn create_swap_chain(
    device: &ID3D12Device,
    queue: &ID3D12CommandQueue,
    factory: &IDXGIFactory2,
    hwnd: HWND,
    desc: &DXGI_SWAP_CHAIN_DESC1,
) -> Option<IDXGISwapChain3> {
    if !wanted() {
        return None;
    }
    let api = match API.get_or_init(load_api) {
        Ok(api) => api,
        Err(why) => {
            tracing::warn!("XeFG: unavailable ({why}); falling back to standard swap chain");
            return None;
        }
    };

    let mut context: *mut c_void = std::ptr::null_mut();
    // SAFETY: live ID3D12Device and valid out-pointer.
    let res = unsafe { (api.create_context)(device.as_raw(), &mut context) };
    if res != XEFG_SUCCESS || context.is_null() {
        tracing::warn!(res, "XeFG: xefgSwapChainD3D12CreateContext failed; falling back");
        return None;
    }

    let mut props = XefgProperties::default();
    // SAFETY: live XeFG context and valid out-struct.
    let prop_res = unsafe { (api.get_properties)(context, &mut props) };
    let max_supported = if prop_res == XEFG_SUCCESS && props.max_supported_interpolations > 0 {
        props.max_supported_interpolations
    } else {
        1
    };

    if let (Some(set_ll), Some(xell_ctx)) = (api.set_latency_reduction, crate::reflex::xell_context()) {
        // SAFETY: live XeFG context and live XeLL context.
        let ll_res = unsafe { set_ll(context, xell_ctx) };
        tracing::info!(ll_res, "XeFG: bound Intel XeLL latency reduction context");
    }

    let init_params = XefgD3d12InitParams {
        application_swap_chain: std::ptr::null_mut(),
        init_flags: INIT_FLAG_INVERTED_DEPTH | INIT_FLAG_JITTERED_MV,
        max_interpolated_frames: max_supported,
        creation_node_mask: 0,
        visible_node_mask: 0,
        temp_buffer_heap: std::ptr::null_mut(),
        buffer_heap_offset: 0,
        temp_texture_heap: std::ptr::null_mut(),
        texture_heap_offset: 0,
        pipeline_library: std::ptr::null_mut(),
        ui_mode: UI_MODE_AUTO,
    };

    // SAFETY: live XeFG context, HWND, swap chain desc, command queue, DXGI factory, and init params.
    let init_res = unsafe {
        (api.init_from_desc)(
            context,
            hwnd.0,
            desc,
            std::ptr::null(),
            queue.as_raw(),
            factory.as_raw(),
            &init_params,
        )
    };
    if init_res != XEFG_SUCCESS {
        tracing::warn!(init_res, "XeFG: xefgSwapChainD3D12InitFromSwapChainDesc failed; falling back");
        return None;
    }

    if let Some(set_ui) = api.set_ui_comp_state {
        // SAFETY: live initialized XeFG context.
        let _ = unsafe { set_ui(context, UI_COMP_DISABLED) };
    }

    let mut sc_raw: *mut c_void = std::ptr::null_mut();
    // SAFETY: live initialized XeFG context requesting IDXGISwapChain3 interface.
    let ptr_res = unsafe { (api.get_swap_chain_ptr)(context, &IDXGISwapChain3::IID, &mut sc_raw) };
    if ptr_res != XEFG_SUCCESS || sc_raw.is_null() {
        tracing::warn!(ptr_res, "XeFG: xefgSwapChainD3D12GetSwapChainPtr failed; falling back");
        return None;
    }
    // SAFETY: `xefgSwapChainD3D12GetSwapChainPtr` returns an owned AddRef'd COM pointer matching `IDXGISwapChain3`.
    let swap_chain = unsafe { IDXGISwapChain3::from_raw(sc_raw) };

    let mut guard = STATE.lock().unwrap_or_else(|e| e.into_inner());
    *guard = Some(XefgState {
        context: context as usize,
        max_interpolated: max_supported,
        current_interpolated: max_supported,
        enabled: false,
        ui_comp_enabled: false,
        previous_sizes: None,
        kept: Vec::new(),
        last_present: None,
        logged_first_tag: false,
        logged_first_gen: false,
        logged_hudless: false,
        frame_counter: 0,
    });
    LIVE.store(true, Relaxed);
    tracing::info!(
        max_interpolated = max_supported,
        max_multiplier = max_supported + 1,
        "XeFG: proxy swap chain initialized"
    );
    Some(swap_chain)
}

/// Tags frame constants + depth/motion vectors (+ optional HUD-less color)
/// and updates XeFG enabled state before Present.
pub(crate) fn before_present(
    frame: u64,
    size: [u32; 2],
    hudless: Option<(&ID3D12Resource, [u32; 2])>,
) {
    if !live() {
        return;
    }
    let Some(Ok(api)) = API.get() else { return };
    let mut guard = STATE.lock().unwrap_or_else(|e| e.into_inner());
    let Some(st) = guard.as_mut() else { return };

    let wanted_each = crate::dlssfg::asked_count();
    let inputs = crate::dlssfg::for_streamline(wanted_each != 0);
    let previous_sizes = st.previous_sizes.take();
    let sizes = inputs.as_ref().map(|f| [f.render, f.vectors_size, size]);

    st.frame_counter = st.frame_counter.wrapping_add(1).max(1);
    let present_id = if frame != 0 { frame as u32 } else { st.frame_counter };

    let now = std::time::Instant::now();
    let frame_ms = st
        .last_present
        .replace(now)
        .map_or(16.667, |prev| (now.duration_since(prev).as_secs_f32() * 1000.0).clamp(1.0, 200.0));

    let ctx = st.context as *mut c_void;
    let mut tagged = false;
    let mut hudless_tagged = false;

    if let Some(f) = inputs {
        let sl_const = f.constants(previous_sizes != sizes);
        let identity = [
            1.0, 0.0, 0.0, 0.0, //
            0.0, 1.0, 0.0, 0.0, //
            0.0, 0.0, 1.0, 0.0, //
            0.0, 0.0, 0.0, 1.0,
        ];
        let mut proj = [0.0f32; 16];
        for r in 0..4 {
            for c in 0..4 {
                proj[r * 4 + c] = sl_const.camera_view_to_clip[r][c];
            }
        }
        // XeFG without USE_NDC_VELOCITY expects pixel-space motion vector scales
        // (raw `f.vectors_scale`, NOT divided by `vectors_size` as Streamline does).
        let mv_scale = |v: f32| if v == 0.0 { 1.0 } else { v };
        let constants = XefgFrameConstants {
            view_matrix: identity,
            projection_matrix: proj,
            jitter_offset_x: sl_const.jitter_offset[0],
            jitter_offset_y: sl_const.jitter_offset[1],
            motion_vector_scale_x: mv_scale(f.vectors_scale[0]),
            motion_vector_scale_y: mv_scale(f.vectors_scale[1]),
            reset_history: u32::from(sl_const.reset != 0),
            frame_render_time: frame_ms,
        };
        let depth_res = XefgD3d12ResourceData {
            res_type: RES_DEPTH,
            validity: RV_UNTIL_NEXT_PRESENT,
            resource_base: Xefg2d { x: 0, y: 0 },
            resource_size: Xefg2d { x: f.render[0], y: f.render[1] },
            resource: f.depth.as_raw(),
            incoming_state: INPUT_STATE,
        };
        let mv_res = XefgD3d12ResourceData {
            res_type: RES_MOTION_VECTOR,
            validity: RV_UNTIL_NEXT_PRESENT,
            resource_base: Xefg2d { x: 0, y: 0 },
            resource_size: Xefg2d { x: f.vectors_size[0], y: f.vectors_size[1] },
            resource: f.vectors.as_raw(),
            incoming_state: INPUT_STATE,
        };

        // SAFETY: live XeFG context, valid frame constants and live D3D12 textures in INPUT_STATE.
        unsafe {
            let c_res = (api.tag_constants)(ctx, present_id, &constants);
            let d_res = (api.tag_resource)(ctx, std::ptr::null_mut(), present_id, &depth_res);
            let m_res = (api.tag_resource)(ctx, std::ptr::null_mut(), present_id, &mv_res);
            if c_res == XEFG_SUCCESS && d_res == XEFG_SUCCESS && m_res == XEFG_SUCCESS {
                tagged = true;
                if let Some((hudless_tex, h_size)) = hudless {
                    let h_res_data = XefgD3d12ResourceData {
                        res_type: RES_HUDLESS_COLOR,
                        validity: RV_UNTIL_NEXT_PRESENT,
                        resource_base: Xefg2d { x: 0, y: 0 },
                        resource_size: Xefg2d { x: h_size[0], y: h_size[1] },
                        resource: hudless_tex.as_raw(),
                        incoming_state: D3D12_RESOURCE_STATE_COMMON.0 as u32,
                    };
                    if (api.tag_resource)(ctx, std::ptr::null_mut(), present_id, &h_res_data) == XEFG_SUCCESS {
                        hudless_tagged = true;
                        if !st.logged_hudless {
                            st.logged_hudless = true;
                            tracing::info!(hudless = ?h_size, "XeFG: HUD-less UI composition active");
                        }
                    }
                }
                if !st.logged_first_tag {
                    st.logged_first_tag = true;
                    tracing::info!(
                        render = ?f.render,
                        motion_vectors = ?f.vectors_size,
                        mv_scale = ?[constants.motion_vector_scale_x, constants.motion_vector_scale_y],
                        back_buffer = ?size,
                        "XeFG: frame inputs accepted"
                    );
                }
            } else if ERRORS_LOGGED.fetch_add(1, Relaxed) < 5 {
                tracing::warn!(c_res, d_res, m_res, "XeFG: tagging frame inputs failed");
            }
        }

        st.kept.push(f.keep);
        if st.kept.len() > 4 {
            st.kept.remove(0);
        }
    }

    if let Some(set_ui) = api.set_ui_comp_state
        && hudless_tagged != st.ui_comp_enabled
    {
        let desired = if hudless_tagged { UI_COMP_ENABLED } else { UI_COMP_DISABLED };
        // SAFETY: live XeFG context.
        if unsafe { set_ui(ctx, desired) } == XEFG_SUCCESS {
            st.ui_comp_enabled = hudless_tagged;
        }
    }

    let want_on = tagged && wanted_each != 0;
    if want_on {
        let clamped = wanted_each.clamp(1, st.max_interpolated);
        if clamped != st.current_interpolated
            && let Some(set_num) = api.set_num_interpolated
        {
            // SAFETY: live XeFG context and clamped count in 1..=max_interpolated.
            if unsafe { set_num(ctx, clamped) } == XEFG_SUCCESS {
                st.current_interpolated = clamped;
            }
        }
    }
    if want_on != st.enabled {
        // SAFETY: live XeFG context.
        let en_res = unsafe { (api.set_enabled)(ctx, u32::from(want_on)) };
        if en_res == XEFG_SUCCESS {
            st.enabled = want_on;
        }
    }
    // SAFETY: live XeFG context.
    let _ = unsafe { (api.set_present_id)(ctx, present_id) };
    if tagged && st.enabled {
        st.previous_sizes = sizes;
    }
}

/// Reads last present status after `IDXGISwapChain::Present` for overlay FPS accounting.
pub(crate) fn after_present() {
    if !live() {
        return;
    }
    let Some(Ok(api)) = API.get() else { return };
    let mut guard = STATE.lock().unwrap_or_else(|e| e.into_inner());
    let Some(st) = guard.as_mut() else { return };

    let mut status = XefgPresentStatus::default();
    // SAFETY: live XeFG context and valid out-struct.
    if unsafe { (api.get_last_present_status)(st.context as *mut c_void, &mut status) } == XEFG_SUCCESS {
        let shown = if status.is_frame_gen_enabled != 0 && status.frames_presented > 1 {
            status.frames_presented
        } else {
            1
        };
        SHOWN_PER_FRAME.store(shown, Relaxed);
        if shown > 1 && !st.logged_first_gen {
            st.logged_first_gen = true;
            tracing::info!(
                frames_presented = status.frames_presented,
                "XeFG: frame generation active"
            );
        }
    }
}

/// Disables XeFG before swap chain resize.
pub(crate) fn resizing() {
    if !live() {
        return;
    }
    let Some(Ok(api)) = API.get() else { return };
    let mut guard = STATE.lock().unwrap_or_else(|e| e.into_inner());
    let Some(st) = guard.as_mut() else { return };
    if st.enabled {
        // SAFETY: live XeFG context.
        let _ = unsafe { (api.set_enabled)(st.context as *mut c_void, 0) };
        st.enabled = false;
    }
    st.previous_sizes = None;
    SHOWN_PER_FRAME.store(1, Relaxed);
}

/// `LARP_XEFG_UNLOCK_MFG`: unlock 3x/4x Multi-Frame Generation (and double-buffered
/// output ring) in Intel `libxess_fg.dll` (XeSS SDK 3.x: `1.3.1.68` / `1.3.1.78` /
/// `1.3.4.95`) on non-Intel GPUs using strict byte-verified in-memory patches
/// (keeping the stock 2x model so no proprietary shader blobs are needed).
/// On by default when XeFG is selected; set `=0` / `off` / `false` for stock 2x.
fn unlock_mfg_enabled() -> bool {
    match std::env::var("LARP_XEFG_UNLOCK_MFG").ok().as_deref().map(str::trim) {
        Some("0") | Some("off") | Some("false") => false,
        _ => true,
    }
}

/// Unlocks 3x/4x (`max_interpolated = 3`) in a loaded `libxess_fg.dll` image.
/// All 5 sites are verified for unique pattern match and committed execute-read
/// image ownership before a single byte is written; unrecognized DLL versions
/// are left completely untouched (stock 2x).
fn unlock_mfg(module: *mut c_void) {
    use windows_sys::Win32::System::Diagnostics::Debug::FlushInstructionCache;
    use windows_sys::Win32::System::Memory::{
        MEM_COMMIT, MEM_IMAGE, MEMORY_BASIC_INFORMATION, PAGE_EXECUTE_READ, PAGE_EXECUTE_READWRITE, VirtualProtect,
        VirtualQuery,
    };
    use windows_sys::Win32::System::Threading::GetCurrentProcess;

    const MAX_GEN: u8 = 3; // 4x (3 interpolated frames; works with stock libxell.dll)
    const IMAGE_SCN_MEM_EXECUTE: u32 = 0x2000_0000;

    let base = module as *const u8;
    // SAFETY: `module` is a live HMODULE returned by `LoadLibraryW` whose PE64 headers live at `base`.
    let exec_sections = unsafe {
        let dos_magic = std::ptr::read_unaligned(base as *const u16);
        if dos_magic != 0x5A4D {
            return;
        }
        let e_lfanew = std::ptr::read_unaligned(base.add(0x3C) as *const i32);
        if !(0x40..=0x1000).contains(&e_lfanew) {
            return;
        }
        let nt = base.add(e_lfanew as usize);
        let pe_sig = std::ptr::read_unaligned(nt as *const u32);
        let machine = std::ptr::read_unaligned(nt.add(4) as *const u16);
        let num_sections = std::ptr::read_unaligned(nt.add(6) as *const u16) as usize;
        let opt_size = std::ptr::read_unaligned(nt.add(20) as *const u16) as usize;
        let opt = nt.add(24);
        let opt_magic = std::ptr::read_unaligned(opt as *const u16);
        let size_of_image = std::ptr::read_unaligned(opt.add(56) as *const u32) as usize;
        if pe_sig != 0x0000_4550
            || machine != 0x8664
            || opt_magic != 0x020B
            || num_sections == 0
            || num_sections > 96
            || size_of_image < 0x10000
        {
            return;
        }
        let sec_table = opt.add(opt_size);
        let mut secs = Vec::new();
        for i in 0..num_sections {
            let s = sec_table.add(i * 40);
            let vsize = std::ptr::read_unaligned(s.add(8) as *const u32) as usize;
            let vaddr = std::ptr::read_unaligned(s.add(12) as *const u32) as usize;
            let chars = std::ptr::read_unaligned(s.add(36) as *const u32);
            if vaddr >= size_of_image || vsize > size_of_image - vaddr {
                return;
            }
            if (chars & IMAGE_SCN_MEM_EXECUTE) != 0 && vsize > 0 {
                secs.push((vaddr, vsize));
            }
        }
        secs
    };

    if exec_sections.is_empty() {
        return;
    }

    let find_unique = |pat: &[u8]| -> Option<usize> {
        let mut hit = None;
        for &(vaddr, vsize) in &exec_sections {
            if vsize < pat.len() {
                continue;
            }
            // SAFETY: executable section bounds were validated against `size_of_image` of the live module.
            let slice = unsafe { std::slice::from_raw_parts(base.add(vaddr), vsize) };
            let mut pos = 0;
            while pos + pat.len() <= slice.len() {
                if let Some(rel) = slice[pos..].windows(pat.len()).position(|w| w == pat) {
                    if hit.is_some() {
                        return None; // not unique
                    }
                    hit = Some(vaddr + pos + rel);
                    pos += rel + 1;
                } else {
                    break;
                }
            }
        }
        hit
    };

    // Family detection via `fg_keep_2x_model` witness.
    const KEEP2X_FG78: &[u8] = &[
        0x80, 0x79, 0x4D, 0x00, 0x74, 0x09, 0x80, 0x79, 0x64, 0x00, 0x74, 0x03, 0xB0, 0x01, 0xC3, 0x32, 0xC0, 0xC3,
    ];
    const KEEP2X_FG95: &[u8] = &[
        0x80, 0x79, 0x6E, 0x00, 0x74, 0x0C, 0x80, 0xB9, 0x84, 0x00, 0x00, 0x00, 0x00, 0x74, 0x03, 0xB0, 0x01, 0xC3,
        0x32, 0xC0, 0xC3,
    ];
    const OVERRIDE_FG78: &[u8] = &[
        0xC7, 0x87, 0x6C, 0x01, 0x00, 0x00, 0x01, 0x00, 0x00, 0x00, 0xC6, 0x87, 0x68, 0x01, 0x00, 0x00, 0x01,
    ];
    const OVERRIDE_FG95: &[u8] = &[
        0xC7, 0x87, 0x8C, 0x01, 0x00, 0x00, 0x01, 0x00, 0x00, 0x00, 0xC6, 0x87, 0x88, 0x01, 0x00, 0x00, 0x01,
    ];
    const CEILING_PAT: &[u8] = &[0x48, 0x8B, 0xF9, 0xBB, 0x03, 0x00, 0x00, 0x00, 0xE8];
    const REPORTED_MAX_PAT: &[u8] = &[0xB8, 0x01, 0x00, 0x00, 0x00, 0x89, 0x47, 0x20, 0x33, 0xC0];
    const LIVE_NO_REINIT_PAT: &[u8] = &[0x83, 0xF8, 0x01, 0x74, 0x0F, 0x83, 0xFA, 0x01, 0x74, 0x0A];

    let (family, keep2x_rva, keep2x_after, override_pat) = if let Some(rva) = find_unique(KEEP2X_FG78) {
        ("fg78/68", rva, [0xEB_u8, 0x06], OVERRIDE_FG78)
    } else if let Some(rva) = find_unique(KEEP2X_FG95) {
        ("fg95", rva, [0xEB_u8, 0x09], OVERRIDE_FG95)
    } else {
        tracing::info!("XeFG: unrecognized libxess_fg.dll layout; keeping stock 2x limit");
        return;
    };

    let (Some(override_rva), Some(ceiling_rva), Some(reported_rva), Some(live_rva)) = (
        find_unique(override_pat),
        find_unique(CEILING_PAT),
        find_unique(REPORTED_MAX_PAT),
        find_unique(LIVE_NO_REINIT_PAT),
    ) else {
        tracing::info!(family, "XeFG: partial pattern match in libxess_fg.dll; keeping stock 2x limit");
        return;
    };

    struct Patch {
        name: &'static str,
        rva: usize,
        after: &'static [u8],
    }

    let keep2x_bytes: &[u8] = if family == "fg95" { &[0xEB, 0x09] } else { &[0xEB, 0x06] };
    let _ = keep2x_after;
    let patches = [
        Patch { name: "fg_override_clamp", rva: override_rva + 6, after: &[MAX_GEN] },
        Patch { name: "fg_default_ceiling", rva: ceiling_rva + 4, after: &[MAX_GEN] },
        Patch { name: "fg_reported_maximum", rva: reported_rva + 1, after: &[MAX_GEN] },
        Patch { name: "fg_keep_2x_model", rva: keep2x_rva + 4, after: keep2x_bytes },
        Patch {
            name: "fg_live_count_no_reinit",
            rva: live_rva,
            after: &[0x83, 0xF8, 0x00, 0x74, 0x0F, 0x83, 0xFA, 0x00, 0x74, 0x0A],
        },
    ];

    let check_owned = |rva: usize, len: usize| -> bool {
        let mut info: MEMORY_BASIC_INFORMATION = unsafe { std::mem::zeroed() };
        // SAFETY: `base.add(rva)` lies within the live module image.
        let got = unsafe { VirtualQuery(base.add(rva).cast(), &mut info, std::mem::size_of_val(&info)) };
        if got != std::mem::size_of_val(&info) {
            return false;
        }
        let addr = base as usize + rva;
        let region_end = info.BaseAddress as usize + info.RegionSize;
        info.AllocationBase == module
            && info.State == MEM_COMMIT
            && info.Type == MEM_IMAGE
            && info.Protect == PAGE_EXECUTE_READ
            && addr + len <= region_end
    };

    for p in &patches {
        if !check_owned(p.rva, p.after.len()) {
            tracing::warn!(site = p.name, "XeFG: page ownership check failed; keeping stock 2x limit");
            return;
        }
    }

    let apply = |rva: usize, after: &[u8]| -> bool {
        let dst = (base as *mut u8).wrapping_add(rva);
        let mut prior = 0u32;
        // SAFETY: page ownership and PAGE_EXECUTE_READ were verified above; restores protection and flushes I-cache.
        unsafe {
            if VirtualProtect(dst.cast(), after.len(), PAGE_EXECUTE_READWRITE, &mut prior) == 0 {
                return false;
            }
            std::ptr::copy_nonoverlapping(after.as_ptr(), dst, after.len());
            let flushed = FlushInstructionCache(GetCurrentProcess(), dst.cast(), after.len()) != 0;
            let mut tmp = 0u32;
            let restored = VirtualProtect(dst.cast(), after.len(), prior, &mut tmp) != 0;
            let verified = std::slice::from_raw_parts(dst, after.len()) == after;
            flushed && restored && verified
        }
    };

    for p in &patches {
        if !apply(p.rva, p.after) {
            tracing::warn!(site = p.name, "XeFG: patch write/verify failed");
            return;
        }
    }

    // Optional double-buffered generated-output ring (1 -> 2) so XeFG doesn't
    // stall the GPU waiting for batch k to present before generating batch k+1.
    const RING_FG78: &[u8] = &[
        0x49, 0x8D, 0x9F, 0x08, 0x01, 0x00, 0x00, 0x48, 0xC7, 0x43, 0x08, 0x01, 0x00, 0x00, 0x00, 0x48, 0x8B, 0xCB,
        0xE8,
    ];
    const RING_FG95: &[u8] = &[
        0x48, 0x8D, 0x8F, 0x10, 0x01, 0x00, 0x00, 0x48, 0xC7, 0x41, 0x08, 0x01, 0x00, 0x00, 0x00, 0xE8,
    ];
    let ring_pat = if family == "fg95" { RING_FG95 } else { RING_FG78 };
    let mut ring_depth = 1u8;
    if let Some(ring_rva) = find_unique(ring_pat) {
        let imm_rva = ring_rva + 11;
        // Verify the call target after the pattern lies in an executable section.
        // SAFETY: `ring_rva + ring_pat.len() + 4` is within the executable section matched by `find_unique`.
        let disp = unsafe { std::ptr::read_unaligned(base.add(ring_rva + ring_pat.len()) as *const i32) };
        let call_target = (ring_rva + ring_pat.len() + 4) as i64 + i64::from(disp);
        let valid_target = exec_sections
            .iter()
            .any(|&(va, vsz)| call_target >= va as i64 && call_target < (va + vsz) as i64);
        if valid_target && check_owned(imm_rva, 1) && apply(imm_rva, &[2]) {
            ring_depth = 2;
        }
    }

    tracing::info!(
        family,
        max_interpolated = MAX_GEN,
        max_multiplier = MAX_GEN + 1,
        output_ring = ring_depth,
        "XeFG: unlocked 3x/4x MFG (LARP_XEFG_UNLOCK_MFG)"
    );
}
