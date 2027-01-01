# pyright: reportPrivateUsage=false
"""Overlapping catalog reads, held open and released by the tests instead of by timing."""

import asyncio
from collections.abc import AsyncGenerator, Coroutine
from contextlib import asynccontextmanager
from pathlib import Path
from typing import cast

import pytest
from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from tests.test_home_reference import _late_copy, _member, _movies, _related
from tests.test_recommend_service import FakeCatalog, _detail, _service

import tasterr.recommend.service as service_mod
from tasterr.catalog.discovery import DiscoveryFilter
from tasterr.catalog.models import MediaDetail, MediaSummary, MediaType
from tasterr.catalog.service import CatalogService
from tasterr.clients.errors import UpstreamUnavailable
from tasterr.db.engine import create_engine
from tasterr.db.migrate import upgrade_to_head

LIST_READS = ("detail:1", "detail:2", "detail:3", "detail:4")
SOURCE_READS = ("detail:1", "detail:2", "detail:3", "genre_map")
DISCOVERY_READS = ("discover:movie:18", "discover:movie:35", "trending")
PROFILE = {"genre:drama": 0.8, "genre:comedy": 0.6}


class GatedCatalog(FakeCatalog):
    """Holds every source read until the test finishes it or opens the gates."""

    def __init__(self, *, is_open: bool = False) -> None:
        super().__init__()
        self.active: dict[str, asyncio.Event] = {}
        self.started: list[str] = []
        self.cancelled: list[str] = []
        self.failures: dict[str, Exception] = {}
        self.peak = 0
        self._is_open = is_open
        self._changed = asyncio.Event()

    async def _hold(self, name: str) -> None:
        gate = self.active[name] = asyncio.Event()
        if self._is_open:
            gate.set()
        self.started.append(name)
        self.peak = max(self.peak, len(self.active))
        self._changed.set()
        try:
            await asyncio.sleep(0)  # an open read still yields, so any overlap shows in the peak
            await gate.wait()
            if name in self.failures:
                raise self.failures[name]
        except asyncio.CancelledError:
            await asyncio.sleep(0)  # slow cleanup exposes a caller that does not join
            self.cancelled.append(name)
            raise
        finally:
            del self.active[name]
            self._changed.set()

    async def until(self, *names: str) -> None:
        """Wait until exactly these reads are in flight."""
        while set(self.active) != set(names):
            self._changed.clear()
            await self._changed.wait()

    async def finish(self, *names: str) -> None:
        """Complete these reads one at a time, in this order."""
        for name in names:
            gate = self.active[name]
            gate.set()
            while self.active.get(name) is gate:
                self._changed.clear()
                await self._changed.wait()

    def open(self) -> None:
        self._is_open = True
        for gate in self.active.values():
            gate.set()

    async def detail(self, media: MediaType, tmdb_id: int) -> MediaDetail:
        await self._hold(f"detail:{tmdb_id}")
        return await super().detail(media, tmdb_id)

    async def trending(self) -> list[MediaSummary]:
        await self._hold("trending")
        return await super().trending()

    async def discover(
        self,
        media: MediaType,
        *,
        sort_by: str = "popularity.desc",
        genres: list[int] | None = None,
        **_: object,
    ) -> list[MediaSummary]:
        await self._hold(":".join(["discover", media, *map(str, genres or [])]))
        return await super().discover(media, sort_by=sort_by, genres=genres)

    async def genre_map(self, media: MediaType) -> dict[str, int]:
        await self._hold("genre_map")
        return await super().genre_map(media)


@pytest.fixture
async def db(tmp_path: Path) -> AsyncGenerator[AsyncSession]:
    engine = create_engine(tmp_path / "tasterr.db")
    await upgrade_to_head(engine)
    async with async_sessionmaker(engine, expire_on_commit=False)() as session:
        yield session
    await engine.dispose()


@asynccontextmanager
async def _running[T](call: Coroutine[object, None, T]) -> AsyncGenerator[asyncio.Task[T]]:
    task = asyncio.create_task(call)
    try:
        async with asyncio.timeout(5):
            yield task
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


def _record_session_overlap(db: AsyncSession, catalog: GatedCatalog) -> list[str]:
    """Names of the catalog reads in flight whenever the session runs a statement."""
    overlap: list[str] = []

    def record(_: object) -> None:
        overlap.extend(catalog.active)

    event.listen(db.sync_session, "do_orm_execute", record)
    return overlap


async def test_my_list_overlaps_four_reads_and_keeps_watchlist_order(db: AsyncSession) -> None:
    user = await _member(
        db,
        1,
        PROFILE,
        [
            (99, "not_interested"),
            (99, "watchlist"),
            *((tmdb_id, "watchlist") for tmdb_id in range(1, 23)),
        ],
    )
    catalog = GatedCatalog()
    catalog.details = {
        ("movie", tmdb_id): _detail(tmdb_id, [])
        for tmdb_id in (*range(1, 23), 99)
        if tmdb_id != 3  # unavailable, and 21 must not replace it
    }
    overlap = _record_session_overlap(db, catalog)

    async with _running(_service(db, catalog).my_list(user.id)) as task:
        await catalog.until(*LIST_READS)
        await catalog.finish(*reversed(LIST_READS))
        catalog.open()
        items = await task

    assert items == _movies(1, 2, *range(4, 21))
    assert sorted(catalog.detail_calls) == [("movie", tmdb_id) for tmdb_id in range(1, 21)]
    assert catalog.peak == 4
    assert overlap == []


async def test_sources_overlap_in_two_stages_and_merge_in_source_order(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(service_mod, "CANDIDATE_CAP", 8)
    user = await _member(
        db,
        1,
        PROFILE,
        [(50, "not_interested"), *((tmdb_id, "request") for tmdb_id in (1, 2, 3, 4))],
    )
    catalog = GatedCatalog()
    catalog.details = {  # title 2 is unavailable, which must not disturb its siblings
        ("movie", 1): _related(1, _movies(4, 50, 10, 11), [_late_copy(10), *_movies(12)]),
        ("movie", 3): _detail(3, [_late_copy(11), *_movies(13, 14)]),
        ("movie", 4): _detail(4, _movies(60)),  # the fourth strong title is never a source
    }
    popular = "popularity.desc"
    catalog.discover_items_by_surface = {
        ("movie", popular, (18,)): [_late_copy(14), *_movies(15)],
        ("movie", popular, (35,)): [_late_copy(15), *_movies(16)],
    }
    catalog.trending_items = [_late_copy(16), *_movies(17, 18)]
    overlap = _record_session_overlap(db, catalog)

    async with _running(_service(db, catalog).recommended_for_you(user.id)) as task:
        await catalog.until(*SOURCE_READS)
        await catalog.finish(*reversed(SOURCE_READS))
        await catalog.until(*DISCOVERY_READS)
        await catalog.finish(*reversed(DISCOVERY_READS))
        items = await task

    # Equal scores keep pool order. Vetoes and late copies use none of the eight slots.
    assert items == _movies(*range(10, 18))
    assert set(catalog.facts_calls) == {("movie", tmdb_id) for tmdb_id in range(10, 18)}
    assert catalog.peak == 4
    assert overlap == []


@pytest.mark.parametrize(
    ("surviving", "succeeded"),
    [
        ({"detail:2"}, True),
        ({"genre_map", "discover:movie:35"}, True),
        ({"trending"}, True),
        ({"genre_map"}, False),  # a lookup alone is not a discovery source
    ],
)
async def test_an_empty_source_counts_as_success_but_a_failed_one_does_not(
    db: AsyncSession, surviving: set[str], succeeded: bool
) -> None:
    user = await _member(db, 1, PROFILE, [(1, "request"), (2, "request"), (3, "request")])
    catalog = GatedCatalog(is_open=True)
    catalog.details = {("movie", 2): _detail(2, [])}
    catalog.failures = {
        name: UpstreamUnavailable("down")
        for name in (*SOURCE_READS, *DISCOVERY_READS)
        if name not in surviving
    }
    taste = _service(db, catalog)

    assert await taste.recommended_for_you(user.id) == []
    assert taste.discovery_source_succeeded is succeeded


@pytest.mark.parametrize("ending", ["cancelled", "failed"])
@pytest.mark.parametrize("batch", [LIST_READS, SOURCE_READS, DISCOVERY_READS])
async def test_an_interrupted_batch_is_cancelled_and_joined(
    db: AsyncSession, batch: tuple[str, ...], ending: str
) -> None:
    user = await _member(db, 1, PROFILE, [(tmdb_id, "watchlist") for tmdb_id in range(1, 6)])
    catalog = GatedCatalog()
    taste = _service(db, catalog)
    call = taste.my_list(user.id) if batch is LIST_READS else taste.recommended_for_you(user.id)

    async with _running(call) as task:
        if batch is DISCOVERY_READS:
            await catalog.until(*SOURCE_READS)
            await catalog.finish(*SOURCE_READS)
        await catalog.until(*batch)
        interrupted = set(batch)
        if ending == "cancelled":
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        else:
            broken = batch[1]
            interrupted.remove(broken)
            catalog.failures[broken] = RuntimeError("bug")
            catalog.active[broken].set()
            with pytest.RaisesGroup(RuntimeError, allow_unwrapped=True):
                await task
        assert catalog.active == {}

    assert interrupted <= set(catalog.cancelled)


@pytest.mark.parametrize("household", [False, True])
async def test_final_verification_never_refills_a_capped_pool(
    db: AsyncSession, household: bool
) -> None:
    catalog = FakeCatalog()
    catalog.details = {
        ("movie", 1): _detail(1, _movies(*range(10, 85))),
        ("movie", 2): _detail(2, _movies(*range(85, 161))),  # 160 is candidate 151
    }
    catalog.providers_by_title = {("movie", 11): [9]}
    domain = cast("CatalogService", catalog)
    catalog.discovery_filter = DiscoveryFilter(domain, None, False, [9])
    taste = _service(db, catalog)

    if household:
        alice = await _member(db, 1, PROFILE, [(1, "request")])
        bob = await _member(db, 2, PROFILE, [(2, "request")])
        items = await taste.household_blend([bob.id, alice.id])
    else:
        user = await _member(db, 1, PROFILE, [(1, "request"), (2, "request")])
        items = await taste.recommended_for_you(user.id)

    assert items == _movies(10, *range(12, 31))
    assert set(catalog.facts_calls) == {("movie", i) for i in range(10, 160)}


async def test_early_exit_sources_stay_sequential(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(service_mod, "CANDIDATE_CAP", 2)
    user = await _member(db, 1, PROFILE, [(1, "request"), (2, "request"), (3, "request")])
    catalog = GatedCatalog(is_open=True)
    catalog.details = {("movie", i): _detail(i, _movies(10)) for i in (1, 2, 3)}
    catalog.trending_items = _movies(11)
    catalog.discover_items = _movies(12)
    taste = _service(db, catalog)

    assert await taste.more_like(user.id) is not None
    assert len(catalog.started) == 1

    catalog.started.clear()
    await taste.unexpected_picks(user.id)
    assert catalog.started == ["trending", "discover:movie"]
    assert catalog.peak == 1


async def test_household_members_take_turns_and_stop_at_the_shared_cap(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(service_mod, "CANDIDATE_CAP", 5)
    drama = {"genre:drama": 1.0}
    alice = await _member(db, 1, drama, [(1, "request")])
    bob = await _member(db, 2, drama, [(2, "request"), (21, "not_interested")])
    carol = await _member(db, 3, drama, [(3, "request"), (22, "watchlist")])
    catalog = GatedCatalog()
    catalog.details = {
        ("movie", 1): _detail(1, _movies(21, 22, 10, 11)),
        ("movie", 2): _detail(2, [_late_copy(10), *_movies(14, 15)]),
        ("movie", 3): _detail(3, _movies(16)),
    }
    catalog.discover_items = [_late_copy(11), *_movies(12)]
    catalog.trending_items = [_late_copy(12), *_movies(13)]
    overlap = _record_session_overlap(db, catalog)
    discoveries = ("discover:movie:18", "trending")

    call = _service(db, catalog).household_blend([carol.id, bob.id, alice.id])
    async with _running(call) as task:
        for source in ("detail:1", "detail:2"):
            await catalog.until(source, "genre_map")
            await catalog.finish("genre_map", source)
            await catalog.until(*discoveries)
            await catalog.finish(*reversed(discoveries))
        items = await task

    assert items == _movies(10, 11, 12, 13, 14)
    assert set(catalog.facts_calls) == {("movie", tmdb_id) for tmdb_id in range(10, 15)}
    assert "detail:3" not in catalog.started
    assert overlap == []
