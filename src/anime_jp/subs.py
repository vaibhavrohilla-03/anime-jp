"""Japanese subtitle fetching (jimaku-dl), episode matching, embedded-track detection and sync."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

from .config import AnimeJPError, cache_dir, env_flag, require_token
from .ui import prompt, warn

if TYPE_CHECKING:
    from .cli import Options

SUB_EXTS = (".ass", ".srt", ".vtt")

_RE_SE = re.compile(r"[Ss](\d{1,2})[Ee](\d{1,4})(?!\d)")
_RE_DASH_EP = re.compile(r"(?:^|[\s_])-\s*(\d{1,4})(?:v\d+)?(?=\D|$)")
_RE_EP = re.compile(r"(?:ep|episode)[\s._-]*(\d{1,4})(?!\d)", re.IGNORECASE)
_RE_SEASON_SE = re.compile(r"[Ss](\d{1,2})[Ee]\d{1,4}(?!\d)")
_RE_SEASON_WORD = re.compile(r"[Ss]eason[\s._-]*(\d{1,2})(?!\d)")
_LEADING_GROUP = re.compile(r"^\[[^\]]*\][ ._-]*")
_NOISE_RES = (
    re.compile(r"[ ._-]+[Ss]\d{1,2}(?:[Ee]\d{1,4})?.*$"),
    re.compile(r"[ ._-]+[Ss]eason[ ._-]*\d{1,2}.*$"),
    re.compile(r"[ ._-]+(?:[Ee][Pp]|[Ee]pisode)[ ._-]*\d{1,4}.*$"),
    re.compile(r"[ ._-]+-[ ._-]*\d{1,4}(?:v\d+)?.*$"),
)


def extract_episode(path: str | Path) -> int | None:
    """Episode number from a filename: S02E01, ' - 05[v2]' or EP/Episode 12 (best effort)."""
    name = os.path.basename(str(path))
    match = _RE_SE.search(name)
    if match:
        return int(match.group(2))
    match = _RE_DASH_EP.search(name)
    if match:
        return int(match.group(1))
    match = _RE_EP.search(name)
    if match:
        return int(match.group(1))
    return None


def extract_season(path: str | Path) -> int | None:
    """Season number from S02E01 or 'Season 2' in a filename."""
    name = os.path.basename(str(path))
    match = _RE_SEASON_SE.search(name)
    if match:
        return int(match.group(1))
    match = _RE_SEASON_WORD.search(name)
    if match:
        return int(match.group(1))
    return None


def probe_name(media: str | Path, episode: str | None = None, pick: bool = False) -> str:
    """Filename used to steer jimaku-dl's parser.

    Plain when there is no override/pick. With an episode override the season marker is
    stripped and 'EP<N>' is appended. Pick mode without an override uses the EP00 sentinel
    (episode 0 makes jimaku-dl skip its episode filter and list every subtitle file).
    """
    name = os.path.basename(str(media))
    if not episode and not pick:
        return name
    ep = episode or "00"
    title = os.path.splitext(name)[0]
    title = _LEADING_GROUP.sub("", title)
    for pattern in _NOISE_RES:
        title = pattern.sub("", title)
    title = title.replace(".", " ").replace("_", " ")
    title = " ".join(title.split()) or "anime"
    return f"{title} EP{ep}.mkv"


def _pick_downloaded_subtitle(tmp: Path, placeholder_name: str) -> Path | None:
    """Newest .ass/.srt/.vtt in tmp other than the placeholder file."""
    best: tuple[int, str, Path] | None = None
    try:
        entries = sorted(tmp.iterdir(), key=lambda p: p.name)
    except OSError:
        return None
    for path in entries:
        if path.name == placeholder_name or not path.is_file():
            continue
        if path.suffix.lower() not in SUB_EXTS:
            continue
        try:
            mtime = path.stat().st_mtime_ns
        except OSError:
            continue
        if best is None or mtime > best[0]:
            best = (mtime, path.name, path)
    return best[2] if best else None


def fetch_sub_for(
    media: str | Path,
    dest_dir: str | Path,
    episode: str | None = None,
    anilist: str | None = None,
    pick: bool = False,
) -> Path | None:
    """Download the best Jimaku subtitle for `media`, verify its episode, install it.

    Installs as <dest_dir>/<media stem>.ja.<ext>. Returns the installed path, or None when
    nothing usable was found (or the user rejected an episode mismatch).
    """
    media = Path(media)
    dest_dir = Path(dest_dir)
    cache = cache_dir()
    cache.mkdir(parents=True, exist_ok=True)
    dest_dir.mkdir(parents=True, exist_ok=True)

    ep = episode or None
    pick = bool(pick)
    season = extract_season(media.name)
    if not ep and not pick and season is not None and season > 1:
        warn(f"note: season {season} release — Jimaku may number episodes absolutely.")
        warn("      (e.g. S02E01 may be episode 52 overall)")
        if sys.stdin.isatty():
            answer = prompt("Absolute episode number [enter=auto, p=pick from list]: ")
            if answer is None or answer == "":
                pass  # EOF / Enter: auto-detect
            elif answer[:1] in ("p", "P"):
                pick = True
            elif not answer.isdigit():
                print("not a number; auto-detecting", file=sys.stderr)
            else:
                ep = answer
        else:
            print(
                "      rerun with --episode N or --pick if the subtitle is wrong.",
                file=sys.stderr,
            )

    probe = probe_name(media, ep, pick)
    tmp = Path(tempfile.mkdtemp(prefix="probe.", dir=str(cache)))
    try:
        placeholder = tmp / probe
        placeholder.touch()
        jimaku = shutil.which("jimaku-dl") or "jimaku-dl"
        cmd = [jimaku, str(placeholder), "--dest-dir", str(tmp)]
        if anilist:
            cmd += ["--anilist-id", str(anilist)]
        try:
            result = subprocess.run(cmd)
        except OSError:
            return None
        if result.returncode != 0:
            return None

        chosen = _pick_downloaded_subtitle(tmp, probe)
        if chosen is None:
            return None

        if ep and ep.isdigit():
            expected: int | str | None = int(ep)
        elif ep:
            expected = ep
        else:
            expected = extract_episode(media.name)
        found = extract_episode(chosen.name)
        print(f"\nsubtitle file: {chosen.name}", file=sys.stderr)
        if not pick and expected is not None and found is not None and expected != found:
            warn(f"!! episode mismatch: video={expected}, subtitle={found}")
            if not env_flag("ANIME_JP_YES"):
                answer = prompt("Use this subtitle anyway? [y/N] ")
                if answer is None or answer.lower() not in ("y", "yes"):
                    return None

        dest = dest_dir / f"{media.stem}.ja.{chosen.suffix.lstrip('.')}"
        try:
            shutil.copyfile(chosen, dest)
        except OSError:
            return None
        return dest
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def subtitle_path_for(media: str | Path) -> Path | None:
    """Existing external JP subtitle next to media: .ja.ass, then .ja.srt, then .ja.vtt."""
    media = Path(media)
    for ext in (".ja.ass", ".ja.srt", ".ja.vtt"):
        candidate = media.with_name(media.stem + ext)
        if candidate.is_file():
            return candidate
    return None


def has_embedded_jp(video: str | Path) -> bool:
    """True when ffprobe finds a subtitle stream tagged jpn/ja/japanese; False without ffprobe."""
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        return False
    try:
        result = subprocess.run(
            [
                ffprobe,
                "-v", "error",
                "-select_streams", "s",
                "-show_entries", "stream_tags=language",
                "-of", "csv=p=0",
                str(video),
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except OSError:
        return False
    return any(
        re.fullmatch(r"jpn|ja|japanese", line.strip(), re.IGNORECASE)
        for line in result.stdout.splitlines()
    )


def sync_sub(video: str | Path, sub: str | Path) -> Path:
    """Re-time `sub` to `video` with ffsubsync; returns the synced path or original on failure."""
    video = Path(video)
    sub = Path(sub)
    ffsubsync = shutil.which("ffsubsync")
    if not ffsubsync:
        warn("ffsubsync not installed; skipping sync")
        return sub
    out = sub.with_name(f"{sub.stem}.synced{sub.suffix}")
    print("syncing subtitles with ffsubsync (may take a minute)...", file=sys.stderr)
    try:
        result = subprocess.run(
            [ffsubsync, str(video), "-i", str(sub), "-o", str(out)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError:
        result = None
    if result is not None and result.returncode == 0:
        return out
    warn("sync failed; using unsynced subtitle")
    return sub


def fetch_subs(target: str | Path, opts: "Options") -> int:
    """`anime-jp fetch`: directory -> jimaku-dl --rename; single file -> verified sub fetch."""
    raw = str(target)
    path = Path(target).expanduser()
    if not path.exists():
        raise AnimeJPError(f"not found: {raw}")
    require_token()
    if path.is_dir():
        if opts.episode:
            raise AnimeJPError("--episode only works on a single file")
        jimaku = shutil.which("jimaku-dl") or "jimaku-dl"
        try:
            return subprocess.run([jimaku, str(path), "--rename"]).returncode
        except OSError as exc:
            raise AnimeJPError("could not run jimaku-dl") from exc
    sub = fetch_sub_for(path, path.parent, opts.episode, opts.anilist, opts.pick)
    if sub is None:
        raise AnimeJPError("no subtitle found")
    if opts.sync:
        sub = sync_sub(path, sub)
    print(f"subtitles ready: {sub}")
    return 0
