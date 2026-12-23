"""Terminal UI helpers: folds, previews, fzf arguments, colors, prompts and hidden helpers."""
from __future__ import annotations

import ctypes
import io
import subprocess
import sys
from types import SimpleNamespace

import pytest

from anime_jp import clipboard, ui
from anime_jp.config import AnimeJPError, Cancelled


class Tty(io.StringIO):
    def isatty(self):
        return True


# --- folding / preview ------------------------------------------------------


def test_fold_text_wraps_at_spaces_without_exceeding_width():
    words = ["word"] * 30
    folded = ui.fold_text(" ".join(words), width=20)
    lines = folded.splitlines()
    assert all(len(line) <= 20 for line in lines)
    assert " ".join(lines) == " ".join(words)


def test_fold_text_hard_breaks_long_words_and_keeps_newlines():
    assert ui.fold_text("abcdefghij", width=4) == "abcd\nefgh\nij"
    assert ui.fold_text("aa bbbb\ncc", width=5) == "aa\nbbbb\ncc"
    assert ui.fold_text("", width=10) == ""
    folded = ui.fold_text("x" * 221, width=110)
    assert folded == "x" * 110 + "\n" + "x" * 110 + "\nx"


def test_fold_text_110_columns_example():
    text = "A" * 60 + " " + "B" * 60
    lines = ui.fold_text(text).splitlines()
    assert lines == ["A" * 60, "B" * 60]


def test_format_preview_strips_ansi_and_uses_first_fields():
    row = "\x1b[32m[T]\x1b[0m\t   36\t  6.6 GiB\tSome Title\tURL\t12345"
    assert ui.format_preview(row, 4) == "[T]     36    6.6 GiB  Some Title"
    assert ui.format_preview(row, 6) == "[T]     36    6.6 GiB  Some Title  URL  12345"
    assert ui.format_preview("A\tB", 4) == "A  B"
    assert ui.format_preview("", 4) == ""


def test_format_preview_folds_at_110_columns():
    title = "T" * 60
    rest = "R" * 60
    out = ui.format_preview(f"[T]\t1\t1 B\t{title} {rest}")
    lines = out.splitlines()
    assert lines[0].endswith(title)
    assert len(lines[0]) <= 110
    assert lines[1] == "R" * 60


# --- hidden helper subcommands ----------------------------------------------


def test_run_helper_preview(capsys):
    code = ui.run_helper("_preview", ["4", "[T]\t1\t2 B\tTitle\tURL\t9"])
    assert code == 0
    assert capsys.readouterr().out == "[T]  1  2 B  Title\n"
    assert ui.run_helper("_preview", ["3", "a\tb\tc\td"]) == 0
    assert capsys.readouterr().out == "a  b  c\n"
    assert ui.run_helper("_preview", ["bad", "a\tb"]) == 0
    assert capsys.readouterr().out == "a  b\n"
    assert ui.run_helper("_preview", []) == 0
    assert capsys.readouterr().out == "\n"


def test_run_helper_clip(monkeypatch):
    seen = []
    monkeypatch.setattr(clipboard, "copy_to_clipboard", lambda text: seen.append(text) or True)
    assert ui.run_helper("_clip", ["https://nyaa.si/x"]) == 0
    monkeypatch.setattr(clipboard, "copy_to_clipboard", lambda text: seen.append(text) or False)
    assert ui.run_helper("_clip", ["https://nyaa.si/x"]) == 1
    assert ui.run_helper("_clip", []) == 1
    assert seen == ["https://nyaa.si/x", "https://nyaa.si/x", ""]
    assert ui.run_helper("_nope", []) == 2


# --- self command -----------------------------------------------------------


def test_self_command_posix(monkeypatch):
    monkeypatch.setattr(ui, "os", SimpleNamespace(name="posix"))
    monkeypatch.setattr(ui.sys, "executable", "/usr/bin/python3")
    assert ui._self_command() == "/usr/bin/python3 -m anime_jp"
    monkeypatch.setattr(ui.sys, "executable", "/path with space/python")
    assert ui._self_command() == "'/path with space/python' -m anime_jp"


def test_self_command_windows(monkeypatch):
    monkeypatch.setattr(ui, "os", SimpleNamespace(name="nt"))
    monkeypatch.setattr(ui.sys, "executable", r"C:\Program Files\Python\python.exe")
    assert ui._self_command() == r'"C:\Program Files\Python\python.exe" -m anime_jp'


# --- fzf invocation ---------------------------------------------------------


def test_fzf_select_pipes_rows_and_returns_selection(monkeypatch):
    calls = []

    def fake_run(cmd, **kwargs):
        calls.append((cmd, kwargs))
        return SimpleNamespace(returncode=0, stdout="chosen line\r\n")

    monkeypatch.setattr(ui.shutil, "which", lambda name: "/usr/bin/fzf" if name == "fzf" else None)
    monkeypatch.setattr(ui.subprocess, "run", fake_run)
    result = ui.fzf_select(["row one", "row two"], ["--reverse", "--height", "70%"])
    assert result == "chosen line"
    cmd, kwargs = calls[0]
    assert cmd == ["/usr/bin/fzf", "--reverse", "--height", "70%"]
    assert kwargs["input"] == "row one\nrow two\n"
    assert kwargs["stdout"] is subprocess.PIPE
    assert kwargs["text"] is True and kwargs["encoding"] == "utf-8"


@pytest.mark.parametrize("rc", [1, 130, 2])
def test_fzf_select_nonzero_is_cancelled(monkeypatch, rc):
    monkeypatch.setattr(ui.shutil, "which", lambda name: "fzf")
    monkeypatch.setattr(ui.subprocess, "run", lambda *a, **k: SimpleNamespace(returncode=rc, stdout=""))
    with pytest.raises(Cancelled):
        ui.fzf_select(["row"], [])


def test_fzf_select_missing_binary(monkeypatch):
    monkeypatch.setattr(ui.shutil, "which", lambda name: None)
    with pytest.raises(AnimeJPError, match=r"^fzf is not installed$"):
        ui.fzf_select(["row"], [])


def test_fzf_select_oserror(monkeypatch):
    monkeypatch.setattr(ui.shutil, "which", lambda name: "fzf")

    def boom(*a, **k):
        raise OSError("exec format")

    monkeypatch.setattr(ui.subprocess, "run", boom)
    with pytest.raises(AnimeJPError, match=r"^could not run fzf: "):
        ui.fzf_select(["row"], [])


def test_pick_release_arguments_with_and_without_clipboard(monkeypatch):
    captured = {}

    def fake_select(rows, args):
        captured.update(rows=rows, args=args)
        return "\t".join(["\x1b[32m[T]\x1b[0m", "   10", " 1.0 GiB", "Title", "https://nyaa.si/dl/1.torrent", "1700000000"])

    monkeypatch.setattr(ui, "fzf_select", fake_select)
    monkeypatch.setattr(ui, "_self_command", lambda: "/py -m anime_jp")
    monkeypatch.setattr(clipboard, "has_clipboard", lambda: True)
    url = ui.pick_release(["ROW"], "frieren")
    assert url == "https://nyaa.si/dl/1.torrent"
    args = captured["args"]
    assert captured["rows"] == ["ROW"]
    header = args[args.index("--header") + 1]
    assert header.splitlines() == [
        "[T] trusted   [R] remake   [ ] unverified",
        "SEEDS     SIZE  TITLE  (title is truncated to fit)",
        "enter = choose   c = copy torrent URL  |  Nyaa: frieren",
    ]
    assert args[:11] == [
        "--ansi",
        "--height", "70%",
        "--reverse",
        "--delimiter=\\t",
        "--with-nth=1,2,3,4",
        "--ellipsis=…",
        "--header", header,
        "--preview", "/py -m anime_jp _preview 4 {}",
    ]
    assert "--preview-window=down,4" in args
    bind = args[args.index("--bind") + 1]
    assert bind == (
        "c:execute-silent(/py -m anime_jp _clip {5})"
        "+change-header(URL copied — c to copy again, enter to select)"
    )
    assert captured["rows"] == ["ROW"]

    # no clipboard backend -> no c binding, header still mentions c (like the reference)
    monkeypatch.setattr(clipboard, "has_clipboard", lambda: False)
    ui.pick_release(["ROW"], "q")
    assert "--bind" not in captured["args"]


def test_pick_release_short_fzf_output_is_an_error(monkeypatch):
    monkeypatch.setattr(ui, "fzf_select", lambda rows, args: "only\tfour\tfields\there")
    with pytest.raises(AnimeJPError, match=r"^unexpected fzf output$"):
        ui.pick_release(["ROW"], "q")


def test_pick_week_skips_single_week_and_passes_args(monkeypatch):
    monkeypatch.setattr(ui, "fzf_select", lambda *a: pytest.fail("single week must skip fzf"))
    assert ui.pick_week([(100, "This week")]) == (100, "This week")

    captured = {}

    def fake_select(rows, args):
        captured.update(rows=rows, args=args)
        return "200\tLast week"

    monkeypatch.setattr(ui, "fzf_select", fake_select)
    weeks = [(200, "Last week"), (100, "This week")]
    assert ui.pick_week(weeks) == (200, "Last week")
    assert captured["rows"] == ["200\tLast week", "100\tThis week"]
    assert captured["args"] == [
        "--height", "40%",
        "--reverse",
        "--delimiter=\\t",
        "--with-nth=2",
        "--header", "airing this season — choose a week",
    ]


def test_pick_week_bad_output(monkeypatch):
    monkeypatch.setattr(ui, "fzf_select", lambda rows, args: "not-a-number\tX")
    with pytest.raises(AnimeJPError, match=r"^unexpected fzf output$"):
        ui.pick_week([(1, "a"), (2, "b")])


def test_pick_show_arguments_and_header(monkeypatch):
    captured = {}

    def fake_select(rows, args):
        captured.update(rows=rows, args=args)
        return rows[0]

    monkeypatch.setattr(ui, "fzf_select", fake_select)
    monkeypatch.setattr(ui, "_self_command", lambda: "/py -m anime_jp")
    rows = ["Mon 07:30\tep 1\tTitle\tRomaji\t\t"]
    assert ui.pick_show(rows, "This week (so far)", 1) == rows[0]
    args = captured["args"]
    header = args[args.index("--header") + 1]
    assert header == (
        "airing This week (so far) — 1 shows\n"
        "TIME      EP     TITLE\n"
        "enter = find releases on Nyaa"
    )
    assert args[:8] == [
        "--height", "70%",
        "--reverse",
        "--delimiter=\\t",
        "--with-nth=1,2,3",
        "--ellipsis=…",
        "--header", header,
    ]
    assert args[8:] == [
        "--preview", "/py -m anime_jp _preview 3 {}",
        "--preview-window=down,3",
    ]


def test_pick_action_arguments():
    captured = {}

    def fake_select(rows, args):
        captured.update(rows=list(rows), args=args)
        return ui.ACTIONS[0]

    import anime_jp.ui as ui_mod

    orig = ui_mod.fzf_select
    ui_mod.fzf_select = fake_select
    try:
        assert ui.pick_action() == ui.ACTION_STREAM
    finally:
        ui_mod.fzf_select = orig
    assert captured["rows"] == list(ui.ACTIONS)
    assert captured["args"] == ["--height", "20%", "--reverse", "--header", "what next?"]
    assert ui.ACTIONS == (
        "Stream now (mpv, JP audio + JP subs)",
        "Download + subs, then play",
        "Download only",
    )


# --- colors, prompts --------------------------------------------------------


def test_colors_enabled_and_paint(monkeypatch):
    monkeypatch.setattr(ui, "os", SimpleNamespace(name="posix"))
    monkeypatch.setattr(ui, "_vt_checked", False)
    monkeypatch.setattr(ui, "_vt_ok", False)

    class NonTty(io.StringIO):
        def isatty(self):
            return False

    assert ui.colors_enabled(NonTty()) is False
    assert ui.colors_enabled(Tty()) is True
    assert ui.paint("hello", ui.RED) == "hello"  # default stream is pytest's captured stderr
    monkeypatch.setattr(ui.sys, "stderr", Tty())
    assert ui.paint("hello", ui.RED) == "\x1b[31mhello\x1b[0m"
    ui.warn("careful")
    ui.danger("bad")
    err = ui.sys.stderr.getvalue()
    assert "\x1b[33mcareful\x1b[0m" in err
    assert "\x1b[31mbad\x1b[0m" in err


def test_windows_vt_enable_calls_set_console_mode(monkeypatch):
    monkeypatch.setattr(ui, "os", SimpleNamespace(name="nt"))
    monkeypatch.setattr(ui, "_vt_checked", False)
    monkeypatch.setattr(ui, "_vt_ok", False)
    calls = []

    class FakeKernel32:
        def GetStdHandle(self, which):
            calls.append(("GetStdHandle", which))
            return 100 + which

        def GetConsoleMode(self, handle, mode_ptr):
            return 1

        def SetConsoleMode(self, handle, mode):
            calls.append(("SetConsoleMode", handle, mode))
            return 1

    fake_ctypes = SimpleNamespace(
        windll=SimpleNamespace(kernel32=FakeKernel32()),
        c_uint32=ctypes.c_uint32,
        byref=ctypes.byref,
    )
    monkeypatch.setitem(sys.modules, "ctypes", fake_ctypes)
    assert ui._ensure_windows_vt() is True
    modes = [c for c in calls if c[0] == "SetConsoleMode"]
    assert len(modes) == 2
    assert modes[0][1] == 100 + (-11) and modes[0][2] == 0x4
    assert modes[1][1] == 100 + (-12) and modes[1][2] == 0x4
    # cached on second call
    calls.clear()
    assert ui._ensure_windows_vt() is True
    assert calls == []


def test_windows_vt_failure_returns_false(monkeypatch):
    monkeypatch.setattr(ui, "os", SimpleNamespace(name="nt"))
    monkeypatch.setattr(ui, "_vt_checked", False)
    monkeypatch.setattr(ui, "_vt_ok", False)

    class FakeKernel32:
        def GetStdHandle(self, which):
            return 0

        def GetConsoleMode(self, handle, mode_ptr):
            return 0

        def SetConsoleMode(self, handle, mode):
            return 0

    fake_ctypes = SimpleNamespace(
        windll=SimpleNamespace(kernel32=FakeKernel32()),
        c_uint32=ctypes.c_uint32,
        byref=ctypes.byref,
    )
    monkeypatch.setitem(sys.modules, "ctypes", fake_ctypes)
    assert ui._ensure_windows_vt() is False


def test_prompt_strips_answer_and_handles_eof_esc(monkeypatch):
    err = io.StringIO()
    monkeypatch.setattr(ui.sys, "stderr", err)
    monkeypatch.setattr("builtins.input", lambda *a: "  yes  ")
    assert ui.prompt("Proceed? [Y/n] ") == "yes"
    assert err.getvalue() == "Proceed? [Y/n] "

    def eof(*a):
        raise EOFError

    err.truncate(0)
    err.seek(0)
    monkeypatch.setattr("builtins.input", eof)
    assert ui.prompt("Proceed? [Y/n] ") is None
    assert err.getvalue() == "Proceed? [Y/n] \n"

    monkeypatch.setattr("builtins.input", lambda *a: "\x1b")
    with pytest.raises(Cancelled):
        ui.prompt("Q? ")
