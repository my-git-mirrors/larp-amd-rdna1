#!/usr/bin/env python3
"""GUI launcher for larp-xmem on Linux (AMD RDNA / Proton).

Uses the Vice-xmem dark neon UI framework (two-layer cursor-following parallax
key-art backdrop, top nav bar, frosted Rows cards, gradient PLAY button),
cleanly tailored to larp-xmem (`~/.config/larp/linux.env` shared with
`./linux/run.sh`). Proven performance optimizations (physical-core spread on
symmetric CPUs, async compute, surgical native recompilation, RADV transfer
queue) are enabled automatically by default.

Supports `--selftest` for headless CI validation.
"""
from __future__ import annotations

import codecs
import json
import math
import os
import re
import shutil
import signal
import shlex
import sys
import time
import zipfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
LAUNCH_ROOT = Path(os.environ.get("LARP_LAUNCH_ROOT", str(HERE.parent.parent))).resolve()
CONFIG_PATH = Path(
    os.environ.get("LARP_ENV_FILE", str(Path.home() / ".config/larp/linux.env"))
).expanduser()
PLAYTIME_PATH = CONFIG_PATH.parent / "playtime.json"

RESOLUTIONS = ["3440x1440", "2560x1080", "2560x1440", "1920x1080", "3840x2160", "5120x1440", "1664x936"]
UPSCALERS = ["fsr", "dlss", "none"]
SCALES = ["quality", "balanced", "performance", "native"]
FG_MODES = ["2x", "3x", "4x", "off"]
FG_GENERATORS = [
    ("Auto", "auto"),
    ("FSR", "fsr"),
    ("XeFG", "xefg"),
    ("DLSS", "dlss"),
]
FRAME_CAPS = [
    ("Uncapped", ""),
    ("30 fps", "30"),
    ("40 fps", "40"),
    ("45 fps", "45"),
    ("60 fps", "60"),
    ("72 fps", "72"),
    ("90 fps", "90"),
    ("120 fps", "120"),
    ("144 fps", "144"),
    ("165 fps", "165"),
    ("240 fps", "240"),
]
TEX_DETAILS = ["full", "1 level down", "2 levels down"]
STREAM_BUDGETS = ["auto", "4096", "6144", "8192", "10240"]
# Xbox Store durable add-ons the title asks larp's offline store about; a
# checked one is reported as owned through LARP_OWNED_DURABLES.
DLC_ADDONS = [
    ("Ultimate Edition Upgrade", "9PN4LLBR8RCH"),
    ("Vice City Pack", "9PLVSSH8849X"),
]


def parse_owned_durables(raw: str) -> list[str]:
    """Mirror of larp's xstore parser: comma/space-separated alphanumeric IDs."""
    s = raw.strip()
    if s.lower() in ("", "none", "off", "false", "0"):
        return []
    out: list[str] = []
    for tok in s.replace(",", " ").split():
        tok = tok.upper()
        if tok.isascii() and tok.isalnum() and tok not in out:
            out.append(tok)
    return out


PROMPT_STYLES = [
    ("Auto-detect", "auto"),
    ("Keyboard & Mouse", "keys"),
    ("PlayStation", "playstation"),
    ("Xbox", "xbox"),
]
FSR_FG_VERSIONS = [
    ("Auto (Newest)", ""),
    ("FSR 4.0", "4.0"),
    ("FSR 3.1", "3.1"),
    ("FSR 3.1.6", "3.1.6"),
]
DISPLAY_MODES = [
    ("Borderless", "borderless"),
    ("Fullscreen", "fullscreen"),
    ("Windowed", "windowed"),
]
HDR_MODES = [
    ("Auto", "auto"),
    ("On (HDR10)", "on"),
    ("Off (SDR)", "off"),
]
CONSOLE_PROFILES = [
    ("Xbox Series X", "series-x"),
    ("Xbox Series S", "series-s"),
]
MIP_BIAS_MODES = [
    ("Soft (Recommended)", "auto-soft"),
    ("Sharp", "auto"),
    ("Off", "off"),
]
SHARPENING_MODES = [
    ("Off", "off"),
    ("0.1", "0.1"),
    ("0.2", "0.2"),
    ("0.3", "0.3"),
    ("0.4 (Recommended)", "0.4"),
    ("0.5", "0.5"),
    ("0.6", "0.6"),
    ("0.7", "0.7"),
    ("0.8", "0.8"),
    ("0.9", "0.9"),
    ("1.0", "1"),
]
ULTRAWIDE_HUD_MODES = [
    ("On (Recommended)", "1"),
    ("Off (16:9 Box)", "0"),
]
HUD_PLACEMENTS = [
    ("Centered", "centered"),
    ("Screen Edges", "screen edges"),
]
HUD_SCALES = ["50%", "75%", "100%", "125%", "150%"]

QUALITY_CHOICES = [
    ("Low", "low"),
    ("Medium", "medium"),
    ("Console Default", "default"),
    ("High", "high"),
    ("Ultra", "ultra"),
]
RT_SWITCH_CHOICES = [
    ("Off", "off"),
    ("Console Default", "default"),
    ("On", "on"),
]
TITLE_RT_KEYS: list[tuple[str, str, str, list[tuple[str, str]]]] = [
    ("rt_directional_shadows", "RT Sun Shadows", "Ray-traced sun shadow quality.", QUALITY_CHOICES),
    ("rt_local_shadows", "RT Local Shadows", "Ray-traced local light shadow quality.", QUALITY_CHOICES),
    ("rt_dynamic_shadows", "RT Moving Shadows", "Ray-traced shadows for moving vehicles & characters.", RT_SWITCH_CHOICES),
    ("rt_lod_light_shadows", "RT Distant Lights", "Ray-traced shadows from distant lights.", RT_SWITCH_CHOICES),
    ("bvh_quality", "RT Structure Quality (BVH)", "Ray-tracing BVH detail (lowering saves GPU & RT build time).", QUALITY_CHOICES),
    ("reflection_quality", "Reflections", "Reflection quality.", QUALITY_CHOICES),
    ("volumetrics_quality", "Volumetrics / Fog", "Volumetric fog and light-shaft quality.", QUALITY_CHOICES),
    ("local_shadow_quality", "Local Shadows", "Rasterized local light shadow quality.", QUALITY_CHOICES),
]
FOV_CHOICES: list[tuple[str, str]] = [
    ("Console Default", "default"),
    ("80°", "80"),
    ("85°", "85"),
    ("90°", "90"),
    ("95°", "95"),
    ("100°", "100"),
    ("105°", "105"),
    ("110°", "110"),
    ("115°", "115"),
    ("120°", "120"),
]
TITLE_POSTFX_KEYS: list[tuple[str, str, str, list[tuple[str, str]]]] = [
    ("vignette", "Vignette", "Darkened corners and edges of the picture (Off removes vignette).", RT_SWITCH_CHOICES),
    ("motion_blur", "Motion Blur", "Camera and object motion blur.", RT_SWITCH_CHOICES),
    ("film_grain", "Film Grain", "Experimental: film-grain noise overlay.", RT_SWITCH_CHOICES),
    ("lens_flares", "Lens Flares", "Experimental: bright light and sun lens flares.", RT_SWITCH_CHOICES),
]
TITLE_FOV_KEYS: list[tuple[str, str, str, list[tuple[str, str]]]] = [
    ("fov_third_on_foot", "FOV: 3rd Person (On Foot)", "Horizontal FOV at 16:9 behind character on foot.", FOV_CHOICES),
    ("fov_third_vehicle", "FOV: 3rd Person (Vehicle)", "Horizontal FOV at 16:9 behind vehicle.", FOV_CHOICES),
    ("fov_first_on_foot", "FOV: 1st Person (On Foot)", "Horizontal FOV at 16:9 in first-person on foot.", FOV_CHOICES),
    ("fov_first_vehicle", "FOV: 1st Person (Vehicle)", "Horizontal FOV at 16:9 in first-person in vehicle.", FOV_CHOICES),
]
TITLE_PICTURE_KEY_SET: set[str] = {k for k, _, _, _ in TITLE_POSTFX_KEYS + TITLE_FOV_KEYS}
ALL_TITLE_SETTINGS_KEYS: list[tuple[str, str, str, list[tuple[str, str]]]] = (
    TITLE_RT_KEYS + TITLE_POSTFX_KEYS + TITLE_FOV_KEYS
)
GRAPHICS_PRESETS: list[tuple[str, str, dict[str, str]]] = [
    (
        "High FPS (Light RT)",
        "high_fps",
        {
            "rt_directional_shadows": "low",
            "rt_local_shadows": "low",
            "rt_dynamic_shadows": "off",
            "rt_lod_light_shadows": "off",
            "bvh_quality": "low",
            "reflection_quality": "low",
            "volumetrics_quality": "low",
            "local_shadow_quality": "low",
        },
    ),
    (
        "Balanced (+FPS)",
        "balanced",
        {
            "rt_directional_shadows": "medium",
            "rt_local_shadows": "low",
            "rt_dynamic_shadows": "off",
            "rt_lod_light_shadows": "off",
            "bvh_quality": "medium",
            "reflection_quality": "medium",
            "volumetrics_quality": "low",
            "local_shadow_quality": "medium",
        },
    ),
    (
        "Console Default",
        "default",
        {k: "default" for k, _, _, _ in TITLE_RT_KEYS},
    ),
]


def title_settings_ini_path(larp_home: str) -> Path:
    return Path(larp_home).expanduser() / "data" / "7952987A" / "settings.ini"


def read_title_settings(larp_home: str) -> dict[str, str]:
    out = {k: "default" for k, _, _, _ in ALL_TITLE_SETTINGS_KEYS}
    path = title_settings_ini_path(larp_home)
    if not path.is_file():
        return out
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        s = line.strip()
        if not s or s.startswith(";") or s.startswith("#") or s.startswith("[") or "=" not in s:
            continue
        key, val = s.split("=", 1)
        key = key.strip()
        if key in out:
            out[key] = val.strip().lower() or "default"
    return out


def write_title_settings(larp_home: str, values: dict[str, str]) -> None:
    path = title_settings_ini_path(larp_home)
    if not path.is_file():
        if all(v == "default" for v in values.values()):
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        lines: list[str] = []
        pic_missing = [k for k, _, _, _ in (TITLE_POSTFX_KEYS + TITLE_FOV_KEYS) if values.get(k, "default") != "default"]
        if pic_missing:
            lines.append("[picture]")
            for k in pic_missing:
                lines.append(f"{k} = {values[k]}")
        rt_missing = [k for k, _, _, _ in TITLE_RT_KEYS if values.get(k, "default") != "default"]
        if rt_missing:
            if lines:
                lines.append("")
            lines.append("[untested]")
            for k in rt_missing:
                lines.append(f"{k} = {values[k]}")
        path.write_text("\r\n".join(lines) + "\r\n", encoding="utf-8")
        return
    raw = path.read_text(encoding="utf-8", errors="replace")
    eol = "\r\n" if "\r\n" in raw else "\n"
    lines = raw.splitlines()
    seen: set[str] = set()
    out_lines: list[str] = []
    for line in lines:
        s = line.strip()
        if s and not s.startswith(";") and not s.startswith("#") and not s.startswith("[") and "=" in s:
            key = s.split("=", 1)[0].strip()
            if key in values:
                out_lines.append(f"{key} = {values[key]}")
                seen.add(key)
                continue
        out_lines.append(line)
    missing_pic = [k for k in values if k not in seen and values[k] != "default" and k in TITLE_PICTURE_KEY_SET]
    missing_rt = [k for k in values if k not in seen and values[k] != "default" and k not in TITLE_PICTURE_KEY_SET]
    if missing_pic:
        if not any(l.strip().lower() == "[picture]" for l in out_lines):
            out_lines.append("")
            out_lines.append("[picture]")
            for k in missing_pic:
                out_lines.append(f"{k} = {values[k]}")
        else:
            idx = next(i for i, l in enumerate(out_lines) if l.strip().lower() == "[picture]") + 1
            for k in reversed(missing_pic):
                out_lines.insert(idx, f"{k} = {values[k]}")
    if missing_rt:
        if not any(l.strip().lower() == "[untested]" for l in out_lines):
            out_lines.append("")
            out_lines.append("[untested]")
            for k in missing_rt:
                out_lines.append(f"{k} = {values[k]}")
        else:
            idx = next(i for i, l in enumerate(out_lines) if l.strip().lower() == "[untested]") + 1
            for k in reversed(missing_rt):
                out_lines.insert(idx, f"{k} = {values[k]}")
    path.write_text(eol.join(out_lines) + eol, encoding="utf-8")


def match_graphics_preset(values: dict[str, str]) -> str:
    for _, pid, preset_vals in GRAPHICS_PRESETS:
        if all(values.get(k, "default") == v for k, v in preset_vals.items()):
            return pid
    return "custom"

ACCENT = "#ff5c8a"
ACCENT2 = "#ffa14d"

STYLE = """
* { font-family: "Inter", "Noto Sans", sans-serif; font-size: 10pt; color: #eef0f3; }
QDialog, QMessageBox { background-color: #17151e; color: #eef0f3; }
QDialog QLabel, QMessageBox QLabel { background: transparent; color: #eef0f3; }
QDialog QPushButton, QMessageBox QPushButton { background: #302835; color: #f5eef4; border: 1px solid #665465;
    border-radius: 4px; padding: 7px 18px; min-width: 60px; }
QDialog QPushButton:hover, QMessageBox QPushButton:hover { background: #493246; border-color: #ff68b2; }
QProgressBar { background: #302835; border: 1px solid #665465; border-radius: 4px; max-height: 10px; min-height: 10px; }
QProgressBar::chunk { background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 #ff5c8a, stop:1 #ffa14d); border-radius: 3px; }
QSlider::groove:horizontal { background: #302835; border: 1px solid #665465; height: 8px; border-radius: 4px; }
QSlider::sub-page:horizontal { background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 #ff5c8a, stop:1 #ffa14d); border-radius: 3px; }
QSlider::handle:horizontal { background: #f5eef4; border: 2px solid #ff5c8a; width: 18px; height: 18px; margin: -7px 0; border-radius: 9px; }
QSlider::handle:horizontal:hover { background: #ffffff; border-color: #ffa14d; }
QLabel#sliderBadge { color: #ffbcd2; font-size: 11pt; font-weight: 600; min-width: 105px; }
QLabel#wordmark { font-size: 20pt; font-weight: 800; font-style: italic; letter-spacing: 2px; color: #ff68b2; }
QLabel#wordmarksub { font-size: 8pt; font-weight: 600; letter-spacing: 3px; color: rgba(212,218,241,0.58); }
QPushButton#nav { background: transparent; border: none; border-bottom: 2px solid transparent; padding: 8px 2px;
    margin: 0 12px; color: rgba(255,255,255,0.66); font-size: 10pt; font-weight: 600; letter-spacing: 1px; }
QPushButton#nav:hover { color: #ffffff; }
QPushButton#nav:checked { color: #ffffff; border-bottom: 2px solid """ + ACCENT + """; }
QLabel#herotitle { font-size: 30pt; font-weight: 800; color: #ffffff; }
QLabel#herosub { font-size: 11pt; color: rgba(255,255,255,0.78); }
QLabel#pagetitle { font-size: 20pt; font-weight: 700; color: #ffffff; }
QLabel#pagesub { color: rgba(255,255,255,0.65); }
QLabel#group { font-size: 9.5pt; font-weight: 700; color: rgba(255,255,255,0.55); letter-spacing: 2px; }
QLabel#rowtitle { font-size: 11.5pt; color: #f1f2f4; font-weight: 500; }
QLabel#rowdesc { font-size: 10pt; color: rgba(255,255,255,0.55); }
QFrame#rows { background: rgba(14,15,20,0.82); border: 1px solid rgba(255,255,255,0.08); border-radius: 6px; }
QFrame#divider { background: rgba(255,255,255,0.07); max-height: 1px; min-height: 1px; border: none; }
QComboBox, QLineEdit { background: rgba(255,255,255,0.06); border: 1px solid rgba(255,255,255,0.14); border-radius: 4px;
    padding: 8px 28px 8px 10px; min-height: 24px; min-width: 180px; font-size: 11pt; }
QComboBox:hover, QLineEdit:hover { border-color: rgba(255,255,255,0.32); }
QComboBox:focus, QLineEdit:focus { border-color: """ + ACCENT + """; }
QComboBox::drop-down { subcontrol-origin: padding; subcontrol-position: top right; width: 26px; border: none;
    border-left: 1px solid rgba(255,255,255,0.10); }
QComboBox::down-arrow { image: none; width: 0; height: 0; }
QComboBox QAbstractItemView { background: #17181e; border: 1px solid #2c2e37; selection-background-color: #3a2230;
    outline: none; padding: 4px; }
QPushButton#ghost { background: rgba(10,10,14,0.55); border: 1px solid rgba(255,255,255,0.22); border-radius: 4px;
    padding: 9px 20px; color: #eef0f3; font-weight: 600; }
QPushButton#ghost:hover { border-color: rgba(255,255,255,0.55); background: rgba(255,255,255,0.07); }
QPushButton#ghost:disabled { color: rgba(255,255,255,0.3); border-color: rgba(255,255,255,0.1); }
QPushButton#play { background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 """ + ACCENT + """, stop:1 """ + ACCENT2 + """);
    color: #1a0a10; border: none; border-radius: 4px; font-size: 15pt; font-weight: 800; letter-spacing: 4px; padding: 14px 64px; }
QPushButton#play:hover { background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 #ff7aa0, stop:1 #ffb56e); }
QPushButton#play:disabled { background: rgba(255,255,255,0.12); color: rgba(255,255,255,0.4); }
QLabel#status { color: rgba(255,255,255,0.72); }
QLabel#playtime { font-size: 12pt; font-weight: 600; color: rgba(255,255,255,0.85); }
QLabel#chip { background: rgba(14,15,20,0.75); border: 1px solid rgba(255,255,255,0.16); border-radius: 4px;
    padding: 5px 12px; color: #f1f2f4; font-size: 9pt; font-weight: 600; }
QPlainTextEdit { background: rgba(8,8,11,0.88); border: 1px solid rgba(255,255,255,0.08); border-radius: 6px;
    font-family: "JetBrains Mono", "Noto Sans Mono", monospace; font-size: 9pt; color: #c8ccd2; padding: 8px; }
QScrollArea, QScrollArea > QWidget > QWidget { border: none; background: transparent; }
QScrollBar:vertical { background: transparent; width: 8px; }
QScrollBar::handle:vertical { background: rgba(255,255,255,0.2); border-radius: 4px; min-height: 30px; }
QScrollBar::add-line, QScrollBar::sub-line { height: 0; }
QCheckBox { spacing: 8px; color: #eef0f3; font-weight: 600; }
QCheckBox::indicator { width: 22px; height: 22px; border-radius: 4px; border: 1px solid rgba(255,255,255,0.28); background: rgba(255,255,255,0.06); }
QCheckBox::indicator:hover { border-color: """ + ACCENT + """; }
QCheckBox::indicator:checked { background: qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 """ + ACCENT + """, stop:1 """ + ACCENT2 + """); border-color: """ + ACCENT + """; }
QStackedWidget, QWidget#page { background: transparent; }
/* Compact, square panels and restrained pink accents from the launcher design. */
QLabel#wordmark { font-size: 13pt; font-style: normal; letter-spacing: 3px; color: #ececf0; }
QLabel#wordmarksub, QLabel#rowdesc { color: #86868f; }
QLabel#group { color: #ff5c8a; }
QFrame#rows { background: rgba(19,19,23,0.86); border-radius: 0; }
QComboBox, QLineEdit { background: #0b0b0e; border: 1px solid #24242b; border-radius: 0; }
QPushButton#ghost, QLabel#chip, QPlainTextEdit { border-radius: 0; }
QCheckBox::indicator { border-radius: 0; }
QCheckBox::indicator:checked { background: #ff5c8a; border-color: #ff5c8a; }
QCheckBox::indicator:indeterminate { background: #86868f; border-color: #86868f; }
QFrame#updatesHero { background: qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 #2a1924, stop:1 #15151c); border: 1px solid #54303f; border-radius: 8px; }
QLabel#updatesEyebrow { color: #ff87aa; font-size: 9pt; font-weight: 700; letter-spacing: 2px; }
QLabel#updatesTitle { color: #74d9a0; font-size: 20pt; font-weight: 700; }
QLabel#updatesDescription, QLabel#updatesMode { color: #b7aeb9; font-size: 10pt; }
QLabel#updatesVersion { color: #ffffff; font-size: 15pt; font-weight: 700; }
QLabel#updatesSection { color: #f1f2f4; font-size: 14pt; font-weight: 700; }
QLabel#updatesStatus { color: #a9a6b0; font-size: 10pt; }
QFrame#releaseCard { background: #17171e; border: 1px solid #30303a; border-radius: 8px; }
QFrame#releaseCard:hover { border-color: #59404c; }
QLabel#releaseTitle { color: #f7f4f6; font-size: 12pt; font-weight: 700; }
QLabel#releaseBadge { color: #ff9ab6; font-size: 9pt; font-weight: 700; letter-spacing: 1px; }
QLabel#releaseNotes { color: #c6c3cc; background: #101015; border: 1px solid #292831; border-radius: 5px; padding: 14px; }
QPushButton#releaseToggle { background: #25232c; border: 1px solid #38343e; border-radius: 5px; }
QPushButton#releaseToggle:hover { background: #382832; border-color: #ff5c8a; }
QPushButton#releaseAction { background: #3b2531; border: 1px solid #a34b6b; border-radius: 5px; padding: 9px 16px; color: #ffdce7; font-weight: 700; }
QPushButton#releaseAction:hover { background: #593044; border-color: #ff87aa; }
QPushButton#releaseAction:disabled { background: #222129; border-color: #34323b; color: #85818b; }
QToolTip { color: #ececf0; background-color: #24242b; border: 1px solid #686875; padding: 5px; }
QMenu { color: #ececf0; background-color: #24242b; border: 1px solid #686875; padding: 4px; }
QMenu::item { color: #ececf0; background-color: transparent; padding: 6px 24px; }
QMenu::item:selected { color: #0b0b0e; background-color: #ff5c8a; }
QMenu::item:disabled { color: #86868f; }
"""


def key_art_paths(game_exe: str) -> list[Path]:
    if not game_exe:
        return []
    game_dir = Path(game_exe).expanduser().parent
    return [game_dir / "xbs_splash.png", game_dir / "xbs_logo_480.png"]


def detect_gpu_arch() -> str:
    """Detects primary GPU architecture from Linux DRM sysfs ('rdna4', 'rdna3', 'rdna2', 'amd', 'nvidia', 'intel', 'unknown')."""
    best = "unknown"
    rank = {"rdna4": 6, "rdna3": 5, "rdna2": 4, "amd": 3, "nvidia": 2, "intel": 1, "unknown": 0}
    try:
        for dev in sorted(Path("/sys/class/drm").glob("card*/device")):
            v_file = dev / "vendor"
            d_file = dev / "device"
            if not v_file.is_file() or not d_file.is_file():
                continue
            vendor = v_file.read_text(encoding="utf-8", errors="ignore").strip().lower()
            did_str = d_file.read_text(encoding="utf-8", errors="ignore").strip().lower()
            try:
                did = int(did_str, 16)
            except ValueError:
                continue
            arch = "unknown"
            if vendor == "0x1002":
                if 0x7550 <= did <= 0x759F:
                    arch = "rdna4"
                elif (0x7440 <= did <= 0x74AF) or did in (0x15BF, 0x15C8, 0x150E, 0x1900):
                    arch = "rdna3"
                elif (0x73A0 <= did <= 0x73FF) or did in (0x164D, 0x1681, 0x163F, 0x1435):
                    arch = "rdna2"
                else:
                    arch = "amd"
            elif vendor == "0x10de":
                arch = "nvidia"
            elif vendor == "0x8086":
                arch = "intel"
            if rank[arch] > rank[best]:
                best = arch
    except OSError:
        pass
    return best


# AMD cards d4r runs NVIDIA's DLSS on: RDNA4 / RDNA3 on its kernels, RDNA2
# (RX 6000) on its Vulkan engine without matrix units (experimental).
D4R_ARCHES = ("rdna4", "rdna3", "rdna2")
# The ones d4r's DLSS frame generation runs on (its installer sets it up
# only there).
D4R_FG_ARCHES = ("rdna4", "rdna3")


def auto_frame_generator(arch: str, upscaler: str) -> str:
    """The frame generator 'Auto' takes: DLSS under DLSS, and under D4R where d4r has DLSS-G; else FSR."""
    if upscaler == "dlss" or (upscaler == "d4r" and arch in D4R_FG_ARCHES):
        return "dlss"
    return "fsr"


def default_dlss_preset(arch: str) -> str:
    """The DLSS preset a new setup starts with: M (DLSS 4.5), K (DLSS 4) on RX 6000, where d4r runs M only in Performance."""
    return "K" if arch == "rdna2" else "M"

# NVIDIA's DLSS presets the launcher offers (LARP_DLSS_PRESET), with the
# DLSS generation each is and the quality mode NVIDIA picks it for.
DLSS_PRESETS = [
    ("Auto (NVIDIA's pick for the quality mode)", "auto"),
    ("K: DLSS 4 (Native / Quality / Balanced)", "K"),
    ("M: DLSS 4.5 (Performance)", "M"),
    ("L: DLSS 4.5 (Ultra Performance, 4K)", "L"),
    ("E: DLSS 3 CNN (lightest, for RX 6000)", "E"),
]
DLSS_PRESET_ABOUT = {
    "K": "DLSS 4, the first transformer model. NVIDIA's pick for Native, Quality and Balanced. Faster than M and L.",
    "M": "DLSS 4.5, the second-generation transformer model. NVIDIA's pick for Performance: sharper in motion, costs more.",
    "L": "DLSS 4.5, tuned for the lowest render sizes. NVIDIA's pick for Ultra Performance and 4K output; costs the most.",
    "E": "DLSS 3, the older CNN model. Softer than K, but the lightest: d4r's pick for RX 6000.",
}


def auto_dlss_preset(scale: str) -> str:
    """The preset larp's Auto takes for an upscaler quality mode (NVIDIA's pick, as larp_gpu::dlss::auto_preset)."""
    s = scale.strip().lower()
    if s == "ultra performance":
        return "L"
    if s == "performance":
        return "M"
    return "K"


def dlss_preset_generation(preset: str) -> str:
    return {"K": "DLSS 4", "M": "DLSS 4.5", "L": "DLSS 4.5", "E": "DLSS 3"}.get(preset.upper(), "")


def d4r_support(arch: str) -> list[tuple[str, str, str]]:
    """What runs on this GPU: (feature, verdict, how), verdict 'yes', 'slower' or 'no'."""
    if arch == "nvidia":
        return [
            ("K: DLSS 4", "yes", "NVIDIA DLSS, on the card's Tensor cores."),
            ("M: DLSS 4.5", "yes", "NVIDIA DLSS, on the card's Tensor cores (FP8 on RTX 40/50)."),
            ("L: DLSS 4.5", "yes", "NVIDIA DLSS, on the card's Tensor cores (FP8 on RTX 40/50)."),
            ("E: DLSS 3", "yes", "NVIDIA DLSS, on the card's Tensor cores."),
            ("DLSS frame generation", "yes", "NVIDIA DLSS-G (RTX 40/50)."),
        ]
    if arch == "rdna4":
        return [
            ("K: DLSS 4", "yes", "D4R: d4r's native RDNA4 kernels (WMMA)."),
            ("M: DLSS 4.5", "yes", "D4R: native FP8 WMMA on RDNA4."),
            ("L: DLSS 4.5", "yes", "D4R: native FP8 WMMA on RDNA4."),
            ("E: DLSS 3", "yes", "D4R: d4r's Vulkan engine."),
            ("DLSS frame generation", "yes", "D4R: NVIDIA DLSS-G, full model."),
        ]
    if arch == "rdna3":
        return [
            ("K: DLSS 4", "yes", "D4R: d4r's native RDNA3 kernels (WMMA)."),
            ("M: DLSS 4.5", "slower", "D4R: native kernels with FP8 emulated on 16-bit WMMA (RDNA3 has no FP8): works, costs more than on RX 9000."),
            ("L: DLSS 4.5", "slower", "D4R: FP8 emulated on 16-bit WMMA; the heaviest preset, best kept for 4K Ultra Performance."),
            ("E: DLSS 3", "yes", "D4R: d4r's Vulkan engine."),
            ("DLSS frame generation", "yes", "D4R: NVIDIA DLSS-G, Lite model."),
        ]
    if arch == "rdna2":
        return [
            ("K: DLSS 4", "slower", "D4R (experimental): d4r's Vulkan engine on v_dot2 (RX 6000 has no matrix units). Costs several ms per frame at 1440p/4K."),
            ("M: DLSS 4.5", "slower", "D4R (experimental): only in Performance mode, on v_dot2 and int8; in the other modes d4r runs K instead."),
            ("L: DLSS 4.5", "no", "d4r runs K instead on RX 6000 (L would take seconds per frame)."),
            ("E: DLSS 3", "yes", "D4R: d4r's Vulkan engine, the lightest preset on RX 6000 and d4r's pick there."),
            ("DLSS frame generation", "no", "d4r's DLSS-G needs RX 7000 or RX 9000: use FSR frame generation."),
        ]
    why = "D4R needs an AMD RX 6000 (RDNA2), RX 7000 (RDNA3) or RX 9000 (RDNA4) card."
    return [(f, "no", why) for f in ("K: DLSS 4", "M: DLSS 4.5", "L: DLSS 4.5", "E: DLSS 3", "DLSS frame generation")]


def d4r_dir(larp_home: str) -> Path:
    """Where linux/run.sh takes D4R's runtime from (LARP_LINUX_D4R_DIR, else <data>/d4r)."""
    named = os.environ.get("LARP_LINUX_D4R_DIR", "").strip()
    return Path(named).expanduser() if named else Path(larp_home).expanduser() / "d4r"


D4R_CORE_FILES = ("d4r/nvngx.dll", "d3d12.dll", "d3d12core.dll", "d4r/d4r.ini", "d4r/nvngx_dlss.dll")


def d4r_needs_setup(root: Path) -> bool:
    """True when the D4R runtime in root is missing or lacks a file the game needs (setup --d4r makes it)."""
    return any(not (root / f).exists() for f in D4R_CORE_FILES)


def d4r_install_state(root: Path, arch: str = "rdna4") -> list[str]:
    """Problems with the D4R runtime in root (empty: installed and complete)."""
    if not (root / "d4r" / "nvngx.dll").is_file():
        return ["Not installed yet: the launcher installs it when you press Play with D4R chosen (or Settings > Setup)."]
    missing = [f for f in D4R_CORE_FILES if not (root / f).exists()]
    problems = [f"Incomplete (missing {', '.join(missing)}): Play or Setup installs it again."] if missing else []
    if arch in D4R_FG_ARCHES and not (root / "d4r" / "fg" / "dlssg" / "nvngx_dlssg.dll").is_file():
        problems.append("DLSS frame generation was not set up by d4r's installer: run Setup again.")
    if arch == "rdna2" and not (root / "d4r" / "engine" / ".d4r-models").is_file():
        problems.append("d4r's engine models (what RX 6000 runs DLSS on) were not built: run Setup again.")
    return problems


def d4r_setup_status(line: str) -> str | None:
    """The launcher's status for a line of setup.sh --d4r: its "==> D4R" steps and download progress."""
    text = line.strip()
    step = re.match(r"==> D4R \[(\d)/(\d)\] (.*)", text)
    if step:
        detail = step.group(3).split(": ")[0].split(". ")[0].rstrip(".")
        if "several minutes" in step.group(3):
            detail += " (several minutes, once)"
        return f"Installing D4R, step {step.group(1)} of {step.group(2)}: {detail}…"
    got = re.match(r"downloaded (\d+) MB of about (\d+) MB", text)
    if got:
        return f"Installing D4R, step 1 of 4: downloading d4r, {got.group(1)} of {got.group(2)} MB…"
    if text.startswith("==> D4R ready"):
        return "D4R installed" + (", with a warning (see Live Output)" if "warning" in text else "") + "."
    if text.startswith("==> D4R failed"):
        return "D4R could not be installed: see Live Output."
    return None


def d4r_last_run(log_text: str) -> tuple[str, str] | None:
    """The preset d4r ran for the last DLSS feature in its log and how (as larp_gpu::dlss::d4r_ran)."""
    at = log_text.rfind("NVSDK_NGX_D3D12_CreateFeature(feature=1)")
    if at < 0:
        return None
    lines = log_text[at:].splitlines()
    m = re.search(r"preset=(\d+)", lines[0])
    ran = chr(ord("A") + int(m.group(1)) - 1) if m and 1 <= int(m.group(1)) <= 15 else None
    how = "NVIDIA's network on d4r's kernels"
    for line in lines[1:]:
        if "CreateFeature(feature=" in line and "CUDA_CreateFeature" not in line:
            break
        hit = re.search(r"runs preset ([A-Z])\b", line)
        if hit:
            ran, how = hit.group(1), "d4r's Vulkan engine"
            continue
        hit = re.search(r"the feature runs ([A-Z])\b", line)
        if hit:
            ran = hit.group(1)
    return (ran, how) if ran else None


def upscaler_options(arch: str) -> list[tuple[str, str]]:
    """Returns valid Upscaler choices for the detected GPU architecture."""
    if arch == "nvidia":
        return [("DLSS", "dlss"), ("FSR", "fsr"), ("Game Default", "off")]
    if arch == "rdna2":
        return [("FSR", "fsr"), ("D4R (DLSS on Radeon, experimental on RX 6000)", "d4r"), ("Game Default", "off")]
    if arch in D4R_ARCHES:
        return [("FSR", "fsr"), ("D4R (DLSS 4.5 on Radeon)", "d4r"), ("Game Default", "off")]
    return [("FSR", "fsr"), ("Game Default", "off")]


def fg_generator_options(arch: str) -> list[tuple[str, str]]:
    """Returns valid Frame Generator choices for the detected GPU architecture."""
    if arch == "nvidia":
        return [("Auto", "auto"), ("DLSS", "dlss"), ("FSR", "fsr"), ("XeFG", "xefg")]
    if arch in D4R_FG_ARCHES:
        return [("Auto", "auto"), ("FSR", "fsr"), ("XeFG", "xefg"), ("DLSS (D4R)", "dlss")]
    return [("Auto", "auto"), ("FSR", "fsr"), ("XeFG", "xefg")]


def fg_mode_options(arch: str, generator: str) -> list[str]:
    """Returns valid Frame Generation multipliers for the detected GPU and generator."""
    gen = generator.lower()
    if gen == "auto":
        gen = "dlss" if arch == "nvidia" else "fsr"
    if (arch in ("nvidia", *D4R_FG_ARCHES) and gen == "dlss") or gen == "xefg":
        return ["2x", "3x", "4x", "off"]
    return ["2x", "off"]


def low_latency_options(arch: str, generator: str, fg_on: bool = True) -> list[tuple[str, str]]:
    """Returns Low Latency choices with the best backend recommended for the active GPU & Frame Generator."""
    gen = generator.lower()
    if gen == "auto":
        gen = "dlss" if arch == "nvidia" else "fsr"
    is_amd = arch in ("rdna4", "rdna3", "rdna2", "amd")
    if fg_on and gen == "xefg":
        rec = "xell"
        rec_name = "Intel XeLL"
    elif arch == "nvidia":
        rec = "nvapi"
        rec_name = "NVIDIA Reflex"
    else:
        # Default & recommended on AMD and Intel (both FSR FG and XeFG).
        rec = "xell"
        rec_name = "Intel XeLL"

    opts: list[tuple[str, str]] = [(f"Auto ({rec_name} — Recommended)", "auto")]
    if is_amd:
        backends = [("Intel XeLL", "xell"), ("AMD Anti-Lag 2", "antilag2")]
    elif arch == "nvidia":
        backends = [("NVIDIA Reflex", "nvapi"), ("Intel XeLL", "xell")]
    else:
        backends = [("Intel XeLL", "xell")]
    for lbl, val in backends:
        opts.append((f"{lbl} (Recommended)" if val == rec else lbl, val))
    opts.append(("Off", "off"))
    return opts


def fsr4_model_options(arch: str) -> list[tuple[str, str]]:
    """Returns FSR version/model dropdown choices for the detected GPU architecture."""
    if arch == "rdna4":
        return [("FSR 4 (FP8)", "fp8"), ("FSR 4 (INT8)", "int8"), ("FSR 3.1", "off")]
    if arch in ("rdna3", "amd"):
        return [("FSR 3.1", "off"), ("FSR 4 (INT8)", "int8")]
    if arch == "rdna2":
        return [("FSR 3.1", "off")]
    return []


def is_ultrawide_resolution(res: str) -> bool:
    """Returns True when a WxH resolution string is wider than 16:9 (e.g. 3440x1440, 5120x1440)."""
    parts = res.lower().strip().split("x")
    if len(parts) != 2:
        return False
    try:
        w, h = int(parts[0]), int(parts[1])
    except ValueError:
        return False
    return w > 0 and h > 0 and w * 9 > h * 16


def is_recommended_proton(name: str) -> bool:
    return "ge-proton" in name.lower()


def detect_protons(current: str = "") -> list[tuple[str, str]]:
    """Auto-detects Steam Proton and compatibilitytools.d installations, preferring GE-Proton only."""
    home = Path.home()
    roots = [
        home / ".steam/root/compatibilitytools.d",
        home / ".local/share/Steam/compatibilitytools.d",
        home / ".var/app/com.valvesoftware.Steam/.local/share/Steam/compatibilitytools.d",
        home / "snap/steam/common/.local/share/Steam/compatibilitytools.d",
        Path("/usr/share/steam/compatibilitytools.d"),
        home / ".steam/root/steamapps/common",
        home / ".local/share/Steam/steamapps/common",
        home / ".var/app/com.valvesoftware.Steam/.local/share/Steam/steamapps/common",
        home / "snap/steam/common/.local/share/Steam/steamapps/common",
    ]
    seen: set[Path] = set()
    recommended: list[tuple[str, str]] = []
    others: list[tuple[str, str]] = []
    custom_entry: list[tuple[str, str]] = []
    if current:
        cp = Path(current).expanduser()
        if cp.is_dir():
            resolved = cp.resolve()
            seen.add(resolved)
            lbl = f"{cp.name} (Recommended)" if is_recommended_proton(cp.name) else f"{cp.name} (custom)"
            custom_entry.append((lbl, str(cp)))
    for root in roots:
        if not root.is_dir():
            continue
        try:
            entries = sorted(root.iterdir(), key=lambda p: p.name.lower(), reverse=True)
        except OSError:
            continue
        for entry in entries:
            if not entry.is_dir():
                continue
            if not (entry / "proton").is_file():
                continue
            resolved = entry.resolve()
            if resolved in seen:
                continue
            seen.add(resolved)
            if is_recommended_proton(entry.name):
                recommended.append((f"{entry.name} (Recommended)", str(entry)))
            else:
                others.append((entry.name, str(entry)))
    recommended.sort(key=lambda item: item[0].lower(), reverse=True)
    return [("Auto-detect (default)", "")] + custom_entry + recommended + others


def check_setup(larp_home: str) -> tuple[bool, list[str]]:
    """Checks whether the Proton prefix, native d3dcompiler_47, and FSR DLLs are in place."""
    home = Path(larp_home).expanduser()
    missing: list[str] = []
    sys32 = home / "pfx/pfx/drive_c/windows/system32"
    if not (home / "pfx").is_dir():
        missing.append("Proton prefix")
    dll = sys32 / "d3dcompiler_47.dll"
    if not dll.is_file() or dll.stat().st_size < 1_000_000:
        missing.append("native d3dcompiler_47.dll")
    fsr_dir = home / "fsr"
    if not (fsr_dir / "amd_fidelityfx_loader_dx12.dll").is_file():
        missing.append("FSR DLLs")
    return (len(missing) == 0, missing)


@dataclass
class LauncherConfig:
    larp_home: str = str(Path.home() / ".local/share/larp")
    game_exe: str = ""
    proton_path: str = ""
    resolution: str = ""
    monitor: str = ""
    display_mode: str = "borderless"
    hdr: str = "auto"
    ultrawide_hud: str = "1"
    hud_placement: str = "centered"
    hud_scale: str = "100%"
    upscaler: str = "fsr"
    upscaler_scale: str = "quality"
    dlss_preset: str = ""  # "": default_dlss_preset for the GPU
    fsr4_model: str = ""
    mip_bias: str = "auto-soft"
    sharpening: str = "0.4"
    frame_gen: str = "2x"
    frame_generator: str = "fsr"
    fsr_fg_version: str = ""
    low_latency: str = "auto"
    frame_rate: str = ""
    console: str = "series-x"
    texture_detail: str = "full"
    stream_budget: str = "auto"
    prompts: str = "auto"
    owned_durables: list[str] = field(default_factory=list)
    mangohud: bool = False
    gamemode: bool = False
    game_performance: bool = False
    gamescope: bool = False
    gamescope_args: str = ""
    extra: dict[str, str] = field(default_factory=dict)
    overrides: dict[str, str] = field(default_factory=dict)

    @staticmethod
    def parse_env_text(text: str) -> dict[str, str]:
        out: dict[str, str] = {}
        for line in text.splitlines():
            s = line.strip()
            if not s or s.startswith("#") or "=" not in s:
                continue
            if s.startswith("export "):
                s = s[7:].strip()
            key, val = s.split("=", 1)
            key = key.strip()
            val = val.strip()
            if not key:
                continue
            try:
                parts = shlex.split(val)
                val = parts[0] if parts else ""
            except ValueError:
                val = val.strip('"').strip("'")
            out[key] = val
        return out

    def overrides_text(self) -> str:
        return "\n".join(f"{k}={v}" for k, v in self.overrides.items())

    @classmethod
    def load(cls, path: Path) -> "LauncherConfig":
        cfg = cls()
        if not path.is_file():
            return cfg
        raw: dict[str, str] = {}
        ov: dict[str, str] = {}
        in_overrides = False
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            s = line.strip()
            if s == "# Custom overrides":
                in_overrides = True
                continue
            if not s or s.startswith("#") or "=" not in s:
                continue
            parsed = cls.parse_env_text(s)
            if in_overrides:
                ov.update(parsed)
            else:
                raw.update(parsed)

        cfg.larp_home = raw.pop("LARP_HOME", cfg.larp_home)
        cfg.game_exe = raw.pop("LARP_GAME_EXE", cfg.game_exe)
        cfg.proton_path = raw.pop("PROTONPATH", cfg.proton_path)
        cfg.resolution = raw.pop("LARP_RESOLUTION", cfg.resolution)
        mon_raw = raw.pop("LARP_MONITOR", "").strip().lower()
        cfg.monitor = "" if mon_raw in ("", "auto", "primary", "default", "0") else mon_raw
        cfg.display_mode = raw.pop("LARP_DISPLAY_MODE", "") or "borderless"
        cfg.hdr = raw.pop("LARP_HDR", "") or "auto"
        uw_raw = raw.pop("LARP_EXPERIMENTAL_VIRTUAL_HUD", "").strip().lower()
        cfg.ultrawide_hud = "0" if uw_raw in ("0", "off", "false", "no") else "1"
        cfg.hud_placement = raw.pop("LARP_HUD_PLACEMENT", "") or "centered"
        cfg.hud_scale = raw.pop("LARP_HUD_SCALE", "") or "100%"
        cfg.upscaler = raw.pop("LARP_UPSCALER", cfg.upscaler)
        cfg.upscaler_scale = raw.pop("LARP_UPSCALER_SCALE", cfg.upscaler_scale)
        preset_raw = raw.pop("LARP_DLSS_PRESET", "").strip()
        cfg.dlss_preset = "auto" if preset_raw.lower() in ("auto", "0") else preset_raw.upper()
        legacy_int8 = raw.pop("LARP_FSR4_INT8", "") == "1"
        cfg.fsr4_model = raw.pop("LARP_FSR4_MODEL", "").strip().lower() or ("int8" if legacy_int8 else "")
        mb_raw = raw.pop("LARP_MIP_BIAS", None)
        if mb_raw is None:
            cfg.mip_bias = "auto-soft"
        else:
            mb_clean = mb_raw.strip().lower()
            cfg.mip_bias = "off" if mb_clean in ("", "off", "0", "0.0") else mb_clean
        sharp_raw = raw.pop("LARP_SHARPENING", None)
        if sharp_raw is None:
            cfg.sharpening = "0.4"
        else:
            sh_clean = sharp_raw.strip().lower()
            cfg.sharpening = "off" if sh_clean in ("", "off", "0", "0.0") else sh_clean
        cfg.frame_gen = raw.pop("LARP_FRAME_GENERATION", cfg.frame_gen)
        cfg.frame_generator = raw.pop("LARP_FRAME_GENERATOR", cfg.frame_generator)
        cfg.fsr_fg_version = raw.pop("LARP_FSR_FG_VERSION", "")
        if cfg.fsr_fg_version.lower() == "default":
            cfg.fsr_fg_version = ""
        reflex_raw = raw.pop("LARP_REFLEX", None)
        ll_raw = raw.pop("LARP_LOW_LATENCY", "").strip().lower()
        if reflex_raw is not None and reflex_raw.strip().lower() in ("off", "0", "false", "no"):
            cfg.low_latency = "off"
        elif ll_raw in ("antilag2", "antilag"):
            cfg.low_latency = "antilag2"
        elif ll_raw == "xell":
            cfg.low_latency = "xell"
        elif ll_raw in ("nvapi", "reflex"):
            cfg.low_latency = "nvapi"
        else:
            cfg.low_latency = "auto"
        cfg.frame_rate = raw.pop("LARP_FRAME_RATE", "")
        cfg.console = raw.pop("LARP_CONSOLE", "").strip().lower() or "series-x"
        cfg.texture_detail = raw.pop("LARP_TEXTURE_DETAIL", "") or "full"
        cfg.stream_budget = raw.pop("LARP_STREAM_BUDGET", "") or "auto"
        cfg.prompts = raw.pop("LARP_PROMPTS", "") or "auto"
        cfg.owned_durables = parse_owned_durables(raw.pop("LARP_OWNED_DURABLES", ""))
        cfg.mangohud = raw.pop("LARP_MANGOHUD", "") == "1"
        cfg.gamemode = raw.pop("LARP_GAMEMODE", "") == "1"
        cfg.game_performance = raw.pop("LARP_GAME_PERFORMANCE", "") == "1"
        cfg.gamescope = raw.pop("LARP_GAMESCOPE", "") == "1"
        cfg.gamescope_args = raw.pop("LARP_GAMESCOPE_ARGS", "").strip()
        cfg.extra = raw
        cfg.overrides = ov
        return cfg

    def _base_env_dict(self) -> dict[str, str]:
        env = dict(self.extra)
        env["LARP_HOME"] = self.larp_home
        if self.game_exe:
            env["LARP_GAME_EXE"] = self.game_exe
        if self.proton_path:
            env["PROTONPATH"] = self.proton_path
        env["LARP_RESOLUTION"] = self.resolution or "1920x1080"
        if self.monitor and self.monitor != "auto":
            env["LARP_MONITOR"] = self.monitor
        else:
            env.pop("LARP_MONITOR", None)
        env["LARP_DISPLAY_MODE"] = self.display_mode or "borderless"
        env["LARP_HDR"] = self.hdr or "auto"
        if is_ultrawide_resolution(env["LARP_RESOLUTION"]):
            env["LARP_EXPERIMENTAL_VIRTUAL_HUD"] = "0" if self.ultrawide_hud == "0" else "1"
            env["LARP_HUD_PLACEMENT"] = self.hud_placement or "centered"
            env["LARP_HUD_SCALE"] = self.hud_scale or "100%"
        else:
            env.pop("LARP_EXPERIMENTAL_VIRTUAL_HUD", None)
            env.pop("LARP_HUD_PLACEMENT", None)
            env.pop("LARP_HUD_SCALE", None)
        env["LARP_UPSCALER"] = self.upscaler
        env["LARP_UPSCALER_SCALE"] = self.upscaler_scale
        if self.upscaler in ("dlss", "d4r"):
            env["LARP_DLSS_PRESET"] = self.dlss_preset or default_dlss_preset(detect_gpu_arch())
        else:
            env.pop("LARP_DLSS_PRESET", None)
        env.pop("LARP_FSR4_INT8", None)
        if self.fsr4_model:
            env["LARP_FSR4_MODEL"] = self.fsr4_model
        else:
            env.pop("LARP_FSR4_MODEL", None)
        if self.upscaler != "off":
            env["LARP_MIP_BIAS"] = self.mip_bias or "off"
            env["LARP_SHARPENING"] = self.sharpening or "off"
        else:
            env.pop("LARP_MIP_BIAS", None)
            env.pop("LARP_SHARPENING", None)
        env["LARP_FRAME_GENERATION"] = self.frame_gen
        if self.frame_gen != "off" and self.frame_generator and self.frame_generator != "auto":
            env["LARP_FRAME_GENERATOR"] = self.frame_generator
        else:
            env.pop("LARP_FRAME_GENERATOR", None)
        if self.fsr_fg_version and self.fsr_fg_version != "default":
            env["LARP_FSR_FG_VERSION"] = self.fsr_fg_version
        else:
            env.pop("LARP_FSR_FG_VERSION", None)
        if self.low_latency == "off":
            env["LARP_REFLEX"] = "off"
            env.pop("LARP_LOW_LATENCY", None)
        else:
            env["LARP_REFLEX"] = "on"
            if self.low_latency in ("antilag2", "xell", "nvapi"):
                env["LARP_LOW_LATENCY"] = self.low_latency
            else:
                env.pop("LARP_LOW_LATENCY", None)
        if self.frame_rate:
            env["LARP_FRAME_RATE"] = self.frame_rate
        else:
            env.pop("LARP_FRAME_RATE", None)
        if self.console == "series-s":
            env["LARP_CONSOLE"] = "series-s"
        else:
            env.pop("LARP_CONSOLE", None)
        if self.texture_detail and self.texture_detail != "full":
            env["LARP_TEXTURE_DETAIL"] = self.texture_detail
        else:
            env.pop("LARP_TEXTURE_DETAIL", None)
        if self.stream_budget and self.stream_budget != "auto":
            env["LARP_STREAM_BUDGET"] = self.stream_budget
        else:
            env.pop("LARP_STREAM_BUDGET", None)
        if self.prompts and self.prompts != "auto":
            env["LARP_PROMPTS"] = self.prompts
        else:
            env.pop("LARP_PROMPTS", None)
        if self.owned_durables:
            env["LARP_OWNED_DURABLES"] = ",".join(self.owned_durables)
        else:
            env.pop("LARP_OWNED_DURABLES", None)
        for flag, key in (
            (self.mangohud, "LARP_MANGOHUD"),
            (self.gamemode, "LARP_GAMEMODE"),
            (self.game_performance, "LARP_GAME_PERFORMANCE"),
            (self.gamescope, "LARP_GAMESCOPE"),
        ):
            if flag:
                env[key] = "1"
            else:
                env.pop(key, None)
        # Proven Linux/RADV defaults (CPU affinity, async compute, and recomp
        # are already enabled automatically inside larp.exe).
        env.setdefault("LARP_RADV_TRANSFER_QUEUE", "1")
        env.setdefault("LARP_WAIT_SPIN_US", "50")
        env.setdefault("LARP_PIPELINE_WAIT_MS", "8")
        env.setdefault("WINEDEBUG", "-all")
        env.setdefault("VKD3D_DEBUG", "none")
        env.setdefault("VKD3D_SHADER_DEBUG", "none")
        env.setdefault("GLIBC_TUNABLES", "glibc.pthread.rseq=0")
        env.setdefault("DISABLE_LSFGVK", "1")
        if self.gamescope and self.gamescope_args:
            env["LARP_GAMESCOPE_ARGS"] = self.gamescope_args
        else:
            env.pop("LARP_GAMESCOPE_ARGS", None)
        return env

    def to_env_dict(self) -> dict[str, str]:
        env = self._base_env_dict()
        env.update(self.overrides)
        return env

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        lines = ["# Managed by larp-xmem launcher (shared with ./linux/run.sh)"]
        for k, v in self._base_env_dict().items():
            lines.append(f'{k}="{v}"')
        if self.overrides:
            lines.append("# Custom overrides")
            for k, v in self.overrides.items():
                lines.append(f'{k}="{v}"')
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    def reset_to_xmem_defaults(self) -> None:
        """Clears foreign/non-default env vars while keeping user paths and display preferences."""
        self.extra.clear()
        self.overrides.clear()


XMEM_RECOMMENDED_DEFAULTS: dict[str, str] = {
    "LARP_RADV_TRANSFER_QUEUE": "1",
    "LARP_WAIT_SPIN_US": "50",
    "LARP_PIPELINE_WAIT_MS": "8",
    "WINEDEBUG": "-all",
    "VKD3D_DEBUG": "none",
    "VKD3D_SHADER_DEBUG": "none",
    "DXVK_LOG_LEVEL": "none",
    "GLIBC_TUNABLES": "glibc.pthread.rseq=0",
    "DISABLE_LSFGVK": "1",
    # Older larp-xmem versions explicitly wrote these defaults (now automatic in larp.exe)
    "LARP_CORES": "spread",
    "LARP_ASYNC_COMPUTE": "1",
    "LARP_RECOMP": "1",
}
XMEM_BENIGN_KEYS: set[str] = {"LARP_LINUX_GPU"}


def detect_non_default_settings(cfg: LauncherConfig, path: Path | None = None) -> list[str]:
    """Returns human-readable descriptions of settings differing from larp-xmem defaults."""
    diffs: list[str] = []
    if path is not None and path.is_file():
        first_line = path.read_text(encoding="utf-8", errors="replace").splitlines()[:1]
        if first_line and "Managed by larp-xmem launcher" not in first_line[0]:
            diffs.append("Config file was not created by larp-xmem (possible other fork)")
    for k, v in sorted(cfg.extra.items()):
        if k in XMEM_BENIGN_KEYS:
            continue
        if k in XMEM_RECOMMENDED_DEFAULTS:
            if v != XMEM_RECOMMENDED_DEFAULTS[k]:
                diffs.append(f"{k}={v} (recommended: {XMEM_RECOMMENDED_DEFAULTS[k]})")
        else:
            diffs.append(f"{k}={v} (non-default / other fork)")
    for k, v in sorted(cfg.overrides.items()):
        if k in XMEM_RECOMMENDED_DEFAULTS and v != XMEM_RECOMMENDED_DEFAULTS[k]:
            diffs.append(f"Override {k}={v} (recommended: {XMEM_RECOMMENDED_DEFAULTS[k]})")
        elif k in ("LARP_ASYNC_COMPUTE", "LARP_RECOMP", "LARP_PIPELINE_BLOBS", "LARP_REBAR_FED_HEAP", "VKD3D_CONFIG"):
            diffs.append(f"Override {k}={v}")
    return diffs


ANSI_RE = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)|[@-Z\\-_])")


class LogFilter:
    """Decode streaming output and remove terminal formatting from complete lines."""

    def __init__(self) -> None:
        self.decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        self.pending = ""

    def feed(self, data: bytes) -> list[str]:
        self.pending += self.decoder.decode(data)
        *lines, self.pending = self.pending.split("\n")
        return [self.clean(line) for line in lines]

    def flush(self) -> list[str]:
        tail = self.pending + self.decoder.decode(b"", final=True)
        self.pending = ""
        self.decoder.reset()
        return [self.clean(tail)] if tail else []

    @staticmethod
    def clean(line: str) -> str:
        return ANSI_RE.sub("", line.rstrip("\r").rsplit("\r", 1)[-1])


def process_stat(pid: int) -> tuple[int, int] | None:
    """Return parent PID and start time, excluding processes that have exited."""
    try:
        stat = Path(f"/proc/{pid}/stat").read_text()
        fields = stat[stat.rfind(")") + 2:].split()
        if fields[0] == "Z":
            return None
        return int(fields[1]), int(fields[19])
    except (OSError, ValueError, IndexError):
        return None


def running_larp_processes() -> list[tuple[int, int]]:
    """Find this user's live Wine larp.exe run processes with PID reuse protection."""
    found: list[tuple[int, int]] = []
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        try:
            if entry.stat().st_uid != os.getuid():
                continue
            args = (entry / "cmdline").read_bytes().split(b"\0")
            if len(args) < 2 or args[0].replace(b"\\", b"/").lower().rsplit(b"/", 1)[-1] != b"larp.exe" or args[1] != b"run":
                continue
            pid = int(entry.name)
            stat = process_stat(pid)
            if stat:
                found.append((pid, stat[1]))
        except (OSError, ValueError):
            continue
    return found


def process_tree(root: int) -> list[tuple[int, int]]:
    children: dict[int, list[int]] = {}
    starts: dict[int, int] = {}
    for entry in Path("/proc").iterdir():
        if entry.name.isdigit():
            pid = int(entry.name)
            stat = process_stat(pid)
            if stat:
                parent, starts[pid] = stat
                children.setdefault(parent, []).append(pid)
    if root not in starts:
        return []
    tree: list[tuple[int, int]] = []
    pending = [root]
    while pending:
        pid = pending.pop()
        tree.append((pid, starts[pid]))
        pending.extend(children.get(pid, []))
    return tree


def signal_process_tree(tree: list[tuple[int, int]], sig: int) -> int:
    sent = 0
    for pid, start in reversed(tree):
        stat = process_stat(pid)
        if stat is None or stat[1] != start:
            continue
        try:
            os.kill(pid, sig)
            sent += 1
        except (ProcessLookupError, PermissionError):
            pass
    return sent


SAVE_FOLDERS = ("saves", "storage")
DEFAULT_TITLE_ID = "7952987A"


def resolve_save_root(larp_home: str | Path) -> Path:
    data_dir = Path(larp_home).expanduser() / "data"
    preferred = data_dir / DEFAULT_TITLE_ID
    if preferred.is_dir():
        return preferred
    if data_dir.is_dir():
        for child in sorted(data_dir.iterdir()):
            if child.is_dir() and child.name != "screenshots":
                if any((child / sub).is_dir() for sub in SAVE_FOLDERS):
                    return child
    return preferred


def save_summary(save_root: Path) -> tuple[int, int]:
    files = 0
    total_bytes = 0
    for sub in SAVE_FOLDERS:
        folder = save_root / sub
        if not folder.is_dir():
            continue
        for item in folder.rglob("*"):
            if item.is_file():
                files += 1
                try:
                    total_bytes += item.stat().st_size
                except OSError:
                    pass
    return files, total_bytes


def format_bytes(size: int) -> str:
    if size < 1024:
        return f"{size} B"
    if size < 1024 * 1024:
        return f"{size / 1024:.1f} KB"
    return f"{size / (1024 * 1024):.2f} MB"


def load_playtime_seconds(path: Path = PLAYTIME_PATH) -> float:
    """Read accumulated playtime from JSON, falling back to 0.0 on missing/corrupt files."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return 0.0
        val = float(data.get("total_seconds", 0.0))
        return val if val >= 0.0 else 0.0
    except (OSError, ValueError, TypeError):
        return 0.0


def _save_playtime_seconds(total: float, path: Path) -> None:
    try:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_text(json.dumps({"total_seconds": total}), encoding="utf-8")
    except OSError:
        pass


def add_playtime_seconds(seconds: float, path: Path = PLAYTIME_PATH) -> float:
    """Accumulate a session's seconds, ignoring sessions shorter than 5 seconds."""
    if seconds < 5.0:
        return load_playtime_seconds(path)
    total = load_playtime_seconds(path) + seconds
    _save_playtime_seconds(total, path)
    return total


def format_playtime(total_seconds: float) -> str:
    """Format accumulated playtime as `Playtime: <N>m` or `Playtime: <H.1f> hrs`."""
    if total_seconds < 3600.0:
        return f"Playtime: {int(total_seconds // 60)}m"
    return f"Playtime: {total_seconds / 3600.0:.1f} hrs"


def plugins_dir(larp_home: str | Path) -> Path:
    """Directory larp.exe auto-loads plugins (*.dll) from."""
    return Path(larp_home).expanduser() / "plugins"


def list_plugin_mods(larp_home: str | Path) -> list[dict]:
    """Return installed plugins sorted by name: {'name', 'path', 'enabled', 'size'}."""
    root = plugins_dir(larp_home)
    mods: list[dict] = []
    if not root.is_dir():
        return mods
    try:
        entries = list(root.iterdir())
    except OSError:
        return mods
    for entry in entries:
        if not entry.is_file():
            continue
        name = entry.name
        enabled = True
        if name.lower().endswith(".dll.disabled"):
            name = name[: -len(".disabled")]
            enabled = False
        elif not name.lower().endswith(".dll"):
            continue
        try:
            size = entry.stat().st_size
        except OSError:
            size = 0
        mods.append({"name": name, "path": entry, "enabled": enabled, "size": size})
    mods.sort(key=lambda m: m["name"].lower())
    return mods


def set_plugin_enabled(path: str | Path, enabled: bool) -> Path:
    """Rename a plugin between `*.dll` and `*.dll.disabled`, keeping companion folders."""
    path = Path(path)
    name = path.name
    if enabled:
        if name.lower().endswith(".disabled"):
            target = path.with_name(name[: -len(".disabled")])
        else:
            return path
    else:
        if name.lower().endswith(".dll") and not name.lower().endswith(".dll.disabled"):
            target = path.with_name(name + ".disabled")
        else:
            return path
    if target.exists():
        raise FileExistsError(f"{target.name} already exists")
    path.rename(target)
    return target


def _install_plugin_zip(zip_path: Path, dest_dir: Path) -> int:
    dest_resolved = dest_dir.resolve()
    installed = 0
    with zipfile.ZipFile(zip_path, "r") as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            name = info.filename.replace("\\", "/")
            parts = [p for p in name.split("/") if p and p != "."]
            if not parts or any(p == ".." for p in parts):
                raise ValueError(f"Unsafe path in archive: {info.filename}")
            if parts[0].lower() == "plugins":
                parts = parts[1:]
            if not parts:
                continue
            if parts[-1].lower() in ("readme.txt", "readme.md"):
                continue
            target = (dest_resolved / Path(*parts)).resolve()
            if dest_resolved not in target.parents:
                raise ValueError(f"Unsafe path in archive: {info.filename}")
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info, "r") as src_f, open(target, "wb") as dst_f:
                shutil.copyfileobj(src_f, dst_f)
            installed += 1
    return installed


def install_plugin_archive_or_dll(src: str | Path, larp_home: str | Path) -> int:
    """Install a plugin .dll or .zip into <LARP_HOME>/plugins; returns file count."""
    src = Path(src).expanduser()
    dest_dir = plugins_dir(larp_home)
    dest_dir.mkdir(parents=True, exist_ok=True)
    if src.suffix.lower() == ".dll":
        shutil.copy2(src, dest_dir / src.name)
        return 1
    if src.suffix.lower() == ".zip":
        return _install_plugin_zip(src, dest_dir)
    raise ValueError("Only .dll or .zip mods can be installed")


def backup_saves_to_zip(save_root: Path, zip_path: Path) -> int:
    entries: list[tuple[Path, str]] = []
    for sub in SAVE_FOLDERS:
        folder = save_root / sub
        if not folder.is_dir():
            continue
        for item in sorted(folder.rglob("*")):
            if item.is_file():
                rel = item.relative_to(save_root).as_posix()
                entries.append((item, rel))
    if not entries:
        raise FileNotFoundError(f"No save files found in {save_root}")
    zip_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for src, arcname in entries:
            zf.write(src, arcname)
    return len(entries)


def _normalize_save_arcname(name: str) -> Path | None:
    parts = [p for p in name.replace("\\", "/").split("/") if p and p != "."]
    if not parts or any(p == ".." for p in parts):
        return None
    for idx, part in enumerate(parts):
        low = part.lower()
        if low in SAVE_FOLDERS:
            tail = [low, *parts[idx + 1 :]]
            if len(tail) < 2:
                return None
            return Path(*tail)
    return None


def import_saves_from_zip(zip_path: Path, save_root: Path) -> int:
    with zipfile.ZipFile(zip_path, "r") as zf:
        mapped: list[tuple[zipfile.ZipInfo, Path]] = []
        touched_roots: set[str] = set()
        for info in zf.infolist():
            if info.is_dir():
                continue
            rel = _normalize_save_arcname(info.filename)
            if rel is None:
                continue
            mapped.append((info, rel))
            touched_roots.add(rel.parts[0])
        if not mapped:
            raise ValueError("Archive does not contain any 'saves/' or 'storage/' files.")
        save_root.mkdir(parents=True, exist_ok=True)
        for sub in touched_roots:
            dst = save_root / sub
            if dst.exists():
                shutil.rmtree(dst)
        root_resolved = save_root.resolve()
        for info, rel in mapped:
            target = (save_root / rel).resolve()
            if root_resolved not in target.parents:
                raise ValueError(f"Unsafe path in archive: {info.filename}")
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info, "r") as src_f, target.open("wb") as dst_f:
                shutil.copyfileobj(src_f, dst_f)
        return len(mapped)


def import_saves_from_dir(src_dir: Path, save_root: Path) -> int:
    src_dir = src_dir.resolve()
    pairs: list[tuple[Path, str]] = []
    if src_dir.name.lower() in SAVE_FOLDERS:
        pairs.append((src_dir, src_dir.name.lower()))
    else:
        for sub in SAVE_FOLDERS:
            cand = src_dir / sub
            if cand.is_dir():
                pairs.append((cand, sub))
        if not pairs:
            for child in sorted(src_dir.iterdir()):
                if child.is_dir():
                    sub_pairs = [(child / sub, sub) for sub in SAVE_FOLDERS if (child / sub).is_dir()]
                    if sub_pairs:
                        pairs.extend(sub_pairs)
                        break
    if not pairs:
        raise ValueError("Selected folder does not contain 'saves' or 'storage' directories.")
    save_root.mkdir(parents=True, exist_ok=True)
    copied = 0
    for src_sub, sub_name in pairs:
        dst_sub = (save_root / sub_name).resolve()
        if src_sub.resolve() == dst_sub:
            copied += sum(1 for p in dst_sub.rglob("*") if p.is_file())
            continue
        if dst_sub.exists():
            shutil.rmtree(dst_sub)
        shutil.copytree(src_sub, dst_sub)
        copied += sum(1 for p in dst_sub.rglob("*") if p.is_file())
    if copied == 0:
        raise ValueError("Selected save folders are empty.")
    return copied


def delete_saves(save_root: Path) -> int:
    files, _ = save_summary(save_root)
    for sub in SAVE_FOLDERS:
        folder = save_root / sub
        if folder.is_dir():
            shutil.rmtree(folder)
    return files


def run_selftest() -> int:
    import tempfile
    import updater

    assert updater.is_newer("1.0.0", "1.1.0") is True
    assert updater.is_newer("1.1.0", "1.0.0") is False
    assert updater.is_newer("dev", "1.1.0") is False
    log = LogFilter()
    assert log.feed(b"\x1b[3") == []
    assert log.feed(b"2mWARN\x1b[0m caf\xc3") == []
    assert log.feed(b"\xa9\r\nprogress 1\rprogress 2\nrest") == ["WARN café", "progress 2"]
    assert log.flush() == ["rest"]
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "linux.env"
        cfg = LauncherConfig(
            larp_home=td,
            game_exe="/tmp/game.exe",
            resolution="3440x1440",
            monitor="2",
            display_mode="fullscreen",
            hdr="on",
            ultrawide_hud="1",
            hud_placement="screen edges",
            hud_scale="75%",
            frame_rate="60",
            stream_budget="6144",
            texture_detail="1 level down",
            prompts="playstation",
            owned_durables=["9PN4LLBR8RCH", "9PLVSSH8849X"],
            fsr_fg_version="3.1",
            mangohud=True,
            gamemode=True,
            game_performance=True,
            gamescope=True,
            gamescope_args="-W 2560 -H 1440",
            overrides={"LARP_RADV_TRANSFER_QUEUE": "0", "MANGOHUD": "1"},
        )
        cfg.save(p)
        loaded = LauncherConfig.load(p)
        assert loaded.resolution == "3440x1440"
        assert loaded.monitor == "2"
        assert loaded.display_mode == "fullscreen"
        assert loaded.hdr == "on"
        assert loaded.ultrawide_hud == "1"
        assert loaded.hud_placement == "screen edges"
        assert loaded.hud_scale == "75%"
        assert loaded.frame_rate == "60"
        assert loaded.stream_budget == "6144"
        assert loaded.texture_detail == "1 level down"
        assert loaded.prompts == "playstation"
        assert loaded.owned_durables == ["9PN4LLBR8RCH", "9PLVSSH8849X"]
        assert parse_owned_durables(" 9pn4llbr8rch  bad;id,9PN4LLBR8RCH ") == ["9PN4LLBR8RCH"]
        assert parse_owned_durables("none") == []
        assert loaded.fsr_fg_version == "3.1"
        assert loaded.mangohud is True
        assert loaded.gamemode is True
        assert loaded.game_performance is True
        assert loaded.gamescope is True
        assert loaded.gamescope_args == "-W 2560 -H 1440"
        assert loaded.overrides == {"LARP_RADV_TRANSFER_QUEUE": "0", "MANGOHUD": "1"}
        env = loaded.to_env_dict()
        assert env["LARP_MONITOR"] == "2"
        assert env["LARP_DISPLAY_MODE"] == "fullscreen"
        assert env["LARP_HDR"] == "on"
        assert env["LARP_EXPERIMENTAL_VIRTUAL_HUD"] == "1"
        assert env["LARP_HUD_PLACEMENT"] == "screen edges"
        assert env["LARP_HUD_SCALE"] == "75%"
        assert env["LARP_FSR_FG_VERSION"] == "3.1"
        assert env["LARP_OWNED_DURABLES"] == "9PN4LLBR8RCH,9PLVSSH8849X"
        assert env["LARP_MANGOHUD"] == "1"
        assert env["LARP_GAMEMODE"] == "1"
        assert env["LARP_GAME_PERFORMANCE"] == "1"
        assert env["LARP_GAMESCOPE"] == "1"
        assert env["LARP_GAMESCOPE_ARGS"] == "-W 2560 -H 1440"
        # Save manager round-trip: backup -> delete -> import zip -> import dir (never touches settings.ini)
        save_root = resolve_save_root(td)
        (save_root / "saves" / "slot1").mkdir(parents=True, exist_ok=True)
        (save_root / "storage").mkdir(parents=True, exist_ok=True)
        (save_root / "saves" / "slot1" / "save.bin").write_bytes(b"abc123")
        (save_root / "storage" / "meta.bin").write_bytes(b"xyz")
        (save_root / "settings.ini").write_text("vignette=0\n", encoding="utf-8")
        assert save_summary(save_root) == (2, 9)
        backup_zip = Path(td) / "backup.zip"
        assert backup_saves_to_zip(save_root, backup_zip) == 2
        assert delete_saves(save_root) == 2
        assert save_summary(save_root) == (0, 0)
        assert (save_root / "settings.ini").read_text(encoding="utf-8") == "vignette=0\n"
        assert import_saves_from_zip(backup_zip, save_root) == 2
        assert save_summary(save_root) == (2, 9)
        assert (save_root / "saves" / "slot1" / "save.bin").read_bytes() == b"abc123"
        src_copy = Path(td) / "import_src" / "7952987A" / "saves" / "slot2"
        src_copy.mkdir(parents=True, exist_ok=True)
        (src_copy / "new.bin").write_bytes(b"hello")
        assert import_saves_from_dir(Path(td) / "import_src", save_root) == 1
        assert (save_root / "saves" / "slot2" / "new.bin").read_bytes() == b"hello"
        assert env["LARP_RADV_TRANSFER_QUEUE"] == "0"
        assert env["LARP_WAIT_SPIN_US"] == "50"
        assert env["LARP_PIPELINE_WAIT_MS"] == "8"
        assert env["MANGOHUD"] == "1"
        assert loaded.mip_bias == "auto-soft"
        assert loaded.sharpening == "0.4"
        assert env["LARP_MIP_BIAS"] == "auto-soft"
        assert env["LARP_SHARPENING"] == "0.4"
        loaded.mip_bias = "off"
        loaded.sharpening = "off"
        loaded.save(p)
        loaded_off = LauncherConfig.load(p)
        assert loaded_off.mip_bias == "off"
        assert loaded_off.sharpening == "off"
        loaded_off.upscaler = "off"
        env_no_up = loaded_off.to_env_dict()
        assert "LARP_MIP_BIAS" not in env_no_up
        assert "LARP_SHARPENING" not in env_no_up
        loaded.resolution = "1920x1080"
        env16 = loaded.to_env_dict()
        assert "LARP_EXPERIMENTAL_VIRTUAL_HUD" not in env16
        assert "LARP_HUD_PLACEMENT" not in env16
        assert "LARP_HUD_SCALE" not in env16
    assert is_ultrawide_resolution("3440x1440") is True
    assert is_ultrawide_resolution("2560x1080") is True
    assert is_ultrawide_resolution("5120x1440") is True
    assert is_ultrawide_resolution("2560x1440") is False
    assert is_ultrawide_resolution("1920x1080") is False
    assert is_recommended_proton("proton-cachyos-10.0") is False
    assert is_recommended_proton("GE-Proton10-32") is True
    assert is_recommended_proton("Proton - Experimental") is False
    with tempfile.TemporaryDirectory() as td:
        fp = Path(td) / "linux.env"
        fp.write_text('# From another fork\nLARP_REBAR_FED_HEAP="1"\nLARP_WAIT_SPIN_US="0"\n', encoding="utf-8")
        foreign = LauncherConfig.load(fp)
        diffs = detect_non_default_settings(foreign, fp)
        assert any("LARP_REBAR_FED_HEAP" in d for d in diffs)
        assert any("LARP_WAIT_SPIN_US" in d for d in diffs)
        foreign.reset_to_xmem_defaults()
        foreign.save(fp)
        assert detect_non_default_settings(LauncherConfig.load(fp), fp) == []
        # Title settings.ini preset round-trip preserves comments & updates keys
        ini_p = title_settings_ini_path(td)
        ini_p.parent.mkdir(parents=True, exist_ok=True)
        ini_p.write_text("; comment\r\n[untested]\r\nbvh_quality = default\r\nrt_dynamic_shadows = default\r\n", encoding="utf-8")
        assert match_graphics_preset(read_title_settings(td)) == "default"
        high_fps = dict(GRAPHICS_PRESETS[0][2])
        write_title_settings(td, high_fps)
        reloaded = read_title_settings(td)
        assert match_graphics_preset(reloaded) == "high_fps"
        assert "; comment" in ini_p.read_text(encoding="utf-8")
    import steam_shortcut
    with tempfile.TemporaryDirectory() as td:
        td_p = Path(td)
        fake_cfg = td_p / ".local/share/Steam/userdata/12345/config"
        fake_cfg.mkdir(parents=True)
        fake_game_dir = td_p / "MyGame"
        fake_game_dir.mkdir()
        fake_exe = fake_game_dir / "game.exe"
        fake_exe.write_bytes(b"MZ")
        (fake_game_dir / "xbs_logo_150.png").write_bytes(b"\x89PNG")
        (fake_game_dir / "xbs_splash.png").write_bytes(b"\x89PNG")
        appid, name, updated = steam_shortcut.add_to_steam(
            fake_exe, td_p / "run.sh", td_p, home=td_p
        )
        assert name == "MyGame"
        assert len(updated) == 1
        assert steam_shortcut.is_in_steam(fake_exe, td_p / "run.sh", home=td_p) is True
        parsed = steam_shortcut.parse_shortcuts_vdf((fake_cfg / "shortcuts.vdf").read_bytes())
        assert len(parsed) == 1 and parsed[0]["appid"] == appid
        assert (fake_cfg / "grid" / f"{appid}_icon.png").is_file()
        assert (fake_cfg / "grid" / f"{appid}_hero.png").is_file()
        rem_name, rem_updated = steam_shortcut.remove_from_steam(fake_exe, td_p / "run.sh", home=td_p)
        assert rem_name == "MyGame" and len(rem_updated) == 1
        assert steam_shortcut.is_in_steam(fake_exe, td_p / "run.sh", home=td_p) is False
        assert not (fake_cfg / "grid" / f"{appid}_icon.png").exists()
    # Playtime tracker: format, load/add with <5s threshold, and corrupt-file fallback
    assert format_playtime(0.0) == "Playtime: 0m"
    assert format_playtime(30.0) == "Playtime: 0m"
    assert format_playtime(120.0) == "Playtime: 2m"
    assert format_playtime(3599.0) == "Playtime: 59m"
    assert format_playtime(3600.0) == "Playtime: 1.0 hrs"
    assert format_playtime(5400.0) == "Playtime: 1.5 hrs"
    with tempfile.TemporaryDirectory() as td:
        pt = Path(td) / "playtime.json"
        assert load_playtime_seconds(pt) == 0.0
        assert add_playtime_seconds(3.0, pt) == 0.0  # <5s ignored
        assert not pt.exists()
        assert add_playtime_seconds(10.0, pt) == 10.0
        assert add_playtime_seconds(5.0, pt) == 15.0
        assert add_playtime_seconds(4.99, pt) == 15.0  # still ignored
        assert load_playtime_seconds(pt) == 15.0
        pt.write_text("not json", encoding="utf-8")
        assert load_playtime_seconds(pt) == 0.0
        pt.write_text('{"total_seconds": -5}', encoding="utf-8")
        assert load_playtime_seconds(pt) == 0.0
    # Plugin mods: list, enable/disable rename, install .dll and .zip (incl. path traversal rejection)
    with tempfile.TemporaryDirectory() as td:
        td_p = Path(td)
        home = td_p / "larp_home"
        plug = home / "plugins"
        plug.mkdir(parents=True)
        (plug / "b.dll").write_bytes(b"b")
        (plug / "a.dll.disabled").write_bytes(b"a")
        (plug / "notes.txt").write_bytes(b"ignore")
        assert list_plugin_mods(str(td_p / "missing")) == []
        mods = list_plugin_mods(str(home))
        assert [m["name"] for m in mods] == ["a.dll", "b.dll"]
        by_name = {m["name"]: m for m in mods}
        assert by_name["a.dll"]["enabled"] is False
        assert by_name["b.dll"]["enabled"] is True
        assert by_name["b.dll"]["size"] == 1
        enabled_path = set_plugin_enabled(by_name["a.dll"]["path"], True)
        assert enabled_path.name == "a.dll"
        assert enabled_path.is_file()
        assert not (plug / "a.dll.disabled").exists()
        disabled_path = set_plugin_enabled(by_name["b.dll"]["path"], False)
        assert disabled_path.name == "b.dll.disabled"
        assert disabled_path.is_file()
        assert not (plug / "b.dll").exists()
        src_dll = td_p / "mod.dll"
        src_dll.write_bytes(b"dll")
        assert install_plugin_archive_or_dll(src_dll, str(home)) == 1
        assert (plug / "mod.dll").is_file()
        zip_path = td_p / "modpack.zip"
        with zipfile.ZipFile(zip_path, "w") as zf:
            zf.writestr("plugins/mymod.dll", b"pe")
            zf.writestr("plugins/mymod/config.ini", b"[cfg]")
            zf.writestr("plugins/readme.txt", b"skip me")
            zf.writestr("plugins/readme.md", b"skip me too")
        assert install_plugin_archive_or_dll(zip_path, str(home)) == 2
        assert (plug / "mymod.dll").is_file()
        assert (plug / "mymod" / "config.ini").read_bytes() == b"[cfg]"
        assert not (plug / "readme.txt").exists()
        assert not (plug / "readme.md").exists()
        evil_zip = td_p / "evil.zip"
        with zipfile.ZipFile(evil_zip, "w") as zf:
            zf.writestr("../evil.dll", b"bad")
        try:
            install_plugin_archive_or_dll(evil_zip, str(home))
            raise AssertionError("expected path traversal rejection")
        except ValueError:
            pass
        assert not (plug.parent / "evil.dll").exists()
    print("larp_launcher selftest: OK")
    return 0


def run_gui() -> int:
    from PySide6.QtCore import QEasingCurve, QPointF, QProcess, QRectF, QSize, Qt, QThread, QTimer, QUrl, QVariantAnimation, Signal
    from PySide6.QtGui import QColor, QCursor, QDesktopServices, QFont, QIcon, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QPolygonF, QRadialGradient
    from PySide6.QtWidgets import (
        QApplication,
        QButtonGroup,
        QCheckBox,
        QComboBox,
        QFileDialog,
        QFrame,
        QGridLayout,
        QHBoxLayout,
        QLabel,
        QLineEdit,
        QMainWindow,
        QMessageBox,
        QPlainTextEdit,
        QProgressBar,
        QSlider,
        QPushButton,
        QScrollArea,
        QStackedWidget,
        QVBoxLayout,
        QWidget,
    )

    class Backdrop(QWidget):
        """Two-layer cursor-following parallax key-art backdrop (from Vice-xmem).

        Loads the title's key art from the user's game folder into a soft
        blurred deep layer and a sharp front layer, both tracking the mouse
        with smooth damping + slow ambient drift. Falls back to a midnight
        Miami-neon glow when no game art is found yet.
        """

        DEPTH_FRONT = 22.0
        DEPTH_BACK = 9.0

        def __init__(self, game_exe: str) -> None:
            super().__init__()
            self.art = QPixmap()
            self._soft: QPixmap | None = None
            self.dim = 0.0
            self.front = QPixmap()
            self.back = QPixmap()
            self.size_cached = (0, 0)
            self.offset = [0.0, 0.0]
            self.started = time.time()
            self.set_game_art(game_exe)
            self.timer = QTimer(self)
            self.timer.timeout.connect(self.step)
            self.timer.start(16)

        def set_game_art(self, game_exe: str) -> None:
            self.art = QPixmap()
            self._soft = None
            for path in key_art_paths(game_exe):
                if path.is_file():
                    art = QPixmap(str(path))
                    if not art.isNull():
                        self.art = art
                        break
            self.front = QPixmap()
            self.back = QPixmap()
            self.size_cached = (0, 0)
            self.update()

        def set_dim(self, dim: float) -> None:
            if abs(self.dim - dim) > 0.001:
                self.dim = dim
                self.update()

        def _soft_layer(self) -> QPixmap:
            if self._soft is not None:
                return self._soft
            pix = self.art.scaled(640, 360, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
            try:
                import io
                from PIL import Image, ImageFilter
                from PySide6.QtCore import QBuffer, QByteArray, QIODevice

                data = QByteArray()
                buf = QBuffer(data)
                buf.open(QIODevice.WriteOnly)
                pix.save(buf, "PNG")
                im = Image.open(io.BytesIO(bytes(data))).convert("RGB").filter(ImageFilter.GaussianBlur(14))
                out = io.BytesIO()
                im.save(out, "PNG")
                blurred = QPixmap()
                blurred.loadFromData(out.getvalue())
                self._soft = blurred
            except Exception:
                self._soft = pix.scaled(40, 22, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
            return self._soft

        def _layers(self) -> None:
            w, h = self.width(), self.height()
            if self.art.isNull() or self.size_cached == (w, h):
                return
            self.size_cached = (w, h)
            margin = 1.0 + 2.6 * self.DEPTH_FRONT / max(1, min(w, h))
            cw, ch = int(w * margin), int(h * margin)
            self.front = self.art.scaled(cw, ch, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
            self.back = self._soft_layer().scaled(
                int(cw * 1.04), int(ch * 1.04), Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation
            )

        def step(self) -> None:
            if not self.isVisible():
                return
            pos = self.mapFromGlobal(QCursor.pos())
            w, h = max(1, self.width()), max(1, self.height())
            target = [
                max(-1.0, min(1.0, (pos.x() - w / 2) / (w / 2))),
                max(-1.0, min(1.0, (pos.y() - h / 2) / (h / 2))),
            ]
            t = time.time() - self.started
            target[0] += 0.18 * math.sin(t * 0.11)
            target[1] += 0.12 * math.cos(t * 0.08)
            moved = False
            for i in range(2):
                new = self.offset[i] + (target[i] - self.offset[i]) * 0.06
                moved |= abs(new - self.offset[i]) > 0.002
                self.offset[i] = new
            if moved:
                self.update()

        def _draw_layer(self, p: QPainter, pix: QPixmap, depth: float) -> None:
            w, h = self.width(), self.height()
            x = (w - pix.width()) / 2 - self.offset[0] * depth
            y = (h - pix.height()) / 2 - self.offset[1] * depth
            p.drawPixmap(int(x), int(y), pix)

        def paintEvent(self, _event: object) -> None:
            self._layers()
            p = QPainter(self)
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            w, h = self.width(), self.height()
            p.fillRect(self.rect(), QColor("#0b0b10"))
            if self.art.isNull():
                g1 = QRadialGradient(
                    w * (0.18 - self.offset[0] * 0.05), h * (0.16 - self.offset[1] * 0.05), max(w, h) * 0.55
                )
                g1.setColorAt(0.0, QColor(255, 92, 138, 48))
                g1.setColorAt(1.0, QColor(255, 92, 138, 0))
                p.fillRect(self.rect(), g1)
                g2 = QRadialGradient(
                    w * (0.85 - self.offset[0] * 0.04), h * (0.82 - self.offset[1] * 0.04), max(w, h) * 0.50
                )
                g2.setColorAt(0.0, QColor(255, 161, 77, 36))
                g2.setColorAt(1.0, QColor(255, 161, 77, 0))
                p.fillRect(self.rect(), g2)
            else:
                if not self.back.isNull():
                    self._draw_layer(p, self.back, self.DEPTH_BACK)
                if not self.front.isNull() and self.dim < 0.3:
                    p.setOpacity(1.0 - self.dim / 0.3)
                    self._draw_layer(p, self.front, self.DEPTH_FRONT)
                    p.setOpacity(1.0)
                top = QLinearGradient(0, 0, 0, 130)
                top.setColorAt(0, QColor(6, 6, 10, 220))
                top.setColorAt(1, QColor(6, 6, 10, 0))
                p.fillRect(0, 0, w, 130, top)
                bottom = QLinearGradient(0, h * 0.42, 0, h)
                bottom.setColorAt(0, QColor(6, 6, 10, 0))
                bottom.setColorAt(1, QColor(6, 6, 10, 240))
                p.fillRect(0, int(h * 0.42), w, h - int(h * 0.42), bottom)
                left = QLinearGradient(0, 0, w * 0.6, 0)
                left.setColorAt(0, QColor(6, 6, 10, 180))
                left.setColorAt(1, QColor(6, 6, 10, 0))
                p.fillRect(0, 0, int(w * 0.6), h, left)
            if self.dim:
                p.fillRect(self.rect(), QColor(8, 8, 12, int(255 * self.dim)))

    def label(text: str, name: str, wrap: bool = False) -> QLabel:
        l = QLabel(text)
        l.setObjectName(name)
        l.setWordWrap(wrap)
        return l

    class ComboBox(QComboBox):
        """QComboBox with a crisp anti-aliased vector chevron arrow."""

        def __init__(self) -> None:
            super().__init__()
            self._open = False

        def showPopup(self) -> None:
            self._open = True
            self.update()
            super().showPopup()

        def hidePopup(self) -> None:
            self._open = False
            self.update()
            super().hidePopup()

        def wheelEvent(self, event: object) -> None:
            # Let the settings page scroll instead of changing a hovered value.
            event.ignore()

        def paintEvent(self, event: object) -> None:
            super().paintEvent(event)
            p = QPainter(self)
            p.setRenderHint(QPainter.Antialiasing)
            cx = self.width() - 13.0
            cy = self.height() / 2.0
            pen = QPen(QColor(ACCENT) if self._open else QColor(238, 240, 243, 210), 1.8)
            pen.setCapStyle(Qt.RoundCap)
            pen.setJoinStyle(Qt.RoundJoin)
            p.setPen(pen)
            path = QPainterPath()
            if self._open:
                path.moveTo(cx - 4.0, cy + 2.0)
                path.lineTo(cx, cy - 2.5)
                path.lineTo(cx + 4.0, cy + 2.0)
            else:
                path.moveTo(cx - 4.0, cy - 2.0)
                path.lineTo(cx, cy + 2.5)
                path.lineTo(cx + 4.0, cy - 2.0)
            p.drawPath(path)

    class ReleaseToggle(QPushButton):
        """Font-independent chevron for expanding a release's notes."""

        def __init__(self, expanded: bool) -> None:
            super().__init__()
            self.expanded = expanded
            self.setObjectName("releaseToggle")
            self.setFixedSize(36, 36)
            self.setAccessibleName("Show or hide changelog")
            self.setToolTip("Show or hide changelog")

        def paintEvent(self, event: object) -> None:
            super().paintEvent(event)
            painter = QPainter(self)
            painter.setRenderHint(QPainter.Antialiasing)
            pen = QPen(QColor("#ff9ab6"), 2)
            pen.setCapStyle(Qt.RoundCap)
            pen.setJoinStyle(Qt.RoundJoin)
            painter.setPen(pen)
            path = QPainterPath()
            if self.expanded:
                path.moveTo(13, 20)
                path.lineTo(18, 15)
                path.lineTo(23, 20)
            else:
                path.moveTo(13, 16)
                path.lineTo(18, 21)
                path.lineTo(23, 16)
            painter.drawPath(path)

    class PlayStopButton(QPushButton):
        """Animated PLAY <-> STOP button using the launcher's neon pink/amber palette.

        Smoothly interpolates the gradient fill, text color, label cross-fade,
        and morphs the vector Play triangle into a Stop square over 260ms.
        """

        def __init__(self) -> None:
            super().__init__("PLAY")
            self._t = 0.0  # 0.0 = PLAY, 1.0 = STOP
            self._hover = False
            self.setCursor(Qt.PointingHandCursor)
            self.setMinimumSize(216, 56)
            self._anim = QVariantAnimation(self)
            self._anim.setDuration(260)
            self._anim.setEasingCurve(QEasingCurve.OutCubic)
            self._anim.valueChanged.connect(self._on_anim)

        def _on_anim(self, val: object) -> None:
            self._t = float(val)
            self.update()

        def set_running(self, running: bool) -> None:
            target = 1.0 if running else 0.0
            if abs(self._t - target) < 0.001 and self._anim.state() != QVariantAnimation.Running:
                return
            self._anim.stop()
            self._anim.setStartValue(self._t)
            self._anim.setEndValue(target)
            self._anim.start()

        def enterEvent(self, event: object) -> None:
            self._hover = True
            self.update()
            super().enterEvent(event)

        def leaveEvent(self, event: object) -> None:
            self._hover = False
            self.update()
            super().leaveEvent(event)

        @staticmethod
        def _lerp_color(a: QColor, b: QColor, t: float) -> QColor:
            return QColor(
                int(a.red() + (b.red() - a.red()) * t),
                int(a.green() + (b.green() - a.green()) * t),
                int(a.blue() + (b.blue() - a.blue()) * t),
                int(a.alpha() + (b.alpha() - a.alpha()) * t),
            )

        def paintEvent(self, _event: object) -> None:
            p = QPainter(self)
            p.setRenderHint(QPainter.Antialiasing)
            t = self._t
            rect = QRectF(self.rect()).adjusted(1.0, 1.0, -1.0, -1.0)

            # PLAY: #ff5c8a -> #ffa14d | STOP: #7a1c38 -> #ff5c8a (same neon palette)
            c0_play = QColor("#ff7aa0" if self._hover else ACCENT)
            c1_play = QColor("#ff7aa0" if self._hover else ACCENT)
            c0_stop = QColor("#9e2248" if self._hover else "#7a1c38")
            c1_stop = QColor("#ff7aa0" if self._hover else ACCENT)

            grad = QLinearGradient(rect.left(), 0, rect.right(), 0)
            grad.setColorAt(0.0, self._lerp_color(c0_play, c0_stop, t))
            grad.setColorAt(1.0, self._lerp_color(c1_play, c1_stop, t))

            path = QPainterPath()
            path.addRect(rect)
            p.fillPath(path, grad)

            if t > 0.01:
                border = QColor(ACCENT)
                border.setAlpha(int(180 * t))
                p.setPen(QPen(border, 1.5))
                p.drawPath(path)

            fg = self._lerp_color(QColor("#1a0a10"), QColor("#ffffff"), t)
            p.setPen(Qt.NoPen)
            p.setBrush(fg)

            # Morph Play triangle -> Stop square (4-vertex polygon interpolation)
            cx = rect.center().x() - 48.0
            cy = rect.center().y()
            r = 7.5
            play_pts = [
                QPointF(cx - r * 0.65, cy - r),
                QPointF(cx + r * 0.95, cy),
                QPointF(cx + r * 0.95, cy),
                QPointF(cx - r * 0.65, cy + r),
            ]
            stop_pts = [
                QPointF(cx - r * 0.8, cy - r * 0.8),
                QPointF(cx + r * 0.8, cy - r * 0.8),
                QPointF(cx + r * 0.8, cy + r * 0.8),
                QPointF(cx - r * 0.8, cy + r * 0.8),
            ]
            morphed = QPolygonF(
                [
                    QPointF(
                        a.x() + (b.x() - a.x()) * t,
                        a.y() + (b.y() - a.y()) * t,
                    )
                    for a, b in zip(play_pts, stop_pts)
                ]
            )
            p.drawPolygon(morphed)

            font = QFont("Inter", 14, QFont.ExtraBold)
            font.setLetterSpacing(QFont.AbsoluteSpacing, 4.0)
            p.setFont(font)
            text_rect = rect.adjusted(24.0, 0.0, 0.0, 0.0)
            if t < 0.99:
                c_play = QColor(fg)
                c_play.setAlpha(int(255 * (1.0 - t)))
                p.setPen(c_play)
                p.drawText(text_rect.translated(0.0, -t * 10.0), Qt.AlignCenter, "PLAY")
            if t > 0.01:
                c_stop = QColor(fg)
                c_stop.setAlpha(int(255 * t))
                p.setPen(c_stop)
                p.drawText(text_rect.translated(0.0, (1.0 - t) * 10.0), Qt.AlignCenter, "STOP")

    class Rows(QFrame):
        """Frosted settings card: title & description left, control right."""

        def __init__(self) -> None:
            super().__init__()
            self.setObjectName("rows")
            self.box = QVBoxLayout(self)
            self.box.setContentsMargins(0, 0, 0, 0)
            self.box.setSpacing(0)
            self._items: list[tuple[QFrame | None, QWidget]] = []

        def add(self, title: str, desc: str, control: QWidget, note: str = "", stacked: bool = False) -> QWidget:
            divider: QFrame | None = None
            if self._items:
                divider = QFrame()
                divider.setObjectName("divider")
                self.box.addWidget(divider)
            row = QWidget()
            row.setMinimumHeight(62)
            h = QHBoxLayout(row)
            h.setContentsMargins(16, 10, 16, 10)
            text = QVBoxLayout()
            text.setSpacing(2)
            text.addWidget(label(title, "rowtitle"))
            if note:
                text.addWidget(label(note, "rowdesc", True))
            if desc:
                row.setToolTip(desc)
                control.setToolTip(desc)
            if stacked:
                text.addWidget(control)
                h.addLayout(text, 1)
            else:
                h.addLayout(text, 1)
                h.addSpacing(12)
                h.addWidget(control, 0, Qt.AlignRight | Qt.AlignVCenter)
            self.box.addWidget(row)
            self._items.append((divider, row))
            return row

        def set_row_visible(self, target: QWidget, visible: bool) -> None:
            target.setVisible(visible)
            seen_visible = False
            for divider, row in self._items:
                is_vis = not row.isHidden()
                if divider is not None:
                    divider.setVisible(is_vis and seen_visible)
                if is_vis:
                    seen_visible = True

    def make_page(title: str, subtitle: str) -> tuple[QScrollArea, QVBoxLayout]:
        inner = QWidget()
        inner.setObjectName("page")
        v = QVBoxLayout(inner)
        v.setContentsMargins(14, 12, 14, 14)
        v.setSpacing(8)
        v.addWidget(label(title, "pagetitle"))
        v.addWidget(label(subtitle, "pagesub", True))
        v.addSpacing(12)
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setWidget(inner)
        return area, v

    class NoWheelSlider(QSlider):
        def wheelEvent(self, event: object) -> None:
            event.ignore()

    class SteppedSlider(QWidget):
        """Horizontal stepped slider with tick marks and a live tier-name label."""

        def __init__(self, choices: list[tuple[str, str]], initial: str) -> None:
            super().__init__()
            self._choices = list(choices)
            lay = QHBoxLayout(self)
            lay.setContentsMargins(0, 0, 0, 0)
            lay.setSpacing(10)
            self.slider = NoWheelSlider(Qt.Horizontal)
            self.slider.setMinimum(0)
            self.slider.setMaximum(max(0, len(self._choices) - 1))
            self.slider.setSingleStep(1)
            self.slider.setPageStep(1)
            self.slider.setTickInterval(1)
            self.slider.setTickPosition(QSlider.TicksBelow)
            self.slider.setFixedWidth(160)
            self.slider.setCursor(Qt.PointingHandCursor)
            self.badge = QLabel()
            self.badge.setObjectName("sliderBadge")
            self.badge.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            lay.addWidget(self.slider)
            lay.addWidget(self.badge)
            self.slider.valueChanged.connect(self._refresh_badge)
            self.set_value(initial)

        def _refresh_badge(self, idx: int) -> None:
            if 0 <= idx < len(self._choices):
                self.badge.setText(self._choices[idx][0])

        def set_custom_label(self, text: str) -> None:
            self.badge.setText(text)

        def current_data(self) -> str:
            idx = self.slider.value()
            if 0 <= idx < len(self._choices):
                return self._choices[idx][1]
            return "default"

        def set_value(self, val: str) -> None:
            idx = next((i for i, (_, v) in enumerate(self._choices) if v == val), 0)
            self.slider.blockSignals(True)
            self.slider.setValue(idx)
            self.slider.blockSignals(False)
            self._refresh_badge(idx)

    class EffectSwitch(QCheckBox):
        """Keep an untouched title default intact until the user changes it."""

        def __init__(self, initial: str, title_default_unknown: bool = False) -> None:
            super().__init__()
            self._title_default_unknown = title_default_unknown
            self.set_value(initial)
            self.toggled.connect(self._changed)

        def set_value(self, value: str) -> None:
            self.blockSignals(True)
            self._value = value
            if value == "default" and self._title_default_unknown:
                self.setCheckState(Qt.PartiallyChecked)
            else:
                self.setChecked(value != "off")
            self.setText("Game default" if value == "default" and self._title_default_unknown
                         else "On" if self.isChecked() else "Off")
            self.blockSignals(False)

        def nextCheckState(self) -> None:
            # A title-controlled default is unknown, not an asserted on state.
            # Once touched, the control switches only between on and off.
            self.setChecked(False if self._value == "default" and self._title_default_unknown
                            else not self.isChecked())

        def _changed(self, checked: bool) -> None:
            self._value = "on" if checked else "off"
            self.setText("On" if checked else "Off")

        def current_data(self) -> str:
            return self._value

    class ChoiceControl(ComboBox):
        def __init__(self, choices: list[tuple[str, str]], initial: str) -> None:
            super().__init__()
            for name, value in choices:
                self.addItem(name, value)
            self.set_value(initial)

        def current_data(self) -> str:
            return str(self.currentData())

        def set_value(self, value: str) -> None:
            self.blockSignals(True)
            index = self.findData(value)
            if index >= 0:
                self.setCurrentIndex(index)
            self.blockSignals(False)

    def group(v: QVBoxLayout, name: str) -> Rows:
        v.addSpacing(8)
        v.addWidget(label(name.upper(), "group"))
        v.addSpacing(2)
        rows = Rows()
        v.addWidget(rows)
        return rows

    class SettingsGrid(QWidget):
        """Reflow the existing settings sections as the window gets narrower."""

        def __init__(self, columns: list[QWidget]) -> None:
            super().__init__()
            self.setObjectName("page")
            self.columns = columns
            self.grid = QGridLayout(self)
            self.grid.setContentsMargins(20, 18, 20, 18)
            self.grid.setSpacing(14)
            self.per_row = 0
            self.column_containers: list[QWidget] = []
            self.arrange(1)

        def resizeEvent(self, event: object) -> None:
            width = max(col.minimumSizeHint().width() for col in self.columns)
            count = max(1, min(len(self.columns), (self.width() - 40 + 14) // (width + 14)))
            self.arrange(count)
            super().resizeEvent(event)

        def arrange(self, count: int) -> None:
            if count == self.per_row:
                return
            self.per_row = count
            for col in self.columns:
                col.setParent(self)
            for container in self.column_containers:
                self.grid.removeWidget(container)
                container.deleteLater()
            self.column_containers.clear()
            # Keep System just below the short Display section, rather than
            # waiting for the much taller Graphics section in the same row.
            groups = {
                1: [[0, 3, 1, 2]],
                2: [[0, 3], [1, 2]],
                3: [[0, 3], [1], [2]],
                4: [[0], [1], [2], [3]],
            }[count]
            for index, group_indices in enumerate(groups):
                container = QWidget()
                column = QVBoxLayout(container)
                column.setContentsMargins(0, 0, 0, 0)
                column.setSpacing(14)
                for group_index in group_indices:
                    column.addWidget(self.columns[group_index])
                column.addStretch(1)
                self.grid.addWidget(container, 0, index)
                self.column_containers.append(container)
            for index in range(len(self.columns)):
                self.grid.setColumnStretch(index, 1 if index < count else 0)

    class ReleaseListWorker(QThread):
        loaded = Signal(list)
        failed = Signal(str)

        def run(self) -> None:
            try:
                import updater

                self.loaded.emit(updater.all_releases())
            except Exception as exc:
                self.failed.emit(str(exc))

    class UpdateCheckWorker(QThread):
        found = Signal(dict)
        failed = Signal(str)

        def __init__(self, current: str) -> None:
            super().__init__()
            self.current = current

        def run(self) -> None:
            try:
                import updater

                rel = updater.latest()
                if updater.is_newer(self.current, rel["version"]):
                    self.found.emit(rel)
            except Exception as exc:
                self.failed.emit(str(exc))

    class UpdateInstallWorker(QThread):
        done = Signal(str)
        failed = Signal(str)

        def __init__(self, release: dict[str, str], target: str) -> None:
            super().__init__()
            self.release = release
            self.target = target

        def run(self) -> None:
            try:
                import updater

                updater.install(self.release, self.target)
                self.done.emit(self.release["version"])
            except Exception as exc:
                self.failed.emit(str(exc))

    class MainWindow(QMainWindow):
        def __init__(self) -> None:
            super().__init__()
            self.version = os.environ.get("LARP_VERSION", "dev")
            self.setWindowTitle(f"larp-xmem ({self.version})")
            self.resize(1320, 770)
            icon_path = HERE / "larp-xmem.svg"
            if icon_path.is_file():
                self.setWindowIcon(QIcon(str(icon_path)))

            self.cfg = LauncherConfig.load(CONFIG_PATH)
            if not self.cfg.resolution:
                screen = QApplication.primaryScreen()
                if screen is not None:
                    geo = screen.size()
                    dpr = screen.devicePixelRatio()
                    w = int(round(geo.width() * dpr))
                    h = int(round(geo.height() * dpr))
                    self.cfg.resolution = f"{w}x{h}" if w > 0 and h > 0 else "1920x1080"
                else:
                    self.cfg.resolution = "1920x1080"
            self.proc: QProcess | None = None
            self.log_filter = LogFilter()
            self._launch_after_setup = False
            self._stopping = False
            self._stop_tree: list[tuple[int, int]] = []
            self._stopped_exit_code: int | None = None
            self._session_start: float | None = None

            self.bg = Backdrop(self.cfg.game_exe)
            self.setCentralWidget(self.bg)
            root = QVBoxLayout(self.bg)
            root.setContentsMargins(0, 0, 0, 0)
            root.setSpacing(0)

            # Top navigation bar
            topbar = QWidget()
            top = QHBoxLayout(topbar)
            top.setContentsMargins(36, 18, 36, 12)
            brand = QVBoxLayout()
            brand.setSpacing(0)
            brand.addWidget(label("LARP XMEM", "wordmark"))
            brand.addWidget(label(f"LINUX  •  {self.version}", "wordmarksub"))
            top.addLayout(brand)
            top.addSpacing(32)

            self.nav_group = QButtonGroup(self)
            self.nav_group.setExclusive(True)
            self.stack = QStackedWidget()
            for idx, name in enumerate(["PLAY", "SETTINGS", "LIVE OUTPUT", "UPDATES", "MODS"]):
                btn = QPushButton(name)
                btn.setObjectName("nav")
                btn.setCheckable(True)
                btn.setCursor(Qt.PointingHandCursor)
                if idx == 0:
                    btn.setChecked(True)
                btn.clicked.connect(lambda _c, i=idx: self._switch_page(i))
                self.nav_group.addButton(btn, idx)
                top.addWidget(btn)
            top.addStretch(1)
            root.addWidget(topbar)

            div = QFrame()
            div.setObjectName("divider")
            root.addWidget(div)
            root.addWidget(self.stack, 1)

            # Page 0: Hero Play
            hero = QWidget()
            hero.setObjectName("page")
            hv = QVBoxLayout(hero)
            hv.setContentsMargins(56, 48, 56, 44)
            hv.setSpacing(14)
            hv.addStretch(2)
            self.hero_title = label("Ready to play", "herotitle")
            hv.addWidget(self.hero_title)

            self.chips_row = QHBoxLayout()
            self.chips_row.setSpacing(8)
            hv.addLayout(self.chips_row)
            hv.addSpacing(14)

            actions = QHBoxLayout()
            actions.setSpacing(12)
            self.play_btn = PlayStopButton()
            self.play_btn.clicked.connect(self._on_play_clicked)
            self.add_steam_btn = QPushButton("Add to Steam")
            self.add_steam_btn.setObjectName("ghost")
            self.add_steam_btn.setToolTip("Add a non-Steam shortcut with artwork from the selected game folder.")
            self.add_steam_btn.clicked.connect(self._add_to_steam)
            self.setup_btn = QPushButton("Run Setup")
            self.setup_btn.setObjectName("ghost")
            self.setup_btn.clicked.connect(self._run_setup)
            self.update_btn = QPushButton("Update Available")
            self.update_btn.setObjectName("ghost")
            self.update_btn.setVisible(False)
            self.update_btn.clicked.connect(self._install_update)
            actions.addWidget(self.add_steam_btn)
            actions.addWidget(self.setup_btn)
            actions.addWidget(self.update_btn)
            actions.addStretch(1)
            hv.addLayout(actions)

            self.status_lbl = label(f"Config: {CONFIG_PATH}", "status")
            self.progress = QProgressBar()
            self.progress.setRange(0, 0)
            self.progress.setTextVisible(False)
            self.progress.setVisible(False)
            self.stack.addWidget(hero)

            # Page 1: Display
            disp_area, dv = make_page("Display", "Monitor, resolution, HDR, frame-rate cap, and ultrawide HUD.")
            self.gpu_arch = detect_gpu_arch()
            self._fsr4_options = fsr4_model_options(self.gpu_arch)

            # Detect primary monitor refresh rate for default frame rate cap
            screen = QApplication.primaryScreen()
            mon_hz = int(round(screen.refreshRate())) if screen is not None else 0
            if not (30 <= mon_hz <= 360):
                mon_hz = 0
            if not self.cfg.frame_rate and mon_hz > 0:
                self.cfg.frame_rate = str(mon_hz)

            # Card 1: Display
            g_disp = group(dv, "Display")
            self.mon_cb = ComboBox()
            self.mon_cb.addItem("Auto (Primary)", "")
            primary_screen = QApplication.primaryScreen()
            screens = list(QApplication.screens())
            screens.sort(key=lambda s: (s != primary_screen, s.geometry().x(), s.geometry().y()))
            for idx, scr in enumerate(screens, start=1):
                geo = scr.geometry()
                dpr = scr.devicePixelRatio() or 1.0
                pw = int(round(geo.width() * dpr))
                ph = int(round(geo.height() * dpr))
                hz = int(round(scr.refreshRate()))
                name = scr.name() or f"Display {idx}"
                hz_part = f" @ {hz} Hz" if 30 <= hz <= 360 else ""
                prim_part = " [Primary]" if scr == primary_screen else ""
                self.mon_cb.addItem(f"{idx}: {name} ({pw}×{ph}{hz_part}){prim_part}", str(idx))
            if self.cfg.monitor and all(
                self.mon_cb.itemData(i) != self.cfg.monitor for i in range(self.mon_cb.count())
            ):
                self.mon_cb.addItem(f"Monitor {self.cfg.monitor}", self.cfg.monitor)
            mon_idx = next(
                (i for i in range(self.mon_cb.count()) if self.mon_cb.itemData(i) == self.cfg.monitor),
                0,
            )
            self.mon_cb.setCurrentIndex(mon_idx)
            self.mon_cb.currentIndexChanged.connect(self._on_setting_changed)
            g_disp.add("Monitor", "Display to open the game window on (primary first, then left-to-right).", self.mon_cb)

            self.res_cb = ComboBox()
            self.res_cb.setEditable(True)
            res_options = list(RESOLUTIONS)
            if self.cfg.resolution and self.cfg.resolution not in res_options:
                res_options.insert(0, self.cfg.resolution)
            self.res_cb.addItems(res_options)
            self.res_cb.setCurrentText(self.cfg.resolution)
            self.res_cb.currentTextChanged.connect(self._on_setting_changed)
            g_disp.add("Resolution", "Native 16:9, 21:9, or 32:9 output.", self.res_cb)

            self.mode_cb = ComboBox()
            for lbl, val in DISPLAY_MODES:
                self.mode_cb.addItem(lbl, val)
            m_idx = next((i for i, (_, v) in enumerate(DISPLAY_MODES) if v == self.cfg.display_mode), 0)
            self.mode_cb.setCurrentIndex(m_idx)
            self.mode_cb.currentIndexChanged.connect(self._on_setting_changed)
            g_disp.add("Display Mode", "Borderless, Fullscreen, or Windowed.", self.mode_cb)

            self.hdr_cb = ComboBox()
            for lbl, val in HDR_MODES:
                self.hdr_cb.addItem(lbl, val)
            h_idx = next((i for i, (_, v) in enumerate(HDR_MODES) if v == self.cfg.hdr), 0)
            self.hdr_cb.setCurrentIndex(h_idx)
            self.hdr_cb.currentIndexChanged.connect(self._on_setting_changed)
            g_disp.add("HDR10 Output", "HDR10 on capable Wayland displays.", self.hdr_cb)

            self.cap_cb = ComboBox()
            cap_choices: list[tuple[str, str]] = []
            if mon_hz > 0:
                cap_choices.append((f"Monitor ({mon_hz} Hz)", str(mon_hz)))
            for lbl, val in FRAME_CAPS:
                if val and val == str(mon_hz):
                    continue
                cap_choices.append((lbl, val))
            if self.cfg.frame_rate and all(v != self.cfg.frame_rate for _, v in cap_choices):
                cap_choices.insert(0, (f"{self.cfg.frame_rate} FPS", self.cfg.frame_rate))
            for lbl, val in cap_choices:
                self.cap_cb.addItem(lbl, val)
            cap_idx = next((i for i, (_, v) in enumerate(cap_choices) if v == self.cfg.frame_rate), 0)
            self.cap_cb.setCurrentIndex(cap_idx)
            self.cap_cb.currentIndexChanged.connect(self._on_setting_changed)
            g_disp.add("Frame Rate Cap", "Defaults to your monitor's refresh rate.", self.cap_cb)

            # Card 2: Ultrawide HUD — shown only when an ultrawide resolution (> 16:9) is selected
            self.uw_section = QWidget()
            uw_v = QVBoxLayout(self.uw_section)
            uw_v.setContentsMargins(0, 0, 0, 0)
            uw_v.setSpacing(6)
            g_uw = group(uw_v, "Ultrawide HUD")
            self.uw_hud_cb = ComboBox()
            for lbl, val in ULTRAWIDE_HUD_MODES:
                self.uw_hud_cb.addItem(lbl, val)
            uw_idx = next((i for i, (_, v) in enumerate(ULTRAWIDE_HUD_MODES) if v == self.cfg.ultrawide_hud), 0)
            self.uw_hud_cb.setCurrentIndex(uw_idx)
            self.uw_hud_cb.currentIndexChanged.connect(self._on_setting_changed)
            g_uw.add("Ultrawide HUD", "Expands HUD, pause menu, and map while keeping loading screens 16:9.", self.uw_hud_cb)

            self.hud_place_cb = ComboBox()
            for lbl, val in HUD_PLACEMENTS:
                self.hud_place_cb.addItem(lbl, val)
            hp_idx = next((i for i, (_, v) in enumerate(HUD_PLACEMENTS) if v == self.cfg.hud_placement), 0)
            self.hud_place_cb.setCurrentIndex(hp_idx)
            self.hud_place_cb.currentIndexChanged.connect(self._on_setting_changed)
            g_uw.add("HUD Placement", "Push HUD elements to screen edges or keep centered.", self.hud_place_cb)

            self.hud_scale_cb = ComboBox()
            self.hud_scale_cb.addItems(HUD_SCALES)
            self.hud_scale_cb.setCurrentText(self.cfg.hud_scale if self.cfg.hud_scale in HUD_SCALES else "100%")
            self.hud_scale_cb.currentTextChanged.connect(self._on_setting_changed)
            g_uw.add("HUD Scale", "Scale HUD size on ultrawide displays.", self.hud_scale_cb)
            dv.addWidget(self.uw_section)
            dv.addStretch(1)

            # Page 2: Graphics
            gfx_area, gv = make_page("Graphics", "Upscaling, frame generation, ray tracing & quality presets, and memory.")

            # Card 0: what DLSS / D4R can run on this GPU, checked before the game starts
            self.g_support = group(gv, "DLSS / D4R Support on This PC")
            arch_names = {
                "rdna4": "AMD RX 9000 (RDNA4): native FP8",
                "rdna3": "AMD RX 7000 (RDNA3): no FP8, emulated on 16-bit WMMA",
                "rdna2": "AMD RX 6000 (RDNA2): D4R experimental, no matrix units (d4r's Vulkan engine on v_dot2)",
                "nvidia": "NVIDIA GeForce: native DLSS",
            }
            self.g_support.add(
                "Graphics card", "", label(arch_names.get(self.gpu_arch, "Not supported by D4R"), "rowdesc", True), stacked=True
            )
            verdicts = {"yes": "Supported", "slower": "Supported, slower", "no": "Not supported"}
            for feature, verdict, how in d4r_support(self.gpu_arch):
                self.g_support.add(feature, how, label(verdicts[verdict], "rowdesc"), note=how)
            self.d4r_state_lbl = label("", "rowdesc", True)
            self.d4r_state_row = self.g_support.add("D4R runtime", "", self.d4r_state_lbl, stacked=True)
            self.g_support.set_row_visible(self.d4r_state_row, self.gpu_arch in D4R_ARCHES)

            # Card 1: Upscaling & Frame Generation
            self.g_up = group(gv, "Upscaling & Frame Generation")
            self._up_options = upscaler_options(self.gpu_arch)
            self.up_cb = ComboBox()
            for lbl, val in self._up_options:
                self.up_cb.addItem(lbl, val)
            up_idx = next((i for i, (_, v) in enumerate(self._up_options) if v == self.cfg.upscaler), 0)
            self.up_cb.setCurrentIndex(up_idx)
            self.up_cb.currentIndexChanged.connect(self._on_setting_changed)
            self.g_up.add("Upscaler", "PC upscaler replacement, or Game Default (built-in console upscaler/TAA).", self.up_cb)

            self.scale_cb = ComboBox()
            self.scale_cb.addItems(SCALES)
            self.scale_cb.setCurrentText(self.cfg.upscaler_scale)
            self.scale_cb.currentTextChanged.connect(self._on_setting_changed)
            self.scale_row = self.g_up.add("Upscaler Quality", "Higher quality is sharper; Balanced/Performance boosts FPS.", self.scale_cb)

            self.dlss_preset_cb = ComboBox()
            for lbl, val in DLSS_PRESETS:
                self.dlss_preset_cb.addItem(lbl, val)
            want_preset = self.cfg.dlss_preset or default_dlss_preset(self.gpu_arch)
            dp_idx = next((i for i, (_, v) in enumerate(DLSS_PRESETS) if v == want_preset), 2)
            self.dlss_preset_cb.setCurrentIndex(dp_idx)
            self.dlss_preset_cb.currentIndexChanged.connect(self._on_setting_changed)
            self.dlss_preset_row = self.g_up.add(
                "DLSS Preset",
                "NVIDIA's model under DLSS and D4R: K is DLSS 4, M and L are DLSS 4.5, E is DLSS 3. Also in the game's menu (F10).",
                self.dlss_preset_cb,
            )
            self.dlss_preset_info = label("", "rowdesc", True)
            self.dlss_preset_info_row = self.g_up.add("Preset in use", "", self.dlss_preset_info, stacked=True)

            self.fsr4_model_cb = ComboBox()
            for lbl, val in self._fsr4_options:
                self.fsr4_model_cb.addItem(lbl, val)
            default_model = "fp8" if self.gpu_arch == "rdna4" else "off"
            cur_model = self.cfg.fsr4_model or default_model
            fm_idx = next((i for i, (_, v) in enumerate(self._fsr4_options) if v == cur_model), 0)
            if self._fsr4_options:
                self.fsr4_model_cb.setCurrentIndex(fm_idx)
            self.fsr4_model_cb.currentIndexChanged.connect(self._on_setting_changed)
            self.fsr4_model_row = self.g_up.add("FSR Version", "Choose FSR 4 precision model or FSR 3.1.", self.fsr4_model_cb)

            self.mip_bias_cb = ComboBox()
            for lbl, val in MIP_BIAS_MODES:
                self.mip_bias_cb.addItem(lbl, val)
            if self.cfg.mip_bias and all(v != self.cfg.mip_bias for _, v in MIP_BIAS_MODES):
                self.mip_bias_cb.addItem(f"Custom ({self.cfg.mip_bias})", self.cfg.mip_bias)
            mb_idx = next(
                (i for i in range(self.mip_bias_cb.count()) if self.mip_bias_cb.itemData(i) == self.cfg.mip_bias),
                0,
            )
            self.mip_bias_cb.setCurrentIndex(mb_idx)
            self.mip_bias_cb.currentIndexChanged.connect(self._on_setting_changed)
            self.mip_bias_row = self.g_up.add(
                "Texture Sharpness",
                "Keeps roads, signs, and textures crisp while upscaling. Use Soft if fences shimmer.",
                self.mip_bias_cb,
            )

            self.sharp_cb = ComboBox()
            for lbl, val in SHARPENING_MODES:
                self.sharp_cb.addItem(lbl, val)
            if self.cfg.sharpening and all(v != self.cfg.sharpening for _, v in SHARPENING_MODES):
                self.sharp_cb.addItem(self.cfg.sharpening, self.cfg.sharpening)
            sh_idx = next(
                (i for i in range(self.sharp_cb.count()) if self.sharp_cb.itemData(i) == self.cfg.sharpening),
                0,
            )
            self.sharp_cb.setCurrentIndex(sh_idx)
            self.sharp_cb.currentIndexChanged.connect(self._on_setting_changed)
            self.sharp_row = self.g_up.add(
                "Upscaler Sharpening",
                "Built-in FSR/DLSS sharpening (0.2–0.4 is ideal; also adjustable live in F10).",
                self.sharp_cb,
            )

            self.fg_cb = ComboBox()
            self._fg_modes = fg_mode_options(self.gpu_arch, self.cfg.frame_generator or "auto")
            self.fg_cb.addItems(self._fg_modes)
            self.fg_cb.setCurrentText(self.cfg.frame_gen if self.cfg.frame_gen in self._fg_modes else self._fg_modes[0])
            self.fg_cb.currentTextChanged.connect(self._on_setting_changed)
            self.g_up.add("Frame Generation", "Interpolated frames multiplier.", self.fg_cb)

            self._fg_gen_options = fg_generator_options(self.gpu_arch)
            self.fg_gen_cb = ComboBox()
            for lbl, val in self._fg_gen_options:
                self.fg_gen_cb.addItem(lbl, val)
            gen_val = self.cfg.frame_generator or "auto"
            gen_idx = next((i for i, (_, v) in enumerate(self._fg_gen_options) if v == gen_val), 0)
            self.fg_gen_cb.setCurrentIndex(gen_idx)
            self.fg_gen_cb.currentIndexChanged.connect(self._on_setting_changed)
            self.fg_gen_row = self.g_up.add("Frame Generator", "Backend used for frame generation.", self.fg_gen_cb)

            self.fsr_fg_ver_cb = ComboBox()
            for lbl, val in FSR_FG_VERSIONS:
                self.fsr_fg_ver_cb.addItem(lbl, val)
            if self.cfg.fsr_fg_version and all(v != self.cfg.fsr_fg_version for _, v in FSR_FG_VERSIONS):
                self.fsr_fg_ver_cb.addItem(f"Custom ({self.cfg.fsr_fg_version})", self.cfg.fsr_fg_version)
            fg_idx = next(
                (i for i in range(self.fsr_fg_ver_cb.count()) if self.fsr_fg_ver_cb.itemData(i) == self.cfg.fsr_fg_version),
                0,
            )
            self.fsr_fg_ver_cb.setCurrentIndex(fg_idx)
            self.fsr_fg_ver_cb.currentIndexChanged.connect(self._on_setting_changed)
            self.fsr_fg_ver_row = self.g_up.add("FSR FG Version", "Pin FSR frame generation version (3.1 or 4.0).", self.fsr_fg_ver_cb)

            self._ll_options = low_latency_options(
                self.gpu_arch,
                self.cfg.frame_generator or "auto",
                self.cfg.frame_gen != "off",
            )
            self.low_latency_cb = ComboBox()
            for lbl, val in self._ll_options:
                self.low_latency_cb.addItem(lbl, val)
            ll_val = self.cfg.low_latency or "auto"
            ll_idx = next((i for i, (_, v) in enumerate(self._ll_options) if v == ll_val), 0)
            self.low_latency_cb.setCurrentIndex(ll_idx)
            self.low_latency_cb.currentIndexChanged.connect(self._on_setting_changed)
            self.low_latency_row = self.g_up.add(
                "Low Latency",
                "Pre-tick latency reduction (LARP_REFLEX / LARP_LOW_LATENCY). Auto picks the best backend for your GPU & Frame Generator.",
                self.low_latency_cb,
            )

            # Card 2: Ray Tracing & Quality (writes to settings.ini)
            quality_area, qv = make_page("Quality", "Ray tracing, post-processing, camera, and game profile.")
            g_rt = group(qv, "Ray Tracing & Quality")
            self._title_rt_vals = read_title_settings(self.cfg.larp_home)
            preset_choices = [(lbl, pid) for lbl, pid, _ in GRAPHICS_PRESETS]
            cur_preset = match_graphics_preset(self._title_rt_vals)
            self.preset_slider = SteppedSlider(preset_choices, cur_preset if cur_preset != "custom" else "balanced")
            if cur_preset == "custom":
                self.preset_slider.set_custom_label("Custom")
            self.preset_slider.slider.valueChanged.connect(self._on_preset_changed)
            g_rt.add(
                "Performance Preset",
                "Left = highest FPS (Light RT), Right = Console Default (stock Series X / S). Saved to settings.ini.",
                self.preset_slider,
            )
            self.rt_sliders: dict[str, SteppedSlider | ChoiceControl] = {}
            for key, lbl, desc, choices in TITLE_RT_KEYS:
                cur_val = self._title_rt_vals.get(key, "default")
                if choices is RT_SWITCH_CHOICES:
                    sl = ChoiceControl(choices, cur_val)
                    sl.currentIndexChanged.connect(self._on_rt_setting_changed)
                else:
                    sl = SteppedSlider(choices, cur_val)
                    sl.slider.valueChanged.connect(self._on_rt_setting_changed)
                self.rt_sliders[key] = sl
                g_rt.add(lbl, desc, sl)

            # Card 3: Post-FX & Camera FOV (writes to settings.ini [picture])
            g_fx = group(qv, "Post-FX & Camera (FOV)")
            self.picture_sliders: dict[str, SteppedSlider | EffectSwitch] = {}
            for key, lbl, desc, choices in TITLE_POSTFX_KEYS:
                cur_val = self._title_rt_vals.get(key, "default")
                switch = EffectSwitch(cur_val, title_default_unknown=key == "motion_blur")
                switch.toggled.connect(self._on_picture_setting_changed)
                self.picture_sliders[key] = switch
                default_note = "Console default: on." if key != "motion_blur" else "Console default: controlled by the game."
                g_fx.add(lbl, f"{desc} {default_note}", switch, note=default_note)
            for key, lbl, desc, choices in TITLE_FOV_KEYS:
                cur_val = self._title_rt_vals.get(key, "default")
                sl = SteppedSlider(choices, cur_val)
                sl.slider.valueChanged.connect(self._on_picture_setting_changed)
                self.picture_sliders[key] = sl
                g_fx.add(lbl, desc, sl)

            # Card 3: Memory & Controls
            g_qual = group(qv, "Memory & Controls")
            self.console_cb = ComboBox()
            for lbl, val in CONSOLE_PROFILES:
                self.console_cb.addItem(lbl, val)
            c_idx = next((i for i, (_, v) in enumerate(CONSOLE_PROFILES) if v == self.cfg.console), 0)
            self.console_cb.setCurrentIndex(c_idx)
            self.console_cb.currentIndexChanged.connect(self._on_setting_changed)
            g_qual.add("Console Profile", "Series X (full RT & ultrawide HUD) or Series S (lighter RT/VRAM).", self.console_cb)

            self.tex_cb = ComboBox()
            self.tex_cb.addItems(TEX_DETAILS)
            self.tex_cb.setCurrentText(self.cfg.texture_detail)
            self.tex_cb.currentTextChanged.connect(self._on_setting_changed)
            g_qual.add("Texture Detail", "Lower by 1 level to save 1.5–3 GB VRAM.", self.tex_cb)

            self.budget_cb = ComboBox()
            self.budget_cb.setEditable(True)
            self.budget_cb.addItems(STREAM_BUDGETS)
            self.budget_cb.setCurrentText(self.cfg.stream_budget)
            self.budget_cb.currentTextChanged.connect(self._on_setting_changed)
            g_qual.add("Stream Budget (MB)", "Caps streamed texture VRAM.", self.budget_cb)

            self.prompts_cb = ComboBox()
            for lbl, val in PROMPT_STYLES:
                self.prompts_cb.addItem(lbl, val)
            p_idx = next((i for i, (_, v) in enumerate(PROMPT_STYLES) if v == self.cfg.prompts), 0)
            self.prompts_cb.setCurrentIndex(p_idx)
            self.prompts_cb.currentIndexChanged.connect(self._on_setting_changed)
            g_qual.add("Button Prompts", "In-game controller / keyboard icon style.", self.prompts_cb)

            # Card: DLC & Add-ons (offline store allowlist, LARP_OWNED_DURABLES)
            g_dlc = group(qv, "DLC & Add-ons")
            self.dlc_cbs: dict[str, QCheckBox] = {}
            for dlc_label, store_id in DLC_ADDONS:
                cb = QCheckBox("Owned")
                cb.setCursor(Qt.PointingHandCursor)
                cb.setChecked(store_id in self.cfg.owned_durables)
                cb.stateChanged.connect(self._on_setting_changed)
                self.dlc_cbs[store_id] = cb
                g_dlc.add(
                    dlc_label,
                    f"Report this add-on ({store_id}) as owned. Read at game start; restart before loading a save that uses it.",
                    cb,
                    note=f"Store ID: {store_id}  •  Applies on next launch",
                )

            self._sync_contextual_visibility()
            gv.addStretch(1)
            qv.addStretch(1)

            # Page 2: System
            log_area, lv = make_page("System", "Game & runtime locations, Proton selection, setup repair, and live console.")
            p_paths = group(lv, "Game & Runtime")

            game_wrap = QWidget()
            gh = QHBoxLayout(game_wrap)
            gh.setContentsMargins(0, 0, 0, 0)
            self.game_edit = QLineEdit(self.cfg.game_exe)
            self.game_edit.setMinimumWidth(100)
            self.game_edit.textChanged.connect(self._on_game_changed)
            browse_btn = QPushButton("Browse…")
            browse_btn.setObjectName("ghost")
            browse_btn.clicked.connect(self._browse_game)
            gh.addWidget(self.game_edit)
            gh.addWidget(browse_btn)
            p_paths.add("Game Executable", "Path to your Xbox Series title executable (also loads backdrop art).", game_wrap, stacked=True)

            home_wrap = QWidget()
            hh = QHBoxLayout(home_wrap)
            hh.setContentsMargins(0, 0, 0, 0)
            self.home_edit = QLineEdit(self.cfg.larp_home)
            self.home_edit.setMinimumWidth(100)
            self.home_edit.textChanged.connect(self._on_home_changed)
            home_browse = QPushButton("Browse…")
            home_browse.setObjectName("ghost")
            home_browse.clicked.connect(self._browse_home)
            hh.addWidget(self.home_edit)
            hh.addWidget(home_browse)
            p_paths.add("Runtime Home (LARP_HOME)", "Prefix, shader cache, and play.log folder.", home_wrap, stacked=True)

            proton_wrap = QWidget()
            ph = QHBoxLayout(proton_wrap)
            ph.setContentsMargins(0, 0, 0, 0)
            self.proton_cb = ComboBox()
            self.proton_cb.setMinimumWidth(100)
            self._populate_protons(self.cfg.proton_path)
            self.proton_cb.currentIndexChanged.connect(self._on_setting_changed)
            proton_browse = QPushButton("Custom…")
            proton_browse.setObjectName("ghost")
            proton_browse.clicked.connect(self._browse_proton)
            ph.addWidget(self.proton_cb)
            ph.addWidget(proton_browse)
            p_paths.add("Proton Build", "GE-Proton recommended (auto-selected when found); pick any build or Custom…", proton_wrap, stacked=True)

            p_saves = group(lv, "Save Data")
            saves_wrap = QWidget()
            sh = QHBoxLayout(saves_wrap)
            sh.setContentsMargins(0, 0, 0, 0)
            sh.setSpacing(8)
            self.save_backup_btn = QPushButton("Backup (.zip)…")
            self.save_backup_btn.setObjectName("ghost")
            self.save_backup_btn.setToolTip("Archive saves/ and storage/ to a .zip file in a folder you choose.")
            self.save_backup_btn.clicked.connect(self._backup_saves)
            self.save_import_zip_btn = QPushButton("Import .zip…")
            self.save_import_zip_btn.setObjectName("ghost")
            self.save_import_zip_btn.setToolTip("Import saves/ and storage/ from a backup .zip (keeps settings.ini untouched).")
            self.save_import_zip_btn.clicked.connect(self._import_saves_zip)
            self.save_import_dir_btn = QPushButton("Import Folder…")
            self.save_import_dir_btn.setObjectName("ghost")
            self.save_import_dir_btn.setToolTip("Import saves/ and storage/ from an existing folder (keeps settings.ini untouched).")
            self.save_import_dir_btn.clicked.connect(self._import_saves_dir)
            self.save_open_btn = QPushButton("Open Folder")
            self.save_open_btn.setObjectName("ghost")
            self.save_open_btn.setToolTip("Open the save data directory in your file manager.")
            self.save_open_btn.clicked.connect(self._open_saves_dir)
            self.save_delete_btn = QPushButton("Delete…")
            self.save_delete_btn.setObjectName("ghost")
            self.save_delete_btn.setToolTip("Delete saves/ and storage/ after confirmation (keeps settings.ini untouched).")
            self.save_delete_btn.clicked.connect(self._delete_saves)
            sh.addWidget(self.save_open_btn)
            sh.addWidget(self.save_backup_btn)
            sh.addWidget(self.save_import_zip_btn)
            sh.addWidget(self.save_import_dir_btn)
            sh.addWidget(self.save_delete_btn)
            sh.addStretch(1)
            self.save_info_lbl = label("", "sub")
            self.save_info_lbl.setWordWrap(True)
            saves_box = QWidget()
            sv = QVBoxLayout(saves_box)
            sv.setContentsMargins(0, 0, 0, 0)
            sv.setSpacing(6)
            sv.addWidget(self.save_info_lbl)
            sv.addWidget(saves_wrap)
            p_saves.add("Save Files", "Backup, import, or delete your saves/ and storage/ folders (settings.ini is never overwritten).", saves_box, stacked=True)

            # System wrappers (only shown for tools detected on PATH)
            import shutil

            self.mangohud_cb: QCheckBox | None = None
            self.gamemode_cb: QCheckBox | None = None
            self.gameperf_cb: QCheckBox | None = None
            self.gamescope_cb: QCheckBox | None = None
            self.gamescope_args_edit: QLineEdit | None = None
            self.gamescope_args_row: QWidget | None = None
            self.p_wrap_group: Rows | None = None
            has_mh = shutil.which("mangohud") is not None
            has_gm = shutil.which("gamemoderun") is not None
            has_gp = shutil.which("game-performance") is not None
            has_gs = shutil.which("gamescope") is not None
            if has_mh or has_gm or has_gp or has_gs:
                p_wrap = group(lv, "Launch Wrappers")
                self.p_wrap_group = p_wrap
                if has_gs:
                    self.gamescope_cb = QCheckBox("Enable")
                    self.gamescope_cb.setChecked(self.cfg.gamescope)
                    self.gamescope_cb.stateChanged.connect(self._on_setting_changed)
                    p_wrap.add(
                        "Gamescope",
                        "Wrap in Gamescope with --adaptive-sync --immediate-flips (prevents FG ghosting) and matches Resolution.",
                        self.gamescope_cb,
                    )
                    self.gamescope_args_edit = QLineEdit(self.cfg.gamescope_args)
                    self.gamescope_args_edit.setPlaceholderText("e.g. -W 2560 -H 1440 --mangoapp")
                    self.gamescope_args_edit.textChanged.connect(self._on_setting_changed)
                    self.gamescope_args_row = p_wrap.add(
                        "Gamescope Flags",
                        "Extra flags passed to gamescope before -- (e.g. output size -W/-H).",
                        self.gamescope_args_edit,
                    )
                if has_mh:
                    self.mangohud_cb = QCheckBox("Enable")
                    self.mangohud_cb.setChecked(self.cfg.mangohud)
                    self.mangohud_cb.stateChanged.connect(self._on_setting_changed)
                    p_wrap.add("MangoHud", "Wrap launch with mangohud for FPS / frametime overlay.", self.mangohud_cb)
                if has_gm:
                    self.gamemode_cb = QCheckBox("Enable")
                    self.gamemode_cb.setChecked(self.cfg.gamemode)
                    self.gamemode_cb.stateChanged.connect(self._on_setting_changed)
                    p_wrap.add("GameMode (gamemoderun)", "Request Feral GameMode CPU governor & I/O priority.", self.gamemode_cb)
                if has_gp:
                    self.gameperf_cb = QCheckBox("Enable")
                    self.gameperf_cb.setChecked(self.cfg.game_performance)
                    self.gameperf_cb.stateChanged.connect(self._on_setting_changed)
                    p_wrap.add("CachyOS game-performance", "Switch power-profiles-daemon to performance mode while running.", self.gameperf_cb)

            lv.addSpacing(8)
            lv.addWidget(label("ENVIRONMENT OVERRIDES", "group"))
            self.env_edit = QPlainTextEdit()
            self.env_edit.setPlaceholderText("# One KEY=VALUE per line (overrides launcher settings & defaults)\n# Example: LARP_RECOMP=0\n# Example: MANGOHUD=1")
            self.env_edit.setPlainText(self.cfg.overrides_text())
            self.env_edit.setFixedHeight(86)
            self.env_edit.textChanged.connect(self._on_setting_changed)
            lv.addWidget(self.env_edit)

            save_row = QHBoxLayout()
            self.repair_btn = QPushButton("Repair Setup")
            self.repair_btn.setObjectName("ghost")
            self.repair_btn.clicked.connect(self._run_setup)
            save_row.addWidget(self.repair_btn)

            self.reset_defaults_btn = QPushButton("Reset Defaults")
            self.reset_defaults_btn.setObjectName("ghost")
            self.reset_defaults_btn.setToolTip("Restore recommended larp-xmem defaults (keeps your game path & display settings).")
            self.reset_defaults_btn.clicked.connect(self._reset_defaults_clicked)
            save_row.addWidget(self.reset_defaults_btn)

            self.remove_steam_btn = QPushButton("Remove from Steam")
            self.remove_steam_btn.setObjectName("ghost")
            self.remove_steam_btn.setToolTip("Remove the non-Steam shortcut and its grid artwork from Steam.")
            self.remove_steam_btn.setVisible(False)
            self.remove_steam_btn.clicked.connect(self._remove_from_steam)
            save_row.addWidget(self.remove_steam_btn)
            save_row.addStretch(1)
            lv.addLayout(save_row)

            self.log_view = QPlainTextEdit()
            self.log_view.setReadOnly(True)
            self.log_view.setMinimumHeight(200)
            self.log_view.setMaximumBlockCount(5000)
            settings = QScrollArea()
            settings.setWidgetResizable(True)
            settings.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            settings.setWidget(SettingsGrid([disp_area.takeWidget(), gfx_area.takeWidget(), quality_area.takeWidget(), log_area.takeWidget()]))
            self.stack.addWidget(settings)

            output = QWidget()
            output.setObjectName("page")
            output_layout = QVBoxLayout(output)
            output_layout.setContentsMargins(20, 18, 20, 18)
            output_layout.addWidget(self.log_view, 1)
            output_actions = QHBoxLayout()
            output_actions.addStretch(1)
            copy_btn = QPushButton("Copy")
            copy_btn.setObjectName("ghost")
            copy_btn.clicked.connect(lambda: QApplication.clipboard().setText(self.log_view.toPlainText()))
            clear_btn = QPushButton("Clear")
            clear_btn.setObjectName("ghost")
            clear_btn.clicked.connect(self.log_view.clear)
            output_actions.addWidget(copy_btn)
            output_actions.addWidget(clear_btn)
            output_layout.addLayout(output_actions)
            self.stack.addWidget(output)

            updates_scroll = QScrollArea()
            updates_scroll.setWidgetResizable(True)
            updates_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            updates_page = QWidget()
            updates_page.setObjectName("page")
            uv = QVBoxLayout(updates_page)
            uv.setContentsMargins(32, 28, 32, 32)
            uv.setSpacing(16)
            hero = QFrame()
            hero.setObjectName("updatesHero")
            hero_layout = QVBoxLayout(hero)
            hero_layout.setContentsMargins(24, 22, 24, 22)
            hero_layout.setSpacing(6)
            hero_layout.addWidget(label("LAUNCHER / UPDATES", "updatesEyebrow"))
            self.updates_hero_status = label("Checking for updates…", "updatesTitle")
            hero_layout.addWidget(self.updates_hero_status)
            hero_layout.addWidget(label("Discover the latest release or explore previous versions.", "updatesDescription", True))
            hero_layout.addSpacing(12)
            hero_layout.addWidget(label("INSTALLED VERSION", "updatesEyebrow"))
            hero_layout.addWidget(label(self.version, "updatesVersion"))
            appimage_mode = bool(os.environ.get("APPIMAGE"))
            mode_note = (
                "AppImage · Updates can be installed here"
                if appimage_mode
                else "Running from source · Use the AppImage to switch versions here"
            )
            hero_layout.addWidget(label(mode_note, "updatesMode", True))
            uv.addWidget(hero)
            upd_bar = QHBoxLayout()
            section = QVBoxLayout()
            section.setSpacing(4)
            section.addWidget(label("Available versions", "updatesSection"))
            self.updates_status_lbl = label("Loading available versions…", "updatesStatus", True)
            section.addWidget(self.updates_status_lbl)
            self.updates_refresh_btn = QPushButton("Check for Updates")
            self.updates_refresh_btn.setObjectName("ghost")
            self.updates_refresh_btn.clicked.connect(self._load_releases)
            upd_bar.addLayout(section, 1)
            upd_bar.addWidget(self.updates_refresh_btn)
            uv.addLayout(upd_bar)
            self.updates_list_box = QWidget()
            self.updates_list_layout = QVBoxLayout(self.updates_list_box)
            self.updates_list_layout.setContentsMargins(0, 4, 0, 0)
            self.updates_list_layout.setSpacing(10)
            uv.addWidget(self.updates_list_box)
            uv.addStretch(1)
            updates_scroll.setWidget(updates_page)
            self.stack.addWidget(updates_scroll)
            self._releases_loaded = False
            self._release_action_btns: list[QPushButton] = []

            # Page 4: Mods
            mods_area, mv = make_page("Mods", "Install and manage plugins that larp.exe auto-loads on launch.")
            mods_bar = QHBoxLayout()
            mods_bar.setSpacing(8)
            self.install_mod_btn = QPushButton("Install Mod (.zip / .dll)…")
            self.install_mod_btn.setObjectName("ghost")
            self.install_mod_btn.clicked.connect(self._install_mod)
            self.open_plugins_btn = QPushButton("Open Plugins Folder")
            self.open_plugins_btn.setObjectName("ghost")
            self.open_plugins_btn.clicked.connect(self._open_plugins_folder)
            self.refresh_mods_btn = QPushButton("Refresh")
            self.refresh_mods_btn.setObjectName("ghost")
            self.refresh_mods_btn.clicked.connect(self._refresh_mods)
            mods_bar.addWidget(self.install_mod_btn)
            mods_bar.addWidget(self.open_plugins_btn)
            mods_bar.addWidget(self.refresh_mods_btn)
            mods_bar.addStretch(1)
            mv.addLayout(mods_bar)
            self.mods_path_lbl = label("", "pagesub", True)
            mv.addWidget(self.mods_path_lbl)
            self.mods_list_box = QWidget()
            self.mods_list_box.setObjectName("page")
            self.mods_list_layout = QVBoxLayout(self.mods_list_box)
            self.mods_list_layout.setContentsMargins(0, 4, 0, 0)
            self.mods_list_layout.setSpacing(8)
            mv.addWidget(self.mods_list_box)
            mv.addStretch(1)
            self.stack.addWidget(mods_area)

            footer = QFrame()
            footer.setObjectName("footer")
            footer_layout = QVBoxLayout(footer)
            footer_layout.setContentsMargins(24, 0, 20, 12)
            footer_layout.addWidget(self.progress)
            footer_row = QHBoxLayout()
            footer_row.addWidget(self.status_lbl, 1, Qt.AlignBottom | Qt.AlignLeft)
            play_col = QVBoxLayout()
            play_col.setContentsMargins(0, 0, 0, 0)
            play_col.setSpacing(6)
            self.playtime_lbl = label("", "playtime")
            self.playtime_lbl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            play_col.addWidget(self.playtime_lbl)
            play_col.addWidget(self.play_btn)
            footer_row.addLayout(play_col)
            footer_layout.addLayout(footer_row)
            root.addWidget(footer)

            self._ready_for_autosave = True
            self._pending_update: dict[str, str] | None = None
            self._sync_chips()
            self._sync_setup_state()
            self._refresh_save_summary()
            self._refresh_mods()
            self._update_playtime_label()
            self._sync_steam_btn()
            self._check_updates()
            self._external_running = False
            self._session_timer = QTimer(self)
            self._session_timer.timeout.connect(self._sync_external_session)
            self._session_timer.start(2000)
            self._sync_external_session()
            QTimer.singleShot(200, self._check_non_default_settings)

        def _check_non_default_settings(self) -> None:
            if not CONFIG_PATH.is_file():
                return
            diffs = detect_non_default_settings(self.cfg, CONFIG_PATH)
            if not diffs:
                return
            preview = "\n".join(f"  • {d}" for d in diffs[:10])
            if len(diffs) > 10:
                preview += f"\n  … and {len(diffs) - 10} more"
            reply = QMessageBox.warning(
                self,
                "Non-default settings detected",
                "Your linux.env contains settings that differ from larp-xmem's recommended defaults "
                "(for example from another fork or older config):\n\n"
                f"{preview}\n\n"
                "Recreate linux.env with larp-xmem defaults?\n"
                "(Your game path, runtime home, Proton build, and display preferences will be kept, "
                "and the old file will be backed up to linux.env.bak.)",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.Yes,
            )
            if reply == QMessageBox.Yes:
                self._apply_xmem_defaults()

        def _reset_defaults_clicked(self) -> None:
            reply = QMessageBox.question(
                self,
                "Reset to larp-xmem Defaults",
                "Clear custom/foreign environment variables and restore larp-xmem's recommended defaults?\n"
                "(Your game path, runtime home, Proton build, and display settings will be kept.)",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.Yes,
            )
            if reply == QMessageBox.Yes:
                self._apply_xmem_defaults()

        def _apply_xmem_defaults(self) -> None:
            import shutil

            if CONFIG_PATH.is_file():
                shutil.copy2(CONFIG_PATH, CONFIG_PATH.with_suffix(".env.bak"))
            self._ready_for_autosave = False
            self.cfg.reset_to_xmem_defaults()
            self.env_edit.setPlainText("")
            self._ready_for_autosave = True
            self._collect_cfg().save(CONFIG_PATH)
            self.status_lbl.setText(f"Restored larp-xmem defaults  •  Backup: {CONFIG_PATH.name}.bak")

        def _check_updates(self) -> None:
            self._load_releases()
            if not os.environ.get("APPIMAGE") or self.version in ("", "dev"):
                return
            self._upd_check = UpdateCheckWorker(self.version)
            self._upd_check.found.connect(self._on_update_found)
            self._upd_check.failed.connect(self._on_update_check_failed)
            self._upd_check.start()

        def _load_releases(self) -> None:
            if hasattr(self, "_rel_worker") and self._rel_worker is not None and self._rel_worker.isRunning():
                return
            self.updates_refresh_btn.setEnabled(False)
            self.updates_status_lbl.setText("Fetching releases from Cloudflare R2…")
            self.updates_hero_status.setText("Checking for updates…")
            self._rel_worker = ReleaseListWorker()
            self._rel_worker.loaded.connect(self._on_releases_loaded)
            self._rel_worker.failed.connect(self._on_releases_failed)
            self._rel_worker.start()

        def _on_releases_failed(self, err: str) -> None:
            self.updates_refresh_btn.setEnabled(True)
            self.updates_status_lbl.setText(f"Could not load releases: {err}")
            self.updates_hero_status.setText("Unable to check for updates")

        def _clear_releases_list(self) -> None:
            self._release_action_btns.clear()
            while self.updates_list_layout.count():
                item = self.updates_list_layout.takeAt(0)
                w = item.widget()
                if w is not None:
                    w.deleteLater()

        def _on_releases_loaded(self, releases: list[dict[str, str]]) -> None:
            import updater

            self._releases_loaded = True
            self.updates_refresh_btn.setEnabled(True)
            self._clear_releases_list()
            if not releases:
                self.updates_hero_status.setText("No releases available")
                self.updates_status_lbl.setText("No published releases found.")
                return
            latest_ver = releases[0]["version"]
            if updater.is_newer(self.version, latest_ver):
                self.updates_hero_status.setText("Update available")
                self.updates_status_lbl.setText(f"Update available: {latest_ver}  •  {len(releases)} versions listed")
                if self.stack.currentIndex() != 3:
                    btn = self.nav_group.button(3)
                    if btn:
                        btn.setText("UPDATES •")
            else:
                self.updates_hero_status.setText("✓  Up to Date")
                self.updates_status_lbl.setText(f"Up to date ({latest_ver})  •  {len(releases)} versions available")
            for idx, rel in enumerate(releases):
                card = self._make_release_card(rel, is_latest=(idx == 0), expanded=(idx == 0))
                self.updates_list_layout.addWidget(card)

        def _make_release_card(self, rel: dict[str, str], is_latest: bool, expanded: bool) -> QFrame:
            import updater

            ver = rel["version"]
            notes = rel.get("notes") or "No changelog available."
            is_installed = self.version == ver
            is_newer = updater.is_newer(self.version, ver)
            is_older = updater.is_older(self.version, ver)
            appimage = os.environ.get("APPIMAGE", "")

            card = QFrame()
            card.setObjectName("releaseCard")
            cv = QVBoxLayout(card)
            cv.setContentsMargins(18, 16, 18, 16)
            cv.setSpacing(8)

            hdr = QHBoxLayout()
            hdr.setSpacing(10)
            toggle_btn = ReleaseToggle(expanded)
            title_lbl = label(f"freaky-larp {ver}", "releaseTitle")
            badges: list[str] = []
            if is_latest:
                badges.append("LATEST")
            if is_installed:
                badges.append("INSTALLED")
            elif is_older:
                badges.append("OLDER")
            badge_lbl = label("  •  ".join(badges), "releaseBadge")

            action_btn = QPushButton()
            action_btn.setObjectName("releaseAction")
            if is_installed:
                action_btn.setText("Installed")
                action_btn.setEnabled(False)
            elif is_newer:
                action_btn.setText(f"Update to {ver}")
                action_btn.setEnabled(bool(appimage))
                if not appimage:
                    action_btn.setToolTip("Run the AppImage to install updates in-app.")
                action_btn.clicked.connect(lambda _c=False, r=rel: self._install_release(r, downgrade=False))
            else:
                action_btn.setText(f"Switch to {ver}…")
                action_btn.setEnabled(bool(appimage))
                if not appimage:
                    action_btn.setToolTip("Run the AppImage to switch versions in-app.")
                else:
                    action_btn.setToolTip("Not recommended: older builds may lack fixes or cache/save compatibility.")
                action_btn.clicked.connect(lambda _c=False, r=rel: self._install_release(r, downgrade=True))
            if not is_installed and appimage:
                self._release_action_btns.append(action_btn)

            hdr.addWidget(toggle_btn)
            hdr.addWidget(title_lbl)
            hdr.addWidget(badge_lbl, 1)
            hdr.addWidget(action_btn)
            cv.addLayout(hdr)

            body = QLabel(notes)
            body.setWordWrap(True)
            body.setTextInteractionFlags(Qt.TextSelectableByMouse)
            body.setObjectName("releaseNotes")
            body.setVisible(expanded)
            cv.addWidget(body)

            def _toggle() -> None:
                vis = not body.isVisible()
                body.setVisible(vis)
                toggle_btn.expanded = vis
                toggle_btn.update()

            toggle_btn.clicked.connect(_toggle)
            return card

        def _on_update_check_failed(self, err: str) -> None:
            self.status_lbl.setText(f"Update check failed: {err}")

        def _on_update_found(self, rel: dict[str, str]) -> None:
            self._pending_update = rel
            self.update_btn.setText(f"Update to {rel['version']}")
            self.update_btn.setVisible(True)
            self.status_lbl.setText(f"Update {rel['version']} available")

        def _install_update(self) -> None:
            if self._pending_update:
                self._install_release(self._pending_update, downgrade=False)

        def _install_release(self, rel: dict[str, str], downgrade: bool = False) -> None:
            appimage = os.environ.get("APPIMAGE", "")
            if not appimage:
                QMessageBox.information(self, "AppImage Required", "In-app version switching is only available when running the AppImage.")
                return
            if self._is_running():
                QMessageBox.warning(self, "Game Running", "Stop the game before switching launcher versions.")
                return
            ver = rel["version"]
            if downgrade:
                reply = QMessageBox.warning(
                    self,
                    f"Switch to Older Version ({ver})?",
                    f"Switching to an older version ({ver}) is NOT recommended.\n\n"
                    "Older builds may be missing stability fixes, VRAM leak fixes, or shader/save compatibility updates.\n\n"
                    f"Are you sure you want to replace your current AppImage ({self.version}) with {ver}?",
                    QMessageBox.Yes | QMessageBox.No,
                    QMessageBox.No,
                )
                if reply != QMessageBox.Yes:
                    return
            self.update_btn.setEnabled(False)
            self.play_btn.setEnabled(False)
            self.updates_refresh_btn.setEnabled(False)
            for b in self._release_action_btns:
                b.setEnabled(False)
            self.progress.setVisible(True)
            self.status_lbl.setText(f"Downloading {ver}…")
            self._upd_install = UpdateInstallWorker(rel, appimage)
            self._upd_install.done.connect(self._on_update_done)
            self._upd_install.failed.connect(self._on_update_failed)
            self._upd_install.start()

        def _on_update_done(self, ver: str) -> None:
            self.progress.setVisible(False)
            self.play_btn.setEnabled(True)
            self.updates_refresh_btn.setEnabled(False)
            self.update_btn.setVisible(False)
            self.updates_hero_status.setText("Restart required")
            self.updates_status_lbl.setText(f"Version {ver} installed. Restart the launcher to use it.")
            for b in self._release_action_btns:
                b.setEnabled(False)
            self.status_lbl.setText(f"Installed {ver} — restart launcher to use the new version.")
            QMessageBox.information(self, "Version installed", f"freaky-larp {ver} was verified and installed.\n\nRestart the AppImage to launch {ver}.")

        def _on_update_failed(self, err: str) -> None:
            self.progress.setVisible(False)
            self.play_btn.setEnabled(True)
            self.updates_refresh_btn.setEnabled(True)
            self.update_btn.setEnabled(True)
            for b in self._release_action_btns:
                b.setEnabled(True)
            self.status_lbl.setText(f"Update failed: {err}")

        def _sync_contextual_visibility(self) -> None:
            if hasattr(self, "uw_section") and hasattr(self, "res_cb"):
                is_series_s = hasattr(self, "console_cb") and str(self.console_cb.currentData() or "series-x") == "series-s"
                self.uw_section.setVisible(is_ultrawide_resolution(self.res_cb.currentText().strip()) and not is_series_s)
            if not hasattr(self, "g_up"):
                return
            upscaler = str(self.up_cb.currentData() or "fsr").strip().lower()
            fg_gen = str(self.fg_gen_cb.currentData() or "auto").lower()
            allowed_modes = fg_mode_options(self.gpu_arch, fg_gen)
            if allowed_modes != getattr(self, "_fg_modes", None):
                cur_fg = self.fg_cb.currentText().strip().lower()
                self.fg_cb.blockSignals(True)
                self.fg_cb.clear()
                self.fg_cb.addItems(allowed_modes)
                self.fg_cb.setCurrentText(cur_fg if cur_fg in allowed_modes else ("off" if cur_fg == "off" else "2x"))
                self.fg_cb.blockSignals(False)
                self._fg_modes = allowed_modes
            fg_mode = self.fg_cb.currentText().strip().lower()
            fg_on = fg_mode != "off"
            effective_gen = auto_frame_generator(self.gpu_arch, upscaler) if fg_gen == "auto" else fg_gen
            self.g_up.set_row_visible(self.scale_row, upscaler != "off")
            dlss_like = upscaler in ("dlss", "d4r")
            self.g_up.set_row_visible(self.dlss_preset_row, dlss_like)
            self.g_up.set_row_visible(self.dlss_preset_info_row, dlss_like)
            if dlss_like:
                self.dlss_preset_info.setText(self._dlss_preset_text(upscaler))
            if self.gpu_arch in D4R_ARCHES:
                self.d4r_state_lbl.setText(self._d4r_state_text())
            self.g_up.set_row_visible(self.fsr4_model_row, upscaler == "fsr" and bool(self._fsr4_options))
            self.g_up.set_row_visible(self.mip_bias_row, upscaler != "off")
            self.g_up.set_row_visible(self.sharp_row, upscaler != "off")
            self.g_up.set_row_visible(self.fg_gen_row, fg_on)
            self.g_up.set_row_visible(self.fsr_fg_ver_row, fg_on and effective_gen == "fsr")
            ll_opts = low_latency_options(self.gpu_arch, effective_gen, fg_on)
            if ll_opts != getattr(self, "_ll_options", None):
                cur_ll = str(self.low_latency_cb.currentData() or "auto")
                self.low_latency_cb.blockSignals(True)
                self.low_latency_cb.clear()
                for lbl, val in ll_opts:
                    self.low_latency_cb.addItem(lbl, val)
                ll_idx = next((i for i, (_, v) in enumerate(ll_opts) if v == cur_ll), 0)
                self.low_latency_cb.setCurrentIndex(ll_idx)
                self.low_latency_cb.blockSignals(False)
                self._ll_options = ll_opts
            if getattr(self, "p_wrap_group", None) is not None and getattr(self, "gamescope_args_row", None) is not None:
                self.p_wrap_group.set_row_visible(
                    self.gamescope_args_row,
                    bool(self.gamescope_cb is not None and self.gamescope_cb.isChecked()),
                )

        def _larp_home(self) -> str:
            edit = getattr(self, "home_edit", None)
            return (edit.text().strip() if edit is not None else "") or self.cfg.larp_home

        def _dlss_preset_text(self, upscaler: str) -> str:
            chosen = str(self.dlss_preset_cb.currentData() or "M")
            scale = self.scale_cb.currentText().strip()
            preset = auto_dlss_preset(scale) if chosen == "auto" else chosen
            lines = [f"{preset}: {DLSS_PRESET_ABOUT[preset]}"]
            if chosen == "auto":
                lines[0] = f"Auto picks {preset} for {scale.title()}. " + lines[0]
            support = {f.split(":")[0]: (v, how) for f, v, how in d4r_support(self.gpu_arch)}
            verdict, how = support.get(preset, ("no", ""))
            if upscaler == "d4r" or self.gpu_arch == "nvidia":
                lines.append({"yes": "Runs on this GPU. ", "slower": "Runs on this GPU, slower. ", "no": "Does not run on this GPU. "}[verdict] + how)
            if upscaler == "d4r":
                try:
                    log = (d4r_dir(self._larp_home()) / "d4r" / "d4r_nvngx.log").read_text(encoding="utf-8", errors="replace")
                except OSError:
                    log = ""
                last = d4r_last_run(log[-512 * 1024 :])
                if last:
                    ran, how_ran = last
                    gen = dlss_preset_generation(ran)
                    lines.append(f"Last game: D4R ran {ran}{f' ({gen})' if gen else ''} on {how_ran}.")
            return "\n".join(lines)

        def _d4r_state_text(self) -> str:
            problems = d4r_install_state(d4r_dir(self._larp_home()), self.gpu_arch)
            return "Installed and complete." if not problems else " ".join(problems)

        def _on_preset_changed(self, *_args: object) -> None:
            if not getattr(self, "_ready_for_autosave", False):
                return
            pid = self.preset_slider.current_data()
            preset_map = next((vals for _, p, vals in GRAPHICS_PRESETS if p == pid), None)
            if preset_map is None:
                return
            for key, sl in self.rt_sliders.items():
                sl.set_value(preset_map.get(key, "default"))
            self._save_title_rt_settings()

        def _on_rt_setting_changed(self, *_args: object) -> None:
            if not getattr(self, "_ready_for_autosave", False):
                return
            vals = self._save_title_rt_settings()
            pid = match_graphics_preset(vals)
            if pid == "custom":
                self.preset_slider.set_custom_label("Custom")
            else:
                self.preset_slider.set_value(pid)

        def _on_picture_setting_changed(self, *_args: object) -> None:
            if not getattr(self, "_ready_for_autosave", False):
                return
            self._save_title_rt_settings()

        def _save_title_rt_settings(self) -> dict[str, str]:
            vals = {k: sl.current_data() for k, sl in self.rt_sliders.items()}
            if hasattr(self, "picture_sliders"):
                for k, sl in self.picture_sliders.items():
                    vals[k] = sl.current_data()
            home = self.home_edit.text().strip() if hasattr(self, "home_edit") else self.cfg.larp_home
            write_title_settings(home or self.cfg.larp_home, vals)
            return vals

        def _on_setting_changed(self, *_args: object) -> None:
            self._sync_contextual_visibility()
            if not getattr(self, "_ready_for_autosave", False):
                return
            self._sync_chips()
            self._collect_cfg().save(CONFIG_PATH)

        def _steam_launcher_target(self) -> tuple[Path, Path]:
            appimage = os.environ.get("APPIMAGE")
            if appimage and Path(appimage).is_file():
                launcher_exe = Path(appimage).resolve()
                return launcher_exe, launcher_exe.parent
            return (LAUNCH_ROOT / "linux/run.sh").resolve(), LAUNCH_ROOT

        def _sync_steam_btn(self) -> None:
            import steam_shortcut

            exe = self.game_edit.text().strip()
            valid = bool(exe) and Path(exe).expanduser().is_file()
            launcher_exe, _ = self._steam_launcher_target()
            added = valid and steam_shortcut.is_in_steam(Path(exe), launcher_exe)
            # Play tab: show "Add to Steam" only before it's added (greyed out if no game selected)
            self.add_steam_btn.setVisible(not added)
            self.add_steam_btn.setEnabled(valid)
            # System tab: show "Remove from Steam" only after it's added
            self.remove_steam_btn.setVisible(added)

        def _add_to_steam(self) -> None:
            import steam_shortcut

            exe_str = self.game_edit.text().strip()
            if not exe_str or not Path(exe_str).expanduser().is_file():
                return
            self._collect_cfg().save(CONFIG_PATH)
            launcher_exe, start_dir = self._steam_launcher_target()
            launch_opts = "--play" if os.environ.get("APPIMAGE") else ""
            try:
                appid, app_name, updated = steam_shortcut.add_to_steam(
                    Path(exe_str), launcher_exe, start_dir, launch_options=launch_opts
                )
            except Exception as e:
                QMessageBox.warning(self, "Add to Steam", f"Could not add Steam shortcut:\n{e}")
                return
            self._sync_steam_btn()
            QMessageBox.information(
                self,
                "Added to Steam",
                f"Added '{app_name}' (AppID {appid}) with game artwork to {len(updated)} Steam profile(s).\n\n"
                "Restart Steam to see the shortcut and artwork in your Library.",
            )

        def _remove_from_steam(self) -> None:
            import steam_shortcut

            exe_str = self.game_edit.text().strip()
            if not exe_str or not Path(exe_str).expanduser().is_file():
                return
            launcher_exe, _ = self._steam_launcher_target()
            try:
                app_name, updated = steam_shortcut.remove_from_steam(Path(exe_str), launcher_exe)
            except Exception as e:
                QMessageBox.warning(self, "Remove from Steam", f"Could not remove Steam shortcut:\n{e}")
                return
            self._sync_steam_btn()
            if updated:
                QMessageBox.information(
                    self,
                    "Removed from Steam",
                    f"Removed '{app_name}' and its artwork from {len(updated)} Steam profile(s).\n\n"
                    "Restart Steam for the change to take effect.",
                )

        def _on_game_changed(self, text: str) -> None:
            self.bg.set_game_art(text.strip())
            self.hero_title.setText("Ready to play" if Path(text.strip()).expanduser().is_file() else "No game selected")
            self._sync_steam_btn()
            self._on_setting_changed()

        def _on_home_changed(self, _text: str) -> None:
            self._sync_setup_state()
            self._refresh_save_summary()
            self._refresh_mods()
            if getattr(self, "_ready_for_autosave", False):
                values = read_title_settings(self.home_edit.text().strip() or self.cfg.larp_home)
                for key, control in self.rt_sliders.items():
                    control.set_value(values.get(key, "default"))
                for key, control in self.picture_sliders.items():
                    control.set_value(values.get(key, "default"))
                preset = match_graphics_preset(values)
                if preset == "custom":
                    self.preset_slider.set_custom_label("Custom")
                else:
                    self.preset_slider.set_value(preset)
            self._on_setting_changed()

        def _sync_setup_state(self) -> None:
            ready, missing = check_setup(self.home_edit.text().strip() or self.cfg.larp_home)
            self.setup_btn.setVisible(not ready)
            if not ready:
                self.status_lbl.setText(f"First-time setup needed (missing: {', '.join(missing)})")
            else:
                self.status_lbl.setText(f"Ready  •  Config: {CONFIG_PATH}")

        def _switch_page(self, idx: int) -> None:
            self.stack.setCurrentIndex(idx)
            button = self.nav_group.button(idx)
            if button:
                button.setChecked(True)
                if idx == 2:
                    button.setText("LIVE OUTPUT")
                elif idx == 3:
                    button.setText("UPDATES")
                    if not getattr(self, "_releases_loaded", False):
                        self._load_releases()
            self.bg.set_dim(0.0 if idx == 0 else 0.65)

        def _sync_chips(self) -> None:
            exe = self.game_edit.text().strip()
            self.hero_title.setText("Ready to play" if exe and Path(exe).expanduser().is_file() else "No game selected")
            while self.chips_row.count():
                item = self.chips_row.takeAt(0)
                if item.widget():
                    item.widget().deleteLater()
            chips = [
                self.res_cb.currentText().strip(),
                f"{self.up_cb.currentText().upper()} {self.scale_cb.currentText()}",
                f"FG {self.fg_cb.currentText()}",
            ]
            cap_val = self.cap_cb.currentData()
            if cap_val:
                chips.append(f"Cap {cap_val} fps")
            for text in chips:
                self.chips_row.addWidget(label(text, "chip"))
            self.chips_row.addStretch(1)

        def _populate_protons(self, selected: str) -> None:
            self.proton_cb.clear()
            items = detect_protons(selected)
            sel_idx = 0
            rec_idx = 0
            for i, (lbl, path) in enumerate(items):
                self.proton_cb.addItem(lbl, path)
                if selected and path and Path(path).expanduser() == Path(selected).expanduser():
                    sel_idx = i
                elif not selected and rec_idx == 0 and path and "(Recommended)" in lbl:
                    rec_idx = i
            if not selected and rec_idx > 0:
                sel_idx = rec_idx
                self.cfg.proton_path = items[rec_idx][1]
            self.proton_cb.setCurrentIndex(sel_idx)

        def _browse_proton(self) -> None:
            folder = QFileDialog.getExistingDirectory(self, "Select Custom Proton Directory", "")
            if folder:
                self._populate_protons(folder)
                self._on_setting_changed()

        def _browse_home(self) -> None:
            folder = QFileDialog.getExistingDirectory(self, "Select Runtime Home Folder", self.home_edit.text().strip())
            if folder:
                self.home_edit.setText(folder)

        def _browse_game(self) -> None:
            path, _ = QFileDialog.getOpenFileName(self, "Select Game Executable", "", "Executables (*.exe);;All Files (*)")
            if path:
                self.game_edit.setText(path)

        def _save_root(self) -> Path:
            home = self.home_edit.text().strip() or self.cfg.larp_home
            return resolve_save_root(home)

        def _refresh_save_summary(self) -> None:
            root = self._save_root()
            count, total_bytes = save_summary(root)
            if count > 0:
                self.save_info_lbl.setText(f"{count} files ({format_bytes(total_bytes)}) in {root}")
            else:
                self.save_info_lbl.setText(f"No save files yet in {root}")
            self.save_backup_btn.setEnabled(count > 0)
            self.save_delete_btn.setEnabled(count > 0)

        def _guard_saves_while_running(self) -> bool:
            if self._is_running():
                QMessageBox.warning(self, "Game Running", "Stop the game before modifying save files.")
                return True
            return False

        def _open_saves_dir(self) -> None:
            root = self._save_root()
            target = root if root.is_dir() else root.parent
            try:
                target.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                QMessageBox.critical(self, "Open Folder Failed", str(exc))
                return
            if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(target))):
                import subprocess

                try:
                    subprocess.Popen(["xdg-open", str(target)], start_new_session=True)
                except OSError as exc:
                    QMessageBox.critical(self, "Open Folder Failed", f"Could not open {target}:\n{exc}")

        def _backup_saves(self) -> None:
            if self._guard_saves_while_running():
                return
            root = self._save_root()
            stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
            default_name = str(Path.home() / f"freaky-larp-saves-{stamp}.zip")
            dest, _ = QFileDialog.getSaveFileName(
                self, "Backup Save Files to Zip", default_name, "Zip Archives (*.zip);;All Files (*)"
            )
            if not dest:
                return
            dest_path = Path(dest)
            if dest_path.suffix.lower() != ".zip":
                dest_path = dest_path.with_suffix(".zip")
            try:
                count = backup_saves_to_zip(root, dest_path)
            except Exception as exc:
                QMessageBox.critical(self, "Backup Failed", str(exc))
                return
            self.status_lbl.setText(f"Backed up {count} save files to {dest_path.name}")
            QMessageBox.information(self, "Backup Complete", f"Backed up {count} save files to:\n{dest_path}")

        def _import_saves_zip(self) -> None:
            if self._guard_saves_while_running():
                return
            src, _ = QFileDialog.getOpenFileName(
                self, "Import Save Files from Zip", str(Path.home()), "Zip Archives (*.zip);;All Files (*)"
            )
            if not src:
                return
            root = self._save_root()
            existing, _ = save_summary(root)
            if existing > 0:
                reply = QMessageBox.question(
                    self,
                    "Replace Existing Saves?",
                    f"Import saves from {Path(src).name} into:\n{root}\n\n"
                    f"Existing save files ({existing}) in replaced folders will be overwritten (settings.ini is kept).",
                    QMessageBox.Yes | QMessageBox.No,
                    QMessageBox.No,
                )
                if reply != QMessageBox.Yes:
                    return
            try:
                count = import_saves_from_zip(Path(src), root)
            except Exception as exc:
                QMessageBox.critical(self, "Import Failed", str(exc))
                return
            self._refresh_save_summary()
            self.status_lbl.setText(f"Imported {count} save files from {Path(src).name}")
            QMessageBox.information(self, "Import Complete", f"Imported {count} save files into:\n{root}")

        def _import_saves_dir(self) -> None:
            if self._guard_saves_while_running():
                return
            folder = QFileDialog.getExistingDirectory(
                self, "Select Folder Containing saves / storage", str(Path.home())
            )
            if not folder:
                return
            root = self._save_root()
            existing, _ = save_summary(root)
            if existing > 0:
                reply = QMessageBox.question(
                    self,
                    "Replace Existing Saves?",
                    f"Import saves from:\n{folder}\ninto:\n{root}\n\n"
                    f"Existing save files ({existing}) in replaced folders will be overwritten (settings.ini is kept).",
                    QMessageBox.Yes | QMessageBox.No,
                    QMessageBox.No,
                )
                if reply != QMessageBox.Yes:
                    return
            try:
                count = import_saves_from_dir(Path(folder), root)
            except Exception as exc:
                QMessageBox.critical(self, "Import Failed", str(exc))
                return
            self._refresh_save_summary()
            self.status_lbl.setText(f"Imported {count} save files")
            QMessageBox.information(self, "Import Complete", f"Imported {count} save files into:\n{root}")

        def _delete_saves(self) -> None:
            if self._guard_saves_while_running():
                return
            root = self._save_root()
            count, total_bytes = save_summary(root)
            if count == 0:
                self._refresh_save_summary()
                return
            reply = QMessageBox.warning(
                self,
                "Delete Save Files?",
                f"Permanently delete {count} save files ({format_bytes(total_bytes)}) from:\n{root}\n\n"
                "Your settings.ini will be kept. Consider backing up to a .zip first.",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if reply != QMessageBox.Yes:
                return
            try:
                removed = delete_saves(root)
            except Exception as exc:
                QMessageBox.critical(self, "Delete Failed", str(exc))
                return
            self._refresh_save_summary()
            self.status_lbl.setText(f"Deleted {removed} save files")

        def _collect_cfg(self) -> LauncherConfig:
            self.cfg.game_exe = self.game_edit.text().strip()
            self.cfg.larp_home = self.home_edit.text().strip()
            self.cfg.proton_path = str(self.proton_cb.currentData() or "")
            self.cfg.resolution = self.res_cb.currentText().strip()
            self.cfg.monitor = str(self.mon_cb.currentData() or "")
            self.cfg.display_mode = str(self.mode_cb.currentData() or "borderless")
            self.cfg.hdr = str(self.hdr_cb.currentData() or "auto")
            self.cfg.ultrawide_hud = str(self.uw_hud_cb.currentData() or "1")
            self.cfg.hud_placement = str(self.hud_place_cb.currentData() or "centered")
            self.cfg.hud_scale = self.hud_scale_cb.currentText().strip() or "100%"
            self.cfg.upscaler = str(self.up_cb.currentData() or "fsr").strip()
            self.cfg.upscaler_scale = self.scale_cb.currentText().strip()
            self.cfg.dlss_preset = str(self.dlss_preset_cb.currentData() or default_dlss_preset(self.gpu_arch))
            self.cfg.fsr4_model = str(self.fsr4_model_cb.currentData() or "") if self._fsr4_options else ""
            self.cfg.mip_bias = str(self.mip_bias_cb.currentData() or "off")
            self.cfg.sharpening = str(self.sharp_cb.currentData() or "off")
            self.cfg.frame_gen = self.fg_cb.currentText().strip()
            gen_choice = str(self.fg_gen_cb.currentData() or "auto")
            if gen_choice == "auto":
                self.cfg.frame_generator = auto_frame_generator(self.gpu_arch, self.cfg.upscaler)
            else:
                self.cfg.frame_generator = gen_choice
            self.cfg.fsr_fg_version = str(self.fsr_fg_ver_cb.currentData() or "")
            self.cfg.low_latency = str(self.low_latency_cb.currentData() or "auto")
            self.cfg.frame_rate = str(self.cap_cb.currentData() or "")
            self.cfg.console = str(self.console_cb.currentData() or "series-x")
            self.cfg.texture_detail = self.tex_cb.currentText().strip()
            self.cfg.stream_budget = self.budget_cb.currentText().strip()
            self.cfg.prompts = str(self.prompts_cb.currentData() or "auto")
            # Keep any extra IDs set by hand; the named add-ons follow their boxes.
            durables = [i for i in self.cfg.owned_durables if i not in self.dlc_cbs]
            durables += [i for i, cb in self.dlc_cbs.items() if cb.isChecked()]
            self.cfg.owned_durables = durables
            if self.mangohud_cb is not None:
                self.cfg.mangohud = self.mangohud_cb.isChecked()
            if self.gamemode_cb is not None:
                self.cfg.gamemode = self.gamemode_cb.isChecked()
            if self.gameperf_cb is not None:
                self.cfg.game_performance = self.gameperf_cb.isChecked()
            if self.gamescope_cb is not None:
                self.cfg.gamescope = self.gamescope_cb.isChecked()
            if self.gamescope_args_edit is not None:
                self.cfg.gamescope_args = self.gamescope_args_edit.text().strip()
            self.cfg.overrides = LauncherConfig.parse_env_text(self.env_edit.toPlainText())
            return self.cfg

        def _is_running(self) -> bool:
            return (self.proc is not None and self.proc.state() != QProcess.NotRunning) or bool(running_larp_processes())

        def _start_playtime_session(self) -> None:
            if self._session_start is None:
                self._session_start = time.monotonic()

        def _flush_playtime(self) -> None:
            if self._session_start is None:
                return
            delta = time.monotonic() - self._session_start
            self._session_start = None
            add_playtime_seconds(delta)
            self._update_playtime_label()

        def _update_playtime_label(self) -> None:
            self.playtime_lbl.setText(format_playtime(load_playtime_seconds()))

        def _plugins_dir(self) -> Path:
            home = self.home_edit.text().strip() or self.cfg.larp_home
            return plugins_dir(home)

        def _refresh_mods(self) -> None:
            self.mods_path_lbl.setText(f"Plugins folder: {self._plugins_dir()}")
            while self.mods_list_layout.count():
                item = self.mods_list_layout.takeAt(0)
                w = item.widget()
                if w is not None:
                    w.deleteLater()
            home = self.home_edit.text().strip() or self.cfg.larp_home
            mods = list_plugin_mods(home)
            if not mods:
                self.mods_list_layout.addWidget(
                    label("No mods installed yet. Use \"Install Mod (.zip / .dll)…\" to add one.", "pagesub", True)
                )
                return
            rows = Rows()
            for mod in mods:
                self._add_mod_row(rows, mod)
            self.mods_list_layout.addWidget(rows)

        def _add_mod_row(self, rows: Rows, mod: dict) -> None:
            state = "Active on next launch" if mod["enabled"] else "Disabled (.dll.disabled)"
            note = f"{state}  •  {format_bytes(mod['size'])}"
            wrap = QWidget()
            h = QHBoxLayout(wrap)
            h.setContentsMargins(0, 0, 0, 0)
            h.setSpacing(8)
            cb = QCheckBox("Enabled")
            cb.setCursor(Qt.PointingHandCursor)
            cb.setChecked(mod["enabled"])
            cb.toggled.connect(lambda checked, m=mod: self._toggle_mod(m, checked))
            remove_btn = QPushButton("Remove")
            remove_btn.setObjectName("ghost")
            remove_btn.setCursor(Qt.PointingHandCursor)
            remove_btn.clicked.connect(lambda _c=False, m=mod: self._remove_mod(m))
            h.addWidget(cb)
            h.addWidget(remove_btn)
            rows.add(mod["name"], note, wrap, note=note)

        def _toggle_mod(self, mod: dict, checked: bool) -> None:
            if self._is_running():
                QMessageBox.warning(self, "Game Running", "Stop the game before enabling or disabling mods.")
                self._refresh_mods()
                return
            try:
                set_plugin_enabled(mod["path"], checked)
            except Exception as exc:
                QMessageBox.critical(self, "Mod Error", str(exc))
            self._refresh_mods()

        def _remove_mod(self, mod: dict) -> None:
            if self._is_running():
                QMessageBox.warning(self, "Game Running", "Stop the game before removing mods.")
                return
            reply = QMessageBox.question(
                self,
                "Remove Mod?",
                f"Remove {mod['name']}?\n\nOnly the DLL file will be deleted (companion config folders are kept).",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if reply != QMessageBox.Yes:
                return
            try:
                mod["path"].unlink()
            except OSError as exc:
                QMessageBox.critical(self, "Remove Failed", str(exc))
                return
            self._refresh_mods()
            self.status_lbl.setText(f"Removed {mod['name']}")

        def _install_mod(self) -> None:
            if self._is_running():
                QMessageBox.warning(self, "Game Running", "Stop the game before installing mods.")
                return
            src, _ = QFileDialog.getOpenFileName(
                self, "Install Mod", str(Path.home()), "Mods (*.zip *.dll);;All Files (*)"
            )
            if not src:
                return
            home = self.home_edit.text().strip() or self.cfg.larp_home
            try:
                count = install_plugin_archive_or_dll(Path(src), home)
            except Exception as exc:
                QMessageBox.critical(self, "Install Failed", str(exc))
                return
            self._refresh_mods()
            self.status_lbl.setText(f"Installed {count} mod file(s)")
            QMessageBox.information(
                self,
                "Mod Installed",
                f"Installed {count} file(s) into:\n{self._plugins_dir()}",
            )

        def _open_plugins_folder(self) -> None:
            target = self._plugins_dir()
            try:
                target.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                QMessageBox.critical(self, "Open Folder Failed", str(exc))
                return
            if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(target))):
                import subprocess

                try:
                    subprocess.Popen(["xdg-open", str(target)], start_new_session=True)
                except OSError as exc:
                    QMessageBox.critical(self, "Open Folder Failed", f"Could not open {target}:\n{exc}")

        def _sync_external_session(self) -> None:
            if self.proc is not None and self.proc.state() != QProcess.NotRunning or self._stopping:
                return
            running = bool(running_larp_processes())
            if running == self._external_running:
                return
            if running:  # False -> True (e.g. launched via Steam shortcut)
                self._start_playtime_session()
            else:  # True -> False
                self._flush_playtime()
            self._external_running = running
            self.play_btn.set_running(running)
            self.setup_btn.setEnabled(not running)
            self.repair_btn.setEnabled(not running)
            self.status_lbl.setText("Game running" if running else "Game stopped")
            if not running:
                self._sync_setup_state()
                self._refresh_save_summary()

        def _on_play_clicked(self) -> None:
            if self._is_running():
                self._stop()
            else:
                self._launch()

        def _start_script(self, script: Path, args: list[str], status_text: str) -> None:
            if not script.is_file():
                QMessageBox.critical(self, "Missing script", f"Could not find {script}")
                return
            cfg = self._collect_cfg()
            cfg.save(CONFIG_PATH)
            env = os.environ.copy()
            # When running inside a PyInstaller-bundled AppImage, strip Python/Qt
            # runtime overrides so host Python tools like /usr/bin/umu-run use
            # the system Python environment instead of the bundled _internal dir.
            if getattr(sys, "frozen", False) or os.environ.get("APPIMAGE"):
                for var in ("PYTHONHOME", "PYTHONPATH", "PYTHONNOUSERSITE", "QT_PLUGIN_PATH", "QML2_IMPORT_PATH"):
                    env.pop(var, None)
                orig_ld = env.pop("LD_LIBRARY_PATH_ORIG", None)
                if orig_ld is not None:
                    env["LD_LIBRARY_PATH"] = orig_ld
                else:
                    env.pop("LD_LIBRARY_PATH", None)
            env.update(cfg.to_env_dict())
            self.log_filter = LogFilter()
            self.proc = QProcess(self)
            self.proc.setProcessChannelMode(QProcess.MergedChannels)
            qenv = self.proc.processEnvironment()
            for k, v in env.items():
                qenv.insert(k, v)
            self.proc.setProcessEnvironment(qenv)
            self.proc.setWorkingDirectory(str(LAUNCH_ROOT))
            self.proc.readyReadStandardOutput.connect(self._on_output)
            self.proc.finished.connect(self._on_finished)
            self.play_btn.set_running(True)
            self.play_btn.setEnabled(True)
            self.setup_btn.setEnabled(False)
            self.repair_btn.setEnabled(False)
            self.status_lbl.setText(status_text)
            self.log_view.appendPlainText(f"Starting {script.name} {' '.join(args)}".strip())
            self.proc.start(str(script), args)

        def _wants_d4r_setup(self) -> bool:
            """D4R is chosen on a card it runs on, and its runtime is not (completely) installed."""
            upscaler = str(self.up_cb.currentData() or "").strip().lower()
            return (
                self.gpu_arch in D4R_ARCHES
                and upscaler == "d4r"
                and d4r_needs_setup(d4r_dir(self._larp_home()))
            )

        def _show_live_output(self) -> None:
            btn = self.nav_group.button(2)
            if btn:
                btn.setChecked(True)
            self._switch_page(2)

        def _announce_d4r_setup(self) -> None:
            self._show_live_output()
            self.log_view.appendPlainText(
                "\n".join(
                    [
                        "──────────────────────────────────────────────",
                        "Installing D4R (NVIDIA DLSS on your Radeon). This happens once:",
                        "  1. download d4r (about 310 MB, SHA-256 checked)",
                        "  2. unpack it",
                        "  3. d4r's installer downloads NVIDIA's DLSS files and builds them for your GPU (several minutes)",
                        "  4. apply larp's d4r settings",
                        "The game starts by itself when it is done. Stop cancels it.",
                        "──────────────────────────────────────────────",
                    ]
                )
            )

        def _launch(self) -> None:
            ready, missing = check_setup(self.home_edit.text().strip() or self.cfg.larp_home)
            d4r = self._wants_d4r_setup()
            if not ready or d4r:
                self._launch_after_setup = True
                self.progress.setVisible(True)
                if d4r:
                    self._announce_d4r_setup()
                    missing = [*missing, "D4R"]
                    status = "Installing D4R (once, several minutes)…"
                else:
                    status = f"Setting up ({', '.join(missing)})…"
                self._start_script(LAUNCH_ROOT / "linux/setup.sh", ["--d4r"] if d4r else [], status)
                return
            self._launch_game()

        def _launch_game(self) -> None:
            args: list[str] = []
            budget = self.budget_cb.currentText().strip()
            if budget and budget != "auto" and budget.isdigit():
                args.extend(["--", "--stream-budget", budget])
            self.progress.setVisible(False)
            self._start_playtime_session()
            self._start_script(LAUNCH_ROOT / "linux/run.sh", args, "Game running")

        def _run_setup(self) -> None:
            self._launch_after_setup = False
            # Show setup messages and action steps as they arrive.
            self._show_live_output()
            self.progress.setVisible(True)
            # With D4R chosen, Setup (re)installs it too.
            d4r = self.gpu_arch in D4R_ARCHES and str(self.up_cb.currentData() or "") == "d4r"
            if d4r:
                self._announce_d4r_setup()
            self._start_script(LAUNCH_ROOT / "linux/setup.sh", ["--d4r"] if d4r else [], "Setting up…")

        def _stop(self) -> None:
            self._launch_after_setup = False
            if self._stopping:
                return
            owned = self.proc is not None and self.proc.state() != QProcess.NotRunning
            roots = [(self.proc.processId(), None)] if owned else running_larp_processes()
            if not roots:
                self._sync_external_session()
                return
            self._stopping = True
            self._stop_tree = []
            for pid, start in roots:
                tree = process_tree(pid)
                if tree and (start is None or tree[0][1] == start):
                    self._stop_tree.extend(tree)
            if self._stop_tree:
                signal_process_tree(self._stop_tree, signal.SIGTERM)
            elif owned:
                self.proc.terminate()
            self.status_lbl.setText("Stopping…")
            self.play_btn.setEnabled(False)
            self.log_view.appendPlainText("Stopping the game and its launcher processes…")
            QTimer.singleShot(3000, self._finish_stop)

        def _finish_stop(self) -> None:
            signal_process_tree(self._stop_tree, signal.SIGKILL)
            self._stop_tree = []
            self._stopping = False
            self._flush_playtime()
            if self._stopped_exit_code is not None:
                code, self._stopped_exit_code = self._stopped_exit_code, None
                self._on_finished(code)
                self.status_lbl.setText("Stopped")
            elif self.proc is not None and self.proc.state() != QProcess.NotRunning:
                self.proc.kill()
            else:
                self.play_btn.setEnabled(True)
                self._sync_external_session()

        def _on_output(self) -> None:
            if self.proc:
                self._append_output(self.log_filter.feed(bytes(self.proc.readAllStandardOutput())))

        def _append_output(self, lines: list[str]) -> None:
            if not lines:
                return
            self.log_view.appendPlainText("\n".join(lines))
            for line in lines:
                status = d4r_setup_status(line)
                if status:
                    self.status_lbl.setText(status)
            if self.stack.currentIndex() != 2:
                self.nav_group.button(2).setText("LIVE OUTPUT •")

        def _on_finished(self, code: int) -> None:
            self._on_output()
            self._append_output(self.log_filter.flush())
            self._flush_playtime()
            if self._stopping:
                self._stopped_exit_code = code
                return
            self.log_view.appendPlainText(f"Process exited with code {code}")
            self.progress.setVisible(False)
            if self._launch_after_setup:
                self._launch_after_setup = False
                if code == 0:
                    self._sync_setup_state()
                    self._launch_game()
                    return
                btn = self.nav_group.button(2)
                if btn:
                    btn.setChecked(True)
                self._switch_page(2)
            if code != 0:
                self.log_view.appendPlainText(
                    "Tip: check the error above. If setup failed, try Repair Setup in Settings."
                )
            self.play_btn.set_running(False)
            self.play_btn.setEnabled(True)
            self.setup_btn.setEnabled(True)
            self.repair_btn.setEnabled(True)
            self._sync_setup_state()
            self._sync_contextual_visibility()
            self._refresh_save_summary()
            if code != 0:
                self.status_lbl.setText(f"Exited with code {code} — see Live Output for details")

    app = QApplication(sys.argv)
    app.setStyleSheet(STYLE)
    win = MainWindow()
    win.show()
    return app.exec()


def main() -> int:
    if "--selftest" in sys.argv:
        return run_selftest()
    return run_gui()


if __name__ == "__main__":
    raise SystemExit(main())
