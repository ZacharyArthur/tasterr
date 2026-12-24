"""Exercise the session and catalog boundaries together, with invented HTTP responses."""

import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession
from tests.factories import user_with_links

from tasterr import main
from tasterr.api import anime
from tasterr.auth.cookies import COOKIE_NAME
from tasterr.auth.sessions import mint_session
from tasterr.clients import fribb, tenrai
from tasterr.clients.http import create_http_client
from tasterr.settings import Settings

INVENTORY = "/api/v1/anime/seasons"
LISTING = f"{INVENTORY}/2027/winter"
SECRET = "invented-backend-only-value"


def _entry(mal_id: int, kind: str, title: str) -> dict[str, object]:
    return {
        "mal_id": mal_id,
        "type": kind,
        "title": title,
        "aired": {"from": "2027-01-01"},
        "synopsis": SECRET,
        "members": 100 - mal_id,
        "score": 8.25,
    }


class Providers:
    def __init__(self) -> None:
        self.calls: list[str] = []
        self.queries: list[str] = []
        self.blocked = ""
        self.release = asyncio.Event()
        self.fail = ""

    async def respond(self, request: httpx.Request) -> httpx.Response:
        assert "cookie" not in request.headers
        path = request.url.path
        self.calls.append(path)
        if path == self.blocked:
            await self.release.wait()
        if path == self.fail:
            return httpx.Response(400, text=SECRET)
        if path == "/v1/seasons":
            return httpx.Response(
                200,
                json={
                    "pagination": {"has_next_page": False, "last_visible_page": 1},
                    "data": [{"year": 2027, "seasons": ["spring", "winter"]}],
                },
            )
        if path == "/v1/seasons/2027/winter":
            rows = [
                _entry(1, "TV", "Moonlight"),
                _entry(2, "Movie", "Bridge"),
                _entry(3, "TV", "Moonlight Season 2"),
                _entry(4, "OVA", "OVA Part 2"),
                _entry(5, "TV", "Conflict"),
                _entry(6, "Movie", "Wrong type"),
                _entry(7, "Music", "Excluded"),
                _entry(8, "Special", "Movie extra"),
            ]
            return httpx.Response(
                200,
                json={
                    "pagination": {
                        "current_page": 1,
                        "has_next_page": False,
                        "last_visible_page": 1,
                        "items": {"total": len(rows), "count": len(rows), "per_page": 100},
                    },
                    "data": rows,
                },
            )
        if str(request.url) == fribb.BASE:
            return httpx.Response(
                200,
                json=[
                    {"mal_id": 1, "themoviedb_id": {"tv": 11}},
                    {"mal_id": 5, "themoviedb_id": {"tv": [11, 12]}},
                    {"mal_id": 6, "themoviedb_id": {"tv": 11}},
                    {"mal_id": 8, "themoviedb_id": {"movie": 88}},
                ],
            )
        assert path == "/3/search/multi"
        self.queries.append(request.url.params["query"])
        return httpx.Response(
            200,
            json={
                "page": 1,
                "total_pages": 1,
                "total_results": 1,
                "results": [
                    {
                        "id": 22,
                        "media_type": "movie",
                        "original_language": "ja",
                        "genre_ids": [16],
                        "title": "Bridge",
                        "release_date": "2027-01-17",
                    }
                ],
            },
        )


@pytest.fixture
def providers(monkeypatch: pytest.MonkeyPatch) -> Providers:
    upstream = Providers()
    monkeypatch.setattr(tenrai, "CALL_GAP_SECONDS", 0)
    monkeypatch.setattr(
        main,
        "create_http_client",
        lambda: create_http_client(httpx.MockTransport(upstream.respond)),
    )
    return upstream


@pytest.fixture
async def client(
    tmp_path: Path, providers: Providers, request: pytest.FixtureRequest
) -> AsyncIterator[httpx.AsyncClient]:
    settings = Settings.model_validate(
        {
            "database_path": tmp_path / "test.db",
            "tmdb_api_key": getattr(request, "param", SECRET),
        }
    )
    app = main.create_app(settings)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as browser,
    ):
        async with AsyncSession(app.state.engine) as db:
            user = await user_with_links(
                db, seerr_user_id=1, display_name="Fixture", auth_type="local"
            )
            token = await mint_session(db, user.id)
        browser.cookies.set(COOKIE_NAME, token)
        yield browser


async def test_no_upstream_before_auth_or_validation(
    client: httpx.AsyncClient, providers: Providers
) -> None:
    for path in ("20/winter", "02027/winter", "2027/unknown", "2e03/fall"):
        assert (await client.get(f"{INVENTORY}/{path}")).status_code == 422
    for invalid in ("0", "-1", "2147483648", "1.0", "not-an-id"):
        assert (await client.get(f"{LISTING}/{invalid}/match")).status_code == 422
    client.cookies.clear()
    for path in (INVENTORY, LISTING, f"{LISTING}/1/match"):
        assert (await client.get(path)).status_code == 401
    assert not providers.calls


async def test_inventory_recomputes_japan_quarter_on_cache_hit(
    client: httpx.AsyncClient, providers: Providers
) -> None:
    with patch.object(anime, "datetime") as clock:
        for hour, minute, year, season in [(14, 59, 2026, "fall"), (15, 0, 2027, "winter")]:
            instant = datetime(2026, 12, 31, hour, minute, tzinfo=UTC)
            clock.now.side_effect = instant.astimezone
            result = (await client.get(INVENTORY)).json()
            assert result["current"] == {"year": year, "season": season}
            assert [p["season"] for p in result["seasons"]] == ["winter", "spring"]
    assert (await client.get(f"{INVENTORY}/2027/fall")).status_code == 404
    assert providers.calls == ["/v1/seasons"]


async def test_only_eligible_absent_ids_can_trigger_server_derived_lookup(
    client: httpx.AsyncClient, providers: Providers
) -> None:
    listing = await client.get(LISTING)
    assert listing.status_code == 200
    assert SECRET not in listing.text
    assert "https://" not in listing.text
    cards = {card["mal_id"]: card for card in listing.json()["entries"]}
    assert set(cards) == {1, 2, 3, 4, 5, 6, 8}
    assert cards[1]["mal_score"] == 8.25
    assert cards[1]["target"] == {"media_type": "tv", "id": 11}
    assert cards[8]["target"] == {"media_type": "movie", "id": 88}
    assert cards[2]["resolution"] == cards[3]["resolution"] == "lookup"
    assert cards[3]["search_text"] == "Moonlight"
    assert cards[4]["search_text"] == "OVA Part 2"
    for mal_id in (4, 5, 6):
        assert cards[mal_id]["resolution"] == "search"
        assert (await client.get(f"{LISTING}/{mal_id}/match")).json() == {"target": None}
    for missing in (7, 999):
        assert (await client.get(f"{LISTING}/{missing}/match")).status_code == 404
    assert (await client.get(f"{LISTING}/1/match")).json() == {"target": cards[1]["target"]}
    assert not providers.queries
    matched = await client.get(f"{LISTING}/2/match?title=Other&type=tv&url=ignored")
    assert matched.json() == {"target": {"media_type": "movie", "id": 22}}
    assert (await client.get(f"{LISTING}/3/match")).json() == {"target": None}
    assert providers.queries == ["Bridge", "Moonlight Season 2"]


@pytest.mark.parametrize("client", [None], indirect=True)
async def test_tmdb_optional_until_lookup(client: httpx.AsyncClient) -> None:
    assert (await client.get(LISTING)).status_code == 200
    assert (await client.get(f"{LISTING}/1/match")).status_code == 200
    assert (await client.get(f"{LISTING}/2/match")).status_code == 503


async def test_mapping_failure_never_implies_absence(
    client: httpx.AsyncClient, providers: Providers
) -> None:
    providers.fail = httpx.URL(fribb.BASE).path
    cards = (await client.get(LISTING)).json()["entries"]
    assert len(cards) == 7
    assert all(card["resolution"] == "search" for card in cards)
    assert (await client.get(f"{LISTING}/2/match")).json() == {"target": None}
    assert not providers.queries


async def test_failure_is_generic(client: httpx.AsyncClient, providers: Providers) -> None:
    providers.fail = "/3/search/multi"
    response = await client.get(f"{LISTING}/2/match")
    assert response.status_code == 502
    assert response.json() == {"detail": "Catalog service unavailable"}


@pytest.mark.parametrize(
    "path",
    ["/v1/seasons", "/v1/seasons/2027/winter", httpx.URL(fribb.BASE).path, "/3/search/multi"],
)
async def test_match_budget_includes_each_phase_and_does_not_poison_recovery(
    client: httpx.AsyncClient, providers: Providers, monkeypatch: pytest.MonkeyPatch, path: str
) -> None:
    providers.blocked = path
    assert anime.MATCH_TIMEOUT == 10
    monkeypatch.setattr(anime, "MATCH_TIMEOUT", 0.1)
    response = await client.get(f"{LISTING}/2/match")
    assert response.status_code == 502
    assert path in providers.calls
    providers.release.set()
    monkeypatch.setattr(anime, "MATCH_TIMEOUT", 10)
    assert (await client.get(f"{LISTING}/2/match")).json()["target"]["id"] == 22
    if path == httpx.URL(fribb.BASE).path:
        assert providers.calls.count(path) == 1
