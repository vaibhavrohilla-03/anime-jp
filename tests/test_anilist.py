"""AniList season calendar: week labels, windows, pagination, grouping and row layout."""
from __future__ import annotations

import json
import time
from dataclasses import dataclass
from datetime import date, datetime
from urllib.error import URLError

import pytest

from anime_jp import anilist
from anime_jp.config import AnimeJPError


def week_epoch(d: date) -> int:
    return int(datetime(d.year, d.month, d.day).timestamp())


@dataclass
class FakeSchedule:
    items: list[dict]
    has_next: bool = False

    def to_dict(self) -> dict:
        return {
            "data": {
                "Page": {
                    "pageInfo": {"hasNextPage": self.has_next},
                    "airingSchedules": self.items,
                }
            }
        }


class FakeResponse:
    def __init__(self, payload: dict | bytes):
        if isinstance(payload, dict):
            payload = json.dumps(payload).encode("utf-8")
        self.data = payload

    def read(self) -> bytes:
        return self.data

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def airing(media_id: int, at: int, episode, media: dict | None = None) -> dict:
    """A GraphQL airingSchedules entry; `media` is merged into a default anime media."""
    base = {"type": "ANIME", "isAdult": False, "title": {"romaji": f"Show {media_id}"}}
    if media:
        base.update(media)
    return {"airingAt": at, "episode": episode, "media": {"id": media_id, **base}}


# --- season weeks -----------------------------------------------------------


def test_season_start_is_calendar_quarter():
    assert anilist.season_start(date(2026, 1, 1)) == date(2026, 1, 1)
    assert anilist.season_start(date(2026, 3, 31)) == date(2026, 1, 1)
    assert anilist.season_start(date(2026, 4, 1)) == date(2026, 4, 1)
    assert anilist.season_start(date(2026, 6, 30)) == date(2026, 4, 1)
    assert anilist.season_start(date(2026, 7, 1)) == date(2026, 7, 1)
    assert anilist.season_start(date(2026, 12, 31)) == date(2026, 10, 1)


def test_weeks_cover_season_to_this_monday_newest_first():
    # Thu 15 Jan 2026: season started Thu 1 Jan; its week's Monday is 29 Dec 2025.
    weeks = anilist.season_weeks(date(2026, 1, 15))
    assert weeks == [
        (week_epoch(date(2026, 1, 12)), "This week"),
        (week_epoch(date(2026, 1, 5)), "Last week"),
        (week_epoch(date(2025, 12, 29)), "Week of 29 Dec"),
    ]


def test_week_labels_across_quarter_boundaries():
    # Sunday 4 Jan 2026: this week's Monday is 29 Dec, the same Monday as the season start week.
    weeks = anilist.season_weeks(date(2026, 1, 4))
    assert weeks == [(week_epoch(date(2025, 12, 29)), "This week")]

    # Wed 1 Apr 2026: season start Wed 1 Apr, Monday 30 Mar; this week is still 30 Mar.
    weeks = anilist.season_weeks(date(2026, 4, 1))
    assert weeks == [(week_epoch(date(2026, 3, 30)), "This week")]

    # Wed 15 Jul 2026: season started 1 Jul (Wed) => Monday 29 Jun; this Monday 13 Jul.
    weeks = anilist.season_weeks(date(2026, 7, 15))
    assert weeks == [
        (week_epoch(date(2026, 7, 13)), "This week"),
        (week_epoch(date(2026, 7, 6)), "Last week"),
        (week_epoch(date(2026, 6, 29)), "Week of 29 Jun"),
    ]


def test_season_weeks_back_slices_recent_weeks():
    today = date(2026, 7, 15)
    full = anilist.season_weeks(today)
    assert anilist.season_weeks(today, back=1) == full[:1]
    assert anilist.season_weeks(today, back=2) == full[:2]
    assert anilist.season_weeks(today, back=3) == full
    assert anilist.season_weeks(today, back=99) == full
    assert anilist.season_weeks(today, back=0) == full
    assert [label for _, label in full] == ["This week", "Last week", "Week of 29 Jun"]


def test_week_window_clamps_to_now_and_week_end():
    start = 1_000_000
    assert anilist.week_window(start, start + 3 * 86400) == (start, start + 3 * 86400)
    assert anilist.week_window(start, start + 7 * 86400) == (start, start + 7 * 86400)
    assert anilist.week_window(start, start + 30 * 86400) == (start, start + 7 * 86400)
    assert anilist.week_window(start, start) == (start, start)


# --- GraphQL fetch ----------------------------------------------------------


def test_fetch_schedule_paginates_and_sends_expected_request(monkeypatch):
    requests = []

    def fake_urlopen(request, timeout=None):
        body = json.loads(request.data.decode("utf-8"))
        requests.append((body, request, timeout))
        page = body["variables"]["p"]
        if page == 1:
            return FakeResponse(FakeSchedule([airing(1, 1100, 1)], has_next=True).to_dict())
        return FakeResponse(FakeSchedule([airing(2, 1200, 1)], has_next=False).to_dict())

    monkeypatch.setattr(anilist, "urlopen", fake_urlopen)
    entries = anilist.fetch_schedule(1000, 2000)
    assert [entry["media"]["id"] for entry in entries] == [1, 2]
    assert [req[0]["variables"] for req in requests] == [
        {"f": 1000, "t": 2000, "p": 1},
        {"f": 1000, "t": 2000, "p": 2},
    ]
    first_body, first_request, timeout = requests[0]
    assert first_request.full_url == "https://graphql.anilist.co"
    assert "airingSchedules(airingAt_greater:$f,airingAt_lesser:$t,sort:TIME)" in (
        first_body["query"]
    )
    assert first_body["query"].startswith("query($f:Int,$t:Int,$p:Int)")
    assert first_request.get_header("Content-type") == "application/json"
    assert first_request.get_header("Accept") == "application/json"
    assert first_request.get_header("User-agent") == "anime-jp/1.0"
    assert timeout == 25


def test_fetch_schedule_missing_page_info_is_an_error(monkeypatch):
    payload = {"data": {"Page": {"airingSchedules": [airing(1, 10, 1)]}}}

    def fake_urlopen(request, timeout=None):
        return FakeResponse(payload)

    monkeypatch.setattr(anilist, "urlopen", fake_urlopen)
    with pytest.raises(AnimeJPError, match="^could not load the schedule$"):
        anilist.fetch_schedule(0, 10)


def test_fetch_schedule_network_and_payload_errors(monkeypatch):
    def network_error(request, timeout=None):
        raise URLError("offline")

    monkeypatch.setattr(anilist, "urlopen", network_error)
    with pytest.raises(AnimeJPError, match="^could not load the schedule$"):
        anilist.fetch_schedule(0, 10)

    monkeypatch.setattr(
        anilist, "urlopen", lambda request, timeout=None: FakeResponse(b"<html>")
    )
    with pytest.raises(AnimeJPError, match="^could not load the schedule$"):
        anilist.fetch_schedule(0, 10)

    monkeypatch.setattr(
        anilist,
        "urlopen",
        lambda request, timeout=None: FakeResponse({"errors": [{"message": "x"}]}),
    )
    with pytest.raises(AnimeJPError, match="^could not load the schedule$"):
        anilist.fetch_schedule(0, 10)


def test_fetch_schedule_stops_on_empty_page(monkeypatch):
    calls = []

    def fake_urlopen(request, timeout=None):
        calls.append(1)
        return FakeResponse(FakeSchedule([], has_next=True).to_dict())

    monkeypatch.setattr(anilist, "urlopen", fake_urlopen)
    assert anilist.fetch_schedule(0, 10) == []
    assert len(calls) == 1


# --- grouping and rows ------------------------------------------------------


def test_group_schedule_filters_and_collapses_multi_episode_weeks():
    entries = [
        airing(
            10,
            500,
            3,
            {"title": {"romaji": "Ten", "english": "Ten EN"}, "synonyms": ["T1"]},
        ),
        airing(10, 600, 4),
        airing(20, 300, 1, {"type": "MANGA"}),  # not ANIME
        airing(30, 200, 1, {"isAdult": True}),  # adult
        airing(40, 250, None),  # unknown episode
        airing(
            50,
            100,
            1,
            {
                "title": {"romaji": None, "english": "English Only"},
                "synonyms": ["  A   B ", "C"],
            },
        ),
        airing(60, 200, 1, {"title": {"romaji": None, "english": None}, "synonyms": []}),
    ]
    shows = anilist.group_schedule(entries)
    assert [show.media_id for show in shows] == [50, 60, 10]

    ten = shows[2]
    assert ten.episodes == [3, 4]
    assert ten.first == 500
    assert ten.title == "Ten"
    assert ten.episode_label == "ep 3-4"
    assert ten.romaji == "Ten" and ten.english == "Ten EN"
    assert ten.synonyms == ["T1"]

    english_only = shows[0]
    assert english_only.episodes == [1]
    assert english_only.episode_label == "ep 1"
    assert english_only.title == "English Only"
    assert english_only.synonyms == ["A B", "C"]

    nameless = shows[1]
    assert nameless.episode_label == "ep 1"
    assert nameless.title == "?"
    assert nameless.synonyms == []


def test_group_schedule_keeps_at_most_four_normalized_synonyms():
    entries = [
        airing(
            1,
            10,
            1,
            {
                "title": {"romaji": "R", "english": None},
                "synonyms": ["  one  two ", "three", "", "four", "five", "six"],
            },
        )
    ]
    show = anilist.group_schedule(entries)[0]
    assert show.synonyms == ["one two", "three", "", "four"]
    assert show.title == "R"


def test_group_schedule_requires_anime_type_key_and_handles_tie_breaks():
    entries = [
        airing(1, 100, 1, {"type": None}),
        {"airingAt": 50, "episode": 1, "media": None},
        airing(2, 100, 2),
        airing(3, 100, 1),
    ]
    shows = anilist.group_schedule(entries)
    assert [show.media_id for show in shows] == [3, 2]
    assert shows[0].row() < shows[1].row()


def test_show_row_layout_and_local_time_label():
    first = 1_700_000_000
    show = anilist.group_schedule(
        [
            airing(
                1,
                first,
                5,
                {
                    "title": {"romaji": "Romaji Title", "english": "English Title"},
                    "synonyms": ["Syn One", "Syn Two"],
                },
            ),
            airing(1, first + 3600, 6),
        ]
    )[0]
    fields = show.row().split("\t")
    assert len(fields) == 6
    assert fields[0] == time.strftime("%a %H:%M", time.localtime(first))
    assert fields[1] == "ep 5-6"
    assert fields[2] == "Romaji Title"
    assert fields[3] == "Romaji Title"
    assert fields[4] == "English Title"
    assert fields[5] == "Syn One|Syn Two"
    assert show.time_label == fields[0]


def test_week_schedule_clamps_end_to_now_and_maps_rows(monkeypatch):
    captured = []

    def fake_fetch(start, end):
        captured.append((start, end))
        return [airing(1, start + 10, 1, {"title": {"romaji": "A"}})]

    monkeypatch.setattr(anilist, "fetch_schedule", fake_fetch)
    now = 1_000_000 + 86_400
    rows = anilist.week_schedule(1_000_000, now=now)
    assert captured == [(1_000_000, now)]
    assert len(rows) == 1 and rows[0].split("\t")[2] == "A"

    rows = anilist.week_schedule(1_000_000, now=5_000_000)
    assert captured[-1] == (1_000_000, 1_000_000 + 7 * 86_400)

    monkeypatch.setattr(anilist, "fetch_schedule", lambda start, end: [])
    assert anilist.week_schedule(1_000_000, now=5_000_000) == []
