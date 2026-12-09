//! Reflex (NVIDIA's low latency mode): the driver holds the title's update
//! thread at the start of a game tick until the card can take the frame that
//! tick makes, so the frame's input is read as late as it can be and no
//! frame waits in the queue behind another.
//!
//! The driver needs two things from an application: a call in which it may
//! sleep, just before a frame's simulation reads its input, and markers that
//! say where a frame's simulation, its submission and its present begin and
//! end, each with the frame's number. The title has neither (a console has
//! no such driver), so the layer gives both from what it knows of the
//! title's frame:
//!
//! - The sleep and the simulation's markers stand around the title's
//!   in-game tick (`larp_game::hooks::Hooks::ingame_tick`), on its update
//!   thread: the tick runs the job graph that reads the pads, updates the
//!   game, then waits for the render thread and builds the frame's draws.
//! - The submission begins where the title's submit thread begins a frame
//!   (the origin event, [`crate::frame`]) and ends at its present; the
//!   present's markers stand around the layer's present of it. With frame
//!   generation that is where the frame is handed over: the driver puts the
//!   number on the swap chain's next present, whichever picture that shows.
//!
//! A frame's number is given at its tick and has to stand on its present,
//! which another thread makes a tick or two later. It goes there with the
//! frame, by the three places where the title hands a frame on:
//!
//! - The update thread flips the frame heaps once in the tick, when the
//!   render thread has finished the frame before and before it is let into
//!   this one ([`frame_built`]): the tick's number waits there for the
//!   render thread. A number still waiting from an earlier flip is of a
//!   frame the render thread never began.
//! - The render thread begins a frame by posting its token item to the
//!   submit thread ([`frame_posted`], `Hooks::post_frame_token`): the
//!   number joins a queue in the items' order, or with no number waiting
//!   (a frame no tick built: the loading screen) a new one does.
//! - The submit thread runs that item as the origin event and takes the
//!   queue's oldest number; the present that follows carries it.
//!
//! A tick that builds no frame (a change of the game's state) marks a
//! simulation whose number no present takes.
//!
//! The calls are NVAPI's (`nvapi64.dll`): the driver's own on Windows, and
//! under Proton dxvk-nvapi's, which hands them to vkd3d-proton's low latency
//! device (`VK_NV_low_latency2`). dxvk-nvapi numbers the frames anew in the
//! order it first sees each; vkd3d-proton takes the number 0 as none,
//! expects the presents' numbers to rise, and gives each submission the
//! lowest number of a simulation start above the last present's end. Numbers
//! from one counter, first marked at their ticks and presented in the ticks'
//! order, meet all of it; where frames of ticks and frames of none mix (into
//! and out of the loading screen) a present can come out of order, and
//! vkd3d-proton then leaves it without a number.
//!
//! The mode is asked for ([`set`]: off, on, or on with boost, which also
//! holds the card at its highest clock whatever the load) by the layer's
//! settings, at the start and from its menu while the title runs. What is
//! asked for is given to the driver by the title's thread that next comes
//! to a tick, an origin event or a present, so NVAPI is first called where
//! the host device is sure to be there, and is not loaded at all while the
//! mode stays off.

use std::collections::VecDeque;
use std::ffi::c_void;
use std::sync::atomic::{AtomicBool, AtomicU8, AtomicU64, Ordering::Relaxed};
use std::sync::{Mutex, OnceLock, PoisonError};
use std::time::Instant;

use windows::core::Interface;

/// NVAPI's functions, by their numbers for `nvapi_QueryInterface`.
const INITIALIZE: u32 = 0x0150_E828;
const SET_SLEEP_MODE: u32 = 0xAC1C_A9E0;
const SLEEP: u32 = 0x852C_D1D2;
const SET_LATENCY_MARKER: u32 = 0xD998_4C05;

/// `NV_SET_SLEEP_MODE_PARAMS_V1`.
#[repr(C)]
struct SleepMode {
    version: u32,
    low_latency: u8,
    boost: u8,
    /// The shortest frame the driver's sleep allows, 0 for no limit.
    minimum_interval_us: u32,
    use_markers: u8,
    use_min_queue_time: u8,
    reserved: [u8; 30],
}

/// `NV_LATENCY_MARKER_PARAMS_V1`.
#[repr(C)]
struct Marker {
    version: u32,
    frame: u64,
    kind: u32,
    reserved0: u64,
    reserved: [u8; 56],
}

/// `xell_sleep_params_t` (Intel XeLL SDK `xell.h`).
#[repr(C)]
struct XeLLSleepParams {
    minimum_interval_us: u32,
    /// Bit 0: `bLowLatencyMode`, Bit 1: `bLowLatencyBoost`, Bits 2..31: reserved.
    flags: u32,
}

/// `IID_IAmdExtAntiLagApi` (`44085fbe-e839-40c5-bf38-0ebc5ab4d0a6`) from AMD
/// FidelityFX Anti-Lag 2.0 SDK (`ffx_antilag2_dx12.h`).
const IID_AMD_EXT_ANTILAG_API: windows::core::GUID = windows::core::GUID::from_values(
    0x4408_5fbe,
    0xe839,
    0x40c5,
    [0xbf, 0x38, 0x0e, 0xbc, 0x5a, 0xb4, 0xd0, 0xa6],
);

/// `AMD::AntiLag2DX12::APIData_v1` (`ffx_antilag2_dx12.h`).
#[repr(C)]
struct AntiLag2DataV1 {
    ui_size: u32,
    ui_version: u32,
    /// `1` = enabled, `2` = disabled.
    e_mode: u32,
    s_control_str: *const u8,
    ui_control_str_length: u32,
    max_fps: u32,
}

/// `AMD::AntiLag2DX12::APIData_v2` (`ffx_antilag2_dx12.h`).
#[repr(C)]
struct AntiLag2DataV2 {
    ui_size: u32,
    ui_version: u32,
    /// Bit 2: `signalFgFrameType`, Bit 3: `isInterpolatedFrame`,
    /// Bit 4: `signalGetUserInputIdx`, Bit 5: `signalEndOfFrameIdx`.
    flags: u32,
    _pad: u32,
    ii_frame_idx: u64,
    uii_reserved: [u64; 19],
}

const ANTILAG2_FLAG_FG_FRAME_TYPE: u32 = 1 << 2;
const ANTILAG2_FLAG_IS_INTERPOLATED: u32 = 1 << 3;
const ANTILAG2_FLAG_END_OF_FRAME: u32 = 1 << 5;

const _: () = assert!(
    size_of::<SleepMode>() == 44
        && size_of::<Marker>() == 88
        && size_of::<XeLLSleepParams>() == 8
        && size_of::<AntiLag2DataV1>() == 32
        && size_of::<AntiLag2DataV2>() == 176
);

/// A structure's version word: its size, and version 1 above it.
const fn version<T>() -> u32 {
    size_of::<T>() as u32 | 1 << 16
}

/// `NV_LATENCY_MARKER_TYPE`.
#[derive(Clone, Copy)]
#[repr(u32)]
enum Kind {
    SimulationStart = 0,
    SimulationEnd = 1,
    SubmitStart = 2,
    SubmitEnd = 3,
    PresentStart = 4,
    PresentEnd = 5,
}

enum Backend {
    /// Through Streamline (`crate::slfg`, whose frame generation needs its
    /// Reflex).
    Streamline,
    /// NVIDIA NVAPI (`nvapi64.dll`).
    NvApi {
        /// The host device (it lives as long as the process), as NVAPI takes it.
        device: usize,
        set_sleep_mode: unsafe extern "C" fn(*mut c_void, *mut SleepMode) -> i32,
        sleep: unsafe extern "C" fn(*mut c_void) -> i32,
        marker: unsafe extern "C" fn(*mut c_void, *mut Marker) -> i32,
    },
    /// Intel XeLL (`libxell.dll`): vendor-agnostic D3D12 low latency and frame pacing.
    XeLL {
        context: usize,
        set_sleep_mode: unsafe extern "C" fn(*mut c_void, *const XeLLSleepParams) -> i32,
        sleep: unsafe extern "C" fn(*mut c_void, u32) -> i32,
        marker: unsafe extern "C" fn(*mut c_void, u32, u32) -> i32,
    },
    /// AMD Anti-Lag 2 (`amdxc64.dll` -> `IAmdExtAntiLagApi`, natively translated
    /// to `VK_AMD_anti_lag` by vkd3d-proton on Linux/RADV and native Adrenalin on Windows).
    AntiLag2 {
        /// Live COM `IAmdExtAntiLagApi*` pointer (kept for process lifetime).
        api: usize,
        /// Vtable slot 3: `HRESULT UpdateAntiLagState(IAmdExtAntiLagApi* this, void* pData)`.
        update_state: unsafe extern "system" fn(*mut c_void, *mut c_void) -> i32,
    },
}

struct Api {
    backend: Backend,
}

/// Returns the active Intel XeLL context handle if XeLL is the loaded low-latency backend.
#[allow(dead_code)]
pub(crate) fn xell_context() -> Option<*mut c_void> {
    let api = API.get_or_init(load).as_ref().ok()?;
    match api.backend {
        Backend::XeLL { context, .. } if context != 0 => Some(context as *mut c_void),
        _ => None,
    }
}

/// What the driver's low latency mode is asked to be.
#[derive(Clone, Copy, PartialEq, Eq, Debug)]
#[repr(u8)]
pub enum Mode {
    Off = 0,
    On = 1,
    /// On, and the card held at its highest clock.
    Boost = 2,
}

/// NVAPI's calls, or why there are none; looked for when the mode is first
/// asked to be on.
static API: OnceLock<Result<Api, String>> = OnceLock::new();
/// The mode asked for, the one last given to the driver (`NONE` before the
/// first), and whether the driver has the mode on.
static WANTED: AtomicU8 = AtomicU8::new(Mode::On as u8);
static GIVEN: AtomicU8 = AtomicU8::new(NONE);
static ACTIVE: AtomicBool = AtomicBool::new(false);
const NONE: u8 = u8::MAX;

/// Asks for `mode`, from any thread at any time.
pub fn set(mode: Mode) {
    WANTED.store(mode as u8, Relaxed);
}

/// For the settings menu: how the mode stands now.
pub fn status() -> String {
    let wanted = wanted_now();
    if GIVEN.load(Relaxed) != wanted {
        return larp_core::i18n::text("status.reflex_next_frame").to_owned();
    }
    match API.get() {
        Some(Err(why)) if wanted != Mode::Off as u8 => larp_core::i18n::format("status.not_there", &[why]),
        _ if wanted != Mode::Off as u8 && !ACTIVE.load(Relaxed) => {
            larp_core::i18n::text("status.reflex_refused").to_owned()
        }
        _ => String::new(),
    }
}

/// The calls while the mode is on. A change of what is asked for is given
/// to the driver first.
/// The mode asked for; at least on while Streamline generates frames,
/// which needs Reflex.
fn wanted_now() -> u8 {
    let wanted = WANTED.load(Relaxed);
    if wanted == Mode::Off as u8 && crate::slfg::live() && crate::dlssfg::asked_count() != 0 { Mode::On as u8 } else { wanted }
}

fn api() -> Option<&'static Api> {
    let wanted = wanted_now();
    if GIVEN.load(Relaxed) != wanted {
        give(wanted);
    }
    if ACTIVE.load(Relaxed) { API.get()?.as_ref().ok() } else { None }
}

/// Gives the mode asked for to the driver: one thread at a time.
#[cold]
fn give(wanted: u8) {
    static GIVING: Mutex<()> = Mutex::new(());
    let _one = GIVING.lock().unwrap_or_else(PoisonError::into_inner);
    if GIVEN.load(Relaxed) == wanted {
        return;
    }
    let on = wanted != Mode::Off as u8;
    // Off with NVAPI never loaded: nothing to tell the driver.
    let api = if on { Some(API.get_or_init(load)) } else { API.get() };
    let active = match api {
        None => false,
        Some(Err(why)) => {
            if on {
                tracing::info!("Reflex: not available: {why}");
            }
            false
        }
        Some(Ok(api)) => {
            let boost = wanted == Mode::Boost as u8;
            let (name, status) = match api.backend {
                Backend::Streamline => ("Streamline Reflex", crate::slfg::reflex_set(u32::from(on) + u32::from(boost))),
                Backend::NvApi { device, set_sleep_mode, .. } => {
                    let mut mode = SleepMode {
                        version: version::<SleepMode>(),
                        low_latency: u8::from(on),
                        boost: u8::from(boost),
                        minimum_interval_us: 0,
                        use_markers: 1,
                        use_min_queue_time: 0,
                        reserved: [0; 30],
                    };
                    // SAFETY: the host device and a structure of the version it names.
                    ("Reflex", unsafe { set_sleep_mode(device as *mut c_void, &mut mode) })
                }
                Backend::XeLL { context, set_sleep_mode, .. } => {
                    let min_interval_us = std::env::var("LARP_XELL_INTERVAL_US")
                        .ok()
                        .and_then(|v| v.trim().parse::<u32>().ok())
                        .unwrap_or(0);
                    let params = XeLLSleepParams {
                        minimum_interval_us: if on { min_interval_us } else { 0 },
                        flags: u32::from(on) | (u32::from(boost) << 1),
                    };
                    // SAFETY: live XeLL context and valid `xell_sleep_params_t`.
                    ("XeLL", unsafe { set_sleep_mode(context as *mut c_void, &params) })
                }
                Backend::AntiLag2 { api, update_state } => {
                    let max_fps = std::env::var("LARP_ANTILAG_MAX_FPS")
                        .ok()
                        .and_then(|v| v.trim().parse::<u32>().ok())
                        .unwrap_or(0);
                    let mut data = AntiLag2DataV1 {
                        ui_size: size_of::<AntiLag2DataV1>() as u32,
                        ui_version: 1,
                        e_mode: if on { 1 } else { 2 },
                        s_control_str: std::ptr::null(),
                        ui_control_str_length: 0,
                        max_fps: if on { max_fps } else { 0 },
                    };
                    // SAFETY: live `IAmdExtAntiLagApi*` and valid `APIData_v1` struct.
                    let hr = unsafe { update_state(api as *mut c_void, (&raw mut data).cast()) };
                    // S_OK (0) and S_FALSE (1) are both success in `ffx_antilag2_dx12.h`.
                    ("AMD Anti-Lag 2", if hr == 0 || hr == 1 { 0 } else { hr })
                }
            };
            if status != 0 {
                tracing::warn!(status, "{name}: SetSleepMode refused the low latency mode");
                false
            } else if on {
                tracing::info!(
                    boost,
                    "{name}: low latency mode on; the update thread sleeps before each game tick for as long as the driver says"
                );
                true
            } else {
                tracing::info!("{name}: low latency mode off");
                false
            }
        }
    };
    ACTIVE.store(active, Relaxed);
    GIVEN.store(wanted, Relaxed);
}

fn load_xell(host: &crate::host::Host) -> Result<Api, String> {
    use windows_sys::Win32::System::LibraryLoader::{GetProcAddress, LoadLibraryW};

    let mut candidates: Vec<String> = Vec::new();
    if let Ok(p) = std::env::var("LARP_XELL_PATH") {
        let p = p.trim();
        if !p.is_empty() {
            if p.to_ascii_lowercase().ends_with(".dll") {
                candidates.push(p.to_owned());
            } else {
                candidates.push(format!(r"{}\libxell.dll", p.trim_end_matches(['\\', '/'])));
            }
        }
    }
    if let Ok(p) = std::env::var("LARP_XESS_PATH") {
        let p = p.trim();
        if !p.is_empty() {
            candidates.push(format!(r"{}\libxell.dll", p.trim_end_matches(['\\', '/'])));
        }
    }
    if let Ok(exe) = std::env::current_exe()
        && let Some(dir) = exe.parent()
    {
        candidates.push(dir.join("xess").join("libxell.dll").to_string_lossy().into_owned());
        candidates.push(dir.join("libxell.dll").to_string_lossy().into_owned());
    }
    candidates.push("libxell.dll".to_owned());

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
        return Err("libxell.dll not found (place Intel XeLL SDK libxell.dll in xess/ or set LARP_XESS_PATH)".into());
    }

    // SAFETY: loaded module and NUL-terminated C symbol names from `xell.h` / `xell_d3d12.h`.
    let (create_ctx, set_sleep_mode, sleep, marker) = unsafe {
        let get = |sym: &std::ffi::CStr| {
            GetProcAddress(module, sym.as_ptr().cast())
                .ok_or_else(|| format!("libxell.dll missing {}", sym.to_string_lossy()))
        };
        (
            std::mem::transmute::<_, unsafe extern "C" fn(*mut c_void, *mut *mut c_void) -> i32>(get(
                c"xellD3D12CreateContext",
            )?),
            std::mem::transmute::<_, unsafe extern "C" fn(*mut c_void, *const XeLLSleepParams) -> i32>(get(
                c"xellSetSleepMode",
            )?),
            std::mem::transmute::<_, unsafe extern "C" fn(*mut c_void, u32) -> i32>(get(c"xellSleep")?),
            std::mem::transmute::<_, unsafe extern "C" fn(*mut c_void, u32, u32) -> i32>(get(c"xellAddMarkerData")?),
        )
    };

    let mut context: *mut c_void = std::ptr::null_mut();
    // SAFETY: live host ID3D12Device pointer and valid out-pointer.
    let status = unsafe { create_ctx(host.device.as_raw(), &mut context) };
    if status != 0 || context.is_null() {
        return Err(format!("xellD3D12CreateContext failed (status {status})"));
    }
    // Wire the host graphics queue into XeLL (optional export present in XeSS SDK 3.0+)
    // so XeLL can observe GPU queue completion timestamps on non-Intel GPUs.
    // SAFETY: loaded module and live XeLL context + host graphics ID3D12CommandQueue.
    if let Some(set_queue_sym) = unsafe { GetProcAddress(module, c"xellD3D12SetAppQueue".as_ptr().cast()) } {
        let set_queue: unsafe extern "C" fn(*mut c_void, *mut c_void) -> i32 =
            unsafe { std::mem::transmute(set_queue_sym) };
        let q_status = unsafe { set_queue(context, host.graphics_queue().as_raw()) };
        tracing::info!(q_status, "XeLL: bound host graphics queue (xellD3D12SetAppQueue)");
    }
    tracing::info!(path = %loaded_from, "XeLL: loaded vendor-agnostic D3D12 low-latency backend");
    Ok(Api {
        backend: Backend::XeLL {
            context: context as usize,
            set_sleep_mode,
            sleep,
            marker,
        },
    })
}

fn load_nvapi(host: &crate::host::Host) -> Result<Api, String> {
    use windows_sys::Win32::System::LibraryLoader::{GetProcAddress, LoadLibraryW};
    let name: Vec<u16> = "nvapi64.dll\0".encode_utf16().collect();
    // SAFETY: a terminated name.
    let module = unsafe { LoadLibraryW(name.as_ptr()) };
    if module.is_null() {
        return Err("no nvapi64.dll: the card's driver is not NVIDIA's".into());
    }
    // SAFETY: a loaded module and a terminated name.
    let query = unsafe { GetProcAddress(module, c"nvapi_QueryInterface".as_ptr().cast()) }
        .ok_or("nvapi64.dll has no nvapi_QueryInterface")?;
    // SAFETY: NVAPI's one export, which takes a function's number and
    // returns the function or null.
    let query: unsafe extern "C" fn(u32) -> *mut c_void = unsafe { std::mem::transmute(query) };
    let find = |id: u32, name: &str| {
        // SAFETY: as above.
        let f = unsafe { query(id) };
        if f.is_null() { Err(format!("NVAPI has no {name}")) } else { Ok(f) }
    };
    // SAFETY: each is NVAPI's function of that number, with its signature
    // from NVAPI's header.
    let (initialize, set_sleep_mode, sleep, marker) = unsafe {
        (
            std::mem::transmute::<*mut c_void, unsafe extern "C" fn() -> i32>(find(INITIALIZE, "NvAPI_Initialize")?),
            std::mem::transmute::<*mut c_void, unsafe extern "C" fn(*mut c_void, *mut SleepMode) -> i32>(find(
                SET_SLEEP_MODE,
                "NvAPI_D3D_SetSleepMode",
            )?),
            std::mem::transmute::<*mut c_void, unsafe extern "C" fn(*mut c_void) -> i32>(find(SLEEP, "NvAPI_D3D_Sleep")?),
            std::mem::transmute::<*mut c_void, unsafe extern "C" fn(*mut c_void, *mut Marker) -> i32>(find(
                SET_LATENCY_MARKER,
                "NvAPI_D3D_SetLatencyMarker",
            )?),
        )
    };
    // SAFETY: NVAPI's initialisation, which takes nothing.
    let status = unsafe { initialize() };
    if status != 0 {
        return Err(format!("NvAPI_Initialize: status {status}"));
    }
    Ok(Api {
        backend: Backend::NvApi {
            device: host.device.as_raw() as usize,
            set_sleep_mode,
            sleep,
            marker,
        },
    })
}

fn load_antilag2(host: &crate::host::Host) -> Result<Api, String> {
    use windows_sys::Win32::System::LibraryLoader::{GetModuleHandleW, GetProcAddress, LoadLibraryW};

    if !host.is_amd() {
        return Err("AMD Anti-Lag 2 requires an AMD GPU".into());
    }

    let name: Vec<u16> = "amdxc64.dll\0".encode_utf16().collect();
    // SAFETY: NUL-terminated DLL name; check already-loaded module first (Windows Adrenalin),
    // then LoadLibraryW (vkd3d-proton under Wine/Proton).
    let module = unsafe {
        let m = GetModuleHandleW(name.as_ptr());
        if !m.is_null() { m } else { LoadLibraryW(name.as_ptr()) }
    };
    if module.is_null() {
        return Err("amdxc64.dll not available (AMD driver / vkd3d-proton Anti-Lag 2 not loaded)".into());
    }
    // SAFETY: live module handle and NUL-terminated symbol name from `ffx_antilag2_dx12.h`.
    let create_sym = unsafe { GetProcAddress(module, c"AmdExtD3DCreateInterface".as_ptr().cast()) }
        .ok_or("amdxc64.dll missing AmdExtD3DCreateInterface")?;
    let create_iface: unsafe extern "C" fn(*mut c_void, *const windows::core::GUID, *mut *mut c_void) -> i32 =
        // SAFETY: matches `PFNAmdExtD3DCreateInterface` in `ffx_antilag2_dx12.h`.
        unsafe { std::mem::transmute(create_sym) };

    let mut api_ptr: *mut c_void = std::ptr::null_mut();
    // SAFETY: live host ID3D12Device pointer, valid IID, and valid out-pointer.
    let hr = unsafe { create_iface(host.device.as_raw(), &IID_AMD_EXT_ANTILAG_API, &mut api_ptr) };
    if hr != 0 || api_ptr.is_null() {
        return Err(format!("AmdExtD3DCreateInterface(IAmdExtAntiLagApi) failed (hr=0x{:08x})", hr as u32));
    }

    // SAFETY: `api_ptr` is a valid COM `IAmdExtAntiLagApi*` whose vtable has
    // [0]=QueryInterface, [1]=AddRef, [2]=Release, [3]=UpdateAntiLagState.
    let (release_fn, update_state) = unsafe {
        let vtable = *(api_ptr as *const *const usize);
        let release: unsafe extern "system" fn(*mut c_void) -> u32 = std::mem::transmute(*vtable.add(2));
        let update: unsafe extern "system" fn(*mut c_void, *mut c_void) -> i32 = std::mem::transmute(*vtable.add(3));
        (release, update)
    };

    // Initial disabled-state probe matching `AMD::AntiLag2DX12::Initialize`.
    let mut init_data = AntiLag2DataV1 {
        ui_size: size_of::<AntiLag2DataV1>() as u32,
        ui_version: 1,
        e_mode: 2, // disabled during init
        s_control_str: std::ptr::null(),
        ui_control_str_length: 0,
        max_fps: 0,
    };
    // SAFETY: live `IAmdExtAntiLagApi*` and valid `APIData_v1`.
    let init_hr = unsafe { update_state(api_ptr, (&raw mut init_data).cast()) };
    if init_hr != 0 {
        // SAFETY: releasing the interface we just acquired.
        unsafe { release_fn(api_ptr) };
        return Err(format!(
            "IAmdExtAntiLagApi::UpdateAntiLagState init probe failed (hr=0x{:08x})",
            init_hr as u32
        ));
    }

    tracing::info!("AMD Anti-Lag 2: initialized IAmdExtAntiLagApi (amdxc64.dll)");
    Ok(Api {
        backend: Backend::AntiLag2 {
            api: api_ptr as usize,
            update_state,
        },
    })
}

fn load() -> Result<Api, String> {
    let host = crate::host::host().ok_or("no host device")?;
    if crate::slfg::reflex_ready() {
        tracing::info!("Reflex: through Streamline (its frame generation needs Streamline's Reflex and PCL markers)");
        return Ok(Api { backend: Backend::Streamline });
    }
    let requested = std::env::var("LARP_LOW_LATENCY")
        .ok()
        .map(|v| v.trim().to_ascii_lowercase());
    match requested.as_deref() {
        Some("antilag2") | Some("antilag") => return load_antilag2(host),
        Some("xell") => return load_xell(host),
        Some("nvapi") | Some("reflex") => return load_nvapi(host),
        _ => {}
    }
    // On AMD/Intel GPUs, default to Intel XeLL (required by XeFG and tightest pacing
    // with FSR FG under Wine/Proton), falling back to native AMD Anti-Lag 2 if
    // `libxell.dll` is unavailable.
    if host.is_amd() || crate::xefg::wanted() {
        match load_xell(host) {
            Ok(api) => return Ok(api),
            Err(xell_err) => {
                tracing::debug!("XeLL unavailable ({xell_err}); trying AMD Anti-Lag 2 / NVAPI");
            }
        }
        if host.is_amd() {
            match load_antilag2(host) {
                Ok(api) => return Ok(api),
                Err(al_err) => {
                    tracing::debug!("AMD Anti-Lag 2 unavailable ({al_err}); falling back to NVAPI probe");
                }
            }
        }
    }
    match load_nvapi(host) {
        Ok(api) => Ok(api),
        Err(nv_err) => load_xell(host).map_err(|xell_err| format!("{nv_err}; {xell_err}")),
    }
}

/// The counter the frames' numbers come from (the first is 1).
static LAST: AtomicU64 = AtomicU64::new(0);

fn number() -> u64 {
    LAST.fetch_add(1, Relaxed) + 1
}

/// The frame of the tick being run (only the update thread ticks), and the
/// last one whose heaps flipped.
static TICK: AtomicU64 = AtomicU64::new(0);
static FLIPPED: AtomicU64 = AtomicU64::new(0);

/// The frame the update thread has built and the render thread has not
/// begun, 0 for none.
static BUILT: AtomicU64 = AtomicU64::new(0);

/// A frame's number, and whether a tick gave it.
type Frame = (u64, bool);

/// Frames whose token item the render thread has posted and the submit
/// thread has not run, oldest first, and the frame the submit thread is in.
#[derive(Default)]
struct Submitting {
    posted: VecDeque<Frame>,
    current: Option<Frame>,
}

/// The render thread ends a frame only when the submit thread has made the
/// present before last (one present is in flight), so more posted frames
/// than this are of items that did not come to the origin event.
const POSTED: usize = 4;

fn submitting() -> std::sync::MutexGuard<'static, Submitting> {
    static SUBMITTING: OnceLock<Mutex<Submitting>> = OnceLock::new();
    SUBMITTING.get_or_init(Mutex::default).lock().unwrap_or_else(PoisonError::into_inner)
}

/// Since the last line: sleeps, their microseconds and the longest; presents
/// that carried a tick's number and those that carried their own; built
/// frames the render thread did not begin and posted ones the submit thread
/// did not; calls NVAPI refused.
static SLEEPS: AtomicU64 = AtomicU64::new(0);
static SLEPT_US: AtomicU64 = AtomicU64::new(0);
static LONGEST_US: AtomicU64 = AtomicU64::new(0);
static OF_A_TICK: AtomicU64 = AtomicU64::new(0);
static OF_THEIR_OWN: AtomicU64 = AtomicU64::new(0);
static NOT_BEGUN: AtomicU64 = AtomicU64::new(0);
static NOT_RUN: AtomicU64 = AtomicU64::new(0);
static REFUSED: AtomicU64 = AtomicU64::new(0);

fn mark(api: &Api, frame: u64, kind: Kind) {
    let refused = match api.backend {
        Backend::Streamline => crate::slfg::pcl_marker(frame, kind as u32) != 0,
        Backend::NvApi { device, marker, .. } => {
            let mut m = Marker { version: version::<Marker>(), frame, kind: kind as u32, reserved0: 0, reserved: [0; 56] };
            // SAFETY: the host device and a structure of the version it names.
            unsafe { marker(device as *mut c_void, &mut m) != 0 }
        }
        Backend::XeLL { context, marker, .. } => {
            // SAFETY: live XeLL context and valid `xell_latency_marker_type_t` (0..=5).
            unsafe { marker(context as *mut c_void, frame as u32, kind as u32) != 0 }
        }
        Backend::AntiLag2 { api, update_state } => {
            if matches!(kind, Kind::SubmitEnd) {
                let mut data = AntiLag2DataV2 {
                    ui_size: size_of::<AntiLag2DataV2>() as u32,
                    ui_version: 2,
                    flags: ANTILAG2_FLAG_END_OF_FRAME,
                    _pad: 0,
                    ii_frame_idx: 0,
                    uii_reserved: [0; 19],
                };
                // SAFETY: live `IAmdExtAntiLagApi*` and valid `APIData_v2` (`MarkEndOfFrameRendering`).
                let hr = unsafe { update_state(api as *mut c_void, (&raw mut data).cast()) };
                hr != 0 && hr != 1
            } else {
                false
            }
        }
    };
    if refused {
        REFUSED.fetch_add(1, Relaxed);
    }
}

fn parse_sleep_enabled(value: Option<&str>) -> bool {
    !value.is_some_and(|v| matches!(v.trim().to_ascii_lowercase().as_str(), "0" | "off" | "false" | "no"))
}

/// Whether [`tick_begin`] invokes the driver's pre-tick sleep (`LARP_REFLEX_SLEEP`,
/// default `1`). Setting `LARP_REFLEX_SLEEP=0` keeps Reflex initialized and all
/// Streamline PCL frame markers active (required by DLSS Frame Generation) while
/// allowing one queued frame ahead so copy-queue work can overlap with graphics
/// work instead of waiting behind the pre-tick sleep.
fn sleep_enabled() -> bool {
    static ON: OnceLock<bool> = OnceLock::new();
    *ON.get_or_init(|| {
        let on = parse_sleep_enabled(std::env::var("LARP_REFLEX_SLEEP").ok().as_deref());
        if !on {
            tracing::info!(
                "Reflex: pre-tick CPU sleep disabled (LARP_REFLEX_SLEEP=0); Streamline Reflex & PCL markers remain active for frame generation"
            );
        }
        on
    })
}

/// The title's update thread is about to run a game tick: the driver's
/// sleep, then the simulation of a new frame begins.
pub fn tick_begin() {
    let Some(api) = api() else { return };
    let frame = number();
    if sleep_enabled() {
        let _zone = larp_tracy::zone!("Reflex: the driver's sleep before the game tick");
        let before = Instant::now();
        let refused = match api.backend {
            Backend::Streamline => crate::slfg::reflex_sleep(frame) != 0,
            Backend::NvApi { device, sleep, .. } => {
                // SAFETY: the host device.
                unsafe { sleep(device as *mut c_void) != 0 }
            }
            Backend::XeLL { context, sleep, .. } => {
                // SAFETY: live XeLL context and monotonic frame id.
                unsafe { sleep(context as *mut c_void, frame as u32) != 0 }
            }
            Backend::AntiLag2 { api, update_state } => {
                // SAFETY: live `IAmdExtAntiLagApi*`; passing nullptr inserts the latency-reducing sleep.
                let hr = unsafe { update_state(api as *mut c_void, std::ptr::null_mut()) };
                hr != 0 && hr != 1
            }
        };
        if refused {
            REFUSED.fetch_add(1, Relaxed);
        }
        slept(before.elapsed().as_micros() as u64);
    }
    TICK.store(frame, Relaxed);
    mark(api, frame, Kind::SimulationStart);
}

/// Counts a sleep before a game tick of `us` microseconds, for [`line`].
fn slept(us: u64) {
    SLEEPS.fetch_add(1, Relaxed);
    SLEPT_US.fetch_add(us, Relaxed);
    LONGEST_US.fetch_max(us, Relaxed);
}

/// The game tick [`tick_begin`] opened has returned.
pub fn tick_end() {
    let frame = TICK.swap(0, Relaxed);
    if frame != 0
        && let Some(api) = api()
    {
        mark(api, frame, Kind::SimulationEnd);
    }
}

/// The update thread flips the frame heaps: the tick it is in has a frame
/// for the render thread. Outside a tick (the title's start and end) and at
/// a tick's second flip, nothing.
pub fn frame_built() {
    let frame = TICK.load(Relaxed);
    if frame != 0 && FLIPPED.swap(frame, Relaxed) != frame && BUILT.swap(frame, Relaxed) != 0 {
        NOT_BEGUN.fetch_add(1, Relaxed);
    }
}

/// The render thread posts a frame's token item, with the token the frame's
/// record has: 0 for a new frame, whose item the submit thread runs as the
/// origin event. A record that has its token is shown again with no origin
/// event; its present takes a number of its own.
pub fn frame_posted(token: u64) {
    let built = BUILT.swap(0, Relaxed);
    if token != 0 {
        NOT_BEGUN.fetch_add(u64::from(built != 0), Relaxed);
        return;
    }
    if !ACTIVE.load(Relaxed) {
        return;
    }
    let frame = if built != 0 { (built, true) } else { (number(), false) };
    let mut submitting = submitting();
    submitting.posted.push_back(frame);
    while submitting.posted.len() > POSTED {
        submitting.posted.pop_front();
        NOT_RUN.fetch_add(1, Relaxed);
    }
}

/// The title's submit thread begins a frame at the origin event: the oldest
/// posted one, or with none posted one of its own.
pub(crate) fn submit_begin() {
    let Some(api) = api() else { return };
    let frame = {
        let mut submitting = submitting();
        let frame = submitting.posted.pop_front().unwrap_or_else(|| (number(), false));
        submitting.current = Some(frame);
        frame.0
    };
    mark(api, frame, Kind::SubmitStart);
}

/// The title presents: the frame its submission ends and its present
/// begins with, for [`present_end`]; 0 without the mode.
pub(crate) fn present_begin() -> u64 {
    let Some(api) = api() else { return 0 };
    let (frame, ticked) = submitting().current.take().unwrap_or_else(|| (number(), false));
    if ticked { &OF_A_TICK } else { &OF_THEIR_OWN }.fetch_add(1, Relaxed);
    mark(api, frame, Kind::SubmitEnd);
    mark(api, frame, Kind::PresentStart);
    PRESENTING.store(frame, Relaxed);
    frame
}

/// The number of the frame being presented (0: none, Reflex inactive), for
/// Streamline's tags of it (`crate::slfg`).
static PRESENTING: AtomicU64 = AtomicU64::new(0);

pub(crate) fn presenting() -> u64 {
    if ACTIVE.load(Relaxed) { PRESENTING.load(Relaxed) } else { 0 }
}

/// Tells AMD Anti-Lag 2 whether the `Present` about to be issued is an
/// interpolated (generated) frame or a real title frame (`SetFrameGenFrameType`).
pub(crate) fn fg_frame_type(interpolated: bool) {
    let Some(api) = api() else { return };
    if let Backend::AntiLag2 { api: ptr, update_state } = api.backend {
        let mut data = AntiLag2DataV2 {
            ui_size: size_of::<AntiLag2DataV2>() as u32,
            ui_version: 2,
            flags: ANTILAG2_FLAG_FG_FRAME_TYPE | (u32::from(interpolated) * ANTILAG2_FLAG_IS_INTERPOLATED),
            _pad: 0,
            ii_frame_idx: 0,
            uii_reserved: [0; 19],
        };
        // SAFETY: live `IAmdExtAntiLagApi*` and valid `APIData_v2` (`SetFrameGenFrameType`).
        let hr = unsafe { update_state(ptr as *mut c_void, (&raw mut data).cast()) };
        if hr != 0 && hr != 1 {
            REFUSED.fetch_add(1, Relaxed);
        }
    }
}

/// The present [`present_begin`] opened has been made.
pub(crate) fn present_end(frame: u64) {
    if frame != 0
        && let Some(api) = api()
    {
        mark(api, frame, Kind::PresentEnd);
    }
}

/// The log's lines of what was counted since the last, while the mode is
/// on, right after the frame line (`crate::host`'s meter): the sleeps for a
/// release build too, indented as that line's continuation, where there
/// were any (none with `LARP_REFLEX_SLEEP=0` or without a game tick).
pub(crate) fn line() {
    // Taken while the mode is off too: sleeps from before it went off are
    // not of the time since the last line once it is on again.
    let sleeps = SLEEPS.swap(0, Relaxed);
    let slept = SLEPT_US.swap(0, Relaxed);
    let longest = LONGEST_US.swap(0, Relaxed);
    if !ACTIVE.load(Relaxed) {
        return;
    }
    if sleeps != 0 {
        tracing::info!(
            "  Reflex: {} sleeps before a game tick since the last line, {:.1} ms on average, the longest {:.1} ms",
            sleeps,
            slept as f64 / 1e3 / sleeps as f64,
            longest as f64 / 1e3,
        );
    }
    tracing::debug!(
        "Reflex since the last line: {} sleeps before a game tick, {:.1} ms on average, the longest {:.1} ms; presents with a tick's frame number {} and with one of their own {}; built frames the render thread did not begin {} and posted ones the submit thread did not {}; calls refused {}",
        sleeps,
        slept as f64 / 1e3 / sleeps.max(1) as f64,
        longest as f64 / 1e3,
        OF_A_TICK.swap(0, Relaxed),
        OF_THEIR_OWN.swap(0, Relaxed),
        NOT_BEGUN.swap(0, Relaxed),
        NOT_RUN.swap(0, Relaxed),
        REFUSED.swap(0, Relaxed),
    );
}

/// For tests of [`line`] through the frame meter (`crate::host`'s
/// `meter_tests`, under their lock: the mode and the counts are
/// process-wide).
#[cfg(test)]
pub(crate) mod testing {
    use super::{ACTIVE, LONGEST_US, Relaxed, SLEEPS, SLEPT_US};

    /// The mode on, as if the driver had taken it, until dropped; then off
    /// with no sleeps counted.
    pub(crate) struct On;

    impl On {
        pub(crate) fn new() -> Self {
            ACTIVE.store(true, Relaxed);
            On
        }
    }

    impl Drop for On {
        fn drop(&mut self) {
            ACTIVE.store(false, Relaxed);
            for count in [&SLEEPS, &SLEPT_US, &LONGEST_US] {
                count.store(0, Relaxed);
            }
        }
    }

    /// A sleep before a game tick of `us` microseconds, counted as
    /// `tick_begin` counts the driver's.
    pub(crate) fn slept(us: u64) {
        super::slept(us);
    }
}

#[cfg(test)]
mod tests {
    use super::parse_sleep_enabled;

    #[test]
    fn reflex_sleep_defaults_on_and_honors_disable_values() {
        assert!(parse_sleep_enabled(None));
        assert!(parse_sleep_enabled(Some("")));
        assert!(parse_sleep_enabled(Some("1")));
        assert!(parse_sleep_enabled(Some("true")));
        assert!(!parse_sleep_enabled(Some("0")));
        assert!(!parse_sleep_enabled(Some("off")));
        assert!(!parse_sleep_enabled(Some("FALSE")));
        assert!(!parse_sleep_enabled(Some(" no ")));
    }
}
