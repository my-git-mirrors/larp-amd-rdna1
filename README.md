# larp-amd-rdna1 (`rt-off-freaky` branch)

**larp-amd-rdna1** adds native **AMD RDNA 1 (Radeon RX 5000 series — RX 5700 XT, RX 5700, RX 5600 XT, RX 5500 XT)** compatibility to larp (the Xbox Series compatibility layer), while keeping full support for RDNA 2 / 3 / 4, NVIDIA, and Intel GPUs.

The **`rt-off-freaky`** branch is based on **[freaky-larp-group/freaky-larp](https://gitlab.com/freaky-larp-group/freaky-larp) (`2.0.0`, commit `abf32ef`)** — the successor to `DekompileDisDih/larp-xmem` (`1.6.1` / `larpcity/larp v1.3.0`) — combined with the full 4-pillar **RDNA 1 no-RT (`rt-off`)** compatibility layer.

**This repository contains no game files, code or assets.** You supply your own. `larp-amd-rdna1` is not affiliated with or endorsed by any game developer or publisher.

---

## Branches

- **`rt-off`**: Fork of [iceboerg00/larp-amd](https://github.com/iceboerg00/larp-amd) (`amd-4.6.1`) + 4-pillar RDNA 1 no-RT compatibility.
- **`rt-off-xmem`**: Merges [DekompileDisDih/larp-xmem](https://git.gtahub.st/github/DekompileDisDih--larp-xmem.git) (`1.6.1` / `larpcity/larp v1.3.0`) + 4-pillar RDNA 1 no-RT compatibility.
- **`rt-off-freaky`** *(this branch)*: Merges [freaky-larp-group/freaky-larp](https://gitlab.com/freaky-larp-group/freaky-larp) (`2.0.0` / `larpcity/larp v1.3.0`) + 4-pillar RDNA 1 no-RT compatibility. See [CHANGES.md](CHANGES.md) for the complete diff against upstream and sibling branches.

---

## What `rt-off-freaky` adds over `rt-off-xmem`

In addition to everything on `rt-off-xmem` (`larp v1.3.0`, `mimalloc`, `larp-recomp`, ReBAR direct-write heap, off-thread mip/texture recorders, AVX2/BMI2 BCPack/BC7, RADV SDMA transfer queue, async compute, dynamic weather fix, FOV sliders, Post-FX toggles, F12 PNG screenshots), **`freaky-larp 2.0.0`** adds two high-impact Wine/Proton + AMD RADV fixes (`98825fe`):

- **Command-allocator idle cap & reset-age retirement (`crates/larp-gpu/src/allocators.rs`):** Caps idle D3D12 command allocators (`LARP_ALLOCATOR_FREE_CAP`, default `32` under Wine, `16` with `LARP_RAM_TRIM_FREE=1`, `64` native Windows) and retires allocators after `LARP_ALLOCATOR_MAX_RESETS` resets (default `1000` under Wine, `250` with `LARP_RAM_TRIM_FREE=1`) so RADV/vkd3d-proton command-buffer IBs ("named by no pool" VRAM) cannot grow unbounded across long sessions.
- **Exclude color RTs from Wine+AMD alias pool (`crates/larp-gpu/src/poolheap.rs`):** Excludes `ALLOW_RENDER_TARGET` color textures from the aliased heap on Wine/Proton + AMD (`LARP_ALIAS_NO_COLOR_RT`, default `true` on Wine+AMD) to prevent RADV DCC / fast-clear colored speck artifacts while keeping aliasing active for depth targets, UAV textures, and buffers.
- **Updated launcher updater (`linux/launcher/updater.py`) & R2/Radicle release docs (`docs/release-r2-radicle.md`).**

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

- **[freaky-larp-group/freaky-larp](https://gitlab.com/freaky-larp-group/freaky-larp)** (`2.0.0`) & **[DekompileDisDih/larp-xmem](https://git.gtahub.st/github/DekompileDisDih--larp-xmem.git)** (`1.6.1`) — the Linux/RADV performance fork that this branch builds on.
- **[iceboerg00/larp-amd](https://github.com/iceboerg00/larp-amd)** — the AMD fork behind the `rt-off` branch and AMD-specific fixes.
- **[larpcity/larp](https://github.com/larpcity/larp)** and **[gamingwithhomie/larp](https://github.com/gamingwithhomie/larp)**, and their contributors.
- **[VIctory](https://github.com/Marvisak/VIctory)** / **VIctory-RDNA1-Hybrid** / **VIctory-xmem** — original base and no-RT stand-in concepts.
- **Slaktarn700**, **lekrsu**, **Darner**, and **MrEikka/jaxe**.

Licensed under **GPL-3.0-or-later**. See [LICENSE](LICENSE).
