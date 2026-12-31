"""Offline route discovery, primary outcomes and link lifetime."""

# pyright: reportPrivateUsage=false
import asyncio
import re
from collections.abc import Awaitable, Callable
from datetime import datetime
from types import SimpleNamespace

import httpx
import pytest
from tests.test_clients_plex import CLIENT_ID, _identity, _resource

from tasterr.cache import Cache
from tasterr.catalog.plex import PlexCatalogService
from tasterr.clients.errors import UpstreamUnavailable
from tasterr.clients.plex import PlexCloudAccount, PlexMediaClient, PlexResource, PlexServer
from tasterr.clients.plex_probes import Candidate, choose_route
from tasterr.plex_routes import PlexAttempt, PlexHint, PlexRoutes

LINKED = datetime(2026, 1, 1)
TOKEN = "cloud-token"
MACHINE = "private-machine"
SECRET = "installation-secret"
A = "https://local-a.plex.direct:32400"
B = "https://local-b.plex.direct:32400"
REMOTE = "https://direct.plex.direct:32400"
RELAY = "https://relay.plex.direct:443"


class Plex:
    def __init__(self, *urls: str, capacity: int = 8) -> None:
        self.routes = PlexRoutes(maxsize=capacity)
        self.resources = [_resource(MACHINE, *urls)]
        self.calls: list[tuple[str, str]] = []
        self.bad: set[str] = set()
        self.probe: Callable[[str], Awaitable[httpx.Response]] | None = None
        self.read: Callable[[httpx.Request], Awaitable[httpx.Response]] | None = None
        self.http = httpx.AsyncClient(
            transport=httpx.MockTransport(self.handle), follow_redirects=True
        )

    def client(
        self,
        preferred: str | None = None,
        *,
        user: int = 1,
        linked: datetime = LINKED,
        limit: int = 3,
        pin: str | None = None,
        secret: str = SECRET,
    ) -> PlexMediaClient:
        routing = self.routes.bind(user, 2, linked, secret, preferred)
        return PlexMediaClient(
            self.http, CLIENT_ID, routing=routing, max_connection_probes=limit, server_id=pin
        )

    def key(self, url: str, machine: str = MACHINE) -> str:
        return self.routes.bind(1, 2, LINKED, SECRET, None).route_id(machine, url)

    def probes(self) -> list[str]:
        return [host for host, path in self.calls if path == "/identity"]

    async def discover(self, client: PlexMediaClient) -> list[PlexServer]:
        self.calls.clear()
        return await client.servers(TOKEN)

    async def handle(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        host = request.url.host.split(".")[0]
        self.calls.append((host, path))
        if request.url.host == "plex.tv":
            assert request.headers["x-plex-token"] == TOKEN
            if path == "/api/v2/user":
                return httpx.Response(200, json={"id": 42, "username": "member"})
            assert path == "/api/v2/resources"
            return httpx.Response(200, json=self.resources)
        if path == "/identity":
            assert "x-plex-token" not in request.headers
            if self.probe:
                return await self.probe(host)
            return _identity("wrong" if host in self.bad else MACHINE)
        if self.read:
            return await self.read(request)
        assert request.headers["x-plex-token"] == "resource-token"
        if path == "/accounts":
            return httpx.Response(403)
        if path == "/status/sessions/history/all":
            assert request.url.params["accountID"] == "42"
        return httpx.Response(200, json={"MediaContainer": {}})


async def test_ids_normalize_and_deduplicate_but_do_not_identify_a_token(
    caplog: pytest.LogCaptureFixture,
) -> None:
    plex = Plex(
        A.upper() + "/",
        A,
        B,
        A + "?",
        B + "#",
        A.replace("local-a", "a..b"),
        A.replace("local-a", "%2f"),
        A.replace("local-a", "local-a\n"),
    )
    client = plex.client(limit=12)
    deadline = asyncio.get_running_loop().time() + 5
    rows, timed_out = await client.test_routes(TOKEN, deadline)
    assert not timed_out and plex.probes() == ["local-a", "local-b"]
    assert [r.label for r in rows] == ["Server 1, Local 1", "Server 1, Local 2"]
    route = rows[0].route_id
    assert route and re.fullmatch("[a-f0-9]{64}", route)
    binding = plex.routes.bind(1, 2, LINKED, SECRET, None)
    assert route == binding.route_id(MACHINE, A)
    assert route not in (rows[1].route_id, binding.route_id("other", A), binding.server_id(MACHINE))
    assert SECRET not in repr(binding)
    for private in (SECRET, TOKEN, "resource-token", MACHINE, "plex.direct"):
        assert private not in repr(rows) + caplog.text
    assert route not in caplog.text
    plex.resources = [_resource(MACHINE, A, B, access_token="rotated")]
    rotated, _ = await client.test_routes(TOKEN, deadline)
    assert rotated[0].route_id == route
    changed, _ = await plex.client(secret="different").test_routes(TOKEN, deadline)
    assert changed[0].route_id != route
    [server] = await plex.discover(plex.client(route))
    assert server.access_token.get_secret_value() == "rotated"
    assert plex.probes() == ["local-a"]
    await plex.discover(plex.client(changed[0].route_id))
    assert plex.probes() == ["local-a", "local-b"]


async def test_server_identity_ignores_routing_before_and_after_learning() -> None:
    plex = Plex(A)
    client = plex.client(plex.key(A))
    [server] = await plex.discover(client)
    plain = PlexServer(
        base_url=A,
        machine_identifier=MACHINE,
        access_token=server.access_token,
        version="1.2.3",
    )
    servers = {server}
    assert plain in servers and server == plain
    await client.continue_watching(server)
    assert server in servers and plain in servers and hash(server) == hash(plain)
    assert server != plain.model_copy(update={"version": "other"})
    assert repr(server) == repr(plain)
    assert server.model_dump() == plain.model_dump()
    assert plex.key(A) not in server.model_dump_json()


@pytest.mark.parametrize("pinned", [False, True])
async def test_first_valid_owned_row_is_the_only_source_of_routes_and_credentials(
    pinned: bool,
) -> None:
    plex = Plex()
    plex.resources = [
        _resource("z", B),
        _resource("z", REMOTE, owned=True) | {"provides": None},
        _resource("z", REMOTE) | {"owned": 1},
        _resource("z", REMOTE, owned=True, access_token=""),
        _resource("z", REMOTE, owned=True, access_token=" padded"),
        _resource("z", REMOTE, owned=True, access_token="padded "),
        _resource("z", owned=True),
        _resource("z", owned=True) | {"connections": [{"local": True}]},
        _resource("z", "http://bad.plex.direct:32400", owned=True),
        _resource("z", owned=True, access_token="chosen")
        | {"connections": [{}, {"uri": A, "local": True}, {"uri": A}, None]},
        _resource("z", RELAY, owned=True),
        *[_resource(name, f"https://{name}.plex.direct:32400") for name in "dcba"],
    ]

    async def identity(host: str) -> httpx.Response:
        return _identity("z" if host == "local-a" else host)

    plex.probe = identity
    client = plex.client(plex.key("https://d.plex.direct:32400", "d"), pin="z" if pinned else None)
    discovery = await client.discover_servers(TOKEN)
    assert discovery.complete
    assert [s.machine_identifier for s in discovery.servers] == (["z"] if pinned else list("zabc"))
    assert discovery.servers[0].access_token.get_secret_value() == "chosen"
    expected = ["local-a"] if pinned else ["local-a", "a", "b", "c"]
    assert plex.probes() == expected
    plex.calls.clear()
    rows, _ = await client.test_routes(TOKEN, asyncio.get_running_loop().time() + 5)
    assert len(rows) == len(expected) and plex.probes() == expected


@pytest.mark.parametrize(
    "bad",
    [
        *[
            _resource("bad", RELAY, access_token=token)
            for token in ("", "   ", " padded", "padded ", "bad\nvalue", "nonascii-å")
        ],
        {k: v for k, v in _resource("bad", RELAY).items() if k != "accessToken"},
        _resource("bad", RELAY) | {"owned": None},
        _resource("bad", RELAY) | {"owned": 1},
        _resource("bad", RELAY) | {"provides": None},
        _resource("bad", RELAY) | {"provides": ["server"]},
        _resource("bad"),
        _resource("bad") | {"connections": None},
        _resource("bad") | {"connections": [{"local": True}, {"uri": RELAY, "relay": 1}]},
    ],
)
async def test_unusable_resource_keeps_sibling_history_but_prevents_completion(
    bad: dict[str, object],
) -> None:
    plex = Plex(A)
    plex.resources.append(bad)

    async def read(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "local-a.plex.direct"
        assert request.headers["x-plex-token"] == "resource-token"
        if request.url.path == "/accounts":
            return httpx.Response(403)
        row = {"accountID": 42, "viewedAt": 5, "type": "movie", "Guid": [{"id": "tmdb://1"}]}
        return httpx.Response(200, json={"MediaContainer": {"Metadata": [row]}})

    plex.read = read
    service = PlexCatalogService(plex.client(), None, Cache())
    result = await service.history(TOKEN, viewed_after=0, viewed_before=10)
    assert [watch.tmdb_id for watch in result.watches] == [1]
    assert not result.complete
    assert (await plex.client(pin=MACHINE).discover_servers(TOKEN)).complete
    assert not (await plex.client(pin="bad").discover_servers(TOKEN)).complete
    rows, _ = await plex.client().test_routes(TOKEN, asyncio.get_running_loop().time() + 5)
    assert [row.route_id for row in rows] == [plex.key(A)]
    assert plex.probes() == ["local-a"] * 3


async def test_nonservers_do_not_make_history_incomplete() -> None:
    plex = Plex(A)
    plex.resources.extend(
        [
            _resource("player", B) | {"provides": "player,controller", "owned": None},
            {"clientIdentifier": "device", "provides": None},
        ]
    )
    assert (await plex.client().discover_servers(TOKEN)).complete
    assert plex.probes() == ["local-a"]


async def test_unusable_credentials_beyond_four_do_not_block_completion() -> None:
    plex = Plex()
    plex.resources = [_resource(name, f"https://{name}.plex.direct:32400") for name in "dcba"]
    plex.resources.insert(0, _resource("z", RELAY, access_token=""))
    plex.resources.insert(0, _resource("x", RELAY) | {"provides": None})
    plex.resources.insert(0, _resource("y") | {"connections": [{"local": True}]})

    async def identity(host: str) -> httpx.Response:
        return _identity(host)

    plex.probe = identity
    discovery = await plex.client().discover_servers(TOKEN)
    assert discovery.complete and plex.probes() == list("abcd")


async def test_late_preference_and_cooling_local_compete_for_one_slot() -> None:
    late = "https://local-d.plex.direct:32400"
    plex = Plex(A, B, "https://local-c.plex.direct:32400", late, REMOTE, RELAY)
    client = plex.client(plex.key(late))
    assert (await plex.discover(client))[0].base_url == late
    assert plex.probes() == ["local-d"]
    plex.bad = {"local-d", "local-a", "direct", "relay"}
    assert not await plex.discover(client)
    assert plex.probes() == ["local-d", "direct", "relay"]
    assert not await plex.discover(client)
    assert plex.probes() == ["local-a", "direct", "relay"]
    plex.bad.clear()
    plex.calls.clear()
    rows, _ = await client.test_routes(TOKEN, asyncio.get_running_loop().time() + 5)
    assert [row.route_id for row in rows] == [plex.key(late), plex.key(REMOTE), plex.key(RELAY)]
    assert (await plex.discover(client))[0].base_url == A
    assert plex.probes() == ["local-a", "direct", "relay"]


@pytest.mark.parametrize("remote_fails", [False, True])
async def test_learned_second_local_fails_while_saved_relay_cools(
    remote_fails: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    now = 0
    monkeypatch.setattr("tasterr.plex_routes.time", SimpleNamespace(monotonic=lambda: now))
    plex = Plex(B, RELAY)
    client = plex.client(plex.key(RELAY))
    plex.bad = {"relay"}
    [local] = await plex.discover(client)
    assert plex.probes() == ["relay", "local-b"]
    assert await client.history(local, 42, viewed_after=0, viewed_before=100) == []

    plex.resources = [_resource(MACHINE, A, B, REMOTE, RELAY)]
    now = 899
    [learned] = await plex.discover(client)
    assert learned.base_url == B and plex.probes() == ["local-b"]
    plex.bad = {"local-b", "direct"} if remote_fails else {"local-b"}
    [winner] = await asyncio.wait_for(plex.discover(client), 0.4)
    assert plex.probes() == ["local-b", "direct"] + (["relay"] if remote_fails else [])
    assert winner.base_url == (RELAY if remote_fails else REMOTE)
    plex.resources = [_resource(MACHINE, RELAY)]
    plex.bad = {"relay"}
    assert not await plex.discover(client)
    assert plex.probes() == ["relay"]
    plex.resources = [_resource(MACHINE, A, RELAY)]
    plex.bad.clear()
    now = 900
    await plex.discover(client)
    assert plex.probes() == ["relay"]


@pytest.mark.parametrize("winner", ["local-a", "relay", "tie"])
async def test_preference_keeps_competing_at_half_second_and_awaits_cleanup(
    winner: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    plex = Plex(A, RELAY)
    release = {host: asyncio.Event() for host in ("local-a", "relay")}
    cleaned: set[str] = set()

    async def probe(host: str) -> httpx.Response:
        try:
            await release[host].wait()
            return _identity(MACHINE)
        finally:
            await asyncio.sleep(0)
            cleaned.add(host)

    async def tick() -> None:
        for _ in range(10):
            await asyncio.sleep(0)

    plex.probe = probe
    loop = asyncio.get_running_loop()
    now = loop.time()
    monkeypatch.setattr(loop, "time", lambda: now)
    client = plex.client(plex.key(RELAY))
    task = asyncio.create_task(client.servers(TOKEN))
    await tick()
    assert plex.probes() == ["relay"]
    start = now
    now = start + 0.499
    await tick()
    assert plex.probes() == ["relay"]
    now = start + 0.5
    await tick()
    assert plex.probes() == ["relay", "local-a"] and not cleaned
    now = start + 0.510
    if winner == "tie":
        release["relay"].set()
        release["local-a"].set()
    else:
        release[winner].set()
    [server] = await task
    assert server.base_url == (RELAY if winner == "relay" else A)
    assert cleaned == {"local-a", "relay"}
    await client.continue_watching(server)
    plex.probe = None
    await plex.discover(client)
    assert plex.probes() == (["relay"] if winner == "relay" else ["local-a"])
    await plex.discover(plex.client(plex.key(RELAY), user=2))
    assert plex.probes() == ["relay"]


@pytest.mark.parametrize("preferred_first", [False, True])
async def test_expired_preference_cannot_mask_same_batch_winner(
    preferred_first: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    hint = PlexHint(learned="preferred")
    attempt = PlexAttempt(hint, "preferred", explicit=True)
    preferred = Candidate(MACHINE, RELAY, 2, "preferred", attempt, preferred=True)
    fallback = Candidate(MACHINE, A, 0, "fallback")
    routes = [preferred, fallback] if preferred_first else [fallback, preferred]
    started, verified = asyncio.Event(), asyncio.Event()
    loop = asyncio.get_running_loop()
    now = loop.time()
    monkeypatch.setattr(loop, "time", lambda: now)

    async def probe(route: Candidate) -> bool:
        if route is preferred:
            started.set()
            await verified.wait()
            raise TimeoutError
        verified.set()
        return True

    task = asyncio.create_task(choose_route(routes, probe))
    await started.wait()
    now += 0.5
    assert await task is fallback
    assert hint == PlexHint(learned="preferred")


async def test_empty_hub_teaches_history_and_disappearance_forgets_it() -> None:
    plex = Plex(B, REMOTE)
    client = plex.client()
    service = PlexCatalogService(client, None, Cache())
    assert not await service.resume_candidates(TOKEN)
    plex.resources = [_resource(MACHINE, A, B, REMOTE, RELAY)]
    plex.calls.clear()
    result = await service.history(TOKEN, viewed_after=0, viewed_before=42)
    assert result.complete and not result.watches and plex.probes() == ["local-b"]

    # The stale explicit choice leaves the learned route eligible.
    await plex.discover(plex.client("a" * 64))
    assert plex.probes() == ["local-b"]
    plex.resources = [_resource(MACHINE, A)]
    await plex.discover(client)
    plex.resources = [_resource(MACHINE, A, B)]
    await plex.discover(client)
    assert plex.probes() == ["local-a", "local-b"]


@pytest.mark.parametrize("response", ["transport", "invalid", "mapping", "ambiguous", "deadline"])
async def test_history_only_counts_primary_outcomes(
    response: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    plex = Plex(A, RELAY)
    client = plex.client(plex.key(RELAY))
    service = PlexCatalogService(client, None, Cache())
    entered = asyncio.Event()

    async def read(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/accounts":
            if response == "ambiguous":
                row = {"id": 42, "name": "member"}
                return httpx.Response(200, json={"MediaContainer": {"Account": [row, row]}})
            return httpx.Response(403)
        if request.url.path == "/library/metadata/1":
            return httpx.Response(500)
        assert request.url.path == "/status/sessions/history/all"
        assert request.url.params["accountID"] == "42"
        entered.set()
        if response == "transport":
            raise httpx.ReadTimeout("timeout")
        if response == "deadline":
            await asyncio.Event().wait()
        item = {
            "accountID": 43 if response == "invalid" else 42,
            "viewedAt": 23,
            "type": "movie",
            "ratingKey": 1,
        }
        return httpx.Response(200, json={"MediaContainer": {"Metadata": [item]}})

    plex.read = read
    if response == "deadline":
        monkeypatch.setattr("tasterr.catalog.plex.HISTORY_DEADLINE_SECONDS", 0.1)
    result = await service.history(TOKEN, viewed_after=0, viewed_before=42)
    assert not result.complete
    assert entered.is_set() == (response != "ambiguous")
    assert plex.probes() == ["relay"]
    assert plex.calls.count(("relay", "/status/sessions/history/all")) <= 1
    await plex.discover(client)
    assert plex.probes() == (["local-a"] if response in ("transport", "invalid") else ["relay"])
    plex.routes.change_preference(reset=False)
    await plex.discover(plex.client())
    assert plex.probes() == (["relay"] if response == "mapping" else ["local-a", "relay"])


async def test_late_failure_cannot_erase_an_alternative_learned_by_overlapping_history() -> None:
    plex = Plex(A, RELAY)
    client = plex.client()
    [local] = await plex.discover(client)
    await client.continue_watching(local)
    entered, release = asyncio.Event(), asyncio.Event()

    async def read(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/hubs/continueWatching":
            entered.set()
            await release.wait()
            return httpx.Response(502)
        return httpx.Response(200, json={"MediaContainer": {}})

    plex.read = read
    task = asyncio.create_task(client.continue_watching(local))
    await entered.wait()
    plex.bad.add("local-a")
    [relay] = await plex.discover(plex.client())
    assert await client.history(relay, 42, viewed_after=0, viewed_before=50) == []
    release.set()
    with pytest.raises(UpstreamUnavailable):
        await task
    plex.bad.clear()
    await plex.discover(client)
    assert plex.probes() == ["relay"]


@pytest.mark.parametrize("action", ["unlink", "reset", "evict", "replace", "restart", "relink"])
async def test_link_lifetime_detaches_late_reads_and_resets_health(action: str) -> None:
    plex = Plex(A, RELAY, capacity=1)
    client = plex.client(plex.key(RELAY))
    plex.bad = {"relay"}
    [local] = await plex.discover(client)
    await client.continue_watching(local)
    assert plex.routes.status(1, 2, LINKED)[0] == "fallback"
    plex.bad.clear()
    plex.resources = [_resource(MACHINE, RELAY)]
    [pending] = await plex.discover(client)
    linked = LINKED
    if action == "unlink":
        plex.routes.clear_user(1)
    elif action in ("reset", "replace"):
        plex.routes.change_preference(reset=action == "reset")
    elif action == "evict":
        await plex.discover(plex.client(user=2))
    elif action == "restart":
        plex.routes = PlexRoutes()
    else:
        linked = LINKED.replace(day=2)
    if action == "unlink":
        with pytest.raises(UpstreamUnavailable):
            await client.continue_watching(pending)
        assert ("relay", "/hubs/continueWatching") not in plex.calls
    else:
        await client.continue_watching(pending)
    assert plex.routes.status(1, 2, linked) == ("untested", None)
    plex.resources = [_resource(MACHINE, A, RELAY)]
    await plex.discover(plex.client(linked=linked))
    assert plex.probes() == ["local-a", "relay"]


async def test_replacement_preserves_learning_on_all_links_only_and_reset_clears_it() -> None:
    plex = Plex(B, RELAY)
    for user in (1, 2):
        client = plex.client(user=user)
        [server] = await plex.discover(client)
        await client.continue_watching(server)
    plex.bad.add("relay")
    old = plex.client(plex.key(RELAY))
    await plex.discover(old)
    plex.bad.clear()
    plex.routes.change_preference(reset=False)
    plex.resources = [_resource(MACHINE, A, B, RELAY)]
    for user in (1, 2):
        assert plex.routes.status(user, 2, LINKED) == ("untested", None)
        await plex.discover(plex.client(user=user))
        assert plex.probes() == ["local-b"]
    await plex.discover(plex.client(plex.key(RELAY)))
    assert plex.probes() == ["relay"]
    plex.routes.change_preference(reset=True)
    await plex.discover(plex.client())
    assert plex.probes() == ["local-a", "local-b", "relay"]


async def test_testing_neither_uses_nor_evicts_learning_and_cooldown_at_capacity() -> None:
    plex = Plex(B, RELAY, capacity=1)
    client = plex.client(plex.key(RELAY))
    plex.bad.add("relay")
    [local] = await plex.discover(client)
    await client.continue_watching(local)
    plex.resources = [_resource(MACHINE, A, B, REMOTE, RELAY)]
    plex.bad.clear()
    for user in (1, 2):
        plex.calls.clear()
        rows, _ = await plex.client(user=user).test_routes(
            TOKEN, asyncio.get_running_loop().time() + 5
        )
        assert [row.route_id for row in rows] == [plex.key(A), plex.key(REMOTE), plex.key(RELAY)]
        assert len(plex.calls) == 4
    await plex.discover(client)
    assert plex.probes() == ["local-b"]


@pytest.mark.parametrize("history", [False, True])
@pytest.mark.parametrize("outcome", ["verified", "mismatch", "pending_account", "cancel"])
async def test_media_discovery_deadline_only_publishes_authenticated_verified_results(
    history: bool, outcome: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    plex = Plex(A)
    plex.resources.append(_resource("sibling", RELAY))
    preferred = plex.key(RELAY, "sibling")
    client = plex.client(preferred)
    plex.routes.bind(1, 2, LINKED, SECRET, preferred).observation().record(
        preferred, [(preferred, 123)]
    )
    service = PlexCatalogService(client, None, Cache())
    stalled, cleaned = asyncio.Event(), asyncio.Event()
    loop = asyncio.get_running_loop()
    now = loop.time()
    monkeypatch.setattr(loop, "time", lambda: now)

    async def probe(host: str) -> httpx.Response:
        if host == "local-a":
            return _identity("wrong" if outcome == "mismatch" else MACHINE)
        stalled.set()
        try:
            await asyncio.Event().wait()
        finally:
            await asyncio.sleep(0)
            cleaned.set()
        raise AssertionError("unreachable")

    async def pending_account(token: str) -> PlexCloudAccount:
        await asyncio.Event().wait()
        raise AssertionError("unreachable")

    if outcome == "pending_account":
        monkeypatch.setattr(client, "account", pending_account)
    plex.probe = probe

    async def read() -> None:
        if history:
            await service.history(TOKEN, viewed_after=0, viewed_before=42)
        else:
            assert await service.continue_watching(1, TOKEN) == []

    task = asyncio.create_task(read())
    await stalled.wait()
    assert plex.probes() == ["local-a", "relay"]
    if outcome == "cancel":
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    else:
        now += 30 if history else 10
        if history:
            with pytest.raises(UpstreamUnavailable, match="history deadline exceeded"):
                await task
        else:
            await task
    assert cleaned.is_set()
    assert plex.routes.status(1, 2, LINKED) == (
        ("fallback", 0) if outcome == "verified" else ("working", 123)
    )
    assert all(path.startswith("/api/") or path == "/identity" for _, path in plex.calls)


@pytest.mark.parametrize("history", [False, True])
async def test_late_account_cannot_publish_a_timely_identity_check(
    history: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    plex = Plex(A)
    preferred = plex.key(RELAY)
    client = plex.client(preferred)
    plex.routes.bind(1, 2, LINKED, SECRET, preferred).observation().record(
        preferred, [(preferred, 123)]
    )
    service = PlexCatalogService(client, None, Cache())
    verified = asyncio.Event()
    loop = asyncio.get_running_loop()
    now = loop.time()
    monkeypatch.setattr(loop, "time", lambda: now)
    account = client.account

    async def probe(host: str) -> httpx.Response:
        verified.set()
        return _identity(MACHINE)

    async def late_account(token: str) -> PlexCloudAccount:
        nonlocal now
        result = await account(token)
        await verified.wait()
        now += 31 if history else 11
        return result

    plex.probe = probe
    monkeypatch.setattr(client, "account", late_account)
    if history:
        with pytest.raises(UpstreamUnavailable, match="history deadline exceeded"):
            await service.history(TOKEN, viewed_after=0, viewed_before=42)
    else:
        assert await service.continue_watching(1, TOKEN) == []
    assert plex.probes() == ["local-a"]
    assert plex.routes.status(1, 2, LINKED) == ("working", 123)
    assert all(path.startswith("/api/") or path == "/identity" for _, path in plex.calls)


@pytest.mark.parametrize("operation", ["home", "history", "test"])
@pytest.mark.parametrize("empty", [True, False])
async def test_late_resources_preserve_health_and_learning(
    operation: str, empty: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    loop = asyncio.get_running_loop()
    now = loop.time()
    monkeypatch.setattr(loop, "time", lambda: now)
    plex = Plex(RELAY)
    client = plex.client()
    [server] = await plex.discover(client)
    await client.continue_watching(server)
    before = plex.routes.status(1, 2, LINKED)
    plex.resources = [] if empty else [_resource(MACHINE, "http://bad.invalid")]
    plex.calls.clear()
    service = PlexCatalogService(client, None, Cache())
    resources = client._resources

    async def late(token: str) -> tuple[list[PlexResource], bool]:
        nonlocal now
        result = await resources(token)
        now += 31
        return result

    monkeypatch.setattr(client, "_resources", late)
    if operation == "test":
        assert await client.test_routes(TOKEN, now + 10) == ([], True)
    elif operation == "history":
        with pytest.raises(UpstreamUnavailable, match="history deadline exceeded"):
            await service.history(TOKEN, viewed_after=0, viewed_before=42)
    else:
        assert await service.continue_watching(1, TOKEN) == []
    assert ("plex", "/api/v2/resources") in plex.calls
    assert not plex.probes() and plex.routes.status(1, 2, LINKED) == before
    plex.resources = [_resource(MACHINE, A, RELAY)]
    await plex.discover(plex.client())
    assert plex.probes() == ["relay"]


@pytest.mark.parametrize("history", [False, True])
@pytest.mark.parametrize("phase", ["explicit", "learned", "primary"])
@pytest.mark.parametrize("outcome", ["success", "invalid", "status", "transport"])
async def test_reply_after_media_deadline_before_cancellation_does_not_change_routing(
    history: bool, phase: str, outcome: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    plex = Plex(RELAY)
    preferred = None if phase == "learned" else plex.key(RELAY)
    client = plex.client(preferred)
    service = PlexCatalogService(client, None, Cache())
    learned = phase != "primary" or outcome != "success"
    if learned:
        [server] = await plex.discover(client)
        await client.continue_watching(server)
    plex.resources = [_resource(MACHINE, A, RELAY)]
    plex.calls.clear()
    before = plex.routes.status(1, 2, LINKED)
    entered, release = asyncio.Event(), asyncio.Event()
    loop = asyncio.get_running_loop()
    now = loop.time()
    monkeypatch.setattr(loop, "time", lambda: now)

    async def reply(success: httpx.Response) -> httpx.Response:
        entered.set()
        await release.wait()
        if outcome == "transport":
            raise httpx.ReadTimeout("timeout")
        if outcome == "status":
            return httpx.Response(503)
        if outcome == "invalid":
            return httpx.Response(200, json={}) if phase == "primary" else _identity("wrong")
        return success

    async def probe(host: str) -> httpx.Response:
        assert host == "relay"
        return await reply(_identity(MACHINE))

    async def read(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/accounts":
            return httpx.Response(403)
        return await reply(httpx.Response(200, json={"MediaContainer": {}}))

    if phase == "primary":
        plex.read = read
    else:
        plex.probe = probe
    if history:
        task = asyncio.create_task(service.history(TOKEN, viewed_after=0, viewed_before=42))
    else:
        task = asyncio.create_task(service.continue_watching(1, TOKEN))
    await entered.wait()
    now += 31 if history else 11
    release.set()
    if history and phase != "primary":
        with pytest.raises(UpstreamUnavailable, match="history deadline exceeded"):
            await task
    else:
        await task
    assert plex.probes() == ["relay"]
    if phase != "primary":
        assert plex.routes.status(1, 2, LINKED) == before
        assert all(path.startswith("/api/") or path == "/identity" for _, path in plex.calls)
    plex.probe = None
    await plex.discover(client)
    assert plex.probes() == ["relay"]
    await plex.discover(plex.client())
    assert plex.probes() == (["relay"] if learned else ["local-a", "relay"])


async def test_no_authenticated_request_starts_after_discovery_budget_expires() -> None:
    plex = Plex(A, RELAY)
    client = plex.client(plex.key(RELAY))
    [server] = await plex.discover(client)
    expired = server.model_copy(update={"deadline": asyncio.get_running_loop().time()})
    plex.calls.clear()
    with pytest.raises(UpstreamUnavailable):
        await client.continue_watching(expired)
    assert not plex.calls
    await plex.discover(client)
    assert plex.probes() == ["relay"]


@pytest.mark.parametrize("partial", [False, True])
async def test_diagnostics_deadline_reports_only_finished_rows_and_awaits_cleanup(
    partial: bool,
) -> None:
    plex = Plex(A, REMOTE, RELAY)
    client = plex.client(plex.key(RELAY))
    await plex.discover(client)
    previous = plex.routes.status(1, 2, LINKED)
    assert previous[0] == "working"
    cleaned = asyncio.Event()

    async def probe(host: str) -> httpx.Response:
        if host == "direct":
            return httpx.Response(302, headers={"location": "https://other.invalid/"})
        if host == "local-a":
            if partial:
                return _identity(MACHINE)
            raise httpx.ConnectError("private error")
        try:
            await asyncio.Event().wait()
        finally:
            await asyncio.sleep(0)
            cleaned.set()
        raise AssertionError("unreachable")

    plex.probe = probe
    plex.calls.clear()
    rows, timed_out = await client.test_routes(TOKEN, asyncio.get_running_loop().time() + 0.1)
    assert timed_out and cleaned.is_set()
    assert plex.probes() == ["local-a", "direct", "relay"]
    assert [row.label for row in rows] == [
        "Server 1, Local 1",
        "Server 1, Remote 1",
        "Server 1, Relay 1",
    ]
    assert all(row.route_id is None and row.latency_ms is None for row in rows[1:])
    if partial:
        assert rows[0].route_id == plex.key(A)
        assert plex.routes.status(1, 2, LINKED) == ("fallback", rows[0].latency_ms)
    else:
        assert rows[0].route_id is rows[0].latency_ms is None
        assert plex.routes.status(1, 2, LINKED) == previous


async def test_status_prefers_verified_choice_then_stable_order_and_retains_last_success(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    plex = Plex()
    plex.resources = [_resource("other", RELAY), _resource(MACHINE, A, REMOTE, owned=True)]
    loop = asyncio.get_running_loop()
    now = loop.time()
    monkeypatch.setattr(loop, "time", lambda: now)
    ready = asyncio.Event()

    async def probe(host: str) -> httpx.Response:
        nonlocal now
        if host != "relay":
            await ready.wait()
        else:
            ready.set()
        now += 0.01
        return _identity("other" if host == "relay" else MACHINE)

    plex.probe = probe
    client = plex.client(plex.key(RELAY, "other"))
    rows, _ = await client.test_routes(TOKEN, now + 5)
    assert [row.latency_ms for row in rows] == [20, 30, 10]
    assert rows[-1].label == "Server 2, Relay 1"
    assert plex.routes.status(1, 2, LINKED) == ("working", 10)
    assert plex.routes.status(2, 2, LINKED) == ("untested", None)
    ready.clear()
    await plex.client("a" * 64).test_routes(TOKEN, now + 5)
    assert plex.routes.status(1, 2, LINKED) == ("fallback", 20)
    plex.resources.clear()
    await plex.discover(client)
    assert plex.routes.status(1, 2, LINKED) == ("unavailable", 20)


async def test_pending_diagnostics_cannot_restore_reset_status() -> None:
    plex = Plex(A)
    entered, release = asyncio.Event(), asyncio.Event()

    async def probe(host: str) -> httpx.Response:
        entered.set()
        await release.wait()
        return _identity(MACHINE)

    plex.probe = probe
    task = asyncio.create_task(
        plex.client().test_routes(TOKEN, asyncio.get_running_loop().time() + 5)
    )
    await entered.wait()
    plex.routes.change_preference(reset=True)
    release.set()
    rows, _ = await task
    assert rows[0].route_id == plex.key(A)
    assert plex.routes.status(1, 2, LINKED) == ("untested", None)


async def test_probes_overlap_account_but_cloud_failure_does_not_publish_health() -> None:
    plex = Plex(A)
    client = plex.client()
    plex.bad.add("local-a")
    await plex.discover(client)
    assert plex.routes.status(1, 2, LINKED) == ("unavailable", None)
    verified = asyncio.Event()

    async def probe(host: str) -> httpx.Response:
        verified.set()
        return _identity(MACHINE)

    async def refused() -> PlexCloudAccount:
        await asyncio.wait_for(verified.wait(), 1)
        raise UpstreamUnavailable("account refused")

    plex.probe = probe
    with pytest.raises(UpstreamUnavailable, match="account refused"):
        await client.discover_servers(TOKEN, account=asyncio.create_task(refused()))
    assert plex.routes.status(1, 2, LINKED) == ("unavailable", None)


async def test_failed_learned_hub_forgets_hint_without_replay() -> None:
    plex = Plex(A, RELAY)
    client = plex.client()
    [server] = await plex.discover(client)
    await client.continue_watching(server)
    [learned] = await plex.discover(client)
    assert plex.probes() == ["local-a"]

    async def failed(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503)

    plex.read = failed
    with pytest.raises(UpstreamUnavailable):
        await client.continue_watching(learned)
    assert plex.calls.count(("local-a", "/hubs/continueWatching")) == 1
    await plex.discover(client)
    assert plex.probes() == ["local-a", "relay"]
