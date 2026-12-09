# Changes on `rt-off-freaky`

This document lists the specific changes and differences on the **`rt-off-freaky`** branch of **`larp-amd-rdna1`** compared to its upstream and merged source projects:

- **Merged performance base:** [freaky-larp-group/freaky-larp](https://gitlab.com/freaky-larp-group/freaky-larp) **`2.0.0`** (commit `abf32ef`), which continues [DekompileDisDih/larp-xmem](https://git.gtahub.st/github/DekompileDisDih--larp-xmem.git) **`1.6.1`** (`7312db6`) on top of **`larpcity/larp v1.3.0`** + **`release/linux-v1.2.3`** + AMD fixes.
- **Sibling branches:**
  - `rt-off-xmem` (based on `DekompileDisDih/larp-xmem 1.6.1`, commit `7312db6`).
  - `rt-off` (based on `iceboerg00/larp-amd amd-4.6.1`, commit `6b5c936`).
- **RDNA 1 compatibility concepts:** Adapted from `VIctory-RDNA1-Hybrid` / `VIctory-xmem` (Mode A no-RT shadow/ambient stand-in) and engineered for larp's DXIL translator and D3D12 command recorder.

---

## 1. Upstream Changes Added by `freaky-larp 2.0.0` (Differences vs. `rt-off-xmem`)

Compared to `rt-off-xmem` (`DekompileDisDih/larp-xmem 1.6.1`, `7312db6`), `rt-off-freaky` pulls in `freaky-larp 2.0.0` (`7312db6..abf32ef`):

- **Command-allocator idle cap & reset-age retirement (`crates/larp-gpu/src/allocators.rs`, commit `98825fe`):**
  - Adds `LARP_ALLOCATOR_FREE_CAP` (default `32` under Wine/Proton, `16` when `LARP_RAM_TRIM_FREE=1`, `64` on native Windows, `0` unlimited) to cap idle command allocators retained in `FREE`.
  - Adds `LARP_ALLOCATOR_MAX_RESETS` (default `1000` under Wine/Proton, `250` when `LARP_RAM_TRIM_FREE=1`, `0` disabled on native Windows) to retire and drop command allocators periodically so RADV/vkd3d-proton command-buffer IBs ("named by no pool" VRAM) cannot grow unbounded over long sessions.
  - Logs retired allocator counts in debug allocator stats.
- **Exclude color render targets from Wine+AMD alias pool (`crates/larp-gpu/src/poolheap.rs`, commit `98825fe`):**
  - Adds `LARP_ALIAS_NO_COLOR_RT` (default `true` on Wine/Proton + AMD, `false` elsewhere) to exclude `ALLOW_RENDER_TARGET` textures from the aliased heap pool, preventing RADV DCC / fast-clear metadata colored-speck artifacts across aliased color RTs while keeping aliasing active for depth targets, UAV textures, and buffers.
- **Launcher & release mirror updates (`linux/launcher/updater.py`, `docs/release-r2-radicle.md`, commits `e7ffa29`, `6b5be13`):**
  - Points the Linux GUI launcher updater to `freaky-larp`'s R2 release feed and adds R2 + Radicle release documentation.

---

## 2. RDNA 1 Compatibility Layer (Added over `freaky-larp 2.0.0`)

AMD RDNA 1 GPUs (GFX10.1 — RX 5700 XT, RX 5700, RX 5600 XT, RX 5500 XT) lack three hardware D3D12 features assumed by upstream `larp` and `freaky-larp`: **SM 6.6 Mesh Shaders**, **`SV_Barycentrics`**, and **DXR Tier 1.1 inline ray tracing**.

### Pillar 1 — Mesh-as-Compute + 3-Phase Batched Deferred Draw Execution
- **`crates/larp-shader/src/emit/mesh_vs.rs`** *(new)* & **`crates/larp-shader/src/emit/lower.rs`**:
  - Lowers Xbox Series mesh shaders to DXIL compute shaders + generated passthrough vertex shaders (`translate_mesh_as_compute`) with 128-bit aligned VMEM loads/stores (`mesh_out_store_at`, `mesh_out_store`, `mesh_group_id`) and synthetic-barycentric VS variants when paired with barycentric pixel shaders.
  - Preserves bitmask `emit_indices` while routing mesh-as-compute output into the staging buffer.
- **`crates/larp-gpu/src/mesh_indirect.rs`** *(new)*:
  - GPU compute converter translating Xbox indirect mesh dispatch arguments into host indirect compute + draw command buffers.
- **`crates/larp-gpu/src/host.rs`**:
  - Adds `MeshScratchPool` (`Data` 160 MiB / `Commands`), shared ring-buffer suballocation (`HostList::mesh_scratch`, `HostList::mesh_scratch_fits`), cursor reset in `HostList::clear()`, and `LARP_MESH_FALLBACK=1` override.
  - Replaces the hard startup exit in `require_shader_caps()` with an info log when `SV_Barycentrics` or SM 6.6 mesh shaders are absent.
- **`crates/larp-gpu/src/draw.rs`** & **`crates/larp-gpu/src/list.rs`**:
  - 3-phase batched mesh-draw execution (`Sent::capture` / `replay_captured`, `PendingMesh`, `flush_mesh_batch`) integrated with pipeline state deduplication (`cache_topology`, `cache_viewports`, `cache_scissors`, `cache_blend_factor`, `cache_stencil_ref`, `cache_depth_bounds`) and direct `emit_topology` restore after mesh batches.
- **`crates/larp-gpu/src/pipeline.rs`**, **`crates/larp-gpu/src/pipeline/host.rs`**, **`crates/larp-gpu/src/shader_cache.rs`**:
  - Dual-PSO (`compute` + `draw`) `MeshFallback` pipelines with disk caching (`MFB2` format) aligned to the 66-byte `KEYED` header with a release `assert_eq!` guard.

### Pillar 2 — `SV_Barycentrics` & Weighted Interpolation Fallback
- **`crates/larp-shader/src/emit/bary_gs.rs`** *(new)*, **`crates/larp-shader/src/emit/lower.rs`**, **`crates/larp-shader/src/emit/rect.rs`**, **`crates/larp-shader/src/emit/container.rs`**, **`crates/larp-shader/src/emit/shader.rs`**:
  - Probes `OPTIONS3::BarycentricsSupported` (`LARP_HOST_BARYCENTRICS=0|1` overrides), hashes it in `shader_cache.rs`, and defaults `LARP_BARY_APPROX` on for non-barycentric GPUs (`LARP_BARY_APPROX=0` overrides), matching `LARP_BARY` register rows across VS/GS/PS (including `SV_IsFrontFace`) and integrating with `with_rect_fallback`.

### Pillar 3 — No-RT Mode A Lighting, Reflections & Indoor Haze
- **`shaders/replace/trace_shadow_rays.hlsli`** & the 5 **`CS_TraceShadowRays_*`** shaders (`002e93a6cc2aa355`, `07c93bfb77fecebb`, `0e64f14fae060d04`, `96ccb14ef981fd85`, `dbdbf36298727135`):
  - `#ifdef LARP_NO_RT` miss-only path preserving direct indoor lighting and local-light shadow masks without DXR 1.1.
- **`crates/larp-gpu/build.rs`** & **`crates/larp-gpu/src/shader_replace.rs`**:
  - Compiles and embeds **both 1M (`1000000u`) and 2M (`2097152u`)** `-DLARP_NO_RT=1` DXIL variants of the 5 shadow-ray replacement shaders, plus Windows Kits `dxc.exe` auto-discovery.
- **`crates/larp-gpu/src/ambient.rs`** *(new)* & 9 hooks in **`crates/larp-gpu/src/draw.rs`**:
  - Screen-space ambient GI, reflection-miss, sky-probe, and volumetric haze stand-in with LDS-tiled Wave64 irradiance gather and asymmetric slow-decay room memory (350 ms up / ~4 s down, 12×/24× scene-cut snap, 60% indirect bounce floor, 0.025 dark-corner floor, 50% reflection floor).
- **`crates/larp-gpu/src/bvh.rs`**, **`crates/larp-gpu/src/memory.rs`**, **`crates/larp-gpu/src/host.rs`**, **`crates/larp-shader/src/emit/sites.rs`**:
  - Zero-stall `memory::empty_ready()` path for unbuilt RT BVH walkers, RT-site skip when `!host_raytracing_supported()`, and non-exiting `require_ray_queries()` so `LARP_ALLOW_NO_RT=1` is not needed.

### Pillar 4 — FSR 3.1.6 AA, 8 GB VRAM Protection & F9 Overlay
- **`crates/larp-gpu/src/ffx.rs`**: Fixes `DEPTH_TARGET` / `STENCIL_TARGET` usage flags for typeless depth formats passed to FSR 3.1.6.
- **`crates/larp-hle/src/settings.rs`** & **`crates/larp-game/src/settings.rs`**: Adds `ultra quality` (`0.77`) upscaler preset.
- **`crates/larp-gpu/src/mips.rs`**: Auto-caps kept texture mip levels at `512 MiB` on `<= 8 GiB` VRAM GPUs (`LARP_KEPT_MIPS_MB=off` disables).
- **`crates/larp-gpu/src/overlay/perf.rs`**, **`crates/larp-gpu/src/dlss.rs`**, **`crates/larp-gpu/src/host.rs`**: Adds `Res` (`render -> output`) and `Upscale` (`FSR 3.1.6 <mode>`) rows to the `F9` overlay.
- **`version.toml`**: Branch provenance manifest for manual release packaging.

---

## 3. Inherited from `larp-xmem 1.6.1` & `larpcity/larp v1.3.0` (Differences vs. `rt-off`)

- **`larpcity/larp v1.3.0`** + `release/linux-v1.2.3` base (`mimalloc 0.1.52`, CFG simplification `#3758`, bitcast float phi `#3883`, `WaitOnAddress` `#4477`, `heap_buffers` span cache `#4178`, D3D12MA TLSF fast-reject, mip lock release, async allocator leak fix).
- **Surgical native Rust recompilation (`crates/larp-recomp`, 52 hot CPU functions, `LARP_RECOMP=1`).**
- **ReBAR `GPU_UPLOAD` direct-write graphics heap (`LARP_REBAR_FED_HEAP=1`), off-thread `mips_send` & `tex_send` recording, coalesced `ExecuteCommandLists`, AVX2 + BMI2 BCPack/BC7 decoder, DirectStorage read merging.**
- **RADV hardware SDMA transfer queue (`LARP_RADV_TRANSFER_QUEUE=1`), true `COMPUTE` async compute (`LARP_ASYNC_COMPUTE=1`), 2M AMD descriptor heap.**
- **Engine & QoL:** Dynamic weather fix, 1st/3rd-person FOV sliders, Post-FX toggles (vignette, motion blur, film grain, lens flares, HDR), F12 PNG screenshots, `FfxFrameInterpolationSwapChain`, XeFG 2x–4x + XeLL, Linux GUI launcher (`linux/`).

---

## 4. Summary Comparison Across All Three Branches

| Area | `rt-off` | `rt-off-xmem` | `rt-off-freaky` *(this branch)* |
|---|---|---|---|
| **Upstream Base** | `iceboerg00/larp-amd` (`4.6.1` / `larp 1.2`) | `DekompileDisDih/larp-xmem` (`1.6.1` / `larp 1.3.0`) | `freaky-larp-group/freaky-larp` (`2.0.0` / `larp 1.3.0`) |
| **RDNA 1 Pillars 1–4** | Full | Full (+ 1M & 2M no-RT shadow shaders) | Full (+ 1M & 2M no-RT shadow shaders) |
| **`mimalloc`, `larp-recomp`, ReBAR Heap, AVX2 BCPack, Async Tex/Mip, RADV SDMA** | No | Yes | Yes |
| **Wine+AMD Idle Allocator Cap/Retirement (`allocators.rs`) & Color-RT Alias Exclusion (`poolheap.rs`)** | No | No | **Yes (`98825fe`)** |
| **AMD Windows RX 6000 / Adrenalin Suite (`amdgen`, Anti-Lag 2)** | Full `larp-amd 4.6.1` | `larp-xmem` Linux/RADV stack | `freaky-larp` Linux/RADV stack |
| **Dynamic Weather, FOV Sliders, Post-FX Toggles, F12 PNG, Linux Launcher** | No | Yes | Yes (with R2 updater URL) |
