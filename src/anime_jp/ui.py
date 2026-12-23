"""Terminal UI helpers: colours, prompts, fzf pickers, and the hidden helpers fzf calls."""
from __future__ import annotations

import os
import re
import shlex
import shutil
import subprocess
import sys
from typing import Sequence

from . import clipboard
from .config import AnimeJPError, Cancelled

RESET = "\033[0m"
GREEN = "\033[32m"
YELLOW = "\033[33m"
RED = "\033[31m"
DIM = "\033[90m"

ACTION_STREAM = "Stream now (mpv, JP audio + JP subs)"
ACTION_DOWNLOAD_PLAY = "Download + subs, then play"
ACTION_DOWNLOAD_ONLY = "Download only"
ACTIONS = (ACTION_STREAM, ACTION_DOWNLOAD_PLAY, ACTION_DOWNLOAD_ONLY)

_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")
_ELLIPSIS = "…"
_COPY_HEADER = "URL copied — c to copy again, enter to select"

_vt_checked = False
_vt_ok = False


def _ensure_windows_vt() -> bool:
    """Enable ENABLE_VIRTUAL_TERMINAL_PROCESSING on Windows console handles (cached)."""
    global _vt_checked, _vt_ok
    if _vt_checked:
        return _vt_ok
    _vt_checked = True
    if os.name != "nt":
        _vt_ok = True
        return True
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32
        ok = False
        for std_handle in (-11, -12):  # STD_OUTPUT_HANDLE, STD_ERROR_HANDLE
            handle = kernel32.GetStdHandle(std_handle)
            mode = ctypes.c_uint32()
            if kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
                # 0x0004 = ENABLE_VIRTUAL_TERMINAL_PROCESSING
                if kernel32.SetConsoleMode(handle, mode.value | 0x0004):
                    ok = True
        _vt_ok = ok
    except Exception:
        _vt_ok = False
    return _vt_ok


def colors_enabled(stream=None) -> bool:
    """ANSI colours only on a real terminal that can render them."""
    stream = sys.stderr if stream is None else stream
    try:
        if not stream.isatty():
            return False
    except (AttributeError, ValueError):
        return False
    return _ensure_windows_vt()


def paint(text: str, code: str) -> str:
    """Wrap text in an ANSI colour when stderr is a colour-capable TTY."""
    return f"{code}{text}{RESET}" if colors_enabled() else text


def warn(message: str) -> None:
    """Yellow warning line on stderr."""
    print(paint(message, YELLOW), file=sys.stderr)


def danger(message: str) -> None:
    """Red danger line on stderr."""
    print(paint(message, RED), file=sys.stderr)


def prompt(text: str) -> str | None:
    """Show a prompt on stderr, read a line from stdin. None on EOF; Cancelled on Esc."""
    sys.stderr.write(text)
    sys.stderr.flush()
    try:
        line = input()
    except EOFError:
        sys.stderr.write("\n")
        return None
    line = line.strip()
    if line == "\x1b":
        raise Cancelled()
    return line


# --- fzf --------------------------------------------------------------------


def _self_command() -> str:
    """Command prefix fzf uses to call our hidden helper subcommands."""
    exe = sys.executable
    if os.name == "nt":
        return f'"{exe}" -m anime_jp'
    return f"{shlex.quote(exe)} -m anime_jp"


def fzf_select(rows: Sequence[str], args: Sequence[str]) -> str:
    """Pipe rows into fzf and return the selected line. Esc/Ctrl-C raises Cancelled."""
    data = "".join(f"{row}\n" for row in rows)
    exe = shutil.which("fzf")
    if not exe:
        raise AnimeJPError("fzf is not installed")
    try:
        proc = subprocess.run(
            [exe, *args],
            input=data,
            stdout=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except OSError as exc:
        raise AnimeJPError(f"could not run fzf: {exc}") from exc
    if proc.returncode != 0:
        raise Cancelled()
    return proc.stdout.rstrip("\r\n")


def pick_release(rows: Sequence[str], query: str) -> str:
    """Release picker (Nyaa rows). Returns the selected torrent URL (field 5)."""
    header = (
        "[T] trusted   [R] remake   [ ] unverified\n"
        "SEEDS     SIZE  TITLE  (title is truncated to fit)\n"
        "enter = choose   c = copy torrent URL  |  Nyaa: " + query
    )
    args = [
        "--ansi",
        "--height", "70%",
        "--reverse",
        "--delimiter=\\t",
        "--with-nth=1,2,3,4",
        f"--ellipsis={_ELLIPSIS}",
        "--header", header,
        "--preview", f"{_self_command()} _preview 4 {{}}",
        "--preview-window=down,4",
    ]
    if clipboard.has_clipboard():
        args += [
            "--bind",
            f"c:execute-silent({_self_command()} _clip {{5}})+change-header({_COPY_HEADER})",
        ]
    selected = fzf_select(rows, args)
    fields = selected.split("\t")
    if len(fields) < 5:
        raise AnimeJPError("unexpected fzf output")
    return fields[4]


def pick_week(weeks: Sequence[tuple[int, str]]) -> tuple[int, str]:
    """Week menu; skipped automatically when the season has only one week so far."""
    if len(weeks) == 1:
        return weeks[0]
    rows = [f"{epoch}\t{label}" for epoch, label in weeks]
    selected = fzf_select(
        rows,
        [
            "--height", "40%",
            "--reverse",
            "--delimiter=\\t",
            "--with-nth=2",
            "--header", "airing this season — choose a week",
        ],
    )
    epoch, _, label = selected.partition("\t")
    try:
        return int(epoch), label
    except ValueError as exc:
        raise AnimeJPError("unexpected fzf output") from exc


def pick_show(rows: Sequence[str], when: str, count: int) -> str:
    """Show picker for one week's airing schedule. Returns the selected row."""
    header = (
        f"airing {when} — {count} shows\n"
        "TIME      EP     TITLE\n"
        "enter = find releases on Nyaa"
    )
    return fzf_select(
        rows,
        [
            "--height", "70%",
            "--reverse",
            "--delimiter=\\t",
            "--with-nth=1,2,3",
            f"--ellipsis={_ELLIPSIS}",
            "--header", header,
            "--preview", f"{_self_command()} _preview 3 {{}}",
            "--preview-window=down,3",
        ],
    )


def pick_action() -> str:
    """Action menu shown after a torrent is chosen; returns the selected action line."""
    return fzf_select(
        ACTIONS, ["--height", "20%", "--reverse", "--header", "what next?"]
    )


# --- hidden helper subcommands ---------------------------------------------


def fold_text(text: str, width: int = 110) -> str:
    """Word-wrap at spaces to `width`; words longer than `width` are hard-broken."""
    lines: list[str] = []
    for raw in text.splitlines() or [""]:
        current = ""
        for word in raw.split(" "):
            while len(word) > width:
                if current:
                    lines.append(current)
                    current = ""
                lines.append(word[:width])
                word = word[width:]
            if not current:
                current = word
            elif len(current) + 1 + len(word) <= width:
                current += " " + word
            else:
                lines.append(current)
                current = word
        lines.append(current)
    return "\n".join(lines)


def format_preview(line: str, fields: int = 4) -> str:
    """First `fields` tab-separated columns, ANSI stripped, joined by two spaces, folded to 110 cols."""
    parts = _ANSI_RE.sub("", line).split("\t")[:fields]
    return fold_text("  ".join(parts), 110)


def run_helper(command: str, args: Sequence[str]) -> int:
    """Run the hidden `_preview` / `_clip` subcommands fzf invokes."""
    if command == "_preview":
        count = int(args[0]) if args and args[0].isdigit() else 4
        line = args[1] if len(args) > 1 else ""
        sys.stdout.write(format_preview(line, count) + "\n")
        return 0
    if command == "_clip":
        text = args[0] if args else ""
        return 0 if clipboard.copy_to_clipboard(text) else 1
    return 2
