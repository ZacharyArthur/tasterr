"""Continue Watching elapsed batches, route races and refresh ownership."""

# pyright: reportPrivateUsage=false
import asyncio
from collections.abc import Awaitable, Callable, Generator
from contextlib import contextmanager
from typing import cast

import httpx
import pytest
from tests.test_cache import FakeTime
from tests.test_catalog_jellyfin import SERIES, item
from tests.test_catalog_plex import FakeCatalog, FakePlex, _item, _service
from tests.test_clients_jellyfin import KEY, USER_ID
from tests.test_clients_plex import _identity, _resource
from tests.test_plex_routes import MACHINE, RELAY, TOKEN, A, B, Plex

from tasterr import home_timings
from tasterr.cache import Cache
from tasterr.catalog.jellyfin import resume_candidates
from tasterr.catalog.models import MediaDetail, MediaSummary, MediaType
from tasterr.catalog.plex import PlexCatalogService
from tasterr.catalog.resume import (
    CONTINUE_CACHE_OPTS,
    ResumeCandidate,
    continue_watching,
    source_timeout,
)
from tasterr.catalog.service import CatalogService
from tasterr.clients.jellyfin import JellyfinClient
from tasterr.clients.plex import PlexCloudAccount, PlexPmsItem, PlexResource, PlexServer
from tasterr.runtime_settings import RailType

pytestmark = pytest.mark.parametrize("enabled", [False, True])


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> FakeTime:
    clock = FakeTime()
    monkeypatch.setattr(home_timings, "monotonic", clock.monotonic)
    return clock


@contextmanager
def row(
    enabled: bool,
    *,
    total: int,
    discovery: int = 0,
    verify: int = 0,
    fetch: int = 0,
    metadata: int = 0,
    resolve: int = 0,
) -> Generator[None]:
    if not enabled:
        yield
        return
    timings = home_timings.HomeTimings()
    with timings.measure(RailType.CONTINUE_WATCHING):
        yield
    seconds = timings._seconds
    assert seconds["continue_ms"] == total
    assert seconds["continue_discovery_ms"] == discovery
    assert seconds["continue_verify_ms"] == verify
    assert seconds["continue_fetch_ms"] == fetch
    assert seconds["continue_metadata_ms"] == metadata
    assert seconds["continue_resolve_ms"] == resolve


@pytest.mark.parametrize("late_account", [False, True])
async def test_parallel_races_include_fallback_but_exclude_remaining_account_wait(
    clock: FakeTime, enabled: bool, late_account: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    plex = Plex(A, B)
    plex.resources.append(_resource("sibling", RELAY))
    client = plex.client(plex.key(A))
    account, resources = client.account, client._resources
    sibling_started, fallback = asyncio.Event(), asyncio.Event()
    verified = asyncio.Event()

    @contextmanager
    def observe_phase(field: str) -> Generator[None]:
        with home_timings.measure_detail(field):
            yield
        if field == "continue_verify_ms":
            verified.set()

    monkeypatch.setattr("tasterr.clients.plex.measure_detail", observe_phase)

    async def validate(token: str) -> PlexCloudAccount:
        await asyncio.sleep(0)  # Both discovery reads start together.
        if late_account:
            await verified.wait()
            clock.now += 7
        else:
            clock.now += 1
        return await account(token)

    async def listing(token: str) -> tuple[list[PlexResource], bool]:
        await asyncio.sleep(0)
        clock.now += 2
        return await resources(token)

    async def probe(host: str) -> httpx.Response:
        if host == "relay":
            sibling_started.set()
            await fallback.wait()
            return _identity("sibling")
        if host == "local-a":
            await sibling_started.wait()
            clock.now += 3
            return _identity("wrong")
        clock.now += 2
        fallback.set()
        return _identity(MACHINE)

    monkeypatch.setattr(client, "account", validate)
    monkeypatch.setattr(client, "_resources", listing)
    plex.probe = probe
    service = PlexCatalogService(client, None, Cache())
    async with asyncio.timeout(2):
        with row(
            enabled, total=14 if late_account else 8, discovery=14 if late_account else 3, verify=5
        ):
            assert await service.continue_watching(1, TOKEN) == []
    assert sorted(plex.probes()) == ["local-a", "local-b", "relay"]
    assert [host for host, path in plex.calls if path == "/hubs/continueWatching"] == [
        "local-b",
        "relay",
    ]


@pytest.mark.parametrize("cancel", [False, True])
async def test_interrupted_verification_drains_probes(
    clock: FakeTime, enabled: bool, cancel: bool
) -> None:
    plex = Plex(A)
    started, cleaned = asyncio.Event(), asyncio.Event()

    async def stall(host: str) -> httpx.Response:
        clock.now += 4
        started.set()
        if not cancel:
            timeout = source_timeout.get()
            assert timeout is not None
            timeout.reschedule(asyncio.get_running_loop().time())
        try:
            await asyncio.Event().wait()
        finally:
            await asyncio.sleep(0)
            cleaned.set()
        raise AssertionError("unreachable")

    plex.probe = stall
    service = PlexCatalogService(plex.client(), None, Cache())
    async with asyncio.timeout(2):
        with row(enabled, total=4, verify=4):
            task = asyncio.create_task(service.continue_watching(1, TOKEN))
            await started.wait()
            if cancel:
                task.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await task
            else:
                assert await task == []
    assert cleaned.is_set()
    assert plex.probes() == ["local-a"]
    assert not any(path.startswith("/hubs") for _, path in plex.calls)


@pytest.mark.parametrize(
    "mode,fetch,metadata,elapsed",
    [
        ("plex", 2, 1, 3),
        ("jellyfin", 3, 4, 7),
        ("mixed", 5, 8, 10),
        ("failed_activity", 5, 4, 6),
        ("empty", 3, 0, 3),
    ],
)
async def test_independent_source_maxima_and_one_merged_resolution(
    clock: FakeTime, enabled: bool, mode: str, fetch: int, metadata: int, elapsed: int
) -> None:
    use_plex = mode in ("plex", "mixed", "failed_activity")
    use_jellyfin = mode != "plex"
    mapping, release = asyncio.Event(), asyncio.Event()
    calls: list[str] = []

    class Media(FakePlex):
        async def continue_watching(self, server: PlexServer) -> list[PlexPmsItem]:
            calls.append("hub")
            clock.now += 2
            return [_item(last_viewed_at=10, view_offset=25, duration=100)]

        async def metadata(self, server: PlexServer, rating_key: int | str) -> PlexPmsItem:
            calls.append("metadata")
            mapping.set()
            if use_jellyfin:
                await release.wait()
            clock.now += 1
            return _item(1)

    async def respond(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        rows: list[dict[str, object]] = []
        if path == "/Items" and "Filters" in request.url.params:
            calls.append("activity")
            if use_plex:
                await mapping.wait()
            clock.now += 3
            if mode == "failed_activity":
                return httpx.Response(503)
            rows = [item(Type="Episode", SeriesId=SERIES)]
        elif path == "/Items":
            calls.append("series")
            clock.now += 4
            rows = [item(2, Id=SERIES, Type="Series")]
        else:
            calls.append(path)
            if path == "/Shows/NextUp" and mode != "empty":
                rows = [item(Type="Episode", SeriesId=SERIES, ParentIndexNumber=1, IndexNumber=2)]
        return httpx.Response(200, json={"Items": rows, "TotalRecordCount": len(rows)})

    class Catalog(FakeCatalog):
        async def detail(self, media_type: MediaType, tmdb_id: int) -> MediaDetail:
            if not self.calls:
                clock.now += 6
            return await super().detail(media_type, tmdb_id)

    expected_calls: list[str] = []
    expected: list[tuple[str, int, int | None, str | None]] = []
    sources: list[Callable[[], Awaitable[list[ResumeCandidate]]]] = []
    catalog = Catalog()
    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as http:
        if use_plex:
            plex = _service(Media())
            sources.append(lambda: plex.resume_candidates(TOKEN))
            expected_calls.extend(["hub", "metadata"])
            expected.append(("movie", 1, 25, None))
        if use_jellyfin:
            jellyfin = JellyfinClient(http, "http://jellyfin", KEY, "device")

            async def jellyfin_source() -> list[ResumeCandidate]:
                try:
                    return await resume_candidates(jellyfin, USER_ID)
                finally:
                    # Advance Plex's clock only after the Jellyfin batch has unwound.
                    release.set()

            sources.append(jellyfin_source)
            expected_calls.extend(["/UserItems/Resume", "/Shows/NextUp", "activity"])
            if mode in ("mixed", "jellyfin"):
                expected_calls.append("series")
                expected.insert(0, ("tv", 2, None, "S1 E2"))
        resolve = 6 if expected else 0
        async with asyncio.timeout(2):
            with row(
                enabled, total=elapsed + resolve, fetch=fetch, metadata=metadata, resolve=resolve
            ):
                result = await continue_watching(Cache(), cast(CatalogService, catalog), 1, sources)
    assert sorted(calls) == sorted(expected_calls)
    assert catalog.calls == [(media, key) for media, key, _, _ in expected]
    assert [(r.media_type, r.id, r.progress_percent, r.context) for r in result] == expected


async def test_only_refresh_owner_records_details_after_expiry(
    clock: FakeTime, enabled: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    cache_clock = FakeTime()
    monkeypatch.setattr("tasterr.cache.time", cache_clock)
    plex = Plex(A)

    async def probe(host: str) -> httpx.Response:
        clock.now += 2
        return _identity(MACHINE)

    async def read(request: httpx.Request) -> httpx.Response:
        clock.now += 3
        movie = _item(1, last_viewed_at=10, view_offset=25, duration=100)
        hub = {"Metadata": [movie.model_dump(by_alias=True)]}
        return httpx.Response(200, json={"MediaContainer": {"Hub": [hub]}})

    plex.probe, plex.read = probe, read
    catalog = FakeCatalog()
    service = PlexCatalogService(plex.client(), cast(CatalogService, catalog), Cache())

    async def request(*, refresh: bool, elapsed: int) -> list[MediaSummary]:
        with row(enabled, total=elapsed, verify=2 if refresh else 0, fetch=3 if refresh else 0):
            return await service.continue_watching(1, TOKEN)

    first = await request(refresh=True, elapsed=5)
    assert [entry.id for entry in first] == [1]
    cache_clock.now += CONTINUE_CACHE_OPTS.ttl - 1
    assert await request(refresh=False, elapsed=0) == first
    cache_clock.now += 1
    owner, waiter = await asyncio.gather(
        request(refresh=True, elapsed=5), request(refresh=False, elapsed=5)
    )
    assert owner == waiter == first
    assert catalog.calls == [("movie", 1)] * 2
    assert [path for _, path in plex.calls] == [
        "/api/v2/user",
        "/api/v2/resources",
        "/identity",
        "/hubs/continueWatching",
    ] * 2
