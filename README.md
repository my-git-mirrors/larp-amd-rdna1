# larp-amd-rdna1 (`rt-off-xmem` branch)

**larp-amd-rdna1** adds native **AMD RDNA 1 (Radeon RX 5000 series — RX 5700 XT, RX 5700, RX 5600 XT, RX 5500 XT)** compatibility to larp (the Xbox Series compatibility layer), while keeping full support for RDNA 2 / 3 / 4, NVIDIA, and Intel GPUs.

The **`rt-off-xmem`** branch merges **[DekompileDisDih/larp-xmem](https://git.gtahub.st/github/DekompileDisDih--larp-xmem.git) (`1.6.1`, based on `larpcity/larp v1.3.0`)** with the full 4-pillar **RDNA 1 no-RT (`rt-off`)** compatibility layer — combining `larp-xmem`'s major CPU/GPU/VRAM optimizations and Linux tooling with out-of-the-box RDNA 1 support.

**This repository contains no game files, code or assets.** You supply your own. `larp-amd-rdna1` is not affiliated with or endorsed by any game developer or publisher.

---

## Branches

- **`rt-off`**: Fork of [iceboerg00/larp-amd](https://github.com/iceboerg00/larp-amd) (`amd-4.6.1`) + 4-pillar RDNA 1 no-RT compatibility. See `CHANGES.md` on that branch.
- **`rt-off-xmem`** *(this branch)*: Merges [DekompileDisDih/larp-xmem](https://git.gtahub.st/github/DekompileDisDih--larp-xmem.git) (`1.6.1` / `larpcity/larp v1.3.0`) + 4-pillar RDNA 1 no-RT compatibility. See [CHANGES.md](CHANGES.md) for the complete diff against upstream and `rt-off`.

---

## What `rt-off-xmem` combines

### RDNA 1 Compatibility Layer (4 Pillars — automatic on GPUs lacking hardware support)
1. **Mesh-as-Compute + 3-Phase Batching:** Lowers mesh shaders to compute shaders + passthrough vertex shaders with 128-bit aligned VMEM loads/stores, a shared 160 MiB scratch ring buffer, and 3-phase batched deferred draw execution integrated with `larp-xmem`'s pipeline state deduplication.
2. **`SV_Barycentrics` & Weighted Interpolation Fallback:** Probes `OPTIONS3::BarycentricsSupported`, enables `bary_approx` automatically on non-barycentric GPUs (`LARP_BARY_APPROX=0` overrides), matches `LARP_BARY` register rows across VS/GS/PS (including `SV_IsFrontFace`), and continues cleanly instead of refusing startup on RDNA 1.
3. **No-RT Lighting, Reflections & Indoor Haze (`rt-off` / Mode A):**
   - Compiles and embeds **both 1M and 2M descriptor-heap** `-DLARP_NO_RT=1` miss-only variants of the 5 `CS_TraceShadowRays_*` replacement shaders so direct indoor ceiling lights and local-light shadow masks work on `larp-xmem`'s 2M AMD heap as well as 1M heaps, without requiring `LARP_ALLOW_NO_RT=1`.
   - 9 screen-space ambient GI, reflection-miss, sky-probe, and volumetric haze stand-in hooks (`ambient.rs`) with LDS-tiled Wave64 gather, bright-weighted room irradiance, and asymmetric slow-decay room memory so turning away from lights stays naturally lit.
   - Zero-stall `empty_ready()` path for unbuilt RT BVH walkers.
4. **FSR 3.1.6 AA, 8 GB VRAM Protection & F9 Overlay:**
   - Fixes typeless depth/stencil usage flags passed to FidelityFX/FSR 3.1.6 and adds the `ultra quality` (`0.77`) preset.
   - Auto-caps kept texture mip levels at `512 MiB` on `<= 8 GiB` VRAM GPUs (`LARP_KEPT_MIPS_MB=off` disables) to prevent PCIe shared-RAM spill on 8 GB RX 5700 / 5700 XT cards.
   - Adds `Res` (`render -> output`) and `Upscale` (`FSR 3.1.6 <mode>`) rows to the `F9` performance overlay.

### `larp-xmem 1.6.1` Performance & Engine Additions (over `rt-off`)
- **`larpcity/larp v1.3.0` + Linux/RADV base** (`mimalloc` global allocator, CFG simplification & float-phi shader optimizer passes, `WaitOnAddress` fence spin replacement, `heap_buffers` published-span cache, D3D12MA TLSF fast-reject, async allocator leak fix).
- **Surgical native Rust recompilation (`crates/larp-recomp`, ON by default):** Native Rust replacements for 52 hot pure-CPU title functions (`LARP_RECOMP=0` to disable).
- **ReBAR `GPU_UPLOAD` direct-write graphics heap (`LARP_REBAR_FED_HEAP=1`), off-thread `mips_send` & `tex_send` recording, coalesced `ExecuteCommandLists`, AVX2 + BMI2 BCPack/BC7 decoder, and DirectStorage contiguous read merging.**
- **RADV hardware SDMA transfer queue (`LARP_RADV_TRANSFER_QUEUE=1`) & true `COMPUTE` async compute (`LARP_ASYNC_COMPUTE=1`).**
- **Engine & QoL features:** Dynamic weather fix, FOV sliders (1st/3rd person, on foot & in vehicle), Post-FX toggles (vignette, motion blur, film grain, lens flares, HDR), F12 PNG screenshots, AMD `FfxFrameInterpolationSwapChain`, XeFG 2x–4x + XeLL, and standalone Linux GUI launcher (`linux/`).

---

## Quick Start

1. **Unpack** a larp release package (or use `./linux/setup.sh`) and place `larp.exe` and `shader-replace/` in `bin/`.
2. **Recommended console for 8 GB RX 5700 / 5700 XT:** **Xbox Series S**, with `resolution = 1920x1080` + `upscaler_mode = native` or `resolution = 2560x1440` + `upscaler_mode = quality`.
3. Recommended Linux/RADV environment variables:
   - `LARP_RADV_TRANSFER_QUEUE=1` (hardware SDMA copy queue on RADV)
   - `WINEDEBUG=-all` `VKD3D_DEBUG=none` `DXVK_LOG_LEVEL=none`
   - Do **not** set `RADV_PERFTEST=nosam` (ReBAR/SAM helps `larp-xmem` uploads).
4. In-game shortcuts: **`F9`** performance/VRAM/resolution/upscaler overlay, **`F10`** graphics/FOV/Post-FX settings, **`F12`** PNG screenshot.

---

## Tested on

| Component | Details |
|---|---|
| **CPU** | AMD Ryzen 9 5900X (12-Core) |
| **GPU** | AMD Radeon RX 5700 XT (RDNA 1 / Navi 10, 8 GB VRAM) |
| **RAM** | 32 GB |
| **OS** | CachyOS Linux (`7.3.8-1-cachyos`) |
| **Driver / Runtime** | Mesa `26.3.1` (`RADV NAVI10`), Wine / Proton + VKD3D-Proton |
| **Tested presets** | Xbox Series S mode — `1920x1080` (FSR 3.1.6 Native) & `2560x1440` (FSR 3.1.6 Quality) |

---

## Building from source

Requires Rust (`rust-toolchain.toml`), Clang/MSVC Windows x64 toolchain (or `cargo-xwin` on Linux via `./linux/build.sh`), and `dxc` (DirectX Shader Compiler) on `PATH` (or via `DXC`).

```powershell
cargo build --release -p larp
```

Copy `target\release\larp.exe` (or `target\x86_64-pc-windows-msvc\release\larp.exe` when cross-compiling from Linux) into `bin\larp.exe`, and copy `target\shader-replace\*` into `bin\shader-replace\`.

---

## Credits and license

- **[DekompileDisDih/larp-xmem](https://git.gtahub.st/github/DekompileDisDih--larp-xmem.git)** — the `1.6.1` Linux/RADV performance fork that this branch builds on.
- **[iceboerg00/larp-amd](https://github.com/iceboerg00/larp-amd)** — the AMD fork behind the `rt-off` branch and AMD-specific fixes.
- **[larpcity/larp](https://github.com/larpcity/larp)** and **[gamingwithhomie/larp](https://github.com/gamingwithhomie/larp)**, and their contributors.
- **[VIctory](https://github.com/Marvisak/VIctory)** / **VIctory-RDNA1-Hybrid** / **VIctory-xmem** — original base and no-RT stand-in concepts.
- **Slaktarn700** (launcher concept/fixes), **Darner** (DualSense, prompts, mouse camera), and **MrEikka/jaxe** (RX 6000 fixes).

Licensed under **GPL-3.0-or-later**. See [LICENSE](LICENSE).
