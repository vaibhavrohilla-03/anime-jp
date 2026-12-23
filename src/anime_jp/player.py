"""mpv playback and local media discovery."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from .config import AnimeJPError

MPV_TRACK_ARGS = (
    "--alang=jpn,ja,japanese,jp",
    "--slang=jpn,ja,japanese,jp",
    "--sub-auto=fuzzy",
)
LOCAL_VIDEO_EXTS = (".mkv", ".mp4", ".webm")


def mpv_track_args(delay: str | None = None) -> list[str]:
    """Track-selection args shared by local playback and webtorrent streaming."""
    args = list(MPV_TRACK_ARGS)
    if delay is not None:
        args.append(f"--sub-delay={delay}")
    return args


def mpv_args(
    media: Path | str, sub: Path | str | None = None, delay: str | None = None
) -> list[str]:
    """Full mpv argv: track args, optional --sub-file/--sub-delay, then `-- <media>`."""
    args = list(MPV_TRACK_ARGS)
    if sub is not None and Path(sub).is_file():
        args.append(f"--sub-file={sub}")
    if delay is not None:
        args.append(f"--sub-delay={delay}")
    args += ["--", str(media)]
    return args


def mpv_play(
    media: Path | str, sub: Path | str | None = None, delay: str | None = None
) -> int:
    """Play `media` in mpv (with optional subtitle and delay); returns mpv's exit code."""
    exe = shutil.which("mpv") or "mpv"
    try:
        return subprocess.run([exe, *mpv_args(media, sub, delay)]).returncode
    except OSError as exc:
        raise AnimeJPError("could not run mpv (is it installed?)") from exc


def find_first_video(directory: Path) -> Path | None:
    """First regular video file (*.mkv, *.mp4, *.webm) in `directory`, sorted by name."""
    try:
        candidates = sorted(
            entry
            for entry in directory.iterdir()
            if entry.is_file() and entry.suffix.lower() in LOCAL_VIDEO_EXTS
        )
    except OSError:
        return None
    return candidates[0] if candidates else None
