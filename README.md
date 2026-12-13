# larp-amd-rdna1

**larp-amd-rdna1** adds native **AMD RDNA 1 (Radeon RX 5000 series — RX 5700 XT, RX 5700, RX 5600 XT, RX 5500 XT)** compatibility to `larp` (the Xbox Series compatibility layer), while keeping full native hardware support for RDNA 2 / 3 / 4, NVIDIA, and Intel GPUs.

**This repository contains no game files, code or assets.** You supply your own. `larp-amd-rdna1` is not affiliated with or endorsed by any game developer or publisher.

---

## Branches

Each branch maintains its own `version.toml` manifest and `CHANGES.md` detailing exact upstream differences:

| Branch | Base (`larpcity/larp`) | Merged Project | Best For |
|---|---|---|---|
| **`rt-off`** *(default, active)* | `1.2` (`6b5c936`) | [iceboerg00/larp-amd](https://github.com/iceboerg00/larp-amd) `4.6.1` | **Windows & baseline stability** — full `larp-amd 4.6.1` AMD/Adrenalin suite (`amdgen`, Anti-Lag 2, RX 6000 workarounds) + 4-pillar RDNA 1 no-RT layer + `MrEikka/jaxe` 8 GB VRAM residency/heap-packing/RAM/DoF/awake ports. See [CHANGES.md](CHANGES.md). |
| **`rt-off-freaky`** *(active)* | `1.3.0` (`c9aa30a`) | [freaky-larp-group/freaky-larp](https://gitlab.com/freaky-larp-group/freaky-larp) `2.1.1` | **Recommended for Linux / RADV & max FPS** — `larp v1.3.0`, `mimalloc`, `larp-recomp`, direct ReBAR `GPU_UPLOAD` writes (`LARP_REBAR_FED_HEAP`, `LARP_REBAR_BUFOBJ`, `LARP_REBAR_TAKEN`), static-sampler PSO caching, Wine+AMD allocator/alias fixes, `2560x1080` ultrawide, photo mode, offline DLC licenses, `MrEikka/jaxe` VRAM/RAM/DoF/awake ports + 4-pillar RDNA 1 no-RT layer. |
| **`rt-off-vodka`** *(active)* | `1.3` (`ad61e45`) | [skuza-oss/vodka](https://github.com/skuza-oss/vodka) `0.7.0` + [VGLALALA/vodka-rdna](https://github.com/VGLALALA/vodka-rdna) `1.3.1` | **VODKA runtime (`vodka.exe`) on RDNA 1** — VODKA `v0.7.0` (aiming zoom hitch fix, background saves, first-person FOV, Tequila `v0.2.0`, tight-VRAM texture blocks, native DoF toggle, `residency.rs`, `ownedslab.rs`, `detile_gpu.rs`) + `vodka-rdna v1.3.0..v1.3.1` AMD/RADV fixes (no AMD fast-FP, classifier UINT, RADV wave64 facial animation, `slotfree` release hold + `t255` CBV guard, RDNA 2 glass exclusion) + 4-pillar RDNA 1 no-RT layer. See [CHANGES.md](CHANGES.md). |
| `rt-off-xmem` *(legacy)* | `1.3.0` (`437167f`) | [DekompileDisDih/larp-xmem](https://git.gtahub.st/github/DekompileDisDih--larp-xmem.git) `1.6.1` | Superseded by `rt-off-freaky` (which continues `larp-xmem 1.6.1`). |

---

## Release Naming & Provenance

Every release bundles builds from all branches under a single release tag, using underscore-separated filenames generated from each branch's [version.toml](version.toml):

```text
larp-amd-rdna1_v<fork>_<branch>_<merged><merged_ver>_<base><base_ver>_<short_sha>.zip
```

Examples:
- `larp-amd-rdna1_v0.3.0_rt-off_amd4.6.1_larp1.2_<sha>.zip`
- `larp-amd-rdna1_v0.3.0_rt-off-freaky_freaky2.1.1_larp1.3.0_<sha>.zip`

Each archive ships with `bin/larp.exe` (with the build version embedded into `play.log` and the title bar), matching `bin/shader-replace/`, `version.toml`, `BUILD.txt`, `CHANGES.md`, `README.md`, and `LICENSE`.

---

## What `larp-amd-rdna1` Adds (4 RDNA 1 Pillars)

AMD RDNA 1 (GFX10.1 / Navi 10/12/14) lacks three D3D12 hardware features that Xbox Series titles expect: **SM 6.6 Mesh Shaders**, **`SV_Barycentrics`**, and **DXR Tier 1.1 (inline ray tracing)**. All branches bridge these automatically on GPUs without them:

1. **Mesh-as-Compute + 3-Phase Batching:** Lowers mesh shaders to compute shaders + passthrough vertex shaders with 128-bit aligned VMEM loads/stores, a shared 160 MiB scratch ring buffer, and 3-phase batched deferred draw execution (synchronous stage capture, batched indirect conversion, single compute-to-graphics barrier, uninterrupted render pass).
2. **`SV_Barycentrics` & Weighted Interpolation Fallback:** Probes `OPTIONS3::BarycentricsSupported`, enables `bary_approx` by default on non-barycentric GPUs (`LARP_BARY_APPROX=0` overrides), matches `LARP_BARY` register rows across VS/GS/PS (including `SV_IsFrontFace`), and falls back cleanly for weighted-barycentric pixel shaders.
3. **No-RT Lighting, Reflections & Indoor Haze (`rt-off` / Mode A):**
   - Embedded `-DLARP_NO_RT=1` miss-only variants of the 5 `CS_TraceShadowRays_*` replacement shaders (both 1M and 2M descriptor-heap variants on `rt-off-xmem` & `rt-off-freaky`) restore direct indoor ceiling lights and local-light shadow masks without DXR 1.1 or `LARP_ALLOW_NO_RT=1`.
   - 9 screen-space ambient GI, reflection-miss, sky-probe, and volumetric haze stand-in hooks (`ambient.rs`) with LDS-tiled Wave64 gather, bright-weighted room irradiance, and asymmetric slow-decay room memory so turning away from indoor lights stays naturally lit.
   - Unbuilt RT BVH walkers use a zero-stall `empty_ready()` path.
4. **FSR 3.1.6 AA, 8 GB VRAM / RAM Protection, QoL & F9 Overlay:**
   - Fixes typeless depth/stencil usage flags passed to FidelityFX / FSR 3.1.6 and adds the `ultra quality` (`0.77`) preset alongside `native`, `quality`, `balanced`, `performance`, and `ultra performance`.
   - Auto-caps kept texture mip levels at `512 MiB` on `<= 8 GiB` VRAM cards (`LARP_KEPT_MIPS_MB=off` disables) to prevent PCIe shared-RAM spill on 8 GB RX 5700 / 5700 XT cards.
   - Ported from [MrEikka/jaxe](https://git.gtahub.st/MrEikka/jaxe) (GPL-3.0-or-later): D3D12 VRAM residency priorities (`LARP_RESIDENCY_PRIORITY`, keeps render targets/depth buffers resident on 8 GB GPUs), 256 KiB shared small-copy heaps (`LARP_PACK_COPIES`, saves ~1 GB VRAM on AMD), ≤24 GiB RAM auto memory saver (`LARP_MEMORY_SAVER`), optional binary Depth-of-Field disable (`LARP_DOF=off` / `LARP_NO_DOF=1`), foreground display keep-awake, and opt-in shared owned-copy slabs (`LARP_OWNED_SLAB=1`).
   - Adds `Res` (`render -> output`) and `Upscale` (`FSR 3.1.6 <mode>`) rows to the **F9** performance overlay.

---

## Quick Start

1. **Unpack** your chosen release `.zip` into your `larp` runtime folder, replacing `bin/larp.exe` and `bin/shader-replace/`.
2. **Recommended console for 8 GB RX 5700 / 5700 XT:** **Xbox Series S** (`series-s.cmd`), with `resolution = 1920x1080` + `upscaler_mode = native` or `resolution = 2560x1440` + `upscaler_mode = quality`.
3. The first start builds shaders for your GPU once (~5–20 minutes); later starts take seconds.
4. In-game shortcuts: **F9** toggles the performance / VRAM / resolution / upscaler overlay, **F10** opens graphics & language settings (saved to `data/7952987A/settings.ini`), **F12** saves a PNG screenshot (`rt-off-xmem` / `rt-off-freaky`).

| Your card | Recommended console |
|---|---|
| 12 GB or more | Xbox Series X |
| 8–10 GB (e.g. RX 5700 XT) | Xbox Series S |

---

## Tested On

| Component | Details |
|---|---|
| **CPU** | AMD Ryzen 9 5900X (12-Core) |
| **GPU** | AMD Radeon RX 5700 XT (RDNA 1 / Navi 10, 8 GB VRAM) |
| **RAM** | 32 GB |
| **OS** | CachyOS Linux (`7.3.8-1-cachyos`) |
| **Driver / Runtime** | Mesa `26.3.1` (`RADV NAVI10`), Wine / Proton + VKD3D-Proton |
| **Tested presets** | Xbox Series S mode — `1920x1080` (FSR 3.1.6 Native) & `2560x1440` (FSR 3.1.6 Quality) |

---

## Troubleshooting

| Symptom | What to do |
|---|---|
| Coloured spots on lights under Linux / Wine / Proton + RADV | Fixed on `rt-off` (`LARP_NO_LIVE_QUADS` defaults off under Wine on AMD) and further hardened on `rt-off-freaky` (`LARP_ALIAS_NO_COLOR_RT=1` default). |
| Tight VRAM / shared-RAM spill on 8 GB RX 5700 XT | Kept mips auto-cap at 512 MiB and stream budget auto-lowers under 10 GiB; try `rt-off-freaky` with `LARP_RAM_TRIM_FREE=1`, lower `texture_detail = 1 level down` in **F10**, or tune `stream_budget` (e.g. `2500`–`3000`) in `options.ini`. |
| Short stutters while driving | Set `pipeline_wait = 8` (`LARP_PIPELINE_WAIT_MS=8`). |
| FSR frame generation stutters or flickers | Use `larp` pacing and disable Adrenalin's global Anti-Lag for `larp.exe`. |
| F9 / F10 overlay is not in English | Set `language = en` in `data/7952987A/settings.ini` or switch it live in **F10**. |
| "memory allocation of ... bytes failed" | Ensure your OS page file / swap has enough headroom (~11 GB). On ≤24 GB RAM PCs, `LARP_MEMORY_SAVER` auto-enables to reclaim idle caches sooner. |
| Want extra FPS / no DoF blur | Set `LARP_DOF=off` (or `LARP_NO_DOF=1`). |
| GPU hang / `DXGI_ERROR_DEVICE_HUNG` on Windows | Run with `LARP_D3D12_DRED=1` and attach the tail of `logs/play.log` so DRED names the exact shader and faulting resource. |

---

## Building from Source

Requires Rust (`rust-toolchain.toml`), Clang/MSVC Windows x64 toolchain, and `dxc` (DirectX Shader Compiler) on `PATH` (or via `DXC`).

```powershell
cargo build --release -p larp
```

Copy `target\release\larp.exe` (or `target\x86_64-pc-windows-msvc\release\larp.exe` when cross-compiling from Linux) into `bin\larp.exe`, and copy `target\shader-replace\*` into `bin\shader-replace\`. Every `LARP_*` switch is documented in [docs/environment-variables.md](docs/environment-variables.md).

---

## Credits and License

- **[iceboerg00/larp-amd](https://github.com/iceboerg00/larp-amd)** — upstream AMD fork behind `rt-off`.
- **[skuza-oss/vodka](https://github.com/skuza-oss/vodka)** (`v0.7.0`) & **[VGLALALA/vodka-rdna](https://github.com/VGLALALA/vodka-rdna)** (`v1.3.1`) — upstream VODKA base and AMD/RADV fixes behind `rt-off-vodka`.
- **[freaky-larp-group/freaky-larp](https://gitlab.com/freaky-larp-group/freaky-larp)** (`2.1.1`) & **[DekompileDisDih/larp-xmem](https://git.gtahub.st/github/DekompileDisDih--larp-xmem.git)** (`1.6.1`) — Linux/RADV performance forks behind `rt-off-freaky` and `rt-off-xmem`.
- **[MrEikka/jaxe](https://git.gtahub.st/MrEikka/jaxe)** (GPL-3.0-or-later, and its upstream GPL-3.0 contributors) — source of the ported `residency.rs` (D3D12 VRAM residency priorities), `copyheaps.rs` (256 KiB shared small-copy heaps), `ownedslab.rs` (opt-in shared owned-copy slabs), `memory_saver.rs` (≤24 GiB RAM idle-cache policy), `nodof.rs` (GFX10 DoF CoC clamp patch), and `display_awake.rs` (foreground display keep-awake) modules, plus RX 6000 fixes.
- **[larpcity/larp](https://github.com/larpcity/larp)** and **[gamingwithhomie/larp](https://github.com/gamingwithhomie/larp)**, and their contributors.
- **[VIctory](https://github.com/Marvisak/VIctory)** / **VIctory-RDNA1-Hybrid** / **VIctory-xmem** — original base and no-RT stand-in concepts.
- **[Darner](https://github.com/tyr0nsur/Darner)** (DualSense, button prompts, mouse camera), **Slaktarn700**, and **lekrsu**.

Licensed under **GPL-3.0-or-later**. See [LICENSE](LICENSE).
