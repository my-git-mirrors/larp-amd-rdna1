#!/usr/bin/env bash
# Assemble LarpXmem-x86_64.AppImage from a prebuilt release binary + replacement shaders.
set -euo pipefail

repo="$(cd "$(dirname "$0")/../.." && pwd)"
: "${APPIMAGETOOL:?Set APPIMAGETOOL to an executable appimagetool}"
command -v rsvg-convert >/dev/null 2>&1 || { echo 'rsvg-convert is required to build the AppImage (install librsvg)' >&2; exit 1; }

exe="$repo/target/x86_64-pc-windows-msvc/release/larp.exe"
shaders="$repo/target/shader-replace"
test -f "$exe" || { echo "Missing $exe — run ./linux/build.sh first" >&2; exit 1; }
test -d "$shaders" || { echo "Missing $shaders — run ./linux/build.sh first" >&2; exit 1; }
# Optional: a linux/presets/*.env copied to a new user's linux.env on the first start.
preset="${LARP_APPIMAGE_PRESET:-}"
if [[ -n "$preset" ]]; then
  [[ "$preset" == */* ]] || preset="$repo/linux/presets/$preset.env"
  test -f "$preset" || { echo "Missing preset $preset" >&2; exit 1; }
fi

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

python3 -m PyInstaller \
  --noconfirm --clean --onedir --name larp-xmem \
  --paths "$repo/linux/launcher" \
  --distpath "$work/dist" --workpath "$work/build" --specpath "$work" \
  --exclude-module PySide6.QtQml \
  --exclude-module PySide6.QtQuick \
  --exclude-module PySide6.QtQuickWidgets \
  --exclude-module PySide6.QtNetwork \
  --exclude-module PySide6.QtSql \
  --exclude-module PySide6.QtMultimedia \
  --exclude-module PySide6.QtMultimediaWidgets \
  --exclude-module PySide6.QtWebEngineCore \
  --exclude-module PySide6.QtWebEngineWidgets \
  --exclude-module PySide6.QtOpenGL \
  --exclude-module PySide6.QtOpenGLWidgets \
  --exclude-module PySide6.QtPrintSupport \
  --exclude-module PySide6.QtSvg \
  --exclude-module PySide6.QtTest \
  --exclude-module PySide6.QtDBus \
  --exclude-module PySide6.QtXml \
  --exclude-module PySide6.QtConcurrent \
  --exclude-module PySide6.QtPdf \
  --exclude-module PySide6.QtCharts \
  --exclude-module PySide6.Qt3DCore \
  --add-data "$repo/linux/launcher/larp-xmem.svg:." \
  "$repo/linux/launcher/larp_launcher.py"

# Freeze umu separately so the AppImage does not depend on the host's Python
# packages. Its entry point restores the host library path before spawning Wine.
python3 -m PyInstaller \
  --noconfirm --clean --onedir --name umu-run \
  --paths "$repo/linux/launcher" \
  --distpath "$work/dist" --workpath "$work/umu-build" --specpath "$work" \
  --collect-all umu --copy-metadata umu-launcher --collect-submodules Xlib --collect-submodules urllib3 \
  --add-data "$(python3 -c 'import umu.__main__; print(umu.__main__.__file__)'):umu" \
  "$repo/linux/appimage/umu-entry.py"

# Prune unused Qt6 runtime extras (translations, QML, unused plugins) to keep the AppImage lean.
pyside_dir="$work/dist/larp-xmem/_internal/PySide6"
if [[ -d "$pyside_dir" ]]; then
  rm -rf "$pyside_dir/Qt/translations" "$pyside_dir/Qt/qml" "$pyside_dir/Qt/resources"
  rm -rf "$pyside_dir/Qt/plugins/sqldrivers" "$pyside_dir/Qt/plugins/multimedia" \
         "$pyside_dir/Qt/plugins/printsupport" "$pyside_dir/Qt/plugins/position" \
         "$pyside_dir/Qt/plugins/geoservices" "$pyside_dir/Qt/plugins/tls" \
         "$pyside_dir/Qt/plugins/networkinformation" "$pyside_dir/Qt/plugins/qmllint"
fi

app="$work/AppDir"
mkdir -p "$app/usr/bin" "$app/usr/libexec" "$app/usr/lib/larp-tools" "$app/usr/linux" "$app/usr/target/x86_64-pc-windows-msvc/release" "$app/usr/target/shader-replace"

cp -a "$work/dist/larp-xmem" "$app/usr/bin/"
cp -a "$work/dist/umu-run" "$app/usr/libexec/"
mkdir -p "$app/usr/share/doc/larp-bundled-tools"
for license in /usr/share/doc/cabextract/copyright /usr/share/doc/libmspack0/copyright; do
  if [[ -f "$license" ]]; then
    cp "$license" "$app/usr/share/doc/larp-bundled-tools/$(basename "$(dirname "$license")")-copyright"
  fi
done
cabextract="$(command -v cabextract)" || { echo 'cabextract is required to build the AppImage' >&2; exit 1; }
cp -L "$cabextract" "$app/usr/bin/cabextract"
# Debian/Ubuntu link cabextract to libmspack; other builds may link it
# statically. Do not bundle libc or leak this private library to Wine.
cab_deps="$(ldd "$cabextract")"
if [[ "$cab_deps" == *'not found'* ]]; then
  printf 'Missing cabextract dependency:\n%s\n' "$cab_deps" >&2
  exit 1
fi
mspack="$(printf '%s\n' "$cab_deps" | awk '/libmspack\.so/ {print $3; exit}')"
if [[ -n "$mspack" ]]; then
  cp -L "$mspack" "$app/usr/lib/larp-tools/$(basename "$mspack")"
  patchelf --set-rpath '$ORIGIN/../lib/larp-tools' "$app/usr/bin/cabextract"
fi
cat > "$app/usr/bin/umu-run" <<'UMU'
#!/usr/bin/env bash
set -eu
bin_dir="$(cd "$(dirname "$0")" && pwd)"
export PYINSTALLER_RESET_ENVIRONMENT=1
exec "$bin_dir/../libexec/umu-run/umu-run" "$@"
UMU
chmod +x "$app/usr/bin/umu-run"
cp "$repo/linux/run.sh" "$repo/linux/setup.sh" "$repo/linux/common.sh" "$app/usr/linux/"
chmod +x "$app/usr/linux/run.sh" "$app/usr/linux/setup.sh"
cp -a "$repo/linux/presets" "$app/usr/linux/"
if [[ -n "$preset" ]]; then
  mkdir -p "$app/usr/share/larp"
  cp "$preset" "$app/usr/share/larp/preset.env"
fi
cp "$exe" "$app/usr/target/x86_64-pc-windows-msvc/release/larp.exe"
cp -a "$shaders/." "$app/usr/target/shader-replace/"

cat > "$app/AppRun" <<'RUN'
#!/usr/bin/env bash
set -eu
root="$(cd "$(dirname "$0")" && pwd)"
export LARP_LAUNCH_ROOT="$root/usr"
export LARP_VERSION="@VERSION@"
export PATH="$root/usr/bin:$PATH"
# A build with a preset: a new user's settings start from it.
cfg="${LARP_LINUX_CONFIG:-${LARP_ENV_FILE:-${XDG_CONFIG_HOME:-$HOME/.config}/larp/linux.env}}"
if [[ -f "$root/usr/share/larp/preset.env" && ! -e "$cfg" ]]; then
  mkdir -p "$(dirname "$cfg")"
  cp "$root/usr/share/larp/preset.env" "$cfg"
fi
case "${1:-}" in
  --play|--run)
    shift
    exec "$root/usr/linux/run.sh" "$@"
    ;;
  --setup)
    shift
    exec "$root/usr/linux/setup.sh" "$@"
    ;;
esac
exec "$root/usr/bin/larp-xmem/larp-xmem" "$@"
RUN

python3 - "$app/AppRun" <<'PYVERSION'
import os, pathlib, shlex, sys
path = pathlib.Path(sys.argv[1])
path.write_text(path.read_text().replace('"@VERSION@"', shlex.quote(os.environ.get('LARP_VERSION', 'dev'))))
PYVERSION
chmod +x "$app/AppRun"

# Fail packaging if either bundled executable cannot start, or if AppRun
# resolves umu to the host instead of the private copy.
env -u PYTHONHOME -u PYTHONPATH "$app/usr/bin/larp-xmem/larp-xmem" --selftest
"$app/usr/bin/umu-run" --version
"$app/usr/bin/cabextract" --version
python3 - "$work/smoke.cab" <<'PYCAB'
import pathlib, struct, sys
payload = b"bundled cabextract works\n"
name = b"check.txt\0"
file_entry = struct.pack("<IIHHHH", len(payload), 0, 0, 0, 0, 0x20) + name
file_offset = 44
data_offset = file_offset + len(file_entry)
data = struct.pack("<IHH", 0, len(payload), len(payload)) + payload
header = struct.pack("<4sIIIIIBBHHHHH", b"MSCF", 0, data_offset + len(data), 0,
                     file_offset, 0, 3, 1, 1, 1, 0, 0, 0)
folder = struct.pack("<IHH", data_offset, 1, 0)
pathlib.Path(sys.argv[1]).write_bytes(header + folder + file_entry + data)
PYCAB
mkdir -p "$work/cab-check"
"$app/usr/bin/cabextract" -q -d "$work/cab-check" "$work/smoke.cab"
[[ "$(cat "$work/cab-check/check.txt")" == 'bundled cabextract works' ]]
setup_check="$(LARP_LINUX_CONFIG=/dev/null LARP_HOME="$work/smoke-home" "$app/AppRun" --setup --check)"
[[ "$setup_check" == *"umu-run:     $app/usr/bin/umu-run"* ]] || {
  printf 'AppRun did not select bundled umu-run:\n%s\n' "$setup_check" >&2
  exit 1
}

cat > "$app/io.github.DekompileDisDih.larp_xmem.desktop" <<'DESKTOP'
[Desktop Entry]
Type=Application
Name=larp-xmem
Comment=Launch and configure larp-xmem
Exec=larp-xmem
Icon=larp-xmem
Categories=Game;
Terminal=false
DESKTOP

cp "$repo/linux/launcher/larp-xmem.svg" "$app/larp-xmem.svg"
rsvg-convert -w 256 -h 256 "$app/larp-xmem.svg" -o "$app/larp-xmem.png"
ln -s larp-xmem.png "$app/.DirIcon"
mkdir -p "$app/usr/share/metainfo"
cp "$repo/linux/appimage/io.github.DekompileDisDih.larp_xmem.appdata.xml" "$app/usr/share/metainfo/"
mkdir -p "$app/usr/share/applications" "$app/usr/share/icons/hicolor/256x256/apps"
cp "$app/io.github.DekompileDisDih.larp_xmem.desktop" "$app/usr/share/applications/"
cp "$app/larp-xmem.png" "$app/usr/share/icons/hicolor/256x256/apps/"

out="${OUTPUT_DIR:-$PWD}"
mkdir -p "$out"
# Validate locally: appimagetool's built-in validation checks URLs over the
# network, which would otherwise make an offline build fail.
if command -v appstreamcli >/dev/null 2>&1; then
  appstreamcli validate --no-net "$app/usr/share/metainfo/io.github.DekompileDisDih.larp_xmem.appdata.xml"
fi
ARCH=x86_64 "$APPIMAGETOOL" --no-appstream "$app" "$out/LarpXmem-x86_64.AppImage"
(cd "$out" && sha256sum LarpXmem-x86_64.AppImage > LarpXmem-x86_64.AppImage.sha256)
