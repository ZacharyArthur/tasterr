# pyright: reportPrivateUsage=false
# pyright: reportUnknownMemberType=false, reportUnknownVariableType=false
# pyright: reportUnknownArgumentType=false
import asyncio
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event
from typing import cast

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession
from tests.test_account_api import db_call
from tests.test_admin_api import SECRET, _app, _client
from tests.test_browse_api import FakeCatalog
from tests.test_clients_plex import _identity, _resource

from tasterr.api.catalog import get_catalog
from tasterr.auth.crypto import encrypt_token
from tasterr.auth.ratelimit import TokenBucket
from tasterr.catalog.resume import continue_watching_key
from tasterr.catalog.service import CatalogService
from tasterr.db.models import LinkedAccount
from tasterr.db.runtime_settings import load_runtime_settings
from tasterr.runtime_settings import RuntimeSettings
from tasterr.settings import Settings, get_settings

SETTINGS = "/api/v1/settings"
TEST = "/api/v1/connection-test"
LOCAL = "local.plex.direct"
REMOTE = "remote.plex.direct"


def test_route_omission_reset_and_environment_lock(tmp_path: Path) -> None:
    app = _app(tmp_path)
    settings = cast(Settings, app.dependency_overrides[get_settings]())
    route = "a" * 64
    with _client(app, tmp_path / "tasterr.db") as client:
        assert client.put(SETTINGS, json={"plex_route": route}).status_code == 200
        stale = client.put(SETTINGS, json={"region": "GB"})
        assert stale.json()["settings"]["plex_route"] == route
        for bad in ["https://private.plex.direct:32400", "A" * 64, "a" * 63]:
            invalid = client.put(SETTINGS, json={"plex_route": bad})
            assert invalid.status_code == 422 and bad not in invalid.text
        assert client.get(SETTINGS).json()["settings"] == stale.json()["settings"]
        settings.tasterr_plex_route = "b" * 64
        locked = client.put(SETTINGS, json={"region": "CA", "plex_route": "c" * 64})
        assert locked.json()["locked_fields"] == ["plex_route"]
        assert locked.json()["settings"]["plex_route"] == "b" * 64
        assert client.put(SETTINGS, json={"plex_route": None}).status_code == 409
        settings.tasterr_plex_route = None
        restored = client.get(SETTINGS).json()["settings"]
        assert restored["region"] == "CA" and restored["plex_route"] == route
        reset = client.put(SETTINGS, json={"plex_route": None})
        assert reset.json()["settings"]["plex_route"] is None


def test_plex_admin_mutations_are_guarded(tmp_path: Path) -> None:
    app = _app(tmp_path)
    path = tmp_path / "tasterr.db"
    reset = {"plex_route": None}
    test = {"target": "plex"}
    with _client(app, path, is_admin=False) as member:
        assert member.put(SETTINGS, json=reset).status_code == 403
        assert member.post(TEST, json=test).status_code == 403
    with _client(app, path) as admin:
        cross = {"Sec-Fetch-Site": "cross-site"}
        assert admin.put(SETTINGS, json=reset, headers=cross).status_code == 403
        assert admin.post(TEST, json=test, headers=cross).status_code == 403
        app.state.admin_bucket = TokenBucket(capacity=0, refill_per_second=0)
        assert admin.put(SETTINGS, json=reset).status_code == 429
        assert admin.post(TEST, json=test).status_code == 429


async def _link(db: AsyncSession) -> LinkedAccount:
    link = LinkedAccount(
        user_id=1,
        provider="plex",
        external_id="8",
        display_name="Private Viewer",
        credential_enc=encrypt_token(SECRET, "user-token"),
    )
    db.add(link)
    return link


@pytest.mark.parametrize("delete", [False, True])
@pytest.mark.parametrize("pause_at", ["settings", "/api/v2/user", "/api/v2/resources", "/identity"])
def test_plex_test_stops_when_link_removed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, delete: bool, pause_at: str
) -> None:
    app = _app(tmp_path)
    path = tmp_path / "tasterr.db"
    paused, resume = Event(), Event()
    calls: list[str] = []

    async def pause(stage: str) -> None:
        if stage == pause_at:
            paused.set()
            assert await asyncio.to_thread(resume.wait, 5)

    async def settings(db: AsyncSession) -> RuntimeSettings:
        runtime = await load_runtime_settings(db)
        await pause("settings")
        return runtime

    async def respond(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        await pause(request.url.path)
        if request.url.path == "/api/v2/user":
            return httpx.Response(200, json={"id": 8, "username": "Viewer"})
        if request.url.path == "/api/v2/resources":
            return httpx.Response(200, json=[_resource("machine", f"https://{LOCAL}:32400")])
        assert request.url.path == "/identity"
        return _identity("machine")

    monkeypatch.setattr("tasterr.api.admin.load_runtime_settings", settings)
    with _client(app, path) as client, ThreadPoolExecutor(1) as pool:
        link = db_call(path, _link)
        app.state.http = httpx.AsyncClient(transport=httpx.MockTransport(respond))
        pending = pool.submit(client.post, TEST, json={"target": "plex"})
        try:
            assert paused.wait(5)
            before = calls.copy()
            if delete:
                removed = client.post("/api/v1/account/delete", json={"confirm": "Admin"})
            else:
                removed = client.post("/api/v1/account/links/plex/unlink", json={})
            assert removed.status_code == 204
        finally:
            resume.set()
        response = pending.result()
        assert calls == before
        assert response.status_code == 200 and not response.json()["ok"]
        assert "plex_routes" not in response.json()
        status = app.state.plex_routes.status(link.user_id, link.id, link.linked_at)
        assert status == ("untested", None)


def test_plex_test_preserves_last_success_and_reports_failed_candidates(tmp_path: Path) -> None:
    app = _app(tmp_path)
    path = tmp_path / "tasterr.db"
    outcome = "working"

    def respond(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v2/user":
            if outcome == "cloud-error":
                return httpx.Response(503)
            return httpx.Response(200, json={"id": 8, "username": "Private Viewer"})
        if request.url.path == "/api/v2/resources":
            resource = _resource("machine", f"https://{LOCAL}:32400", f"https://{REMOTE}:32400")
            return httpx.Response(200, json=[resource])
        assert request.url.path == "/identity"
        return _identity("machine" if request.url.host == LOCAL and outcome == "working" else "bad")

    with _client(app, path) as client:
        db_call(path, _link)
        app.state.http = httpx.AsyncClient(transport=httpx.MockTransport(respond))
        test = {"target": "plex"}
        result = client.post(TEST, json=test).json()
        first, second = result["plex_routes"]
        assert first["route_id"] and first["latency_ms"] >= 0
        assert second == {"label": "Server 1, Remote 1", "route_id": None, "latency_ms": None}
        assert result["plex_status"]["health"] == "working"
        outcome = "cloud-error"
        assert not client.post(TEST, json=test).json()["ok"]
        assert client.get(SETTINGS).json()["plex_status"] == result["plex_status"]
        outcome = "unavailable"
        failed = client.post(TEST, json=test).json()
        assert not failed["ok"]
        assert failed["plex_status"] == {
            "health": "unavailable",
            "last_success_ms": first["latency_ms"],
        }
        unrelated = client.put(SETTINGS, json={"region": "CA"})
        assert unrelated.json()["plex_status"] == failed["plex_status"]
        reset = client.put(SETTINGS, json={"plex_route": None})
        assert reset.json()["plex_status"] == {"health": "untested", "last_success_ms": None}


@pytest.mark.parametrize("replacement", [None, "b" * 64])
def test_home_reading_old_settings_cannot_restore_route_state(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, replacement: str | None
) -> None:
    app = _app(tmp_path)
    app.dependency_overrides[get_catalog] = lambda: cast(CatalogService, FakeCatalog())
    path = tmp_path / "tasterr.db"
    probes: list[str] = []
    loaded, resume = Event(), Event()

    async def pause_after_read(db: AsyncSession) -> RuntimeSettings:
        runtime = await load_runtime_settings(db)
        loaded.set()
        assert await asyncio.to_thread(resume.wait, 5)
        return runtime

    async def skip_imports(*_args: object) -> None:
        pass

    def respond(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v2/user":
            return httpx.Response(200, json={"id": 8, "username": "Viewer"})
        if request.url.path == "/api/v2/resources":
            resource = _resource("machine", f"https://{LOCAL}:32400", f"https://{REMOTE}:32400")
            return httpx.Response(200, json=[resource])
        if request.url.path == "/identity":
            probes.append(request.url.host)
            return _identity("machine")
        assert request.url.path == "/hubs/continueWatching"
        return httpx.Response(200, json={"MediaContainer": {"Hub": []}})

    monkeypatch.setattr("tasterr.api.home.schedule_history", skip_imports)
    with _client(app, path) as client, ThreadPoolExecutor(1) as pool:
        db_call(path, _link)
        app.state.http = httpx.AsyncClient(transport=httpx.MockTransport(respond))
        rows = client.post(TEST, json={"target": "plex"}).json()["plex_routes"]
        assert client.put(SETTINGS, json={"plex_route": rows[1]["route_id"]}).status_code == 200
        monkeypatch.setattr("tasterr.api.runtime_settings.load_runtime_settings", pause_after_read)
        probes.clear()
        pending = pool.submit(client.get, "/api/v1/home")
        try:
            assert loaded.wait(5)
            saved = client.put(SETTINGS, json={"plex_route": replacement})
            assert saved.json()["settings"]["plex_route"] == replacement
        finally:
            resume.set()
        assert pending.result().status_code == 200
        assert probes == [REMOTE]
        assert client.get(SETTINGS).json()["plex_status"]["health"] == "untested"
        probes.clear()
        assert client.portal is not None
        client.portal.call(app.state.catalog_cache.invalidate, continue_watching_key(1))
        assert client.get("/api/v1/home").status_code == 200
        assert probes == [LOCAL, REMOTE]


def test_preferred_plex_route_across_home_cache_expiry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = _app(tmp_path)
    app.dependency_overrides[get_catalog] = lambda: cast(CatalogService, FakeCatalog())
    db_path = tmp_path / "tasterr.db"
    probes: list[str] = []
    reads: list[str] = []
    elapsed = 0
    clock = time.monotonic
    monkeypatch.setattr(time, "monotonic", lambda: clock() + elapsed)

    async def skip_imports(*_args: object) -> None:
        pass

    monkeypatch.setattr("tasterr.api.home.schedule_history", skip_imports)

    def respond(request: httpx.Request) -> httpx.Response:
        if request.url.host == "plex.tv":
            assert request.headers["X-Plex-Token"] == "user-token"
            if request.url.path == "/api/v2/user":
                return httpx.Response(200, json={"id": 8, "username": "Private Viewer"})
            assert request.url.path == "/api/v2/resources"
            resource = _resource("machine", f"https://{LOCAL}:32400", f"https://{REMOTE}:32400")
            return httpx.Response(200, json=[resource])
        host = request.url.host
        assert host in (LOCAL, REMOTE)
        if request.url.path == "/identity":
            assert "X-Plex-Token" not in request.headers
            probes.append(host)
            return _identity("machine")
        assert request.url.path == "/hubs/continueWatching"
        assert request.headers["X-Plex-Token"] == "resource-token"
        reads.append(host)
        if host == REMOTE and elapsed == 0:
            return httpx.Response(503)
        return httpx.Response(200, json={"MediaContainer": {"Hub": []}})

    with _client(app, db_path) as client:
        db_call(db_path, _link)
        app.state.http = httpx.AsyncClient(transport=httpx.MockTransport(respond))
        report = client.post(TEST, json={"target": "plex"})
        assert report.json()["ok"] and set(probes) == {LOCAL, REMOTE}
        for private in (LOCAL, REMOTE, "user-token", "resource-token", "machine", "Private Viewer"):
            assert private not in report.text
        route = report.json()["plex_routes"][1]["route_id"]
        saved = client.put(SETTINGS, json={"plex_route": route})
        assert saved.json()["plex_status"] == {"health": "untested", "last_success_ms": None}
        assert route not in client.get("/api/v1/config").text
        probes.clear()

        def home(at: int, expected: list[str]) -> None:
            nonlocal elapsed
            elapsed = at
            response = client.get("/api/v1/home")
            assert response.status_code == 200 and route not in response.text
            assert probes == reads == expected
            probes.clear()
            reads.clear()

        home(0, [REMOTE])
        home(240, [])
        home(360, [LOCAL])
        assert client.get(SETTINGS).json()["plex_status"]["health"] == "fallback"
        home(901, [REMOTE])
        assert client.get(SETTINGS).json()["plex_status"]["health"] == "working"
        assert client.put(SETTINGS, json={"plex_route": None}).status_code == 200
        assert client.get(SETTINGS).json()["plex_status"]["health"] == "untested"
