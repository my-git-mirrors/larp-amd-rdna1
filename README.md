# larp-amd-rdna1

**larp-amd-rdna1** is a fork of [iceboerg00/larp-amd](https://github.com/iceboerg00/larp-amd) adding native **AMD RDNA 1 (Radeon RX 5000 series — RX 5700 XT, RX 5700, RX 5600 XT, RX 5500 XT)** compatibility to larp (the Xbox Series compatibility layer), while keeping full support for RDNA 2 / 3 / 4, NVIDIA, and Intel GPUs.

**This repository contains no game files, code or assets.** You supply your own. `larp-amd-rdna1` is not affiliated with or endorsed by any game developer or publisher.

---

## Branches

- **`rt-off`** (default): Fork of [iceboerg00/larp-amd](https://github.com/iceboerg00/larp-amd) (`amd-4.6.1`) + RDNA 1 no-RT mode — hardware-free mesh shader emulation, `SV_Barycentrics` fallbacks, miss-only shadow-ray replacements, and screen-space + asymmetric room-memory GI/reflection/haze stand-in. See [CHANGES.md](CHANGES.md).
- **`rt-off-xmem`**: Merges [DekompileDisDih/larp-xmem](https://git.gtahub.st/github/DekompileDisDih--larp-xmem.git) (`1.6.1` / `larpcity/larp v1.3.0`) + the full 4-pillar RDNA 1 no-RT compatibility layer. See `CHANGES.md` on that branch.

---

## What larp-amd-rdna1 adds over larp-amd

AMD RDNA 1 (GFX10.1 / Navi 10/12/14) lacks three D3D12 hardware features that Xbox Series titles expect: **Mesh Shaders**, **`SV_Barycentrics`**, and **DXR Tier 1.1 (inline ray tracing)**. `larp-amd-rdna1` bridges all three automatically on GPUs without them:

1. **Mesh-as-Compute + 3-Phase Batching:** Lowers mesh shaders to compute shaders + passthrough vertex shaders with 128-bit aligned VMEM loads/stores, a shared 160 MiB scratch ring buffer, and 3-phase batched deferred draw execution (synchronous stage capture, batched indirect conversion, single compute-to-graphics barrier, uninterrupted render pass).
2. **`SV_Barycentrics` & Weighted Interpolation Fallback:** Probes `OPTIONS3::BarycentricsSupported`, enables `bary_approx` by default on non-barycentric GPUs (`LARP_BARY_APPROX=0` overrides), matches `LARP_BARY` register rows across VS/GS/PS (including `SV_IsFrontFace`), and falls back cleanly for weighted-barycentric pixel shaders.
3. **No-RT Lighting, Reflections & Indoor Haze (`rt-off` / Mode A):**
   - Embedded `-DLARP_NO_RT=1` miss-only variants of the 5 `CS_TraceShadowRays_*` replacement shaders restore direct indoor ceiling lights and local-light shadow masks without DXR 1.1.
   - 9 screen-space ambient GI, reflection-miss, sky-probe, and volumetric haze stand-in hooks (`ambient.rs`) with LDS-tiled Wave64 gather, bright-weighted room irradiance, and asymmetric slow-decay room memory so turning away from lights stays naturally lit.
   - Unbuilt RT BVH walkers use a zero-stall empty-ready path.
4. **FSR 3.1.6 AA, 8 GB VRAM & Overlay Tuning:**
   - Fixes typeless depth/stencil usage flags passed to FidelityFX/FSR 3.1.6.
   - Adds `ultra quality` (`0.77`) alongside `native`, `quality`, `balanced`, `performance`, and `ultra performance` modes.
   - Auto-caps kept texture mip levels at `512 MiB` on `<= 8 GiB` VRAM cards (`LARP_KEPT_MIPS_MB=off` disables) to prevent PCIe shared-RAM spill on 8 GB RX 5700 / 5700 XT cards.
   - Includes all upstream `larp-amd` **4.6.1** improvements (Linux/Wine/RADV `LARP_NO_LIVE_QUADS` fix, automatic game TAA bypass under FSR, auto-lowered stream budget on `< 10 GiB` cards, 5 GPU/CPU submission optimizations, AMD Anti-Lag 2, FSR & XeSS frame generation, Hor+ ultrawide).

---

## Quick start

1. **Unpack** a `larp-amd` release package into a folder and replace `bin\larp.exe` and `bin\shader-replace\` with the ones built from this repo.
2. **Recommended console for 8 GB RX 5700 / 5700 XT:** **Xbox Series S** (`series-s.cmd`), with `resolution = 1920x1080` + `upscaler_mode = native` or `resolution = 2560x1440` + `upscaler_mode = quality`.
3. The first start builds shaders for your GPU once (~10–25 minutes); later starts take seconds.
4. In-game shortcuts: **F10** opens graphics settings (saved to `data\7952987A\settings.ini`), **F9** toggles the performance / VRAM / resolution / upscaler overlay.

| Your card | Recommended console |
|---|---|
| 12 GB or more | Xbox Series X |
| 8–10 GB (e.g. RX 5700 XT) | Xbox Series S |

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

## Troubleshooting

| Symptom | What to do |
|---|---|
| Coloured spots on lights under Linux / Wine / Proton + RADV | Fixed in upstream 4.6.1 (`LARP_NO_LIVE_QUADS` defaults off under Wine on AMD). |
| Tight VRAM / shared-RAM spill on 8 GB RX 5700 XT | Kept mips auto-cap at 512 MiB and stream budget auto-lowers under 10 GiB; if still tight at 1440p/4K, set `texture_detail = 1 level down` in **F10** or `stream_budget = 2500` in `options.ini`. |
| Short stutters while driving | Set `pipeline_wait = 8` (`LARP_PIPELINE_WAIT_MS=8`). |
| FSR frame generation stutters or flickers | Use `larp` pacing and disable Adrenalin's global Anti-Lag for `larp.exe`. |
| "memory allocation of ... bytes failed" | Ensure your OS page file / swap has enough headroom (~11 GB). |

---

## Building from source

Requires Rust (`rust-toolchain.toml`), Clang/MSVC Windows x64 toolchain, and `dxc` (DirectX Shader Compiler) on `PATH` (or via `DXC`).

```powershell
cargo build --release -p larp
```

Copy `target\release\larp.exe` (or `target\x86_64-pc-windows-msvc\release\larp.exe` when cross-compiling from Linux) into `bin\larp.exe`, and copy `target\shader-replace\*` into `bin\shader-replace\`. Every `LARP_*` switch is documented in [docs/environment-variables.md](docs/environment-variables.md).

---

## Credits and license

- **[iceboerg00/larp-amd](https://github.com/iceboerg00/larp-amd)** — the upstream AMD fork that `larp-amd-rdna1` builds directly on.
- **[larp](https://github.com/larpcity/larp)** and **[gamingwithhomie/larp](https://github.com/gamingwithhomie/larp)**, and their contributors.
- **[VIctory](https://github.com/Marvisak/VIctory)** by Marvisak and contributors, the base of larp.
- **[Darner](https://github.com/tyr0nsur/Darner)** (DualSense, button prompts, mouse camera) and **MrEikka/jaxe** (RX 6000 fixes).

Licensed under **GPL-3.0-or-later**. See [LICENSE](LICENSE).
