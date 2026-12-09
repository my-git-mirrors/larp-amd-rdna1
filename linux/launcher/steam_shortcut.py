"""Steam non-Steam shortcut writer (shortcuts.vdf + grid artwork from game folder).

Zero external dependencies; preserves existing entries in shortcuts.vdf and
discovers icon/cover/hero/logo PNGs dynamically from the selected game directory.
"""
from __future__ import annotations

import shutil
import struct
import xml.etree.ElementTree as ET
import zlib
from pathlib import Path
from typing import Any


def compute_shortcut_appid(exe: str, app_name: str) -> int:
    """Computes Steam's unsigned 32-bit shortcut AppID."""
    key = (exe + app_name).encode("utf-8")
    return (zlib.crc32(key) | 0x80000000) & 0xFFFFFFFF


def _read_cstr(data: bytes, pos: int) -> tuple[str, int]:
    end = data.index(b"\x00", pos)
    return data[pos:end].decode("utf-8", errors="replace"), end + 1


def _parse_map(data: bytes, pos: int) -> tuple[dict[str, Any], int]:
    out: dict[str, Any] = {}
    n = len(data)
    while pos < n:
        kind = data[pos]
        pos += 1
        if kind == 0x08:
            break
        key, pos = _read_cstr(data, pos)
        if kind == 0x00:
            val, pos = _parse_map(data, pos)
        elif kind == 0x01:
            val, pos = _read_cstr(data, pos)
        elif kind == 0x02:
            val = struct.unpack_from("<I", data, pos)[0]
            pos += 4
        else:
            raise ValueError(f"Unsupported binary VDF field type 0x{kind:02x}")
        out[key] = val
    return out, pos


def parse_shortcuts_vdf(data: bytes) -> list[dict[str, Any]]:
    if not data:
        return []
    root, _ = _parse_map(data, 0)
    shortcuts = root.get("shortcuts", root.get("Shortcuts", {}))
    if not isinstance(shortcuts, dict):
        return []
    items = sorted(
        shortcuts.items(),
        key=lambda kv: int(kv[0]) if kv[0].isdigit() else 999999,
    )
    return [v for _, v in items if isinstance(v, dict)]


def _encode_map(obj: dict[str, Any]) -> bytes:
    buf = bytearray()
    for key, val in obj.items():
        kbytes = key.encode("utf-8") + b"\x00"
        if isinstance(val, dict):
            buf.append(0x00)
            buf.extend(kbytes)
            buf.extend(_encode_map(val))
        elif isinstance(val, int):
            buf.append(0x02)
            buf.extend(kbytes)
            buf.extend(struct.pack("<I", val & 0xFFFFFFFF))
        else:
            buf.append(0x01)
            buf.extend(kbytes)
            buf.extend(str(val).encode("utf-8") + b"\x00")
    buf.append(0x08)
    return bytes(buf)


def dump_shortcuts_vdf(entries: list[dict[str, Any]]) -> bytes:
    shortcuts_map = {str(i): entry for i, entry in enumerate(entries)}
    return _encode_map({"shortcuts": shortcuts_map})


def find_steam_userdata_configs(home: Path | None = None) -> list[Path]:
    """Returns existing Steam userdata/<id>/config directories."""
    base_home = home or Path.home()
    roots = [
        base_home / ".local/share/Steam/userdata",
        base_home / ".steam/root/userdata",
        base_home / ".steam/steam/userdata",
        base_home / ".var/app/com.valvesoftware.Steam/.local/share/Steam/userdata",
        base_home / "snap/steam/common/.local/share/Steam/userdata",
    ]
    seen: set[Path] = set()
    configs: list[Path] = []
    for root in roots:
        if not root.is_dir():
            continue
        for child in sorted(root.iterdir()):
            if not child.is_dir() or not child.name.isdigit() or child.name == "0":
                continue
            cfg_dir = child / "config"
            resolved = cfg_dir.resolve()
            if resolved in seen:
                continue
            if cfg_dir.is_dir():
                seen.add(resolved)
                configs.append(cfg_dir)
    return configs


def discover_game_metadata(game_exe: Path) -> tuple[str, dict[str, Path]]:
    """Reads display name and artwork paths from the selected game's directory."""
    game_dir = game_exe.expanduser().resolve().parent
    name = ""
    for manifest in ("MicrosoftGame.Config", "appxmanifest.xml"):
        mpath = game_dir / manifest
        if not mpath.is_file():
            continue
        try:
            tree = ET.parse(mpath)
            for elem in tree.iter():
                tag = elem.tag.split("}")[-1]
                if tag == "ShellVisuals":
                    disp = (elem.attrib.get("DefaultDisplayName") or "").strip()
                    if disp and not disp.lower().startswith("ms-resource:"):
                        name = disp
                        break
                elif tag == "DisplayName" and elem.text:
                    disp = elem.text.strip()
                    if disp and not disp.lower().startswith("ms-resource:"):
                        name = disp
                        break
        except Exception:
            pass
        if name:
            break
    if not name:
        name = game_dir.name or game_exe.stem

    def first_existing(*candidates: str) -> Path | None:
        for rel in candidates:
            p = game_dir / rel
            if p.is_file():
                return p
        return None

    assets: dict[str, Path] = {}
    icon = first_existing("xbs_logo_150.png", "xbs_logo_480.png", "xbs_logo_44.png", "xbs_logo_store.png")
    if icon:
        assets["icon"] = icon
    cover = first_existing("xbs_logo_store.png", "xbs_logo_480.png", "xbs_splash.png")
    if cover:
        assets["cover"] = cover
    hero = first_existing("xbs_splash.png", "xbs_logo_480.png")
    if hero:
        assets["hero"] = hero
    logo = first_existing("xbs_logo_480.png", "xbs_logo_150.png", "xbs_logo_store.png")
    if logo:
        assets["logo"] = logo
    return name, assets


def add_to_steam(
    game_exe: Path,
    launcher_exe: Path,
    start_dir: Path,
    launch_options: str = "",
    home: Path | None = None,
) -> tuple[int, str, list[Path]]:
    """Adds or updates a non-Steam shortcut + grid artwork for all Steam users.

    Returns (appid, app_name, updated_config_dirs).
    """
    configs = find_steam_userdata_configs(home)
    if not configs:
        raise FileNotFoundError("No Steam userdata directory found. Launch Steam at least once first.")

    app_name, assets = discover_game_metadata(game_exe)
    exe_str = f'"{launcher_exe}"'
    start_str = f'"{start_dir}"'
    appid = compute_shortcut_appid(exe_str, app_name)

    updated: list[Path] = []
    for cfg_dir in configs:
        vdf_path = cfg_dir / "shortcuts.vdf"
        grid_dir = cfg_dir / "grid"
        grid_dir.mkdir(parents=True, exist_ok=True)

        # Copy artwork into Steam's grid directory
        icon_dest = ""
        if "icon" in assets:
            dst = grid_dir / f"{appid}_icon.png"
            shutil.copy2(assets["icon"], dst)
            icon_dest = str(dst)
        if "cover" in assets:
            shutil.copy2(assets["cover"], grid_dir / f"{appid}p.png")
        if "hero" in assets:
            shutil.copy2(assets["hero"], grid_dir / f"{appid}_hero.png")
            shutil.copy2(assets["hero"], grid_dir / f"{appid}.png")
        if "logo" in assets:
            shutil.copy2(assets["logo"], grid_dir / f"{appid}_logo.png")

        entries: list[dict[str, Any]] = []
        if vdf_path.is_file():
            raw = vdf_path.read_bytes()
            if raw:
                shutil.copy2(vdf_path, cfg_dir / "shortcuts.vdf.bak")
                entries = parse_shortcuts_vdf(raw)

        new_entry: dict[str, Any] = {
            "appid": appid,
            "AppName": app_name,
            "Exe": exe_str,
            "StartDir": start_str,
            "icon": icon_dest,
            "ShortcutPath": "",
            "LaunchOptions": launch_options,
            "IsHidden": 0,
            "AllowDesktopConfig": 1,
            "AllowOverlay": 1,
            "OpenVR": 0,
            "Devkit": 0,
            "DevkitGameID": "",
            "DevkitOverrideAppID": 0,
            "LastPlayTime": 0,
            "FlatpakAppID": "",
            "tags": {},
        }

        replaced = False
        for i, existing in enumerate(entries):
            if existing.get("AppName") == app_name and existing.get("Exe") == exe_str:
                entries[i] = new_entry
                replaced = True
                break
        if not replaced:
            entries.append(new_entry)

        vdf_path.write_bytes(dump_shortcuts_vdf(entries))
        updated.append(cfg_dir)

    return appid, app_name, updated


def is_in_steam(
    game_exe: Path,
    launcher_exe: Path,
    home: Path | None = None,
) -> bool:
    """Returns True if a shortcut for this game/launcher already exists in Steam."""
    configs = find_steam_userdata_configs(home)
    if not configs:
        return False
    app_name, _ = discover_game_metadata(game_exe)
    exe_str = f'"{launcher_exe}"'
    for cfg_dir in configs:
        vdf_path = cfg_dir / "shortcuts.vdf"
        if not vdf_path.is_file():
            continue
        try:
            entries = parse_shortcuts_vdf(vdf_path.read_bytes())
        except Exception:
            continue
        for e in entries:
            if e.get("AppName") == app_name and e.get("Exe") == exe_str:
                return True
    return False


def remove_from_steam(
    game_exe: Path,
    launcher_exe: Path,
    home: Path | None = None,
) -> tuple[str, list[Path]]:
    """Removes the non-Steam shortcut and its copied grid artwork from Steam."""
    configs = find_steam_userdata_configs(home)
    if not configs:
        return "", []
    app_name, _ = discover_game_metadata(game_exe)
    exe_str = f'"{launcher_exe}"'
    appid = compute_shortcut_appid(exe_str, app_name)
    updated: list[Path] = []
    for cfg_dir in configs:
        vdf_path = cfg_dir / "shortcuts.vdf"
        if not vdf_path.is_file():
            continue
        raw = vdf_path.read_bytes()
        if not raw:
            continue
        entries = parse_shortcuts_vdf(raw)
        kept = [e for e in entries if not (e.get("AppName") == app_name and e.get("Exe") == exe_str)]
        if len(kept) != len(entries):
            shutil.copy2(vdf_path, cfg_dir / "shortcuts.vdf.bak")
            vdf_path.write_bytes(dump_shortcuts_vdf(kept))
            grid_dir = cfg_dir / "grid"
            for fname in (f"{appid}_icon.png", f"{appid}p.png", f"{appid}_hero.png", f"{appid}.png", f"{appid}_logo.png"):
                p = grid_dir / fname
                if p.is_file():
                    p.unlink(missing_ok=True)
            updated.append(cfg_dir)
    return app_name, updated
