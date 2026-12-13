# Shared helpers for larp Linux build, setup, and launch scripts.
# Sourced by linux/build.sh, linux/setup.sh, and linux/run.sh.

larp_repo_root() {
  local script_dir
  script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
  (cd "$script_dir/.." && pwd -P)
}

larp_abspath() {
  local p="$1"
  if command -v realpath >/dev/null 2>&1; then
    realpath -m "$p"
  elif command -v readlink >/dev/null 2>&1; then
    readlink -f "$p" 2>/dev/null || printf '%s\n' "$p"
  else
    printf '%s\n' "$p"
  fi
}

larp_is_inside_repo() {
  local candidate repo
  candidate="$(larp_abspath "$1")"
  repo="$(larp_abspath "$2")"
  [[ "$candidate" == "$repo" || "$candidate" == "$repo/"* ]]
}

larp_toolchain_channel() {
  local repo_root="$1"
  local file="$repo_root/rust-toolchain.toml"
  local channel=""
  if [[ -f "$file" ]]; then
    channel="$(sed -n 's/^[[:space:]]*channel[[:space:]]*=[[:space:]]*"\([^"]*\)".*/\1/p' "$file" | head -n 1)"
  fi
  printf '%s\n' "${channel:-1.98.1}"
}

larp_to_wine_path() {
  local abs
  abs="$(larp_abspath "$1")"
  printf 'Z:%s\n' "${abs//\//\\}"
}

# Sources linux.env (variables already set in the environment keep their
# values), then sets LARP_LINUX_DATA and LARP_LINUX_CACHE where they are still
# unset. One function, so that a `declare` in linux.env reaches the defaults.
larp_load_dirs() {
  local cfg="${LARP_LINUX_CONFIG:-${XDG_CONFIG_HOME:-$HOME/.config}/larp/linux.env}"
  local -a saved_names=()
  local -A saved_vals=()
  local var

  # Preserve caller-provided environment overrides when sourcing linux.env defaults.
  while IFS= read -r var; do
    [[ -n "$var" ]] || continue
    if [[ -n "${!var+x}" ]]; then
      saved_names+=("$var")
      saved_vals["$var"]="${!var}"
    fi
  done < <(compgen -e LARP_ || true; printf '%s\n' WINEPREFIX PROTONPATH GAMEID VKD3D_CONFIG RADV_EXPERIMENTAL)

  if [[ -f "$cfg" && "$cfg" != "/dev/null" ]]; then
    local allexport_was=0
    [[ $- == *a* ]] && allexport_was=1
    set -a
    # shellcheck source=/dev/null
    source "$cfg"
    if [[ "$allexport_was" -eq 0 ]]; then
      set +a
    fi
  fi

  for var in "${saved_names[@]}"; do
    export "$var=${saved_vals[$var]}"
  done

  if [[ -n "${LARP_HOME:-}" ]]; then
    LARP_LINUX_DATA="${LARP_LINUX_DATA:-$LARP_HOME}"
    LARP_LINUX_CACHE="${LARP_LINUX_CACHE:-$LARP_HOME/cache}"
  else
    LARP_LINUX_DATA="${LARP_LINUX_DATA:-${XDG_DATA_HOME:-$HOME/.local/share}/larp}"
    LARP_LINUX_CACHE="${LARP_LINUX_CACHE:-${XDG_CACHE_HOME:-$HOME/.cache}/larp}"
  fi
}

larp_load_config() {
  local repo_root="$1"
  larp_load_dirs

  if larp_is_inside_repo "$LARP_LINUX_DATA" "$repo_root"; then
    printf 'error: LARP_LINUX_DATA (%s) must be outside the larp repo (%s) because of .larp-root.\n' "$LARP_LINUX_DATA" "$repo_root" >&2
    return 1
  fi
  if larp_is_inside_repo "$LARP_LINUX_CACHE" "$repo_root"; then
    printf 'error: LARP_LINUX_CACHE (%s) must be outside the larp repo (%s) because of .larp-root.\n' "$LARP_LINUX_CACHE" "$repo_root" >&2
    return 1
  fi

  export WINEPREFIX="${WINEPREFIX:-$LARP_LINUX_DATA/pfx}"
  if larp_is_inside_repo "$WINEPREFIX" "$repo_root"; then
    printf 'error: WINEPREFIX (%s) must be outside the larp repo (%s) because of .larp-root.\n' "$WINEPREFIX" "$repo_root" >&2
    return 1
  fi

  export LARP_LINUX_DATA
  export LARP_LINUX_CACHE
  export LARP_LINUX_DLSS_DIR="${LARP_LINUX_DLSS_DIR:-$LARP_LINUX_DATA/dlss}"
  export LARP_LINUX_FSR_DIR="${LARP_LINUX_FSR_DIR:-$LARP_LINUX_DATA/fsr}"
  export LARP_LINUX_XESS_DIR="${LARP_LINUX_XESS_DIR:-$LARP_LINUX_DATA/xess}"
  # D4R (DLSS on AMD Radeon): d4r's release zip extracted here, its install.sh run here.
  export LARP_LINUX_D4R_DIR="${LARP_LINUX_D4R_DIR:-$LARP_LINUX_DATA/d4r}"
  export LARP_LINUX_LOG="${LARP_LINUX_LOG:-$LARP_LINUX_DATA/play.log}"
}

# Whether the Proton at $1 can run FSR 4 in place of FSR 3.1.
larp_proton_has_fsr4() {
  [[ -f "$1/proton" ]] &&
    grep -q 'PROTON_FSR4_UPGRADE' "$1/proton" 2>/dev/null &&
    grep -aq 'UpdateFfxApiProviderEx' "$1/files/lib/wine/x86_64-windows/amdxc64.dll" 2>/dev/null
}

# The newest Proton under the given Steam roots' compatibilitytools.d, or the
# system-wide one ($LARP_SYSTEM_COMPAT_TOOLS, /usr/share/steam/compatibilitytools.d),
# that can run FSR 4; nothing when there is none. Newest by the folder's name
# (GE-Proton11-16 before GE-Proton11-3), whichever root it is under.
larp_find_fsr4_proton() {
  local root cand
  local system="${LARP_SYSTEM_COMPAT_TOOLS:-/usr/share/steam/compatibilitytools.d}"
  local name minor
  while IFS=$'\t' read -r _rank name cand; do
    # GE-Proton 11 before 11-16 (and old proton-cachyos 11.0 before 20261120) crash
    # RADV once host ray tracing starts: check both folder name and the `version` file
    # so renamed folders like "Proton-GE Latest" or "Proton-CachyOS Latest" are caught.
    local ver_text="$name"
    if [[ -f "$cand/version" ]]; then
      ver_text="$ver_text $(<"$cand/version")"
    fi
    if [[ "$ver_text" =~ GE-Proton11-([0-9]+) ]]; then
      minor="${BASH_REMATCH[1]}"
      if ((10#$minor < 16)); then
        continue
      fi
    fi
    if [[ "$ver_text" =~ cachyos-11\.0-([0-9]{8})(-|$) ]]; then
      if ((10#${BASH_REMATCH[1]} < 20261120)); then
        continue
      fi
    fi
    if larp_proton_has_fsr4 "$cand"; then
      printf '%s\n' "$cand"
      return 0
    fi
  done < <(
    {
      for root in "$@"; do
        [[ -d "$root/compatibilitytools.d" ]] && compgen -G "$root/compatibilitytools.d/*" 2>/dev/null
      done
      [[ -d "$system" ]] && compgen -G "$system/*" 2>/dev/null
    } | while IFS= read -r cand; do
      local base="${cand##*/}"
      local rank=1
      [[ "${base,,}" == *ge-proton* ]] && rank=0
      printf '%d\t%s\t%s\n' "$rank" "$base" "$cand"
    done | sort -t$'\t' -k1,1n -k2,2Vr
  )
  return 1
}

larp_find_proton() {
  if [[ -n "${PROTONPATH:-}" ]]; then
    if [[ -f "$PROTONPATH/proton" ]]; then
      printf '%s\n' "$PROTONPATH"
      return 0
    fi
    return 1
  fi

  local steam_roots=(
    "$HOME/.local/share/Steam"
    "$HOME/.steam/root"
    "$HOME/.steam/steam"
    "$HOME/.var/app/com.valvesoftware.Steam/.local/share/Steam"
    "$HOME/snap/steam/common/.local/share/Steam"
  )
  # Also discover secondary Steam library folders from libraryfolders.vdf (#720).
  local -a library_roots=()
  local -A seen_roots=()
  local root vdf lib cand

  # AMD: first a Proton that can turn FSR 3.1 into FSR 4 (PROTON_FSR4_UPGRADE)
  # and offer FSR's ML frame generation (an amdxc64.dll exporting
  # UpdateFfxApiProviderEx): GE-Proton 11, proton-cachyos. Proton
  # Experimental runs FSR 3.1 only.
  if [[ "$(larp_detect_gpu)" == "amd" ]]; then
    cand="$(larp_find_fsr4_proton "${steam_roots[@]}" || true)"
    if [[ -n "$cand" ]]; then
      printf '%s\n' "$cand"
      return 0
    fi
  fi
  for root in "${steam_roots[@]}"; do
    [[ -d "$root" ]] || continue
    if [[ -z "${seen_roots[$root]:-}" ]]; then
      seen_roots["$root"]=1
      library_roots+=("$root")
    fi
    for vdf in "$root/steamapps/libraryfolders.vdf" "$root/config/libraryfolders.vdf"; do
      [[ -r "$vdf" ]] || continue
      while IFS= read -r lib; do
        [[ -n "$lib" && -d "$lib" ]] || continue
        if [[ -z "${seen_roots[$lib]:-}" ]]; then
          seen_roots["$lib"]=1
          library_roots+=("$lib")
        fi
      done < <(sed -n 's/^[[:space:]]*"path"[[:space:]]*"\([^"]*\)".*/\1/p' "$vdf" | sed 's/\\\\/\//g')
    done
  done

  for root in "${library_roots[@]}"; do
    cand="$root/steamapps/common/Proton - Experimental"
    if [[ -f "$cand/proton" ]]; then
      printf '%s\n' "$cand"
      return 0
    fi
  done

  for root in "${library_roots[@]}"; do
    while IFS= read -r cand; do
      if [[ -f "$cand/proton" ]]; then
        printf '%s\n' "$cand"
        return 0
      fi
    done < <(compgen -G "$root/steamapps/common/Proton *" 2>/dev/null | sort -r)

    while IFS= read -r cand; do
      if [[ -f "$cand/proton" ]]; then
        printf '%s\n' "$cand"
        return 0
      fi
    done < <({ compgen -G "$root/compatibilitytools.d/GE-Proton*" || true; compgen -G "$root/compatibilitytools.d/proton-cachyos*" || true; } | sort -r)
  done

  while IFS= read -r cand; do
    if [[ -f "$cand/proton" ]]; then
      printf '%s\n' "$cand"
      return 0
    fi
  done < <({ compgen -G "${LARP_SYSTEM_COMPAT_TOOLS:-/usr/share/steam/compatibilitytools.d}/proton-*" || true; compgen -G "${LARP_SYSTEM_COMPAT_TOOLS:-/usr/share/steam/compatibilitytools.d}/GE-Proton*" || true; } | sort -r)

  return 1
}

# Whether play.log $1 shows a run that ended before its first frame (#4000):
# larp's stall watch said no frame was begun in frame 1, and no swap chain
# was ever made. One grep each, never a pipe into `grep -q` (under pipefail
# the first grep's SIGPIPE would read as "not found"); -a because the log has
# colour escapes and CRLF line ends.
larp_log_no_first_frame() {
  local log="$1"
  [[ -r "$log" ]] || return 1
  if ! grep -aqE 'stall: no frame begun for [0-9]+ s \(frame 1\)' "$log"; then
    return 1
  fi
  if grep -aqF 'swap chain: presenting' "$log"; then
    return 1
  fi
  return 0
}

# Whether a Proton folder name is a GE-Proton with the shader fix (>= 11-16).
larp_ge_proton_fixed() {
  local name="${1##*/}"
  if [[ "$name" =~ ^GE-Proton([0-9]+)-([0-9]+)(-|$) ]]; then
    local major="${BASH_REMATCH[1]}" minor="${BASH_REMATCH[2]}"
    if ((10#$major > 11)) || { ((10#$major == 11)) && ((10#$minor >= 16)); }; then
      return 0
    fi
  fi
  return 1
}

# The newest shader-fixed GE-Proton (larp_ge_proton_fixed) under the usual
# Steam roots' compatibilitytools.d or the system-wide folder, newest by the
# folder's name whichever root it is under; nothing (status 1) when none.
larp_find_fixed_ge_proton() {
  local root name cand
  local system="${LARP_SYSTEM_COMPAT_TOOLS:-/usr/share/steam/compatibilitytools.d}"
  local -a roots=(
    "$HOME/.local/share/Steam/compatibilitytools.d"
    "$HOME/.steam/root/compatibilitytools.d"
    "$HOME/.steam/steam/compatibilitytools.d"
    "$HOME/.var/app/com.valvesoftware.Steam/.local/share/Steam/compatibilitytools.d"
    "$HOME/snap/steam/common/.local/share/Steam/compatibilitytools.d"
    "$system"
  )
  while IFS=$'\t' read -r name cand; do
    if [[ -f "$cand/proton" ]] && larp_ge_proton_fixed "$name"; then
      printf '%s\n' "$cand"
      return 0
    fi
  done < <(
    for root in "${roots[@]}"; do
      compgen -G "$root/GE-Proton*" 2>/dev/null || true
    done | while IFS= read -r cand; do
      printf '%s\t%s\n' "${cand##*/}" "$cand"
    done | sort -t$'\t' -k1,1Vr
  )
  return 1
}

# After a run: when play.log $1 shows that the run under the Proton at $2
# ended before its first frame (larp_log_no_first_frame), says so on stderr
# with what is known (#4000): on one NVIDIA machine Proton Experimental
# experimental-11.0-20261123b never began frame 1 (title's watchdog at
# +0x2215c35) where GE-Proton 11-17 presents with the same prefix and caches;
# why is not known yet. Names a shader-fixed GE-Proton to try when one is
# installed. Says nothing after any other run; always status 0.
larp_no_first_frame_hint() {
  local log="$1" proton="$2" name ver="" ge
  larp_log_no_first_frame "$log" || return 0
  name="${proton##*/}"
  if [[ -r "$proton/version" ]]; then
    ver="$(head -n 1 "$proton/version" 2>/dev/null || true)"
  fi
  {
    printf 'note: larp ended before its first frame under %s%s\n' "$name" "${ver:+ ($ver)}"
    printf '      (play.log: "stall: no frame begun ... (frame 1)", and no swap chain was made).\n'
    if larp_ge_proton_fixed "$name"; then
      printf '      Please report it with the logs (larp.exe zip-logs) and a PROTON_LOG=1 run.\n'
    else
      printf '      Seen with Proton Experimental experimental-11.0-20261123b, where GE-Proton 11-17\n'
      printf '      presents on the same machine (#4000). The cause is not known yet.\n'
      ge="$(larp_find_fixed_ge_proton || true)"
      if [[ -n "$ge" ]]; then
        printf '      Try this GE-Proton: PROTONPATH=%q linux/run.sh ...\n' "$ge"
      else
        printf '      Try GE-Proton 11-16 or newer: unpack it into ~/.local/share/Steam/compatibilitytools.d\n'
        printf '      and set PROTONPATH to its folder.\n'
      fi
    fi
  } >&2
  return 0
}

larp_detect_gpu() {
  local override="${LARP_LINUX_GPU:-auto}"
  override="${override,,}"
  case "$override" in
    nvidia|amd)
      printf '%s\n' "$override"
      return 0
      ;;
  esac

  local vendor_file vendor has_nvidia=0 has_amd=0
  for vendor_file in /sys/class/drm/card*/device/vendor; do
    [[ -r "$vendor_file" ]] || continue
    vendor="$(<"$vendor_file")"
    vendor="${vendor,,}"
    case "$vendor" in
      0x10de) has_nvidia=1 ;;
      0x1002) has_amd=1 ;;
    esac
  done

  if [[ "$has_nvidia" -eq 1 ]]; then
    printf 'nvidia\n'
  elif [[ "$has_amd" -eq 1 ]]; then
    printf 'amd\n'
  else
    printf 'unknown\n'
  fi
}

# Succeeds when an AMD RX 9000 (RDNA4, FP8 matrix units) card is present:
# the device ids the launcher's detect_gpu_arch takes as RDNA4.
larp_has_rdna4() {
  local dev vendor id
  for dev in /sys/class/drm/card*/device; do
    [[ -r "$dev/vendor" && -r "$dev/device" ]] || continue
    vendor="$(<"$dev/vendor")"
    id="$(<"$dev/device")"
    [[ "${vendor,,}" == 0x1002 ]] || continue
    if (( id >= 0x7550 && id <= 0x759f )); then
      return 0
    fi
  done
  return 1
}

larp_wine_system32_dir() {
  printf '%s/pfx/drive_c/windows/system32\n' "$WINEPREFIX"
}

larp_has_native_d3dcompiler() {
  local dll size
  dll="$(larp_wine_system32_dir)/d3dcompiler_47.dll"
  [[ -f "$dll" ]] || return 1
  if command -v stat >/dev/null 2>&1; then
    size="$(stat -c '%s' "$dll" 2>/dev/null || echo 0)"
  else
    size="$(wc -c < "$dll" 2>/dev/null || echo 0)"
  fi
  [[ "$size" -ge 1000000 ]]
}
# Whether the prefix's user.reg (arg 1) reports Windows 11 to larp.exe (Wine's per-program
# AppDefaults "Version"), as linux/run.sh sets it on AMD for FSR frame generation.
larp_has_win11_appdefault() {
  [[ -f "$1" ]] || return 1
  awk '
    /^\[/ { inside = (tolower($0) ~ /^\[software\\+wine\\+appdefaults\\+larp\.exe\]/) ; next }
    inside && tolower($0) ~ /^"version"="win11"/ { found = 1 }
    END { exit found ? 0 : 1 }
  ' "$1"
}
larp_has_old_d3dcompiler() {
  local dll
  dll="$(larp_wine_system32_dir)/d3dcompiler_47.dll"
  [[ -f "$dll" ]] && [[ "$(sha256sum "$dll" | cut -d ' ' -f 1)" == "e994847e01a6f1e4cbdc5a864616ac262f67ee4f14db194984661a8d927ab7f4" ]]
}


larp_find_nvidia_wine_dir() {
  local dirs=(
    "/run/opengl-driver/lib/nvidia/wine"
    "/usr/lib/nvidia/wine"
    "/usr/lib64/nvidia/wine"
    "/usr/lib/x86_64-linux-gnu/nvidia/wine"
    "/usr/lib/x86_64-linux-gnu/GL/default/lib/nvidia/wine"
  )
  local d
  for d in "${dirs[@]}"; do
    if [[ -d "$d" ]]; then
      printf '%s\n' "$d"
      return 0
    fi
  done
  return 1
}

larp_collect_pv_paths() {
  local -a raw_paths=()
  local item existing target parent

  if [[ -n "${PRESSURE_VESSEL_FILESYSTEMS_RW:-}" ]]; then
    IFS=':' read -r -a existing <<< "$PRESSURE_VESSEL_FILESYSTEMS_RW"
    raw_paths+=("${existing[@]}")
  fi

  for item in "$@"; do
    [[ -n "$item" ]] || continue
    if [[ -e "$item" ]]; then
      if [[ -L "$item" ]]; then
        target="$(realpath -e "$item" 2>/dev/null || true)"
        if [[ -n "$target" ]]; then
          parent="$target"
          [[ -f "$parent" ]] && parent="$(dirname "$parent")"
          raw_paths+=("$parent")
        fi
      fi
      parent="$(larp_abspath "$item")"
      [[ -f "$parent" ]] && parent="$(dirname "$parent")"
      raw_paths+=("$parent")
    else
      raw_paths+=("$(larp_abspath "$item")")
    fi
  done

  local -A seen=()
  local -a filtered=()
  local p
  for p in "${raw_paths[@]}"; do
    [[ -n "$p" && "$p" != *:* ]] || continue
    case "$p" in
      /|/home|/home/*|/tmp|/tmp/*|/usr|/usr/*|/var|/var/*|/etc|/etc/*|/run|/run/*|/dev|/dev/*|/proc|/proc/*|/sys|/sys/*|/nix|/nix/*)
        continue
        ;;
    esac
    if [[ -z "${seen[$p]:-}" ]]; then
      seen["$p"]=1
      filtered+=("$p")
    fi
  done

  local IFS=':'
  printf '%s\n' "${filtered[*]:-}"
}

# The cache directory larp_load_config settles on, without its checks. A script
# that has not loaded the configuration (build.sh) gets it from a subshell, so
# that nothing from linux.env reaches its environment.
larp_cache_dir() {
  if [[ -n "${LARP_LINUX_CACHE:-}" ]]; then
    printf '%s\n' "$LARP_LINUX_CACHE"
  else
    (larp_load_dirs >/dev/null && printf '%s\n' "$LARP_LINUX_CACHE")
  fi
}

# Every file of the checkout that flake.nix reads, itself included. All of
# them sit in the root of the checkout.
LARP_NIX_FLAKE_FILES=(flake.nix flake.lock)

# Percent-encodes a path for use in a `path:` flake reference, which is a URL:
# a space, `#`, `?` or `%` in it would otherwise be misread or rejected.
larp_url_encode_path() {
  local LC_ALL=C s="$1" out="" c i
  for ((i = 0; i < ${#s}; i++)); do
    c="${s:i:1}"
    case "$c" in
      [A-Za-z0-9/._~-]) out+="$c" ;;
      *)
        printf -v c '%%%02X' "'$c"
        out+="$c"
        ;;
    esac
  done
  printf '%s\n' "$out"
}

# Re-runs the calling script inside the flake's dev shell. Returns 1 when that
# cannot be done, so that the caller reports the missing tools itself.
#
# Nix copies the whole directory of a `path:` flake into the store, one copy
# per state of the tree: target/, .git and anything untracked, so each change
# leaves a new copy behind. So the dev shell is evaluated from a copy of
# LARP_NIX_FLAKE_FILES alone, in <cache dir>/nix-flake/<hash of those files>.
#
# A copy is filled in a staging.* directory beside it and renamed into place,
# and the scripts do not write to it again, so those started together or from
# checkouts with other flakes never see a half-written or foreign one. Nix
# does write to it once when the checkout has no flake.lock: the lock it
# resolves goes into the copy, not the checkout. Copies of earlier flakes, and
# the staging.* directory of a run killed while filling one, are left behind
# (about 2 KiB each).
larp_reexec_in_nix() {
  local repo_root="$1"
  local script_path="$2"
  shift 2
  if [[ "${LARP_NO_NIX_AUTO:-0}" == "1" || "${LARP_IN_NIX_SHELL:-0}" == "1" ]]; then
    return 1
  fi
  if ! command -v nix >/dev/null 2>&1; then
    return 1
  fi
  # Release folders ship the scripts without the flake.
  if [[ ! -f "$repo_root/flake.nix" ]]; then
    return 1
  fi

  local base sums key flake_dir staging file
  local -a files=()
  for file in "${LARP_NIX_FLAKE_FILES[@]}"; do
    if [[ -f "$repo_root/$file" ]]; then
      files+=("$file")
    fi
  done
  if [[ "${#files[@]}" -eq 0 ]] || ! sums="$(cd "$repo_root" && sha256sum "${files[@]}")"; then
    printf 'warning: cannot hash the flake files in %s; not entering nix develop.\n' "$repo_root" >&2
    return 1
  fi
  key="$(sha256sum <<< "$sums")" || return 1
  key="${key:0:16}"
  [[ "${#key}" -eq 16 ]] || return 1

  base="$(larp_cache_dir "$repo_root")/nix-flake" || return 1
  mkdir -p "$base" || return 1
  # Nix refuses a flake directory that is a symlink.
  base="$(cd "$base" && pwd -P)" || return 1
  flake_dir="$base/$key"
  if [[ ! -d "$flake_dir" ]]; then
    staging="$(mktemp -d "$base/staging.XXXXXX")" || return 1
    for file in "${files[@]}"; do
      if ! cp "$repo_root/$file" "$staging/$file"; then
        rm -rf "$staging"
        return 1
      fi
    done
    # Fails when another script got there first; its copy is the same.
    mv -T "$staging" "$flake_dir" 2>/dev/null || rm -rf "$staging"
    [[ -d "$flake_dir" ]] || return 1
  fi

  export LARP_IN_NIX_SHELL=1
  exec nix develop "path:$(larp_url_encode_path "$flake_dir")" -c "$script_path" "$@"
}

# Keeping the screen awake while the game runs. The game reads gamepads
# through Wine, which the display server does not count as user activity, and
# Wine's power-request calls (SetThreadExecutionState, PowerSetRequest) are
# stubs, so nothing else stops the screensaver or DPMS from blanking the
# screen mid-game. LARP_LINUX_INHIBIT_IDLE=0 turns this off.
#
# Two mechanisms, each one a no-op where it does not apply:
#   * GNOME and KDE sessions (Wayland or X11): a session-bus inhibitor, held
#     by gnome-session-inhibit / kde-inhibit. Such an inhibitor lasts only as
#     long as the D-Bus connection that asked for it, so a one-shot `gdbus
#     call` would release it at once; the tool stays up around a watchdog
#     command that ends when this script does.
#   * X11 sessions without a running session inhibitor: the X server's own
#     screensaver and DPMS are switched off and put back to what `xset q`
#     reported, for desktops without an inhibitor service (tiling window
#     managers). Not under gamescope (Steam Deck Game Mode): xset there
#     reaches only its nested Xwayland. The old settings are also saved to
#     $XDG_RUNTIME_DIR, one file per display, so the next launch on that
#     display restores them after a SIGKILL, whether or not it changes them
#     again.
LARP_IDLE_HOLDER_PID=""
LARP_IDLE_XSET_TIMEOUT=""
LARP_IDLE_XSET_CYCLE=""
LARP_IDLE_XSET_DPMS=0
LARP_IDLE_XSET_SAVED=""

larp_inhibit_idle_enabled() {
  local value="${LARP_LINUX_INHIBIT_IDLE:-1}"
  value="${value,,}"
  [[ "$value" != "0" && "$value" != "off" && "$value" != "false" && "$value" != "no" ]]
}

# Prints "<screensaver timeout> <cycle> <dpms: on|off|none>" from `xset q`;
# fails when the X server does not answer.
larp_xset_idle_state() {
  local line timeout="" cycle="" dpms="none"
  while IFS= read -r line; do
    if [[ "$line" =~ timeout:[[:space:]]*([0-9]+)[[:space:]]+cycle:[[:space:]]*([0-9]+) ]]; then
      timeout="${BASH_REMATCH[1]}"
      cycle="${BASH_REMATCH[2]}"
    elif [[ "$line" == *"DPMS is Enabled"* ]]; then
      dpms="on"
    elif [[ "$line" == *"DPMS is Disabled"* ]]; then
      dpms="off"
    fi
  done < <(xset q 2>/dev/null)
  [[ -n "$timeout" ]] || return 1
  printf '%s %s %s\n' "$timeout" "$cycle" "$dpms"
}

# Succeeds while the inhibitor started by larp_inhibit_idle_start is still a
# running child of this shell; a PID that has exited may belong to another
# process by now.
larp_idle_holder_running() {
  [[ -n "$LARP_IDLE_HOLDER_PID" ]] || return 1
  local running
  running=" $(jobs -pr) "
  running="${running//$'\n'/ }"
  [[ "$running" == *" $LARP_IDLE_HOLDER_PID "* ]]
}

# Succeeds when the X server's screensaver and DPMS are the ones that blank
# this screen and xset is there to change them.
larp_xset_applies() {
  local desktop=":${XDG_CURRENT_DESKTOP:-}:"
  desktop="${desktop^^}"
  [[ -n "${DISPLAY:-}" && -z "${WAYLAND_DISPLAY:-}" && "${XDG_SESSION_TYPE:-x11}" != "wayland" ]] \
    && [[ -z "${GAMESCOPE_WAYLAND_DISPLAY:-}" && "$desktop" != *:GAMESCOPE:* ]] \
    && command -v xset >/dev/null 2>&1
}

# Prints the file that holds the settings to put back on this display; fails
# without $XDG_RUNTIME_DIR or $DISPLAY.
larp_xset_saved_file() {
  [[ -n "${XDG_RUNTIME_DIR:-}" && -n "${DISPLAY:-}" ]] || return 1
  printf '%s/larp-xset-idle-%s\n' "$XDG_RUNTIME_DIR" "${DISPLAY//[^A-Za-z0-9._-]/_}"
}

# Prints the start time of process <pid> (field 22 of /proc/<pid>/stat, in
# clock ticks since boot); fails without /proc or that process.
larp_proc_start_time() {
  local stat
  local -a fields
  { read -r stat < "/proc/$1/stat"; } 2>/dev/null || return 1
  # The command name (field 2) is in parentheses and may hold spaces.
  read -r -a fields <<< "${stat##*) }"
  [[ "${fields[19]:-}" =~ ^[0-9]+$ ]] || return 1
  printf '%s\n' "${fields[19]}"
}

# Puts back the settings a launcher that was killed (SIGKILL) left in <file>:
# "<pid> <start time or -> <display> <timeout or -> <cycle or ->
# <dpms: 1 if switched off>". Fails while that launcher is still running; the
# settings are its to restore.
larp_xset_restore_saved() {
  local file="$1" pid="" start="" display="" timeout="" cycle="" dpms="" now
  [[ -f "$file" ]] || return 0
  read -r pid start display timeout cycle dpms < "$file" || true
  if [[ "$pid" =~ ^[0-9]+$ ]] && kill -0 "$pid" 2>/dev/null; then
    # Another process may have the dead launcher's PID by now; the start time
    # tells them apart. Without /proc, the PID alone has to do.
    now="$(larp_proc_start_time "$pid")" || now="-"
    [[ "$start" != "-" && "$now" != "-" && "$start" != "$now" ]] || return 1
  fi
  if [[ "$display" == "$DISPLAY" ]]; then
    [[ "$timeout" == "-" ]] || xset s "$timeout" "$cycle" 2>/dev/null || true
    [[ "$dpms" != "1" ]] || xset +dpms 2>/dev/null || true
  fi
  rm -f "$file"
  return 0
}

# Switches the X server's screensaver and DPMS off, recording the old settings
# in <saved file> (none if empty).
larp_xset_idle_start() {
  local saved="$1" state timeout cycle dpms start
  state="$(larp_xset_idle_state)" || return 0
  read -r timeout cycle dpms <<< "$state"

  # What will be changed is recorded first, so that a signal arriving while
  # xset runs still finds it to put back.
  [[ "$timeout" -eq 0 ]] || { LARP_IDLE_XSET_TIMEOUT="$timeout"; LARP_IDLE_XSET_CYCLE="$cycle"; }
  [[ "$dpms" != "on" ]] || LARP_IDLE_XSET_DPMS=1
  [[ -n "$LARP_IDLE_XSET_TIMEOUT" || "$LARP_IDLE_XSET_DPMS" -eq 1 ]] || return 0
  start="$(larp_proc_start_time "$$")" || start="-"
  if [[ -n "$saved" ]] && printf '%s %s %s %s %s %s\n' "$$" "$start" "$DISPLAY" \
    "${LARP_IDLE_XSET_TIMEOUT:--}" "${LARP_IDLE_XSET_CYCLE:--}" "$LARP_IDLE_XSET_DPMS" \
    > "$saved" 2>/dev/null; then
    LARP_IDLE_XSET_SAVED="$saved"
  fi

  if [[ -n "$LARP_IDLE_XSET_TIMEOUT" ]] && ! xset s off 2>/dev/null; then
    LARP_IDLE_XSET_TIMEOUT=""
  fi
  if [[ "$LARP_IDLE_XSET_DPMS" -eq 1 ]] && ! xset -dpms 2>/dev/null; then
    LARP_IDLE_XSET_DPMS=0
  fi
  if [[ -n "$LARP_IDLE_XSET_TIMEOUT" || "$LARP_IDLE_XSET_DPMS" -eq 1 ]]; then
    printf 'info: keeping the screen awake while the game runs (xset; restored on exit).\n' >&2
  fi
}

# Call as `larp_inhibit_idle_start || true`: a failure here (a closed standard
# error, say) must not stop the game from starting.
larp_inhibit_idle_start() {
  # Settings a killed launcher left changed are put back first, also when
  # this launch will not change them (turned off, or an inhibitor is held).
  local saved="" saved_owned=0
  if saved="$(larp_xset_saved_file)"; then
    larp_xset_restore_saved "$saved" || saved_owned=1
  fi
  larp_inhibit_idle_enabled || return 0

  local desktop=":${XDG_CURRENT_DESKTOP:-}:" tool=""
  desktop="${desktop^^}"
  local -a inhibitor=()
  case "$desktop" in
    *:GNOME:*)
      tool="gnome-session-inhibit"
      inhibitor=(gnome-session-inhibit --inhibit idle --reason "larp is running")
      ;;
    *:KDE:*)
      tool="kde-inhibit"
      inhibitor=(kde-inhibit --power --screenSaver)
      ;;
  esac
  if [[ -n "$tool" ]] && command -v "$tool" >/dev/null 2>&1; then
    # shellcheck disable=SC2016 # expanded by the inner bash
    "${inhibitor[@]}" bash -c 'while kill -0 "$1" 2>/dev/null; do sleep 1; done' _ "$$" \
      >/dev/null 2>&1 &
    LARP_IDLE_HOLDER_PID=$!
    # Without a session bus the tool fails at once.
    sleep 0.5
    if larp_idle_holder_running; then
      printf 'info: keeping the screen awake while the game runs (%s).\n' "$tool" >&2
    else
      LARP_IDLE_HOLDER_PID=""
      printf 'info: %s exited at once, so it is not keeping the screen awake.\n' "$tool" >&2
    fi
  elif [[ -n "$tool" ]]; then
    printf 'info: %s is not installed, so the desktop may blank the screen mid-game (gamepad input is not idle input).\n' "$tool" >&2
  fi

  # A desktop that holds an inhibitor manages the X server's settings itself;
  # a launcher still running on this display has already changed them.
  if [[ -z "$LARP_IDLE_HOLDER_PID" && "$saved_owned" -eq 0 ]] && larp_xset_applies; then
    larp_xset_idle_start "$saved"
  fi
  return 0
}

# Undoes larp_inhibit_idle_start; safe to call more than once.
larp_inhibit_idle_stop() {
  if larp_idle_holder_running; then
    # Not waited for: an inhibitor that ignored SIGTERM must not keep the
    # launcher from exiting; its watchdog ends within a second of that.
    kill "$LARP_IDLE_HOLDER_PID" 2>/dev/null || true
  fi
  LARP_IDLE_HOLDER_PID=""
  if [[ -n "$LARP_IDLE_XSET_TIMEOUT" ]]; then
    xset s "$LARP_IDLE_XSET_TIMEOUT" "$LARP_IDLE_XSET_CYCLE" 2>/dev/null || true
    LARP_IDLE_XSET_TIMEOUT=""
  fi
  if [[ "$LARP_IDLE_XSET_DPMS" -eq 1 ]]; then
    xset +dpms 2>/dev/null || true
    LARP_IDLE_XSET_DPMS=0
  fi
  if [[ -n "$LARP_IDLE_XSET_SAVED" ]]; then
    rm -f "$LARP_IDLE_XSET_SAVED"
    LARP_IDLE_XSET_SAVED=""
  fi
  return 0
}

# D4R (d4r, "DLSS 4 on Radeon"): whether the d4r runtime in $1 is complete.
# $1 is d4r's release zip extracted as it is (d3d12.dll, d3d12core.dll and its
# d4r/ folder at the top) with its install.sh run there, which adds NVIDIA's
# nvngx_dlss.dll to d4r/. Says what is missing when the folder is there but
# incomplete; silent when there is no folder.
larp_d4r_ready() {
  local dir="$1" file
  local -a missing=()
  [[ -d "$dir" ]] || return 1
  for file in d3d12.dll d3d12core.dll d4r/nvngx.dll d4r/d4r.ini d4r/nvngx_dlss.dll; do
    [[ -e "$dir/$file" ]] || missing+=("$file")
  done
  if (( ${#missing[@]} > 0 )); then
    printf 'warning: D4R: %s is incomplete (missing: %s); run d4r'"'"'s install.sh there. D4R is off.\n' \
      "$dir" "${missing[*]}" >&2
    return 1
  fi
}

# Links D4R's runtime beside larp.exe ($1) from $2 when $3 is 1: its folder
# d4r/ (the NGX shim larp loads as D4R), d4r's patched vkd3d-proton
# (d3d12.dll, d3d12core.dll), which Wine loads from the program's folder
# before Proton's, d4r_boot.dll (the NVIDIA identity NGX needs; larp loads it
# only right before NGX's init) and the Proton's ($4) dxvk-nvapi as
# nvapi64.dll, which Proton otherwise removes from the prefix on AMD.
# Otherwise removes such links again, so Proton's own vkd3d-proton is used.
# Only links are made or removed, never files.
larp_stage_d4r() {
  local bin_dir="$1" d4r_dir="$2" wanted="$3" proton="${4:-}" name link source
  for name in d4r d3d12.dll d3d12core.dll d4r_boot.dll nvapi64.dll; do
    link="$bin_dir/$name"
    source="$d4r_dir/$name"
    [[ "$name" != nvapi64.dll ]] || source="$proton/files/lib/wine/nvapi/x86_64-windows/nvapi64.dll"
    if [[ "$wanted" == 1 ]]; then
      if [[ -e "$link" && ! -L "$link" ]]; then
        printf 'warning: D4R: %s is not a link; left as it is\n' "$link" >&2
        continue
      fi
      if [[ ! -e "$source" ]]; then
        printf 'warning: D4R: no %s; D4R may not start\n' "$source" >&2
        rm -f "$link"
        continue
      fi
      ln -sfn "$source" "$link"
    elif [[ -L "$link" ]]; then
      rm -f "$link"
    fi
  done
  if [[ "$wanted" == 1 ]]; then
    printf 'D4R: d4r runtime from %s (d4r'"'"'s patched vkd3d-proton in place of Proton'"'"'s)\n' "$d4r_dir"
  fi
}

# Prints the value of key $3 in section [$2] of the ini file $1 (spaces
# around it removed, ; comments ignored); nothing where it is not set.
larp_ini_value() {
  awk -v section="$2" -v key="$3" '
    { sub(/\r$/, "") }
    /^[[:space:]]*;/ { next }
    /^[[:space:]]*\[/ { in_section = (tolower($0) ~ "^[[:space:]]*\\[" tolower(section) "\\]"); next }
    in_section {
      eq = index($0, "=")
      if (!eq) next
      name = substr($0, 1, eq - 1); value = substr($0, eq + 1)
      gsub(/^[[:space:]]+|[[:space:]]+$/, "", name); gsub(/^[[:space:]]+|[[:space:]]+$/, "", value)
      if (tolower(name) == tolower(key)) { print value; exit }
    }' "$1" 2>/dev/null
}

# d4r's DLSS frame generation (d4r.ini [FrameGeneration] Backend = dlssg, or
# D4R_FG_BACKEND): enables its Vulkan layer (VK_NVX_binary_import on RADV,
# through which NVIDIA's DLSS-G runs its kernels) for the whole process from
# the start, as d4r_boot.dll does. larp loads d4r_boot.dll only after its
# D3D12 device is made, too late for the layer to be in it. The values are
# d4r_boot.dll's; ones already in the environment win.
larp_d4r_fg_layer() {
  local dir="$1" ini="$1/d4r/d4r.ini" layer="$1/d4r/fg/dlssg/layer" backend cache exact
  backend="${D4R_FG_BACKEND:-$(larp_ini_value "$ini" FrameGeneration Backend)}"
  [[ "${backend,,}" == dlssg && -f "$layer/nvxrt_layer.json" ]] || return 0
  export VK_ADD_LAYER_PATH="$layer${VK_ADD_LAYER_PATH:+:$VK_ADD_LAYER_PATH}"
  [[ ":${VK_INSTANCE_LAYERS:-}:" == *:VK_LAYER_NVXRT_nvx:* ]] \
    || export VK_INSTANCE_LAYERS="${VK_INSTANCE_LAYERS:+$VK_INSTANCE_LAYERS:}VK_LAYER_NVXRT_nvx"
  cache="$(larp_ini_value "$ini" FrameGeneration KernelCache)"
  [[ -z "$cache" ]] || export NVXRT_CACHE="${NVXRT_CACHE:-$cache}"
  export NVXRT_LOG="${NVXRT_LOG:-$layer/../nvxrt.log}"
  exact="$(larp_ini_value "$ini" FrameGeneration Exact)"
  case "${exact,,}" in
    1|true|yes|on) ;;
    *)
      export NVXRT_TEX="${NVXRT_TEX:-hw}" NVXRT_ACC="${NVXRT_ACC:-fast}" NVXRT_SHADOW="${NVXRT_SHADOW:-b,c,r}"
      ;;
  esac
}

# Sets key $3 in section [$2] of the ini file $1 to $4: the first line setting
# it is replaced (comments are left alone), else the line is added at the end of the
# section. The file must have the section.
larp_ini_set() {
  local file="$1" tmp
  tmp="$(mktemp "$file.XXXXXX")"
  awk -v section="$2" -v key="$3" -v value="$4" '
    function header(line) { return line ~ /^[[:space:]]*\[/ }
    function named(line,   n) {
      n = line; sub(/^[[:space:]]*;?[[:space:]]*/, "", n)
      if (index(n, "=") == 0) return 0
      n = substr(n, 1, index(n, "=") - 1); gsub(/[[:space:]]+$/, "", n)
      return tolower(n) == tolower(key)
    }
    {
      line = $0; sub(/\r$/, "", line)
      if (header(line)) {
        if (in_section && !done) { print key " = " value; done = 1 }
        in_section = (tolower(line) ~ "^[[:space:]]*\\[" tolower(section) "\\]")
      } else if (in_section && !done && named(line) && line !~ /^[[:space:]]*;[^=]*[[:space:]][^=]*=/) {
        print key " = " value; done = 1; next
      }
      print
    }
    END { if (in_section && !done) print key " = " value }' "$file" > "$tmp" && mv "$tmp" "$file"
}

# larp.exe in a folder the D4R runtime can be linked into: Wine loads d4r's
# d3d12.dll only from the program's own folder, and an AppImage's is
# read-only. Prints $1 where its folder is writable, else the path of a copy
# of it in $2 (made again only when it differs).
larp_d4r_exe() {
  local exe="$1" dir="$2"
  if [[ -w "$(dirname "$exe")" ]]; then
    printf '%s\n' "$exe"
    return 0
  fi
  mkdir -p "$dir"
  cmp -s "$exe" "$dir/larp.exe" || cp -f "$exe" "$dir/larp.exe"
  printf '%s\n' "$dir/larp.exe"
}
