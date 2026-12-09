# Releasing a New Version (Cloudflare R2 + Radicle)

Step-by-step guide to build, publish, and push a new `larp-xmem` AppImage release so the in-app auto-updater (`linux/launcher/updater.py`) picks it up automatically.

---

## Prerequisites

- **Rust + `cargo-xwin` + `dxc` + `cabextract` + `patchelf` + `rsvg-convert`** installed locally.
- **Cloudflare CLI (`cf`)** authenticated with access to the `freaky-larp` R2 bucket.
- **Radicle (`rad`)** installed (`~/.radicle/bin`) with `rad` remote configured (`rad://zfCC16ULoXf9UTDB7QqQah7fx6pu`).

---

## 1. Set the new version

```bash
export VERSION="2.0.1"
export R2_BUCKET="freaky-larp"
export R2_BASE="https://pub-e53b1afebf6c46948f7435d80969812f.r2.dev"
export OUT_DIR="/tmp/larp-release-$VERSION"
mkdir -p "$OUT_DIR"
```

---

## 2. Build `larp.exe`, shaders, and run checks

```bash
cd /mnt/Games/Project/larp
bash -n linux/*.sh linux/appimage/*.sh
python3 linux/launcher/larp_launcher.py --selftest
QT_QPA_PLATFORM=offscreen python3 linux/launcher/tests/gui_regression.py
./linux/build.sh
```

---

## 3. Build the AppImage (`LarpXmem-x86_64.AppImage`)

Create a reusable Python packaging venv once (if you don't already have one):

```bash
VENV="/tmp/larp-appimage-venv"
if [[ ! -x "$VENV/bin/pyinstaller" ]]; then
  python3 -m venv "$VENV"
  "$VENV/bin/pip" install --upgrade pip
  "$VENV/bin/pip" install pyinstaller PySide6-Essentials Pillow
  "$VENV/bin/pip" install 'umu-launcher[cli] @ git+https://github.com/Open-Wine-Components/umu-launcher.git@cf3d1b107147480c447ffbfb3f789dc74335074c'
fi

APPIMAGETOOL="/tmp/appimagetool-x86_64.AppImage"
if [[ ! -x "$APPIMAGETOOL" ]]; then
  curl -fL --retry 3 -o "$APPIMAGETOOL" \
    https://github.com/AppImage/appimagetool/releases/download/continuous/appimagetool-x86_64.AppImage
  chmod +x "$APPIMAGETOOL"
fi
```

Assemble the AppImage and `.sha256`:

```bash
PATH="$VENV/bin:$PATH" \
  OUTPUT_DIR="$OUT_DIR" \
  APPIMAGETOOL="$APPIMAGETOOL" \
  LARP_VERSION="$VERSION" \
  APPIMAGE_EXTRACT_AND_RUN=1 \
  ./linux/appimage/build.sh
```

---

## 4. Upload AppImage + SHA-256 to Cloudflare R2 (`freaky-larp`)

```bash
cf r2 objects put "releases/$VERSION/LarpXmem-x86_64.AppImage.sha256" \
  --bucket-name "$R2_BUCKET" \
  --content-type "text/plain; charset=utf-8" \
  --file "$OUT_DIR/LarpXmem-x86_64.AppImage.sha256"

cf r2 objects put "releases/$VERSION/LarpXmem-x86_64.AppImage" \
  --bucket-name "$R2_BUCKET" \
  --content-type "application/octet-stream" \
  --file "$OUT_DIR/LarpXmem-x86_64.AppImage"
```

Verify the download URL returns `HTTP/1.1 200 OK`:

```bash
curl -fsI "$R2_BASE/releases/$VERSION/LarpXmem-x86_64.AppImage"
```

---

## 5. Update `releases/releases.json` on R2 (triggers the in-app auto-updater)

Fetch the current manifest, prepend the new release entry, and upload it back:

```bash
curl -fsSL "$R2_BASE/releases/releases.json" -o "$OUT_DIR/releases.json"
```

Edit `$OUT_DIR/releases.json` (add a new object to the JSON array with `"tag_name": "$VERSION"`, `"body": "..."`, and the two `assets` URLs pointing to `$R2_BASE/releases/$VERSION/LarpXmem-x86_64.AppImage` and `.sha256`), then upload:

```bash
cf r2 objects put "releases/releases.json" \
  --bucket-name "$R2_BUCKET" \
  --content-type "application/json; charset=utf-8" \
  --file "$OUT_DIR/releases.json"
```

Verify the launcher's updater sees the new release live:

```bash
python3 -c 'import sys; sys.path.insert(0, "linux/launcher"); import updater; print(updater.latest())'
```

---

## 6. Update `README.md`, tag, and sync to Radicle

1. Update the `README.md` Option A download link to `$R2_BASE/releases/$VERSION/LarpXmem-x86_64.AppImage` (and `.sha256`).
2. Commit, tag, push, and sync to Radicle:

```bash
export PATH="$HOME/.radicle/bin:$PATH"
SHA="$(cat "$OUT_DIR/LarpXmem-x86_64.AppImage.sha256")"

git add README.md
git commit -m "docs: update AppImage download link to $VERSION"
git tag -a "$VERSION" -m "larp-xmem $VERSION

AppImage:
$R2_BASE/releases/$VERSION/LarpXmem-x86_64.AppImage

SHA-256:
$R2_BASE/releases/$VERSION/LarpXmem-x86_64.AppImage.sha256
$SHA"

git push rad main
git push rad "$VERSION"
rad sync --announce
rad sync status
```
