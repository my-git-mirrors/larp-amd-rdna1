# larp-amd-rdna1 (`rt-off-freaky` branch)

**larp-amd-rdna1** adds native **AMD RDNA 1 (Radeon RX 5000 series — RX 5700 XT, RX 5700, RX 5600 XT, RX 5500 XT)** compatibility to larp (the Xbox Series compatibility layer), while keeping full support for RDNA 2 / 3 / 4, NVIDIA, and Intel GPUs.

The **`rt-off-freaky`** branch is based on **[freaky-larp-group/freaky-larp](https://gitlab.com/freaky-larp-group/freaky-larp) (`2.1.1`, commit `1d40a7e`)** — the successor to `DekompileDisDih/larp-xmem` (`1.6.1` / `larpcity/larp v1.3.0`) — combined with the full 4-pillar **RDNA 1 no-RT (`rt-off`)** compatibility layer and 8 GB VRAM / RAM optimizations ported from **[MrEikka/jaxe](https://git.gtahub.st/MrEikka/jaxe)** (GPL-3.0-or-later).

**This repository contains no game files, code or assets.** You supply your own. `larp-amd-rdna1` is not affiliated with or endorsed by any game developer or publisher.

---

## Branches

- **`rt-off`**: Fork of [iceboerg00/larp-amd](https://github.com/iceboerg00/larp-amd) (`amd-4.6.1`) + 4-pillar RDNA 1 no-RT compatibility.
- **`rt-off-xmem`**: Merges [DekompileDisDih/larp-xmem](https://git.gtahub.st/github/DekompileDisDih--larp-xmem.git) (`1.6.1` / `larpcity/larp v1.3.0`) + 4-pillar RDNA 1 no-RT compatibility.
- **`rt-off-freaky`** *(this branch)*: Merges [freaky-larp-group/freaky-larp](https://gitlab.com/freaky-larp-group/freaky-larp) (`2.1.1` / `larpcity/larp v1.3.0`) + 4-pillar RDNA 1 no-RT compatibility + `MrEikka/jaxe` VRAM/RAM ports. See [CHANGES.md](CHANGES.md) for the complete diff against upstream and sibling branches.

---

## What `rt-off-freaky` adds over `rt-off-xmem`

In addition to everything on `rt-off-xmem` (`larp v1.3.0`, `mimalloc`, `larp-recomp`, ReBAR direct-write heap, off-thread mip/texture recorders, AVX2/BMI2 BCPack/BC7, RADV SDMA transfer queue, async compute, dynamic weather fix, FOV sliders, Post-FX toggles, F12 PNG screenshots), **`freaky-larp 2.1.1`** + ported **`MrEikka/jaxe`** modules add:

- **Direct ReBAR `GPU_UPLOAD` VRAM writes (`LARP_REBAR_BUFOBJ` & `LARP_REBAR_TAKEN`):** Direct CPU→VRAM writes for buffer objects and non-readback taken buffers on ReBAR GPUs (with automatic fallback on non-ReBAR cards).
- **Static sampler descriptor tables (`d0bed0c`, `59f956f`):** Keeps PSO caches valid across runs under vkd3d-proton (extended to preserve `SAMPLER_SPACE + shift` and 64-dword root budget for RDNA 1 mesh-as-compute pipelines).
- **Command-allocator idle cap & color-RT alias exclusion (`98825fe`):** Caps idle D3D12 command allocators (`LARP_ALLOCATOR_FREE_CAP` / `LARP_ALLOCATOR_MAX_RESETS`) and excludes `ALLOW_RENDER_TARGET` color textures from the Wine+AMD alias pool (`LARP_ALIAS_NO_COLOR_RT`).
- **8 GB VRAM & ≤24 GB RAM optimizations ported from [MrEikka/jaxe](https://git.gtahub.st/MrEikka/jaxe) (GPL-3.0-or-later):**
  - **Shared 256 KiB small-copy heaps (`copyheaps.rs`, `LARP_PACK_COPIES`):** Packs ≤64 KiB host copies into shared 256 KiB heaps on AMD cards under 17 GiB VRAM budget, eliminating AMD's 256 KiB committed-buffer alignment waste (~1 GB VRAM saved on 8 GB GPUs).
  - **Auto RAM memory saver (`memory_saver.rs`, `LARP_MEMORY_SAVER=auto|1|0`):** Reclaims idle system-RAM graphics caches faster on PCs with ≤24 GiB physical RAM.
  - **Optional Depth-of-Field disable (`nodof.rs`, `LARP_DOF=off` / `LARP_NO_DOF=1`):** Clean binary GFX10 circle-of-confusion clamp patch to disable DoF blur for extra RDNA 1 FPS when opted in.
  - **Display keep-awake (`display_awake.rs`):** Prevents display/system sleep while the game window is active and foregrounded.
- **~90 upstream `larpcity/larp` fixes:** Barrier deduplication, coalesced fed-heap staging (`#936`), Wave32 `wave_base` optimization, alias-pool residency priority (`#4650`), `2560x1080` ultrawide, photo mode screenshot saving, offline DLC licenses, and KB/M + stability fixes.

### RDNA 1 Compatibility Layer (4 Pillars — automatic on GPUs lacking hardware support)
1. **Mesh-as-Compute + 3-Phase Batching:** Lowers mesh shaders to compute shaders + passthrough vertex shaders with 128-bit aligned VMEM loads/stores, a shared 160 MiB scratch ring buffer, and 3-phase batched deferred draw execution integrated with state deduplication.
2. **`SV_Barycentrics` & Weighted Interpolation Fallback:** Probes `OPTIONS3::BarycentricsSupported`, defaults `bary_approx` on for non-barycentric GPUs (`LARP_BARY_APPROX=0` overrides), matches `LARP_BARY` register rows across VS/GS/PS (including `SV_IsFrontFace`), and continues cleanly without startup refusal.
3. **No-RT Lighting, Reflections & Indoor Haze (`rt-off` / Mode A):**
   - Compiles and embeds **both 1M and 2M descriptor-heap** `-DLARP_NO_RT=1` miss-only variants of the 5 `CS_TraceShadowRays_*` replacement shaders without requiring `LARP_ALLOW_NO_RT=1`.
   - 9 screen-space ambient GI, reflection-miss, sky-probe, and volumetric haze stand-in hooks (`ambient.rs`) with LDS-tiled Wave64 gather and asymmetric slow-decay room memory.
   - Zero-stall `empty_ready()` path for unbuilt RT BVH walkers.
4. **FSR 3.1.6 AA, 8 GB VRAM Protection & F9 Overlay:**
   - Fixes typeless depth/stencil usage flags passed to FidelityFX/FSR 3.1.6 and adds the `ultra quality` (`0.77`) preset.
   - Auto-caps kept texture mip levels at `512 MiB` on `<= 8 GiB` VRAM GPUs (`LARP_KEPT_MIPS_MB=off` disables) to prevent PCIe shared-RAM spill on 8 GB RX 5700 / 5700 XT cards.
   - Adds `Res` (`render -> output`) and `Upscale` (`FSR 3.1.6 <mode>`) rows to the `F9` performance overlay.

---

## Quick Start

1. **Unpack** a larp release package (or use `./linux/setup.sh`) and place `larp.exe` and `shader-replace/` in `bin/`.
2. **Recommended console for 8 GB RX 5700 / 5700 XT:** **Xbox Series S**, with `resolution = 1920x1080` + `upscaler_mode = native` or `resolution = 2560x1440` + `upscaler_mode = quality`.
3. Recommended Linux/RADV environment variables:
   - `LARP_RADV_TRANSFER_QUEUE=1` (hardware SDMA copy queue on RADV)
   - `LARP_RAM_TRIM_FREE=1` (optional tighter idle command-allocator cap `16` / `250` resets for 8 GB VRAM cards)
   - `LARP_DOF=off` (or `LARP_NO_DOF=1`: optional Depth-of-Field disable for extra FPS)
   - `LARP_D3D12_DRED=1` (optional GPU crash breadcrumbs & page-fault reporting)
   - `WINEDEBUG=-all` `VKD3D_DEBUG=none` `DXVK_LOG_LEVEL=none`
   - Do **not** set `RADV_PERFTEST=nosam` (ReBAR/SAM helps uploads).
4. In-game shortcuts: **`F9`** performance/VRAM/resolution/upscaler overlay, **`F10`** graphics/language/FOV/Post-FX settings, **`F12`** PNG screenshot.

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

## Credits and license

- **[freaky-larp-group/freaky-larp](https://gitlab.com/freaky-larp-group/freaky-larp)** (`2.1.1`) & **[DekompileDisDih/larp-xmem](https://git.gtahub.st/github/DekompileDisDih--larp-xmem.git)** (`1.6.1`) — the Linux/RADV performance fork that this branch builds on.
- **[MrEikka/jaxe](https://git.gtahub.st/MrEikka/jaxe)** (GPL-3.0-or-later, and its upstream GPL-3.0 contributors) — source of the ported `copyheaps.rs` (small-copy 256 KiB heap packing), `memory_saver.rs` (≤24 GiB RAM idle-cache policy), `nodof.rs` (GFX10 DoF CoC clamp patch), and `display_awake.rs` (foreground display keep-awake) modules.
- **[iceboerg00/larp-amd](https://github.com/iceboerg00/larp-amd)** — the AMD fork behind the `rt-off` branch and AMD-specific fixes.
- **[larpcity/larp](https://github.com/larpcity/larp)** and **[gamingwithhomie/larp](https://github.com/gamingwithhomie/larp)**, and their contributors.
- **[VIctory](https://github.com/Marvisak/VIctory)** / **VIctory-RDNA1-Hybrid** / **VIctory-xmem** — original base and no-RT stand-in concepts.
- **Slaktarn700**, **lekrsu**, and **Darner**.

Licensed under **GPL-3.0-or-later**. See [LICENSE](LICENSE).
