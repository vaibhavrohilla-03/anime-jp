"""Torrent helpers: resolve .torrent URLs, read webtorrent metadata, review contents safely."""
from __future__ import annotations

import hashlib
import json
import os
import posixpath
import re
import shutil
import subprocess
import sys
from http.client import HTTPException
from pathlib import Path
from urllib.request import Request, urlopen

from .config import USER_AGENT, AnimeJPError, cache_dir, env_flag
from .ui import danger, prompt

DANGEROUS_RE = re.compile(
    r"\.(exe|scr|lnk|bat|cmd|com|msi|msix|ps1|vbs|vbe|js|jse|wsf|wsh|hta|cpl|pif|reg"
    r"|jar|apk|dll|dylib|so|sh|bash|zsh|fish|py|pl|rb|app|dmg|iso|img|vhd)$",
    re.IGNORECASE,
)
VIDEO_RE = re.compile(r"\.(mkv|mp4|avi|webm|m4v|mov)$", re.IGNORECASE)
MAX_LISTED = 30
_UNITS = ("B", "KiB", "MiB", "GiB", "TiB", "PiB", "EiB")


def md5_prefix(text: str, length: int = 12) -> str:
    """First `length` hex chars of md5(text), used for cache directory names."""
    return hashlib.md5(text.encode("utf-8")).hexdigest()[:length]


def fmt_size(num: int) -> str:
    """Human-readable IEC size: 100 B, 1.5 KiB, 1.5 GiB."""
    sign = "-" if num < 0 else ""
    value = float(abs(num))
    if value < 1024:
        return f"{sign}{int(value)} B"
    unit = _UNITS[1]
    for unit in _UNITS[1:]:
        value /= 1024
        if value < 1024 or unit == _UNITS[-1]:
            break
    return f"{sign}{value:.1f} {unit}"


def resolve_torrent(ident: str) -> str:
    """http(s) URLs are downloaded once to <cache>/torrents/<md5>[:12].torrent; others pass through."""
    if not re.match(r"^https?://", ident):
        return ident
    dest = cache_dir() / "torrents" / f"{md5_prefix(ident)}.torrent"
    if dest.is_file() and dest.stat().st_size > 0:
        return str(dest)
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise AnimeJPError("could not fetch torrent file") from exc
    request = Request(ident, headers={"User-Agent": USER_AGENT})
    try:
        with urlopen(request, timeout=30) as response:
            data = response.read()
    except (OSError, HTTPException, ValueError) as exc:
        raise AnimeJPError("could not fetch torrent file") from exc
    if not data:
        raise AnimeJPError("could not fetch torrent file")
    try:
        dest.write_bytes(data)
    except OSError as exc:
        raise AnimeJPError("could not fetch torrent file") from exc
    return str(dest)


def torrent_info(ident: str) -> dict:
    """Run `webtorrent info <ident>` and parse the JSON it prints."""
    exe = shutil.which("webtorrent") or "webtorrent"
    try:
        proc = subprocess.run(
            [exe, "info", ident],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except OSError as exc:
        raise AnimeJPError("could not read torrent metadata") from exc
    if proc.returncode != 0:
        raise AnimeJPError("could not read torrent metadata")
    try:
        data = json.loads(proc.stdout)
    except ValueError as exc:
        raise AnimeJPError("could not read torrent metadata") from exc
    if not isinstance(data, dict) or not isinstance(data.get("files"), list):
        raise AnimeJPError("could not read torrent metadata")
    return data


def _entry_name(entry: dict) -> str:
    name = entry.get("name")
    if isinstance(name, str) and name:
        return name
    path = str(entry.get("path") or "")
    return posixpath.basename(path.replace("\\", "/"))


def video_entry(info: dict) -> tuple[int, str] | None:
    """(index, name) of the largest video file in the torrent, or None."""
    best: tuple[int, int, str] | None = None
    for index, entry in enumerate(info.get("files") or []):
        if not isinstance(entry, dict):
            continue
        name = _entry_name(entry)
        if not VIDEO_RE.search(name):
            continue
        length = int(entry.get("length") or 0)
        if best is None or length >= best[0]:
            best = (length, index, name)
    return (best[1], best[2]) if best else None


def review_torrent(info: dict) -> None:
    """Print the file list; refuse executables/scripts unless the user confirms."""
    files = [entry for entry in (info.get("files") or []) if isinstance(entry, dict)]
    count = len(files)
    total = sum(int(entry.get("length") or 0) for entry in files)
    print(f"\nTorrent: {count} file(s), {fmt_size(total)} total")
    for entry in files[:MAX_LISTED]:
        path = entry.get("path") or _entry_name(entry)
        print(f"  {fmt_size(int(entry.get('length') or 0)):>9}  {path}")
    if count > MAX_LISTED:
        print(f"  ... and {count - MAX_LISTED} more")

    offenders = []
    for entry in files:
        path = str(entry.get("path") or _entry_name(entry))
        if DANGEROUS_RE.search(path):
            offenders.append(path)
    if offenders:
        print(file=sys.stderr)
        danger("!! NON-MEDIA EXECUTABLE/SCRIPT FILES FOUND:")
        for path in offenders:
            print(f"   {path}", file=sys.stderr)
        if env_flag("ANIME_JP_ALLOW_UNSAFE"):
            print("ANIME_JP_ALLOW_UNSAFE=1 set; continuing without prompt.", file=sys.stderr)
            return
        answer = prompt("Type 'yes' to continue anyway (anything else aborts): ")
        if answer != "yes":
            raise AnimeJPError("aborted")
    elif not env_flag("ANIME_JP_YES"):
        answer = prompt("Proceed? [Y/n] ")
        if answer is None or answer.lower() not in ("", "y", "yes"):
            raise AnimeJPError("aborted")


def find_downloaded(base: Path, filename: str) -> Path | None:
    """First file named exactly `filename` anywhere under `base`."""
    if not base.is_dir():
        return None
    for root, dirs, files in os.walk(base):
        dirs.sort()
        if filename in files:
            candidate = Path(root) / filename
            if candidate.is_file():
                return candidate
    return None
