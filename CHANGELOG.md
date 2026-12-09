# Changelog

Changes of this fork (`larp-amd-rdna1`, branch `rt-off`) on top of [iceboerg00/larp-amd](https://github.com/iceboerg00/larp-amd) (`amd-4.6.1`, commit `6b5c936`).
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased] – 2026-12-09

### Added
- **AMD RDNA 1 (RX 5000 / GFX10.1) mesh-shader fallback:** Mesh shaders are lowered to compute shaders paired with a passthrough vertex shader on GPUs without hardware mesh shaders, using 128-bit aligned VMEM loads/stores, a shared 160 MiB scratch ring buffer, and 3-phase batched deferred draw execution (synchronous stage capture, batched indirect conversion, single compute-to-graphics barrier, uninterrupted render pass).
- **`SV_Barycentrics` & weighted-interpolation compatibility:** Probes `OPTIONS3::BarycentricsSupported`, enables `bary_approx` by default on non-barycentric GPUs (`LARP_BARY_APPROX=0` overrides), matches `LARP_BARY` register rows across VS/GS/PS (including `SV_IsFrontFace`), and provides hardware-interpolation fallbacks for weighted-barycentric pixel shaders.
- **No-RT illumination, reflections & indoor haze (`rt-off` / Mode A):**
  - Compiled and embedded `-DLARP_NO_RT=1` miss-only variants of the 5 `CS_TraceShadowRays_*` replacement shaders (preserving upstream's `shows_structure` check on RT-capable GPUs) so direct indoor ceiling lights and local-light shadow masks render properly without hardware ray tracing.
  - Added 9 ambient GI, reflection, sky-probe, and atmospheric haze stand-in hooks (`ambient.rs`) with LDS-tiled Wave64 `gather()`, bright-weighted room mean, asymmetric room-irradiance memory (`350 ms` up / `~4 s` down, scene-cut snap at `> 12x` up / `> 24x` down), and a `60%` indirect room bounce floor so looking away from lights stays naturally illuminated.
  - Unbuilt BVH walkers on no-RT hosts use an empty-ready path that avoids `MEMORY` locks and unnecessary write stalls.
- **`ultra quality` (`0.77`) FSR upscaler mode** alongside upstream's `native`, `quality`, `balanced`, `performance`, and `ultra performance` modes, plus F9 `resolution` readout fallback when the upscaler is off.
- **8 GB VRAM auto-cap for kept mip levels:** Automatically caps kept texture mip levels at `512 MiB` on `<= 8 GiB` VRAM GPUs (e.g. RX 5700 XT) when `LARP_KEPT_MIPS_MB` is unset (`LARP_KEPT_MIPS_MB=off` disables) to prevent VRAM spilling into shared system RAM over PCIe.

### Changed
- Rebased onto upstream `iceboerg00/larp-amd` **amd-4.6.1** (`6b5c936`), bringing in:
  - **Linux / Wine / Proton + RADV fix (`434ceb0`):** disables AMD `LARP_NO_LIVE_QUADS` lists by default under Wine unless explicitly set, fixing coloured spots on lights under Proton/RADV.
  - **8 GB VRAM & RAM protection (`c2ccc10`, `0e01401`):** auto-lowers stream budget on GPUs under 10 GiB when unset and gates new card copies on a host RAM floor.
  - **Stability & rendering fixes:** FSR frame generation & F9 overlay flicker fix (`a4d98c2`), sparse tile-mapping queue sync (`be97eb5`), descriptor slot reference retirement (`c7d9aa1`), atomic local placement budget (`b53f699`), SEH compiler crash guard (`fdfe2bd`), lock-free GPU object private data/names (`8f489fe`), Hor+ ultrawide + decal fix (`f3db608`), Series S ultrawide UI pool (`7a24699`), wave32 & per-lane-skip AMD shader fixes (`9c7e942`, `5f4426e`), black phone photo fix (`8116a80`), and 3-buffer swapchain with `LARP_SWAP_BUFFERS` (`b4cab91`).
  - Automatic game TAA bypass when an external upscaler (FSR/DLSS) is active (`798bcfd`), 5 GPU/CPU submission optimizations (`LARP_FAST_HEAP_TABLES`, `LARP_OPT_*`), AMD Anti-Lag 2, and F9 build version + upscaler/resolution rows.
- Default `upscaler_mode` set to `quality` (`0.667`) and `upscaler_sharpening` to `0.2`.
- Enables `rdna2` descriptor workarounds automatically on AMD GPUs without hardware mesh shaders (RDNA 1 on Linux RADV as well as Windows).

### Fixed
- **FSR 3.1.6 depth input usage flags:** Typeless depth/stencil targets now report `DEPTH_TARGET` / `STENCIL_TARGET` usage to FidelityFX instead of `0`, fixing antialiasing and edge/reflection stability.
- **Mesh-fallback shader cache prefix:** Matched `cached_mesh_fallback` to upstream's 67-byte `KEYED` prefix (with release `assert_eq!`), preventing silent `"not a DXBC container"` drops of mesh shaders.
- **Indoor darkening when looking away from light sources:** Fixed aggressive downward snapping and unweighted screen averaging in `ambient.rs`.

### Notes
- Tested on an **AMD Radeon RX 5700 XT (RDNA 1, 8 GB VRAM)** via Wine/Proton on Linux.
