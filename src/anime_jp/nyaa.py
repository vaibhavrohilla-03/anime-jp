"""Nyaa RSS search: fetch, parse, format picker rows, and title matching for the season browser."""
from __future__ import annotations

import calendar
import email.utils
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from http.client import HTTPException
from typing import Iterable
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from .config import USER_AGENT, AnimeJPError, nyaa_category, nyaa_filter

RSS_ENDPOINT = "https://nyaa.si/"
NYAA_NS = "https://nyaa.si/xmlns/nyaa"
NS = {"nyaa": NYAA_NS}
TIMEOUT = 25
SEASON_LOOKBACK = 604800  # releases up to a week before the airing week still count

GREEN = "\033[32m"
YELLOW = "\033[33m"
DIM = "\033[90m"
RESET = "\033[0m"


@dataclass(frozen=True)
class Release:
    """One Nyaa RSS item."""

    title: str
    link: str
    size: str
    seeders: str
    trusted: bool
    remake: bool
    epoch: int

    def flag(self) -> str:
        """Coloured marker: trusted green [T], remake yellow [R], otherwise dim [ ]."""
        if self.trusted:
            return f"{GREEN}[T]{RESET}"
        if self.remake:
            return f"{YELLOW}[R]{RESET}"
        return f"{DIM}[ ]{RESET}"

    def row(self) -> str:
        """Picker row: flag, seeders(5), size(9), title, torrent URL, epoch."""
        return "\t".join(
            [
                self.flag(),
                f"{self.seeders:>5}",
                f"{self.size:>9}",
                self.title,
                self.link,
                str(self.epoch),
            ]
        )


def rss_url(query: str, cat: str | None = None, filt: str | None = None) -> str:
    """Nyaa RSS URL for a query, defaulting category/filter to NYAA_CAT / NYAA_FILTER."""
    params = urlencode(
        {
            "page": "rss",
            "q": query,
            "c": nyaa_category() if cat is None else cat,
            "f": nyaa_filter() if filt is None else filt,
        }
    )
    return f"{RSS_ENDPOINT}?{params}"


def fetch_rss(url: str, timeout: float = TIMEOUT) -> bytes:
    """GET a Nyaa RSS feed; raises AnimeJPError('Nyaa request failed (blocked?)')."""
    request = Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urlopen(request, timeout=timeout) as response:
            return response.read()
    except (OSError, HTTPException, ValueError) as exc:
        raise AnimeJPError("Nyaa request failed (blocked?)") from exc


def _parse_epoch(pubdate: str | None) -> int:
    if not pubdate:
        return 0
    try:
        parsed = email.utils.parsedate_to_datetime(pubdate)
    except (TypeError, ValueError, IndexError):
        return 0
    if parsed is None:
        return 0
    if parsed.tzinfo is None:
        return int(calendar.timegm(parsed.timetuple()))
    return int(parsed.timestamp())


def parse_rss(data: bytes | str) -> list[Release]:
    """Parse Nyaa RSS into Releases. Raises xml.etree.ElementTree.ParseError on bad XML."""
    root = ET.fromstring(data)
    releases: list[Release] = []
    for item in root.iter("item"):
        size = (item.findtext("nyaa:size", "", NS) or "").strip()
        seeders = (item.findtext("nyaa:seeders", "", NS) or "").strip()
        releases.append(
            Release(
                title=(item.findtext("title") or "").strip(),
                link=(item.findtext("link") or "").strip(),
                size=size or "?",
                seeders=seeders or "0",
                trusted=(item.findtext("nyaa:trusted", "No", NS) or "No").strip()
                == "Yes",
                remake=(item.findtext("nyaa:remake", "No", NS) or "No").strip()
                == "Yes",
                epoch=_parse_epoch(item.findtext("pubDate")),
            )
        )
    return releases


def search(query: str, cat: str | None = None, filt: str | None = None) -> list[Release]:
    """Search Nyaa RSS. Network errors and unparseable (blocked) responses raise AnimeJPError."""
    raw = fetch_rss(rss_url(query, cat, filt))
    try:
        return parse_rss(raw)
    except ET.ParseError as exc:
        raise AnimeJPError("Nyaa request failed (blocked?)") from exc


_STRIP_PUNCTUATION = str.maketrans("", "", '!?:;,."()[]*')
_SEASON_SUFFIX_RE = re.compile(
    r"\s+(?:the\s+)?(?:\d+(?:st|nd|rd|th)\s+)?(?:season|cour|part)(?:\s+\d+)?$"
    r"|\s+s\d+$",
    re.IGNORECASE,
)


def clean_title(title: str) -> str:
    """Drop punctuation Nyaa search dislikes and collapse whitespace."""
    return " ".join(title.translate(_STRIP_PUNCTUATION).split())


def title_candidates(names: Iterable[str]) -> list[str]:
    """Cleaned search terms for a show, each plus a variant without a trailing season suffix."""
    candidates: list[str] = []
    for name in names:
        if not name:
            continue
        cleaned = clean_title(name)
        if not cleaned:
            continue
        base = _SEASON_SUFFIX_RE.sub("", cleaned).strip()
        for candidate in (cleaned, base):
            if candidate and candidate not in candidates:
                candidates.append(candidate)
    return candidates


def listing_for(since: int, names: Iterable[str]) -> list[Release] | None:
    """Results for the first candidate title that has a release uploaded at/after `since`."""
    for candidate in title_candidates(names):
        try:
            recent = [release for release in search(candidate) if release.epoch >= since]
        except AnimeJPError:
            recent = []
        if recent:
            return recent
    return None
