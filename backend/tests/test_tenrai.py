"""Tenrai seasons: complete pagination, normalization, cooldowns (invented fixtures)."""

import asyncio
import gzip
import logging
from collections.abc import AsyncGenerator, Awaitable, Callable
from itertools import pairwise

import httpx
import pytest

import tasterr.cache as cache_mod
from tasterr.clients import tenrai
from tasterr.clients.errors import UpstreamUnavailable
from tasterr.clients.http import create_http_client
from tasterr.clients.tenrai import AnimeEntry, TenraiClient

Reply = httpx.Response | Exception
Handler = Callable[[httpx.Request], Reply | Awaitable[Reply]]
HOUR = 60 * 60


class FakeTime:
    def __init__(self) -> None:
        self.now = 1000.0

    def monotonic(self) -> float:
        return self.now


class FakeTenrai:
    """Answers from `reply`, recording every request that reached the transport."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.reply: Handler = lambda _: season_page([])

    async def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        result = self.reply(request)
        if isinstance(result, Awaitable):
            result = await result
        if isinstance(result, Exception):
            raise result
        return result


def anime(mal_id: int, **fields: object) -> dict[str, object]:
    return {"mal_id": mal_id, "title": f"Title {mal_id}", "type": "TV", **fields}


def season_page(
    rows: list[dict[str, object]], *, total: object = None, more: bool = False, **paging: object
) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "pagination": {
                "has_next_page": more,
                "items": {"total": len(rows) if total is None else total},
                **paging,
            },
            "data": rows,
        },
    )


def paged(*pages: list[dict[str, object]], total: int | None = None) -> Handler:
    count = sum(map(len, pages)) if total is None else total

    def reply(request: httpx.Request) -> httpx.Response:
        number = int(request.url.params["page"])
        return season_page(pages[number - 1], total=count, more=number < len(pages))

    return reply


def inventory_page(data: object, *, more: bool = False) -> httpx.Response:
    return httpx.Response(200, json={"pagination": {"has_next_page": more}, "data": data})


@pytest.fixture
def upstream() -> FakeTenrai:
    return FakeTenrai()


@pytest.fixture
async def client(
    upstream: FakeTenrai, monkeypatch: pytest.MonkeyPatch
) -> AsyncGenerator[TenraiClient]:
    monkeypatch.setattr(tenrai, "CALL_GAP_SECONDS", 0.0)
    async with create_http_client(httpx.MockTransport(upstream)) as http:
        yield TenraiClient(http)


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> FakeTime:
    fake = FakeTime()
    monkeypatch.setattr(cache_mod, "time", fake)
    monkeypatch.setattr(tenrai, "time", fake)
    return fake


async def only(client: TenraiClient, upstream: FakeTenrai, **fields: object) -> AnimeEntry:
    upstream.reply = lambda _: season_page([anime(1, **fields)])
    (entry,) = await client.season(2025, "winter")
    return entry


# --- inventory ---------------------------------------------------------------


async def test_inventory_is_lowercase_ordered_and_cached(
    client: TenraiClient, upstream: FakeTenrai
) -> None:
    upstream.reply = lambda _: inventory_page(
        [{"year": 2025, "seasons": ["Fall", "winter"]}, {"year": 2024, "seasons": ["summer"]}]
    )
    expected = [(2024, "summer"), (2025, "winter"), (2025, "fall")]
    assert await client.inventory() == expected
    assert await client.inventory() == expected
    assert [str(r.url) for r in upstream.requests] == ["https://api.tenrai.org/v1/seasons"]


@pytest.mark.parametrize(
    "reply",
    [
        inventory_page([{"year": 2025, "seasons": ["winter"]}], more=True),
        httpx.Response(
            200,
            json={
                "pagination": {"has_next_page": False, "current_page": 1, "last_visible_page": 2},
                "data": [],
            },
        ),
        httpx.Response(
            200, json={"pagination": {"has_next_page": False, "current_page": 2}, "data": []}
        ),
        inventory_page([{"year": 2025, "seasons": ["monsoon"]}]),
        inventory_page([{"year": True, "seasons": ["winter"]}]),
        httpx.Response(200, json={"data": []}),
        httpx.Response(200, content=b"<html>"),
    ],
)
async def test_incomplete_inventory_never_replaces_complete(
    client: TenraiClient, upstream: FakeTenrai, clock: FakeTime, reply: httpx.Response
) -> None:
    upstream.reply = lambda _: inventory_page([{"year": 2024, "seasons": ["fall"]}])
    await client.inventory()
    clock.now += 7 * HOUR
    upstream.reply = lambda _: reply
    assert await client.inventory() == [(2024, "fall")]
    assert len(upstream.requests) == 2
    clock.now += 24 * HOUR
    with pytest.raises(UpstreamUnavailable):
        await client.inventory()


# --- pagination --------------------------------------------------------------


async def test_pages_use_stable_id_order_and_rank_globally(
    client: TenraiClient, upstream: FakeTenrai
) -> None:
    upstream.reply = paged(
        [anime(1, members=50), anime(2, members=None), anime(3, members=0)],
        [anime(4, members=900), anime(5, members=50)],
    )
    entries = await client.season(2025, "winter")
    assert [e.mal_id for e in entries] == [4, 1, 5, 3, 2]
    assert [r.url.path for r in upstream.requests] == ["/v1/seasons/2025/winter"] * 2
    assert [dict(r.url.params) for r in upstream.requests] == [
        {
            "continuing": "true",
            "order_by": "mal_id",
            "sort": "asc",
            "limit": "100",
            "page": page,
        }
        for page in ("1", "2")
    ]


async def test_reconciled_duplicate_keeps_first_and_parts_stay_separate(
    client: TenraiClient, upstream: FakeTenrai
) -> None:
    upstream.reply = paged(
        [anime(1, title="Lantern", members=5), anime(2, members=4)],
        [anime(2, title="Repeat", members=99), anime(3, title="Lantern Part 2", members=9)],
        total=3,
    )
    entries = await client.season(2025, "winter")
    assert [(e.mal_id, e.title) for e in entries] == [
        (3, "Lantern Part 2"),
        (1, "Lantern"),
        (2, "Title 2"),
    ]


async def test_explicit_duplicate_vetoes_either_order_before_caching(
    client: TenraiClient, upstream: FakeTenrai
) -> None:
    upstream.reply = paged(
        [anime(1), anime(2, rating="Rx"), anime(3), anime(4)],
        [
            anime(1, genres=[{"name": "Hentai"}]),
            anime(2),
            anime(3, explicit_genres=[{"name": "Erotica"}]),
        ],
        total=4,
    )
    for _ in range(2):
        assert [entry.mal_id for entry in await client.season(2025, "winter")] == [4]
    assert len(upstream.requests) == 2


async def test_count_is_reconciled_before_exclusions(
    client: TenraiClient, upstream: FakeTenrai
) -> None:
    rows = [anime(i, type="Music" if i <= 12 else "TV") for i in range(1, 201)]
    upstream.reply = paged(rows[:100], rows[100:])
    assert len(await client.season(2025, "winter")) == 188


def _changing_total(request: httpx.Request) -> httpx.Response:
    first = request.url.params["page"] == "1"
    return season_page([anime(1 if first else 2)], total=2 if first else 3, more=first)


def _changing_last_page(request: httpx.Request) -> httpx.Response:
    first = request.url.params["page"] == "1"
    return season_page(
        [anime(1 if first else 2)], total=2, more=first, last_visible_page=3 if first else 2
    )


UNRECONCILED: list[Handler] = [
    # 200 advertised, 199 distinct: a repeat masks a missing title.
    paged([anime(i) for i in range(1, 101)], [anime(i) for i in range(100, 200)]),
    # Upstream ignores the page number.
    lambda r: season_page([anime(1)], total=2, more=r.url.params["page"] == "1"),
    _changing_total,
    _changing_last_page,
    lambda _: season_page([anime(1)], current_page=2),
    lambda _: season_page([anime(1)], current_page=True),
    lambda _: season_page([anime(1)], last_visible_page=2),
    lambda _: season_page([anime(1)], last_visible_page=0),
    lambda _: season_page([anime(1)], last_visible_page="1"),
    lambda _: httpx.Response(200, json={"pagination": {"has_next_page": False}, "data": []}),
    lambda _: season_page([], total=-1),
    lambda _: season_page([anime(1)], total=True),
    lambda _: season_page([anime(1)], total="1"),
    lambda _: season_page([anime(0)]),
    lambda _: season_page([{**anime(1), "mal_id": True}]),
]


@pytest.mark.parametrize("reply", UNRECONCILED)
async def test_unreconciled_season_serves_stale_or_fails(
    client: TenraiClient, upstream: FakeTenrai, clock: FakeTime, reply: Handler
) -> None:
    upstream.reply = lambda _: season_page([anime(7)])
    await client.season(2025, "winter")
    upstream.reply = reply
    with pytest.raises(UpstreamUnavailable):
        await client.season(2025, "spring")
    clock.now += 7 * HOUR
    assert [e.mal_id for e in await client.season(2025, "winter")] == [7]


async def test_total_past_page_budget_stops_on_first_page(
    client: TenraiClient, upstream: FakeTenrai
) -> None:
    upstream.reply = lambda _: season_page([anime(1)], total=2001, more=True)
    with pytest.raises(UpstreamUnavailable):
        await client.season(2025, "winter")
    assert len(upstream.requests) == 1


async def test_empty_published_season(client: TenraiClient) -> None:
    assert await client.season(2025, "winter") == []


async def test_next_flag_cannot_override_declared_last_page(
    client: TenraiClient, upstream: FakeTenrai
) -> None:
    upstream.reply = lambda _: season_page([anime(1)], more=True, last_visible_page=1)
    with pytest.raises(UpstreamUnavailable):
        await client.season(2025, "winter")
    assert len(upstream.requests) == 1


async def test_numbered_pages_reconcile_before_duplicate_veto(
    client: TenraiClient, upstream: FakeTenrai
) -> None:
    def reply(request: httpx.Request) -> httpx.Response:
        number = int(request.url.params["page"])
        return season_page(
            [anime(1, rating="Rx" if number == 2 else None)],
            current_page=number,
            last_visible_page=2,
            more=number == 1,
        )

    upstream.reply = reply
    assert await client.season(2025, "winter") == []
    assert len(upstream.requests) == 2


@pytest.mark.parametrize("final", [True, False])
async def test_twentieth_page_must_be_final(
    client: TenraiClient, upstream: FakeTenrai, final: bool
) -> None:
    pages = [[anime(i)] for i in range(1, 21 if final else 22)]
    upstream.reply = paged(*pages)
    if final:
        assert len(await client.season(2025, "winter")) == 20
    else:
        with pytest.raises(UpstreamUnavailable):
            await client.season(2025, "winter")
    assert len(upstream.requests) == 20


# --- normalization -----------------------------------------------------------


async def test_format_and_explicit_exclusions(client: TenraiClient, upstream: FakeTenrai) -> None:
    def named(name: str) -> list[dict[str, object]]:
        return [{"mal_id": 9, "name": name}]

    formats = ["TV", "Movie", "ONA", "OVA", "Special", "TV Special"]
    excluded = [
        anime(20, type="Music"),
        anime(21, type="CM"),
        anime(22, type="PV"),
        anime(23, type=None),
        anime(24, rating="Rx - Hentai"),
        anime(25, genres=named("Hentai")),
        anime(26, genres=named("Erotica")),
        anime(27, explicit_genres=named("Hentai")),
        anime(28, explicit_genres=named("Erotica")),
    ]
    kept = [
        *(anime(i, type=kind) for i, kind in enumerate(formats, start=1)),
        anime(10, rating="R+ - Mild Nudity", genres=named("Ecchi")),
        anime(11, type="Movie", rating=None),
    ]
    upstream.reply = lambda _: season_page([*kept, *excluded])
    entries = await client.season(2025, "winter")
    assert [e.mal_id for e in entries] == [1, 2, 3, 4, 5, 6, 10, 11]
    assert [e.format for e in entries[:6]] == formats


@pytest.mark.parametrize(
    "fields,continuing",
    [
        ({"year": 2024, "season": "fall"}, True),
        ({"year": 0, "season": "fall"}, False),
        ({"year": 999, "season": "fall"}, False),
        ({"year": 10000, "season": "fall"}, False),
        ({"year": 2025, "season": "winter"}, False),
        # First aired in December but assigned to Winter by MAL.
        ({"year": 2025, "season": "winter", "aired": {"from": "2024-12-28"}}, False),
        ({"year": None, "season": None, "aired": {"from": "2019-01-01"}}, False),
        ({"year": 2024, "season": None}, False),
        ({"year": 2024, "season": "fall", "type": "ONA"}, False),
    ],
)
async def test_continuing_follows_mal_premiere_quarter(
    client: TenraiClient, upstream: FakeTenrai, fields: dict[str, object], continuing: bool
) -> None:
    assert (await only(client, upstream, **fields)).continuing is continuing


async def test_december_premiere_continues_into_spring(
    client: TenraiClient, upstream: FakeTenrai
) -> None:
    row = anime(1, year=2025, season="winter", aired={"from": "2024-12-28T00:00:00+00:00"})
    upstream.reply = lambda _: season_page([row])
    (entry,) = await client.season(2025, "spring")
    assert entry.continuing and entry.start_year == 2024


async def test_titles_statistics_and_missing_fields(
    client: TenraiClient, upstream: FakeTenrai
) -> None:
    upstream.reply = lambda _: season_page(
        [
            anime(
                1,
                title="Tourou",
                title_english="Lantern",
                title_japanese="灯籠",
                episodes=12,
                members=0,
                score=8,
                synopsis="dropped",
            ),
            anime(2, title_english=" ", title_japanese=""),
        ]
    )
    full, bare = await client.season(2025, "winter")
    assert full == AnimeEntry(1, "Lantern", "Tourou", "灯籠", "TV", 12, None, False, 0, 8.0, None)
    assert bare == AnimeEntry(
        2, "Title 2", "Title 2", None, "TV", None, None, False, None, None, None
    )


@pytest.mark.parametrize(
    "start,year",
    [
        ("2027", 2027),
        ("2027-04", 2027),
        ("2027-04-01", 2027),
        ("2027-04-01T00:00:00+00:00", 2027),
        ("20271", None),
        ("2027-invalid", None),
        ("2027-13", None),
        ("2027-02-29", None),
        ("2027-04-01T25:00:00Z", None),
    ],
)
async def test_start_year_uses_partial_dates(
    client: TenraiClient, upstream: FakeTenrai, start: str, year: int | None
) -> None:
    assert (await only(client, upstream, aired={"from": start})).start_year == year


async def test_blank_titles_cannot_produce_empty_search(
    client: TenraiClient, upstream: FakeTenrai
) -> None:
    assert (await only(client, upstream, title="  ", title_english=" Name ")).title == "Name"
    upstream.reply = lambda _: season_page([anime(2, title="  ", title_english=" ")])
    with pytest.raises(UpstreamUnavailable):
        await client.season(2025, "spring")


CDN = "https://cdn.myanimelist.net/images/anime"


@pytest.mark.parametrize(
    "url,valid",
    [
        (f"{CDN}/4/19644.jpg", True),
        (f"{CDN}/4/19644l.webp", True),
        (f"{CDN}/4/19644.svg", False),
        (f"{CDN}/4/19644.jpg?s=1", False),
        (f"{CDN}/4/19644.jpg#x", False),
        (f"{CDN}/4/19644.jpg\n", False),
        (f"{CDN}/../4/19644.jpg", False),
        (f"{CDN}/٤/19644.jpg", False),
        ("https://cdn.myanimelist.net/images/manga/4/19644.jpg", False),
        ("http://cdn.myanimelist.net/images/anime/4/19644.jpg", False),
        ("https://cdn.myanimelist.net:443/images/anime/4/19644.jpg", False),
        ("https://user@cdn.myanimelist.net/images/anime/4/19644.jpg", False),
        ("https://cdn.myanimelist.net.invalid/images/anime/4/19644.jpg", False),
        ("https://poster.invalid/images/anime/4/19644.jpg", False),
        ("javascript:alert(1)", False),
    ],
)
async def test_poster_urls_are_exact(
    client: TenraiClient, upstream: FakeTenrai, url: str, valid: bool
) -> None:
    entry = await only(client, upstream, images={"jpg": {"image_url": url}})
    assert entry.poster_url == (url if valid else None)


async def test_poster_prefers_valid_large_image(client: TenraiClient, upstream: FakeTenrai) -> None:
    jpg = {"image_url": f"{CDN}/4/1.jpg", "large_image_url": f"{CDN}/4/1l.jpg"}
    assert (await only(client, upstream, images={"jpg": jpg})).poster_url == f"{CDN}/4/1l.jpg"


# --- failures, cooldowns and budgets -----------------------------------------


@pytest.mark.parametrize("status", [403, 429, 503])
async def test_throttle_suppresses_every_key(
    client: TenraiClient,
    upstream: FakeTenrai,
    clock: FakeTime,
    caplog: pytest.LogCaptureFixture,
    status: int,
) -> None:
    upstream.reply = lambda _: season_page([anime(1)])
    await client.season(2025, "winter")
    clock.now += 7 * HOUR
    upstream.reply = lambda _: httpx.Response(
        status, headers={"Retry-After": "120"}, text="sentinel-body"
    )
    assert len(await client.season(2025, "winter")) == 1
    for _ in range(3):
        assert len(await client.season(2025, "winter")) == 1
        with pytest.raises(UpstreamUnavailable):
            await client.season(2025, "spring")
        with pytest.raises(UpstreamUnavailable):
            await client.inventory()
    assert len(upstream.requests) == 2
    assert [r.getMessage() for r in caplog.records if r.levelno >= logging.WARNING] == [
        "tenrai: load throttled"
    ]
    clock.now += 119
    with pytest.raises(UpstreamUnavailable):
        await client.season(2025, "spring")
    clock.now += 1
    upstream.reply = lambda _: season_page([anime(2)])
    assert len(await client.season(2025, "spring")) == 1


@pytest.mark.parametrize(
    "header,seconds",
    [
        (None, 60),
        ("soon", 60),
        ("-5", 60),
        ("1.5", 60),
        ("9" * 400, 60),
        ("9" * 5000, 60),
        ("0", 1),
        ("5", 5),
        ("86401", 86_401),
        ("999999", 999_999),
    ],
)
async def test_retry_after_honors_full_delay_or_falls_back(
    client: TenraiClient, upstream: FakeTenrai, clock: FakeTime, header: str | None, seconds: int
) -> None:
    headers = {} if header is None else {"Retry-After": header}
    upstream.reply = lambda _: httpx.Response(429, headers=headers)
    with pytest.raises(UpstreamUnavailable):
        await client.inventory()
    clock.now += seconds - 0.5
    with pytest.raises(UpstreamUnavailable):
        await client.season(2025, "winter")
    assert len(upstream.requests) == 1
    clock.now += 0.5
    with pytest.raises(UpstreamUnavailable):
        await client.season(2025, "winter")
    assert len(upstream.requests) == 2


async def test_loads_queued_behind_a_throttle_finish_without_calling(
    client: TenraiClient, upstream: FakeTenrai, caplog: pytest.LogCaptureFixture
) -> None:
    started, release = asyncio.Event(), asyncio.Event()

    async def reply(_: httpx.Request) -> httpx.Response:
        started.set()
        await release.wait()
        return httpx.Response(429, headers={"Retry-After": "3600"})

    upstream.reply = reply
    first = asyncio.create_task(client.inventory())
    await started.wait()
    queued = [asyncio.create_task(client.season(2025, s)) for s in ("winter", "spring")]
    await asyncio.sleep(0.01)
    release.set()
    async with asyncio.timeout(1):
        for task in (first, *queued):
            with pytest.raises(UpstreamUnavailable):
                await task
    assert len(upstream.requests) == 1
    assert len(caplog.records) == 1


@pytest.mark.parametrize(
    "reply",
    [
        httpx.Response(500, text="sentinel-body"),
        httpx.Response(404),
        httpx.Response(302, headers={"Location": "https://redirect.invalid/"}),
        httpx.ConnectError("sentinel-url"),
        httpx.Response(200, content=b" " * (tenrai.MAX_RESPONSE_BYTES + 1)),
        httpx.Response(
            200,
            headers={"Content-Encoding": "gzip"},
            content=gzip.compress(b" " * (tenrai.MAX_RESPONSE_BYTES + 1)),
        ),
    ],
)
async def test_other_failures_cool_down_one_key_with_one_redacted_warning(
    client: TenraiClient,
    upstream: FakeTenrai,
    clock: FakeTime,
    caplog: pytest.LogCaptureFixture,
    reply: Reply,
) -> None:
    upstream.reply = lambda _: reply
    for _ in range(3):
        with pytest.raises(UpstreamUnavailable):
            await client.season(2025, "winter")
    assert len(upstream.requests) == 1  # no retry, no followed redirect
    warnings = [r for r in caplog.records if r.levelno >= logging.WARNING]
    assert [r.getMessage() for r in warnings] == ["tenrai: load failed"]
    assert warnings[0].exc_info is None
    upstream.reply = lambda _: season_page([])
    assert await client.season(2025, "spring") == []  # other keys stay usable
    clock.now += 30
    assert await client.season(2025, "winter") == []


async def test_later_page_failure_keeps_last_complete_season(
    client: TenraiClient, upstream: FakeTenrai, clock: FakeTime
) -> None:
    upstream.reply = lambda _: season_page([anime(1)])
    await client.season(2025, "winter")
    clock.now += 7 * HOUR
    upstream.reply = lambda r: (
        season_page([anime(2)], total=2, more=True)
        if r.url.params["page"] == "1"
        else httpx.ReadTimeout("slow")
    )
    assert [e.mal_id for e in await client.season(2025, "winter")] == [1]
    clock.now += 24 * HOUR
    with pytest.raises(UpstreamUnavailable):
        await client.season(2025, "winter")


async def test_load_budget_includes_queue_time(
    client: TenraiClient,
    upstream: FakeTenrai,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    started = asyncio.Event()

    async def hang(_: httpx.Request) -> httpx.Response:
        started.set()
        await asyncio.Event().wait()
        raise AssertionError

    upstream.reply = hang
    first = asyncio.create_task(client.inventory())
    await started.wait()
    monkeypatch.setattr(tenrai, "LOAD_SECONDS", 0.05)
    with pytest.raises(UpstreamUnavailable):
        await client.season(2025, "winter")
    assert len(upstream.requests) == 1  # it expired while queued for the page slot
    assert len(caplog.records) == 1
    first.cancel()
    with pytest.raises(asyncio.CancelledError):
        await first


async def test_cancelled_match_does_not_reset_waiting_listing_budget(
    client: TenraiClient, upstream: FakeTenrai, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(tenrai, "LOAD_SECONDS", 0.3)
    started = asyncio.Event()

    async def slow(_: httpx.Request) -> httpx.Response:
        if not started.is_set():
            started.set()
            await asyncio.Event().wait()
        await asyncio.sleep(0.2)
        return season_page([anime(1)])

    upstream.reply = slow
    match = asyncio.create_task(client.season(2025, "winter"))
    await started.wait()
    asyncio.get_running_loop().call_later(0.18, match.cancel)
    with pytest.raises(UpstreamUnavailable):
        await client.season(2025, "winter")
    assert match.cancelled()
    assert len(upstream.requests) == 2


async def test_reader_cancellation_does_not_start_a_cooldown(
    client: TenraiClient, upstream: FakeTenrai, caplog: pytest.LogCaptureFixture
) -> None:
    started = asyncio.Event()

    async def hang(_: httpx.Request) -> httpx.Response:
        started.set()
        await asyncio.Event().wait()
        raise AssertionError

    upstream.reply = hang
    reader = asyncio.create_task(client.season(2025, "winter"))
    await started.wait()
    reader.cancel()
    with pytest.raises(asyncio.CancelledError):
        await reader
    upstream.reply = lambda _: season_page([anime(1)])
    assert len(await client.season(2025, "winter")) == 1
    assert caplog.records == []


async def test_calls_are_single_flight_serialized_and_spaced(
    client: TenraiClient, upstream: FakeTenrai, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(tenrai, "CALL_GAP_SECONDS", 0.05)
    loop = asyncio.get_running_loop()
    spans: list[tuple[float, float]] = []

    async def reply(request: httpx.Request) -> httpx.Response:
        start = loop.time()
        await asyncio.sleep(0.01)
        spans.append((start, loop.time()))
        number = int(request.url.params["page"])
        return season_page([anime(number)], total=2, more=number == 1)

    upstream.reply = reply
    await asyncio.gather(*(client.season(2025, s) for s in ("winter", "winter", "spring")))
    assert len(spans) == 4
    # Allow for coarse event-loop clocks.
    assert all(b[0] - a[1] >= 0.04 for a, b in pairwise(spans))
