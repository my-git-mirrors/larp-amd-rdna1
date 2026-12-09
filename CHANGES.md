# Changes on `rt-off-xmem`

This document lists the specific changes and differences on the **`rt-off-xmem`** branch of **`larp-amd-rdna1`** compared to its upstream and merged source projects:

- **Merged performance base:** [DekompileDisDih/larp-xmem](https://git.gtahub.st/github/DekompileDisDih--larp-xmem.git) **`1.6.1`** (commit `7312db6`), itself built on **`larpcity/larp v1.3.0`** + **`release/linux-v1.2.3`** + AMD fixes.
- **Sibling branch:** `rt-off` (based on [iceboerg00/larp-amd](https://github.com/iceboerg00/larp-amd) `amd-4.6.1`, commit `6b5c936`).
- **RDNA 1 compatibility concepts:** Adapted from `VIctory-RDNA1-Hybrid` / `VIctory-xmem` (Mode A no-RT shadow/ambient stand-in) and engineered for larp's DXIL translator and D3D12 command recorder.

---

## 1. RDNA 1 Compatibility Layer (Added over `DekompileDisDih/larp-xmem 1.6.1`)

AMD RDNA 1 GPUs (GFX10.1 — RX 5700 XT, RX 5700, RX 5600 XT, RX 5500 XT) lack three hardware D3D12 features assumed by upstream `larp` and `larp-xmem`: **SM 6.6 Mesh Shaders**, **`SV_Barycentrics`**, and **DXR Tier 1.1 inline ray tracing**.

### Pillar 1 — Mesh-as-Compute + 3-Phase Batched Deferred Draw Execution
- **`crates/larp-shader/src/emit/mesh_vs.rs`** *(new)* & **`crates/larp-shader/src/emit/lower.rs`**:
  - Lowers Xbox Series mesh shaders to DXIL compute shaders + generated passthrough vertex shaders (`translate_mesh_as_compute`) using 128-bit aligned VMEM loads/stores (`mesh_out_store_at`, `mesh_out_store`, `mesh_group_id`) and a custom synthetic-barycentric VS variant when the paired PS requires `SV_Barycentrics`.
  - Preserves `larp-xmem`'s bitmask `emit_indices` primitive-index path while routing mesh-as-compute output into the vertex/index staging buffer.
- **`crates/larp-gpu/src/mesh_indirect.rs`** *(new)*:
  - GPU compute converter translating Xbox indirect mesh dispatch arguments into host indirect compute + draw command buffers.
- **`crates/larp-gpu/src/host.rs`**:
  - Adds `MeshScratchPool` (`Data` 160 MiB / `Commands`), shared ring-buffer suballocation (`HostList::mesh_scratch`, `HostList::mesh_scratch_fits`), automatic cursor reset in `HostList::clear()`, and `LARP_MESH_FALLBACK=1` override in `Host::mesh_shaders()`.
  - Replaces the hard startup exit in `require_shader_caps()` with an info log when `SV_Barycentrics` or SM 6.6 mesh shaders are absent, allowing RDNA 1 GPUs to boot into software fallbacks automatically.
- **`crates/larp-gpu/src/draw.rs`** & **`crates/larp-gpu/src/list.rs`**:
  - Implements 3-phase batched mesh-draw execution (`Sent::capture` / `replay_captured`, `PendingMesh`, `flush_mesh_batch`):
    1. Batched indirect argument conversion under a single PSO bind + one barrier.
    2. All mesh-as-compute dispatches back-to-back + one `COMPUTE -> VERTEX|INDEX` barrier.
    3. All graphics draws back-to-back inside an uninterrupted render pass.
  - Integrates `flush_mesh_batch` with `larp-xmem`'s state-change deduplication (`cache_topology`, `cache_viewports`, `cache_scissors`, `cache_blend_factor`, `cache_stencil_ref`, `cache_depth_bounds`) so redundant state calls do not break active mesh batches.
  - Uses a stack array in `ensure_heaps` and flushes pending mesh batches before non-mesh draws, dispatches, barriers, copies, clears, and list close.
- **`crates/larp-gpu/src/pipeline.rs`**, **`crates/larp-gpu/src/pipeline/host.rs`**, **`crates/larp-gpu/src/shader_cache.rs`**:
  - Builds and caches dual-PSO (`compute` + `draw`) `MeshFallback` pipelines with disk caching (`TranslateMeshFallback`, `MFB2` format).
  - Aligns `cached_mesh_fallback` key header to `larp-xmem`'s 66-byte `KEYED` layout (`32 + 1 + 1 + 32`) with a release `assert_eq!` guard so disk cache reads never drop mesh shaders.

### Pillar 2 — `SV_Barycentrics` & Weighted Interpolation Fallback
- **`crates/larp-shader/src/emit/bary_gs.rs`** *(new)*, **`crates/larp-shader/src/emit/lower.rs`**, **`crates/larp-shader/src/emit/rect.rs`**, **`crates/larp-shader/src/emit/container.rs`**, **`crates/larp-shader/src/emit/shader.rs`**:
  - Probes `D3D12_FEATURE_DATA_D3D12_OPTIONS3::BarycentricsSupported` (overridable via `LARP_HOST_BARYCENTRICS=0|1`) and hashes it into the shader cache key.
  - Automatically defaults `LARP_BARY_APPROX` on when hardware barycentrics are absent (overridable via `LARP_BARY_APPROX=0`), replacing `SV_Barycentrics` / `attributeAtVertex` with weighted interpolation or a generated barycentric geometry shader (`bary_gs.rs`) that matches `LARP_BARY` register rows across VS/GS/PS (including `SV_IsFrontFace`).
  - Integrates `bary_gs` cleanly with `with_rect_fallback` in `pipeline/host.rs`.

### Pillar 3 — No-RT Mode A Lighting, Reflections & Indoor Haze
- **`shaders/replace/trace_shadow_rays.hlsli`** & the 5 **`CS_TraceShadowRays_*`** shaders (`002e93a6cc2aa355`, `07c93bfb77fecebb`, `0e64f14fae060d04`, `96ccb14ef981fd85`, `dbdbf36298727135`):
  - Adds `#ifdef LARP_NO_RT` miss-only path (skipping `TraceRayInline` while preserving light attenuation, local light masks, and direct indoor illumination).
- **`crates/larp-gpu/build.rs`** & **`crates/larp-gpu/src/shader_replace.rs`**:
  - Compiles and embeds **both 1M (`LARP_VIEW_HEAP_SIZE=1000000u`) and 2M (`LARP_VIEW_HEAP_SIZE=2097152u`)** `-DLARP_NO_RT=1` DXIL variants of the 5 shadow-ray replacement shaders so indoor lighting works on `larp-xmem`'s 2M AMD descriptor heap as well as 1M heaps.
  - Selects embedded no-RT replacements automatically when `!host_raytracing_supported()` and filters out RT/barycentric-only disk replacements (`requires_rt`, `requires_barycentrics`) while preserving `larp-xmem`'s NVIDIA shadow-ray policy.
  - Adds Windows Kits `dxc.exe` auto-discovery in `build.rs` for Windows CI and local builds.
- **`crates/larp-gpu/src/ambient.rs`** *(new)* & 9 hooks in **`crates/larp-gpu/src/draw.rs`**:
  - Screen-space ambient GI, reflection-miss, sky-probe, and volumetric haze stand-in when DXR Tier 1.1 is unavailable:
    - LDS-tiled Wave64 irradiance gather (eliminates per-pixel 25-tap bandwidth overhead).
    - Bright-weighted room irradiance mean with asymmetric EMA room memory (~350 ms brighten, ~4 s fade, 12×/24× scene-cut snap), 60% indirect room bounce floor, 0.025 dark-corner floor, and 50% reflection floor so turning away from indoor lights stays naturally lit instead of plunging to black.
- **`crates/larp-gpu/src/bvh.rs`**, **`crates/larp-gpu/src/memory.rs`**, **`crates/larp-gpu/src/host.rs`**, **`crates/larp-shader/src/emit/sites.rs`**:
  - Adds zero-stall `memory::empty_ready()` path for unbuilt RT BVH walkers.
  - Skips RT-only shader-site substitutions when `!host_raytracing_supported()`.
  - Replaces the hard startup exit in `require_ray_queries()` with an info log so RDNA 1 boots directly into Mode A no-RT lighting without requiring `LARP_ALLOW_NO_RT=1`.

### Pillar 4 — FSR 3.1.6 AA, 8 GB VRAM Protection, Overlay & CI
- **`crates/larp-gpu/src/ffx.rs`**:
  - Fixes `DEPTH_TARGET` / `STENCIL_TARGET` usage flags for typeless depth formats (`R32_TYPELESS`, `R24G8_TYPELESS`, `R32G8X24_TYPELESS`, etc.) passed to FidelityFX / FSR 3.1.6.
- **`crates/larp-hle/src/settings.rs`** & **`crates/larp-game/src/settings.rs`**:
  - Adds `ultra quality` (`0.77`) upscaler preset alongside `native`, `quality`, `balanced`, `performance`, and `ultra performance`.
- **`crates/larp-gpu/src/mips.rs`**:
  - Auto-caps kept texture mip levels at `512 MiB` on GPUs with `<= 8 GiB` dedicated VRAM (`LARP_KEPT_MIPS_MB=off` disables) fed directly into `larp-xmem`'s `kept_limit()`, preventing PCIe shared-RAM spill on 8 GB RDNA 1 cards.
- **`crates/larp-gpu/src/overlay/perf.rs`**, **`crates/larp-gpu/src/dlss.rs`**, **`crates/larp-gpu/src/host.rs`**:
  - Adds `Res` (`render -> output`) and `Upscale` (`FSR 3.1.6 <mode>`) rows to the `F9` performance overlay.
- **`.github/workflows/release.yml`**:
  - Replaces upstream's mirror/triage/CI workflows with `larp-amd-rdna1`'s Windows release autobuild workflow (packages `larp.exe` + `shader-replace/` into a zip release on every push).

---

## 2. Upstream Changes Imported from `DekompileDisDih/larp-xmem 1.6.1` (Differences vs. `rt-off`)

Compared to the `rt-off` branch (based on `iceboerg00/larp-amd amd-4.6.1`), `rt-off-xmem` inherits the full `larpcity/larp v1.3.0` + `larp-xmem 1.6.1` codebase:

### Core Engine, Memory & CPU Performance
- **Updated base:** `larpcity/larp v1.3.0` + `release/linux-v1.2.3`.
- **Global allocator (`mimalloc 0.1.52`):** Lower heap contention and reduced process RAM usage.
- **Surgical Native Rust Recompilation (`crates/larp-recomp`, ON by default):** Native Rust replacements for 52 hot pure-CPU game functions (`sync`, `lookup`, `alloc`, `lod`, `spatial`, `core_rt`, `jobs`, `stream_gc`; `LARP_RECOMP=0` disables).
- **Title fence spin fix (`25234f6` / `#4477`):** Replaces busy-spinning at `+0x4FB0AD0` with `WaitOnAddress`.
- **Automatic physical-core thread spread:** Spreads worker threads across distinct physical cores on symmetric/single-CCD SMT CPUs (`LARP_CORES=free` disables).
- **DirectStorage contiguous read merging & priority preservation (`f9d8aee`):** Coalesces adjacent reads (≤4 MiB / ≤64 KiB gap) and preserves realtime priority.
- **AVX2 + BMI2 BCPack/BC7 decoder (`crates/larp-formats/src/bcpack/avx2.rs`, `bc7_fast.rs`):** 16-lane AVX2 rANS + fast BC7 decompression with macro-tile coalesced strips.
- **AVX2 audio DSP & 3-thread striped XMA decoder:** Offloads Opus/CHAD decoding from the audio mixer thread and accelerates XMA/DSP mixing.

### GPU Submission, VRAM & RADV Optimizations
- **ReBAR `GPU_UPLOAD` direct-write graphics heap (`LARP_REBAR_FED_HEAP=1`):** Writes announced graphics-heap updates directly into persistently mapped ReBAR VRAM (auto-falls back on non-ReBAR GPUs), plus opt-in `heap_scatter`.
- **Off-thread `mips_send` & `tex_send` recording + background mip texture pre-creation:** Moves `CreatePlacedResource` and texture copy recording onto background worker threads (`larp-mips-record`, `larp-tex-record`), releases the mip lock during upload reads (`a94aaab`), fixes the async command-allocator VRAM leak (`776873d`), and coalesces pre-lists into a single `GRAPHICS` `ExecuteCommandLists` call.
- **Published `heap_buffers` span cache (`549b0df` / `#4178`):** Skips unchanged descriptor/buffer slots on draw submission.
- **D3D12MA TLSF fast-reject (`2bb7820`):** Avoids expensive placement retries when a heap block has no room.
- **RADV hardware SDMA transfer queue (`LARP_RADV_TRANSFER_QUEUE=1`) & true `COMPUTE` async compute (`LARP_ASYNC_COMPUTE=1`).**
- **2M AMD view descriptor heap (`UNCAPPED_VIEWS = 2,097,152`)** when wide variants are available.
- **Pipeline state deduplication (`cache_topology`, `cache_viewports`, `cache_scissors`, `cache_blend_factor`, `cache_stencil_ref`, `cache_depth_bounds`)** and pipeline worker deduplication (`1243a7b`).

### Shader Translator & Graphics Fixes (from `v1.3.0` + `larp-xmem`)
- **CFG simplification (`3cc1517` / `#3758`)** and **bitcast-only float phi retyping (`c63f598` / `#3883`)** optimizer passes.
- **Correctness fixes:** `f16` interpolation destination/modifiers (`#4584`), VOP3 `CMPX` EXEC write (`4a7568f`), cube explicit-gradient `_cl` clamp (`3f8797c`), console sampler secondary LOD bias (`255065e`), linear sampler heap placement (`989c4f8`), flat `global_store`/`global_atomic` UAV barrier fences on RADV, dynamic descriptor wraparound search (`030399b`), and typed buffer format validation (`0c5a9eb`).

### Features, Upscaling & Linux Tooling
- **Dynamic weather fix (`apps/larp/src/weather.rs`).**
- **FOV sliders (`crates/larp-hle/src/fov.rs`)** for 1st/3rd person, on foot and in vehicles.
- **Post-FX toggles in F10 / `settings.ini` (`01876d6`, `52af8ad`, `cf2a9b1`):** Vignette, motion blur, film grain, lens flares, and HDR.
- **F12 PNG screenshots.**
- **Frame Generation & Low Latency:** AMD `FfxFrameInterpolationSwapChain` (`fsrfg_sc.rs`), XeFG 2x–4x MFG + XeLL low-latency mode.
- **Linux GUI launcher & AppImage tooling (`linux/`).**

---

## 3. Summary Comparison: `rt-off` vs. `rt-off-xmem`

| Area | `rt-off` | `rt-off-xmem` |
|---|---|---|
| **Upstream Base** | `iceboerg00/larp-amd` (`amd-4.6.1`) | `DekompileDisDih/larp-xmem` (`1.6.1` / `larp v1.3.0`) |
| **RDNA 1 Pillars 1–4** | Full (Mesh-as-Compute, Barycentrics, Mode A No-RT, FSR 3.1.6 + 8 GB cap) | Full (same 4 pillars + 1M & 2M no-RT shadow shaders + state-deduped mesh batching) |
| **Native CPU Recomp (`larp-recomp`)** | No | Yes (52 hot functions, `LARP_RECOMP=1`) |
| **Allocator** | System allocator | `mimalloc 0.1.52` |
| **ReBAR Direct-Write Heap & Async Tex/Mip Recorders** | No | Yes (`LARP_REBAR_FED_HEAP=1`, `LARP_ASYNC_TEX_RECORD`) |
| **AVX2/BMI2 BCPack & Audio DSP** | Scalar / baseline | AVX2 + BMI2 BCPack/BC7 + 3-thread XMA |
| **RADV SDMA Transfer Queue & Async Compute** | Baseline | Yes (`LARP_RADV_TRANSFER_QUEUE=1`, `LARP_ASYNC_COMPUTE=1`) |
| **AMD Windows RX 6000 / Adrenalin Workarounds (`amdgen`, Anti-Lag 2)** | Full `larp-amd 4.6.1` suite | `larp-xmem` Linux/RADV-focused AMD stack |
| **Dynamic Weather, FOV Sliders, Post-FX Toggles, F12 PNG, Linux Launcher** | No | Yes |
