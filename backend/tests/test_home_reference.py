# pyright: reportPrivateUsage=false
"""Reference Home and household results for timely inputs, with hand-derived scores."""

import math
from collections.abc import AsyncGenerator
from datetime import date, timedelta
from pathlib import Path
from typing import cast

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from tests.factories import user_with_links
from tests.test_recommend_service import FakeAvailability, FakeCatalog, _detail, _service, _summary

import tasterr.recommend.scorer as scorer
import tasterr.recommend.service as service_mod
from tasterr.catalog.availability import Availability, AvailabilityService
from tasterr.catalog.discovery import DiscoveryFilter
from tasterr.catalog.facts import TitleFacts
from tasterr.catalog.models import MediaDetail, MediaSummary, MediaType
from tasterr.catalog.service import CatalogService
from tasterr.db.engine import create_engine
from tasterr.db.migrate import upgrade_to_head
from tasterr.db.models import User, utcnow
from tasterr.home_timings import HomeTimings
from tasterr.rails.composer import build_home
from tasterr.rails.registry import RailContext
from tasterr.recommend import store
from tasterr.recommend.signals import SignalKind, TitleKey

Ranking = list[tuple[TitleKey, float]]

SELECTED_SERVICE = 8
EXCLUDED_SERVICE = 9
BOOST = 0.1
QUALITY = 0.0875  # 0.15 * 7.0/10 * 1000/1200, the fake catalog's default rating
GOOD = 0.096  # 0.15 * 8.0/10 * 800/1000


class ReferenceCatalog(FakeCatalog):
    def __init__(self) -> None:
        super().__init__()
        self.selected_service_ids = (SELECTED_SERVICE,)
        self.votes: dict[TitleKey, tuple[float, int]] = {}

    async def title_facts(self, media: MediaType, tmdb_id: int) -> TitleFacts:
        facts = await super().title_facts(media, tmdb_id)
        average, count = self.votes.get((media, tmdb_id), (7.0, 1000))
        return facts.model_copy(update={"vote_average": average, "vote_count": count})

    async def genre_map(self, media: MediaType) -> dict[str, int]:
        return {**await super().genre_map(media), "Western": 37}


class ReferenceAvailability(FakeAvailability):
    async def status(self, media: MediaType, tmdb_id: int) -> Availability:
        found = (await self.batch([(media, tmdb_id)]))[f"{media}:{tmdb_id}"]
        return found.model_copy(update={"regular_status": found.status})


@pytest.fixture
async def db(tmp_path: Path) -> AsyncGenerator[AsyncSession]:
    engine = create_engine(tmp_path / "tasterr.db")
    await upgrade_to_head(engine)
    async with async_sessionmaker(engine, expire_on_commit=False)() as session:
        yield session
    await engine.dispose()


@pytest.fixture
def rankings(monkeypatch: pytest.MonkeyPatch) -> list[Ranking]:
    """Scores are internal, so record them where every ranking path converges."""
    recorded: list[Ranking] = []
    original = scorer._diverse_rank

    def record(
        candidates: list[scorer.Candidate], base: dict[int, float], limit: int
    ) -> list[scorer.Candidate]:
        picked = original(candidates, base, limit)
        recorded.append([(candidate.key, base[id(candidate)]) for candidate in picked])
        return picked

    monkeypatch.setattr(scorer, "_diverse_rank", record)
    monkeypatch.setattr(service_mod, "RAIL_SIZE", 5)
    return recorded


async def _member(
    db: AsyncSession, number: int, profile: dict[str, float], signals: list[tuple[int, SignalKind]]
) -> User:
    """A member whose movie `signals` are listed newest first."""
    user = await user_with_links(
        db, seerr_user_id=number, display_name=f"member-{number}", auth_type="local"
    )
    await db.flush()
    for age, (tmdb_id, kind) in enumerate(signals, start=1):
        await store.record_signal(
            db, user.id, "movie", tmdb_id, kind, utcnow() - timedelta(days=age)
        )
    await store.save_profile(db, user.id, profile)
    return user


def _movies(*ids: int) -> list[MediaSummary]:
    return [_summary(tmdb_id) for tmdb_id in ids]


def _pictured(*ids: int) -> list[MediaSummary]:
    return [item.model_copy(update={"backdrop_path": f"/{item.id}.jpg"}) for item in _movies(*ids)]


def _late_copy(tmdb_id: int) -> MediaSummary:
    return _summary(tmdb_id).model_copy(update={"title": "late copy"})


def _related(
    tmdb_id: int, recommendations: list[MediaSummary], similar: list[MediaSummary]
) -> MediaDetail:
    return _detail(tmdb_id, recommendations).model_copy(update={"similar": similar})


def _assert_ranking(actual: Ranking, expected: list[tuple[int, float]]) -> None:
    assert [key for key, _ in actual] == [("movie", tmdb_id) for tmdb_id, _ in expected]
    assert [value for _, value in actual] == pytest.approx([value for _, value in expected])


@pytest.mark.parametrize("timings_enabled", [False, True])
async def test_home_matches_the_reference_feed_and_scores(
    db: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    rankings: list[Ranking],
    timings_enabled: bool,
) -> None:
    class FixedDate(date):
        @classmethod
        def today(cls) -> date:
            return date(2026, 1, 1)

    monkeypatch.setattr(service_mod, "date", FixedDate)
    user = await _member(
        db,
        1,
        {"genre:drama": 0.8, "genre:comedy": 0.6, "genre:horror": -0.5},
        [
            (4, "not_interested"),
            (7, "not_interested"),
            (1, "request"),
            (9, "watchlist"),
            (3, "watched_plex"),
            (7, "watchlist"),  # hidden, so absent from My List
            (5, "watchlist"),  # detail unavailable
            (6, "watchlist"),
        ],
    )
    assert user.id == 1  # with the date, fixes More Like's first source to title 3

    catalog = ReferenceCatalog()
    catalog.details = {
        ("movie", 1): _related(1, _movies(10, 4, 11), _movies(12)),
        ("movie", 9): _detail(9, [_late_copy(10), *_movies(14)]),
        ("movie", 3): _detail(3, _movies(13, 30, 31, 32, 33)),
        ("movie", 6): _detail(6, []),
        ("movie", 7): _detail(7, []),
    }
    trending = _pictured(6, 12, 23, 20, 21, 26, 25, 22, 27, 24, 28)
    trending[3] = _summary(20)  # no backdrop, so never a hero
    catalog.trending_items = trending
    for tmdb_id in (21, 22, 23, 24, 25, 28):
        catalog.details[("movie", tmdb_id)] = _detail(tmdb_id, []).model_copy(
            update={"logo_path": f"/logo-{tmdb_id}.png"}
        )
    popular, recent = "popularity.desc", "primary_release_date.desc"
    television = [_summary(tmdb_id, "tv") for tmdb_id in (40, 45, 46, 47)]
    catalog.discover_items_by_surface = {
        ("movie", popular, (18,)): _movies(15),
        ("movie", popular, (35,)): _movies(16),
        ("movie", popular, (37,)): _movies(68, 64, 60, 67, 61, 65, 62, 66, 63),
        ("movie", popular, ()): _movies(23, 40, 41, 42, 43, 44),
        ("tv", popular, ()): television,
        ("movie", recent, ()): _movies(41, 48, 49, 50, 51),
    }
    genres = {
        10: ["Drama", "Comedy"],
        13: ["Comedy"],
        14: ["Comedy"],
        44: ["Horror"],  # negative similarity never reaches Unexpected Picks
        60: ["Western"],
        61: ["Western"],
        62: ["War"],
        63: ["Western", "War"],
        64: ["History"],
        65: ["Western"],
        66: ["History"],
        67: ["Mystery"],
        68: ["Western"],
        **{i: ["Drama", "Mystery", "Thriller", "Crime"] for i in range(20, 29)},
        **{i: ["Comedy", "Mystery", "Thriller", "Crime"] for i in range(30, 34)},
    }
    catalog.genres_by_title = {("movie", tmdb_id): names for tmdb_id, names in genres.items()}
    catalog.votes = {
        ("movie", 15): (10.0, 9800),
        ("movie", 32): (9.0, 0),
        ("movie", 33): (8.0, 800),
        ("movie", 63): (8.0, 800),
        ("movie", 68): (10.0, 9800),  # best, but just outside the quarter: 8 of 29
    }
    catalog.providers_by_title = {
        ("movie", 12): [SELECTED_SERVICE],
        ("movie", 31): [SELECTED_SERVICE],
        ("movie", 64): [SELECTED_SERVICE],
        ("movie", 15): [EXCLUDED_SERVICE],
        ("movie", 26): [EXCLUDED_SERVICE],
    }
    availability = ReferenceAvailability({("movie", i) for i in (12, 32, 61, 68)})
    domain = cast("CatalogService", catalog)
    catalog.discovery_filter = DiscoveryFilter(
        domain,
        cast("AvailabilityService", availability),
        False,
        [EXCLUDED_SERVICE],
        frozenset({("movie", 4), ("movie", 7), ("movie", 16), ("movie", 27)}),
    )

    feed = await build_home(
        RailContext(
            domain,
            user=user,
            taste=_service(db, catalog, availability),
            timings=HomeTimings() if timings_enabled else None,
        )
    )

    assert [(rail.id, rail.title, rail.items) for rail in feed.rails] == [
        ("my-list", "My List", _movies(9, 6)),
        ("recommended-for-you", "Recommended for You", _movies(10, 12, 11, 14, 13)),
        ("trending", "Trending Now", [trending[i] for i in (2, 3, 4, 6, 7, 9, 10)]),
        ("more-like", "Because You Watched title-3", _movies(31, 32, 33, 30)),
        ("popular", "Popular Movies", _movies(40, 41, 42, 43, 44)),
        ("popular-tv", "Popular TV", television),
        ("recently-added", "Recent Releases", _movies(48, 49, 50, 51)),
        ("unexpected-picks", "Picks You Wouldn't Usually Watch", _movies(61, 64, 62, 67, 63)),
    ]
    assert [(slide.item, slide.logo_path) for slide in feed.hero] == [
        (item, f"/logo-{item.id}.png") for item in _pictured(23, 21, 25, 22, 24)
    ]
    recommended, more_like, unexpected = rankings
    _assert_ranking(
        recommended,
        [
            (10, 1.4 / math.sqrt(2) + QUALITY),
            (12, 0.8 + QUALITY + BOOST),  # both sources apply, one boost
            (11, 0.8 + QUALITY),
            (14, 0.6 + QUALITY),  # ties with 13, earlier source wins
            (13, 0.6 + QUALITY),
        ],
    )
    _assert_ranking(
        more_like,
        [
            (13, 0.6 + QUALITY),
            (31, 0.3 + QUALITY + BOOST),
            (32, 0.3 + BOOST),
            (33, 0.3 + GOOD),
            (30, 0.3 + QUALITY),
        ],
    )
    _assert_ranking(
        unexpected,
        [
            (61, QUALITY + BOOST),  # ties with 64, lower ID wins
            (64, QUALITY + BOOST),
            (62, QUALITY),  # ties with 67, lower ID wins
            (67, QUALITY),
            (63, GOOD),  # diversity puts it behind lower scores
        ],
    )


async def test_household_matches_the_reference_blend_and_scores(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch, rankings: list[Ranking]
) -> None:
    monkeypatch.setattr(service_mod, "CANDIDATE_CAP", 7)
    alice = await _member(db, 1, {"genre:drama": 1.0}, [(1, "request"), (21, "not_interested")])
    bob = await _member(db, 2, {"genre:comedy": 1.0}, [(2, "request"), (22, "watchlist")])
    catalog = ReferenceCatalog()
    catalog.details = {
        ("movie", 1): _related(1, _movies(21, 22, 10, 18), [_late_copy(18), *_movies(19)]),
        # Alice fills five of the seven slots, so 17 is the first title over the cap.
        ("movie", 2): _detail(2, [_late_copy(10), *_movies(12, 16, 17)]),
    }
    catalog.discover_items_by_surface = {("movie", "popularity.desc", (18,)): _movies(13)}
    catalog.trending_items = [_late_copy(10), *_movies(14)]
    catalog.genres_by_title = {
        ("movie", 10): ["Drama", "Comedy"],
        ("movie", 12): ["Comedy"],
        ("movie", 14): ["Action"],
        ("movie", 16): ["Comedy"],
        ("movie", 17): ["Drama", "Comedy"],
    }
    catalog.votes = {("movie", 13): (8.0, 800), ("movie", 17): (10.0, 9800)}
    catalog.providers_by_title = {("movie", 12): [SELECTED_SERVICE]}
    availability = ReferenceAvailability({("movie", 13), ("movie", 19)})

    items = await _service(db, catalog, availability).household_blend([bob.id, alice.id])

    assert items == _movies(10, 13, 12, 19, 18)
    assert set(catalog.facts_calls) == {
        ("movie", tmdb_id) for tmdb_id in (10, 12, 13, 14, 16, 18, 19)
    }
    half = math.sqrt(0.5)  # each member's single genre in the blended profile
    [blend] = rankings
    _assert_ranking(
        blend,
        [
            (10, 1.0 + QUALITY),
            (13, half + GOOD + BOOST),
            (12, half + QUALITY + BOOST),  # scores level with 19, diversity puts it ahead
            (19, half + QUALITY + BOOST),
            (18, half + QUALITY),  # ties with 16, lower member ID wins
        ],
    )
