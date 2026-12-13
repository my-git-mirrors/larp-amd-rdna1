# Branch Changes — `rt-off-vodka`

This branch of **`larp-amd-rdna1`** is based on **[skuza-oss/vodka](https://github.com/skuza-oss/vodka)** (`v0.7.0+`, `1891845`, GPL-3.0-or-later), with AMD/RADV fixes ported from **[VGLALALA/vodka-rdna](https://github.com/VGLALALA/vodka-rdna)** (`v1.3.0..098203d`, GPL-3.0-or-later), and adds the full **4-pillar AMD RDNA 1 (RX 5000 series) no-RT compatibility layer** plus Windows RDNA 1 `0x887A0006` GPU-hang fixes.

---

## Why `skuza-oss/vodka` `v0.7.0` + `VGLALALA/vodka-rdna` `v1.3.0..v1.3.1`?

- **`skuza-oss/vodka` `v0.7.0`** already incorporates `VGLALALA/vodka-rdna` up to `v1.2.3` (`e096f26`), ships all 184 `shaders/replace/` HLSL sources (required to compile the 5 embedded `-DLARP_NO_RT=1` shadow shaders from source), and includes VODKA `0.6.2`–`0.7.0` improvements (aiming zoom hitch fix, background saves, first-person FOV, Tequila `v0.2.0` CPU/shadow optimizations, smaller texture memory blocks under tight VRAM, `residency.rs`, `ownedslab.rs`, `detile_gpu.rs`, native DoF toggle, and Linux CLI support).
- **`VGLALALA/vodka-rdna` `v1.3.0..v1.3.1`** added four high-value AMD/RADV fixes after `v1.2.3` that `skuza-oss/vodka v0.7.0` had not yet pulled — all four are ported here:
  - `91aa79c` — Disable `FAST_FP` / `FAST_MUL_LEGACY` on AMD hosts by default (`LARP_AMD_FAST_FP=1` re-enables) to prevent fast-math NaN/Inf black shadow patches.
  - `6b35050` — Negated conditional branch fold, `R32_UINT` shadow-tile classifier flags on AMD (`LARP_CLASSIFIER_UINT`), and `ALLOW_COMPACTION` preserved on non-NVIDIA TLAS/BLAS updates.
  - `50865a8` — RADV wave64 facial animation fix (`half_sum` masked binary16 wave sums + `0aa7934094794dbf` heap-limit guard; adapted from `larpcity/larp` PRs #183 & #5459).
  - `1d86ea3` — `slotfree` release-build descriptor hold (`larp-amd` PR #209) + `t255` (`SLOT_STRIDE_CBV`) guarded buffer/CBV loads, repeated-branch fold (`larp-amd` PR #1026), and RDNA 2 glass prepass exclusion (`cad3ecfdcdcf2a7d` restricted to RDNA 3).
  - `e48536b` (`v1.3.3`) — `AMD_UNSAFE_KILLS_GO_ON` exclusions (5 known AMD Windows `0x887A0006` pixel programs + RDNA 1 DRED pixel programs `19acd330dacc8f32` and `398971d1222d8f95`) and `!host_is_amd()` guard in `split_join` to avoid `amdxc64` compiler crashes and world-entry device removals.
  - `098203d` (`#78`) — Drop replaced `ownedslab` `ID3D12Heap` objects outside the `SLABS`/`SHARED` mutex (`place_with_gone`), plus `LARP_COPY_SLAB` opt-out (`skuza-oss/vodka` `11a5c0c`).

---

## 1. AMD RDNA 1 Compatibility Layer (4 Pillars)

AMD RDNA 1 GPUs (GFX10.1 — RX 5700 XT, RX 5700, RX 5600 XT, RX 5500 XT) lack **SM 6.6 Mesh Shaders**, **`SV_Barycentrics`**, and **DXR Tier 1.1 (inline ray tracing)**. `rt-off-vodka` bridges all three automatically while leaving native hardware paths untouched on RDNA 2 / 3 / 4, NVIDIA, and Intel GPUs:

### Pillar 1 — Mesh-as-Compute + 3-Phase Batched Deferred Draw Execution
- **`crates/larp-shader/src/emit/mesh_vs.rs`**, **`lower.rs`**, **`shader.rs`**, **`mod.rs`**: Lowers console mesh shaders to compute shaders (`lower_mesh_as_compute`) writing 128-bit aligned vertex/index/primitive outputs into `MESH_OUT_SPACE` (`u0`–`u2`), paired with a synthesized passthrough vertex shader reading `t0`–`t2`.
- **`crates/larp-gpu/src/mesh_indirect.rs`**, **`host.rs`**: Shared 160 MiB device-local `MeshScratchPool` ring buffer + GPU indirect command conversion shader (64-byte single-record fast path & multi-record path).
- **`crates/larp-gpu/src/pipeline.rs`**, **`pipeline/host.rs`**, **`shader_cache.rs`**: `MFB2` mesh-fallback shader cache, `MeshFallback` PSO pair (`compute` + `draw` with `MESH_COMPUTE_SPACES` register-space shift and `both_use_sys_srv` disabled when shifted), `quad_mask_stage` support for mesh-fallback VS DXIL.
- **`crates/larp-gpu/src/draw.rs`**, **`list.rs`**: 3-phase batched deferred execution (`PendingMesh`, `flush_mesh_batch`, `ensure_heaps`, `bind_stage`) running all indirect conversions → 1 barrier → all mesh CS dispatches → 1 barrier → all graphics draws in a single uninterrupted render pass (with `flush_replay` before Phase 3).

### Pillar 2 — `SV_Barycentrics` & Weighted Interpolation Fallback
- **`crates/larp-gpu/src/host.rs`**: Probes `D3D12_OPTIONS3::BarycentricsSupported` (`LARP_HOST_BARYCENTRICS=0/1` overrides) and logs `bary_approx`.
- **`crates/larp-shader/src/emit/bary_gs.rs`**, **`rect.rs`**, **`lower.rs`**, **`container.rs`**, **`lib.rs`**: Defaults `LARP_BARY_APPROX=1` on non-barycentric GPUs (`(1/3, 1/3)` fast path); supports exact `LARP_BARY` geometry-shader synthesis (`bary_list_gs`, `rect_list_gs`) and expanded mesh-fallback VS when `LARP_BARY_APPROX=0`.

### Pillar 3 — No-RT Mode A Lighting, Reflections & Shadow Shaders
- **`shaders/replace/trace_shadow_rays.hlsli`** & the 5 **`CS_TraceShadowRays_*`** HLSL shaders (`002e93a6cc2aa355`, `07c93bfb77fecebb`, `0e64f14fae060d04`, `96ccb14ef981fd85`, `dbdbf36298727135`): Adds `#ifdef LARP_NO_RT` miss-only path so local-light shadow masks write unshadowed `1.0` instead of pitch black.
- **`crates/larp-gpu/build.rs`**, **`shader_replace.rs`**: Compiles and embeds all 5 `-DLARP_NO_RT=1` DXILs at build time and serves them automatically whenever `!host_raytracing_supported()`.
- **`crates/larp-gpu/src/ambient.rs`**, **`draw.rs`**, **`descriptor/host.rs`**: Screen-space ambient GI, reflection-miss, sky-probe, and volumetric haze stand-in hooks (`Role::Resolve`, `Radiance`, `Air`, `Alpha`, `Reflected`, `ReflectedIn`, `ReflectedAlpha`, `Miss`, `ScreenHits`) with `camera_depth_at`.
- **`crates/larp-gpu/src/bvh.rs`**, **`memory.rs`**, **`larp-shader/src/emit/sites.rs`**: Disables structure views and uses zero-stall `memory::empty_ready()` when DXR Tier 1.1 is absent.

### Pillar 4 — Cross-Compile & FSR Fixes
- **`crates/larp-gpu/src/ffx.rs`**: Fixes typeless depth/stencil usage flags passed to FidelityFX / FSR 3.1.6.
- **`crates/larp-opus/build.rs`**: Checks `is_like_msvc()` so Linux `clang` + MSVC sysroot cross-builds pass `-mavx2 -mfma -mavx` instead of `/arch:AVX2`.

---

## 2. Credits & License

Licensed under **GPL-3.0-or-later**.
- **[skuza-oss/vodka](https://github.com/skuza-oss/vodka)** (`v0.7.0`) — upstream base for `rt-off-vodka`.
- **[VGLALALA/vodka-rdna](https://github.com/VGLALALA/vodka-rdna)** (`v1.3.1`) & **lucasreis1** — AMD/RADV fixes (`91aa79c`, `6b35050`, `50865a8`, `1d86ea3`).
- **[iceboerg00/larp-amd](https://github.com/iceboerg00/larp-amd)**, **[larpcity/larp](https://github.com/larpcity/larp)**, and **VIctory-RDNA1-Hybrid** — upstream layer & no-RT concepts.
