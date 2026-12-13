#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
SCRIPT_PATH="$SCRIPT_DIR/$(basename "${BASH_SOURCE[0]}")"
# shellcheck source=/dev/null
source "$SCRIPT_DIR/common.sh"

REPO_ROOT="$(larp_repo_root)"
larp_load_config "$REPO_ROOT"

DRY_RUN=0
RUN_SETUP=0
NO_TAIL=0
PRINT_ENV=0
PROFILE="release"
GAME_ARG=""
PASS_ARGS=()

usage() {
  cat <<'EOF'
Usage: linux/run.sh [options] [game_exe_or_dir] [-- extra larp args...]

Launch an Xbox Series title via larp.exe inside Proton (umu-run).

Options:
  --dry-run                Prepare without passing --execute to larp.exe
  --setup                  Run linux/setup.sh before launching
  --profile <name>         Binary profile: release (default), diag, or tracy
  --gpu <auto|nvidia|amd>  Override GPU vendor detection
  --no-tail                Do not stream play.log to stdout while running
  --print-env              Print resolved environment and command, then exit
  -h, --help               Show this help message
EOF
}

ORIG_ARGS=("$@")
while [[ $# -gt 0 ]]; do
  case "$1" in
    --dry-run)
      DRY_RUN=1
      shift
      ;;
    --setup)
      RUN_SETUP=1
      shift
      ;;
    --profile)
      if [[ $# -lt 2 ]]; then
        printf 'error: --profile requires an argument.\n' >&2
        exit 1
      fi
      PROFILE="$2"
      shift 2
      ;;
    --gpu)
      if [[ $# -lt 2 ]]; then
        printf 'error: --gpu requires auto, nvidia, or amd.\n' >&2
        exit 1
      fi
      export LARP_LINUX_GPU="$2"
      shift 2
      ;;
    --no-tail)
      NO_TAIL=1
      shift
      ;;
    --print-env)
      PRINT_ENV=1
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    --)
      shift
      PASS_ARGS+=("$@")
      break
      ;;
    -*)
      PASS_ARGS+=("$1")
      shift
      ;;
    *)
      if [[ -z "$GAME_ARG" ]]; then
        GAME_ARG="$1"
      else
        PASS_ARGS+=("$1")
      fi
      shift
      ;;
  esac
done

case "$PROFILE" in
  release|diag|tracy) ;;
  *)
    printf 'error: invalid profile "%s" (expected release, diag, or tracy).\n' "$PROFILE" >&2
    exit 1
    ;;
esac

if [[ "$RUN_SETUP" -eq 1 && "$PRINT_ENV" -eq 0 ]]; then
  "$SCRIPT_DIR/setup.sh"
fi

if [[ "$PRINT_ENV" -eq 0 ]] && ! command -v umu-run >/dev/null 2>&1; then
  larp_reexec_in_nix "$REPO_ROOT" "$SCRIPT_PATH" "${ORIG_ARGS[@]}" || true
  printf 'error: umu-run is required to launch larp under Proton.\n' >&2
  if [[ -f "$REPO_ROOT/flake.nix" ]]; then
    printf 'Install umu-launcher or run: nix develop "%s"\n' "$REPO_ROOT" >&2
  else
    printf 'Install umu-launcher.\n' >&2
  fi
  exit 1
fi

GAME_INPUT="${GAME_ARG:-${LARP_GAME_EXE:-}}"
if [[ -z "$GAME_INPUT" ]]; then
  printf 'error: no game executable specified.\n' >&2
  printf 'Pass /path/to/game_scarlett_master.exe or set LARP_GAME_EXE in ~/.config/larp/linux.env.\n' >&2
  exit 1
fi

if [[ -d "$GAME_INPUT" ]]; then
  if [[ -f "$GAME_INPUT/game_scarlett_master.exe" ]]; then
    GAME_EXE="$GAME_INPUT/game_scarlett_master.exe"
  elif [[ -f "$GAME_INPUT/game/game_scarlett_master.exe" ]]; then
    GAME_EXE="$GAME_INPUT/game/game_scarlett_master.exe"
  else
    printf 'error: could not find game_scarlett_master.exe inside directory "%s".\n' "$GAME_INPUT" >&2
    exit 1
  fi
else
  GAME_EXE="$GAME_INPUT"
fi

if [[ ! -f "$GAME_EXE" ]]; then
  printf 'error: game executable not found: %s\n' "$GAME_EXE" >&2
  exit 1
fi
GAME_EXE="$(larp_abspath "$GAME_EXE")"
GAME_DIR="$(dirname "$GAME_EXE")"

LARP_EXE="$REPO_ROOT/target/x86_64-pc-windows-msvc/$PROFILE/larp.exe"
if [[ ! -f "$LARP_EXE" && -f "$REPO_ROOT/bin/larp.exe" ]]; then
  # Release package layout: prebuilt binary beside the linux/ folder.
  LARP_EXE="$REPO_ROOT/bin/larp.exe"
fi
if [[ ! -f "$LARP_EXE" ]]; then
  printf 'error: larp.exe not found at %s\n' "$LARP_EXE" >&2
  printf 'Build it first with: %s/build.sh%s, or use a release package (bin/larp.exe).\n' "$SCRIPT_DIR" "$([[ "$PROFILE" == "release" ]] || printf ' --%s' "$PROFILE")" >&2
  exit 1
fi

PROTON_DIR="$(larp_find_proton || true)"
if [[ -z "$PROTON_DIR" ]]; then
  printf 'error: no Steam Proton installation found. Set PROTONPATH=/path/to/proton.\n' >&2
  exit 1
fi

if [[ ! -f "$WINEPREFIX/pfx/system.reg" ]]; then
  printf 'warning: Proton prefix %s is not initialized yet; run %s/setup.sh first for best results.\n' "$WINEPREFIX" "$SCRIPT_DIR" >&2
elif larp_has_old_d3dcompiler; then
  printf 'warning: d3dcompiler_47.dll is an outdated 2013 version; run %s/setup.sh to update it for host ray tracing.\n' "$SCRIPT_DIR" >&2
elif ! larp_has_native_d3dcompiler; then
  printf 'warning: native d3dcompiler_47.dll is not installed in %s/pfx; host ray tracing will stay disabled until %s/setup.sh runs.\n' "$WINEPREFIX" "$SCRIPT_DIR" >&2
fi

if [[ -n "${LARP_RESOLUTION:-}" ]]; then
  printf 'warning: LARP_RESOLUTION=%s is set; Xbox Series X builds allocate a fixed 64 MiB 4K backbuffer arena and can assert on lower resolutions.\n' "$LARP_RESOLUTION" >&2
fi

GPU_VENDOR="$(larp_detect_gpu)"
CPUS="$(nproc 2>/dev/null || echo 8)"
PRELOAD_DEFAULT="$(( (CPUS * 3) / 4 ))"
[[ "$PRELOAD_DEFAULT" -lt 4 ]] && PRELOAD_DEFAULT=4
[[ "$PRELOAD_DEFAULT" -gt 18 ]] && PRELOAD_DEFAULT=18

DSTORAGE_DEFAULT="$(( CPUS / 3 ))"
[[ "$DSTORAGE_DEFAULT" -lt 2 ]] && DSTORAGE_DEFAULT=2
[[ "$DSTORAGE_DEFAULT" -gt 6 ]] && DSTORAGE_DEFAULT=6

export GAMEID="${GAMEID:-umu-default}"
export PROTONPATH="$PROTON_DIR"
# When LARP_PIPELINE_BLOBS=0 (#732 RADV/RDNA2 workaround), avoid forcing
# vkd3d-proton's pipeline_library_app_cache unless the user set VKD3D_CONFIG.
_blobs_lower="${LARP_PIPELINE_BLOBS:-1}"
_blobs_lower="${_blobs_lower,,}"
if [[ "$_blobs_lower" != "0" && "$_blobs_lower" != "off" ]]; then
  export VKD3D_CONFIG="${VKD3D_CONFIG:-pipeline_library_app_cache}"
fi

export LARP_CACHE_DIR="${LARP_CACHE_DIR:-$(larp_to_wine_path "$LARP_LINUX_CACHE")}"
export LARP_DATA_DIR="${LARP_DATA_DIR:-$(larp_to_wine_path "$LARP_LINUX_DATA/data")}"

SHADER_REPLACE_DIR="$REPO_ROOT/target/shader-replace"
if [[ ! -d "$SHADER_REPLACE_DIR" && -d "$REPO_ROOT/bin/shader-replace" ]]; then
  # Release package layout.
  SHADER_REPLACE_DIR="$REPO_ROOT/bin/shader-replace"
fi
if [[ -d "$SHADER_REPLACE_DIR" && -z "${LARP_SHADER_REPLACE:-}" ]]; then
  export LARP_SHADER_REPLACE
  LARP_SHADER_REPLACE="$(larp_to_wine_path "$SHADER_REPLACE_DIR")"
fi

export LARP_FRAME_RATE="${LARP_FRAME_RATE:-60}"
# Leave LARP_PRELOAD_THREADS unset unless the user chose one so larp's
# RAM- and UMA-aware worker cap protects 16 GB systems and handhelds (#456, #755).
export LARP_DSTORAGE_WORKERS="${LARP_DSTORAGE_WORKERS:-$DSTORAGE_DEFAULT}"
export LARP_DSTORAGE_STAGING_MB="${LARP_DSTORAGE_STAGING_MB:-128}"
export LARP_DSTORAGE_CACHE_GB="${LARP_DSTORAGE_CACHE_GB:-64}"

dlss_symlinks=()
d4r_staged=0
# If an older linux.env has LARP_FRAME_GENERATOR="auto", unset it so GPU
# defaults (and larp.exe's built-in auto-selection) apply cleanly.
_fg_init="${LARP_FRAME_GENERATOR:-}"
if [[ "${_fg_init,,}" == "auto" ]]; then
  unset LARP_FRAME_GENERATOR
fi

case "$GPU_VENDOR" in
  nvidia)
    export PROTON_FORCE_NVAPI="${PROTON_FORCE_NVAPI:-1}"
    export VKD3D_FILTER_DEVICE_NAME="${VKD3D_FILTER_DEVICE_NAME:-NVIDIA}"
    export DXVK_FILTER_DEVICE_NAME="${DXVK_FILTER_DEVICE_NAME:-NVIDIA}"
    export __GL_SHADER_DISK_CACHE="${__GL_SHADER_DISK_CACHE:-1}"
    export __GL_SHADER_DISK_CACHE_SKIP_CLEANUP="${__GL_SHADER_DISK_CACHE_SKIP_CLEANUP:-1}"
    export __GL_SHADER_DISK_CACHE_PATH="${__GL_SHADER_DISK_CACHE_PATH:-$LARP_LINUX_CACHE/gl-shader-cache}"
    # Keep NVIDIA's v4 (64-bit offset) disk cache format when using a custom cache path,
    # otherwise the driver falls back to v3 (32-bit offsets) and recompiles past 4 GiB.
    export __GL_SHADER_DISK_CACHE_FORMAT_COMPATIBILITY="${__GL_SHADER_DISK_CACHE_FORMAT_COMPATIBILITY:-0}"

    if [[ -e "$LARP_LINUX_DLSS_DIR/nvngx_dlss.dll" ]]; then
      export LARP_DLSS_PATH="${LARP_DLSS_PATH:-$(larp_to_wine_path "$LARP_LINUX_DLSS_DIR")}"
      export LARP_UPSCALER="${LARP_UPSCALER:-dlss}"
      export LARP_UPSCALER_SCALE="${LARP_UPSCALER_SCALE:-balanced}"
      export LARP_REFLEX="${LARP_REFLEX:-boost}"
      dlss_symlinks+=("$LARP_LINUX_DLSS_DIR/nvngx_dlss.dll")
      if [[ -e "$LARP_LINUX_DLSS_DIR/nvngx_dlssg.dll" ]]; then
        export LARP_FRAME_GENERATION="${LARP_FRAME_GENERATION:-2x}"
        export LARP_FRAME_GENERATOR="${LARP_FRAME_GENERATOR:-dlss}"
        dlss_symlinks+=("$LARP_LINUX_DLSS_DIR/nvngx_dlssg.dll")
      fi
      if [[ -e "$LARP_LINUX_DLSS_DIR/nvngx_dlssd.dll" ]]; then
        dlss_symlinks+=("$LARP_LINUX_DLSS_DIR/nvngx_dlssd.dll")
      fi
    fi
    ;;
  amd)
    export AMD_VULKAN_ICD="${AMD_VULKAN_ICD:-RADV}"
    # The glass prepass is left out for AMD's Windows compiler (amdxc64), which
    # RADV is not: keep it.
    export LARP_AMD_GLASS_PREPASS="${LARP_AMD_GLASS_PREPASS:-1}"
    # On >=6C/12T CPUs with AMD RADV, unlock native Async Compute
    # (LARP_SUBRENDER_WORKERS=5) paired with deferred size-threshold command-list
    # coalescing (LARP_DEFER_LISTS=1 + LARP_COALESCE_THIN_LISTS=1) and
    # submit-ahead batch merging (LARP_SUBMIT_AHEAD=1). Verified +29% in dense
    # 10k-draw city scenes and p99 58.6 -> 53.7 ms / delta p95 10.0 ms; explicit
    # env vars still override.
    if [[ "$(nproc 2>/dev/null || echo 0)" -ge 12 ]]; then
      export LARP_SUBRENDER_WORKERS="${LARP_SUBRENDER_WORKERS:-5}"
      export LARP_DEFER_LISTS="${LARP_DEFER_LISTS:-1}"
      export LARP_COALESCE_THIN_LISTS="${LARP_COALESCE_THIN_LISTS:-1}"
      export LARP_SUBMIT_AHEAD="${LARP_SUBMIT_AHEAD:-1}"
    fi
    # Detect RDNA 4 (GFX12: 0x75xx) and RDNA 2 (GFX10.3) once:
    # - RDNA 4 defaults to FSR 4 (FP8).
    # - RDNA 3 defaults to FSR 3.1 (FSR 4 INT8 opt-in).
    # - RDNA 2 has no WMMA hardware, so FSR 4 is disabled and forced to FSR 3.1.
    _is_rdna4=0
    _is_rdna2=0
    for _dev in /sys/class/drm/card*/device; do
      [[ -r "$_dev/vendor" && -r "$_dev/device" ]] || continue
      [[ "$(cat "$_dev/vendor" 2>/dev/null)" == "0x1002" ]] || continue
      _did="$(cat "$_dev/device" 2>/dev/null)"
      case "${_did,,}" in
        0x75*) _is_rdna4=1 ;;
        0x73a*|0x73b*|0x73c*|0x73d*|0x73e*|0x73f*|0x163f|0x1435|0x1681|0x164d|0x1506|0x164e)
          _is_rdna2=1 ;;
      esac
    done
    # FSR 4 in place of FSR 3.1, when this Proton can (larp_proton_has_fsr4).
    fsr4_model="${LARP_FSR4_MODEL:-}"
    if [[ "$_is_rdna2" -eq 1 ]]; then
      fsr4_model="off"
    elif [[ -z "$fsr4_model" && "${LARP_FSR4_INT8:-0}" == "1" ]]; then
      fsr4_model="int8"
    elif [[ -z "$fsr4_model" ]]; then
      if [[ "$_is_rdna4" -eq 1 ]]; then
        fsr4_model="fp8"
      else
        fsr4_model="off"
      fi
    fi
    case "${fsr4_model,,}" in
      int8)
        export PROTON_FSR4_RDNA3_UPGRADE="${PROTON_FSR4_RDNA3_UPGRADE:-1}"
        export PROTON_FSR4_UPGRADE="${PROTON_FSR4_UPGRADE:-1}"
        export FSR4_MODEL="${FSR4_MODEL:-int8}"
        case ",${DXIL_SPIRV_CONFIG:-}," in
          *,wmma_rdna3_workaround,*) ;;
          ,,) export DXIL_SPIRV_CONFIG="wmma_rdna3_workaround" ;;
          *) export DXIL_SPIRV_CONFIG="${DXIL_SPIRV_CONFIG},wmma_rdna3_workaround" ;;
        esac
        ;;
      off|none|3.1)
        export LARP_FSR4_MODEL="off"
        export PROTON_FSR4_UPGRADE=0
        export PROTON_FSR4_RDNA3_UPGRADE=0
        export PROTON_FFX4_UPGRADE=0
        unset FSR4_MODEL
        # Proton copies amdxcffx64.dll into the Wine prefix on FSR 4 runs; remove
        # any stale copy and disable the DLL override so FidelityFX stays on FSR 3.1.
        rm -f "$WINEPREFIX/drive_c/windows/system32/amdxcffx64.dll" \
              "$WINEPREFIX/drive_c/windows/system32/umu/amdxcffx64.dll" \
              "$WINEPREFIX/drive_c/windows/syswow64/amdxcffx64.dll" 2>/dev/null || true
        export WINEDLLOVERRIDES="${WINEDLLOVERRIDES:+$WINEDLLOVERRIDES;}amdxcffx64=d"
        ;;
      fp8)
        if larp_proton_has_fsr4 "$PROTON_DIR"; then
          export PROTON_FSR4_UPGRADE="${PROTON_FSR4_UPGRADE:-1}"
        fi
        ;;
    esac
    if [[ -z "${LARP_FSR_PATH:-}" && -f "$LARP_LINUX_FSR_DIR/amd_fidelityfx_loader_dx12.dll" ]]; then
      LARP_FSR_PATH="$(larp_to_wine_path "$LARP_LINUX_FSR_DIR")"
      export LARP_FSR_PATH
    elif [[ -z "${LARP_FSR_PATH:-}" && -f "$REPO_ROOT/bin/fsr/amd_fidelityfx_loader_dx12.dll" ]]; then
      # Release package: the DLLs it ships.
      LARP_FSR_PATH="$(larp_to_wine_path "$REPO_ROOT/bin/fsr")"
      export LARP_FSR_PATH
    fi
    if [[ "${LARP_RADV_TRANSFER_QUEUE:-0}" == "1" ]]; then
      case ",${RADV_EXPERIMENTAL:-}," in
        *,transfer_queue,*) ;;
        ,,) export RADV_EXPERIMENTAL="transfer_queue" ;;
        *) export RADV_EXPERIMENTAL="${RADV_EXPERIMENTAL},transfer_queue" ;;
      esac
    fi
    # D4R: NVIDIA's DLSS on the Radeon through d4r (larp_d4r_ready).
    # Only stage d4r + VK_LAYER_NVXRT_nvx when the user actually picked d4r
    # upscaling or dlss frame generation, so switching back to FSR cleanly
    # unstages d4r's symlinks and Vulkan layer.
    if larp_d4r_ready "$LARP_LINUX_D4R_DIR"; then
      export LARP_UPSCALER="${LARP_UPSCALER:-d4r}"
      export LARP_UPSCALER_SCALE="${LARP_UPSCALER_SCALE:-balanced}"
      _upscaler_lc="${LARP_UPSCALER:-}"
      _fg_lc="${LARP_FRAME_GENERATOR:-}"
      if [[ "${_upscaler_lc,,}" == "d4r" || "${_fg_lc,,}" == "dlss" ]]; then
        d4r_staged=1
      fi
    fi
    if [[ -n "${LARP_FSR_PATH:-}" ]]; then
      export LARP_UPSCALER="${LARP_UPSCALER:-fsr}"
      export LARP_UPSCALER_SCALE="${LARP_UPSCALER_SCALE:-balanced}"
    fi
    if [[ -z "${LARP_XESS_PATH:-}" && -f "$LARP_LINUX_XESS_DIR/libxell.dll" ]]; then
      LARP_XESS_PATH="$(larp_to_wine_path "$LARP_LINUX_XESS_DIR")"
      export LARP_XESS_PATH
    elif [[ -z "${LARP_XESS_PATH:-}" && -f "$REPO_ROOT/bin/xess/libxell.dll" ]]; then
      LARP_XESS_PATH="$(larp_to_wine_path "$REPO_ROOT/bin/xess")"
      export LARP_XESS_PATH
    fi
    # AMD RDNA 2 (GFX10.3) auto-workarounds under RADV (_is_rdna2 detected above):
    # - LARP_RT_COPY_SRV=1 fixes corrupted host RT position copies on RDNA 2.
    # - LARP_BARRIER_PFP_SYNC=1 prevents progressive corruption on Mesa 26.3+ RADV.
    if [[ "$_is_rdna2" -eq 1 ]]; then
      export LARP_RT_COPY_SRV="${LARP_RT_COPY_SRV:-1}"
      if [[ -z "${LARP_BARRIER_PFP_SYNC:-}" ]]; then
        _ldconfig="$(PATH="$PATH:/sbin:/usr/sbin" command -v ldconfig 2>/dev/null || true)"
        _radv_so=""
        if [[ -n "$_ldconfig" ]]; then
          _radv_so="$("$_ldconfig" -p 2>/dev/null | awk '/libvulkan_radeon\.so.*x86-64/ && !found {print $NF; found=1}')"
        fi
        for _cand in /usr/lib/libvulkan_radeon.so /usr/lib64/libvulkan_radeon.so /usr/lib/x86_64-linux-gnu/libvulkan_radeon.so; do
          [[ -z "$_radv_so" && -f "$_cand" ]] && _radv_so="$_cand"
        done
        if [[ -n "$_radv_so" ]] && grep -aoE 'Mesa (26\.[3-9]|2[7-9]\.|[3-9][0-9]\.)' "$_radv_so" >/dev/null 2>&1; then
          export LARP_BARRIER_PFP_SYNC=1
        fi
      fi
    fi
    ;;
esac

# HDR10 on Linux/Proton requires the Wayland driver + PROTON_ENABLE_HDR=1.
# Skip forcing PROTON_ENABLE_WAYLAND when launching inside Gamescope (XWayland).
if [[ "${LARP_GAMESCOPE:-0}" == "1" ]] && command -v gamescope >/dev/null 2>&1 && [[ -z "${GAMESCOPE_WAYLAND_DISPLAY:-}" ]]; then
  export PROTON_ENABLE_WAYLAND="${PROTON_ENABLE_WAYLAND:-0}"
fi
case "${LARP_HDR:-auto}" in
  on|1|true|yes)
    if [[ -z "${GAMESCOPE_WAYLAND_DISPLAY:-}" && "${LARP_GAMESCOPE:-0}" != "1" ]]; then
      export PROTON_ENABLE_WAYLAND="${PROTON_ENABLE_WAYLAND:-1}"
    fi
    export PROTON_ENABLE_HDR="${PROTON_ENABLE_HDR:-1}"
    ;;
  auto)
    if [[ -n "${WAYLAND_DISPLAY:-}" && -z "${GAMESCOPE_WAYLAND_DISPLAY:-}" && "${LARP_GAMESCOPE:-0}" != "1" ]]; then
      export PROTON_ENABLE_WAYLAND="${PROTON_ENABLE_WAYLAND:-1}"
      export PROTON_ENABLE_HDR="${PROTON_ENABLE_HDR:-1}"
    fi
    unset LARP_HDR
    ;;
  off|0|false|no)
    export PROTON_ENABLE_HDR=0
    ;;
esac

# D4R's runtime beside larp.exe (links only; removed again when it is not wanted).
if [[ "$d4r_staged" == 1 ]]; then
  # A read-only larp.exe folder (an AppImage's): a copy where the links can go.
  LARP_EXE="$(larp_d4r_exe "$LARP_EXE" "$LARP_LINUX_DATA/bin")"
fi
larp_stage_d4r "$(dirname "$LARP_EXE")" "$LARP_LINUX_D4R_DIR" "$d4r_staged" "$PROTON_DIR"
if [[ "$d4r_staged" == 1 ]]; then
  # d4r's CUDA bridge (Proton disables nvcuda on AMD) and dxvk-nvapi beside
  # larp.exe, for NGX only: DXGI keeps the real AMD GPU.
  export WINEDLLOVERRIDES="${WINEDLLOVERRIDES:+$WINEDLLOVERRIDES;}nvcuda=b;nvapi64=n"
  # d4r's DLSS frame generation layer, in the device from the start.
  larp_d4r_fg_layer "$LARP_LINUX_D4R_DIR"
fi

PV_RW="$(larp_collect_pv_paths \
  "$REPO_ROOT" \
  "$GAME_DIR" \
  "$LARP_LINUX_DATA" \
  "$LARP_LINUX_CACHE" \
  "$WINEPREFIX" \
  "$LARP_LINUX_DLSS_DIR" \
  "$LARP_LINUX_D4R_DIR" \
  "${dlss_symlinks[@]}")"
if [[ -n "$PV_RW" ]]; then
  export PRESSURE_VESSEL_FILESYSTEMS_RW="$PV_RW"
fi

LARP_EXE_WIN="$(larp_to_wine_path "$LARP_EXE")"
GAME_EXE_WIN="$(larp_to_wine_path "$GAME_EXE")"
LOG_WIN="$(larp_to_wine_path "$LARP_LINUX_LOG")"

RUN_ARGS=("run" "$GAME_EXE_WIN")
if [[ "$DRY_RUN" -eq 0 ]]; then
  RUN_ARGS+=("--execute")
fi
case "${LARP_CONSOLE:-}" in
  series-s|series-x)
    RUN_ARGS+=("--console" "$LARP_CONSOLE")
    ;;
esac
if [[ "${LARP_STREAM_BUDGET:-}" =~ ^[0-9]+$ ]] && (( LARP_STREAM_BUDGET > 0 )); then
  _has_stream_budget=0
  for _a in "${PASS_ARGS[@]}"; do
    [[ "$_a" == "--stream-budget" || "$_a" == --stream-budget=* ]] && _has_stream_budget=1
  done
  if [[ "$_has_stream_budget" -eq 0 ]]; then
    RUN_ARGS+=("--stream-budget" "$LARP_STREAM_BUDGET")
  fi
fi
RUN_ARGS+=("${PASS_ARGS[@]}")

if [[ "$PRINT_ENV" -eq 1 ]]; then
  cat <<EOF
GPU vendor:                   $GPU_VENDOR
PROTONPATH:                   $PROTONPATH
WINEPREFIX:                   $WINEPREFIX
LARP_LINUX_DATA:              $LARP_LINUX_DATA
LARP_LINUX_CACHE:             $LARP_LINUX_CACHE
PRESSURE_VESSEL_FILESYSTEMS_RW=${PRESSURE_VESSEL_FILESYSTEMS_RW:-}
LARP_CACHE_DIR:               $LARP_CACHE_DIR
LARP_DATA_DIR:                $LARP_DATA_DIR
LARP_SHADER_REPLACE:          ${LARP_SHADER_REPLACE:-}
LARP_DLSS_PATH:               ${LARP_DLSS_PATH:-}
LARP_LINUX_D4R_DIR:           $LARP_LINUX_D4R_DIR (staged: $d4r_staged)
LARP_UPSCALER:                ${LARP_UPSCALER:-}
LARP_UPSCALER_SCALE:          ${LARP_UPSCALER_SCALE:-}
LARP_FRAME_GENERATION:        ${LARP_FRAME_GENERATION:-}
LARP_FRAME_GENERATOR:         ${LARP_FRAME_GENERATOR:-}
LARP_REFLEX:                  ${LARP_REFLEX:-}
LARP_DISPLAY_MODE:            ${LARP_DISPLAY_MODE:-}
LARP_STREAM_BUDGET:           ${LARP_STREAM_BUDGET:-}
LARP_PRELOAD_THREADS:         ${LARP_PRELOAD_THREADS:-}
LARP_DSTORAGE_WORKERS:        ${LARP_DSTORAGE_WORKERS:-}
LARP_EXE_WIN:                 $LARP_EXE_WIN
GAME_EXE_WIN:                 $GAME_EXE_WIN
LOG_WIN:                      $LOG_WIN
EOF
  exit 0
fi

mkdir -p "$(dirname "$LARP_LINUX_LOG")" "$LARP_LINUX_DATA/data" "$LARP_LINUX_CACHE/gl-shader-cache"
: > "$LARP_LINUX_LOG"

BATCH_ARGS=()
for arg in "${RUN_ARGS[@]}"; do
  # Quote any argument that contains spaces for cmd.exe.
  if [[ "$arg" == *[[:space:]]* ]]; then
    BATCH_ARGS+=("\"$arg\"")
  else
    BATCH_ARGS+=("$arg")
  fi
done

BATCH_FILE="$(mktemp -p "$LARP_LINUX_CACHE" larp-launch.XXXXXX.cmd)"
BATCH_WIN="$(larp_to_wine_path "$BATCH_FILE")"

cat > "$BATCH_FILE" <<EOF
@echo off
"$LARP_EXE_WIN" ${BATCH_ARGS[*]} > "$LOG_WIN" 2>&1
set LARP_RC=%ERRORLEVEL%
echo [larp exited with code %LARP_RC%] >> "$LOG_WIN"
exit /b %LARP_RC%
EOF

TAIL_PID=""
cleanup() {
  larp_inhibit_idle_stop
  if [[ -n "$TAIL_PID" ]]; then
    kill "$TAIL_PID" 2>/dev/null || true
    wait "$TAIL_PID" 2>/dev/null || true
  fi
  rm -f "$BATCH_FILE"
}
trap cleanup EXIT

if [[ "$NO_TAIL" -eq 0 ]]; then
  tail -n +1 -f "$LARP_LINUX_LOG" &
  TAIL_PID=$!
fi

LAUNCH_CMD=()
if [[ "${LARP_GAMESCOPE:-0}" == "1" ]] && command -v gamescope >/dev/null 2>&1 && [[ -z "${GAMESCOPE_WAYLAND_DISPLAY:-}" ]]; then
  LAUNCH_CMD+=(gamescope)
  if [[ "${LARP_RESOLUTION:-}" =~ ^([0-9]+)x([0-9]+)$ ]]; then
    LAUNCH_CMD+=(-w "${BASH_REMATCH[1]}" -h "${BASH_REMATCH[2]}")
  fi
  LAUNCH_CMD+=(-f --adaptive-sync --immediate-flips)
  case "${LARP_HDR:-auto}" in
    on|1|true|yes) LAUNCH_CMD+=(--hdr-enabled) ;;
  esac
  if [[ -n "${LARP_GAMESCOPE_ARGS:-}" ]]; then
    # shellcheck disable=SC2206
    _gs_extra=(${LARP_GAMESCOPE_ARGS})
    LAUNCH_CMD+=("${_gs_extra[@]}")
  fi
  LAUNCH_CMD+=(--)
fi
if [[ "${LARP_GAME_PERFORMANCE:-0}" == "1" ]] && command -v game-performance >/dev/null 2>&1; then
  LAUNCH_CMD+=(game-performance)
fi
if [[ "${LARP_GAMEMODE:-0}" == "1" ]] && command -v gamemoderun >/dev/null 2>&1; then
  LAUNCH_CMD+=(gamemoderun)
fi
if [[ "${LARP_MANGOHUD:-0}" == "1" ]] && command -v mangohud >/dev/null 2>&1; then
  LAUNCH_CMD+=(mangohud)
fi
LAUNCH_CMD+=(umu-run cmd /c "$BATCH_WIN")

if [[ "$DRY_RUN" -eq 0 ]]; then
  larp_inhibit_idle_start || true
fi

# AMD's FidelityFX frame generation reads the Windows build and does not start on a Windows 10
# build, which is what a Proton prefix reports ("the context could not be made (FidelityFX 6)").
# Report Windows 11 to larp.exe only (Wine's per-program setting), once per prefix.
# LARP_WIN11=0 leaves the prefix as it is.
if [[ "$DRY_RUN" -eq 0 && "$GPU_VENDOR" == "amd" && -n "${LARP_FSR_PATH:-}" && "${LARP_WIN11:-1}" != "0" ]]     && ! larp_has_win11_appdefault "$WINEPREFIX/pfx/user.reg"; then
  printf 'Reporting Windows 11 to larp.exe for FSR frame generation (LARP_WIN11=0 skips this)...
'
  if ! umu-run reg add 'HKCU\Software\Wine\AppDefaults\larp.exe' /v Version /t REG_SZ /d win11 /f >/dev/null 2>&1; then
    printf 'warning: could not set Windows 11 for larp.exe: FSR frame generation may not start.
' >&2
  fi
fi

SYSMON_PID=""
SYSMON_FILE="${LARP_LINUX_LOG%.log}.sysmon.tsv"
THREADS_FILE="${LARP_LINUX_LOG%.log}.threads.tsv"
# Opt-in 1 Hz CPU/GPU + 5 s per-thread telemetry (LARP_SYSMON=1) for bench_report.py.
if [[ "$DRY_RUN" -eq 0 && "${LARP_SYSMON:-0}" == "1" ]]; then
  (
    _gpu_busy_path=""
    for _p in /sys/class/drm/card*/device/gpu_busy_percent; do
      [[ -r "$_p" ]] && { _gpu_busy_path="$_p"; break; }
    done
    _has_nv=0
    if [[ -z "$_gpu_busy_path" ]] && command -v nvidia-smi >/dev/null 2>&1; then
      _has_nv=1
    fi
    printf 'epoch\tcpu_pct\tgpu_pct\n' > "$SYSMON_FILE"
    printf 'epoch\tpcpu\tcomm\n' > "$THREADS_FILE"
    read -r _ _u1 _n1 _s1 _i1 _w1 _q1 _sq1 _st1 _ < /proc/stat
    _prev_idle=$((_i1 + _w1))
    _prev_tot=$((_u1 + _n1 + _s1 + _i1 + _w1 + _q1 + _sq1 + _st1))
    _tick=0
    while sleep 1; do
      _tick=$((_tick + 1))
      _ep="$(date +%s)"
      read -r _ _u2 _n2 _s2 _i2 _w2 _q2 _sq2 _st2 _ < /proc/stat
      _idle=$((_i2 + _w2))
      _tot=$((_u2 + _n2 + _s2 + _i2 + _w2 + _q2 + _sq2 + _st2))
      _dt=$((_tot - _prev_tot))
      _di=$((_idle - _prev_idle))
      _cpu=0
      if (( _dt > 0 )); then
        _cpu=$(( (100 * (_dt - _di)) / _dt ))
      fi
      _prev_idle=$_idle
      _prev_tot=$_tot
      _gpu="-"
      if [[ -n "$_gpu_busy_path" ]]; then
        _gpu="$(cat "$_gpu_busy_path" 2>/dev/null || printf '-')"
      elif [[ "$_has_nv" -eq 1 ]]; then
        _gpu="$(nvidia-smi --query-gpu=utilization.gpu --format=csv,noheader,nounits 2>/dev/null | head -n 1 | tr -d ' ' || printf '-')"
      fi
      printf '%s\t%s\t%s\n' "$_ep" "$_cpu" "$_gpu" >> "$SYSMON_FILE"
      if (( _tick % 5 == 0 )); then
        _lpid="$(pgrep -n -f 'larp\.exe' 2>/dev/null || true)"
        if [[ -n "$_lpid" ]]; then
          ps -L -p "$_lpid" -o pcpu=,comm= 2>/dev/null | awk -v ep="$_ep" '$1+0 >= 2.0 { printf "%s\t%s\t%s\n", ep, $1, $2 }' >> "$THREADS_FILE" || true
        fi
      fi
    done
  ) &
  SYSMON_PID=$!
  trap '[[ -n "${SYSMON_PID:-}" ]] && kill "$SYSMON_PID" 2>/dev/null || true' EXIT INT TERM
fi

set +e
"${LAUNCH_CMD[@]}"
UMU_RC=$?
set -e
if [[ -n "${SYSMON_PID:-}" ]]; then
  kill "$SYSMON_PID" 2>/dev/null || true
  wait "$SYSMON_PID" 2>/dev/null || true
  SYSMON_PID=""
fi

sleep 0.2
LARP_RC="$(sed -n 's/^\[larp exited with code \([0-9-]*\)\].*/\1/p' "$LARP_LINUX_LOG" | tail -n 1 | tr -d '\r')"

# A run that ended before its first frame (#4000): say what is known and which
# Proton to try, whatever the exit status was.
larp_no_first_frame_hint "$LARP_LINUX_LOG" "$PROTON_DIR"

if [[ "$UMU_RC" -ne 0 ]]; then
  exit "$UMU_RC"
fi
if [[ -n "$LARP_RC" && "$LARP_RC" -ne 0 ]]; then
  exit "$LARP_RC"
fi
