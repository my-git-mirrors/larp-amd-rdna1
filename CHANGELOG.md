# Changelog

Changes of this fork (`Blu-Tiger/larp-amd-rdna1`) on top of [iceboerg00/larp-amd](https://github.com/iceboerg00/larp-amd) (`v2026.12.06-amd-4.5.1`, commit `52b2746`).
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased] – 2026-12-07

### Added
- **AMD RDNA 1 (RX 5000 / GFX10.1) mesh-shader fallback:** Mesh shaders are lowered to compute shaders paired with a passthrough vertex shader on GPUs without hardware mesh shaders, using 128-bit aligned VMEM loads/stores, a shared 160 MiB scratch ring buffer, and 3-phase batched deferred draw execution (synchronous stage capture, batched indirect conversion, single compute-to-graphics barrier, uninterrupted render pass).
- **`SV_Barycentrics` & weighted-interpolation compatibility:** Probes `OPTIONS3::BarycentricsSupported`, enables `bary_approx` by default on non-barycentric GPUs (`LARP_BARY_APPROX=0` overrides), matches `LARP_BARY` register rows across VS/GS/PS (including `SV_IsFrontFace`), and provides hardware-interpolation fallbacks for weighted-barycentric pixel shaders.
- **No-RT illumination, reflections & indoor haze (Mode A):**
  - Compiled and embedded `-DLARP_NO_RT=1` miss-only variants of the 5 `CS_TraceShadowRays_*` replacement shaders (preserving upstream's `shows_structure` check on RT-capable GPUs) so direct indoor ceiling lights and local-light shadow masks render properly without hardware ray tracing.
  - Added 9 ambient GI, reflection, sky-probe, and atmospheric haze stand-in hooks (`ambient.rs`) with jump-settle EMA and LDS-tiled Wave64 `gather()`.
  - Unbuilt BVH walkers on no-RT hosts use an empty-ready path that avoids `MEMORY` locks and unnecessary write stalls.
- **`ultra quality` (`0.77`) FSR upscaler mode** alongside upstream's `native`, `quality`, `balanced`, `performance`, and `ultra performance` modes, plus F9 `resolution` readout fallback when the upscaler is off.
- **8 GB VRAM auto-cap for kept mip levels:** Automatically caps kept texture mip levels at `512 MiB` on `<= 8 GiB` VRAM GPUs (e.g. RX 5700 XT) when `LARP_KEPT_MIPS_MB` is unset (`LARP_KEPT_MIPS_MB=off` disables) to prevent VRAM spilling into shared system RAM over PCIe.

### Changed
- Rebased onto upstream `iceboerg00/larp-amd` **v2026.12.06-amd-4.5.1** (`52b2746`), bringing in:
  - CPU/GPU hot-path optimizations (`LARP_FAST_HEAP_TABLES`, `LARP_OPT_COPY_BATCH`, `LARP_OPT_VIEW_MIRROR`, `LARP_OPT_LIST_REUSE`, `LARP_OPT_RELEASE_HELD`, lock-free `RangeSet`, `copy_runs`/`pieces::take` speedups, DirectStorage scratch reuse, compact table/copy indices, borrowed mip detiling, `LARP_FREE_IDLE_TABLES`, `LARP_KEEP_DRAWN`).
  - Automatic game TAA bypass when an external upscaler (FSR/DLSS) is active (`798bcfd`), eliminating double-TAA cost and blur.
  - `LARP_NO_LIVE_QUADS` (with self-learning on device removal), AMD Anti-Lag 2 (`LARP_ANTILAG2`), FSR frame generation proxy swap chain (`LARP_FSR_FG_PROXY`), and AMD shader correctness fixes (`textureLoad.i32`, wave-wide descriptor skip join, UINT classifiers, water tile generator).
  - Updated F9 performance overlay (`RT`, `upscaler`, `mode`, `resolution`, `frame gen`, `ANTI-LAG 2`).
- Default `upscaler_mode` set to `quality` (`0.667`) and `upscaler_sharpening` to `0.2`.
- Swapchain bumped from double-buffered (`2`) to triple-buffered (`3`) for smoother frame pacing.
- Enables `rdna2` descriptor workarounds automatically on AMD GPUs without hardware mesh shaders (RDNA 1 on Linux RADV as well as Windows).

### Fixed
- **FSR 3.1.6 depth input usage flags:** Typeless depth/stencil targets now report `DEPTH_TARGET` / `STENCIL_TARGET` usage to FidelityFX instead of `0`, fixing antialiasing and edge/reflection stability.

### Notes
- Tested on an **AMD Radeon RX 5700 XT (RDNA 1, 8 GB VRAM)** via Wine/Proton on Linux.
