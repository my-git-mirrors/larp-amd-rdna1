# Changes on `rt-off`

This document lists the specific changes and differences on the **`rt-off`** branch of **`larp-amd-rdna1`** compared to its upstream base and ported/merged projects:

- **Direct upstream base:** [iceboerg00/larp-amd](https://github.com/iceboerg00/larp-amd) **`amd-4.7.3`** (commit `3b762b7`), based on `larp 1.3`.
- **Ported / adapted concepts:** Mode A no-RT shadow-ray replacement & screen-space ambient/reflection/haze stand-in adapted from `VIctory-RDNA1-Hybrid` / `VIctory-xmem` and redesigned for `larp-amd`'s DXIL emitter, D3D12 command recorder, and Wave64 RDNA 1 GPU execution.
- **Sibling active branches:** `rt-off-freaky` (`freaky-larp 3.0.6`) and `rt-off-vodka` (`skuza-oss/vodka 0.7.3` + `VGLALALA/vodka-rdna 1.4.1-pre.2`).

---

## 1. Changes Over Upstream `iceboerg00/larp-amd` (`amd-4.7.3`, `3b762b7`)

AMD RDNA 1 GPUs (GFX10.1 — RX 5700 XT, RX 5700, RX 5600 XT, RX 5500 XT) lack three hardware D3D12 capabilities required by Xbox Series titles: **SM 6.6 Mesh Shaders**, **`SV_Barycentrics`**, and **DXR Tier 1.1 inline ray tracing**. `rt-off` bridges all three automatically while leaving RDNA 2 / 3 / 4, NVIDIA, and Intel GPUs on their native hardware paths.

### Pillar 1 — Mesh-as-Compute + 3-Phase Batched Deferred Draw Execution
- **`crates/larp-shader/src/emit/mesh_vs.rs`** *(new)*, **`crates/larp-shader/src/emit/lower.rs`**, **`crates/larp-shader/src/emit/mod.rs`**, **`crates/larp-shader/src/emit/shader.rs`**:
  - Lowers Xbox Series mesh shaders to DXIL compute shaders + generated passthrough vertex shaders (`translate_mesh_as_compute`) with 128-bit aligned VMEM loads/stores (`mesh_out_store_at`, `mesh_out_store`, `mesh_group_id`), forces `MeshExact::Off` when lowering mesh-as-compute (preventing both Mesa ACO `@set_vertex_and_primitive_count` aborts on Linux and Windows `amdxc64.dll+0x7da44a` `0xc0000005` shader compiler crashes / 12-worker pipeline deadlocks), and emits a custom synthetic-barycentric vertex shader variant when the paired pixel shader uses `SV_Barycentrics`.
- **`crates/larp-gpu/src/mesh_indirect.rs`** *(new)*:
  - GPU compute converter translating Xbox indirect mesh dispatch arguments into host indirect compute + draw command buffers.
- **`crates/larp-gpu/src/host.rs`**:
  - Adds `MeshScratchPool` (`Data` 160 MiB / `Commands`), shared ring-buffer suballocation (`HostList::mesh_scratch`, `HostList::mesh_scratch_fits`), automatic cursor reset in `HostList::clear()`, `LARP_MESH_FALLBACK=1` override in `Host::mesh_shaders()`, and enables `rdna2` workarounds on non-mesh AMD GPUs (`!hw_mesh`).
- **`crates/larp-gpu/src/draw.rs`** & **`crates/larp-gpu/src/list.rs`**:
  - Implements 3-phase batched deferred mesh-draw execution (`Sent::capture` / `replay_captured`, `PendingMesh`, `flush_mesh_batch`):
    1. Batched indirect argument conversion under one PSO bind + one barrier.
    2. Back-to-back mesh-as-compute dispatches + one `COMPUTE -> VERTEX|INDEX` barrier.
    3. Back-to-back graphics draws inside an uninterrupted render pass.
  - Uses a stack array in `ensure_heaps`, passes a live `list_ctx` in `capture_stage`/`bind_stage` so deferred mesh draws always resolve descriptor tables, and flushes pending mesh batches before non-mesh draws, dispatches, barriers, copies, clears, and list close.
- **`crates/larp-gpu/src/pipeline.rs`**, **`crates/larp-gpu/src/pipeline/host.rs`**, **`crates/larp-gpu/src/shader_cache.rs`**:
  - Builds and caches dual-PSO (`compute` + `draw`) `MeshFallback` pipelines on disk (`TranslateMeshFallback`, `MFB2` format) with a release `assert_eq!` guard verifying `KEYED` byte alignment.

### Pillar 2 — `SV_Barycentrics` & Weighted Interpolation Fallback
- **`crates/larp-shader/src/emit/bary_gs.rs`** *(new)*, **`crates/larp-shader/src/emit/lower.rs`**, **`crates/larp-shader/src/emit/rect.rs`**, **`crates/larp-shader/src/emit/container.rs`**, **`crates/larp-shader/src/emit/shader.rs`**, **`crates/larp-shader/src/lib.rs`**:
  - Probes `D3D12_FEATURE_DATA_D3D12_OPTIONS3::BarycentricsSupported` (`LARP_HOST_BARYCENTRICS=0|1` overrides) and hashes the result in `shader_cache.rs` (`host_values`).
  - Defaults `LARP_BARY_APPROX` on when hardware barycentrics are unavailable (`LARP_BARY_APPROX=0` overrides), matching `LARP_BARY` register rows across VS/GS/PS (including `SV_IsFrontFace`) and routing weighted-barycentric pixel shaders through `bary_gs.rs` or weighted-interpolation fallback.
  - Integrates `bary_gs` cleanly with `with_rect_fallback` in `pipeline/host.rs`.

### Pillar 3 — No-RT Mode A Lighting, Reflections & Indoor Haze
- **`shaders/replace/trace_shadow_rays.hlsli`** & the 5 **`CS_TraceShadowRays_*`** shaders (`002e93a6cc2aa355`, `07c93bfb77fecebb`, `0e64f14fae060d04`, `96ccb14ef981fd85`, `dbdbf36298727135`):
  - Adds `#ifdef LARP_NO_RT` miss-only path (skipping `TraceRayInline` while preserving light attenuation, local-light shadow masks, and direct indoor illumination).
- **`crates/larp-gpu/build.rs`** & **`crates/larp-gpu/src/shader_replace.rs`**:
  - Compiles and embeds `-DLARP_NO_RT=1` DXIL variants of the 5 shadow-ray replacement shaders directly into `larp.exe`, automatically selected when `!host_raytracing_supported()`.
  - Filters out RT-only and barycentric-only disk replacement shaders (`requires_rt`, `requires_barycentrics`) on GPUs lacking those features.
  - Adds Windows Kits `dxc.exe` auto-discovery in `build.rs` for Windows CI and local builds.
- **`crates/larp-gpu/src/ambient.rs`** *(new)*, **`crates/larp-gpu/src/lib.rs`**, & 9 hooks in **`crates/larp-gpu/src/draw.rs`**:
  - Screen-space ambient GI, reflection-miss, sky-probe, and volumetric haze stand-in when DXR Tier 1.1 is unavailable:
    - LDS-tiled Wave64 irradiance gather (replaces expensive per-pixel 25-tap gather).
    - Bright-weighted room irradiance mean with asymmetric EMA room memory (~350 ms brighten, ~4 s fade, 12×/24× scene-cut snap), 60% indirect room bounce floor, 0.025 dark-corner floor, and 50% reflection floor so turning away from indoor lights remains naturally lit instead of going dark.
- **`crates/larp-gpu/src/bvh.rs`**, **`crates/larp-gpu/src/memory.rs`**, **`crates/larp-gpu/src/descriptor/host.rs`**, **`crates/larp-shader/src/emit/sites.rs`**:
  - Adds zero-stall `memory::empty_ready()` path for unbuilt RT BVH walkers.
  - Skips RT-only shader-site substitutions when `!host_raytracing_supported()`.

### Pillar 4 — FSR 3.1.6 AA, 8 GB VRAM Auto-Cap, F9 Overlay & Release Automation
- **`crates/larp-gpu/src/ffx.rs`**:
  - Fixes `DEPTH_TARGET` / `STENCIL_TARGET` usage flags for typeless depth formats passed to FidelityFX / FSR 3.1.6.
- **`crates/larp-hle/src/settings.rs`** & **`crates/larp-game/src/settings.rs`**:
  - Adds `ultra quality` (`0.77`) upscaler preset alongside `native`, `quality`, `balanced`, `performance`, and `ultra performance`.
- **`crates/larp-gpu/src/mips.rs`**:
  - Auto-caps kept texture mip levels at `512 MiB` on GPUs with `<= 8 GiB` dedicated VRAM (`LARP_KEPT_MIPS_MB=off` disables) to prevent PCIe shared-RAM spill on 8 GB RX 5700 / 5700 XT cards.
- **`crates/larp-gpu/src/overlay/perf.rs`**, **`crates/larp-gpu/src/dlss.rs`**, **`crates/larp-gpu/src/host.rs`**:
  - Adds `Res` (`render -> output`) and `Upscale` (`FSR 3.1.6 <mode>`) rows to the `F9` performance overlay.
- **`version.toml`**, **`AGENTS.md`**, **`README.md`**, **`CHANGELOG.md`**:
  - Adds branch provenance manifest (`version.toml`) for manual single-tag release packaging, agent upstream-update & versioning guide (`AGENTS.md`), RDNA 1 documentation + hardware test table, and per-commit changelog from `2026.12.06-amd-4.3-test1` onwards.

### Ported from [MrEikka/jaxe](https://git.gtahub.st/MrEikka/jaxe) (GPL-3.0-or-later)
- **`crates/larp-gpu/src/memory_saver.rs`**, **`host.rs`**: Automatically shortens idle system-RAM shadow eviction timeouts (`[5s, 3s, 2s]`) on PCs with ≤24 GiB installed RAM (`LARP_MEMORY_SAVER=auto|1|0`).
- **`crates/larp-gpu/src/nodof.rs`**, **`pipeline.rs`**: Optional GFX10 binary circle-of-confusion clamp patch (`LARP_DOF=off` / `LARP_NO_DOF=1`; stock DoF kept on by default) to disable depth-of-field blur cleanly for extra FPS.
- *(Note: `residency.rs`, `ownedslab.rs`, kept-mip VRAM capping, and display keep-awake are now provided natively by upstream `amd-4.7.3`.)*

### RDNA 1 device-removal hardening & GFX10.1 driver-guided optimizations
- **`crates/larp-shader/src/emit/mod.rs`**: Adds pixel programs `398971d1222d8f95` (DRED: indirect mesh draw, command 275 of 385), `19acd330dacc8f32` (learned on a second RX 5700 XT PC), `4cde906781d9b043` (DRED: direct mesh draw, list 28 command 316 of 502), and `3847458f4cebb0ba` (DRED: indirect mesh draw, list 25 command 77 of 139) to `DEFAULT_NO_LIVE_QUADS`, so they translate in the safer form from the first start instead of hanging once to learn it.
- **`crates/larp-gpu/src/shader_cache.rs`**: Calls `sync_all()` when appending to `no-live-quads-learned.txt` in `learn_from_removal()` so newly learned pixel hashes survive Windows hard TDR reboots.
- **`crates/larp-gpu/src/mesh_indirect.rs`** & **`crates/larp-gpu/src/host.rs`**: Sets `ThreadGroupCountY/Z = 0` and `InstanceCount = 0` when `groups == 0` in both single-record and multi-record indirect mesh converters (avoiding GFX10 zero-count consecutive draw hangs), and aligns `MeshScratchPool::Commands` / `SINGLE_CMD_BYTES` to `256` bytes (`512 KiB` ring) so consecutive indirect mesh slots never share a 128-byte GFX10 L2 cache line.
- **`crates/larp-gpu/src/draw.rs`**: Always emits the whole-buffer D3D12 Enhanced Barrier transitions back to `UNORDERED_ACCESS` on `cmd_buf` before Phase 1 and `data` before Phase 2 in `flush_mesh_batch` (even on non-wrapping batches), calls `list.note_gpu_work()` and `list.bump_indirect_epoch()`, and uses lock-free `keep_unk` / `noted_pipelines` batching.
- **`crates/larp-gpu/src/ambient.rs`**: Upgrades `keep` and `place` compute passes from `[numthreads(8, 4, 1)]` (`Dispatch(4, 5, 1)`) to `[numthreads(8, 8, 1)]` (`Dispatch(4, 3, 1)`), eliminating 50% idle lanes per Wave64 wavefront on GFX10 (40% fewer waves launched).
- **`crates/larp-gpu/src/ownedslab.rs`**: Drops replaced `ID3D12Heap` objects outside the `SLABS`/`SHARED` mutex (`place_with_gone`, ported from `larpcity/larp` #6276 / `VGLALALA/vodka-rdna` #78) and adds `LARP_COPY_SLAB` opt-out (`skuza-oss/vodka` #1634).

---

## 2. Preserved from Upstream `iceboerg00/larp-amd` (`amd-4.7.3`)

All upstream `larp-amd 4.7.3` (`3b762b7`) features remain intact on `rt-off`:
- New `larp 1.3` graphics layer & shader translator (`bitcode/loops.rs`, `by_hash/code.rs`, `larp-deflate`, `larp-opus`, `mimalloc`, `ownedslab.rs`, `residency.rs`, `texevents.rs`, `framewarp.rs`, native display keep-awake, low-memory pipeline build fix).
- `amd-4.7.1` fix keeping AMD `first-lane` reads and non-uniform heap handle marks intact through the new translator clean-up (fixes RX 6000 / RDNA world-entry device-removed page faults).
- Linux/Wine/RADV `LARP_NO_LIVE_QUADS=0` default on AMD (fixes coloured spots on lights/glass under RADV).
- Automatic game TAA bypass under FSR (`LARP_UPSCALER_TAA`) and auto-lowered stream budget on `< 10 GiB` VRAM cards.
- AMD Windows RX 6000 / Adrenalin workarounds (`amdgen`, `LARP_HEAP_FIRST_LANE`, `LARP_HEAP_NONUNIFORM`, BVH atomic fences), AMD Anti-Lag 2, FSR & XeSS frame generation, and Hor+ ultrawide.

---

## 3. Summary Comparison: `rt-off` vs. `rt-off-freaky` vs. `rt-off-vodka`

| Area | `rt-off` *(this branch)* | `rt-off-freaky` | `rt-off-vodka` |
|---|---|---|---|
| **Upstream Base** | `iceboerg00/larp-amd` (`amd-4.7.3` / `larp 1.3`) | `freaky-larp-group/freaky-larp` (`3.0.6` / `larp 1.3`) | `skuza-oss/vodka` (`0.7.3` / `larp 1.3`) + `VGLALALA/vodka-rdna` (`1.4.1-pre.2`) |
| **RDNA 1 Pillars 1–4** | Full | Full (+ 1M & 2M embedded no-RT shadow shaders) | Full (+ promoted-binding mesh-fallback root layout & `VSH5` cache) |
| **`MrEikka/jaxe` 8 GB VRAM/RAM/DoF Ports** | `memory_saver`, `nodof` (`residency`, `ownedslab`, display keep-awake upstream) | `copyheaps`, `memory_saver`, `nodof`, `display_awake` (`residency`, `ownedslab` upstream) | `memory_saver`, `nodof` (`residency`, `ownedslab`, tight-budget slab slack upstream/vodka-rdna) |
| **AMD Windows RX 5000/6000 / Adrenalin Suite (`amdgen`, Anti-Lag 2)** | Full `larp-amd 4.7.3` suite | `freaky-larp` Linux/RADV-focused AMD stack | `vodka 0.7.3` + `vodka-rdna` AMD/RDNA fixes |
| **Native CPU Recomp (`larp-recomp`), ReBAR `GPU_UPLOAD`, RADV SDMA, Dynamic Weather / FOV / Photo Mode** | Not included (`mimalloc` included upstream) | Included from `freaky-larp 3.0.6` | Not included (`mimalloc`, `fast-bcpack 0.2.0` included upstream) |
