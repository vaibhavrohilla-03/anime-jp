"""mpv argument construction, playback wrapper and local video discovery."""
from __future__ import annotations

import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from anime_jp import player
from anime_jp.config import AnimeJPError


def test_mpv_track_args_and_delay():
    assert player.mpv_track_args() == [
        "--alang=jpn,ja,japanese,jp",
        "--slang=jpn,ja,japanese,jp",
        "--sub-auto=fuzzy",
    ]
    assert player.mpv_track_args("0.4")[-1] == "--sub-delay=0.4"
    assert player.mpv_track_args("-1.2")[-1] == "--sub-delay=-1.2"


def test_mpv_args_orders_tracks_sub_file_delay_and_media(tmp_path):
    video = tmp_path / "Show - 05.mkv"
    video.write_bytes(b"v")
    sub = tmp_path / "Show - 05.ja.ass"
    sub.write_text("s")
    assert player.mpv_args(video, sub, "0.4") == [
        "--alang=jpn,ja,japanese,jp",
        "--slang=jpn,ja,japanese,jp",
        "--sub-auto=fuzzy",
        f"--sub-file={sub}",
        "--sub-delay=0.4",
        "--",
        str(video),
    ]
    assert player.mpv_args(str(video), None, None) == [
        "--alang=jpn,ja,japanese,jp",
        "--slang=jpn,ja,japanese,jp",
        "--sub-auto=fuzzy",
        "--",
        str(video),
    ]
    missing = tmp_path / "missing.srt"
    assert f"--sub-file={missing}" not in player.mpv_args(video, missing, "1")
    assert player.mpv_args(video, sub, "0")[-4:] == [f"--sub-file={sub}", "--sub-delay=0", "--", str(video)]


def test_mpv_play_runs_mpv_and_propagates_exit_code(monkeypatch, tmp_path):
    video = tmp_path / "Show - 05.mkv"
    sub = tmp_path / "Show - 05.ja.srt"
    video.write_bytes(b"v")
    sub.write_text("s")
    calls = []

    def fake_run(cmd, *args, **kwargs):
        calls.append((cmd, args, kwargs))
        return SimpleNamespace(returncode=7)

    monkeypatch.setattr(player.shutil, "which", lambda name: "/usr/bin/mpv" if name == "mpv" else None)
    monkeypatch.setattr(player.subprocess, "run", fake_run)
    assert player.mpv_play(video, sub, "-0.5") == 7
    cmd, args, kwargs = calls[0]
    assert cmd[0] == "/usr/bin/mpv"
    assert cmd[1:] == player.mpv_args(video, sub, "-0.5")
    assert args == () and kwargs == {}


def test_mpv_play_falls_back_to_name_when_which_none(monkeypatch):
    calls = []
    monkeypatch.setattr(player.shutil, "which", lambda name: None)
    monkeypatch.setattr(
        player.subprocess, "run", lambda cmd, *a, **k: calls.append(cmd) or SimpleNamespace(returncode=0)
    )
    assert player.mpv_play(Path("video.mkv")) == 0
    assert calls[0][0] == "mpv"


def test_mpv_play_oserror_becomes_anime_jp_error(monkeypatch):
    monkeypatch.setattr(player.shutil, "which", lambda name: "/usr/bin/mpv")

    def boom(*a, **k):
        raise OSError("not executable")

    monkeypatch.setattr(player.subprocess, "run", boom)
    with pytest.raises(AnimeJPError, match=r"^could not run mpv \(is it installed\?\)$"):
        player.mpv_play("video.mkv")


def test_find_first_video_sorted_supported_extensions_only(tmp_path):
    assert player.find_first_video(tmp_path) is None
    (tmp_path / "b.mp4").write_bytes(b"1")
    (tmp_path / "a.txt").write_bytes(b"1")
    (tmp_path / "c.MKV").write_bytes(b"1")  # extension matched case-insensitively via .lower()
    (tmp_path / "d.avi").write_bytes(b"1")
    (tmp_path / "nested").mkdir()
    (tmp_path / "nested" / "a00.mkv").write_bytes(b"1")
    (tmp_path / "z").mkdir()
    assert player.find_first_video(tmp_path) == tmp_path / "b.mp4"
    (tmp_path / "a.webm").write_bytes(b"1")
    assert player.find_first_video(tmp_path) == tmp_path / "a.webm"
    assert player.find_first_video(tmp_path / "does-not-exist") is None
