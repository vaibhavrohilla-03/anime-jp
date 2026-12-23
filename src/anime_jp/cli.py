"""Command-line interface: argument parsing, dependency checks, and the commands."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from . import __version__, ui
from .anilist import season_weeks, week_schedule
from .config import (
    AnimeJPError,
    Cancelled,
    cache_dir,
    require_token,
    videos_dir,
)
from .nyaa import SEASON_LOOKBACK, listing_for, search
from .player import find_first_video, mpv_play, mpv_track_args
from .subs import fetch_sub_for, fetch_subs, has_embedded_jp, subtitle_path_for, sync_sub
from .torrent import (
    find_downloaded,
    md5_prefix,
    resolve_torrent,
    review_torrent,
    torrent_info,
    video_entry,
)
from .ui import prompt, warn

USAGE = """\
anime-jp — search, stream and download anime with Japanese subtitles.

Usage:
  anime-jp                          interactive Nyaa search, then pick an action (default)
  anime-jp search [QUERY]           same: search Nyaa for QUERY (prompts if omitted)
  anime-jp search --url [QUERY]     print the chosen .torrent URL only (-u)
  anime-jp search --recent [N]      this season's airing shows, week by week
                                    (default: whole season; N = last N weeks; works with --url)
  anime-jp play <file|dir>          fetch JP subs if needed, then play in mpv
  anime-jp fetch <file|dir>         fetch JP subs only
  anime-jp stream <torrent|magnet|URL|infohash>    stream in mpv with JP subs
  anime-jp download <torrent|magnet|URL|infohash>  download, fetch JP subs, play
  anime-jp help | -h | --help       show this help

Options (play, fetch, stream, download):
  -e, --episode N     absolute episode number (for continuous numbering)
  -a, --anilist ID    AniList ID override (passed to jimaku-dl as --anilist-id)
  -p, --pick          list every subtitle file and pick manually (skips mismatch check)
  -s, --sync          re-time subtitles with ffsubsync (local files and downloads only)
  -t, --delay SEC     subtitle delay in seconds, e.g. 0.5 or -1.2 (signed)
      --embedded      use the release's embedded tracks, skip external subtitle fetch

Environment:
  JIMAKU_API_TOKEN        required for subtitles/streaming/downloading
                          (get one at https://jimaku.cc -> Settings -> API)
  ANIME_JP_VIDEOS         download dir (default ~/Videos/anime)
  ANIME_JP_CACHE          cache dir (default ~/.cache/anime-jp, Windows %LOCALAPPDATA%\\anime-jp\\cache)
  NYAA_CAT                Nyaa category (default 1_2 English-translated; 1_4 raw)
  NYAA_FILTER             Nyaa filter (default 0 all; 1 no remakes; 2 trusted only)
  ANIME_JP_YES=1          skip normal "Proceed?" prompts
  ANIME_JP_ALLOW_UNSAFE=1 bypass the executable-file refusal (not recommended)

Required tools: fzf, mpv, webtorrent (npm install -g webtorrent-cli), jimaku-dl (pipx install jimaku-dl)
Optional tools: ffprobe (embedded JP subtitle detection), ffsubsync (--sync)
Picker: type to filter, Enter select, Esc cancel, c copies the torrent URL when possible.
"""

REQUIRED_TOOLS: tuple[tuple[str, str], ...] = (
    (
        "fzf",
        "apt install fzf | brew install fzf | winget install junegunn.fzf"
        "  (https://github.com/junegunn/fzf#installation)",
    ),
    (
        "mpv",
        "apt install mpv | brew install mpv | winget install mpv"
        "  (https://mpv.io/installation/)",
    ),
    (
        "webtorrent",
        "npm install -g webtorrent-cli  (needs Node.js: https://nodejs.org)",
    ),
    (
        "jimaku-dl",
        "pipx install jimaku-dl  (or: uv tool install jimaku-dl)",
    ),
)

DELAY_RE = re.compile(r"^-?[0-9]+([.][0-9]+)?$")
DEFAULT_VIDEO_EXTS = (".mkv", ".mp4", ".webm")


@dataclass
class Options:
    """Options shared by play, fetch, stream and download."""

    episode: str | None = None
    anilist: str | None = None
    sync: bool = False
    pick: bool = False
    delay: str | None = None
    embedded: bool = False


def _setup_stdio() -> None:
    """Force UTF-8 on stdout/stderr so Japanese titles never crash odd consoles."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except (OSError, ValueError):
            pass


def missing_tools() -> list[tuple[str, str]]:
    """Required tools not found on PATH, as (name, install hint) pairs."""
    return [(name, hint) for name, hint in REQUIRED_TOOLS if shutil.which(name) is None]


def report_missing(missing: list[tuple[str, str]]) -> None:
    print("anime-jp: missing required tools:", file=sys.stderr)
    for name, hint in missing:
        print(f"  {name:<11} {hint}", file=sys.stderr)
    print("anime-jp: install the missing tools and try again", file=sys.stderr)


# --- option parsing ---------------------------------------------------------


def _parse_delay(value: str) -> str:
    if not DELAY_RE.match(value):
        raise AnimeJPError("--delay needs seconds, e.g. --delay 0.5 or --delay=-1.2")
    return value


def parse_opts(argv: list[str]) -> tuple[Options, list[str]]:
    """Parse play/fetch/stream/download options (both --opt value and --opt=value, stop at --)."""
    opts = Options()
    positional: list[str] = []
    i = 0
    n = len(argv)
    while i < n:
        arg = argv[i]
        if arg == "--":
            positional.extend(argv[i + 1:])
            break
        if arg.startswith("--episode="):
            value = arg[len("--episode="):]
            if not value:
                raise AnimeJPError("--episode needs an absolute episode number")
            opts.episode = value
        elif arg in ("-e", "--episode"):
            value = argv[i + 1] if i + 1 < n else ""
            if not value or value.startswith("-"):
                raise AnimeJPError("--episode needs an absolute episode number")
            opts.episode = value
            i += 1
        elif arg.startswith("--anilist="):
            value = arg[len("--anilist="):]
            if not value:
                raise AnimeJPError("--anilist needs an AniList ID")
            opts.anilist = value
        elif arg in ("-a", "--anilist"):
            value = argv[i + 1] if i + 1 < n else ""
            if not value or value.startswith("-"):
                raise AnimeJPError("--anilist needs an AniList ID")
            opts.anilist = value
            i += 1
        elif arg in ("-s", "--sync"):
            opts.sync = True
        elif arg in ("-p", "--pick"):
            opts.pick = True
        elif arg == "--embedded":
            opts.embedded = True
        elif arg.startswith("--delay="):
            opts.delay = _parse_delay(arg[len("--delay="):])
        elif arg in ("-t", "--delay"):
            value = argv[i + 1] if i + 1 < n else ""
            opts.delay = _parse_delay(value)
            i += 1
        elif arg.startswith("-") and arg != "-":
            raise AnimeJPError(f"unknown option: {arg}")
        else:
            positional.append(arg)
        i += 1
    return opts, positional


def _parse_weeks(value: str) -> int:
    if not re.fullmatch(r"[0-9]+", value) or int(value) < 1:
        raise AnimeJPError("--recent needs a positive number of weeks")
    return int(value)


def parse_search(argv: list[str]) -> tuple[bool, bool, int | None, str]:
    """Parse search args. Returns (want_url, recent, weeks or None, query)."""
    want_url = False
    recent = False
    weeks: int | None = None
    words: list[str] = []
    i = 0
    n = len(argv)
    while i < n:
        arg = argv[i]
        if arg in ("--url", "-u"):
            want_url = True
        elif arg == "--recent":
            recent = True
            nxt = argv[i + 1] if i + 1 < n else None
            if nxt is not None and re.fullmatch(r"-?\d+", nxt):
                weeks = _parse_weeks(nxt)
                i += 1
        elif arg.startswith("--recent="):
            recent = True
            weeks = _parse_weeks(arg[len("--recent="):])
        elif arg == "--":
            words.extend(argv[i + 1:])
            break
        elif arg.startswith("-") and arg != "-":
            raise AnimeJPError(f"unknown option: {arg}")
        else:
            words.append(arg)
        i += 1
    return want_url, recent, weeks, " ".join(words).strip()


# --- pickers and actions ----------------------------------------------------


def pick_torrent(query: str) -> str:
    """Search Nyaa (prompting for a query if empty) and return the chosen torrent URL."""
    query = query.strip()
    if not query:
        if not sys.stdin.isatty():
            raise AnimeJPError("empty query")
        query = (prompt("Search Nyaa: ") or "").strip()
        if not query:
            raise AnimeJPError("empty query")
    releases = search(query)
    if not releases:
        raise AnimeJPError(f"no results for: {query}")
    return ui.pick_release([release.row() for release in releases], query)


def _field(parts: list[str], index: int) -> str:
    return parts[index] if index < len(parts) else ""


def pick_recent(back: int | None) -> str:
    """Season browser: choose a week, choose an airing show, then choose a Nyaa release."""
    weeks = season_weeks(back=back or 0)
    if not weeks:
        raise AnimeJPError("no weeks in the current season")
    key, label = ui.pick_week(weeks)
    print(f"loading {label} schedule from AniList…", file=sys.stderr)
    rows = week_schedule(key)
    if not rows:
        raise AnimeJPError(f"no episodes aired in {label}")
    when = f"{label} (so far)" if label == "This week" else label

    while True:
        selected = ui.pick_show(rows, when, len(rows))
        parts = selected.split("\t")
        title = _field(parts, 2)
        names = [_field(parts, 3), _field(parts, 4)]
        names.extend(_field(parts, 5).split("|"))
        listing = listing_for(key - SEASON_LOOKBACK, names)
        if listing:
            return ui.pick_release([release.row() for release in listing], title)
        print(
            f"no recent Nyaa releases found for {title} — pick another show",
            file=sys.stderr,
        )


def do_download_only(ident: str) -> int:
    """Download the torrent's files into ANIME_JP_VIDEOS without fetching subtitles."""
    videos = videos_dir()
    try:
        videos.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise AnimeJPError(f"could not create {videos}: {exc}") from exc
    resolved = resolve_torrent(ident)
    exe = shutil.which("webtorrent") or "webtorrent"
    try:
        return subprocess.run([exe, "download", resolved, "--out", str(videos)]).returncode
    except OSError as exc:
        raise AnimeJPError("could not run webtorrent") from exc


def action_menu(torrent: str) -> int:
    """Ask what to do with the chosen torrent and run it."""
    choice = ui.pick_action()
    if choice == ui.ACTION_STREAM:
        return do_stream(torrent, Options())
    if choice == ui.ACTION_DOWNLOAD_PLAY:
        return do_download(torrent, Options())
    if choice == ui.ACTION_DOWNLOAD_ONLY:
        return do_download_only(torrent)
    return 0


def do_play_local(target: str, opts: Options) -> int:
    """`play`: reuse or fetch a JP subtitle for a local video, then play it in mpv."""
    require_token()
    raw = target
    path = Path(target).expanduser()
    if not path.exists():
        raise AnimeJPError(f"not found: {raw}")
    if path.is_dir():
        if opts.episode:
            raise AnimeJPError("--episode only works on a single file")
        video = find_first_video(path)
        if video is None:
            raise AnimeJPError("no video files found")
        path = video

    if opts.embedded or has_embedded_jp(path):
        print("using embedded subtitle track (--slang=jpn)")
        return mpv_play(path, None, opts.delay)
    sub = subtitle_path_for(path)
    if sub is None:
        sub = fetch_sub_for(path, path.parent, opts.episode, opts.anilist, opts.pick)
        if sub is None:
            warn("warning: no JP subtitle found; playing without external subs")
    if opts.sync and sub is not None:
        sub = sync_sub(path, sub)
    return mpv_play(path, sub, opts.delay)


def do_stream(ident: str, opts: Options) -> int:
    """`stream`: fetch subs into the cache, then stream the torrent through webtorrent + mpv."""
    require_token()
    cache = cache_dir()
    try:
        cache.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise AnimeJPError(f"could not create cache dir {cache}: {exc}") from exc
    resolved = resolve_torrent(ident)
    info = torrent_info(resolved)
    entry = video_entry(info)
    if entry is None:
        raise AnimeJPError("no video file found inside torrent")
    index, name = entry
    review_torrent(info)

    subdir = cache / "subs" / md5_prefix(name)
    try:
        subdir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise AnimeJPError(f"could not create subtitle dir {subdir}: {exc}") from exc
    # jimaku-dl only parses the filename, so an empty placeholder is enough to fetch
    # subtitles before any video data has been downloaded.
    placeholder_name = name
    if os.name == "nt":
        placeholder_name = re.sub(r'[<>:"/\\|?*]', "_", name)
    placeholder = subdir / placeholder_name
    try:
        placeholder.touch()
    except OSError as exc:
        raise AnimeJPError(f"could not create subtitle placeholder: {exc}") from exc

    sub: Path | None = None
    if opts.embedded:
        print("using embedded subtitle/audio tracks from the release")
    else:
        sub = fetch_sub_for(placeholder, subdir, opts.episode, opts.anilist, opts.pick)

    player_args = " ".join(mpv_track_args(opts.delay))
    exe = shutil.which("webtorrent") or "webtorrent"
    if sub is not None:
        if opts.sync:
            print(
                "--sync needs the full audio track; while streaming use --delay or mpv z/x keys",
                file=sys.stderr,
            )
        print(f"streaming {name}")
        cmd = [
            exe, resolved, "--mpv", "-s", str(index),
            "--subtitles", str(sub),
            f"--player-args={player_args}",
        ]
    else:
        print(f"streaming {name} (no external subtitle)")
        cmd = [exe, resolved, "--mpv", "-s", str(index), f"--player-args={player_args}"]
    try:
        return subprocess.run(cmd).returncode
    except OSError as exc:
        raise AnimeJPError("could not run webtorrent") from exc


def do_download(ident: str, opts: Options) -> int:
    """`download`: fetch the largest video via webtorrent, get subs, then play in mpv."""
    require_token()
    videos = videos_dir()
    try:
        videos.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise AnimeJPError(f"could not create {videos}: {exc}") from exc
    resolved = resolve_torrent(ident)
    info = torrent_info(resolved)
    entry = video_entry(info)
    if entry is None:
        raise AnimeJPError("no video file found inside torrent")
    index, name = entry
    review_torrent(info)

    print(f"downloading {name} -> {videos}")
    exe = shutil.which("webtorrent") or "webtorrent"
    try:
        result = subprocess.run(
            [exe, "download", resolved, "--out", str(videos), "-s", str(index)]
        )
    except OSError as exc:
        raise AnimeJPError("could not run webtorrent") from exc
    if result.returncode != 0:
        return result.returncode
    out = find_downloaded(videos, name)
    if out is None:
        raise AnimeJPError("download finished but file not found")

    if opts.embedded or has_embedded_jp(out):
        print("using embedded subtitle track (--slang=jpn)")
        return mpv_play(out, None, opts.delay)
    sub = subtitle_path_for(out)
    if sub is None:
        sub = fetch_sub_for(out, out.parent, opts.episode, opts.anilist, opts.pick)
        if sub is None:
            warn("warning: no JP subtitle found; playing without external subs")
    if opts.sync and sub is not None:
        sub = sync_sub(out, sub)
    return mpv_play(out, sub, opts.delay)


# --- commands ---------------------------------------------------------------


def cmd_search(argv: list[str]) -> int:
    want_url, recent, weeks, query = parse_search(argv)
    if recent:
        if query:
            raise AnimeJPError(
                f"--recent lists everything; drop the search term '{query}'"
            )
        url = pick_recent(weeks)
    else:
        url = pick_torrent(query)
    if want_url:
        print(url)
        return 0
    return action_menu(url)


def cmd_play(argv: list[str]) -> int:
    opts, positional = parse_opts(argv)
    if not positional:
        raise AnimeJPError("file or directory required")
    return do_play_local(positional[0], opts)


def cmd_fetch(argv: list[str]) -> int:
    opts, positional = parse_opts(argv)
    if not positional:
        raise AnimeJPError("file or directory required")
    return fetch_subs(positional[0], opts)


def cmd_stream(argv: list[str]) -> int:
    opts, positional = parse_opts(argv)
    if not positional:
        raise AnimeJPError("torrent, magnet or URL required")
    return do_stream(positional[0], opts)


def cmd_download(argv: list[str]) -> int:
    opts, positional = parse_opts(argv)
    if not positional:
        raise AnimeJPError("torrent, magnet or URL required")
    return do_download(positional[0], opts)


def main(argv: list[str] | None = None) -> int:
    """CLI entry point. Returns the process exit code."""
    _setup_stdio()
    args = list(sys.argv[1:] if argv is None else argv)
    command = args[0] if args else "search"
    rest = args[1:]

    # fzf runs these helpers for previews and the c-to-copy key, so they must work
    # without the dependency check or JIMAKU_API_TOKEN.
    if command in ("_preview", "_clip"):
        return ui.run_helper(command, rest)
    if command in ("help", "-h", "--help"):
        print(USAGE)
        return 0

    missing = missing_tools()
    if missing:
        report_missing(missing)
        return 1

    try:
        if command == "search":
            return cmd_search(rest)
        if command == "play":
            return cmd_play(rest)
        if command == "fetch":
            return cmd_fetch(rest)
        if command == "stream":
            return cmd_stream(rest)
        if command == "download":
            return cmd_download(rest)
        raise AnimeJPError(f"unknown command '{command}' (try: anime-jp help)")
    except Cancelled:
        return 130
    except AnimeJPError as exc:
        print(f"anime-jp: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
