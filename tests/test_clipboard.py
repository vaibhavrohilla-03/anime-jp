"""Clipboard backends: platform selection, command arguments, OSC 52 fallback."""
from __future__ import annotations

import io
import subprocess
import sys
from types import SimpleNamespace

from anime_jp import clipboard


def _fail_open(*args, **kwargs):
    raise OSError("no console")


def set_platform(monkeypatch, platform):
    monkeypatch.setattr(
        clipboard, "sys", SimpleNamespace(platform=platform, stdout=sys.__stdout__)
    )


class Tty(io.StringIO):
    def isatty(self):
        return True


def test_osc52_sequence_is_base64_of_utf8():
    assert clipboard._osc52_sequence("https://nyaa.si/x") == "\x1b]52;c;aHR0cHM6Ly9ueWFhLnNpL3g=\x07"
    assert clipboard._osc52_sequence("é") == "\x1b]52;c;w6k=\x07"


def which_only(**available):
    def fake_which(name):
        return f"/fake/{name}" if available.get(name) else None

    return fake_which


def test_candidates_linux_wayland_display_and_xsel(monkeypatch):
    set_platform(monkeypatch, "linux")
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-0")
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.setattr(clipboard.shutil, "which", which_only(**{"wl-copy": True, "xclip": True, "xsel": True, "pbcopy": True}))
    assert clipboard._candidates() == ["wl-copy", "xclip", "xsel"]

    monkeypatch.delenv("WAYLAND_DISPLAY")
    assert clipboard._candidates() == ["xclip", "xsel"]

    monkeypatch.delenv("DISPLAY")
    assert clipboard._candidates() == ["xsel"]

    monkeypatch.setattr(clipboard.shutil, "which", which_only(**{"xclip": True}))
    assert clipboard._candidates() == []  # xclip without DISPLAY is not offered

    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-0")
    monkeypatch.setattr(clipboard.shutil, "which", which_only(**{"wl-copy": True, "xclip": True}))
    assert clipboard._candidates() == ["wl-copy"]  # xclip hidden without DISPLAY


def test_candidates_macos_and_windows(monkeypatch):
    set_platform(monkeypatch, "darwin")
    monkeypatch.setattr(clipboard.shutil, "which", which_only(**{"pbcopy": True, "xclip": True}))
    assert clipboard._candidates() == ["pbcopy"]

    set_platform(monkeypatch, "win32")
    monkeypatch.setattr(
        clipboard.shutil, "which", which_only(**{"clip": True, "powershell": True, "pwsh": True})
    )
    assert clipboard._candidates() == ["clip", "powershell"]
    monkeypatch.setattr(clipboard.shutil, "which", which_only(**{"clip": True, "pwsh": True}))
    assert clipboard._candidates() == ["clip", "powershell"]
    monkeypatch.setattr(clipboard.shutil, "which", which_only(**{"clip": True}))
    assert clipboard._candidates() == ["clip"]
    monkeypatch.setattr(clipboard.shutil, "which", which_only(**{"pwsh": True}))
    assert clipboard._candidates() == ["powershell"]


def test_linux_prefers_wl_copy_then_xclip_then_xsel(monkeypatch):
    set_platform(monkeypatch, "linux")
    monkeypatch.setattr(clipboard.shutil, "which", which_only(**{"wl-copy": True, "xclip": True, "xsel": True}))
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-0")
    monkeypatch.setenv("DISPLAY", ":0")
    calls = []
    monkeypatch.setattr(clipboard, "_run", lambda cmd, data: calls.append((cmd, data)) or len(calls) >= 3)
    assert clipboard.copy_to_clipboard("https://a/b") is True
    assert calls == [
        (["/fake/wl-copy"], b"https://a/b"),
        (["/fake/xclip", "-selection", "clipboard", "-i"], b"https://a/b"),
        (["/fake/xsel", "--clipboard", "--input"], b"https://a/b"),
    ]


def test_linux_falls_back_to_osc52_when_tools_fail(monkeypatch):
    set_platform(monkeypatch, "linux")
    monkeypatch.setattr(clipboard.shutil, "which", which_only(**{"xclip": True}))
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    calls = []
    monkeypatch.setattr(clipboard, "_run", lambda cmd, data: calls.append(cmd) or False)
    osc = []
    monkeypatch.setattr(clipboard, "_osc52", lambda text: osc.append(text) or True)
    assert clipboard.copy_to_clipboard("URL") is True
    assert calls == [["/fake/xclip", "-selection", "clipboard", "-i"]]
    assert osc == ["URL"]


def test_macos_pbcopy_and_osc52_fallback(monkeypatch):
    set_platform(monkeypatch, "darwin")
    monkeypatch.setattr(clipboard.shutil, "which", which_only(**{"pbcopy": True}))
    calls = []
    monkeypatch.setattr(clipboard, "_run", lambda cmd, data: calls.append((cmd, data)) or True)
    assert clipboard.copy_to_clipboard("https://x") is True
    assert calls == [(["/fake/pbcopy"], b"https://x")]


def test_windows_clip_ascii_powershell_unicode_and_osc52(monkeypatch):
    set_platform(monkeypatch, "win32")
    monkeypatch.setattr(clipboard.shutil, "which", which_only(**{"clip": True, "powershell": True}))
    calls = []

    def fake_run(cmd, data):
        calls.append((cmd, data))
        return True

    monkeypatch.setattr(clipboard, "_run", fake_run)
    assert clipboard.copy_to_clipboard("https://nyaa.si/?q=frieren") is True
    assert calls == [(["/fake/clip"], b"https://nyaa.si/?q=frieren")]

    calls.clear()
    osc = []
    monkeypatch.setattr(clipboard, "_osc52", lambda text: osc.append(text) or True)
    assert clipboard.copy_to_clipboard("日本語") is True
    assert len(calls) == 1
    cmd, data = calls[0]
    assert cmd[0] == "/fake/powershell"
    assert "-Command" in cmd
    assert "Set-Clipboard" in cmd[-1] and "InputEncoding" in cmd[-1]
    assert data == "日本語".encode("utf-8")
    assert osc == []

    # Both backends fail -> OSC 52
    monkeypatch.setattr(clipboard, "_run", lambda cmd, data: False)
    assert clipboard.copy_to_clipboard("https://x") is True
    assert osc == ["https://x"]


def test_clip_exe_encoding_failure_for_non_ascii_falls_through_to_powershell(monkeypatch):
    set_platform(monkeypatch, "win32")
    monkeypatch.setattr(clipboard.shutil, "which", which_only(**{"clip": True, "powershell": True}))
    calls = []

    def fake_run(cmd, data):
        calls.append((cmd[0], data))
        return cmd[0] == "/fake/powershell"

    monkeypatch.setattr(clipboard, "_run", fake_run)
    assert clipboard.copy_to_clipboard("café") is True
    assert [c[0] for c in calls] == ["/fake/powershell"]


def test_windows_falls_back_to_osc52(monkeypatch):
    set_platform(monkeypatch, "win32")
    monkeypatch.setattr(clipboard.shutil, "which", lambda name: None)
    assert clipboard._candidates() == []
    osc = []
    monkeypatch.setattr(clipboard, "_osc52", lambda text: osc.append(text) or True)
    assert clipboard.copy_to_clipboard("x") is True
    assert osc == ["x"]


def test_has_clipboard_uses_candidates_or_osc52(monkeypatch):
    set_platform(monkeypatch, "linux")
    monkeypatch.setattr(clipboard.shutil, "which", lambda name: None)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.setattr(clipboard, "_osc52_available", lambda: False)
    assert clipboard.has_clipboard() is False
    monkeypatch.setattr(clipboard, "_osc52_available", lambda: True)
    assert clipboard.has_clipboard() is True
    monkeypatch.setattr(clipboard, "_osc52_available", lambda: False)
    monkeypatch.setattr(clipboard.shutil, "which", lambda name: "/fake/xsel" if name == "xsel" else None)
    assert clipboard.has_clipboard() is True


def test_osc52_posix_writes_to_tty_device(monkeypatch):
    set_platform(monkeypatch, "linux")
    opened = {}

    class FakeFile(io.StringIO):
        def __exit__(self, *exc):
            opened["content"] = self.getvalue()
            return False

    def fake_open(name, mode="r", encoding=None):
        opened.update(name=name, mode=mode, encoding=encoding)
        return FakeFile()

    monkeypatch.setattr(clipboard, "open", fake_open, raising=False)
    assert clipboard._osc52("https://x") is True
    assert opened["name"] == "/dev/tty"
    assert opened["mode"] == "w" and opened["encoding"] == "ascii"
    assert opened["content"] == "\x1b]52;c;aHR0cHM6Ly94\x07"

    def failing_open(*a, **k):
        raise OSError("no tty")

    monkeypatch.setattr(clipboard, "open", _fail_open, raising=False)
    assert clipboard._osc52("https://x") is False
    assert clipboard._osc52_available() is False


def test_osc52_windows_stdout_tty_and_console_fallback(monkeypatch):
    set_platform(monkeypatch, "win32")
    out = Tty()
    monkeypatch.setattr(clipboard.sys, "stdout", out)
    assert clipboard._osc52_available() is True
    assert clipboard._osc52("hi") is True
    assert out.getvalue() == "\x1b]52;c;aGk=\x07"

    monkeypatch.setattr(clipboard.sys, "stdout", SimpleNamespace(isatty=lambda: False))
    opened = {}

    class FakeFile(io.StringIO):
        def __exit__(self, *exc):
            opened["content"] = self.getvalue()
            return False

    def fake_open(name, mode="r", encoding=None):
        opened.update(name=name, encoding=encoding)
        return FakeFile()

    monkeypatch.setattr(clipboard, "open", fake_open, raising=False)
    assert clipboard._osc52_available() is True  # CONOUT$ path
    assert opened == {"name": "CONOUT$", "encoding": "ascii", "content": ""}
    assert clipboard._osc52("hi") is True
    assert opened == {"name": "CONOUT$", "encoding": "ascii", "content": "\x1b]52;c;aGk=\x07"}

    monkeypatch.setattr(clipboard, "open", _fail_open, raising=False)
    assert clipboard._osc52_available() is False
    assert clipboard._osc52("hi") is False


def test_run_returns_false_on_oserror_and_nonzero(monkeypatch):
    def raising(cmd, **kwargs):
        raise OSError("missing")

    monkeypatch.setattr(clipboard.subprocess, "run", raising)
    assert clipboard._run(["x"], b"d") is False
    monkeypatch.setattr(
        clipboard.subprocess, "run", lambda cmd, **kw: SimpleNamespace(returncode=1)
    )
    assert clipboard._run(["x"], b"d") is False
    captured = {}
    monkeypatch.setattr(
        clipboard.subprocess,
        "run",
        lambda cmd, **kw: captured.update(cmd=cmd, kw=kw) or SimpleNamespace(returncode=0),
    )
    assert clipboard._run(["x"], b"d") is True
    assert captured["cmd"] == ["x"]
    assert captured["kw"]["input"] == b"d"
    assert captured["kw"]["stdout"] is subprocess.DEVNULL
