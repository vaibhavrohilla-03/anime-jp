# anime-jp

Search Nyaa, pick a release with fzf, and stream or download anime with Japanese subtitles fetched from Jimaku — all from one small cross-platform Python command.

`anime-jp` is a zero-runtime-dependency Python (3.10+) port of a Bash workflow. It runs on Linux, macOS and native Windows (PowerShell, cmd and Windows Terminal) and delegates playback and torrenting to `mpv` and `webtorrent-cli`, so there is nothing to build.

## Features

- **Interactive Nyaa search** — RSS results in an fzf picker with trusted/remake flags, seeders, size, live title preview, and `c` to copy the `.torrent` URL when a clipboard backend is available.
- **Scriptable search** — `anime-jp search --url "query"` prints only the chosen torrent URL and exits, so other scripts can consume it.
- **Season browser** — `anime-jp search --recent [N]` lists this season's airing shows week by week from AniList, then finds the matching Nyaa releases.
- **Japanese subtitles** — fetches matching JP subtitles through `jimaku-dl`, installs them beside the video as `<video stem>.ja.<ext>`, reuses existing `.ja.ass/.ja.srt/.ja.vtt`, and guards against episode mismatches.
- **Stream, download, or download + play** — streams the video inside the torrent directly into mpv with `webtorrent --mpv`, downloads the video then plays it, or downloads only.
- **Embedded subtitle support** — detects embedded Japanese subtitle tracks with `ffprobe` (optional) or force embedded mode with `--embedded`.
- **Subtitle timing helpers** — `--delay SEC` passes a subtitle delay to mpv; `--sync` retimes subtitles to local audio with `ffsubsync` (optional).
- **Torrent review** — shows the file list and total size before streaming/downloading, warns about executable/script files and refuses them unless you explicitly confirm or opt in with `ANIME_JP_ALLOW_UNSAFE=1`.
- **Clipboard support** — native tools on each platform (`wl-copy`/`xclip`/`xsel`, `pbcopy`, `clip.exe`/PowerShell) with an OSC 52 terminal fallback for SSH sessions.
- **No hidden runtime dependencies** — Python standard library only; external programs are invoked with argument lists, resolved via `PATH`, never through a shell.

## Disclaimer

`anime-jp` is an unofficial client and is not affiliated with Nyaa, AniList, Jimaku, mpv or webtorrent.

All search data, schedules, torrent metadata and subtitles come from third-party services and from other users. This project does not host, mirror or distribute any media or subtitle files. You are responsible for making sure your use of torrents, streams and subtitles complies with the laws of your country and with the terms of service of the sites involved. Use it only with content you are allowed to access.

## Prerequisites

Required tools:

| Tool | Linux (Debian/Ubuntu) | Linux (Fedora) | macOS | Windows | Notes |
| --- | --- | --- | --- | --- | --- |
| Python ≥ 3.10 | `sudo apt install python3 python3-pip` | `sudo dnf install python3 python3-pip` | `brew install python` | `winget install Python.Python.3.12` | <https://www.python.org/downloads/> |
| pipx (or uv) | `python3 -m pip install --user pipx` or `sudo apt install pipx` | `sudo dnf install pipx` or `pip install --user pipx` | `brew install pipx` (or `brew install uv`) | `py -m pip install --user pipx` (or `winget install astral-sh.uv`) | <https://pipx.pypa.io/> · <https://docs.astral.sh/uv/> |
| Node.js + webtorrent-cli | Install Node.js 18+ from your distro or <https://nodejs.org>, then `npm install -g webtorrent-cli` | Same | `brew install node` then `npm install -g webtorrent-cli` | `winget install OpenJS.NodeJS.LTS` then `npm install -g webtorrent-cli` | Provides the `webtorrent` command. <https://github.com/webtorrent/webtorrent-cli> |
| mpv | `sudo apt install mpv` | `sudo dnf install mpv` | `brew install mpv` | `winget install mpv` or `scoop install mpv` | <https://mpv.io/installation/> |
| fzf | `sudo apt install fzf` | `sudo dnf install fzf` | `brew install fzf` | `winget install junegunn.fzf` or `scoop install fzf` | <https://github.com/junegunn/fzf> |
| jimaku-dl | `pipx install jimaku-dl` (or `uv tool install jimaku-dl`) | Same | Same | Same | <https://pypi.org/project/jimaku-dl/> |

Optional tools:

| Tool | Linux | macOS | Windows | Used for |
| --- | --- | --- | --- | --- |
| `ffprobe` (FFmpeg) | `sudo apt install ffmpeg` / `sudo dnf install ffmpeg` | `brew install ffmpeg` | `winget install Gyan.FFmpeg` or `scoop install ffmpeg` | Detecting embedded Japanese subtitle tracks. <https://ffmpeg.org/download.html> |
| `ffsubsync` | `pipx install ffsubsync` (or `uv tool install ffsubsync`) | Same | Same | `--sync` subtitle retiming. <https://github.com/smacke/ffsubsync> |
| Clipboard tool | `sudo apt install wl-clipboard` (Wayland) or `sudo apt install xclip` / `xsel` (X11) | Built-in `pbcopy` | Built-in `clip.exe` and PowerShell | The `c` key in the release picker. Without one, ANSI OSC 52 is used. |

Notes:

- A **Nerd Font / Unicode-capable terminal** is recommended; the picker uses `…` as the truncation marker.
- On Windows, **Windows Terminal** is recommended for colours, UTF-8 and OSC 52 support.
- After installing Node.js, open a new terminal so `npm` and the global `webtorrent` binary are on `PATH`.
- Run `anime-jp help` once after setup. The program checks every required tool at startup and lists **all** missing ones with install hints.

## Installation

Install directly from GitHub with pipx:

```bash
pipx install git+https://github.com/vaibhavrohilla-03/anime-jp.git
```

or with uv:

```bash
uv tool install git+https://github.com/vaibhavrohilla-03/anime-jp.git
```

Install from a local clone:

```bash
git clone https://github.com/vaibhavrohilla-03/anime-jp.git
cd anime-jp
pipx install .
# or: uv tool install .
```

Development install:

```bash
python3 -m venv .venv
source .venv/bin/activate        # Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -e ".[dev]"
pytest
```

Verify the installation:

```bash
anime-jp help
```

`help`, `-h` and `--help` do not require the external tools, the Jimaku token or network access.

## Jimaku API token

Subtitles come from [Jimaku](https://jimaku.cc). Create a free account, open **Settings → API** and copy your API token.

Set it as an environment variable — do not put it on the command line or commit it:

```bash
# bash / zsh (add to ~/.bashrc or ~/.zshrc to persist)
export JIMAKU_API_TOKEN="your-token-here"

# fish
set -gx JIMAKU_API_TOKEN "your-token-here"
```

```powershell
# PowerShell (current session)
$env:JIMAKU_API_TOKEN = "your-token-here"

# PowerShell (persist for the current user, then open a new terminal)
[Environment]::SetEnvironmentVariable("JIMAKU_API_TOKEN", "your-token-here", "User")
```

```bat
:: cmd.exe (persist for the current user, then open a new terminal)
setx JIMAKU_API_TOKEN "your-token-here"
```

The token is only needed for operations that fetch subtitles, stream or download. `search --url` and the season browser work without it. If it is missing when needed, `anime-jp` prints:

```text
set JIMAKU_API_TOKEN (get one at https://jimaku.cc -> Settings -> API)
```

## Usage

```text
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
```

### Examples

```bash
# Interactive search -> release picker -> action menu (stream / download+play / download only)
anime-jp

# Search with a query (picked release opens the action menu)
anime-jp search "frieren"
anime-jp search "sousou no frieren"

# Print only the chosen .torrent URL and exit (no action menu, no token needed)
anime-jp search --url "frieren"

# Save the URL in bash/zsh, then pass it to another command
url=$(anime-jp search --url "frieren") || exit 1
anime-jp stream "$url" --episode 12 --delay 0.4
```

```powershell
# Save the URL in PowerShell (check exit code because stderr is not a return value)
$url = anime-jp search --url "frieren"
if ($LASTEXITCODE -ne 0) { throw "search failed" }
anime-jp stream $url --episode 12 --delay 0.4
```

```bat
:: cmd.exe one-liner
for /f "delims=" %u in ('anime-jp search --url "frieren"') do anime-jp stream "%u" --episode 12 --delay 0.4
```

```bash
# Season browser: this season's airing shows, week by week (whole season by default)
anime-jp search --recent

# Only the last 2 weeks; N must be a positive integer
anime-jp search --recent 2
anime-jp search --recent=2

# Season browser in script mode: print only the chosen .torrent URL
anime-jp search --url --recent
anime-jp search -u --recent 2

# Stream a torrent URL, magnet link or infohash with Japanese subtitles
anime-jp stream "https://nyaa.si/download/123456.torrent" --episode 12 --delay 0.4
anime-jp stream "magnet:?xt=urn:btih:EXAMPLE" -e 12 -t -0.5

# Download the largest video, fetch subtitles, sync them with ffsubsync, then play
anime-jp download "https://nyaa.si/download/123456.torrent" --episode 12 --sync

# Release with embedded Japanese audio/subtitles: skip external subtitle fetch
anime-jp download "https://nyaa.si/download/123456.torrent" --embedded
anime-jp stream "magnet:?xt=urn:btih:EXAMPLE" --embedded

# Play a local video or the first video file in a directory (reusing or fetching subs)
anime-jp play ~/Videos/anime
anime-jp play "Show - 01.mkv" --delay -1.2
anime-jp play "Show - 01.mkv" --episode 52 --sync

# Fetch subtitles only for a single file, or for every video in a directory
anime-jp fetch "Show - 01.mkv" --pick
anime-jp fetch "Show - 01.mkv" --anilist 154587 --episode 12
anime-jp fetch ~/Videos/anime

# Help
anime-jp help
```

### Options for `play`, `fetch`, `stream`, `download`

Both `--opt value` and `--opt=value` work; short forms may be used; option parsing stops at `--`.

| Option | Meaning |
| --- | --- |
| `-e, --episode N` | Absolute episode number override. Use it when the release numbers episodes per season but the subtitle service numbers them continuously (or vice versa). Rejected for directories. |
| `-a, --anilist ID` | AniList ID override, passed to `jimaku-dl` as `--anilist-id`. Helpful when automatic title matching picks the wrong entry. |
| `-p, --pick` | Let `jimaku-dl` list every subtitle file so you pick manually; skips the episode mismatch check. Also allows Jimaku's own interactive picker to appear. |
| `-s, --sync` | Retime subtitles with `ffsubsync` for local files and downloads. Requires `ffsubsync`; ignored with a note while streaming. |
| `-t, --delay SEC` | Subtitle delay in seconds passed to mpv as `--sub-delay=SEC`. Signed float such as `0.4`, `-1.2` or `0`. |
| `--embedded` | Use the release's embedded audio/subtitle tracks and skip external subtitle lookup. |

### Environment variables

| Variable | Default | Purpose |
| --- | --- | --- |
| `JIMAKU_API_TOKEN` | unset | **Required** for subtitles, streaming, downloading and playing. Get it at <https://jimaku.cc> → Settings → API. |
| `ANIME_JP_VIDEOS` | `~/Videos/anime` | Where downloads are saved and where `webtorrent download --out` points. |
| `ANIME_JP_CACHE` | Linux/macOS: `~/.cache/anime-jp`; Windows: `%LOCALAPPDATA%\anime-jp\cache` | Cache for resolved `.torrent` files, subtitle probe temp dirs and stream subtitle files. |
| `NYAA_CAT` | `1_2` (English-translated) | Nyaa category id. Use `1_4` for raw Japanese releases or another Nyaa category id. |
| `NYAA_FILTER` | `0` (all) | Nyaa filter: `0` all, `1` no remakes, `2` trusted only. |
| `ANIME_JP_YES` | unset | Set to `1` to skip normal "Proceed?" prompts (and the subtitle mismatch prompt). Unsafe-file confirmation is still required. |
| `ANIME_JP_ALLOW_UNSAFE` | unset | Set to `1` to bypass the refusal for torrents containing executable/script files. A loud warning is still printed. |

### Season browser

`anime-jp search --recent [N]` uses calendar quarters as seasons (start on Jan 1, Apr 1, Jul 1 or Oct 1). Weeks are Monday-based, from the Monday of the week containing the season start through the current Monday. By default every week of the season is offered; `--recent N` (or `--recent=N`) limits the menu to the last N weeks.

If the season has only one week so far, the week menu is skipped. Picking a week loads the AniList airing schedule for `[week start, min(week start + 7 days, now)]`, filters to non-adult anime episodes with an episode number, groups multiple episodes of the same show into one row and shows a picker with local airing time, episode label (`ep N` or `ep N-M`) and title. Choosing a show searches Nyaa using the cleaned romaji/English titles and synonyms (with a season-suffix-stripped variant) and keeps releases from the week start minus 7 days onward. The first candidate with results wins. If none match, it prints `no recent Nyaa releases found for <title> — pick another show` and reopens the show picker.

`--recent` cannot be combined with a search term; use one or the other. `N` must be a positive integer.

## Picker controls

| Context | Key / action |
| --- | --- |
| Release picker (Nyaa rows) | Type to filter, `↑`/`↓` (or `Ctrl-K`/`Ctrl-J`) to move, `Enter` to choose, `Esc` or `Ctrl-C` to cancel (exit code 130). The preview pane under the list wraps the first four columns at ~110 columns. |
| Release picker — `c` | Copies the highlighted `.torrent` URL when a clipboard backend is available. The header changes to `URL copied — c to copy again, enter to select`. If no backend is detected the binding is omitted. |
| Week menu | Type to filter, `↑`/`↓` to move, `Enter` to pick a week, `Esc`/`Ctrl-C` to cancel. Labels are `This week`, `Last week`, or `Week of 26 Oct`. |
| Show picker | Type to filter by show, `↑`/`↓` to select, `Enter` to search Nyaa for releases of that show, `Esc`/`Ctrl-C` to cancel. |
| Action menu | `↑`/`↓` then `Enter` to choose `Stream now (mpv, JP audio + JP subs)`, `Download + subs, then play` or `Download only`. `Esc`/`Ctrl-C` cancels. |
| Prompts (`Proceed? [Y/n]`, episode mismatch, unsafe torrent, season hint) | Type the answer and press `Enter` — an empty answer accepts the default shown in brackets (`[Y/n]` → yes). `Esc` at an empty input or `Ctrl-C` cancels with exit code 130. |

## Typical workflow

1. Run `anime-jp` or `anime-jp search "frieren"` and pick a release.
2. Choose **Stream now** to start watching immediately without keeping the file, or **Download + subs, then play** to save it under `ANIME_JP_VIDEOS` and play it after subtitles are installed. **Download only** just downloads without subtitles or playback.
3. If the subtitle timing is off, adjust with `--delay 0.3` / `--delay=-0.3`, or press `x`/`z` in mpv to nudge the subtitle delay in 0.1 s steps while playing.
4. If the wrong subtitle or episode was fetched, rerun with `--episode N` (absolute numbering), `--anilist ID`, or `--pick` to choose manually from Jimaku's list.
5. For long-running local playback, use `--sync` to retime subtitles once with `ffsubsync`, or `--embedded` when the release ships its own Japanese tracks.
6. Use `anime-jp search --recent` weekly to see what is airing this season and jump straight to Nyaa releases.

## How it works

- **Search** — `search` requests `https://nyaa.si/?page=rss&q=<query>&c=<NYAA_CAT>&f=<NYAA_FILTER>` with a browser-like User-Agent and a ~25 s timeout. RSS items are parsed with the `nyaa` namespace (`title`, `link`, `nyaa:size`, `nyaa:seeders`, `nyaa:trusted`, `nyaa:remake`, `pubDate`). Each result is rendered as a tab-separated row: coloured flag (`[T]` green trusted, `[R]` yellow remake, `[ ]` dim otherwise), seeders (5-column right-aligned), size (9-column right-aligned), title, torrent URL and upload epoch. fzf shows the first four columns and returns the torrent URL. The preview calls `python -m anime_jp _preview`, and `c` calls `_clip`, so no POSIX shell pipeline is involved.
- **Season browser** — AniList's GraphQL `Page` query fetches `airingSchedules` between the week start and `now`, paginated until `hasNextPage` is false. Entries are filtered to `type == ANIME`, non-adult, and a non-null episode; episodes are grouped by media id (`ep N` or `ep N-M`) and sorted by first airing time. Titles are cleaned of punctuation Nyaa searches dislike, synonyms are whitespace-normalized and joined with `|`, and release queries stop at the first candidate that has a result uploaded since `week_start - 7 days`.
- **Subtitles** — subtitle lookup requires `JIMAKU_API_TOKEN`. For a single video, a probe filename is built to steer `jimaku-dl`'s episode parser: the original filename by default, or `<title> EP<N>.mkv` with `--episode N`, or `<title> EP00.mkv` when `--pick` is used without an episode override (Jimaku treats episode 0 as "no episode filter, list everything"). The probe runs in a temporary dir under the cache; the newest `.ass`, `.srt` or `.vtt` is chosen and copied next to the video as `<video stem>.ja.<ext>`. Existing `.ja.ass`, `.ja.srt`, `.ja.vtt` files are reused before any network call. Season markers like `S02E01` trigger a note and an interactive prompt for the absolute episode when an override was not supplied. If the video episode and subtitle episode are both known and differ, you are warned and asked before installing. `fetch` on a directory runs `jimaku-dl <dir> --rename`.
- **Torrents and streaming** — `http(s)` torrent URLs are downloaded once into `<cache>/torrents/` (cache key: first 12 hex chars of MD5 of the URL) and passed to `webtorrent`. `webtorrent info` supplies file metadata as JSON; the largest `.mkv/.mp4/.avi/.webm/.m4v/.mov` file is selected. Before any stream or download, the file list and total size are printed (up to 30 files) and any path ending in an executable/script extension triggers a red warning and confirmation prompt unless `ANIME_JP_ALLOW_UNSAFE=1` is set. Streaming fetches subtitles first using a placeholder name in `<cache>/subs/<md5(name)[:12]>/` (so no video bytes are needed), then runs `webtorrent <id> --mpv -s <index>` with the subtitle path and track arguments passed to mpv. Downloads run `webtorrent download <id> --out <videos> -s <index>`, locate the saved file and then reuse/fetch subtitles before playing.
- **Playback** — mpv is launched with Japanese audio and subtitle track preferences (`--alang=jpn,ja,japanese,jp --slang=jpn,ja,japanese,jp --sub-auto=fuzzy`), an optional `--sub-file=...` and `--sub-delay=...`, followed by `-- <media>`. Exit codes from mpv and webtorrent are passed through.
- **Embedded subtitles / sync** — `ffprobe` is queried for subtitle stream languages; a `jpn`, `ja` or `japanese` tag enables embedded-track playback. `--sync` runs `ffsubsync <video> -i <subtitle> -o <video stem>.ja.synced.<ext>` and falls back to the original subtitle with a warning if `ffsubsync` is missing or fails.
- **Clipboard** — On Linux, `wl-copy` (if `WAYLAND_DISPLAY` is set), `xclip -selection clipboard -i` (if `DISPLAY` is set) or `xsel --clipboard --input` are tried; on macOS `pbcopy`; on Windows `clip.exe` for ASCII text and PowerShell `Set-Clipboard` for Unicode. If none is available, the hidden `_clip` helper writes an OSC 52 escape sequence to the controlling terminal (or console output on Windows), which works in many SSH terminals.
- **Startup checks** — `fzf`, `mpv`, `webtorrent` and `jimaku-dl` are checked at startup; all missing ones are printed together with install hints and the process exits non-zero. The hidden helper subcommands run before this check so fzf previews and clipboard handling never fail due to a missing tool.

## Platform notes and troubleshooting

- **Missing tools at startup** — the message lists every missing required tool with a hint. Install them and reopen the terminal. Optional tools (`ffprobe`, `ffsubsync`, clipboard helpers) are never required at startup.
- **Token not set** — `anime-jp` prints `set JIMAKU_API_TOKEN (get one at https://jimaku.cc -> Settings -> API)` right before anything that needs subtitles or torrent access. Export the variable in the shell where you run `anime-jp`.
- **No results / blocked requests / rate limits** — if Nyaa returns nothing, try a shorter romaji title, set `NYAA_CAT=1_4` for raw releases, or relax `NYAA_FILTER`. If the request fails, you will see `Nyaa request failed (blocked?)`: Nyaa may be temporarily unreachable or rate-limiting you; wait and retry. AniList failures show `could not load the schedule`.
- **Seeders matter** — a release with 0 seeders may never start or may stall. Prefer rows with plenty of seeders; `webtorrent` needs peers before mpv receives the video.
- **First play waits for metadata** — `webtorrent info` and the first `--mpv` launch contact the swarm. Streaming normally starts after a few seconds; on slow swarms give it a moment before assuming it failed.
- **Wrong or missing subtitle** — Jimaku may number episodes differently from the release, especially for multi-season shows. If the episode numbers differ, rerun with `--episode N` (absolute number) or `--pick` to pick from Jimaku's list; use `--anilist ID` when the show matched the wrong entry. `fetch` on a single file prints `no subtitle found` when nothing was downloaded. When subtitles cannot be fetched during `play`/`download`, a warning is printed and playback continues without external subtitles.
- **Season hint prompt** — when the filename has `S02E01`/`Season 2` and no `--episode`, `anime-jp` warns that Jimaku may use absolute numbering (e.g. `S02E01 may be episode 52 overall`) and asks `Absolute episode number [enter=auto, p=pick from list]: `. Press Enter to auto-detect, `p` to use the interactive picker, or type the number. In non-interactive shells the same note tells you to rerun with `--episode N` or `--pick`.
- **`ffsubsync` is slow or skipped** — syncing can take a minute or more. If `ffsubsync` is not installed you will see `ffsubsync not installed; skipping sync` and the original subtitle is used. On failure you will see `sync failed; using unsynced subtitle`. `--sync` is not supported while streaming because the full audio track is not on disk yet; use `--delay` or mpv keys instead.
- **Subtitle timing** — pass `--delay 0.4` (or `--delay=-0.4`) to start with an offset. During mpv playback press `x`/`z` to nudge the subtitle delay in 0.1 s steps.
- **`c` does nothing in the picker** — install a clipboard tool for your session (for example `wl-clipboard` on Wayland, `xclip` or `xsel` on X11) or use a terminal that supports OSC 52 (Windows Terminal, kitty, WezTerm, iTerm2, recent foot/alacritty). Over SSH, OSC 52 needs to be allowed by your terminal; if neither works the `c` binding is omitted.
- **Windows: `webtorrent --mpv` cannot find mpv** — make sure `mpv.exe` is on `PATH` and visible in the same terminal where you run `anime-jp`. `anime-jp` itself launches mpv for local playback, but webtorrent spawns mpv for streams, so both need the same `PATH`. Windows Terminal is recommended for UTF-8 and colours.
- **Windows clipboard** — `clip.exe` is only used for ASCII text because it decodes redirected input with the console code page; Unicode text goes through PowerShell `Set-Clipboard`, with OSC 52 as the fallback.
- **macOS** — everything works from a normal Terminal/iTerm session; `pbcopy` is built in. If Homebrew tools are not found, check `brew shellenv` has been added to your shell profile.
- **Linux Wayland/X11** — clipboard detection depends on `WAYLAND_DISPLAY` or `DISPLAY`. Under a bare TTY, OSC 52 is used.
- **Directories** — `anime-jp play <dir>` plays the first video file (sorted by name, `.mkv`/`.mp4`/`.webm` only); `--episode` is rejected for directories. `anime-jp fetch <dir>` forwards the directory to `jimaku-dl --rename`.
- **Config files** — none; all settings are environment variables. `.env` files are ignored by git and are not loaded automatically.

## Development

Requirements: Python ≥ 3.10 and `pytest` (only development dependency).

```bash
python3 -m venv .venv
source .venv/bin/activate        # Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -e ".[dev]"
pytest
```

The test suite is offline, uses `tmp_path` and finishes in well under 10 seconds. It covers Nyaa RSS parsing and URLs, title cleaning and candidate generation, AniList pagination/grouping/week logic, filename probing and episode/season regexes, subtitle fetching and mismatch handling, torrent metadata, the executable-file refusal, size formatting, option parsing, clipboard backends (including OSC 52) and the CLI orchestration with stubbed subprocess tools.

Project layout:

```text
src/anime_jp/
  __init__.py     version
  __main__.py     python -m anime_jp entry point
  cli.py          argument parsing, dependency check, commands, action wiring
  config.py       paths and environment variables, shared exceptions
  nyaa.py         Nyaa RSS fetch/parse and title candidate matching
  anilist.py      season weeks and AniList airing schedule
  subs.py         jimaku-dl probing, subtitle install, mismatch guard, sync, ffprobe
  torrent.py      torrent URL cache, webtorrent info, file review, size formatting
  player.py       mpv arguments and local video discovery
  clipboard.py    platform clipboard tools and OSC 52
  ui.py           colours, prompts, fzf pickers and hidden helper subcommands
tests/            pytest suite
```

Run the program from a checkout with `python -m anime_jp ...` or install it editable. Hidden helper subcommands `_preview` and `_clip` are internal to the fzf integration.

## License

MIT — see [LICENSE](LICENSE).
