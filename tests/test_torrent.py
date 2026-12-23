"""Torrent metadata: size formatter, resolve/cache, video selection, dangerous files and prompts."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from anime_jp import torrent, ui
from anime_jp.config import AnimeJPError


def entries(*specs):
    """specs: (index path, size)."""
    return {
        "name": "Torrent",
        "files": [
            {"path": path, "name": path.rsplit("/", 1)[-1], "length": size}
            for path, size in specs
        ],
    }


# --- size formatter ---------------------------------------------------------


@pytest.mark.parametrize(
    ("num", "text"),
    [
        (0, "0 B"),
        (100, "100 B"),
        (1023, "1023 B"),
        (1024, "1.0 KiB"),
        (1536, "1.5 KiB"),
        (1024**2, "1.0 MiB"),
        (822171150, "784.1 MiB"),
        (1610612736, "1.5 GiB"),
        (1024**4, "1.0 TiB"),
        (1024**5, "1.0 PiB"),
        (1024**6, "1.0 EiB"),
        (1024**7, "1024.0 EiB"),
        (-1024, "-1.0 KiB"),
    ],
)
def test_fmt_size(num, text):
    assert torrent.fmt_size(num) == text


# --- resolve_torrent --------------------------------------------------------


class FakeResponse:
    def __init__(self, data: bytes):
        self.data = data

    def read(self):
        return self.data

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def test_resolve_torrent_passthrough_and_cache(monkeypatch, tmp_path):
    monkeypatch.setenv("ANIME_JP_CACHE", str(tmp_path / "cache"))
    assert torrent.resolve_torrent("magnet:?xt=urn:btih:abc") == "magnet:?xt=urn:btih:abc"
    assert torrent.resolve_torrent("abc123") == "abc123"

    url = "https://nyaa.si/download/123.torrent"
    cache_file = tmp_path / "cache" / "torrents" / f"{torrent.md5_prefix(url)}.torrent"
    assert len(cache_file.name) == len("0123456789ab.torrent")
    calls = []

    def fake_urlopen(request, timeout=None):
        calls.append((request, timeout))
        return FakeResponse(b"d8:announce...")

    monkeypatch.setattr(torrent, "urlopen", fake_urlopen)
    assert torrent.resolve_torrent(url) == str(cache_file)
    assert cache_file.read_bytes() == b"d8:announce..."
    assert len(calls) == 1
    request, timeout = calls[0]
    assert request.full_url == url and timeout == 30
    assert "Mozilla" in request.get_header("User-agent")

    # cached and non-empty: no second request
    assert torrent.resolve_torrent(url) == str(cache_file)
    assert len(calls) == 1

    # empty cache file is re-fetched
    cache_file.write_bytes(b"")
    assert torrent.resolve_torrent(url) == str(cache_file)
    assert len(calls) == 2 and cache_file.read_bytes() == b"d8:announce..."

    other = "https://nyaa.si/download/456.torrent"
    assert torrent.resolve_torrent(other) != str(cache_file)
    assert len(calls) == 3


def test_resolve_torrent_failures(monkeypatch, tmp_path):
    monkeypatch.setenv("ANIME_JP_CACHE", str(tmp_path / "cache"))
    url = "https://nyaa.si/download/1.torrent"

    def network_error(request, timeout=None):
        raise OSError("blocked")

    monkeypatch.setattr(torrent, "urlopen", network_error)
    with pytest.raises(AnimeJPError, match=r"^could not fetch torrent file$"):
        torrent.resolve_torrent(url)
    assert list((tmp_path / "cache").rglob("*.torrent")) == []

    monkeypatch.setattr(torrent, "urlopen", lambda request, timeout=None: FakeResponse(b""))
    with pytest.raises(AnimeJPError, match=r"^could not fetch torrent file$"):
        torrent.resolve_torrent(url)
    assert list((tmp_path / "cache").rglob("*.torrent")) == []


# --- torrent_info -----------------------------------------------------------


def test_torrent_info_runs_webtorrent_info_and_parses_json(monkeypatch):
    calls = []
    payload = json.dumps(entries(("Show.mkv", 10))).encode()

    def fake_run(cmd, **kwargs):
        calls.append((cmd, kwargs))
        return SimpleNamespace(returncode=0, stdout=payload.decode())

    monkeypatch.setattr(torrent.shutil, "which", lambda name: "/usr/bin/webtorrent" if name == "webtorrent" else None)
    monkeypatch.setattr(torrent.subprocess, "run", fake_run)
    info = torrent.torrent_info("magnet:?x")
    assert info["files"][0]["path"] == "Show.mkv"
    cmd, kwargs = calls[0]
    assert cmd == ["/usr/bin/webtorrent", "info", "magnet:?x"]
    assert kwargs["stdout"] is subprocess.PIPE
    assert kwargs["stderr"] is subprocess.DEVNULL
    assert kwargs["text"] is True and kwargs["encoding"] == "utf-8" and kwargs["errors"] == "replace"


@pytest.mark.parametrize(
    "outcome",
    [
        SimpleNamespace(returncode=1, stdout=""),
        SimpleNamespace(returncode=0, stdout="not json"),
        SimpleNamespace(returncode=0, stdout="[]"),
        SimpleNamespace(returncode=0, stdout='{"files": "nope"}'),
        SimpleNamespace(returncode=0, stdout='{"name": "x"}'),
    ],
)
def test_torrent_info_failures(monkeypatch, outcome):
    monkeypatch.setattr(torrent.shutil, "which", lambda name: "webtorrent")
    monkeypatch.setattr(torrent.subprocess, "run", lambda *a, **k: outcome)
    with pytest.raises(AnimeJPError, match=r"^could not read torrent metadata$"):
        torrent.torrent_info("x")


def test_torrent_info_oserror(monkeypatch):
    monkeypatch.setattr(torrent.shutil, "which", lambda name: "webtorrent")

    def raise_oserror(*a, **k):
        raise OSError("nope")

    monkeypatch.setattr(torrent.subprocess, "run", raise_oserror)
    with pytest.raises(AnimeJPError, match=r"^could not read torrent metadata$"):
        torrent.torrent_info("x")


# --- video selection --------------------------------------------------------


def test_video_entry_picks_largest_video_case_insensitively():
    info = entries(
        ("folder/readme.txt", 9_999_999),
        ("folder/Show - 01.MKV", 1_000),
        ("folder/Show - 02.mp4", 5_000),
        ("folder/Show - 03.webm", 2_000),
        ("folder/Show - 04.avi", 2_500),
        ("folder/Show - 05.m4v", 2_600),
        ("folder/Show - 06.MOV", 2_700),
        ("folder/Show - 01.mkv", 3_000),
        ("folder/notes.mkv.txt", 99_999),
        ("folder/Show - 07.mkv5", 88_888),
        ("fingerprint.srt", 500),
    )
    assert torrent.video_entry(info) == (2, "Show - 02.mp4")


def test_video_entry_name_falls_back_to_basename_of_path():
    info = {
        "files": [
            {"path": "folder/Sub/Episode.mkv", "length": 100},
            {"path": "folder\\win\\Episode2.mkv", "length": 200},
        ]
    }
    assert torrent.video_entry(info) == (1, "Episode2.mkv")
    info = {"files": [{"path": "folder/Episode.mkv", "name": "", "length": 100}]}
    assert torrent.video_entry(info) == (0, "Episode.mkv")


def test_video_entry_ties_keep_later_and_none():
    info = entries(("a.mkv", 100), ("b.mp4", 100))
    assert torrent.video_entry(info) == (1, "b.mp4")
    assert torrent.video_entry({"files": [{"path": "a.txt", "length": 5}]}) is None
    assert torrent.video_entry({"files": []}) is None
    assert torrent.video_entry({"files": ["junk", {"path": "a.mkv", "length": 3}]}) == (1, "a.mkv")


# --- dangerous extensions ---------------------------------------------------


@pytest.mark.parametrize(
    "name",
    [
        "FILE.EXE", "x.scr", "x.lnk", "x.BAT", "x.cmd", "x.com", "x.msi", "x.msix",
        "x.ps1", "x.vbs", "x.vbe", "x.js", "x.jse", "x.wsf", "x.wsh", "x.hta",
        "x.cpl", "x.pif", "x.reg", "x.jar", "x.apk", "x.dll", "x.dylib", "x.so",
        "x.sh", "x.bash", "x.zsh", "x.fish", "x.py", "x.pl", "x.rb", "x.app",
        "x.dmg", "x.iso", "x.img", "x.vhd",
    ],
)
def test_dangerous_extension_detected(name):
    assert torrent.DANGEROUS_RE.search(name)


@pytest.mark.parametrize(
    "name",
    [
        "Show - 01.mkv",
        "Show - 01.mp4",
        "subtitle.ass",
        "cover.jpg",
        "notes.txt",
        "Show.exe.mkv",
        "Show.sh.srt",
        "x.documentary",
        "x.iso.mkv",
    ],
)
def test_dangerous_extension_not_flagged(name):
    assert not torrent.DANGEROUS_RE.search(name)


# --- review_torrent ---------------------------------------------------------


def answer(monkeypatch, text):
    calls = []
    monkeypatch.setattr(
        torrent, "prompt",
        lambda prompt_text: calls.append(prompt_text) or (text.strip() if isinstance(text, str) else text),
    )
    return calls


def test_review_torrent_safe_prints_summary_and_asks_proceed(monkeypatch, capsys):
    monkeypatch.setattr(torrent, "prompt", lambda p: "y")
    info = entries(("Show - 01.mkv", 1000), ("Show - 02.mkv", 500), ("Subs/Show.ass", 24))
    torrent.review_torrent(info)
    out = capsys.readouterr().out.splitlines()
    assert out[0] == ""
    assert out[1] == "Torrent: 3 file(s), 1.5 KiB total"
    assert out[2] == "     1000 B  Show - 01.mkv"
    assert out[3] == "      500 B  Show - 02.mkv"
    assert out[4] == "       24 B  Subs/Show.ass"


def test_review_torrent_lists_at_most_30_files_and_more_count(monkeypatch, capsys):
    monkeypatch.setattr(torrent, "prompt", lambda p: "")
    files = [(f"f{i:02}.mkv", i + 1) for i in range(35)]
    info = entries(*files)
    torrent.review_torrent(info)
    out = capsys.readouterr().out.splitlines()
    assert out[1] == f"Torrent: 35 file(s), {torrent.fmt_size(sum(range(1, 36)))} total"
    assert len(out) == 2 + 30 + 1
    assert out[-1] == "  ... and 5 more"
    assert any("f29.mkv" in line for line in out)
    assert not any("f30.mkv" in line for line in out)


@pytest.mark.parametrize("reply", ["Y", "yes", "YES", "", " y "])
def test_review_torrent_safe_proceed_accepts_yes_and_enter(monkeypatch, reply):
    prompts = answer(monkeypatch, reply)
    torrent.review_torrent(entries(("Show.mkv", 1)))
    assert prompts == ["Proceed? [Y/n] "]


@pytest.mark.parametrize("reply", ["n", "no", None])
def test_review_torrent_safe_proceed_rejects(monkeypatch, reply):
    answer(monkeypatch, reply)
    with pytest.raises(AnimeJPError, match=r"^aborted$"):
        torrent.review_torrent(entries(("Show.mkv", 1)))


def test_review_torrent_yes_env_skips_safe_prompt(monkeypatch):
    monkeypatch.setenv("ANIME_JP_YES", "1")

    def fail_prompt(p):
        raise AssertionError("should not prompt")

    monkeypatch.setattr(torrent, "prompt", fail_prompt)
    torrent.review_torrent(entries(("Show.mkv", 1)))  # no exception


def test_review_torrent_unsafe_warning_and_exact_yes_required(monkeypatch, capsys):
    monkeypatch.setattr(ui, "colors_enabled", lambda stream=None: True)
    prompts = answer(monkeypatch, "y")
    info = entries(("Show.mkv", 100), ("Extras/setup.exe", 20), ("Subs/run.PS1", 5))
    with pytest.raises(AnimeJPError, match=r"^aborted$"):
        torrent.review_torrent(info)
    captured = capsys.readouterr()
    assert prompts == ["Type 'yes' to continue anyway (anything else aborts): "]
    assert "\x1b[31m!! NON-MEDIA EXECUTABLE/SCRIPT FILES FOUND:\x1b[0m" in captured.err
    assert "   Extras/setup.exe" in captured.err
    assert "   Subs/run.PS1" in captured.err
    assert "Proceed?" not in captured.err

    answer(monkeypatch, "yes")
    torrent.review_torrent(info)


def test_review_torrent_unsafe_allow_env_bypasses_prompt(monkeypatch, capsys):
    monkeypatch.setenv("ANIME_JP_ALLOW_UNSAFE", "1")

    def fail_prompt(p):
        raise AssertionError("should not prompt")

    monkeypatch.setattr(torrent, "prompt", fail_prompt)
    torrent.review_torrent(entries(("Show.mkv", 1), ("evil.exe", 1)))
    err = capsys.readouterr().err
    assert "NON-MEDIA EXECUTABLE/SCRIPT FILES FOUND" in err
    assert "   evil.exe" in err
    assert "ANIME_JP_ALLOW_UNSAFE=1" in err


def test_review_torrent_unsafe_ignores_safe_env_yes(monkeypatch):
    monkeypatch.setenv("ANIME_JP_YES", "1")
    prompts = answer(monkeypatch, "n")
    with pytest.raises(AnimeJPError, match=r"^aborted$"):
        torrent.review_torrent(entries(("Show.mkv", 1), ("evil.bat", 1)))
    assert prompts == ["Type 'yes' to continue anyway (anything else aborts): "]


def test_review_torrent_offenders_match_full_path_not_only_name(monkeypatch):
    # directory names or middle extensions are not dangerous: the path must end with the extension
    prompts = answer(monkeypatch, "yes")
    torrent.review_torrent(entries(("dir.sh/Show.mkv", 5), ("helper.sh.txt", 5)))
    assert prompts == ["Proceed? [Y/n] "]


# --- find_downloaded --------------------------------------------------------


def test_find_downloaded_searches_recursively_exact_name(tmp_path):
    target = tmp_path / "out" / "folder" / "Show - 01.mkv"
    target.parent.mkdir(parents=True)
    target.write_bytes(b"v")
    (tmp_path / "out" / "Show - 01.mkv.part").write_bytes(b"p")
    assert torrent.find_downloaded(tmp_path / "out", "Show - 01.mkv") == target
    assert torrent.find_downloaded(tmp_path / "out", "Missing.mkv") is None
    assert torrent.find_downloaded(tmp_path / "nope", "Show - 01.mkv") is None
    assert torrent.find_downloaded(tmp_path / "out", "folder") is None  # dirs don't count
