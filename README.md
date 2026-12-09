# larp-xmem

Linux + AMD RDNA 2–4 performance fork of `larpcity/larp`, combining upstream `v1.2.5` (`origin/main`) engine/stability updates with `release/linux-v1.2.3` Linux/RADV support, targeted CPU/GPU ports, and a standalone GUI launcher + AppImage — running cleanly on **stock RADV + stock Proton** with no custom Mesa/Wine patches required.

---

## Quick Start (Linux)

### Option A: AppImage (No repo clone needed)
1. Download `LarpXmem-x86_64.AppImage` from [Releases](https://github.com/DekompileDisDih/larp-xmem/releases).
2. `chmod +x LarpXmem-x86_64.AppImage && ./LarpXmem-x86_64.AppImage`
   The AppImage includes `umu-run` and `cabextract`; a separate installation of those tools is not required. Proton and the Steam Linux Runtime are still needed; umu can download its runtime on first use.
   The launcher is packaged against glibc 2.35 and uses the host's CA certificates for HTTPS. Explicit `SSL_CERT_FILE` or `SSL_CERT_DIR` settings are respected.
3. Pick your game executable & Proton build in **System**, then click **PLAY**

### Option B: Build from Source
```bash
# Arch / CachyOS
sudo pacman -S clang lld llvm directx-shader-compiler cabextract
cargo install --locked cargo-xwin   # or from AUR: paru -S cargo-xwin-bin

./linux/build.sh
./linux/setup.sh          # initializes Windows 11 prefix + fetches native d3dcompiler_47.dll & FSR DLLs
./linux/run.sh            # or launch the GUI: python3 linux/launcher/larp_launcher.py
```
- Press **`F9`** in-game for the performance overlay, **`F10`** for settings.

---

## Performance vs. Original `larp` (`v1.2.3-linux`)

Measured on **AMD RX 9060 XT (16 GB, RDNA 4)** at **3440×1440 Ultrawide**, RT ON (`play.log` real rendered frames before 2× FG; FSR 4 Quality / Balanced):

| Metric | Stock `larp v1.2.3-linux` | `larp-xmem` | Delta |
|---|---|---|---|
| **Real rendered FPS** | `14.7 – 19.4 fps` | **`28.8 – 37.5 fps`** (heavy 7.7k draws: `28.8`) | **~1.7×–2× real FPS** |
| **Displayed FPS (2× FSR FG)** | `~30 – 38 fps` | **`~58 – 75 fps`** | Smooth ultrawide |
| **GPU utilization** | `~75%` | **`95 – 99%`** (`98–99%` @ 7k–7.7k draws) | Zero CPU starvation |
| **`preparing` CPU time** | `20.6 – 30.7 ms/frame` | **`2.3 – 2.6 ms/frame`** | **~10×–12× faster** |
| **1% Lows (`p99` frame time)** | `71.3 – 107.2 ms` | **`31.6 – 44.2 ms`** | **~2.5× smoother** |
| **Frame-to-frame p95 delta** | `23.7 – 53.0 ms` | **`3.4 – 7.0 ms`** (median `1.0–1.4 ms`) | **7×–10× less stutter** |
| **Process RAM** | `10.2 GB` | **`6.6 – 7.0 GB`** | **-3.2 to -3.6 GB RAM** |
| **VRAM** | `12.4 GB` | **`8.9 – 10.0 GB`** | **-2.4 to -3.5 GB VRAM** |

---

## Why It's Better

- **Upstream `v1.2.5` + Linux merge base:** Combines `release/linux-v1.2.3` with upstream `v1.2.5` (`mimalloc`, macro-tile coalesced detiling, present fast-path, warm pipeline manifest + cached root signatures, parallel DXC shader builds, AMD Wave64 lane-mask fix, spatial/XMA/Opus audio fixes, queue fence/sparse-unmap/barrier/readback stability fixes, and `LARP_FSR_FG_VERSION` + FG pacing telemetry) plus 5 allocation-reuse commits (`descriptor/stage`, `finals`, `draw`/`primitive`, `frame`, `mips`).
- **Background mip texture pre-creation & non-blocking `mips` trim:** Pre-creates streamed D3D12 placed textures on background detile worker threads (instead of stalling the GPU submit thread on `CreatePlacedResource`), adds lock-free `mips::take` and O(1) `FastMap`/`FastSet` lookups in `tex_send`, cutting `mips` submit time 10×–15× (`0.16–0.39 ms`) and locking GPU utilization at `95–99%`.
- **ReBAR `GPU_UPLOAD` direct-write graphics heap (ON by default):** Writes announced graphics-heap updates directly into persistently mapped ReBAR VRAM (`LARP_REBAR_FED_HEAP=0` to disable; auto-falls back on non-ReBAR GPUs), slashing `small_send` 5×–10× and saving >1 GB VRAM + RAM.
- **Coalesced `ExecuteCommandLists` submissions:** Prepends `mips_send`, `texture_drain`, and readback pre-lists into the submission's single `GRAPHICS` `ExecuteCommandLists` batch, cutting `tex_send` ~45–50%.
- **Surgical native Rust recompilation (ON by default):** Replaces 52 hot pure-CPU title functions (`sync`, `lookup`, `alloc`, `lod`, `spatial`, `core_rt`, `jobs`, `stream_gc`) with native Rust (`LARP_RECOMP=0` to disable) while leaving GPU-touching paths on `larp`'s clean hooks.
- **AVX2 + BMI2 BCPack/BC7 decoder (`larp-formats`):** Replaces scalar BCPack with a 16-lane AVX2 rANS + BMI2 fast BC7 decoder (2.5×–3.8× texture decompression throughput, bit-exact with scalar fallback).
- **DirectStorage contiguous read merging:** Coalesces adjacent disk reads (≤4 MiB / ≤64 KiB gap), cutting Wine disk read syscalls ~2× during city streaming.
- **RADV GPU & async compute (ON by default):** Flat `global_store`/`global_atomic` UAV barrier fence fix, redundant UAV/global barrier deduplication, RADV hardware SDMA transfer queue (`LARP_RADV_TRANSFER_QUEUE=1`), true `D3D12_COMMAND_LIST_TYPE_COMPUTE` async compute (`LARP_ASYNC_COMPUTE=0` to disable), and opt-in deferred pixel discards (`LARP_DEFER_DISCARDS=1`, off by default for RDNA 2 testing).
- **Automatic physical-core thread spread (ON by default):** Automatically spreads title worker threads across distinct physical cores on symmetric/single-CCD SMT CPUs (`LARP_CORES=free` to disable) while keeping fast-core binding on hybrid/multi-CCD CPUs.
- **Zero-hassle Linux launcher & AppImage:** Auto-detects Steam/Flatpak/Snap Proton builds and native display resolution, sets up a Windows 11 prefix + native Windows SDK `d3dcompiler_47.dll` (no `winetricks`) + FSR 4 DLLs automatically, includes **FSR FG Version (`LARP_FSR_FG_VERSION`)**, **Button Prompts (`LARP_PROMPTS`)**, Texture Detail, and Stream Budget controls, and supports SHA-256-verified in-app updates.

---

## Recommended Settings

| Variable | Recommended | Why |
|---|---|---|
| `LARP_RADV_TRANSFER_QUEUE` | `1` | Unlocks RADV's hardware SDMA copy queue for host→GPU uploads (~2× lower frame time on AMD). |
| `LARP_UPSCALER` / `LARP_UPSCALER_SCALE` | `fsr` / `quality` (or `balanced`) | Native FSR upscaling (`balanced` adds +20% GPU headroom at ultrawide). |
| `LARP_FRAME_GENERATION` / `LARP_FRAME_GENERATOR` | `2x` / `fsr` | Smooth 50–60+ displayed FPS at 3440×1440 (set `off` when benchmarking real FPS). |
| `LARP_FRAME_RATE` | `30` (optional) | Locks just below average real FPS for a dead-flat frame-time graph. |
| `LARP_TEXTURE_DETAIL` / `--stream-budget` | `full` / `auto` | Lower to `1 level down` or `6144` MB on tighter VRAM cards. |
| `WINEDEBUG`, `VKD3D_DEBUG`, `DXVK_LOG_LEVEL` | `-all` / `none` | Eliminates Wine/vkd3d/DXVK logging overhead. |
| `GLIBC_TUNABLES` | `glibc.pthread.rseq=0` | Avoids glibc rseq overhead under Wine. |
| `RADV_PERFTEST=nosam` | **Do NOT set** | Disables ReBAR/SAM and hurts upload performance on split-memory `larp`. |


---
## Credits

- Mythical larp for rdna2/3 and Nvidia fixes
- larp-amd for amd specific fixes
- VIctory-xmem for fixes regarding shaders
- Slaktarn700 for launcher idea and few fixes
