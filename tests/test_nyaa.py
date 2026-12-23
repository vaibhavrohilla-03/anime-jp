"""Nyaa RSS parsing, row formatting, URL building and fetch errors."""
from __future__ import annotations

import calendar
import xml.etree.ElementTree as ET
from urllib.error import URLError

import pytest

from anime_jp import nyaa
from anime_jp.config import AnimeJPError

RSS = """<?xml version="1.0" encoding="utf-8"?>
<rss xmlns:nyaa="https://nyaa.si/xmlns/nyaa" version="2.0">
<channel>
  <title>Nyaa - test</title>
  <item>
    <title>[SubsPlease] Sousou no Frieren - 01 (1080p) [ABCD].mkv</title>
    <link>https://nyaa.si/download/1000001.torrent</link>
    <pubDate>Fri, 29 Sep 2023 15:30:00 -0000</pubDate>
    <nyaa:seeders>120</nyaa:seeders>
    <nyaa:size>1.4 GiB</nyaa:size>
    <nyaa:trusted>Yes</nyaa:trusted>
    <nyaa:remake>No</nyaa:remake>
  </item>
  <item>
    <title>Remake Show</title>
    <link>https://nyaa.si/download/1000002.torrent</link>
    <pubDate>Sat, 30 Sep 2023 01:00:00 +0900</pubDate>
    <nyaa:seeders>7</nyaa:seeders>
    <nyaa:size>250 MiB</nyaa:size>
    <nyaa:trusted>No</nyaa:trusted>
    <nyaa:remake>Yes</nyaa:remake>
  </item>
  <item>
    <title>Plain Show</title>
    <link>https://nyaa.si/download/1000003.torrent</link>
    <pubDate>not a date</pubDate>
    <nyaa:seeders>0</nyaa:seeders>
    <nyaa:size>100 MiB</nyaa:size>
    <nyaa:trusted>No</nyaa:trusted>
    <nyaa:remake>No</nyaa:remake>
  </item>
  <item>
    <title>Trusted Remake</title>
    <link>https://nyaa.si/download/1000005.torrent</link>
    <nyaa:seeders>1</nyaa:seeders>
    <nyaa:size>1 MiB</nyaa:size>
    <nyaa:trusted>Yes</nyaa:trusted>
    <nyaa:remake>Yes</nyaa:remake>
  </item>
  <item>
    <title>Minimal</title>
    <link>https://nyaa.si/download/1000004.torrent</link>
  </item>
</channel>
</rss>
"""

GREEN_RESET = "\033[32m[T]\033[0m"
YELLOW_RESET = "\033[33m[R]\033[0m"
DIM_RESET = "\033[90m[ ]\033[0m"


class FakeResponse:
    def __init__(self, data: bytes):
        self.data = data

    def read(self) -> bytes:
        return self.data

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def test_parse_rss_fields_and_flags():
    releases = nyaa.parse_rss(RSS)
    assert len(releases) == 5

    first = releases[0]
    assert first.title == "[SubsPlease] Sousou no Frieren - 01 (1080p) [ABCD].mkv"
    assert first.link == "https://nyaa.si/download/1000001.torrent"
    assert first.size == "1.4 GiB"
    assert first.seeders == "120"
    assert first.trusted is True and first.remake is False
    assert first.epoch == calendar.timegm((2023, 9, 29, 15, 30, 0))
    assert first.flag() == GREEN_RESET

    remake = releases[1]
    assert remake.trusted is False and remake.remake is True
    assert remake.flag() == YELLOW_RESET
    # +0900 pubDate is converted to the right instant (16:00 UTC the day before).
    assert remake.epoch == calendar.timegm((2023, 9, 29, 16, 0, 0))

    plain = releases[2]
    assert plain.flag() == DIM_RESET
    assert plain.epoch == 0  # unparseable pubDate -> 0

    both = releases[3]
    assert both.trusted and both.remake
    assert both.flag() == GREEN_RESET  # trusted wins over remake, as in the reference

    minimal = releases[4]
    assert minimal.size == "?"
    assert minimal.seeders == "0"
    assert minimal.trusted is False and minimal.remake is False
    assert minimal.epoch == 0


def test_row_has_six_tab_fields_and_fixed_width_columns():
    for release in nyaa.parse_rss(RSS):
        fields = release.row().split("\t")
        assert len(fields) == 6
        assert len(fields[1]) == 5  # seeders, right aligned
        assert len(fields[2]) == 9  # size, right aligned
        assert fields[4] == release.link
        assert fields[5] == str(release.epoch)
    fields = nyaa.parse_rss(RSS)[0].row().split("\t")
    assert fields[0] == GREEN_RESET
    assert fields[1] == "  120"
    assert fields[2] == "  1.4 GiB"
    assert fields[3] == "[SubsPlease] Sousou no Frieren - 01 (1080p) [ABCD].mkv"
    # long titles are left untouched so only the right side truncates in fzf
    long_release = nyaa.Release("x" * 200, "u", "1 MiB", "1", False, False, 1)
    assert long_release.row().split("\t")[3] == "x" * 200


def test_parse_rss_empty_and_malformed():
    assert nyaa.parse_rss('<rss version="2.0"><channel></channel></rss>') == []
    with pytest.raises(ET.ParseError):
        nyaa.parse_rss("<html>blocked by cloudflare")
    with pytest.raises(ET.ParseError):
        nyaa.parse_rss("")


def test_rss_url_uses_env_defaults_and_overrides(monkeypatch):
    assert (
        nyaa.rss_url("frieren")
        == "https://nyaa.si/?page=rss&q=frieren&c=1_2&f=0"
    )
    assert (
        nyaa.rss_url("Sousou no Frieren 2nd Season")
        == "https://nyaa.si/?page=rss&q=Sousou+no+Frieren+2nd+Season&c=1_2&f=0"
    )
    monkeypatch.setenv("NYAA_CAT", "1_4")
    monkeypatch.setenv("NYAA_FILTER", "2")
    assert nyaa.rss_url("raw show") == "https://nyaa.si/?page=rss&q=raw+show&c=1_4&f=2"
    # explicit arguments win over env
    assert nyaa.rss_url("q", "1_2", "1") == "https://nyaa.si/?page=rss&q=q&c=1_2&f=1"


def test_search_fetches_with_browser_user_agent_and_timeout(monkeypatch):
    calls = {}

    def fake_urlopen(request, timeout=None):
        calls["url"] = request.full_url
        calls["ua"] = request.get_header("User-agent")
        calls["timeout"] = timeout
        return FakeResponse(RSS.encode("utf-8"))

    monkeypatch.setattr(nyaa, "urlopen", fake_urlopen)
    monkeypatch.setenv("NYAA_FILTER", "1")
    releases = nyaa.search("frieren")
    assert len(releases) == 5
    assert calls["url"] == "https://nyaa.si/?page=rss&q=frieren&c=1_2&f=1"
    assert calls["ua"] == "Mozilla/5.0 (X11; Linux x86_64) anime-jp"
    assert calls["timeout"] == 25


def test_search_network_and_malformed_failures(monkeypatch):
    def boom(request, timeout=None):
        raise URLError("blocked")

    monkeypatch.setattr(nyaa, "urlopen", boom)
    with pytest.raises(AnimeJPError, match=r"^Nyaa request failed \(blocked\?\)$"):
        nyaa.search("frieren")

    monkeypatch.setattr(nyaa, "urlopen", lambda request, timeout=None: FakeResponse(b"<html>"))
    with pytest.raises(AnimeJPError, match=r"^Nyaa request failed \(blocked\?\)$"):
        nyaa.search("frieren")
