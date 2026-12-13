# Changes on `rt-off-freaky`

This document lists the specific changes and differences on the **`rt-off-freaky`** branch of **`larp-amd-rdna1`** compared to its upstream and merged source projects:

- **Merged performance base:** [freaky-larp-group/freaky-larp](https://gitlab.com/freaky-larp-group/freaky-larp) **`3.0.6`** (commit `31b1f12`), built on **`larpcity/larp v1.3.0`** + Linux/RADV optimizations.
- **Sibling branches:**
  - `rt-off` (based on `iceboerg00/larp-amd amd-4.7.3`, commit `3b762b7`).
  - `rt-off-vodka` (based on `skuza-oss/vodka 0.7.0+` `1891845` + `VGLALALA/vodka-rdna` AMD/RADV fixes).
  - `rt-off-xmem` *(legacy)* (based on `DekompileDisDih/larp-xmem 1.6.1`, commit `7312db6`).
- **RDNA 1 compatibility concepts:** Adapted from `VIctory-RDNA1-Hybrid` / `VIctory-xmem` (Mode A no-RT shadow/ambient stand-in) and engineered for larp's DXIL translator and D3D12 command recorder.

---

## 1. Upstream Changes Added by `freaky-larp 3.0.6` (Updated from `2.1.1`)

Compared to `freaky-larp 2.1.1` (`1d40a7e`), `freaky-larp 3.0.6` (`31b1f12`) adds:
- **FSR 3.1 / RDNA 2-3 fixes (`31b1f12`, `e99f6e1`, `9f0daa8`):** Sanitizes FSR `pre_exposure` to `1.0` (fixes blown-out/white screen on RDNA), pins FSR 3.1 via `ffxOverrideVersion` when `LARP_FSR4_MODEL=off`, and gates WAR barrier narrowing to Wine.
- **Deferred thin command lists & coalescing (`2f3d8e6`, `052ecfd`, `07806a5`, `151e9c3`, `f9b3886`):** Ports `LARP_DEFER_LISTS` (`thin.rs`), dynamic load-aware list coalescing, consecutive cut-free same-queue submission merging under `LARP_SUBMIT_AHEAD`, and `FastMap` texture registry + batched `texevents`/`mips` locking.
- **Engine, barrier, loader & shader fixes (`147d54f`, `1fc386e`, `ef53d46`, `e1bf467`, `08a14ff`, `89b1a34`, `e340a1a`, `d170cd9`):** RAR barrier elision, 1-atomic indirect clamp, parallel ≥16 MiB detiles, SM 6.6 `PS_DeferredTextured` & `CS_ShadowRenderTiledCascades`, `LARP_JOBPOOL_SCALE=4`, black phone photo `COPY_SOURCE` barrier fix, off-lock GPU memory release (`#6276`), plugin DLL auto-loading, and F9 overlay Upscaler/Frame Gen rows + MangoHud line graph.

Earlier `freaky-larp 2.0.0 -> 2.1.1` (`7312db6..1d40a7e`) changes remain intact:

- **Direct ReBAR `GPU_UPLOAD` VRAM writes (`7cf388d`, `a689de1`, `a2c5c9d`, `1d40a7e`):**
  - Adds `Host::uav_buffer_gpu_upload()` (probing `D3D12_OPTIONS16.GPUUploadHeapSupported` with automatic fallback on non-ReBAR GPUs) and enables `LARP_REBAR_BUFOBJ` and `LARP_REBAR_TAKEN` by default on ReBAR-capable GPUs for direct CPU→VRAM buffer object and non-readback taken-buffer writes.
- **Static sampler descriptor tables for cross-run PSO caching (`d0bed0c`, `2b51dde`, `59f956f`):**
  - Routes stage static samplers through host sampler-heap lists (`Stage::sampler_table`, `descriptor::host::lists_heap()`) so driver pipeline caches remain valid across runs under vkd3d-proton (extended in our RDNA 1 merge to preserve `SAMPLER_SPACE + shift` for mesh-as-compute stages and account for `mesh_out` root-signature dwords before the 64-dword budget check).
- **Barrier & shader translator optimizations (`fb2cb31`, `42edfd9`, `927cf94`, `09d856a`, `60cf468`, `f004f27`):**
  - In-place barrier deduplication post-`host_access` and `orders_indirect` recomputation; Wave32 single-lane `wave_base` LDS zero/atomic guard and prologue placement fix; coalesced small fed-heap writes before upload staging (`#936`); vectorized `trace_shadow_rays.hlsli` loads (preserving `#ifdef LARP_NO_RT` miss-only path for RDNA 1).
- **VRAM residency, alias-pool & allocator fixes (`98825fe`, `0975335`, `6ec6533`, `476425d`, `c52be88`):**
  - `LARP_ALLOCATOR_FREE_CAP` and `LARP_ALLOCATOR_MAX_RESETS` command-allocator idle cap & reset-age retirement (`allocators.rs`); `LARP_ALIAS_NO_COLOR_RT` color-RT exclusion from the Wine+AMD alias pool (`poolheap.rs`); shared alias pool residency priority kept at render-target priority (`#4650`); alias pool max-pages fix (`#4585`); process/system commit logging and per-minute `sessionwatch.rs`.
- **~90 upstream `larpcity/larp` engine/stability/UX commits (`4a47d2a`, `27bc689`):**
  - Native `2560x1080` 21:9 ultrawide support (`6668282`), photo mode screenshot saving (`31d1c9e`, `823238a`), offline Xbox Store DLC licenses (`5ac7d01`), FSR FG raw inverted-depth plane order fix (`d61f1d9`), configurable right-stick KB bindings (`#5471`), vector mouse/stick icons (`#5539`, `#5500`), driving radial-wheel mouse trigger fix (`#5524`), plus stability fixes across `resource.rs` (`#5557`), `tablefill.rs` (`#5556`), `streamed.rs` (`#5538`), `audio.rs` (`#5534`), `descriptor` (`#5522`, `#5488`), `draw.rs` (`#5504`), `shadow.rs` (`#5470`), `wcheap.rs` (`#5466`), `dstorage.rs` (`#5461`), `xasync.rs` (`#5490`), `xstore.rs` (`#5480`), and `larp-loader` (`#5548`, `#5543`).
- **Linux launcher & benchmarking (`linux/`):**
  - Adds Updates tab, Save Data manager, `2560x1080` + external session sync, and `bench_report.py` with 1%/0.1% lows and stutter/VRAM tracking.

---

## 2. RDNA 1 Compatibility Layer (Added over `freaky-larp 3.0.6`)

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
- **`AGENTS.md`**: Maintenance guide for upstream branch updates and release versioning workflow.

### Ported from [MrEikka/jaxe](https://git.gtahub.st/MrEikka/jaxe) (GPL-3.0-or-later)
- **`crates/larp-gpu/src/copyheaps.rs`**, **`cardmem.rs`**, **`host.rs`**, **`shadow.rs`**: Packs small (≤64 KiB) `owned_copy` and non-ReBAR `uploaded_copy` host buffers into shared 256 KiB D3D12 heaps on AMD GPUs under 17 GiB VRAM budget (`LARP_PACK_COPIES=1|0`), eliminating AMD's 256 KiB minimum committed-buffer alignment waste (~1 GB VRAM saved on 8 GB cards).
- **`crates/larp-gpu/src/memory_saver.rs`**, **`host.rs`**: Automatically shortens idle system-RAM shadow eviction timeouts (`[5s, 3s, 2s]`) on PCs with ≤24 GiB installed RAM (`LARP_MEMORY_SAVER=auto|1|0`).
- **`crates/larp-gpu/src/nodof.rs`**, **`pipeline.rs`**: Optional GFX10 binary circle-of-confusion clamp patch (`LARP_DOF=off` / `LARP_NO_DOF=1`; stock DoF kept on by default) to disable depth-of-field blur cleanly for extra FPS.
- **`crates/larp-gpu/src/display_awake.rs`**, **`host.rs`**: Keeps display/system awake (`SetThreadExecutionState`) only while the game window is foregrounded and visible.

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
| **Upstream Base** | `iceboerg00/larp-amd` (`4.6.1` / `larp 1.2`) | `DekompileDisDih/larp-xmem` (`1.6.1` / `larp 1.3.0`) | `freaky-larp-group/freaky-larp` (`2.1.1` / `larp 1.3.0`) |
| **RDNA 1 Pillars 1–4** | Full | Full (+ 1M & 2M no-RT shadow shaders) | Full (+ 1M & 2M no-RT shadow shaders) |
| **`MrEikka/jaxe` 8 GB VRAM/RAM/DoF/Awake Ports** | `residency`, `copyheaps`, `ownedslab`, `memory_saver`, `nodof`, `display_awake` | `residency` & `ownedslab` (upstream) | `residency` & `ownedslab` (upstream) + `copyheaps`, `memory_saver`, `nodof`, `display_awake` |
| **`mimalloc`, `larp-recomp`, ReBAR `GPU_UPLOAD`, AVX2 BCPack, Async Tex/Mip, RADV SDMA** | No | Yes (`LARP_REBAR_FED_HEAP`) | Yes (+ `LARP_REBAR_BUFOBJ` & `LARP_REBAR_TAKEN`) |
| **Wine+AMD Idle Allocator Cap/Retirement (`allocators.rs`) & Color-RT Alias Exclusion (`poolheap.rs`)** | No | No | **Yes (`98825fe`)** |
| **AMD Windows RX 6000 / Adrenalin Suite (`amdgen`, Anti-Lag 2)** | Full `larp-amd 4.6.1` | `larp-xmem` Linux/RADV stack | `freaky-larp` Linux/RADV stack |
| **Dynamic Weather, FOV Sliders, Post-FX Toggles, F12 PNG, Linux Launcher** | No | Yes | Yes (with R2 updater URL) |
