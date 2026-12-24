import asyncio
from types import SimpleNamespace

import httpx
import pytest

from tasterr import cache
from tasterr.cache import Cache
from tasterr.catalog import anime_match
from tasterr.catalog.anime_match import match_title, search_text
from tasterr.clients.errors import UpstreamUnavailable
from tasterr.clients.tmdb import CatalogNotConfigured, TmdbClient

FILM: dict[str, object] = {
    "media_type": "movie",
    "id": 43,
    "title": "Lantern Season 2",
    "original_language": "ja",
    "genre_ids": [16],
    "release_date": "2025-12-31",
}
PERSON: dict[str, object] = {"media_type": "person", "id": 7}


def _page(*rows: dict[str, object]) -> dict[str, object]:
    return {"page": 1, "total_pages": 1, "total_results": len(rows), "results": list(rows)}


async def _match(client: TmdbClient, japanese: str | None = None) -> int | None:
    return await match_title(
        client,
        media_type="movie",
        title="Lantern Season 2",
        primary="Akari 2",
        japanese=japanese,
        start_year=2025,
    )


async def _lookup(data: object) -> int | None:
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json=data))
    async with httpx.AsyncClient(transport=transport) as http:
        return await _match(TmdbClient(http, "key", Cache()))


async def test_japanese_query_and_full_aliases() -> None:
    queries: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/3/search/multi"
        params = request.url.params
        assert params["language"] == "en-US" and params["page"] == "1"
        assert params["include_adult"] == "false"
        queries.append(params["query"])
        if len(queries) == 1:
            return httpx.Response(200, json={**_page(), "total_pages": 0})
        film = {**FILM, "title": "Another name", "original_title": "灯・\uff12"}
        return httpx.Response(200, json=_page(PERSON, film))

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        assert await _match(TmdbClient(http, "key", Cache()), "灯 2") == 43
    assert queries == ["Lantern Season 2", "灯 2"]
    assert await _lookup(_page({**FILM, "title": "AKARI-2"})) == 43


async def test_tv_uses_first_air_year_and_does_not_repeat_same_query() -> None:
    queries: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        queries.append(request.url.params["query"])
        show: dict[str, object] = {
            "media_type": "tv",
            "id": 55,
            "name": "River",
            "original_language": "ja",
            "genre_ids": [16, 12],
            "first_air_date": "2025-12-30",
        }
        return httpx.Response(200, json=_page(show))

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        for year, expected in [(None, None), (2026, None), (2025, 55)]:
            found = await match_title(
                TmdbClient(http, "key", Cache()),
                media_type="tv",
                title="River",
                primary="River",
                japanese="River",
                start_year=year,
            )
            assert found == expected
    assert queries == ["River", "River"]


@pytest.mark.parametrize(
    "change",
    [
        {"title": "Lantern"},
        {"title": "Lantern Season 20"},
        {"title": None},
        {"media_type": "tv", "name": "Lantern Season 2", "first_air_date": "2025-12-31"},
        {"original_language": "en"},
        {"genre_ids": [12]},
        {"release_date": "2026-01-01"},
        {"release_date": "2025-invalid"},
        {"release_date": None},
    ],
)
async def test_inconclusive_evidence(change: dict[str, object]) -> None:
    assert await _lookup(_page({**FILM, **change})) is None


@pytest.mark.parametrize(
    "data",
    [
        {**_page(FILM), "page": True},
        {**_page(FILM), "page": 1.0},
        {**_page(FILM), "total_pages": True},
        {**_page(FILM), "total_pages": 0},
        {**_page(FILM), "total_results": True},
        {**_page(FILM), "total_results": "1"},
        {**_page(FILM), "total_results": 2},
        {**_page(PERSON, FILM), "total_results": 1},
        _page({**FILM, "id": True}),
        _page({**FILM, "id": 2_147_483_648}),
        _page({**FILM, "id": 0}),
        _page({**FILM, "genre_ids": [16, False]}),
        _page({**FILM, "genre_ids": ["16"]}),
        _page(FILM, {**FILM, "id": 44, "original_language": ""}),
        _page(FILM, {**FILM, "id": 44, "original_language": "   "}),
        _page({**PERSON, "id": False}, FILM),
        _page({"id": 50}, FILM),
    ],
)
async def test_malformed_evidence_fails_before_filtering(data: dict[str, object]) -> None:
    with pytest.raises(UpstreamUnavailable):
        await _lookup(data)


@pytest.mark.parametrize("field", ["page", "total_pages", "total_results", "results"])
async def test_missing_page_field(field: str) -> None:
    data = _page(FILM)
    del data[field]
    with pytest.raises(UpstreamUnavailable):
        await _lookup(data)


@pytest.mark.parametrize("field", ["id", "media_type", "genre_ids", "original_language"])
async def test_missing_title_field(field: str) -> None:
    row = FILM.copy()
    del row[field]
    with pytest.raises(UpstreamUnavailable):
        await _lookup(_page(FILM, row))


async def test_incomplete_and_conflicting_results() -> None:
    assert await _lookup({**_page(FILM), "total_pages": 2, "total_results": 21}) is None
    assert await _lookup(_page(FILM, FILM)) == 43
    assert await _lookup(_page(FILM, {**FILM, "id": 44})) is None
    assert await _lookup(_page(FILM, {**FILM, "id": 44, "original_language": "en"})) == 43
    assert await _lookup(_page(FILM, {**FILM, "id": 44, "title": None})) is None
    assert await _lookup(_page(FILM, {**FILM, "original_language": "en"})) is None


@pytest.mark.parametrize(
    "change,expected",
    [
        ({"genre_ids": []}, None),
        ({"genre_ids": [], "release_date": None}, None),
        ({"genre_ids": [], "title": "Another film"}, 43),
        ({"genre_ids": [], "release_date": "2024-12-31"}, 43),
        ({"genre_ids": [12]}, 43),
    ],
)
async def test_genre_evidence_for_competitors(
    change: dict[str, object], expected: int | None
) -> None:
    rival = {**FILM, "id": 44, **change}
    assert await _lookup(_page(FILM, rival)) == expected
    assert await _lookup(_page(rival, FILM)) == expected


@pytest.mark.parametrize("other_id,expected", [(43, 43), (44, None)])
async def test_merge_across_queries(other_id: int, expected: int | None) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        film = {**FILM, "id": other_id} if request.url.params["query"] == "灯" else FILM
        return httpx.Response(200, json=_page(film))

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        assert await _match(TmdbClient(http, "key", Cache()), "灯") == expected


async def test_expired_empty_alias_must_refresh_even_if_ordinary_search_serves_stale(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    now = 0
    monkeypatch.setattr(cache, "time", SimpleNamespace(monotonic=lambda: now))
    queries: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        query = request.url.params["query"]
        queries.append(query)
        if query != "灯":
            return httpx.Response(200, json=_page(FILM))
        if now >= 300:
            return httpx.Response(200, json={"results": "malformed"})
        return httpx.Response(200, json=_page())

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = TmdbClient(http, "key", Cache())
        ordinary = await client.multi_search("灯", language="en-US")
        assert await _match(client, "灯") == 43
        now = 299
        assert await _match(client, "灯") == 43
        assert queries == ["灯", "Lantern Season 2", "灯"]
        now = 300
        assert await client.multi_search("灯", language="en-US") is ordinary
        with pytest.raises(UpstreamUnavailable):
            await _match(client, "灯")
        assert queries[3:] == ["灯", "Lantern Season 2", "灯"]


async def test_missing_configuration_and_first_query_rejection() -> None:
    queries: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        queries.append(request.url.params["query"])
        return httpx.Response(403)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        with pytest.raises(CatalogNotConfigured):
            await _match(TmdbClient(http, None, Cache()), "灯")
        with pytest.raises(UpstreamUnavailable):
            await _match(TmdbClient(http, "key", Cache()), "灯")
        assert queries == ["Lantern Season 2"]


@pytest.mark.parametrize("scenario", ["hang", "retry", "combined", "cache"])
async def test_one_elapsed_budget(monkeypatch: pytest.MonkeyPatch, scenario: str) -> None:
    assert anime_match.MATCH_SECONDS == 5
    monkeypatch.setattr(anime_match, "MATCH_SECONDS", 0.15)
    queries: list[str] = []
    started = asyncio.Event()
    release = asyncio.Event()

    async def handler(request: httpx.Request) -> httpx.Response:
        queries.append(request.url.params["query"])
        started.set()
        if scenario == "retry":
            return httpx.Response(429, headers={"Retry-After": "300"})
        if scenario == "combined":
            await asyncio.sleep(0.1)
        else:
            await release.wait()
        return httpx.Response(200, json=_page(FILM))

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = TmdbClient(http, "key", Cache())
        owner = None
        if scenario == "cache":
            owner = asyncio.create_task(client.identity_search("Lantern Season 2"))
            await started.wait()
        async with asyncio.timeout(2):
            with pytest.raises(UpstreamUnavailable):
                await _match(client, "灯")
        if owner:
            release.set()
            assert await owner
        expected = ["Lantern Season 2", "灯"] if scenario == "combined" else ["Lantern Season 2"]
        assert queries == expected


@pytest.mark.parametrize(
    "title,expected",
    [
        ("Lantern Season 3 Part 2", "Lantern"),
        ("Lantern 2nd SEASON: Part 2", "Lantern"),
        ("Lantern:Season 3, 4th Part", "Lantern"),
        ("Lantern - Part 1", "Lantern"),
        ("Lantern 2", "Lantern 2"),
        ("Lantern II", "Lantern II"),
        ("Lantern Final Season", "Lantern Final Season"),
        ("Lantern Part 2 Returns", "Lantern Part 2 Returns"),
        ("LanternSeason 3", "LanternSeason 3"),
        ("Season 2 Part 1", "Season 2 Part 1"),
        ("  " + "A" * 105 + " Season 3 ", "A" * 100),
    ],
)
def test_manual_search_only(title: str, expected: str) -> None:
    assert search_text(title, "TV", None) == expected
    assert search_text(title, "ONA", 2) == expected


def test_manual_search_keeps_other_formats() -> None:
    title = "Lantern Part 2"
    for kind in ("Movie", "OVA", "Special", "TV Special"):
        assert search_text(title, kind, 12) == title
    for episodes in (None, 0, 1):
        assert search_text(title, "ONA", episodes) == title
