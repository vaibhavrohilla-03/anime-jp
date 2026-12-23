"""Season-browser title cleaning, season suffix stripping and release filtering."""
from __future__ import annotations

from anime_jp import nyaa
from anime_jp.config import AnimeJPError
from anime_jp.nyaa import Release


def release(epoch: int, title: str = "Show - 01.mkv") -> Release:
    return Release(title, "https://nyaa.si/download/1.torrent", "1 MiB", "5", False, False, epoch)


def test_clean_title_strips_punctuation_and_collapses_spaces():
    assert nyaa.clean_title('Frieren: Beyond Journey\'s End (2023)!?') == (
        "Frieren Beyond Journey's End 2023"
    )
    assert nyaa.clean_title("  [Group]  Show;  Part, 2.  ") == "Group Show Part 2"
    assert nyaa.clean_title('a!b?c:d;e,f.g"h(i)j[k]l*m') == "abcdefghijklm"
    assert nyaa.clean_title("!!!") == ""
    assert nyaa.clean_title("") == ""


def test_title_candidates_order_and_season_suffix_variants():
    assert nyaa.title_candidates(["Sousou no Frieren 2nd Season"]) == [
        "Sousou no Frieren 2nd Season",
        "Sousou no Frieren",
    ]
    cases = {
        "Show Season 2": "Show",
        "Show season 12": "Show",
        "Show 2nd Season": "Show",
        "Show 3rd Season": "Show",
        "Show Season": "Show",
        "Show Cour 2": "Show",
        "Show Part 3": "Show",
        "Show the Season 2": "Show",
        "Show S2": "Show",
        "Show s12": "Show",
    }
    for name, base in cases.items():
        assert nyaa.title_candidates([name]) == [name, base], name


def test_title_candidates_does_not_strip_unrelated_titles():
    assert nyaa.title_candidates(["Season of Love"]) == ["Season of Love"]
    assert nyaa.title_candidates(["Show Season 2 Movie"]) == ["Show Season 2 Movie"]
    assert nyaa.title_candidates(["Show 2"]) == ["Show 2"]


def test_title_candidates_dedupe_and_truthy_order():
    assert nyaa.title_candidates(
        ["", "Show Season 2", "Show", "Show 2nd Season", "!!!", None]
    ) == ["Show Season 2", "Show", "Show 2nd Season"]
    assert nyaa.title_candidates(["Show Season 2", "Show", "Show 2nd Season"]) == [
        "Show Season 2",
        "Show",
        "Show 2nd Season",
    ]
    assert nyaa.title_candidates(["Romaji", "English", "Synonym"]) == [
        "Romaji",
        "English",
        "Synonym",
    ]


def test_listing_for_filters_by_since_and_tries_candidates_in_order(monkeypatch):
    queries: list[str] = []

    def fake_search(query, cat=None, filt=None):
        queries.append(query)
        if query == "Show Season 2":
            return [release(500)]
        if query == "Show":
            return [release(1500), release(500, "old")]
        raise AssertionError("unexpected query " + query)

    monkeypatch.setattr(nyaa, "search", fake_search)
    hits = nyaa.listing_for(1000, ["Show Season 2"])
    assert queries == ["Show Season 2", "Show"]
    assert hits is not None and [r.epoch for r in hits] == [1500]


def test_listing_for_stops_at_first_candidate_with_recent_results(monkeypatch):
    queries: list[str] = []

    def fake_search(query, cat=None, filt=None):
        queries.append(query)
        return [release(2000, query)]

    monkeypatch.setattr(nyaa, "search", fake_search)
    hits = nyaa.listing_for(1000, ["First", "Second"])
    assert queries == ["First"]
    assert hits is not None and hits[0].title == "First"


def test_listing_for_none_when_only_old_or_failed(monkeypatch):
    queries: list[str] = []

    def fake_search(query, cat=None, filt=None):
        queries.append(query)
        if query == "Show Season 2":
            raise AnimeJPError("Nyaa request failed (blocked?)")
        return [release(999)]

    monkeypatch.setattr(nyaa, "search", fake_search)
    assert nyaa.listing_for(1000, ["Show Season 2"]) is None
    assert queries == ["Show Season 2", "Show"]
    assert nyaa.listing_for(1000, [""]) is None
    assert queries == ["Show Season 2", "Show"]
