"""GitHub release discovery and SHA-256-verified AppImage replacement for larp-xmem."""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import tempfile
from pathlib import Path
from urllib.request import Request, urlopen

from system_certificates import create_ssl_context

API = "https://api.github.com/repos/DekompileDisDih/larp-xmem/releases?per_page=100"
ASSET = "LarpXmem-x86_64.AppImage"


def fetch(url: str) -> bytes:
    request = Request(url, headers={"Accept": "application/vnd.github+json", "User-Agent": "larp-xmem-launcher"})
    with urlopen(request, timeout=30, context=create_ssl_context()) as response:
        return response.read()


def parse_version(tag: str) -> tuple[int, ...] | None:
    if not isinstance(tag, str) or not re.fullmatch(r"v?\d+(?:\.\d+)*", tag):
        return None
    values = [int(part) for part in tag.removeprefix("v").split(".")]
    while len(values) > 1 and values[-1] == 0:
        values.pop()
    return tuple(values)


def latest() -> dict[str, str]:
    releases = json.loads(fetch(API))
    if not isinstance(releases, list):
        raise ValueError("Invalid release response")
    best: dict[str, str] | None = None
    best_version: tuple[int, ...] | None = None
    for release in releases:
        if release.get("draft") or release.get("prerelease"):
            continue
        version = parse_version(release.get("tag_name", ""))
        if version is None or (best_version is not None and version <= best_version):
            continue
        assets = {asset["name"]: asset for asset in release.get("assets", [])}
        if ASSET in assets and ASSET + ".sha256" in assets:
            best = {
                "version": release["tag_name"],
                "notes": release.get("body") or "No release notes.",
                "url": assets[ASSET]["browser_download_url"],
                "checksum_url": assets[ASSET + ".sha256"]["browser_download_url"],
            }
            best_version = version
    if best is not None:
        return best
    raise ValueError("No published release contains an AppImage and checksum.")


def is_newer(current: str, remote: str) -> bool:
    if not remote or current in ("", "dev") or current == remote:
        return False
    cur_v, rem_v = parse_version(current), parse_version(remote)
    if cur_v is not None and rem_v is not None:
        return rem_v > cur_v
    return False


def install(release: dict[str, str], target: str | Path) -> None:
    target = Path(target).resolve(strict=True)
    if not target.is_file():
        raise ValueError("Update target is not a file")
    tokens = fetch(release["checksum_url"]).decode("ascii").split()
    checksum = tokens[0].lower() if tokens else ""
    if len(checksum) != 64 or any(c not in "0123456789abcdef" for c in checksum):
        raise ValueError("Invalid update checksum")
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=".larp-xmem-update-", dir=target.parent)
    try:
        digest = hashlib.sha256()
        request = Request(release["url"], headers={"User-Agent": "larp-xmem-launcher"})
        with os.fdopen(fd, "wb") as out, urlopen(request, timeout=60, context=create_ssl_context()) as response:
            while True:
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                digest.update(chunk)
                out.write(chunk)
            out.flush()
            os.fsync(out.fileno())
        if digest.hexdigest() != checksum:
            raise ValueError("Update checksum does not match")
        os.chmod(name, target.stat().st_mode & 0o777)
        backup_fd, backup_name = tempfile.mkstemp(prefix=target.name + ".previous-", dir=target.parent)
        os.close(backup_fd)
        try:
            shutil.copy2(target, backup_name)
            os.replace(name, target)
        except OSError:
            os.unlink(backup_name)
            raise
    finally:
        if os.path.exists(name):
            os.unlink(name)
