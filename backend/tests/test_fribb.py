import asyncio
import gzip
import json

import httpx
import pytest

from tasterr.clients import fribb
from tasterr.clients.fribb import FribbClient

ROWS = [{"mal_id": 1, "themoviedb_id": {"tv": 20}}]


async def test_typed_index_and_conflicts() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        assert request.method == "GET" and str(request.url) == fribb.BASE
        assert request.extensions["timeout"]["read"] == 10
        assert "cookie" not in request.headers and "authorization" not in request.headers
        return httpx.Response(
            200,
            json=[
                *ROWS,
                {"mal_id": 1, "themoviedb_id": {"tv": [20, 20]}},
                {"mal_id": 2, "themoviedb_id": {"movie": [30]}},
                {"mal_id": 3, "themoviedb_id": {"movie": [40, 41]}},
                {"mal_id": 4, "themoviedb_id": {"tv": 50, "movie": 50}},
                {"mal_id": 5, "themoviedb_id": {"tv": 20}},
                {"mal_id": 5, "themoviedb_id": {"movie": 20}},
                {"mal_id": 5, "themoviedb_id": {"movie": 20}},
                {"mal_id": 6, "tvdb_id": 60, "season": {"tmdb": 1}},
                {"anidb_id": 1, "themoviedb_id": {"tv": 60}},
            ],
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = FribbClient(http)
        index = await client.index()
        assert index == {1: ("tv", 20), 2: ("movie", 30), 3: None, 4: None, 5: None}
        assert await client.index() is index
        assert calls == 1


@pytest.mark.parametrize(
    "target",
    [
        None,
        20,
        [20],
        {},
        {"other": 20},
        {"tv": []},
        {"tv": 20, "movie": None},
        {"movie": [20, False]},
        {"tv": True},
        {"tv": 20.0},
        {"tv": "20"},
        {"tv": 0},
        {"tv": 2_147_483_648},
    ],
)
async def test_malformed_declaration_blocks_otherwise_valid_target(target: object) -> None:
    rows = [{"mal_id": 1, "themoviedb_id": target}, *ROWS]
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json=rows))
    async with httpx.AsyncClient(transport=transport) as http:
        assert await FribbClient(http).index() == {1: None}


async def test_readers_leave_one_refresh_running(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    assert fribb.READER_SECONDS == 3
    monkeypatch.setattr(fribb, "READER_SECONDS", 0.02)
    started = asyncio.Event()
    finish = asyncio.Event()
    calls = 0

    async def handler(_: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        started.set()
        await finish.wait()
        return httpx.Response(200, json=ROWS)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = FribbClient(http)
        disconnected = asyncio.create_task(client.index())
        await started.wait()
        disconnected.cancel()
        with pytest.raises(asyncio.CancelledError):
            await disconnected
        assert await client.index() is None
        finish.set()
        monkeypatch.setattr(fribb, "READER_SECONDS", 3)
        assert await client.index() == {1: ("tv", 20)}
        assert calls == 1 and not caplog.records


async def test_shared_failure_cooldown_and_recovery(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    now = 0
    monkeypatch.setattr(fribb, "monotonic", lambda: now)
    calls = 0

    def handler(_: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(503, text="sensitive body")
        return httpx.Response(200, json=ROWS)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = FribbClient(http)
        assert await asyncio.gather(client.index(), client.index()) == [None, None]
        now = 299
        assert await client.index() is None
        assert calls == 1
        assert caplog.messages == ["Fribb refresh failed"]
        now = 300
        assert await client.index() == {1: ("tv", 20)}
        assert calls == 2


@pytest.mark.parametrize("invalid", [{}, [], [{}], [None], [{"mal_id": True}], [{"mal_id": "1"}]])
async def test_failed_refresh_preserves_only_eligible_data(
    monkeypatch: pytest.MonkeyPatch, invalid: object
) -> None:
    now = 0
    monkeypatch.setattr(fribb, "monotonic", lambda: now)
    calls = 0

    def handler(_: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, json=ROWS if calls == 1 else invalid)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = FribbClient(http)
        first = await client.index()
        assert first == {1: ("tv", 20)}
        now = 86400 - 1
        assert await client.index() is first and calls == 1
        now += 1
        assert await client.index() is first and calls == 2
        now = 8 * 86400 - 1
        assert await client.index() is first and calls == 3
        now += 1
        assert await client.index() is None and calls == 3


async def test_redirect_and_decoded_size_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    assert fribb.MAX_RESPONSE_BYTES == 16 * 1024 * 1024
    data = gzip.compress(json.dumps(ROWS).encode() + b" " * 500)
    monkeypatch.setattr(fribb, "MAX_RESPONSE_BYTES", len(data))
    calls = 0

    def handler(_: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(302, headers={"location": "https://other.invalid/"})
        return httpx.Response(200, content=data, headers={"content-encoding": "gzip"})

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(handler), follow_redirects=True
    ) as http:
        assert await FribbClient(http).index() is None
        assert calls == 1
        assert await FribbClient(http).index() is None
        assert calls == 2


@pytest.mark.parametrize("shutdown", [True, False])
async def test_refresh_cancelled_on_shutdown_or_deadline(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, shutdown: bool
) -> None:
    assert fribb.REFRESH_SECONDS == 30
    if not shutdown:
        monkeypatch.setattr(fribb, "REFRESH_SECONDS", 0.02)
    started = asyncio.Event()
    cancelled = asyncio.Event()

    async def handler(_: httpx.Request) -> httpx.Response:
        started.set()
        try:
            await asyncio.Event().wait()
        finally:
            cancelled.set()
        return httpx.Response(200, json=ROWS)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = FribbClient(http)
        reader = asyncio.create_task(client.index())
        await started.wait()
        if shutdown:
            await client.close()
            assert cancelled.is_set() and not http.is_closed
            with pytest.raises(asyncio.CancelledError):
                await reader
            assert not caplog.records
        else:
            assert await reader is None and cancelled.is_set()
            assert await client.index() is None
            assert caplog.messages == ["Fribb refresh failed"]
