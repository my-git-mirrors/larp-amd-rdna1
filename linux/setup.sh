#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
SCRIPT_PATH="$SCRIPT_DIR/$(basename "${BASH_SOURCE[0]}")"
# shellcheck source=/dev/null
source "$SCRIPT_DIR/common.sh"

REPO_ROOT="$(larp_repo_root)"
larp_load_config "$REPO_ROOT"

CHECK_ONLY=0
SKIP_D3DCOMPILER=0
FORCE_D3DCOMPILER=0
SKIP_FSR=0
SETUP_D4R=0
DLSS_SOURCE_ARG=""

usage() {
  cat <<'EOF'
Usage: linux/setup.sh [options]

Prepare runtime directories, Windows 11 Proton prefix (for frame generation),
native d3dcompiler_47.dll (for ray tracing), and optional FSR/DLSS files outside the repository.

Options:
  --check              Check current Linux setup status without modifying anything
  --dlss-dir <dir>     Copy/symlink user-provided nvngx_dlss.dll from <dir>
  --skip-d3dcompiler   Skip downloading native d3dcompiler_47.dll
  --force-d3dcompiler  Re-download native d3dcompiler_47.dll even if present
  --skip-fsr           AMD: do not fetch AMD's signed FidelityFX DLLs (FSR 4 upscaling and frame generation)
  --d4r                AMD RDNA3/RDNA4: fetch d4r (DLSS on Radeon, GPL) and run its installer, which
                       downloads NVIDIA's DLSS files from NVIDIA and builds its kernels on this machine
  -h, --help           Show this help message
EOF
}

ORIG_ARGS=("$@")
while [[ $# -gt 0 ]]; do
  case "$1" in
    --check)
      CHECK_ONLY=1
      shift
      ;;
    --dlss-dir)
      if [[ $# -lt 2 ]]; then
        printf 'error: --dlss-dir requires a directory argument.\n' >&2
        exit 1
      fi
      DLSS_SOURCE_ARG="$2"
      shift 2
      ;;
    --skip-d3dcompiler)
      SKIP_D3DCOMPILER=1
      shift
      ;;
    --force-d3dcompiler)
      FORCE_D3DCOMPILER=1
      shift
      ;;
    --skip-fsr)
      SKIP_FSR=1
      shift
      ;;
    --d4r)
      SETUP_D4R=1
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      printf 'error: unknown option: %s\n' "$1" >&2
      usage >&2
      exit 1
      ;;
  esac
done

GPU_VENDOR="$(larp_detect_gpu)"
PROTON_DIR="$(larp_find_proton || true)"

if [[ "$CHECK_ONLY" -eq 1 ]]; then
  printf 'larp Linux setup check\n'
  printf '  repo:        %s\n' "$REPO_ROOT"
  printf '  data dir:    %s\n' "$LARP_LINUX_DATA"
  printf '  cache dir:   %s\n' "$LARP_LINUX_CACHE"
  printf '  wineprefix:  %s\n' "$WINEPREFIX"
  printf '  gpu:         %s\n' "$GPU_VENDOR"
  printf '  proton:      %s\n' "${PROTON_DIR:-MISSING}"
  printf '  umu-run:     %s\n' "$(command -v umu-run || echo MISSING)"
  printf '  winetricks:  %s\n' "$(command -v winetricks || echo MISSING)"
  if [[ -f "$WINEPREFIX/pfx/system.reg" ]]; then
    printf '  prefix init: yes\n'
    if grep -q '"ProductName"="Microsoft Windows 11"' "$WINEPREFIX/pfx/system.reg" 2>/dev/null; then
      printf '  win version: Windows 11\n'
    else
      printf '  win version: not Windows 11 (run setup to enable frame generation)\n'
    fi
  else
    printf '  prefix init: no\n'
  fi
  if larp_has_old_d3dcompiler; then
    printf '  d3dcompiler: outdated 2013 version (run setup to upgrade)\n'
  elif larp_has_native_d3dcompiler; then
    printf '  d3dcompiler: native d3dcompiler_47.dll present (version not checked)\n'
  else
    printf '  d3dcompiler: missing or Wine builtin (host ray tracing disabled)\n'
  fi
  if [[ "$GPU_VENDOR" == "amd" ]]; then
    if larp_d4r_ready "$LARP_LINUX_D4R_DIR" 2>/dev/null; then
      printf '  d4r:         ready (%s)\n' "$LARP_LINUX_D4R_DIR"
    else
      printf '  d4r:         not set up (setup --d4r)\n'
    fi
  fi
  if [[ "$GPU_VENDOR" == "nvidia" ]]; then
    for dll in nvngx_dlss.dll nvngx_dlssg.dll nvngx_dlssd.dll; do
      if [[ -e "$LARP_LINUX_DLSS_DIR/$dll" ]]; then
        printf '  %s: present (%s)\n' "$dll" "$LARP_LINUX_DLSS_DIR/$dll"
      else
        printf '  %s: missing in %s\n' "$dll" "$LARP_LINUX_DLSS_DIR"
      fi
    done
  fi
  exit 0
fi

missing_tools=()
if ! command -v umu-run >/dev/null 2>&1; then
  missing_tools+=(umu-run)
fi
if [[ "$SKIP_D3DCOMPILER" -eq 0 ]]; then
  for tool in curl cabextract sha256sum; do
    if ! command -v "$tool" >/dev/null 2>&1; then
      missing_tools+=("$tool")
    fi
  done
fi

if [[ "${#missing_tools[@]}" -gt 0 ]]; then
  larp_reexec_in_nix "$REPO_ROOT" "$SCRIPT_PATH" "${ORIG_ARGS[@]}" || true
  printf 'error: missing required runtime tool(s): %s\n' "${missing_tools[*]}" >&2
  if [[ -f "$REPO_ROOT/flake.nix" ]]; then
    printf 'Install them with your package manager or run: nix develop "%s"\n' "$REPO_ROOT" >&2
  else
    printf 'Install them with your package manager.\n' >&2
  fi
  exit 1
fi

if [[ -z "$PROTON_DIR" ]]; then
  printf 'error: no Steam Proton installation found.\n' >&2
  printf 'Install Proton Experimental via Steam, or set PROTONPATH=/path/to/proton.\n' >&2
  exit 1
fi

mkdir -p \
  "$LARP_LINUX_DATA/data" \
  "$LARP_LINUX_DLSS_DIR" \
  "$LARP_LINUX_FSR_DIR" \
  "$WINEPREFIX" \
  "$LARP_LINUX_CACHE/gl-shader-cache" \
  "$LARP_LINUX_CACHE/dstorage" \
  "$LARP_LINUX_CACHE/images" \
  "$LARP_LINUX_CACHE/pipelines" \
  "$LARP_LINUX_CACHE/shaders"

PV_RW="$(larp_collect_pv_paths "$REPO_ROOT" "$LARP_LINUX_DATA" "$LARP_LINUX_CACHE" "$WINEPREFIX")"
if [[ -n "$PV_RW" ]]; then
  export PRESSURE_VESSEL_FILESYSTEMS_RW="$PV_RW"
fi

export GAMEID="${GAMEID:-umu-default}"
export PROTONPATH="$PROTON_DIR"

if [[ ! -f "$WINEPREFIX/pfx/system.reg" ]]; then
  printf 'Initializing Windows 11 Proton prefix at %s...\n' "$WINEPREFIX"
  umu-run winecfg /v win11
elif ! grep -q '"ProductName"="Microsoft Windows 11"' "$WINEPREFIX/pfx/system.reg" 2>/dev/null; then
  printf 'Setting Proton prefix Windows version to Windows 11 (for frame generation)...\n'
  umu-run winecfg /v win11
fi

if [[ "$SKIP_D3DCOMPILER" -eq 0 ]]; then
  if [[ "$FORCE_D3DCOMPILER" -eq 1 ]] || ! larp_has_native_d3dcompiler || larp_has_old_d3dcompiler; then
    (
      set -e
      tmp="$(mktemp -d)"
      trap 'rm -rf "$tmp"' EXIT
      printf 'Downloading native Microsoft Windows SDK d3dcompiler_47.dll into %s/pfx (for host ray tracing)...\n' "$WINEPREFIX"
      curl -fsSL 'https://download.microsoft.com/download/38ab8f6d-3676-4860-ae84-3361308b9d7f/KIT_BUNDLE_WINDOWSSDK_MEDIACREATION/Installers/61d57a7a82309cd161a854a6f4619e52.cab' -o "$tmp/compiler.cab"
      cabextract -q -L -F fil3585cb2ea5db13cc0838f8d06b5c9679 -d "$tmp" "$tmp/compiler.cab"
      printf '%s  %s\n' '3e56c1a0867aa04cbca948b3664fcac5d51275865cd044a45a3fd6ce636ee914' "$tmp/fil3585cb2ea5db13cc0838f8d06b5c9679" | sha256sum -c -
      sys32="$(larp_wine_system32_dir)"
      mkdir -p "$sys32"
      cp "$tmp/fil3585cb2ea5db13cc0838f8d06b5c9679" "$sys32/d3dcompiler_47.dll"
    )
  else
    printf 'Native d3dcompiler_47.dll already present in %s/pfx.\n' "$WINEPREFIX"
  fi
fi

if [[ "$GPU_VENDOR" == "nvidia" ]]; then
  nv_wine_dir="$(larp_find_nvidia_wine_dir || true)"
  if [[ -n "$nv_wine_dir" ]]; then
    for dll in nvngx_dlssg.dll nvngx_dlssd.dll; do
      if [[ ! -e "$LARP_LINUX_DLSS_DIR/$dll" && -e "$nv_wine_dir/$dll" ]]; then
        ln -s "$nv_wine_dir/$dll" "$LARP_LINUX_DLSS_DIR/$dll"
        printf 'Linked %s -> %s\n' "$LARP_LINUX_DLSS_DIR/$dll" "$nv_wine_dir/$dll"
      fi
    done
  fi

  dlss_src="${DLSS_SOURCE_ARG:-${LARP_DLSS_SOURCE_DIR:-}}"
  if [[ -n "$dlss_src" ]]; then
    if [[ -f "$dlss_src/nvngx_dlss.dll" ]]; then
      ln -sf "$(larp_abspath "$dlss_src/nvngx_dlss.dll")" "$LARP_LINUX_DLSS_DIR/nvngx_dlss.dll"
      printf 'Linked user-supplied nvngx_dlss.dll from %s\n' "$dlss_src"
    else
      printf 'warning: --dlss-dir / LARP_DLSS_SOURCE_DIR (%s) does not contain nvngx_dlss.dll\n' "$dlss_src" >&2
    fi
  fi

  if [[ ! -e "$LARP_LINUX_DLSS_DIR/nvngx_dlss.dll" ]]; then
    cat <<EOF
note: nvngx_dlss.dll was not found in $LARP_LINUX_DLSS_DIR.
NVIDIA DLSS upscaling requires you to supply your own nvngx_dlss.dll (not included with drivers or larp).
Copy or symlink nvngx_dlss.dll into $LARP_LINUX_DLSS_DIR, or re-run with --dlss-dir /path/to/dir.
EOF
  fi
fi

# AMD: FSR 4 needs AMD's signed FidelityFX DLLs (SDK v2.4.0, MIT-licensed SDK,
# DLLs fetched from GPUOpen's repository, never committed). linux/run.sh points
# LARP_FSR_PATH at this folder when the loader is there.
FSR_BASE='https://raw.githubusercontent.com/GPUOpen-LibrariesAndSDKs/FidelityFX-SDK/v2.4.0/Kits/FidelityFX/signedbin'
FSR_DLLS=(
  'amd_fidelityfx_loader_dx12.dll e2191d3c0828be45eb8affd4e3ec0378f2293adc345b772a7170edcf3b021ecb'
  'amd_fidelityfx_upscaler_dx12.dll aad4fccccb29084a655f9a4f9f613bd22c8c03fb4a0f8840148cc6543b4ccace'
  'amd_fidelityfx_framegeneration_dx12.dll e6843252f58b0341a0d80f6a20bc0d840643ee95bc48c22cac08745344577bb6'
)
if [[ "$GPU_VENDOR" == "amd" && "$SKIP_FSR" -eq 0 \
      && -f "$REPO_ROOT/bin/fsr/amd_fidelityfx_loader_dx12.dll" ]]; then
  # A release package ships them in bin/fsr, which larp.exe loads by itself.
  printf 'FidelityFX DLLs (FSR 4): in the package (bin/fsr), nothing to fetch.\n'
elif [[ "$GPU_VENDOR" == "amd" && "$SKIP_FSR" -eq 0 ]]; then
  fsr_ok=1
  for entry in "${FSR_DLLS[@]}"; do
    name="${entry%% *}"
    sum="${entry##* }"
    dest="$LARP_LINUX_FSR_DIR/$name"
    if printf '%s  %s\n' "$sum" "$dest" | sha256sum -c --status 2>/dev/null; then
      continue
    fi
    printf 'Fetching %s (FidelityFX SDK 2.4.0)...\n' "$name"
    # Optional: no network or a changed file leaves FSR off; the setup goes on.
    if ! curl -fsSL --retry 3 "$FSR_BASE/$name" -o "$dest.part" \
        || ! printf '%s  %s\n' "$sum" "$dest.part" | sha256sum -c --status; then
      rm -f "$dest.part"
      printf 'warning: could not fetch %s (or its SHA-256 differs): FSR 4 stays off. Run setup again later, or pass --skip-fsr.\n' "$name" >&2
      fsr_ok=0
      break
    fi
    mv "$dest.part" "$dest"
  done
  if [[ "$fsr_ok" -eq 1 ]]; then
    printf 'FidelityFX DLLs (FSR 4) ready in %s.\n' "$LARP_LINUX_FSR_DIR"
  fi
fi

# Intel XeSS SDK v3.0.2 (vendor-agnostic XeLL low-latency + XeFG frame generation,
# fetched directly from intel/xess with SHA-256 verification, never committed).
XESS_BASE='https://raw.githubusercontent.com/intel/xess/v3.0.2/bin'
XESS_DLLS=(
  'libxell.dll d2030dcd694fda8f2ec7e044b13e6db8f0b56d4ba9113a5efad334e3f3ded8c7'
  'libxess_fg.dll ec5e0c65e075570c6ede72618bb666d0be0c2e10b2ea9762c0fe8cb8e375ab27'
)
mkdir -p "$LARP_LINUX_XESS_DIR"
xess_ok=1
for entry in "${XESS_DLLS[@]}"; do
  name="${entry%% *}"
  sum="${entry##* }"
  dest="$LARP_LINUX_XESS_DIR/$name"
  if printf '%s  %s\n' "$sum" "$dest" | sha256sum -c --status 2>/dev/null; then
    continue
  fi
  printf 'Fetching %s (Intel XeSS SDK 3.0.2)...\n' "$name"
  if ! curl -fsSL --retry 3 "$XESS_BASE/$name" -o "$dest.part" \
      || ! printf '%s  %s\n' "$sum" "$dest.part" | sha256sum -c --status; then
    rm -f "$dest.part"
    printf 'warning: could not fetch %s (or its SHA-256 differs): XeLL/XeFG stays off.\n' "$name" >&2
    xess_ok=0
    break
  fi
  mv "$dest.part" "$dest"
done
if [[ "$xess_ok" -eq 1 ]]; then
  printf 'Intel XeLL/XeFG DLLs ready in %s.\n' "$LARP_LINUX_XESS_DIR"
fi

# D4R (opt-in, --d4r): d4r's Linux nightly, fetched from countervolts/d4r-nightly
# with SHA-256 verification and installed outside the repository by its own
# install.sh. Nothing of NVIDIA's is fetched here: d4r's installer downloads
# NVIDIA's DLLs itself and builds the kernel cache from them on this machine.
D4R_ZIP_URL='https://github.com/countervolts/d4r-nightly/releases/download/linux.11.30/d4r-nightly.20261130.zip'
D4R_ZIP_SHA256='5cf2b5a00e276122f88b5dfc725932b82edf1516039ed1318fc6376a539ad5bb'
# Patched vkd3d-proton v3.2 (16ff748 + d4r Linux patches) d3d12.dll & d3d12core.dll:
# d4r-nightly 2026-11-30 bundles an older Nov 28 d3d12core.dll whose dxil-spirv
# terminates on newer shaders/replace compute shaders.
D4R_VKD3D_ZIP_URL="${D4R_VKD3D_ZIP_URL:-https://pub-e53b1afebf6c46948f7435d80969812f.r2.dev/releases/3.0.0/d4r-vkd3d-v3.2.zip}"
D4R_VKD3D_ZIP_SHA256="${D4R_VKD3D_ZIP_SHA256:-7f48666f970171450e3d34d7bbcbce0f6e30a0917dcb99c08369b80f25dd06b0}"
# Steps are printed as "==> D4R [n/4] ..." lines: the launcher shows them as
# its status while the setup runs.
d4r_step() { printf '==> D4R [%s/4] %s\n' "$1" "$2"; }
if [[ "$SETUP_D4R" -eq 1 ]]; then
  if [[ "$GPU_VENDOR" != "amd" ]]; then
    printf 'warning: --d4r is for AMD Radeon cards; this one is %s. D4R not set up.\n' "$GPU_VENDOR" >&2
  elif ! command -v unzip >/dev/null 2>&1; then
    printf 'warning: --d4r needs unzip. D4R not set up.\n' >&2
  else
    d4r_zip="$LARP_LINUX_CACHE/d4r-nightly.20261130.zip"
    mkdir -p "$LARP_LINUX_CACHE" "$LARP_LINUX_D4R_DIR"
    if ! printf '%s  %s\n' "$D4R_ZIP_SHA256" "$d4r_zip" | sha256sum -c --status 2>/dev/null; then
      d4r_step 1 'Downloading d4r (nightly 2026-11-30, about 310 MB)...'
      curl -fL --retry 3 --no-progress-meter "$D4R_ZIP_URL" -o "$d4r_zip.part" &
      d4r_curl=$!
      # A line every few seconds, since curl's own meter never ends a line.
      while kill -0 "$d4r_curl" 2>/dev/null; do
        sleep 3
        if [[ -f "$d4r_zip.part" ]]; then
          printf '    downloaded %s MB of about 310 MB\n' "$(( $(stat -c %s "$d4r_zip.part") / 1048576 ))"
        fi
      done
      if ! wait "$d4r_curl" \
          || ! printf '%s  %s\n' "$D4R_ZIP_SHA256" "$d4r_zip.part" | sha256sum -c --status; then
        rm -f "$d4r_zip.part"
        printf '==> D4R failed: could not download d4r (or its SHA-256 differs). Check the connection and press Play again.\n' >&2
        exit 1
      fi
      mv "$d4r_zip.part" "$d4r_zip"
    else
      d4r_step 1 'd4r already downloaded (SHA-256 checked).'
    fi
    d4r_step 2 "Unpacking d4r into $LARP_LINUX_D4R_DIR..."
    if [[ ! -f "$LARP_LINUX_D4R_DIR/install.sh" ]]; then
      unzip -q -o "$d4r_zip" -d "$LARP_LINUX_D4R_DIR"
    fi
    d4r_step 3 "Running d4r's installer: it downloads NVIDIA's DLSS files, translates them for your GPU and builds its models. This takes several minutes, once."
    d4r_install_ok=1
    (cd "$LARP_LINUX_D4R_DIR" && bash install.sh --yes) || d4r_install_ok=0
    d4r_step 4 "Applying larp's d4r settings and updated vkd3d-proton v3.2..."
    d4r_vkd3d_zip="$LARP_LINUX_CACHE/d4r-vkd3d-v3.2.zip"
    if ! printf '%s  %s\n' "$D4R_VKD3D_ZIP_SHA256" "$d4r_vkd3d_zip" | sha256sum -c --status 2>/dev/null; then
      if curl -fL --retry 3 --no-progress-meter "$D4R_VKD3D_ZIP_URL" -o "$d4r_vkd3d_zip.part" \
          && printf '%s  %s\n' "$D4R_VKD3D_ZIP_SHA256" "$d4r_vkd3d_zip.part" | sha256sum -c --status; then
        mv "$d4r_vkd3d_zip.part" "$d4r_vkd3d_zip"
      else
        rm -f "$d4r_vkd3d_zip.part"
        printf 'warning: could not fetch d4r-vkd3d-v3.2.zip from %s; keeping d4r stock d3d12core.dll\n' "$D4R_VKD3D_ZIP_URL" >&2
      fi
    fi
    if printf '%s  %s\n' "$D4R_VKD3D_ZIP_SHA256" "$d4r_vkd3d_zip" | sha256sum -c --status 2>/dev/null; then
      unzip -q -o "$d4r_vkd3d_zip" d3d12.dll d3d12core.dll -d "$LARP_LINUX_D4R_DIR"
    fi
    # The preset larp asks for (its DLSS preset setting; larp also sets
    # D4R_DLSS_PRESET), not the nightly's Model = K, which pins DLSS 4 on
    # every card. On RX 9000 NVIDIA's network on d4r's native kernels with
    # its FP8 WMMA beats d4r's Vulkan engine; on RX 7000 the engine (auto)
    # is the fast path for K and M and L run on the native kernels with
    # 16-bit math; on RX 6000 (no matrix units) the engine is the only fast
    # path, as d4r.ini describes.
    d4r_ini="$LARP_LINUX_D4R_DIR/d4r/d4r.ini"
    if [[ -f "$d4r_ini" ]]; then
      larp_ini_set "$d4r_ini" DLSS Model game
      if larp_has_rdna4; then
        larp_ini_set "$d4r_ini" Engine Enabled false
      else
        larp_ini_set "$d4r_ini" Engine Enabled auto
      fi
      larp_ini_set "$d4r_ini" Kernels NativeKernels on
      larp_ini_set "$d4r_ini" Kernels NativeFp8 on
      larp_ini_set "$d4r_ini" Kernels Fp8Wmma true
    fi
    if ! larp_d4r_ready "$LARP_LINUX_D4R_DIR"; then
      printf '==> D4R failed: d4r'"'"'s installer did not finish; see its output above.\n' >&2
      exit 1
    elif [[ "$d4r_install_ok" -eq 0 ]]; then
      printf '==> D4R ready, with a warning: part of d4r'"'"'s installer failed (see above); D4R runs, possibly slower.\n'
    else
      printf '==> D4R ready in %s.\n' "$LARP_LINUX_D4R_DIR"
    fi
  fi
fi

printf 'Setup complete.\n'
