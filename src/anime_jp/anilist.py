"""AniList season browser: calendar-quarter weeks, airing schedule, grouped show rows."""
from __future__ import annotations

import json
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from http.client import HTTPException
from typing import Iterable
from urllib.request import Request, urlopen

from .config import AnimeJPError

ANILIST_URL = "https://graphql.anilist.co"
TIMEOUT = 25
MAX_PAGES = 50
WEEK = 7 * 86400

SCHEDULE_QUERY = """query($f:Int,$t:Int,$p:Int){Page(page:$p,perPage:50){
 pageInfo{hasNextPage}
 airingSchedules(airingAt_greater:$f,airingAt_lesser:$t,sort:TIME){
  airingAt episode media{id type isAdult synonyms title{romaji english}}}}}"""


def season_start(today: date | None = None) -> date:
    """First day of the calendar-quarter season containing `today` (Jan/Apr/Jul/Oct 1)."""
    today = today or date.today()
    month = ((today.month - 1) // 3) * 3 + 1
    return date(today.year, month, 1)


def season_weeks(today: date | None = None, back: int = 0) -> list[tuple[int, str]]:
    """Monday-based weeks of the current season as (start epoch, label), newest first.

    `back` > 0 keeps only the last N weeks. Labels: This week, Last week, Week of 26 Oct.
    """
    today = today or date.today()
    start = season_start(today)
    this_monday = today - timedelta(days=today.weekday())
    monday = start - timedelta(days=start.weekday())
    weeks: list[date] = []
    while monday <= this_monday:
        weeks.append(monday)
        monday += timedelta(days=7)
    if back > 0:
        weeks = weeks[-back:]
    result: list[tuple[int, str]] = []
    for week in reversed(weeks):
        delta = (this_monday - week).days // 7
        if delta == 0:
            label = "This week"
        elif delta == 1:
            label = "Last week"
        else:
            label = "Week of " + week.strftime("%d %b")
        epoch = int(datetime.combine(week, datetime.min.time()).timestamp())
        result.append((epoch, label))
    return result


def week_window(week_start: int, now: float | None = None) -> tuple[int, int]:
    """[week start, min(week end, now)]: the current week only shows already-aired episodes."""
    start = int(week_start)
    end = min(start + WEEK, int(time.time() if now is None else now))
    return start, end


def fetch_schedule(start: int, end: int, timeout: float = TIMEOUT) -> list[dict]:
    """Fetch every airingSchedules entry in [start, end), following AniList pagination."""
    entries: list[dict] = []
    page = 1
    while True:
        body = json.dumps(
            {"query": SCHEDULE_QUERY, "variables": {"f": start, "t": end, "p": page}}
        ).encode("utf-8")
        request = Request(
            ANILIST_URL,
            data=body,
            headers={
                "Content-Type": "application/json",
                "Accept": "application/json",
                "User-Agent": "anime-jp/1.0",
            },
        )
        try:
            with urlopen(request, timeout=timeout) as response:
                data = json.load(response)["data"]["Page"]
            schedules = data["airingSchedules"]
            has_next = bool(data["pageInfo"]["hasNextPage"])
        except (OSError, HTTPException, ValueError, KeyError, TypeError) as exc:
            raise AnimeJPError("could not load the schedule") from exc
        if isinstance(schedules, list):
            entries.extend(schedules)
        if not has_next or not schedules or page >= MAX_PAGES:
            break
        page += 1
    return entries


@dataclass
class AiringShow:
    """One show's airings within a single week (multiple episodes collapsed into a range)."""

    media_id: int
    first: int
    episodes: list[int]
    romaji: str
    english: str
    synonyms: list[str]

    @property
    def title(self) -> str:
        return self.romaji or self.english or "?"

    @property
    def episode_label(self) -> str:
        if len(self.episodes) == 1:
            return f"ep {self.episodes[0]}"
        return f"ep {self.episodes[0]}-{self.episodes[-1]}"

    @property
    def time_label(self) -> str:
        return time.strftime("%a %H:%M", time.localtime(self.first))

    def row(self) -> str:
        """Picker row: time, ep label, title, romaji, english, synonyms joined with '|'."""
        return "\t".join(
            [
                self.time_label,
                self.episode_label,
                self.title,
                self.romaji,
                self.english,
                "|".join(self.synonyms),
            ]
        )


def group_schedule(entries: Iterable[dict]) -> list[AiringShow]:
    """Keep TV anime with aired episode numbers and collapse each show's week into one row."""
    grouped: dict[int, list[tuple[int, int, dict]]] = {}
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        media = entry.get("media") or {}
        if media.get("type") != "ANIME" or media.get("isAdult"):
            continue
        episode = entry.get("episode")
        airing_at = entry.get("airingAt")
        media_id = media.get("id")
        if episode is None or airing_at is None or media_id is None:
            continue
        grouped.setdefault(media_id, []).append((int(airing_at), int(episode), media))

    shows: list[AiringShow] = []
    for media_id, slots in grouped.items():
        first, _, media = min(slots, key=lambda slot: (slot[0], slot[1]))
        episodes = sorted({episode for _, episode, _ in slots})
        titles = media.get("title") or {}
        synonyms = [
            " ".join(str(synonym or "").split())
            for synonym in (media.get("synonyms") or [])[:4]
        ]
        shows.append(
            AiringShow(
                media_id=media_id,
                first=first,
                episodes=episodes,
                romaji=titles.get("romaji") or "",
                english=titles.get("english") or "",
                synonyms=synonyms,
            )
        )
    shows.sort(key=lambda show: (show.first, show.row()))
    return shows


def week_schedule(week_start: int, now: float | None = None) -> list[str]:
    """Show-picker rows for one week's airing schedule."""
    start, end = week_window(week_start, now)
    return [show.row() for show in group_schedule(fetch_schedule(start, end))]
