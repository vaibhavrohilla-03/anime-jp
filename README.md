# anime-jp

Search Nyaa, pick a release with fzf, and stream or download anime with Japanese subtitles fetched from Jimaku — one small cross-platform Python command.

## Install

One command installs or updates `anime-jp` and all prerequisites (fzf, mpv, ffmpeg, webtorrent-cli, Node.js 22, uv, Python 3.12, jimaku-dl, ffsubsync); the only thing left is your [Jimaku token](#jimaku-api-token).

**Linux / macOS / WSL:**

```bash
curl -fsSL https://raw.githubusercontent.com/vaibhavrohilla-03/anime-jp/main/install.sh | sh
```

**Windows (PowerShell with winget):**

```powershell
irm https://raw.githubusercontent.com/vaibhavrohilla-03/anime-jp/main/install.ps1 | iex
```

**Manual Python install** (external tools must already be installed):

```bash
pipx install git+https://github.com/vaibhavrohilla-03/anime-jp.git
# or: uv tool install git+https://github.com/vaibhavrohilla-03/anime-jp.git
```

### Docker

`Dockerfile` and `compose.yaml` build an all-in-one container with anime-jp, fzf, mpv, FFmpeg, webtorrent-cli, jimaku-dl and ffsubsync.

```bash
git clone https://github.com/vaibhavrohilla-03/anime-jp.git
cd anime-jp
mkdir -p "${ANIME_JP_VIDEOS:-$HOME/Videos/anime}" "${ANIME_JP_CACHE:-$HOME/.cache/anime-jp}"
docker compose build
export JIMAKU_API_TOKEN="your-token-here"
docker compose run --rm anime-jp
docker compose run --rm anime-jp search --url "frieren"
```

Compose mounts the videos/cache folders and, on Linux desktops, the X11/Wayland and PulseAudio sockets for mpv. Create the host folders as your user before the first run, or Docker will create them owned by `root`. On macOS and Windows, Docker Desktop cannot forward a GUI display: use the container for search/fetch/download, or install natively for playback.

## Jimaku API token

Create a free account at [Jimaku](https://jimaku.cc), open **Settings → API** and copy your token. Set it as an environment variable; never put it on the command line or commit it.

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

The token is only needed for subtitles, streaming, downloading and playing. `search --url` and the season browser work without it.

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

## Development

```bash
python3 -m venv .venv
source .venv/bin/activate        # Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -e ".[dev]"
pytest
```

## Disclaimer

`anime-jp` is an unofficial client, not affiliated with Nyaa, AniList, Jimaku, mpv or webtorrent. It does not host, mirror or distribute any media or subtitles; you are responsible for complying with your local laws and the services' terms.

## License

MIT — see [LICENSE](LICENSE).
