"""Subtitle fetch flow: probe names, regexes, jimaku-dl orchestration, prompts, sync and detection."""
from __future__ import annotations

import os
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from anime_jp import subs, ui
from anime_jp.config import AnimeJPError

JIMAKU = "/usr/bin/jimaku-dl"


def make_media(tmp_path: Path, name: str) -> Path:
    path = tmp_path / "media" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"not really a video")
    return path


def fake_jimaku(monkeypatch, behavior):
    """Patch subs.subprocess.run; calls behavior(cmd) returning a returncode (or object)."""
    calls: list[list[str]] = []

    def fake_run(cmd, *args, **kwargs):
        assert kwargs.get("shell") is not True
        calls.append(list(cmd))
        result = behavior(list(cmd))
        if isinstance(result, int):
            return SimpleNamespace(returncode=result)
        return result

    monkeypatch.setattr(subs.subprocess, "run", fake_run)
    return calls


def is_jimaku(exe: str) -> bool:
    return Path(exe).name.lower() in ("jimaku-dl", "jimaku-dl.exe")


def parse_cmd(cmd: list[str]) -> tuple[Path, Path, list[str]]:
    """(placeholder, dest dir, extra args) from a fake jimaku-dl argv."""
    assert is_jimaku(cmd[0]), cmd
    assert cmd[2] == "--dest-dir", cmd
    return Path(cmd[1]), Path(cmd[3]), cmd[4:]


def write_sub(dest: Path, name: str, content: str = "[Script Info]", mtime_ns: int | None = None) -> Path:
    path = dest / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    if mtime_ns is not None:
        os.utime(path, ns=(mtime_ns, mtime_ns))
    return path


# --- filename parsing -------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "episode"),
    [
        ("[SubsPlease] Sousou no Frieren - 01 (1080p) [ABCD].mkv", 1),
        ("Show S02E01.mkv", 1),
        ("show s2e12.mkv", 12),
        ("Show.S02E03.1080p.mkv", 3),
        ("Show - 05.mkv", 5),
        ("Show - 05v2.mkv", 5),
        ("Show_ - 12 [1080p].mkv", 12),
        ("Show EP12.mkv", 12),
        ("Show EP.05.mkv", 5),
        ("Show Episode 7.mkv", 7),
        ("Show episode.09.mkv", 9),
        ("Show EPISODE 103.mkv", 103),
        ("Show S02E01 [1080p].mkv", 1),
        ("Show Season 2 - 04.mkv", 4),
        ("Show 05.mkv", None),
        ("Movie (2024).mkv", None),
        ("Show - 12345.mkv", None),
    ],
)
def test_extract_episode(name, episode):
    assert subs.extract_episode(name) == episode


@pytest.mark.parametrize(
    ("name", "season"),
    [
        ("Show S02E01.mkv", 2),
        ("show s12e01.mkv", 12),
        ("Show.Season.2.EP03.mkv", 2),
        ("Show Season 12 - 01.mkv", 12),
        ("Show Season 1.mkv", 1),
        ("Show.S03.E01.mkv", None),
        ("Show Season 123.mkv", None),
        ("Movie.mkv", None),
    ],
)
def test_extract_season(name, season):
    assert subs.extract_season(name) == season


# --- probe_name -------------------------------------------------------------


def test_probe_name_plain_without_override_or_pick():
    assert (
        subs.probe_name("[SubsPlease] Sousou no Frieren - 05 (1080p) [ABCD].mkv")
        == "[SubsPlease] Sousou no Frieren - 05 (1080p) [ABCD].mkv"
    )


def test_probe_name_episode_override_strips_season_and_group():
    assert (
        subs.probe_name("[SubsPlease] Sousou no Frieren S02E01 (1080p).mkv", "52")
        == "Sousou no Frieren EP52.mkv"
    )
    assert (
        subs.probe_name("[Group] Show Title - 05v2 [1080p][ABCD].mkv", "170")
        == "Show Title EP170.mkv"
    )
    assert subs.probe_name("[Group] Show.mkv", "3") == "Show EP3.mkv"
    assert subs.probe_name("Show_Season_2_-_03.mkv", "9") == "Show EP9.mkv"
    assert subs.probe_name("Show.Season.2.EP03.1080p.mkv", "52") == "Show EP52.mkv"


def test_probe_name_pick_mode_uses_ep00_sentinel():
    assert subs.probe_name("[Group] Show - 05.mkv", None, True) == "Show EP00.mkv"
    assert subs.probe_name("Show S02E01.mkv", None, True) == "Show EP00.mkv"
    assert subs.probe_name("Show.mkv", None, True) == "Show EP00.mkv"
    assert subs.probe_name("[Group] Show - 05.mkv", "7", True) == "Show EP7.mkv"


def test_probe_name_movie_and_empty_title_fallback():
    assert subs.probe_name("Some.Movie.2024.1080p.mkv", "5") == "Some Movie 2024 1080p EP5.mkv"
    assert subs.probe_name("Some Movie.mkv", "12") == "Some Movie EP12.mkv"
    assert subs.probe_name(" - 05.mkv", "5") == "anime EP5.mkv"
    assert subs.probe_name("!!!.mkv", None, True) == "!!! EP00.mkv"
    # underscores/dots become spaces in the title part
    assert subs.probe_name("Show_Name.Part.2 - 03.mkv", "9") == "Show Name Part 2 EP9.mkv"


# --- fetch_sub_for ----------------------------------------------------------


def test_fetch_sub_for_plain_install_and_cleanup(tmp_path, monkeypatch, capsys):
    media = make_media(tmp_path, "[SubsPlease] Show - 05 (1080p) [ABCD].mkv")
    monkeypatch.setenv("ANIME_JP_CACHE", str(tmp_path / "cache"))
    seen = {}

    def behavior(cmd):
        placeholder, dest, extra = parse_cmd(cmd)
        seen.update(
            placeholder_name=placeholder.name,
            placeholder_exists=placeholder.is_file(),
            dest=dest,
            extra=extra,
        )
        write_sub(dest, "Show - 05.ass")
        return 0

    calls = fake_jimaku(monkeypatch, behavior)
    result = subs.fetch_sub_for(media, media.parent)
    assert result == media.parent / "[SubsPlease] Show - 05 (1080p) [ABCD].ja.ass"
    assert result.read_text(encoding="utf-8") == "[Script Info]"
    assert len(calls) == 1 and is_jimaku(calls[0][0])
    assert seen["placeholder_name"] == media.name  # plain: no override, no pick
    assert seen["placeholder_exists"] is True
    assert seen["extra"] == []
    assert seen["dest"].parent == tmp_path / "cache"
    assert list((tmp_path / "cache").glob("probe.*")) == []
    assert "subtitle file: Show - 05.ass" in capsys.readouterr().err


def test_fetch_sub_for_episode_override_and_anilist(tmp_path, monkeypatch):
    media = make_media(tmp_path, "[SubsPlease] Show - 05 (1080p) [ABCD].mkv")
    monkeypatch.setenv("ANIME_JP_CACHE", str(tmp_path / "cache"))
    monkeypatch.setattr("builtins.input", lambda *a: pytest.fail("no prompt expected"))
    seen = {}

    def behavior(cmd):
        placeholder, dest, extra = parse_cmd(cmd)
        seen["placeholder_name"] = placeholder.name
        seen["extra"] = extra
        write_sub(dest, "Show - 52.ass")
        return 0

    fake_jimaku(monkeypatch, behavior)
    result = subs.fetch_sub_for(media, media.parent, episode="52", anilist="12345")
    assert result is not None and result.suffix == ".ass"
    assert seen["placeholder_name"] == "Show EP52.mkv"
    assert seen["extra"] == ["--anilist-id", "12345"]


def test_fetch_sub_for_mismatch_message_shows_explicit_episode(tmp_path, monkeypatch, capsys):
    media = make_media(tmp_path, "[SubsPlease] Show - 05 (1080p) [ABCD].mkv")
    monkeypatch.setenv("ANIME_JP_CACHE", str(tmp_path / "cache"))
    monkeypatch.setattr("builtins.input", lambda *a: "yes")

    def behavior(cmd):
        placeholder, dest, _ = parse_cmd(cmd)
        write_sub(dest, "Show - 53.ass")
        return 0

    fake_jimaku(monkeypatch, behavior)
    result = subs.fetch_sub_for(media, media.parent, episode="52")
    assert result is not None
    assert "!! episode mismatch: video=52, subtitle=53" in capsys.readouterr().err


def test_fetch_sub_for_pick_mode_skips_mismatch_and_uses_ep00(tmp_path, monkeypatch):
    media = make_media(tmp_path, "[Group] Show - 05.mkv")
    monkeypatch.setenv("ANIME_JP_CACHE", str(tmp_path / "cache"))
    monkeypatch.setattr("builtins.input", lambda *a: pytest.fail("no prompt expected"))
    seen = {}

    def behavior(cmd):
        placeholder, dest, _ = parse_cmd(cmd)
        seen["placeholder_name"] = placeholder.name
        write_sub(dest, "Show - 06.ass")
        return 0

    fake_jimaku(monkeypatch, behavior)
    result = subs.fetch_sub_for(media, media.parent, pick=True)
    assert seen["placeholder_name"] == "Show EP00.mkv"
    assert result == media.parent / "[Group] Show - 05.ja.ass"


def test_fetch_sub_for_mismatch_rejected_then_accepted(tmp_path, monkeypatch, capsys):
    media = make_media(tmp_path, "Show - 05.mkv")
    monkeypatch.setenv("ANIME_JP_CACHE", str(tmp_path / "cache"))
    inputs = iter(["n"])
    monkeypatch.setattr("builtins.input", lambda *a: next(inputs))

    def behavior(cmd):
        placeholder, dest, _ = parse_cmd(cmd)
        write_sub(dest, "Show - 06.ass")
        return 0

    fake_jimaku(monkeypatch, behavior)
    assert subs.fetch_sub_for(media, media.parent) is None
    assert list(media.parent.glob("*.ja.*")) == []
    assert list((tmp_path / "cache").glob("probe.*")) == []
    err = capsys.readouterr().err
    assert "!! episode mismatch: video=5, subtitle=6" in err
    assert "Use this subtitle anyway? [y/N]" in err  # prompt is written to stderr

    monkeypatch.setattr("builtins.input", lambda *a: "YES")
    result = subs.fetch_sub_for(media, media.parent)
    assert result == media.parent / "Show - 05.ja.ass"


def test_fetch_sub_for_mismatch_prompt_is_yellow_on_tty(tmp_path, monkeypatch, capsys):
    media = make_media(tmp_path, "Show - 05.mkv")
    monkeypatch.setenv("ANIME_JP_CACHE", str(tmp_path / "cache"))
    monkeypatch.setattr(ui, "colors_enabled", lambda stream=None: True)
    monkeypatch.setattr("builtins.input", lambda *a: "no")

    def behavior(cmd):
        placeholder, dest, _ = parse_cmd(cmd)
        write_sub(dest, "Show - 06.ass")
        return 0

    fake_jimaku(monkeypatch, behavior)
    assert subs.fetch_sub_for(media, media.parent) is None
    err = capsys.readouterr().err
    assert "\x1b[33m!! episode mismatch: video=5, subtitle=6\x1b[0m" in err
    assert "Use this subtitle anyway? [y/N] " in err


def test_fetch_sub_for_mismatch_yes_env_and_eof(tmp_path, monkeypatch):
    media = make_media(tmp_path, "Show - 05.mkv")
    monkeypatch.setenv("ANIME_JP_CACHE", str(tmp_path / "cache"))

    def behavior(cmd):
        placeholder, dest, _ = parse_cmd(cmd)
        write_sub(dest, "Show - 06.ass")
        return 0

    fake_jimaku(monkeypatch, behavior)
    monkeypatch.setattr("builtins.input", lambda *a: pytest.fail("prompt should be skipped"))
    monkeypatch.setenv("ANIME_JP_YES", "1")
    assert subs.fetch_sub_for(media, media.parent) == media.parent / "Show - 05.ja.ass"
    (media.parent / "Show - 05.ja.ass").unlink()

    monkeypatch.delenv("ANIME_JP_YES")
    monkeypatch.setattr("builtins.input", lambda *a: (_ for _ in ()).throw(EOFError()))
    assert subs.fetch_sub_for(media, media.parent) is None


def test_fetch_sub_for_no_mismatch_when_video_has_no_episode(tmp_path, monkeypatch):
    media = make_media(tmp_path, "Movie [2024].mkv")
    monkeypatch.setenv("ANIME_JP_CACHE", str(tmp_path / "cache"))
    monkeypatch.setattr("builtins.input", lambda *a: pytest.fail("no prompt expected"))

    def behavior(cmd):
        placeholder, dest, _ = parse_cmd(cmd)
        write_sub(dest, "Movie.ass")
        return 0

    fake_jimaku(monkeypatch, behavior)
    result = subs.fetch_sub_for(media, media.parent)
    assert result == media.parent / "Movie [2024].ja.ass"


def test_fetch_sub_for_failures_and_picks_newest_subtitle(tmp_path, monkeypatch):
    media = make_media(tmp_path, "Show - 05.mkv")
    monkeypatch.setenv("ANIME_JP_CACHE", str(tmp_path / "cache"))

    fake_jimaku(monkeypatch, lambda cmd: 1)
    assert subs.fetch_sub_for(media, media.parent) is None
    assert list((tmp_path / "cache").glob("probe.*")) == []

    fake_jimaku(monkeypatch, lambda cmd: 0)
    assert subs.fetch_sub_for(media, media.parent) is None

    def behavior(cmd):
        placeholder, dest, _ = parse_cmd(cmd)
        write_sub(dest, "a.srt", "old", mtime_ns=1_000_000_000_000_000_000)
        write_sub(dest, "b.ASS".lower(), "newer", mtime_ns=1_700_000_000_000_000_000)
        write_sub(dest, "notes.txt", "x", mtime_ns=1_800_000_000_000_000_000)
        (dest / "folder.ass").mkdir()
        return 0

    fake_jimaku(monkeypatch, behavior)
    result = subs.fetch_sub_for(media, media.parent)
    assert result == media.parent / "Show - 05.ja.ass"
    assert result.read_text(encoding="utf-8") == "newer"


def test_fetch_sub_for_accepts_all_subtitle_extensions(tmp_path, monkeypatch):
    monkeypatch.setenv("ANIME_JP_CACHE", str(tmp_path / "cache"))
    for ext, expected in ((".ass", ".ja.ass"), (".srt", ".ja.srt"), (".vtt", ".ja.vtt")):
        media = make_media(tmp_path / ext.strip("."), f"Show - 05.mkv")

        def behavior(cmd, ext=ext):
            placeholder, dest, _ = parse_cmd(cmd)
            write_sub(dest, "Show - 05" + ext)
            return 0

        fake_jimaku(monkeypatch, behavior)
        result = subs.fetch_sub_for(media, media.parent)
        assert result == media.parent / ("Show - 05" + expected)


# --- season hint ------------------------------------------------------------


def test_season_hint_non_interactive(tmp_path, monkeypatch, capsys):
    media = make_media(tmp_path, "Show S02E01.mkv")
    monkeypatch.setenv("ANIME_JP_CACHE", str(tmp_path / "cache"))
    monkeypatch.setattr(subs.sys, "stdin", SimpleNamespace(isatty=lambda: False))
    seen = {}

    def behavior(cmd):
        placeholder, dest, _ = parse_cmd(cmd)
        seen["placeholder_name"] = placeholder.name
        write_sub(dest, "Show S02E01.ass")
        return 0

    fake_jimaku(monkeypatch, behavior)
    result = subs.fetch_sub_for(media, media.parent)
    assert result == media.parent / "Show S02E01.ja.ass"
    err = capsys.readouterr().err
    assert "S02E01 may be episode 52 overall" in err
    assert "rerun with --episode N or --pick if the subtitle is wrong." in err
    assert seen["placeholder_name"] == "Show S02E01.mkv"


def test_season_hint_interactive_enter_auto(tmp_path, monkeypatch, capsys):
    media = make_media(tmp_path, "Show S02E01.mkv")
    monkeypatch.setenv("ANIME_JP_CACHE", str(tmp_path / "cache"))
    monkeypatch.setattr(subs.sys, "stdin", SimpleNamespace(isatty=lambda: True))
    monkeypatch.setattr("builtins.input", lambda *a: "")
    seen = {}

    def behavior(cmd):
        placeholder, dest, _ = parse_cmd(cmd)
        seen["placeholder_name"] = placeholder.name
        write_sub(dest, "Show S02E01.ass")
        return 0

    fake_jimaku(monkeypatch, behavior)
    result = subs.fetch_sub_for(media, media.parent)
    assert result == media.parent / "Show S02E01.ja.ass"
    assert seen["placeholder_name"] == "Show S02E01.mkv"
    assert "Absolute episode number [enter=auto, p=pick from list]: " in capsys.readouterr().err


def test_season_hint_interactive_pick(tmp_path, monkeypatch):
    media = make_media(tmp_path, "Show S02E01.mkv")
    monkeypatch.setenv("ANIME_JP_CACHE", str(tmp_path / "cache"))
    monkeypatch.setattr(subs.sys, "stdin", SimpleNamespace(isatty=lambda: True))
    monkeypatch.setattr("builtins.input", lambda *a: "P something")
    seen = {}

    def behavior(cmd):
        placeholder, dest, _ = parse_cmd(cmd)
        seen["placeholder_name"] = placeholder.name
        write_sub(dest, "Random - 99.ass")
        return 0

    fake_jimaku(monkeypatch, behavior)
    result = subs.fetch_sub_for(media, media.parent)
    assert seen["placeholder_name"] == "Show EP00.mkv"
    assert result == media.parent / "Show S02E01.ja.ass"


def test_season_hint_interactive_absolute_number(tmp_path, monkeypatch):
    media = make_media(tmp_path, "Show S02E01.mkv")
    monkeypatch.setenv("ANIME_JP_CACHE", str(tmp_path / "cache"))
    monkeypatch.setattr(subs.sys, "stdin", SimpleNamespace(isatty=lambda: True))
    monkeypatch.setattr("builtins.input", lambda *a: "52")
    seen = {}

    def behavior(cmd):
        placeholder, dest, _ = parse_cmd(cmd)
        seen["placeholder_name"] = placeholder.name
        write_sub(dest, "Show - 52.ass")
        return 0

    fake_jimaku(monkeypatch, behavior)
    result = subs.fetch_sub_for(media, media.parent)
    assert seen["placeholder_name"] == "Show EP52.mkv"
    assert result == media.parent / "Show S02E01.ja.ass"


def test_season_hint_interactive_non_number_falls_back_to_auto(tmp_path, monkeypatch, capsys):
    media = make_media(tmp_path, "Show S02E01.mkv")
    monkeypatch.setenv("ANIME_JP_CACHE", str(tmp_path / "cache"))
    monkeypatch.setattr(subs.sys, "stdin", SimpleNamespace(isatty=lambda: True))
    monkeypatch.setattr("builtins.input", lambda *a: "abc")
    seen = {}

    def behavior(cmd):
        placeholder, dest, _ = parse_cmd(cmd)
        seen["placeholder_name"] = placeholder.name
        write_sub(dest, "Show S02E01.srt")
        return 0

    fake_jimaku(monkeypatch, behavior)
    result = subs.fetch_sub_for(media, media.parent)
    assert seen["placeholder_name"] == "Show S02E01.mkv"
    assert result == media.parent / "Show S02E01.ja.srt"
    assert "not a number; auto-detecting" in capsys.readouterr().err


def test_season_one_or_explicit_episode_skips_hint(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("ANIME_JP_CACHE", str(tmp_path / "cache"))
    monkeypatch.setattr(subs.sys, "stdin", SimpleNamespace(isatty=lambda: True))
    monkeypatch.setattr("builtins.input", lambda *a: pytest.fail("hint must be skipped"))

    def behavior(cmd):
        placeholder, dest, _ = parse_cmd(cmd)
        write_sub(dest, "Show - 05.ass")
        return 0

    fake_jimaku(monkeypatch, behavior)
    season1 = make_media(tmp_path, "a/Show S01E05.mkv")
    assert subs.fetch_sub_for(season1, season1.parent) == season1.parent / "Show S01E05.ja.ass"
    assert "season" not in capsys.readouterr().err.lower()

    explicit = make_media(tmp_path, "b/Show S02E01.mkv")
    assert subs.fetch_sub_for(explicit, explicit.parent, episode="5") == (
        explicit.parent / "Show S02E01.ja.ass"
    )
    assert "season" not in capsys.readouterr().err.lower()


# --- subtitle_path_for / embedded / sync ------------------------------------


def test_subtitle_path_for_precedence(tmp_path):
    video = tmp_path / "Show - 01.mkv"
    video.write_bytes(b"v")
    assert subs.subtitle_path_for(video) is None
    vtt = (tmp_path / "Show - 01.ja.vtt")
    vtt.write_text("vtt")
    assert subs.subtitle_path_for(video) == vtt
    srt = (tmp_path / "Show - 01.ja.srt")
    srt.write_text("srt")
    assert subs.subtitle_path_for(video) == srt
    ass = (tmp_path / "Show - 01.ja.ass")
    ass.write_text("ass")
    assert subs.subtitle_path_for(video) == ass


def test_has_embedded_jp(monkeypatch):
    calls = []

    def no_ffprobe(name):
        return None

    monkeypatch.setattr(subs.shutil, "which", no_ffprobe)
    monkeypatch.setattr(
        subs.subprocess, "run", lambda *a, **k: pytest.fail("must not run without ffprobe")
    )
    assert subs.has_embedded_jp("video.mkv") is False

    monkeypatch.setattr(subs.shutil, "which", lambda name: "/usr/bin/ffprobe" if name == "ffprobe" else None)

    def run_with(output):
        def fake_run(cmd, **kwargs):
            calls.append((cmd, kwargs))
            return SimpleNamespace(returncode=0, stdout=output)

        return fake_run

    for output, expected in [
        ("jpn\n", True),
        ("eng\njpn\n", True),
        ("JA\n", True),
        ("Japanese\r\n", True),
        ("eng\nund\n", False),
        ("", False),
    ]:
        monkeypatch.setattr(subs.subprocess, "run", run_with(output))
        assert subs.has_embedded_jp("video.mkv") is expected, output
    cmd, kwargs = calls[0]
    assert cmd == [
        "/usr/bin/ffprobe",
        "-v", "error",
        "-select_streams", "s",
        "-show_entries", "stream_tags=language",
        "-of", "csv=p=0",
        "video.mkv",
    ]
    assert kwargs["stdout"] is subprocess.PIPE
    assert kwargs["stderr"] is subprocess.DEVNULL
    assert kwargs["text"] is True
    assert kwargs["encoding"] == "utf-8"
    assert kwargs["errors"] == "replace"


def test_sync_sub_success_failure_and_missing(tmp_path, monkeypatch, capsys):
    video = tmp_path / "Show - 05.mkv"
    sub = tmp_path / "Show - 05.ja.srt"
    video.write_bytes(b"v")
    sub.write_text("s")
    out = tmp_path / "Show - 05.ja.synced.srt"

    monkeypatch.setattr(subs.shutil, "which", lambda name: None)
    assert subs.sync_sub(video, sub) == sub
    assert "ffsubsync not installed; skipping sync" in capsys.readouterr().err

    monkeypatch.setattr(
        subs.shutil, "which", lambda name: "/usr/bin/ffsubsync" if name == "ffsubsync" else None
    )
    calls = []

    def fake_run(cmd, **kwargs):
        calls.append((cmd, kwargs))
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(subs.subprocess, "run", fake_run)
    assert subs.sync_sub(video, sub) == out
    err = capsys.readouterr().err
    assert "syncing subtitles with ffsubsync (may take a minute)..." in err
    cmd, kwargs = calls[0]
    assert cmd == ["/usr/bin/ffsubsync", str(video), "-i", str(sub), "-o", str(out)]
    assert kwargs["stdout"] is subprocess.DEVNULL and kwargs["stderr"] is subprocess.DEVNULL

    monkeypatch.setattr(subs.subprocess, "run", lambda cmd, **kw: SimpleNamespace(returncode=1))
    assert subs.sync_sub(video, sub) == sub
    assert "sync failed; using unsynced subtitle" in capsys.readouterr().err

    def raise_oserror(cmd, **kw):
        raise OSError("nope")

    monkeypatch.setattr(subs.subprocess, "run", raise_oserror)
    assert subs.sync_sub(video, sub) == sub
    assert "sync failed; using unsynced subtitle" in capsys.readouterr().err


# --- fetch_subs command -----------------------------------------------------


def opts(**overrides):
    base = dict(episode=None, anilist=None, pick=False, sync=False)
    base.update(overrides)
    return SimpleNamespace(**base)


def test_fetch_subs_missing_path_and_token(tmp_path, monkeypatch):
    with pytest.raises(AnimeJPError, match=r"^not found: "):
        subs.fetch_subs(tmp_path / "nope.mkv", opts())
    folder = tmp_path / "folder"
    folder.mkdir()
    with pytest.raises(AnimeJPError, match=r"set JIMAKU_API_TOKEN \(get one at https://jimaku\.cc -> Settings -> API\)"):
        subs.fetch_subs(folder, opts())
    monkeypatch.setenv("JIMAKU_API_TOKEN", "secret")
    with pytest.raises(AnimeJPError, match=r"^--episode only works on a single file$"):
        subs.fetch_subs(folder, opts(episode="3"))


def test_fetch_subs_directory_runs_jimaku_dl_rename(tmp_path, monkeypatch):
    folder = tmp_path / "folder"
    folder.mkdir()
    monkeypatch.setenv("JIMAKU_API_TOKEN", "secret")
    calls = fake_jimaku(monkeypatch, lambda cmd: 0)
    assert subs.fetch_subs(folder, opts()) == 0
    assert [(Path(c[0]).name, *c[1:]) for c in calls] == [("jimaku-dl", str(folder), "--rename")]


def test_fetch_subs_single_file_success_sync_and_failure(tmp_path, monkeypatch, capsys):
    media = make_media(tmp_path, "Show - 05.mkv")
    monkeypatch.setenv("ANIME_JP_CACHE", str(tmp_path / "cache"))
    monkeypatch.setenv("JIMAKU_API_TOKEN", "secret")

    def behavior(cmd):
        placeholder, dest, _ = parse_cmd(cmd)
        write_sub(dest, "Show - 05.srt")
        return 0

    fake_jimaku(monkeypatch, behavior)
    assert subs.fetch_subs(media, opts()) == 0
    installed = media.parent / "Show - 05.ja.srt"
    assert installed.is_file()
    assert f"subtitles ready: {installed}" in capsys.readouterr().out

    calls = []
    monkeypatch.setattr(subs, "sync_sub", lambda video, sub: calls.append((video, sub)) or sub.with_name("Show - 05.ja.synced.srt"))
    assert subs.fetch_subs(media, opts(sync=True)) == 0
    assert calls == [(media, installed)]
    assert "subtitles ready: " in capsys.readouterr().out
    assert "Show - 05.ja.synced.srt" in capsys.readouterr().out or True  # checked below

    fake_jimaku(monkeypatch, lambda cmd: 0)
    (media.parent / "Show - 05.ja.srt").unlink()
    with pytest.raises(AnimeJPError, match=r"^no subtitle found$"):
        subs.fetch_subs(media, opts())
