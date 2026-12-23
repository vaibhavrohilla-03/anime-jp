"""CLI parsing, dependency checks, search actions, stream/download/play orchestration."""
from __future__ import annotations

import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from anime_jp import cli, ui
from anime_jp.config import AnimeJPError, Cancelled
from anime_jp.nyaa import Release
from anime_jp.torrent import md5_prefix


def run_main(monkeypatch, argv):
    """Run cli.main with stdout/stderr captured; returns (rc, out, err)."""
    import io

    out, err = io.StringIO(), io.StringIO()
    monkeypatch.setattr(cli.sys, "stdout", out)
    monkeypatch.setattr(cli.sys, "stderr", err)
    # ui helpers write through their own sys module object, same module instance
    rc = cli.main(argv)
    return rc, out.getvalue(), err.getvalue()


def release(title="Show - 05", link="https://nyaa.si/dl/1.torrent", epoch=2_000_000):
    return Release(title=title, link=link, size="1.0 GiB", seeders="10", trusted=True, remake=False, epoch=epoch)


# --- option parsing ---------------------------------------------------------


def test_parse_opts_defaults_and_forms():
    opts, pos = cli.parse_opts(["x"])
    assert (opts.episode, opts.anilist, opts.sync, opts.pick, opts.delay, opts.embedded) == (
        None, None, False, False, None, False
    )
    assert pos == ["x"]
    opts, pos = cli.parse_opts(
        ["-e", "52", "--anilist", "123", "-s", "-p", "-t", "0.4", "--embedded", "show.mkv"]
    )
    assert opts == cli.Options(episode="52", anilist="123", sync=True, pick=True, delay="0.4", embedded=True)
    assert pos == ["show.mkv"]
    opts, pos = cli.parse_opts(
        ["--episode=52", "--anilist=123", "--delay=-1.2", "--sync", "--pick", "a", "b"]
    )
    assert opts == cli.Options(episode="52", anilist="123", sync=True, pick=True, delay="-1.2", embedded=False)
    assert pos == ["a", "b"]
    opts, pos = cli.parse_opts(["-t", "-0.25", "video.mkv"])
    assert opts.delay == "-0.25" and pos == ["video.mkv"]
    opts, pos = cli.parse_opts(["-t", "0", "video.mkv"])
    assert opts.delay == "0"
    opts, pos = cli.parse_opts(["--", "-not-an-option", "--pick"])
    assert opts == cli.Options() and pos == ["-not-an-option", "--pick"]
    opts, pos = cli.parse_opts(["--delay=1.5", "--", "file.mkv"])
    assert opts.delay == "1.5" and pos == ["file.mkv"]


@pytest.mark.parametrize("argv", [
    ["--recent"], ["--url"], ["-x"], ["--unknown=1"], ["-sp"], ["--sync=1"], ["-"],
])
def test_parse_opts_rejects_unknown_options_except_lone_dash_is_positional(argv):
    if argv == ["-"]:
        opts, pos = cli.parse_opts(argv)
        assert pos == ["-"]
        return
    with pytest.raises(AnimeJPError, match=r"^unknown option: "):
        cli.parse_opts(argv)


@pytest.mark.parametrize("argv, message", [
    (["--episode="], "--episode needs an absolute episode number"),
    (["--episode"], "--episode needs an absolute episode number"),
    (["-e"], "--episode needs an absolute episode number"),
    (["-e", "--pick"], "--episode needs an absolute episode number"),
    (["--anilist="], "--anilist needs an AniList ID"),
    (["--anilist"], "--anilist needs an AniList ID"),
    (["-a"], "--anilist needs an AniList ID"),
    (["-a", "--pick"], "--anilist needs an AniList ID"),
])
def test_parse_opts_missing_values(argv, message):
    with pytest.raises(AnimeJPError) as excinfo:
        cli.parse_opts(argv)
    assert str(excinfo.value) == message


@pytest.mark.parametrize("value", ["0.5", "-1.2", "1", "-0.5", "12.75", "-0", "00.10"])
def test_parse_delay_valid(value):
    assert cli._parse_delay(value) == value
    opts, _ = cli.parse_opts(["--delay=" + value, "x"])
    assert opts.delay == value
    opts, _ = cli.parse_opts(["-t", value, "x"])
    assert opts.delay == value


@pytest.mark.parametrize("value", ["", "abc", "1.", ".5", "1e3", "+1", "-", "--1", "1,2", "1.2.3", " 1"])
def test_parse_delay_invalid(value):
    with pytest.raises(AnimeJPError, match=r"^--delay needs seconds, e\.g\. --delay 0\.5 or --delay=-1\.2$"):
        cli._parse_delay(value)
    with pytest.raises(AnimeJPError):
        cli.parse_opts(["--delay=" + value, "x"])
    with pytest.raises(AnimeJPError):
        cli.parse_opts(["-t", value, "x"])


def test_parse_search_flags_and_query():
    assert cli.parse_search([]) == (False, False, None, "")
    assert cli.parse_search(["frieren"]) == (False, False, None, "frieren")
    assert cli.parse_search(["sousou", "no", "frieren"]) == (False, False, None, "sousou no frieren")
    assert cli.parse_search(["--url", "frieren"]) == (True, False, None, "frieren")
    assert cli.parse_search(["-u", "frieren"]) == (True, False, None, "frieren")
    assert cli.parse_search(["frieren", "-u"]) == (True, False, None, "frieren")
    assert cli.parse_search(["--recent"]) == (False, True, None, "")
    assert cli.parse_search(["--recent", "2"]) == (False, True, 2, "")
    assert cli.parse_search(["--recent=2"]) == (False, True, 2, "")
    assert cli.parse_search(["--recent=12"]) == (False, True, 12, "")
    assert cli.parse_search(["--recent", "--url"]) == (True, True, None, "")
    assert cli.parse_search(["--url", "--recent"]) == (True, True, None, "")
    assert cli.parse_search(["-u", "--recent", "3"]) == (True, True, 3, "")
    assert cli.parse_search(["--recent=3", "-u"]) == (True, True, 3, "")
    assert cli.parse_search(["--recent", "frieren"]) == (False, True, None, "frieren")
    assert cli.parse_search(["--recent", "2", "frieren"]) == (False, True, 2, "frieren")
    assert cli.parse_search(["--", "--recent", "-u"]) == (False, False, None, "--recent -u")


@pytest.mark.parametrize("argv", [
    ["--recent", "0"],
    ["--recent", "-1"],
    ["--recent", "-5"],
    ["--recent=0"],
    ["--recent=-2"],
    ["--recent=abc"],
    ["--recent="],
    ["--recent=2.5"],
    ["--recent=+2"],
])
def test_parse_search_recent_validation(argv):
    with pytest.raises(AnimeJPError, match=r"^--recent needs a positive number of weeks$"):
        cli.parse_search(argv)


def test_parse_search_unknown_option():
    with pytest.raises(AnimeJPError, match=r"^unknown option: --bogus$"):
        cli.parse_search(["--bogus"])


# --- startup checks ---------------------------------------------------------


def test_missing_tools_reports_all_missing_with_hints(monkeypatch):
    monkeypatch.setattr(cli.shutil, "which", lambda name: "/bin/" + name)
    assert cli.missing_tools() == []
    monkeypatch.setattr(cli.shutil, "which", lambda name: None)
    missing = cli.missing_tools()
    assert [name for name, _ in missing] == ["fzf", "mpv", "webtorrent", "jimaku-dl"]
    hints = dict(missing)
    assert "apt install fzf" in hints["fzf"] and "brew install fzf" in hints["fzf"]
    assert "mpv" in hints["mpv"]
    assert "npm install -g webtorrent-cli" in hints["webtorrent"]
    assert "pipx install jimaku-dl" in hints["jimaku-dl"]
    monkeypatch.setattr(cli.shutil, "which", lambda name: None if name in ("fzf", "jimaku-dl") else "/bin/" + name)
    assert [name for name, _ in cli.missing_tools()] == ["fzf", "jimaku-dl"]


def test_main_missing_tools_prints_all_and_exits_nonzero(monkeypatch):
    monkeypatch.setattr(cli, "missing_tools", lambda: [("fzf", "install fzf hint"), ("mpv", "install mpv hint")])
    rc, out, err = run_main(monkeypatch, ["search", "frieren"])
    assert rc == 1
    assert out == ""
    assert "anime-jp: missing required tools:" in err
    assert "fzf" in err and "install fzf hint" in err
    assert "mpv" in err and "install mpv hint" in err
    assert "install the missing tools and try again" in err
    # no token check reached / no command executed
    assert "JIMAKU_API_TOKEN" not in err and "Traceback" not in err
    # hidden helpers and help bypass the dependency check
    monkeypatch.setattr(cli.ui, "run_helper", lambda command, rest: 0)
    assert run_main(monkeypatch, ["_preview", "4", "x"])[0] == 0
    assert run_main(monkeypatch, ["help"])[0] == 0


def test_main_help_bypasses_dependencies_and_prints_usage(monkeypatch):
    monkeypatch.setattr(cli, "missing_tools", lambda: pytest.fail("help must not check tools"))
    for flag in ("help", "-h", "--help"):
        rc, out, err = run_main(monkeypatch, [flag])
        assert rc == 0 and err == ""
        assert "Usage:" in out
        assert "anime-jp search --recent [N]" in out
        assert "JIMAKU_API_TOKEN" in out


def test_main_unknown_command(monkeypatch):
    monkeypatch.setattr(cli, "missing_tools", lambda: [])
    rc, out, err = run_main(monkeypatch, ["bogus"])
    assert rc == 1 and out == ""
    assert err.strip() == "anime-jp: unknown command 'bogus' (try: anime-jp help)"


def test_main_wraps_errors_and_interrupts(monkeypatch):
    monkeypatch.setattr(cli, "missing_tools", lambda: [])
    monkeypatch.setattr(cli, "cmd_search", lambda rest: (_ for _ in ()).throw(AnimeJPError("boom")))
    rc, out, err = run_main(monkeypatch, ["search", "x"])
    assert rc == 1 and out == "" and err == "anime-jp: boom\n"

    monkeypatch.setattr(cli, "cmd_search", lambda rest: (_ for _ in ()).throw(Cancelled()))
    rc, out, err = run_main(monkeypatch, ["search", "x"])
    assert (rc, out, err) == (130, "", "")

    monkeypatch.setattr(cli, "cmd_search", lambda rest: (_ for _ in ()).throw(KeyboardInterrupt()))
    rc, out, err = run_main(monkeypatch, ["search", "x"])
    assert (rc, out, err) == (130, "", "")
    assert "Traceback" not in err


def test_main_dispatches_each_command(monkeypatch):
    monkeypatch.setattr(cli, "missing_tools", lambda: [])
    calls = []
    monkeypatch.setattr(cli, "cmd_search", lambda rest: calls.append(("search", rest)) or 0)
    monkeypatch.setattr(cli, "cmd_play", lambda rest: calls.append(("play", rest)) or 0)
    monkeypatch.setattr(cli, "cmd_fetch", lambda rest: calls.append(("fetch", rest)) or 0)
    monkeypatch.setattr(cli, "cmd_stream", lambda rest: calls.append(("stream", rest)) or 0)
    monkeypatch.setattr(cli, "cmd_download", lambda rest: calls.append(("download", rest)) or 0)
    assert cli.main([]) == 0
    assert cli.main(["search", "q"]) == 0
    assert cli.main(["play", "f"]) == 0
    assert cli.main(["fetch", "f"]) == 0
    assert cli.main(["stream", "x"]) == 0
    assert cli.main(["download", "x"]) == 0
    assert calls == [
        ("search", []),
        ("search", ["q"]),
        ("play", ["f"]),
        ("fetch", ["f"]),
        ("stream", ["x"]),
        ("download", ["x"]),
    ]


# --- search -----------------------------------------------------------------


def test_pick_torrent_non_interactive_empty_query(monkeypatch):
    monkeypatch.setattr(cli.sys, "stdin", SimpleNamespace(isatty=lambda: False))
    with pytest.raises(AnimeJPError, match=r"^empty query$"):
        cli.pick_torrent("")
    with pytest.raises(AnimeJPError, match=r"^empty query$"):
        cli.pick_torrent("   ")


def test_pick_torrent_prompts_for_query(monkeypatch):
    monkeypatch.setattr(cli.sys, "stdin", SimpleNamespace(isatty=lambda: True))
    prompts = []
    monkeypatch.setattr(cli, "prompt", lambda text: prompts.append(text) or "frieren")
    seen = {}

    def fake_search(query):
        seen["query"] = query
        return [release()]

    monkeypatch.setattr(cli, "search", fake_search)
    monkeypatch.setattr(ui, "pick_release", lambda rows, query: seen.update(rows=rows, q=query) or "URL")
    assert cli.pick_torrent("") == "URL"
    assert prompts == ["Search Nyaa: "]
    assert seen["query"] == "frieren" and seen["q"] == "frieren"
    assert seen["rows"] == [release().row()]

    monkeypatch.setattr(cli, "prompt", lambda text: "")
    with pytest.raises(AnimeJPError, match=r"^empty query$"):
        cli.pick_torrent("")


def test_pick_torrent_no_results_and_network_error(monkeypatch):
    monkeypatch.setattr(cli, "search", lambda query: [])
    with pytest.raises(AnimeJPError, match=r"^no results for: frieren$"):
        cli.pick_torrent("frieren")
    monkeypatch.setattr(cli, "search", lambda query: (_ for _ in ()).throw(AnimeJPError("Nyaa request failed (blocked?)")))
    with pytest.raises(AnimeJPError, match=r"^Nyaa request failed \(blocked\?\)$"):
        cli.pick_torrent("frieren")


def test_pick_recent_full_flow_and_messages(monkeypatch, capsys):
    weeks = [(300, "This week"), (200, "Last week"), (100, "Week of 26 Oct")]
    monkeypatch.setattr(cli, "season_weeks", lambda back=0: weeks)
    monkeypatch.setattr(ui, "pick_week", lambda ws: ws[0])
    rows = [
        "Mon 07:30\tep 1\tTitle Romaji\tTitle Romaji\tTitle English\tSyn1|Syn2",
        "Tue 08:00\tep 2\tOther\tOther\t\t",
    ]
    monkeypatch.setattr(cli, "week_schedule", lambda key: rows)
    picked = []

    def fake_pick_show(data, when, count):
        picked.append((list(data), when, count))
        return "Tue 08:00\tep 2\tOther\tOther\t\t" if len(picked) == 1 else data[0]

    monkeypatch.setattr(ui, "pick_show", fake_pick_show)
    listing_calls = []

    def fake_listing_for(since, names):
        listing_calls.append((since, list(names)))
        return None if len(listing_calls) == 1 else [release()]

    monkeypatch.setattr(cli, "listing_for", fake_listing_for)
    monkeypatch.setattr(ui, "pick_release", lambda rels, query: "PICKED-URL")
    assert cli.pick_recent(None) == "PICKED-URL"
    captured = capsys.readouterr()
    assert "loading This week schedule from AniList…" in captured.err
    assert "no recent Nyaa releases found for Other — pick another show" in captured.err
    assert picked == [(rows, "This week (so far)", 2), (rows, "This week (so far)", 2)]
    assert listing_calls == [
        (300 - 604800, ["Other", "", ""]),
        (300 - 604800, ["Title Romaji", "Title English", "Syn1", "Syn2"]),
    ]


def test_pick_recent_passes_back_and_other_week_label(monkeypatch):
    seen = {}
    monkeypatch.setattr(cli, "season_weeks", lambda back=0: seen.setdefault("back", back) and None or [(150, "Week of 26 Oct")])
    monkeypatch.setattr(ui, "pick_week", lambda ws: ws[-1])
    monkeypatch.setattr(cli, "week_schedule", lambda key: ["x\ty\tz"])
    notes = []
    monkeypatch.setattr(ui, "pick_show", lambda rows, when, count: notes.append((when, count)) or rows[0])
    monkeypatch.setattr(cli, "listing_for", lambda since, names: (notes.append(since) or [release()]))
    monkeypatch.setattr(ui, "pick_release", lambda rels, query: "URL")
    assert cli.pick_recent(2) == "URL"
    assert seen["back"] == 2
    assert notes == [("Week of 26 Oct", 1), 150 - 604800]


def test_pick_recent_no_weeks_no_episodes_and_cancel(monkeypatch):
    monkeypatch.setattr(cli, "season_weeks", lambda back=0: [])
    with pytest.raises(AnimeJPError, match=r"^no weeks in the current season$"):
        cli.pick_recent(None)

    monkeypatch.setattr(cli, "season_weeks", lambda back=0: [(10, "Last week")])
    monkeypatch.setattr(ui, "pick_week", lambda ws: (10, "Last week"))
    monkeypatch.setattr(cli, "week_schedule", lambda key: [])
    with pytest.raises(AnimeJPError, match=r"^no episodes aired in Last week$"):
        cli.pick_recent(None)

    monkeypatch.setattr(cli, "week_schedule", lambda key: ["a"])
    monkeypatch.setattr(ui, "pick_show", lambda rows, when, count: (_ for _ in ()).throw(Cancelled()))
    with pytest.raises(Cancelled):
        cli.pick_recent(None)


def test_cmd_search_behaviour(monkeypatch, capsys):
    calls = []
    monkeypatch.setattr(cli, "pick_torrent", lambda query: calls.append(("torrent", query)) or "URL-1")
    monkeypatch.setattr(cli, "pick_recent", lambda weeks: calls.append(("recent", weeks)) or "URL-2")
    menus = []
    monkeypatch.setattr(cli, "action_menu", lambda url: menus.append(url) or 9)

    assert cli.cmd_search(["--url", "frieren"]) == 0
    assert capsys.readouterr().out == "URL-1\n"
    assert menus == []

    assert cli.cmd_search(["--url", "--recent", "2"]) == 0
    assert capsys.readouterr().out == "URL-2\n"
    assert menus == []

    assert cli.cmd_search(["--recent"]) == 9
    assert menus == ["URL-2"]

    assert cli.cmd_search(["-u", "--recent=3"]) == 0
    assert capsys.readouterr().out == "URL-2\n"

    assert cli.cmd_search(["frieren"]) == 9
    assert calls == [
        ("torrent", "frieren"),
        ("recent", 2),
        ("recent", None),
        ("recent", 3),
        ("torrent", "frieren"),
    ]
    assert menus == ["URL-2", "URL-1"]


def test_cmd_search_recent_with_search_term_is_an_error(monkeypatch, capsys):
    monkeypatch.setattr(cli, "pick_recent", lambda weeks: pytest.fail("should not search"))
    with pytest.raises(AnimeJPError) as excinfo:
        cli.cmd_search(["--recent", "frieren"])
    assert str(excinfo.value) == "--recent lists everything; drop the search term 'frieren'"
    with pytest.raises(AnimeJPError) as excinfo:
        cli.cmd_search(["--recent=2", "-u", "sousou", "no", "frieren"])
    assert str(excinfo.value) == "--recent lists everything; drop the search term 'sousou no frieren'"


# --- action menu / download only --------------------------------------------


def test_action_menu_dispatches(monkeypatch):
    calls = []
    monkeypatch.setattr(cli, "do_stream", lambda t, o: calls.append(("stream", t, o)) or 3)
    monkeypatch.setattr(cli, "do_download", lambda t, o: calls.append(("download", t, o)) or 4)
    monkeypatch.setattr(cli, "do_download_only", lambda t: calls.append(("only", t)) or 5)
    for action, expected in [
        (ui.ACTION_STREAM, 3),
        (ui.ACTION_DOWNLOAD_PLAY, 4),
        (ui.ACTION_DOWNLOAD_ONLY, 5),
        ("something else", 0),
    ]:
        monkeypatch.setattr(ui, "pick_action", lambda action=action: action)
        assert cli.action_menu("TORRENT") == expected
    assert calls == [
        ("stream", "TORRENT", cli.Options()),
        ("download", "TORRENT", cli.Options()),
        ("only", "TORRENT"),
    ]


def test_do_download_only_resolves_and_downloads(monkeypatch, tmp_path, capsys):
    videos = tmp_path / "videos"
    monkeypatch.setattr(cli, "videos_dir", lambda: videos)
    resolved = []

    def fake_resolve(ident):
        resolved.append(ident)
        return "RESOLVED"

    monkeypatch.setattr(cli, "resolve_torrent", fake_resolve)
    monkeypatch.setattr(cli.shutil, "which", lambda name: "/usr/bin/webtorrent" if name == "webtorrent" else None)
    commands = []
    monkeypatch.setattr(
        cli.subprocess, "run",
        lambda cmd, *a, **k: commands.append(cmd) or SimpleNamespace(returncode=0),
    )
    assert cli.do_download_only("https://nyaa.si/dl/1.torrent") == 0
    assert resolved == ["https://nyaa.si/dl/1.torrent"]
    assert videos.is_dir()
    assert commands == [["/usr/bin/webtorrent", "download", "RESOLVED", "--out", str(videos)]]


def test_do_download_only_oserror(monkeypatch, tmp_path):
    monkeypatch.setattr(cli, "videos_dir", lambda: tmp_path / "videos")
    monkeypatch.setattr(cli, "resolve_torrent", lambda ident: "R")
    monkeypatch.setattr(cli.shutil, "which", lambda name: "webtorrent")

    def boom(cmd, *a, **k):
        raise OSError("missing")

    monkeypatch.setattr(cli.subprocess, "run", boom)
    with pytest.raises(AnimeJPError, match=r"^could not run webtorrent$"):
        cli.do_download_only("magnet:x")


# --- shared helpers for play/stream/download tests --------------------------


def no_token(monkeypatch):
    monkeypatch.delenv("JIMAKU_API_TOKEN", raising=False)


def with_token(monkeypatch, value="secret-token"):
    monkeypatch.setenv("JIMAKU_API_TOKEN", value)


def make_video(tmp_path, name="Show - 05.mkv", folder="media"):
    path = tmp_path / folder / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"fake video")
    return path


def info_for(*files, hash_name="TorrentName"):
    return {
        "name": hash_name,
        "files": [
            {"path": path, "name": path.rsplit("/", 1)[-1], "length": length}
            for path, length in files
        ],
    }


# --- play local -------------------------------------------------------------


@pytest.mark.parametrize("target", ["play", "local"])
def test_do_play_local_requires_token_first(monkeypatch, tmp_path, target):
    no_token(monkeypatch)
    with pytest.raises(AnimeJPError, match=r"^set JIMAKU_API_TOKEN \(get one at https://jimaku\.cc -> Settings -> API\)$"):
        cli.do_play_local(str(tmp_path / "missing.mkv"), cli.Options())


def test_do_play_local_missing_path_dir_errors_and_episode(monkeypatch, tmp_path):
    with_token(monkeypatch)
    with pytest.raises(AnimeJPError, match=r"^not found: "):
        cli.do_play_local(str(tmp_path / "nope.mkv"), cli.Options())
    folder = tmp_path / "folder"
    folder.mkdir()
    with pytest.raises(AnimeJPError, match=r"^--episode only works on a single file$"):
        cli.do_play_local(str(folder), cli.Options(episode="2"))
    with pytest.raises(AnimeJPError, match=r"^no video files found$"):
        cli.do_play_local(str(folder), cli.Options())
    (folder / "readme.txt").write_text("x")
    with pytest.raises(AnimeJPError, match=r"^no video files found$"):
        cli.do_play_local(str(folder), cli.Options())


def test_do_play_local_directory_picks_first_local_video(monkeypatch, tmp_path):
    with_token(monkeypatch)
    folder = tmp_path / "folder"
    folder.mkdir()
    (folder / "b.mp4").write_bytes(b"v")
    (folder / "a.mkv").write_bytes(b"v")
    (folder / "a.avi").write_bytes(b"v")
    (folder / "sub").mkdir()
    played = []
    monkeypatch.setattr(cli, "has_embedded_jp", lambda path: True)
    monkeypatch.setattr(cli, "mpv_play", lambda media, sub=None, delay=None: played.append((media, sub, delay)) or 0)
    assert cli.do_play_local(str(folder), cli.Options(delay="0.5")) == 0
    assert played == [(folder / "a.mkv", None, "0.5")]


def test_do_play_local_embedded_skips_fetch_and_prints(monkeypatch, tmp_path, capsys):
    with_token(monkeypatch)
    video = make_video(tmp_path)
    played = []
    monkeypatch.setattr(cli, "has_embedded_jp", lambda path: True)
    monkeypatch.setattr(cli, "fetch_sub_for", lambda *a: pytest.fail("must not fetch"))
    monkeypatch.setattr(cli, "mpv_play", lambda media, sub=None, delay=None: played.append((media, sub, delay)) or 4)
    assert cli.do_play_local(str(video), cli.Options(delay="0.4")) == 4
    assert "using embedded subtitle track (--slang=jpn)" in capsys.readouterr().out
    assert played == [(video, None, "0.4")]

    explicit = make_video(tmp_path, "Other.mkv")
    monkeypatch.setattr(cli, "has_embedded_jp", lambda path: pytest.fail("--embedded must skip detection"))
    assert cli.do_play_local(str(explicit), cli.Options(embedded=True)) == 4
    assert "using embedded subtitle track (--slang=jpn)" in capsys.readouterr().out
    assert played[-1] == (explicit, None, None)


def test_do_play_local_reuses_existing_sub_and_syncs(monkeypatch, tmp_path):
    with_token(monkeypatch)
    video = make_video(tmp_path)
    existing = tmp_path / "media" / "Show - 05.ja.ass"
    existing.write_text("s")
    played = []
    synced = []
    monkeypatch.setattr(cli, "has_embedded_jp", lambda path: False)
    monkeypatch.setattr(cli, "subtitle_path_for", lambda path: existing)
    monkeypatch.setattr(cli, "fetch_sub_for", lambda *a: pytest.fail("existing sub should be reused"))
    monkeypatch.setattr(cli, "sync_sub", lambda v, s: synced.append((v, s)) or s.with_name("synced.ass"))
    monkeypatch.setattr(cli, "mpv_play", lambda media, sub=None, delay=None: played.append((media, sub, delay)) or 0)
    assert cli.do_play_local(str(video), cli.Options(sync=True)) == 0
    assert synced == [(video, existing)]
    assert played == [(video, existing.with_name("synced.ass"), None)]

    synced.clear()
    played.clear()
    assert cli.do_play_local(str(video), cli.Options()) == 0
    assert synced == [] and played == [(video, existing, None)]


def test_do_play_local_fetches_sub_and_forwards_options(monkeypatch, tmp_path):
    with_token(monkeypatch)
    video = make_video(tmp_path)
    fetched = []
    new_sub = tmp_path / "media" / "Show - 05.ja.srt"

    def fake_fetch(media, dest, episode, anilist, pick):
        fetched.append((media, dest, episode, anilist, pick))
        return new_sub

    monkeypatch.setattr(cli, "has_embedded_jp", lambda path: False)
    monkeypatch.setattr(cli, "subtitle_path_for", lambda path: None)
    monkeypatch.setattr(cli, "fetch_sub_for", fake_fetch)
    played = []
    monkeypatch.setattr(cli, "mpv_play", lambda media, sub=None, delay=None: played.append((media, sub, delay)) or 0)
    opts = cli.Options(episode="52", anilist="99", pick=True, delay="-0.2")
    assert cli.do_play_local(str(video), opts) == 0
    assert fetched == [(video, video.parent, "52", "99", True)]
    assert played == [(video, new_sub, "-0.2")]


def test_do_play_local_fetch_failure_warns_and_plays_without_subs(monkeypatch, tmp_path, capsys):
    with_token(monkeypatch)
    video = make_video(tmp_path)
    monkeypatch.setattr(cli, "has_embedded_jp", lambda path: False)
    monkeypatch.setattr(cli, "subtitle_path_for", lambda path: None)
    monkeypatch.setattr(cli, "fetch_sub_for", lambda *a: None)
    played = []
    monkeypatch.setattr(cli, "mpv_play", lambda media, sub=None, delay=None: played.append((media, sub, delay)) or 0)
    assert cli.do_play_local(str(video), cli.Options()) == 0
    err = capsys.readouterr().err
    assert "warning: no JP subtitle found; playing without external subs" in err
    assert played == [(video, None, None)]


# --- stream -----------------------------------------------------------------


def stream_setup(monkeypatch, tmp_path, files=None, name="Show - 05.mkv", rc=0):
    """Patch stream dependencies and return (cache, commands, fetch_calls, completed)."""
    with_token(monkeypatch)
    cache = tmp_path / "cache"
    monkeypatch.setattr(cli, "cache_dir", lambda: cache)
    monkeypatch.setattr(cli, "resolve_torrent", lambda ident: "RESOLVED:" + ident)
    files = files or [(f"folder/{name}", 1000), ("folder/readme.txt", 1)]
    info = info_for(*files)
    monkeypatch.setattr(cli, "torrent_info", lambda ident: info)
    monkeypatch.setattr(cli, "review_torrent", lambda data: None)
    monkeypatch.setattr(cli.shutil, "which", lambda n: "/usr/bin/webtorrent" if n == "webtorrent" else None)
    commands = []

    def fake_run(cmd, *a, **k):
        commands.append(cmd)
        return SimpleNamespace(returncode=rc)

    monkeypatch.setattr(cli.subprocess, "run", fake_run)
    fetch_calls = []

    def fake_fetch(media, dest, episode=None, anilist=None, pick=False):
        fetch_calls.append((media, dest, episode, anilist, pick))
        sub = dest / (media.stem + ".ja.ass")
        sub.write_text("sub")
        return sub

    monkeypatch.setattr(cli, "fetch_sub_for", fake_fetch)
    return cache, commands, fetch_calls, info


def test_do_stream_requires_token(monkeypatch):
    no_token(monkeypatch)
    monkeypatch.setattr(cli, "resolve_torrent", lambda ident: pytest.fail("must check token first"))
    with pytest.raises(AnimeJPError, match=r"^set JIMAKU_API_TOKEN"):
        cli.do_stream("magnet:x", cli.Options())


def test_do_stream_success_with_subtitle_and_full_argv(monkeypatch, tmp_path, capsys):
    cache, commands, fetch_calls, info = stream_setup(monkeypatch, tmp_path, rc=6)
    assert cli.do_stream("magnet:?x", cli.Options()) == 6
    name = "Show - 05.mkv"
    subdir = cache / "subs" / md5_prefix(name)
    assert len(md5_prefix(name)) == 12
    placeholder = subdir / name
    assert fetch_calls == [(placeholder, subdir, None, None, False)]
    sub = subdir / "Show - 05.ja.ass"
    assert sub.is_file()
    assert commands == [[
        "/usr/bin/webtorrent", "RESOLVED:magnet:?x", "--mpv", "-s", "0",
        "--subtitles", str(sub),
        "--player-args=--alang=jpn,ja,japanese,jp --slang=jpn,ja,japanese,jp --sub-auto=fuzzy",
    ]]
    out = capsys.readouterr().out
    assert f"streaming {name}" in out


def test_do_stream_passes_episode_anilist_pick_and_delay(monkeypatch, tmp_path, capsys):
    cache, commands, fetch_calls, info = stream_setup(monkeypatch, tmp_path)
    opts = cli.Options(episode="52", anilist="777", pick=True, delay="0.4")
    assert cli.do_stream("torrent-id", opts) == 0
    placeholder, subdir, episode, anilist, pick = fetch_calls[0]
    assert (episode, anilist, pick) == ("52", "777", True)
    player_args = commands[0][-1]
    assert player_args == (
        "--player-args=--alang=jpn,ja,japanese,jp --slang=jpn,ja,japanese,jp "
        "--sub-auto=fuzzy --sub-delay=0.4"
    )


def test_do_stream_picks_largest_video_index(monkeypatch, tmp_path):
    cache, commands, fetch_calls, info = stream_setup(
        monkeypatch, tmp_path,
        files=[("a/Ep1.mkv", 10), ("a/Ep2.mkv", 500), ("a/extra.mp4", 20), ("a/x.srt", 9999)],
    )
    assert cli.do_stream("id", cli.Options()) == 0
    assert "-s" in commands[0]
    assert commands[0][commands[0].index("-s") + 1] == "1"
    assert fetch_calls[0][0].name == "Ep2.mkv"
    assert fetch_calls[0][1] == cache / "subs" / md5_prefix("Ep2.mkv")


def test_do_stream_sync_warns_while_streaming(monkeypatch, tmp_path, capsys):
    cache, commands, fetch_calls, info = stream_setup(monkeypatch, tmp_path)
    monkeypatch.setattr(cli, "sync_sub", lambda *a: pytest.fail("ffsubsync cannot run while streaming"))
    assert cli.do_stream("id", cli.Options(sync=True)) == 0
    err = capsys.readouterr().err
    assert "--sync needs the full audio track; while streaming use --delay or mpv z/x keys" in err
    assert "--synced" not in " ".join(commands[0])


def test_do_stream_without_subtitle_and_embedded(monkeypatch, tmp_path, capsys):
    cache, commands, fetch_calls, info = stream_setup(monkeypatch, tmp_path)
    monkeypatch.setattr(cli, "fetch_sub_for", lambda *a: None)
    assert cli.do_stream("id", cli.Options(sync=True)) == 0
    out = capsys.readouterr()
    assert "streaming Show - 05.mkv (no external subtitle)" in out.out
    assert "--sync needs the full audio track" not in out.err
    assert commands[0] == [
        "/usr/bin/webtorrent", "RESOLVED:id", "--mpv", "-s", "0",
        "--player-args=--alang=jpn,ja,japanese,jp --slang=jpn,ja,japanese,jp --sub-auto=fuzzy",
    ]

    cache, commands, fetch_calls, info = stream_setup(monkeypatch, tmp_path / "b")
    monkeypatch.setattr(cli, "fetch_sub_for", lambda *a: pytest.fail("--embedded skips fetch"))
    assert cli.do_stream("id", cli.Options(embedded=True)) == 0
    out = capsys.readouterr()
    assert "using embedded subtitle/audio tracks from the release" in out.out
    assert "streaming Show - 05.mkv" in out.out
    assert "--subtitles" not in commands[0]


def test_do_stream_no_video_entry_and_webtorrent_missing(monkeypatch, tmp_path):
    with_token(monkeypatch)
    cache = tmp_path / "cache"
    monkeypatch.setattr(cli, "cache_dir", lambda: cache)
    monkeypatch.setattr(cli, "resolve_torrent", lambda ident: "R")
    monkeypatch.setattr(cli, "torrent_info", lambda ident: info_for(("a.txt", 5)))
    monkeypatch.setattr(cli, "review_torrent", lambda data: pytest.fail("must fail before review"))
    with pytest.raises(AnimeJPError, match=r"^no video file found inside torrent$"):
        cli.do_stream("id", cli.Options())


def test_do_stream_fallback_exe_and_oserror(monkeypatch, tmp_path):
    with_token(monkeypatch)
    monkeypatch.setattr(cli, "cache_dir", lambda: tmp_path / "cache")
    monkeypatch.setattr(cli, "resolve_torrent", lambda ident: "R")
    monkeypatch.setattr(cli, "torrent_info", lambda ident: info_for(("Show.mkv", 1)))
    monkeypatch.setattr(cli, "review_torrent", lambda data: None)
    monkeypatch.setattr(cli, "fetch_sub_for", lambda *a: None)
    monkeypatch.setattr(cli.shutil, "which", lambda name: None)
    seen = []
    monkeypatch.setattr(cli.subprocess, "run", lambda cmd, *a, **k: seen.append(cmd) or SimpleNamespace(returncode=0))
    cli.do_stream("id", cli.Options())
    assert seen[0][0] == "webtorrent"

    def boom(*a, **k):
        raise OSError("nope")

    monkeypatch.setattr(cli.subprocess, "run", boom)
    with pytest.raises(AnimeJPError, match=r"^could not run webtorrent$"):
        cli.do_stream("id", cli.Options())


# --- download ---------------------------------------------------------------


def download_setup(monkeypatch, tmp_path, webtorrent_rc=0, create_file=True, embedded=False):
    with_token(monkeypatch)
    videos = tmp_path / "videos"
    monkeypatch.setattr(cli, "videos_dir", lambda: videos)
    monkeypatch.setattr(cli, "resolve_torrent", lambda ident: "RESOLVED:" + ident)
    name = "Show - 05.mkv"
    info = info_for((f"folder/{name}", 10_000), ("folder/readme.txt", 2))
    monkeypatch.setattr(cli, "torrent_info", lambda ident: info)
    reviews = []
    monkeypatch.setattr(cli, "review_torrent", lambda data: reviews.append(data))
    monkeypatch.setattr(cli.shutil, "which", lambda n: "/usr/bin/webtorrent" if n == "webtorrent" else None)
    commands = []

    def fake_run(cmd, *a, **k):
        commands.append(cmd)
        if cmd[1] == "download" and webtorrent_rc == 0 and create_file:
            out = videos / "folder" / name
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(b"downloaded")
        return SimpleNamespace(returncode=webtorrent_rc)

    monkeypatch.setattr(cli.subprocess, "run", fake_run)
    played = []
    monkeypatch.setattr(cli, "mpv_play", lambda media, sub=None, delay=None: played.append((media, sub, delay)) or 0)
    fetched = []

    def fake_fetch(media, dest, episode=None, anilist=None, pick=False):
        fetched.append((media, dest, episode, anilist, pick))
        return Path(dest) / "Show - 05.ja.ass"

    monkeypatch.setattr(cli, "fetch_sub_for", fake_fetch)
    monkeypatch.setattr(cli, "subtitle_path_for", lambda path: None)
    monkeypatch.setattr(cli, "has_embedded_jp", lambda path: embedded)
    return SimpleNamespace(
        videos=videos, name=name, commands=commands, played=played, fetched=fetched, reviews=reviews
    )


def test_do_download_requires_token(monkeypatch):
    no_token(monkeypatch)
    with pytest.raises(AnimeJPError, match=r"^set JIMAKU_API_TOKEN"):
        cli.do_download("magnet:x", cli.Options())


def test_do_download_success_flow(monkeypatch, tmp_path, capsys):
    s = download_setup(monkeypatch, tmp_path)
    assert cli.do_download("magnet:?x", cli.Options(delay="0.3")) == 0
    out = tmp_path / "videos" / "folder" / s.name
    assert s.commands == [[
        "/usr/bin/webtorrent", "download", "RESOLVED:magnet:?x",
        "--out", str(s.videos), "-s", "0",
    ]]
    assert len(s.reviews) == 1
    assert s.fetched == [(out, out.parent, None, None, False)]
    assert s.played == [(out, tmp_path / "videos" / "folder" / "Show - 05.ja.ass", "0.3")]
    assert f"downloading {s.name} -> {s.videos}" in capsys.readouterr().out


def test_do_download_webtorrent_failure_and_missing_file(monkeypatch, tmp_path):
    s = download_setup(monkeypatch, tmp_path, webtorrent_rc=3)
    assert cli.do_download("id", cli.Options()) == 3
    assert s.fetched == [] and s.played == []

    s = download_setup(monkeypatch, tmp_path / "b", create_file=False)
    with pytest.raises(AnimeJPError, match=r"^download finished but file not found$"):
        cli.do_download("id", cli.Options())
    assert s.played == []


def test_do_download_embedded_option_and_auto_detection(monkeypatch, tmp_path, capsys):
    s = download_setup(monkeypatch, tmp_path / "a")
    monkeypatch.setattr(cli, "has_embedded_jp", lambda path: pytest.fail("--embedded skips detection"))
    assert cli.do_download("id", cli.Options(embedded=True, delay="0.2")) == 0
    out = tmp_path / "a" / "videos" / "folder" / s.name
    assert "using embedded subtitle track (--slang=jpn)" in capsys.readouterr().out
    assert s.fetched == []
    assert s.played == [(out, None, "0.2")]

    s = download_setup(monkeypatch, tmp_path / "b", embedded=True)
    assert cli.do_download("id", cli.Options()) == 0
    assert "using embedded subtitle track (--slang=jpn)" in capsys.readouterr().out
    assert s.fetched == []
    assert s.played[0][1] is None


def test_do_download_reuses_existing_sub_and_syncs(monkeypatch, tmp_path):
    s = download_setup(monkeypatch, tmp_path)
    out = tmp_path / "videos" / "folder" / s.name
    existing = out.with_name("Show - 05.ja.srt")
    monkeypatch.setattr(cli, "subtitle_path_for", lambda path: existing)
    monkeypatch.setattr(cli, "fetch_sub_for", lambda *a: pytest.fail("existing sub reused"))
    synced = []
    monkeypatch.setattr(cli, "sync_sub", lambda v, sub: synced.append((v, sub)) or sub.with_name("synced.srt"))
    assert cli.do_download("id", cli.Options(sync=True)) == 0
    assert s.fetched == []
    assert synced == [(out, existing)]
    assert s.played == [(out, existing.with_name("synced.srt"), None)]


def test_do_download_fetch_failure_warns(monkeypatch, tmp_path, capsys):
    s = download_setup(monkeypatch, tmp_path)
    monkeypatch.setattr(cli, "fetch_sub_for", lambda *a: None)
    assert cli.do_download("id", cli.Options()) == 0
    err = capsys.readouterr().err
    assert "warning: no JP subtitle found; playing without external subs" in err
    out = tmp_path / "videos" / "folder" / s.name
    assert s.played == [(out, None, None)]


def test_do_download_passes_options_to_fetch(monkeypatch, tmp_path):
    s = download_setup(monkeypatch, tmp_path)
    synced = []
    monkeypatch.setattr(cli, "sync_sub", lambda v, sub: synced.append((v, sub)) or sub)
    opts = cli.Options(episode="12", anilist="5", pick=True, sync=True)
    assert cli.do_download("id", opts) == 0
    out = tmp_path / "videos" / "folder" / s.name
    assert s.fetched[0][2:] == ("12", "5", True)
    assert synced == [(out, tmp_path / "videos" / "folder" / "Show - 05.ja.ass")]


def test_do_download_fallback_webtorrent_name_and_oserror(monkeypatch, tmp_path):
    s = download_setup(monkeypatch, tmp_path)
    monkeypatch.setattr(cli.shutil, "which", lambda n: None)
    assert cli.do_download("id", cli.Options()) == 0
    assert s.commands[0][0] == "webtorrent"

    def boom(cmd, *a, **k):
        raise OSError("nope")

    monkeypatch.setattr(cli.subprocess, "run", boom)
    with pytest.raises(AnimeJPError, match=r"^could not run webtorrent$"):
        cli.do_download("id", cli.Options())


# --- command wrappers -------------------------------------------------------


def test_command_wrappers_require_positional(monkeypatch, capsys):
    monkeypatch.setattr(cli, "missing_tools", lambda: [])
    for command, message in [
        ("play", "anime-jp: file or directory required"),
        ("fetch", "anime-jp: file or directory required"),
        ("stream", "anime-jp: torrent, magnet or URL required"),
        ("download", "anime-jp: torrent, magnet or URL required"),
    ]:
        rc, out, err = run_main(monkeypatch, [command])
        assert rc == 1
        assert err.strip() == message


def test_command_wrappers_forward_options_and_target(monkeypatch, tmp_path):
    monkeypatch.setattr(cli, "missing_tools", lambda: [])
    calls = []
    monkeypatch.setattr(cli, "do_play_local", lambda target, opts: calls.append(("play", target, opts)) or 0)
    monkeypatch.setattr(cli, "fetch_subs", lambda target, opts: calls.append(("fetch", target, opts)) or 0)
    monkeypatch.setattr(cli, "do_stream", lambda ident, opts: calls.append(("stream", ident, opts)) or 0)
    monkeypatch.setattr(cli, "do_download", lambda ident, opts: calls.append(("download", ident, opts)) or 0)

    assert cli.cmd_play(["--episode", "12", "--sync", "show.mkv"]) == 0
    assert cli.cmd_fetch(["-p", "show.mkv"]) == 0
    assert cli.cmd_stream(["-t", "-0.5", "magnet:?x", "--embedded"]) == 0
    assert cli.cmd_download(["--anilist=9", "hash"]) == 0
    assert calls == [
        ("play", "show.mkv", cli.Options(episode="12", sync=True)),
        ("fetch", "show.mkv", cli.Options(pick=True)),
        ("stream", "magnet:?x", cli.Options(delay="-0.5", embedded=True)),
        ("download", "hash", cli.Options(anilist="9")),
    ]


# --- hidden helpers and full main paths -------------------------------------


def test_main_hidden_helpers_work_without_dependencies_or_token(monkeypatch, capsys):
    monkeypatch.delenv("JIMAKU_API_TOKEN", raising=False)
    monkeypatch.setattr(cli, "missing_tools", lambda: pytest.fail("hidden helpers skip dependency check"))
    from anime_jp import clipboard

    monkeypatch.setattr(clipboard, "copy_to_clipboard", lambda text: text == "https://ok")
    rc, out, err = run_main(monkeypatch, ["_preview", "4", "[T]\t1\t2 B\tTitle\tURL\t1"])
    assert rc == 0 and err == ""
    assert out == "[T]  1  2 B  Title\n"
    assert run_main(monkeypatch, ["_clip", "https://ok"])[0] == 0
    assert run_main(monkeypatch, ["_clip", "https://fail"])[0] == 1


def test_main_search_url_end_to_end_with_stubbed_fzf(monkeypatch, capsys):
    monkeypatch.setattr(cli, "missing_tools", lambda: [])
    monkeypatch.setattr(
        cli, "search",
        lambda query: [release(title="Sousou no Frieren - 01", link="https://nyaa.si/dl/9.torrent")],
    )
    monkeypatch.setattr(
        ui, "fzf_select",
        lambda rows, args: rows[0],
    )
    rc, out, err = run_main(monkeypatch, ["search", "--url", "frieren"])
    assert rc == 0
    assert out == "https://nyaa.si/dl/9.torrent\n"


def test_main_stream_end_to_end_wraps_provider_error(monkeypatch, capsys):
    monkeypatch.setattr(cli, "missing_tools", lambda: [])
    with_token(monkeypatch)
    monkeypatch.setattr(cli, "resolve_torrent", lambda ident: (_ for _ in ()).throw(AnimeJPError("could not fetch torrent file")))
    rc, out, err = run_main(monkeypatch, ["stream", "https://nyaa.si/download/1.torrent"])
    assert rc == 1
    assert err.strip() == "anime-jp: could not fetch torrent file"
