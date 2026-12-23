"""Configuration: paths, environment variables, user agent, and shared error types."""
from __future__ import annotations

import os
import sys
from pathlib import Path

APP = "anime-jp"
USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64) anime-jp"


class AnimeJPError(Exception):
    """Fatal user-facing error: printed as 'anime-jp: <message>', exit code 1."""


class Cancelled(Exception):
    """User cancelled a picker or prompt (Esc / Ctrl-C): exit code 130, no message."""


def _env_path(name: str) -> Path | None:
    value = os.environ.get(name, "").strip()
    return Path(value).expanduser() if value else None


def cache_dir() -> Path:
    """Cache root: ANIME_JP_CACHE, else ~/.cache/anime-jp (Windows: %LOCALAPPDATA%\\anime-jp\\cache)."""
    override = _env_path("ANIME_JP_CACHE")
    if override:
        return override
    if sys.platform == "win32":
        local = os.environ.get("LOCALAPPDATA")
        base = Path(local) if local else Path.home() / "AppData" / "Local"
        return base / "anime-jp" / "cache"
    return Path.home() / ".cache" / "anime-jp"


def videos_dir() -> Path:
    """Download directory: ANIME_JP_VIDEOS, else ~/Videos/anime."""
    return _env_path("ANIME_JP_VIDEOS") or Path.home() / "Videos" / "anime"


def nyaa_category() -> str:
    """Nyaa category id (NYAA_CAT, default 1_2 English-translated; 1_4 raw)."""
    return os.environ.get("NYAA_CAT") or "1_2"


def nyaa_filter() -> str:
    """Nyaa filter id (NYAA_FILTER, default 0 all; 1 no remakes; 2 trusted only)."""
    return os.environ.get("NYAA_FILTER") or "0"


def env_flag(name: str) -> bool:
    """True when the environment variable is exactly '1' (ANIME_JP_YES / ANIME_JP_ALLOW_UNSAFE)."""
    return os.environ.get(name) == "1"


def require_token() -> None:
    """Fail with the standard hint unless JIMAKU_API_TOKEN is set."""
    if not os.environ.get("JIMAKU_API_TOKEN"):
        raise AnimeJPError(
            "set JIMAKU_API_TOKEN (get one at https://jimaku.cc -> Settings -> API)"
        )
