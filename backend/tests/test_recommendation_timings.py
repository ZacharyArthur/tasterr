# pyright: reportPrivateUsage=false
"""Recommended for You detail timings: real engine and filters over fake upstream clients."""

import asyncio
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import nullcontext
from io import StringIO
from pathlib import Path
from typing import cast

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from tests.factories import user_with_links

import tasterr.recommend.service as service_mod
from tasterr import home_timings
from tasterr.cache import Cache
from tasterr.catalog.availability import AvailabilityService
from tasterr.catalog.models import MediaSummary
from tasterr.catalog.service import CatalogService
from tasterr.clients.errors import UpstreamUnavailable
from tasterr.clients.seerr import SeerrClient, SeerrMediaInfo
from tasterr.clients.tmdb import (
    TmdbClient,
    TmdbDetail,
    TmdbGenre,
    TmdbMediaPage,
    TmdbMediaResult,
    TmdbWatchEntry,
    TmdbWatchProvider,
    TmdbWatchProviders,
)
from tasterr.db.engine import create_engine
from tasterr.db.migrate import upgrade_to_head
from tasterr.db.models import User
from tasterr.home_timings import HomeTimings
from tasterr.rails.composer import build_home
from tasterr.rails.registry import RailContext
from tasterr.recommend import store
from tasterr.recommend.scorer import Candidate, rank
from tasterr.recommend.service import TasteService
from tasterr.recommend.signals import SignalKind
from tasterr.runtime_settings import RailType

Sessions = async_sessionmaker[AsyncSession]
Hook = Callable[[], Awaitable[None]]

EXCLUDED_SERVICE = 9
PHASES = ("profile", "candidates", "enrich", "availability", "rank")
PROFILE = {"genre:drama": 1.0}


class World:
    """TMDB and Seerr on one fake clock, where overlapping reads cost only their longest."""

    def __init__(self) -> None:
        self.now = 1000.0
        self.scale = 1.0
        self.costs = {
            "detail:1": 100.0,
            "genres": 30.0,
            "discover:18": 20.0,
            "trending": 5.0,
            "detail:11": 40.0,
            "detail:13": 30.0,
            "detail:10": 6.4,
            "detail:12": 6.4,
            "status:10": 7.4,
            "status:11": 7.4,
            "rank": 3.0,
        }
        self.related = {1: [10]}
        self.pages = {"discover:18": [11, 13], "trending": [12]}
        self.providers = {12: EXCLUDED_SERVICE, 13: EXCLUDED_SERVICE}
        self.failing: set[str] = set()
        self.calls: list[str] = []
        self.hooks: dict[tuple[str, int], Hook] = {}  # by call and its occurrence

    def _cost(self, call: str) -> float:
        self.calls.append(call)
        return self.costs.get(call, 0.0) * self.scale / 1000

    async def _read(self, call: str) -> None:
        ends = self.now + self._cost(call)
        hook = self.hooks.get((call, self.calls.count(call)))
        await asyncio.sleep(0)  # lets every sibling start before the clock moves
        self.now = max(self.now, ends)
        if hook is not None:
            await hook()
        if call in self.failing:
            raise UpstreamUnavailable("down")

    async def _page(self, call: str) -> TmdbMediaPage:
        await self._read(call)
        return _page(*self.pages.get(call, []))

    async def detail(self, _media: str, tmdb_id: int, region: str, **_: object) -> TmdbDetail:
        await self._read(f"detail:{tmdb_id}")
        provider = TmdbWatchProvider(provider_id=self.providers.get(tmdb_id, 0))
        return TmdbDetail(
            id=tmdb_id,
            title=f"title-{tmdb_id}",
            genres=[TmdbGenre(id=18, name="Drama")],
            recommendations=_page(*self.related.get(tmdb_id, [])),
            watch_providers=TmdbWatchProviders(
                results={region: TmdbWatchEntry(flatrate=[provider])}
            ),
        )

    async def trending(self, *_: object, **__: object) -> TmdbMediaPage:
        return await self._page("trending")

    async def discover(
        self, media: str, *, genres: list[int] | None = None, **_: object
    ) -> TmdbMediaPage:
        return await self._page(f"discover:{genres[0] if genres else media}")

    async def genres(self, _media: str, **_: object) -> list[TmdbGenre]:
        await self._read("genres")
        return [TmdbGenre(id=18, name="Drama")]

    async def media_status(self, _media: str, tmdb_id: int) -> SeerrMediaInfo:
        await self._read(f"status:{tmdb_id}")
        return SeerrMediaInfo(status=5 if tmdb_id == 11 else 1)

    def rank(
        self, profile: dict[str, float], candidates: list[Candidate], limit: int
    ) -> list[Candidate]:
        self.now += self._cost("rank")
        if "rank" in self.failing:
            raise RuntimeError("bug")
        return rank(profile, candidates, limit)

    def taste(
        self,
        db: AsyncSession,
        *,
        excluded: tuple[int, ...] = (EXCLUDED_SERVICE,),
        selected: tuple[int, ...] = (),
    ) -> tuple[CatalogService, TasteService]:
        """One request's services."""
        availability = AvailabilityService(cast("SeerrClient", self), Cache())
        catalog = CatalogService(
            cast("TmdbClient", self),
            service_ids=list(selected),
            availability=availability,
            excluded_service_ids=list(excluded),
        )
        return catalog, TasteService(db, catalog, availability)


def _page(*ids: int) -> TmdbMediaPage:
    return TmdbMediaPage(
        results=[TmdbMediaResult(id=i, media_type="movie", title=f"title-{i}") for i in ids]
    )


@pytest.fixture
def make_world(monkeypatch: pytest.MonkeyPatch) -> Callable[[], World]:
    """Each world takes over the timer's clock and the final ranking."""

    def make() -> World:
        world = World()
        monkeypatch.setattr(home_timings, "monotonic", lambda: world.now)
        monkeypatch.setattr(service_mod, "rank", world.rank)
        return world

    return make


@pytest.fixture
async def sessions(tmp_path: Path) -> AsyncGenerator[Sessions]:
    engine = create_engine(tmp_path / "tasterr.db")
    await upgrade_to_head(engine)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


async def _member(
    sessions: Sessions,
    *signals: tuple[int, SignalKind],
    profile: dict[str, float] | None = None,
    number: int = 1,
) -> User:
    async with sessions() as db:
        user = await user_with_links(
            db, seerr_user_id=number, display_name=f"member-{number}", auth_type="local"
        )
        await db.flush()
        for tmdb_id, kind in signals:
            await store.record_signal(db, user.id, "movie", tmdb_id, kind)
        if profile is not None:
            await store.save_profile(db, user.id, profile)
        await db.commit()
        return user


async def _recommend(
    taste: TasteService, user: User, timings: HomeTimings | None
) -> list[MediaSummary]:
    with timings.measure(RailType.RECOMMENDED) if timings is not None else nullcontext():
        return await taste.recommended_for_you(user.id)


def _fields(timings: HomeTimings) -> dict[str, int]:
    stream = StringIO()
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(home_timings._handler, "stream", stream)
        timings.log()
    pairs = (pair.split("=") for pair in stream.getvalue().split()[1:])
    return {name: int(value) for name, value in pairs}


def _phases(fields: dict[str, int]) -> dict[str, int]:
    return {phase: fields[f"rec_{phase}_ms"] for phase in PHASES}


def _expected(**phases: int) -> dict[str, int]:
    return dict.fromkeys(PHASES, 0) | phases


@pytest.mark.parametrize("down", [False, True])
async def test_phases_cover_a_rebuild_and_change_nothing(
    sessions: Sessions, make_world: Callable[[], World], down: bool
) -> None:
    user = await _member(sessions, (1, "request"))
    outcomes: list[tuple[list[int], list[str]]] = []
    timings = None
    for enabled in (False, True):
        world = make_world()
        if down:
            world.failing = {"detail:10", "status:10", "status:11"}
        timings = HomeTimings() if enabled else None
        async with sessions() as db:
            items = await _recommend(world.taste(db)[1], user, timings)
        outcomes.append(([item.id for item in items], world.calls))

    assert outcomes[0] == outcomes[1]
    # Service checks drop 13 inside discovery and 12 in the final pool. 11 is in the library.
    assert outcomes[1][0] == ([11] if down else [11, 10])
    assert timings is not None
    fields = _fields(timings)
    assert _phases(fields) == _expected(
        profile=100,
        candidates=160,  # title 1 overlapping genres, then discovery and its own filtering
        enrich=40,
        availability=14,  # 6.4 eligibility + 7.4 boost, which would round separately to 13
        rank=3,
    )
    assert fields["recommended_ms"] == 317


async def test_a_member_without_a_profile_enters_no_later_phase(
    sessions: Sessions, make_world: Callable[[], World]
) -> None:
    user = await _member(sessions)
    world = make_world()
    timings = HomeTimings()
    async with sessions() as db:
        assert await _recommend(world.taste(db)[1], user, timings) == []
    assert world.calls == []
    assert _phases(_fields(timings)) == _expected()


async def test_an_empty_pool_stops_after_candidates(
    sessions: Sessions, make_world: Callable[[], World]
) -> None:
    user = await _member(sessions, (1, "request"), profile=PROFILE)
    world = make_world()
    world.failing = {"detail:1", "discover:18", "trending"}
    timings = HomeTimings()
    async with sessions() as db:
        assert await _recommend(world.taste(db)[1], user, timings) == []
    assert _phases(_fields(timings)) == _expected(candidates=120)


async def test_skipped_checks_leave_availability_at_zero(
    sessions: Sessions, make_world: Callable[[], World]
) -> None:
    user = await _member(sessions, (1, "request"), profile=PROFILE)
    world = make_world()
    world.providers = {i: 8 for i in range(10, 14)}
    timings = HomeTimings()
    async with sessions() as db:
        items = await _recommend(world.taste(db, excluded=(), selected=(8,))[1], user, timings)
    assert {item.id for item in items} == {10, 11, 12, 13}
    assert _phases(_fields(timings)) == _expected(candidates=120, enrich=40, rank=3)


@pytest.mark.parametrize(
    ("call", "occurrence", "expected"),
    [
        ("detail:1", 1, _expected(profile=100)),
        ("genres", 1, _expected(profile=100, candidates=100)),
        ("detail:10", 1, _expected(profile=100, candidates=160, availability=6)),
        ("detail:11", 2, _expected(profile=100, candidates=160, availability=6, enrich=40)),
        ("status:10", 1, _expected(profile=100, candidates=160, availability=14, enrich=40)),
    ],
)
async def test_cancellation_keeps_the_interrupted_phase(
    sessions: Sessions,
    make_world: Callable[[], World],
    call: str,
    occurrence: int,
    expected: dict[str, int],
) -> None:
    user = await _member(sessions, (1, "request"))
    world = make_world()
    timings = HomeTimings()
    async with sessions() as db:
        task = asyncio.create_task(_recommend(world.taste(db)[1], user, timings))

        async def cancel() -> None:
            task.cancel()
            await asyncio.Event().wait()

        world.hooks[call, occurrence] = cancel
        async with asyncio.timeout(10):
            with pytest.raises(asyncio.CancelledError):
                await task
    assert _phases(_fields(timings)) == expected


async def test_a_failing_phase_is_timed_and_still_raises(
    sessions: Sessions, make_world: Callable[[], World]
) -> None:
    user = await _member(sessions, (1, "request"), profile=PROFILE)
    world = make_world()
    world.failing = {"rank"}
    timings = HomeTimings()
    async with sessions() as db:
        with pytest.raises(RuntimeError, match="bug"):
            await _recommend(world.taste(db)[1], user, timings)
    assert _phases(_fields(timings)) == _expected(
        candidates=160, enrich=40, availability=14, rank=3
    )


async def test_other_rows_blends_and_history_never_contribute(
    sessions: Sessions, make_world: Callable[[], World], monkeypatch: pytest.MonkeyPatch
) -> None:
    alice = await _member(sessions, (1, "request"), (2, "watchlist"), profile=PROFILE)
    bob = await _member(sessions, (1, "request"), profile=PROFILE, number=2)
    original = TasteService.recommended_for_you
    outcomes: list[tuple[object, list[str]]] = []

    for timings_on in (False, True):
        world = make_world()
        world.scale = 1000  # everything but Alice's recommendations is slow enough to stand out
        world.costs["detail:2"] = 50
        world.costs |= {f"status:{i}": 7.4 for i in (14, 15, *range(30, 36))}
        world.related = {1: [10, 14, 15], 2: [10, 14, 15]}
        world.pages |= {"discover:movie": [*range(30, 36)], "discover:tv": [*range(40, 44)]}

        async def recommended(
            taste: TasteService, user_id: int, world: World = world
        ) -> list[MediaSummary]:
            world.scale = 1
            try:
                return await original(taste, user_id)
            finally:
                world.scale = 1000

        monkeypatch.setattr(TasteService, "recommended_for_you", recommended)
        reached, release = asyncio.Event(), asyncio.Event()

        async def hold(reached: asyncio.Event = reached, release: asyncio.Event = release) -> None:
            reached.set()
            await release.wait()

        world.hooks["genres", 1] = hold
        timings = HomeTimings() if timings_on else None
        async with asyncio.timeout(10), sessions() as db:
            catalog, taste = world.taste(db)
            home = asyncio.create_task(
                build_home(RailContext(catalog, user=alice, taste=taste, timings=timings))
            )
            # Alice's request waits inside its candidate phase while other work runs every phase.
            await reached.wait()
            world.scale = 1000
            started = world.now
            async with sessions() as other:
                other_taste = world.taste(other)[1]
                blend = await other_taste.household_blend([alice.id, bob.id])
                await other_taste.recompute_profile(alice.id)
            elapsed = round((world.now - started) * 1000)
            world.scale = 1
            release.set()
            feed = await home
        assert blend
        assert {"my-list", "recommended-for-you", "popular"} <= {rail.id for rail in feed.rails}
        outcomes.append((feed, sorted(world.calls)))
        if timings is not None:
            fields = _fields(timings)
            other_rows = ("my_list_ms", "more_like_ms", "unexpected_ms")
            assert min(fields[name] for name in other_rows) > 1000
            assert elapsed > 100_000
            # Only the wait itself shows, as wall time of the phase that was waiting.
            assert _phases(fields) == _expected(
                candidates=100 + elapsed + 60, enrich=40, availability=14, rank=3
            )

    assert outcomes[0] == outcomes[1]


async def test_post_fetch_filtering_never_contributes(
    sessions: Sessions, make_world: Callable[[], World]
) -> None:
    user = await _member(sessions)
    world = make_world()
    world.costs = {f"detail:{i}": 50.0 for i in range(20, 25)}
    world.pages = {"trending": [*range(20, 25)]}
    world.providers = {24: EXCLUDED_SERVICE}
    timings = HomeTimings()
    async with sessions() as db:
        catalog, taste = world.taste(db)
        feed = await build_home(RailContext(catalog, user=user, taste=taste, timings=timings))
    assert [[item.id for item in rail.items] for rail in feed.rails] == [[20, 21, 22, 23]]
    fields = _fields(timings)
    assert sum(fields.values()) == fields["total_ms"] == 50
    assert _phases(fields) == _expected()
