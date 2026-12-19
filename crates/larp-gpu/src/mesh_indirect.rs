//! Indirect mesh dispatches of pipelines drawn without hardware mesh shaders (e.g. RDNA1).
//! Each record's group count lives on the GPU, so a tiny compute shader clamps the
//! title's records (and optional count) directly into command lists for `ExecuteIndirect`:
//!
//! * Single-record fast path (`records == 1`, >99% of calls): writes a 64-byte slot with
//!   a plain `DISPATCH` at +0 and a plain `DRAW` / `DRAW_INDEXED` at +16, executed with
//!   plain global command signatures and direct root UAV/SRV bindings.
//! * Multi-record path (`records > 1`): writes per-record root UAV addresses + `DISPATCH`
//!   (stride 40 B) and per-record vertex root SRV address + `DRAW` / `DRAW_INDEXED`
//!   (stride 24 or 32 B).

use windows::Win32::Graphics::Direct3D::Fxc::D3DCompile;
use windows::Win32::Graphics::Direct3D::ID3DBlob;
use windows::Win32::Graphics::Direct3D12::*;
use windows::core::s;

/// Total output budget one multi-record indirect mesh dispatch may write (32 MiB).
pub(crate) const BYTES: u64 = 32 << 20;
/// Minimum per-slot budget for single-record indirect mesh draws (2 MiB).
const MIN_SLOT_BYTES: u64 = 2 << 20;
/// Maximum per-slot budget for single-record indirect mesh draws (16 MiB).
const MAX_SLOT_BYTES: u64 = 16 << 20;
/// Shared device-local mesh-fallback output ring (160 MiB — packs 10–80 draws per batch/wrap).
pub(crate) const DATA_RING_BYTES: u64 = 160 << 20;
/// Shared device-local indirect command ring (512 KiB = 2,048 × 256-byte slots).
pub(crate) const CMD_RING_BYTES: u64 = 512 << 10;
/// Bytes per single-record command slot (dispatch at +0, draw at +16; 256 B keeps every
/// slot on disjoint GFX10 128-byte L2 cache lines).
pub(crate) const SINGLE_CMD_BYTES: u64 = 256;
/// Bytes per multi-record compute command: three root UAV addresses, a dispatch, and padding.
pub(crate) const COMPUTE_STRIDE: u32 = 40;

/// Bytes per multi-record draw command: a root SRV address and a draw (unindexed or indexed).
pub(crate) const fn draw_stride(expanded: bool) -> u32 {
    if expanded { 24 } else { 32 }
}

/// Scales single-record indirect scratch budget to ~1,024 workgroups of `layout`,
/// clamped to `[4 MiB, 16 MiB]`, so small/depth mesh shaders pack 12–24 draws per wrap.
pub(crate) fn single_slot_bytes(layout: &larp_shader::emit::MeshLayout) -> u64 {
    let per_group: u64 = layout.bytes(1).iter().sum();
    per_group.saturating_mul(1024).clamp(MIN_SLOT_BYTES, MAX_SLOT_BYTES)
}

// Written for both Microsoft's D3DCompile and Wine's vkd3d-shader:
// uses StructuredBuffer<uint> / RWStructuredBuffer<uint> and an explicit Rust root signature.
const SOURCE: &str = r#"
cbuffer Plan : register(b0) {
    uint records; uint stride; uint flags; uint capacity;
    uint vertex_bytes; uint primitives; uint prim_bytes; uint draws;
    uint2 vertices; uint2 indices; uint2 prims; uint args_offset; uint count_offset;
};
StructuredBuffer<uint> args : register(t0);
StructuredBuffer<uint> count : register(t1);
RWStructuredBuffer<uint> commands : register(u0);
uint2 at(uint2 base, uint offset) {
    uint lo = base.x + offset;
    return uint2(lo, base.y + (lo < base.x ? 1u : 0u));
}
[numthreads(1, 1, 1)]
void main() {
    bool counted = (flags & 1u) != 0;
    bool expanded = (flags & 2u) != 0;
    uint args_w = args_offset / 4u;
    uint count_w = count_offset / 4u;
    if ((flags & 4u) != 0) {
        // Fast single-record path: 64-byte slot with plain DISPATCH at +0 and
        // plain DRAW / DRAW_INDEXED at +16 (dword 4).
        uint n = counted ? min(count[count_w], 1u) : 1u;
        uint g = n != 0 ? args[args_w] : 0u;
        uint gy = n != 0 ? args[args_w + 1u] : 0u;
        uint gz = n != 0 ? args[args_w + 2u] : 0u;
        if (gy == 0u || gz == 0u || g > 65535u || g > capacity) {
            g = 0u;
        }
        uint active = g > 0u ? 1u : 0u;
        commands[0] = g;
        commands[1] = active;
        commands[2] = active;
        commands[4] = primitives * 3u * g;
        commands[5] = active;
        commands[6] = 0u;
        commands[7] = 0u;
        if (!expanded) {
            commands[8] = 0u;
        }
        return;
    }
    uint n = counted ? min(count[count_w], records) : records;
    uint stride_w = stride / 4u;
    uint draws_w = draws / 4u;
    uint draw_stride_w = expanded ? 6u : 8u;
    uint used = 0;
    for (uint i = 0; i < records; i++) {
        uint at_r = args_w + i * stride_w;
        uint g = i < n ? args[at_r] : 0u;
        uint gy = i < n ? args[at_r + 1u] : 0u;
        uint gz = i < n ? args[at_r + 2u] : 0u;
        if (gy == 0u || gz == 0u || g > 65535u || g > capacity - used) {
            g = 0u;
        }
        uint c = i * 10u;
        uint2 va = at(vertices, used * vertex_bytes);
        uint2 ia = at(indices, used * primitives * 12u);
        uint2 pa = at(prims, used * prim_bytes);
        commands[c + 0u] = va.x;
        commands[c + 1u] = va.y;
        commands[c + 2u] = ia.x;
        commands[c + 3u] = ia.y;
        commands[c + 4u] = pa.x;
        commands[c + 5u] = pa.y;
        uint active = g > 0u ? 1u : 0u;
        commands[c + 6u] = g;
        commands[c + 7u] = active;
        commands[c + 8u] = active;
        commands[c + 9u] = 0u;

        uint first = used * primitives * 3u;
        uint d = draws_w + i * draw_stride_w;
        commands[d + 0u] = va.x;
        commands[d + 1u] = va.y;
        commands[d + 2u] = primitives * 3u * g;
        commands[d + 3u] = active;
        commands[d + 4u] = first;
        commands[d + 5u] = 0u;
        if (!expanded) {
            commands[d + 6u] = 0u;
            commands[d + 7u] = 0u;
        }
        used += g;
    }
}
"#;

pub(crate) struct Convert {
    pub(crate) root: ID3D12RootSignature,
    pub(crate) pso: ID3D12PipelineState,
}

// SAFETY: D3D12 objects are free-threaded.
unsafe impl Send for Convert {}
// SAFETY: as above.
unsafe impl Sync for Convert {}

/// The conversion pass on the host device, made once.
pub(crate) fn convert() -> Option<&'static Convert> {
    static CONVERT: std::sync::OnceLock<Option<Convert>> = std::sync::OnceLock::new();
    CONVERT
        .get_or_init(|| {
            let device = &crate::host::host()?.device;
            match make(device) {
                Ok(c) => Some(c),
                Err(e) => {
                    tracing::warn!(
                        error = %e,
                        "no mesh fallback argument pass: indirect mesh dispatches dropped"
                    );
                    None
                }
            }
        })
        .as_ref()
}

fn make(device: &ID3D12Device) -> windows::core::Result<Convert> {
    let mut code: Option<ID3DBlob> = None;
    let mut errors: Option<ID3DBlob> = None;
    // SAFETY: source and names live through the call; out pointers ours.
    let compiled = unsafe {
        D3DCompile(
            SOURCE.as_ptr().cast(),
            SOURCE.len(),
            s!("mesh_indirect"),
            None,
            None,
            s!("main"),
            s!("cs_5_1"),
            0,
            0,
            &mut code,
            Some(&mut errors),
        )
    };
    if let Err(e) = compiled {
        if let Some(errors) = errors {
            // SAFETY: the blob's own bytes.
            let text = unsafe {
                std::slice::from_raw_parts(errors.GetBufferPointer().cast::<u8>(), errors.GetBufferSize())
            };
            tracing::warn!("mesh fallback argument pass: {}", String::from_utf8_lossy(text));
        }
        return Err(e);
    }
    let code = code.ok_or_else(windows::core::Error::empty)?;
    let root = crate::host::root_signature_from_params(
        device,
        &[
            crate::host::root_param_constants(0, 16),
            crate::host::root_param_descriptor(D3D12_ROOT_PARAMETER_TYPE_SRV, 0),
            crate::host::root_param_descriptor(D3D12_ROOT_PARAMETER_TYPE_SRV, 1),
            crate::host::root_param_descriptor(D3D12_ROOT_PARAMETER_TYPE_UAV, 0),
        ],
    )?;
    // SAFETY: the blob's own bytes.
    unsafe {
        let bytes = std::slice::from_raw_parts(code.GetBufferPointer().cast::<u8>(), code.GetBufferSize());
        let pso: ID3D12PipelineState = device.CreateComputePipelineState(&D3D12_COMPUTE_PIPELINE_STATE_DESC {
            pRootSignature: std::mem::transmute_copy(&root),
            CS: D3D12_SHADER_BYTECODE { pShaderBytecode: bytes.as_ptr().cast(), BytecodeLength: bytes.len() },
            ..Default::default()
        })?;
        Ok(Convert { root, pso })
    }
}

/// Command signatures for multi-record indirect mesh fallback dispatches.
pub(crate) struct Signatures {
    pub(crate) compute: ID3D12CommandSignature,
    pub(crate) draw: ID3D12CommandSignature,
}

pub(crate) fn signatures(
    device: &ID3D12Device,
    root: &ID3D12RootSignature,
    outputs: [u32; 3],
    vertices: u32,
    expanded: bool,
) -> windows::core::Result<Signatures> {
    let uav = |index| D3D12_INDIRECT_ARGUMENT_DESC {
        Type: D3D12_INDIRECT_ARGUMENT_TYPE_UNORDERED_ACCESS_VIEW,
        Anonymous: D3D12_INDIRECT_ARGUMENT_DESC_0 {
            UnorderedAccessView: D3D12_INDIRECT_ARGUMENT_DESC_0_4 { RootParameterIndex: index },
        },
    };
    let plain = |kind| D3D12_INDIRECT_ARGUMENT_DESC { Type: kind, ..Default::default() };
    let compute = [
        uav(outputs[0]),
        uav(outputs[1]),
        uav(outputs[2]),
        plain(D3D12_INDIRECT_ARGUMENT_TYPE_DISPATCH),
    ];
    let draw = [
        D3D12_INDIRECT_ARGUMENT_DESC {
            Type: D3D12_INDIRECT_ARGUMENT_TYPE_SHADER_RESOURCE_VIEW,
            Anonymous: D3D12_INDIRECT_ARGUMENT_DESC_0 {
                ShaderResourceView: D3D12_INDIRECT_ARGUMENT_DESC_0_3 { RootParameterIndex: vertices },
            },
        },
        plain(if expanded { D3D12_INDIRECT_ARGUMENT_TYPE_DRAW } else { D3D12_INDIRECT_ARGUMENT_TYPE_DRAW_INDEXED }),
    ];
    let make = |args: &[D3D12_INDIRECT_ARGUMENT_DESC], stride| -> windows::core::Result<ID3D12CommandSignature> {
        let desc = D3D12_COMMAND_SIGNATURE_DESC {
            ByteStride: stride,
            NumArgumentDescs: args.len() as u32,
            pArgumentDescs: args.as_ptr(),
            NodeMask: 0,
        };
        let mut signature: Option<ID3D12CommandSignature> = None;
        // SAFETY: description points at live arguments.
        unsafe { device.CreateCommandSignature(&desc, root, &mut signature)? };
        signature.ok_or_else(windows::core::Error::empty)
    };
    Ok(Signatures { compute: make(&compute, COMPUTE_STRIDE)?, draw: make(&draw, draw_stride(expanded))? })
}

/// Where an indirect mesh dispatch's output goes in its scratch slice, and how many groups fit.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub(crate) struct Regions {
    pub(crate) capacity: u32,
    pub(crate) indices: u64,
    pub(crate) prims: u64,
    pub(crate) index_bytes: u64,
    pub(crate) bytes: u64,
}

pub(crate) fn regions(layout: &larp_shader::emit::MeshLayout) -> Regions {
    regions_for(layout, BYTES)
}

pub(crate) fn regions_for(layout: &larp_shader::emit::MeshLayout, budget: u64) -> Regions {
    let per_group: u64 = layout.bytes(1).iter().sum();
    let room = budget - 1024;
    let capacity = (room / per_group.max(1)).clamp(1, u64::from(u32::MAX)) as u32;
    let [v, i, p] = layout.bytes(capacity);
    let aligned = |n: u64| n.next_multiple_of(256);
    Regions {
        capacity,
        indices: aligned(v),
        prims: aligned(v) + aligned(i),
        index_bytes: i,
        bytes: aligned(v) + aligned(i) + p.max(16),
    }
}

/// The conversion pass's 16 root constants.
#[allow(clippy::too_many_arguments)]
pub(crate) fn plan(
    (records, stride, counted): (u32, u32, bool),
    layout: &larp_shader::emit::MeshLayout,
    regions: &Regions,
    expanded: bool,
    single: bool,
    data: u64,
    draws: u32,
    args_offset: u32,
    count_offset: u32,
) -> [u32; 16] {
    let split = |a: u64| [a as u32, (a >> 32) as u32];
    let [v, _, p] = layout.bytes(1);
    let [vl, vh] = split(data);
    let [il, ih] = split(data + regions.indices);
    let [pl, ph] = split(data + regions.prims);
    let flags = u32::from(counted) | (u32::from(expanded) << 1) | (u32::from(single) << 2);
    [
        records,
        stride,
        flags,
        regions.capacity,
        v as u32,
        layout.max_primitives,
        p as u32,
        draws,
        vl,
        vh,
        il,
        ih,
        pl,
        ph,
        args_offset,
        count_offset,
    ]
}

/// Binds the conversion compute root signature and PSO once before a batch of [`record_item`] calls.
pub(crate) fn bind_convert(list: &ID3D12GraphicsCommandList, c: &Convert) {
    // SAFETY: an open list; our root signature and pipeline.
    unsafe {
        list.SetComputeRootSignature(&c.root);
        list.SetPipelineState(&c.pso);
    }
}

/// Records one conversion compute dispatch on `list` (requires [`bind_convert`] first).
pub(crate) fn record_item(
    list: &ID3D12GraphicsCommandList,
    plan: &[u32; 16],
    args: u64,
    count: Option<u64>,
    commands: u64,
) {
    // SAFETY: an open list with `c.root` and `c.pso` bound and live buffers.
    unsafe {
        list.SetComputeRoot32BitConstants(0, 16, plan.as_ptr().cast(), 0);
        list.SetComputeRootShaderResourceView(1, args);
        list.SetComputeRootShaderResourceView(2, count.unwrap_or(args));
        list.SetComputeRootUnorderedAccessView(3, commands);
        list.Dispatch(1, 1, 1);
    }
}
