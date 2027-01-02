# starlette's TestClient ships partially-unknown method annotations.
# pyright: reportUnknownMemberType=false, reportUnknownVariableType=false
# pyright: reportUnknownArgumentType=false, reportPrivateUsage=false
"""Opt-in Home timing summaries: stage accounting, privacy and isolation."""

import asyncio
import logging
import os
import re
import subprocess
import sys
from collections.abc import Awaitable, Callable
from contextvars import ContextVar
from io import StringIO
from pathlib import Path
from typing import cast
from unittest.mock import Mock

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from tests.test_browse_api import (
    SECRET,
    FakeCatalog,
    _mint_session_for,
    _record_signals,
    _seed_session,
    _summary,
)

from tasterr import home_timings
from tasterr.api.availability import get_availability
from tasterr.api.catalog import get_catalog
from tasterr.api.runtime_settings import get_runtime_settings
from tasterr.auth.cookies import COOKIE_NAME
from tasterr.cache import Cache
from tasterr.catalog.availability import AvailabilityService
from tasterr.catalog.models import MediaDetail, MediaSummary
from tasterr.catalog.service import CatalogService
from tasterr.clients.errors import UpstreamUnavailable
from tasterr.main import create_app
from tasterr.runtime_settings import RailType, RuntimeSettings
from tasterr.settings import Settings

HOME = "/api/v1/home"
SENTINEL = "invented-private-value"
NAMES = [
    "total_ms",
    "setup_ms",
    "catalog_ms",
    "continue_ms",
    "my_list_ms",
    "recommended_ms",
    "more_like_ms",
    "unexpected_ms",
    "hero_ms",
    "continue_discovery_ms",
    "continue_verify_ms",
    "continue_fetch_ms",
    "continue_metadata_ms",
    "continue_resolve_ms",
    "rec_profile_ms",
    "rec_candidates_ms",
    "rec_enrich_ms",
    "rec_availability_ms",
    "rec_rank_ms",
]
Hook = Callable[[], Awaitable[None]]


def _line(**expected: int) -> str:
    assert expected.keys() <= set(NAMES)
    return "home_timings " + " ".join(f"{name}={expected.get(name, 0)}" for name in NAMES) + "\n"


class World(FakeCatalog):
    """A fake clock plus every Home stage, each calling its hook if it has one."""

    def __init__(self) -> None:
        super().__init__()
        self.now = 1000.0
        self.hooks: dict[str, Hook] = {}
        self.discovery_source_succeeded = False

    def advance(self, milliseconds: int) -> None:
        self.now += milliseconds / 1000

    def spend(self, stage: str, milliseconds: int, error: Exception | None = None) -> None:
        async def hook() -> None:
            self.advance(milliseconds)
            if error is not None:
                raise error

        self.hooks[stage] = hook

    async def run(self, stage: str) -> None:
        if stage in self.hooks:
            await self.hooks[stage]()

    async def schedule_history(self, *_: object) -> None:
        await self.run("setup")

    async def trending(self) -> list[MediaSummary]:
        await self.run("trending")
        return await super().trending()

    async def discover(self, media: str, **params: object) -> list[MediaSummary]:
        if media == "movie" and params["sort_by"] == "popularity.desc":
            await self.run("popular")
        return await super().discover(media, **params)

    async def detail(self, media: str, tmdb_id: int) -> MediaDetail:
        await self.run("hero")
        return await super().detail(media, tmdb_id)

    async def resume_candidates(self, _token: str) -> list[object]:
        with home_timings.measure_detail("continue_fetch_ms"):
            await self.run("resume")
        return []

    async def my_list(self, _user_id: int) -> list[MediaSummary]:
        await self.run("my_list")
        return []

    async def recommended_for_you(self, _user_id: int) -> list[MediaSummary]:
        with home_timings.measure_detail("rec_profile_ms"):
            await self.run("recommended")
        return []

    async def more_like(self, _user_id: int) -> tuple[str, bool, list[MediaSummary]]:
        await self.run("more_like")
        return SENTINEL, False, [_summary(900 + i) for i in range(4)]

    async def unexpected_picks(self, _user_id: int) -> list[MediaSummary]:
        await self.run("unexpected")
        return []

    async def household_blend(self, _user_ids: list[int]) -> list[MediaSummary]:
        return [_summary(950 + i) for i in range(4)]

    async def rollback(self) -> None:
        pass


def _settings(tmp_path: Path, enabled: bool) -> Settings:
    return Settings.model_validate(
        {
            "database_path": tmp_path / "tasterr.db",
            "static_dir": tmp_path / "static",
            "tasterr_secret_key": SECRET,
            "seerr_internal_url": "http://seerr:5055",
            "seerr_api_key": "seerr-api-key",
            "tasterr_home_timings": enabled,
        }
    )


def _app(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, world: World, *, enabled: bool = True
) -> FastAPI:
    app = create_app(_settings(tmp_path, enabled))
    app.dependency_overrides[get_catalog] = lambda: cast("CatalogService", world)
    app.dependency_overrides[get_availability] = lambda: AvailabilityService(None, Cache())
    monkeypatch.setattr(home_timings, "monotonic", lambda: world.now)
    monkeypatch.setattr("tasterr.api.home.schedule_history", world.schedule_history)

    def service(*_: object) -> World:
        return world

    monkeypatch.setattr("tasterr.api.home.TasteService", service)
    monkeypatch.setattr("tasterr.api.home.PlexCatalogService", service)
    monkeypatch.setattr("tasterr.api.recommendations.build_taste", service)
    return app


@pytest.fixture
def emitted(monkeypatch: pytest.MonkeyPatch) -> StringIO:
    stream = StringIO()
    monkeypatch.setattr(home_timings._handler, "stream", stream)
    return stream


def test_overlapping_stages_are_measured_independently(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    emitted: StringIO,
) -> None:
    world = World()
    started = asyncio.Barrier(4)
    gates = {stage: asyncio.Event() for stage in ("trending", "popular", "resume")}
    released = asyncio.Event()

    def blocked(stage: str) -> Hook:
        async def hook() -> None:
            async with asyncio.timeout(5):
                await started.wait()
                await gates[stage].wait()
                released.set()

        return hook

    for stage in gates:
        world.hooks[stage] = blocked(stage)

    async def my_list() -> None:
        async with asyncio.timeout(5):
            await started.wait()
        world.advance(50)

    def serial(before: int, release: str, after: int) -> Hook:
        async def hook() -> None:
            world.advance(before)
            async with asyncio.timeout(5):
                released.clear()
                gates[release].set()
                await released.wait()
            world.advance(after)

        return hook

    world.spend("setup", 12)
    world.hooks["my_list"] = my_list
    world.hooks["recommended"] = serial(30, "popular", 170)  # popular: 80 ms
    world.hooks["more_like"] = serial(10, "trending", 39)  # trending: 260 ms
    world.hooks["unexpected"] = serial(91, "resume", 0)  # resume: 390 ms
    world.spend("hero", 6)  # five slides
    app = _app(tmp_path, monkeypatch, world)
    token = _seed_session(tmp_path / "tasterr.db", plex=True)

    # Not caplog: pytest attaches its handler to non-propagating loggers too.
    general = StringIO()
    root_handler = logging.StreamHandler(general)
    logging.getLogger().addHandler(root_handler)
    try:
        with TestClient(app) as client:
            client.cookies.set(COOKIE_NAME, token)
            response = client.get(HOME, params={"q": SENTINEL}, headers={"X-Private": SENTINEL})
    finally:
        logging.getLogger().removeHandler(root_handler)

    assert response.status_code == 200
    assert f"More Like {SENTINEL}" in [rail["title"] for rail in response.json()["rails"]]
    assert "home_timings" not in response.text + str(response.headers)
    assert emitted.getvalue() == _line(
        total_ms=432,  # 12 setup, 390 serial, 30 hero; the other stages overlap
        setup_ms=12,
        catalog_ms=260,
        continue_ms=390,
        my_list_ms=50,
        recommended_ms=200,
        more_like_ms=49,
        unexpected_ms=91,
        hero_ms=30,
        continue_fetch_ms=390,
        rec_profile_ms=200,
    )
    assert general.getvalue() == ""


def _reject_session(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    async def resolve(*_: object) -> None:
        world.advance(7)

    monkeypatch.setattr("tasterr.auth.deps.resolve_session", resolve)


def _fail_setup(world: World, _: pytest.MonkeyPatch) -> None:
    world.spend("setup", 9, RuntimeError(SENTINEL))


def _degrade_providers(world: World, _: pytest.MonkeyPatch) -> None:
    world.spend("trending", 80, UpstreamUnavailable(SENTINEL))
    world.spend("recommended", 30, RuntimeError(SENTINEL))


def _fail_feed(world: World, _: pytest.MonkeyPatch) -> None:
    world.fail = True
    world.spend("popular", 40)
    world.spend("more_like", 5, RuntimeError(SENTINEL))


def _round_to_nearest(world: World, _: pytest.MonkeyPatch) -> None:
    async def hook() -> None:
        world.now += 0.0016

    world.hooks["my_list"] = hook


@pytest.mark.parametrize(
    ("arrange", "status", "expected"),
    [
        (_reject_session, 401, _line(total_ms=7, setup_ms=7)),
        (_fail_setup, 500, _line(total_ms=9, setup_ms=9)),
        (
            _degrade_providers,
            200,
            _line(total_ms=110, catalog_ms=80, recommended_ms=30, rec_profile_ms=30),
        ),
        (_fail_feed, 502, _line(total_ms=45, catalog_ms=40, more_like_ms=5)),
        (_round_to_nearest, 200, _line(total_ms=2, my_list_ms=2)),
    ],
)
def test_early_endings_report_elapsed_work_without_changing_the_response(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    emitted: StringIO,
    arrange: Callable[[World, pytest.MonkeyPatch], None],
    status: int,
    expected: str,
) -> None:
    responses: list[tuple[int, bytes, httpx.Headers]] = []
    for enabled in (False, True):
        world = World()
        arrange(world, monkeypatch)
        path = tmp_path / str(enabled)
        path.mkdir()
        app = _app(path, monkeypatch, world, enabled=enabled)
        if not enabled:
            monkeypatch.setattr(home_timings, "monotonic", lambda: pytest.fail("clock read"))
        token = _seed_session(path / "tasterr.db")
        with TestClient(app, raise_server_exceptions=False) as client:
            client.cookies.set(COOKIE_NAME, token)
            response = client.get(HOME)
        responses.append((response.status_code, response.content, response.headers))
        assert emitted.getvalue() == (expected if enabled else "")

    assert responses[0] == responses[1]
    assert responses[1][0] == status


@pytest.mark.parametrize("app_fails", [False, True])
def test_collector_failure_runs_home_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, emitted: StringIO, app_fails: bool
) -> None:
    def fail() -> None:
        raise RuntimeError(SENTINEL)

    monkeypatch.setattr("tasterr.main.HomeTimings", fail)
    world = World()
    world.spend("setup", 7, ValueError("original") if app_fails else None)
    app = _app(tmp_path, monkeypatch, world)
    token = _seed_session(tmp_path / "tasterr.db")
    with TestClient(app) as client:
        client.cookies.set(COOKIE_NAME, token)
        if app_fails:
            with pytest.raises(ValueError, match="original") as error:
                client.get(HOME)
            assert error.value.__context__ is None
        else:
            assert client.get(HOME).status_code == 200
    assert world.now == 1000.007
    assert emitted.getvalue() == ""


def test_reset_failure_cannot_replace_a_row_error(
    monkeypatch: pytest.MonkeyPatch, emitted: StringIO
) -> None:
    world = World()
    monkeypatch.setattr(home_timings, "monotonic", lambda: world.now)
    timings = home_timings.HomeTimings()
    timings.start_composition()

    binding = Mock(wraps=ContextVar[object]("test_row", default=None))
    binding.reset.side_effect = RuntimeError(SENTINEL)
    monkeypatch.setattr(home_timings, "_row", binding)
    with pytest.raises(ValueError, match="original"), timings.measure(RailType.RECOMMENDED):
        world.advance(5)
        raise ValueError("original")
    binding.reset.assert_called_once()
    with home_timings.measure_detail("rec_rank_ms"):
        world.advance(2)
    timings.log()
    assert emitted.getvalue() == _line(total_ms=7, recommended_ms=5)


@pytest.mark.parametrize("failed_read", range(7))
def test_clock_failure_discards_only_affected_intervals(
    monkeypatch: pytest.MonkeyPatch, emitted: StringIO, failed_read: int
) -> None:
    reads = iter(range(7))

    def clock() -> float:
        tick = next(reads)
        if tick == failed_read:
            raise RuntimeError(SENTINEL)
        return tick / 1000

    monkeypatch.setattr(home_timings, "monotonic", clock)
    timings = home_timings.HomeTimings()
    timings.start_composition()
    with (
        pytest.raises(asyncio.CancelledError),
        timings.measure(RailType.RECOMMENDED),
        home_timings.measure_detail("rec_rank_ms"),
    ):
        raise asyncio.CancelledError
    timings.log()
    assert emitted.getvalue() == _line(
        total_ms=0 if failed_read in (0, 6) else 6,
        setup_ms=0 if failed_read in (0, 1) else 1,
        recommended_ms=0 if failed_read in (2, 5) else 3,
        rec_rank_ms=0 if failed_read in (3, 4) else 1,
    )


def test_bookkeeping_failure_does_not_mask_application_error(
    monkeypatch: pytest.MonkeyPatch, emitted: StringIO
) -> None:
    class BrokenCounters(dict[str, float]):
        def __setitem__(self, key: str, value: float) -> None:
            if key in ("recommended_ms", "rec_rank_ms"):
                raise RuntimeError(SENTINEL)
            super().__setitem__(key, value)

    world = World()
    monkeypatch.setattr(home_timings, "monotonic", lambda: world.now)
    timings = home_timings.HomeTimings()
    timings._seconds = BrokenCounters(timings._seconds)
    timings.start_composition()
    with (
        pytest.raises(ValueError, match="original"),
        timings.measure(RailType.RECOMMENDED),
        home_timings.measure_detail("rec_rank_ms"),
    ):
        world.advance(10)
        raise ValueError("original")
    timings.log()
    assert emitted.getvalue() == _line(total_ms=10)


async def test_only_matching_details_that_finish_inside_the_row_are_recorded(
    monkeypatch: pytest.MonkeyPatch, emitted: StringIO
) -> None:
    world = World()
    monkeypatch.setattr(home_timings, "monotonic", lambda: world.now)
    timings = home_timings.HomeTimings()
    timings.start_composition()
    ready = asyncio.Event()
    release = asyncio.Event()

    async def sibling() -> None:
        with home_timings.measure_detail("continue_metadata_ms"):
            ready.set()
            await release.wait()
        with home_timings.measure_detail("continue_resolve_ms"):
            world.advance(3)

    async with asyncio.timeout(5):
        with timings.measure(RailType.CONTINUE_WATCHING):
            late = asyncio.create_task(sibling())
            await ready.wait()
            with (
                home_timings.measure_detail("rec_rank_ms"),
                home_timings.measure_detail("continue_fetch_ms"),
            ):
                world.advance(7)
        release.set()
        await late
    with home_timings.measure_detail("continue_discovery_ms"):
        world.advance(4)
    timings.log()
    assert emitted.getvalue() == _line(total_ms=14, continue_ms=7, continue_fetch_ms=7)


def test_disabled_rails_report_zero(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, emitted: StringIO
) -> None:
    world = World()
    for stage in ("trending", "popular", "resume", "my_list", "recommended", "hero"):
        world.spend(stage, 10)
    app = _app(tmp_path, monkeypatch, world)
    app.dependency_overrides[get_runtime_settings] = lambda: RuntimeSettings(
        disabled_rail_types=[rail for rail in RailType if rail is not RailType.POPULAR]
    )
    token = _seed_session(tmp_path / "tasterr.db", plex=True)
    with TestClient(app) as client:
        client.cookies.set(COOKIE_NAME, token)
        assert client.get(HOME).status_code == 200

    assert emitted.getvalue() == _line(total_ms=10, catalog_ms=10)


class BrokenStream(StringIO):
    def write(self, s: str, /) -> int:
        raise BrokenPipeError(SENTINEL)


class UnflushableStream(StringIO):
    def flush(self) -> None:
        raise OSError(SENTINEL)


@pytest.mark.parametrize("output", [StringIO, BrokenStream, UnflushableStream])
def test_cancellation_reports_once_and_propagates(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    output: type[StringIO],
) -> None:
    stream = output()
    monkeypatch.setattr(home_timings._handler, "stream", stream)
    world = World()
    app = _app(tmp_path, monkeypatch, world)
    token = _seed_session(tmp_path / "tasterr.db")

    async def scenario() -> None:
        waiting = asyncio.Event()
        cleaned = asyncio.Event()

        async def trending() -> None:
            waiting.set()
            try:
                await asyncio.Event().wait()
            finally:
                cleaned.set()

        async def my_list() -> None:
            await asyncio.Event().wait()

        world.hooks.update(trending=trending, my_list=my_list)
        async with (
            asyncio.timeout(10),
            app.router.lifespan_context(app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app),
                base_url="http://testserver",
                cookies={COOKIE_NAME: token},
            ) as client,
        ):
            request = asyncio.create_task(client.get(HOME))
            await waiting.wait()
            world.advance(25)
            request.cancel()
            with pytest.raises(asyncio.CancelledError):
                await request
            assert cleaned.is_set()

    asyncio.run(scenario())

    expected = "" if output is BrokenStream else _line(total_ms=25, catalog_ms=25, my_list_ms=25)
    assert stream.getvalue() == expected
    assert capfd.readouterr().err == ""


def test_logger_failure_does_not_escape_middleware(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(*_: object) -> None:
        raise RuntimeError(SENTINEL)

    monkeypatch.setattr(home_timings._logger, "info", fail)
    with TestClient(_app(tmp_path, monkeypatch, World())) as client:
        assert client.get(HOME).status_code == 401


@pytest.mark.parametrize("output", [BrokenStream, UnflushableStream, None])
def test_output_failure_leaves_the_response_and_stderr_alone(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    output: type[StringIO] | None,
) -> None:
    assert logging.raiseExceptions  # the setting that makes ordinary handlers print tracebacks
    monkeypatch.setattr(home_timings._handler, "stream", output() if output else None)
    app = _app(tmp_path, monkeypatch, World())
    token = _seed_session(tmp_path / "tasterr.db")
    with TestClient(app) as client:
        client.cookies.set(COOKIE_NAME, token)
        response = client.get(HOME)

    assert response.status_code == 200
    assert response.json()["rails"]
    assert capfd.readouterr().err == ""


def test_concurrent_members_are_isolated_and_other_routes_are_silent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, emitted: StringIO
) -> None:
    world = World()
    app = _app(tmp_path, monkeypatch, world)
    first = _seed_session(tmp_path / "tasterr.db")
    _record_signals(tmp_path / "tasterr.db", ["request"])
    _record_signals(tmp_path / "tasterr.db", ["request"], seerr_user_id=7)
    second = _mint_session_for(tmp_path / "tasterr.db", 7)

    async def scenario() -> None:
        entered: asyncio.Queue[asyncio.Event] = asyncio.Queue()

        async def recommended() -> None:
            gate = asyncio.Event()
            await entered.put(gate)
            await gate.wait()

        world.hooks["recommended"] = recommended
        async with (
            asyncio.timeout(10),
            app.router.lifespan_context(app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app), base_url="http://testserver"
            ) as client,
        ):

            def call(
                method: str, path: str, token: str, **body: object
            ) -> Awaitable[httpx.Response]:
                headers = {"Cookie": f"{COOKIE_NAME}={token}"}
                return client.request(method, path, headers=headers, json=body or None)

            slow = asyncio.ensure_future(call("GET", HOME, first))
            slow_gate = await entered.get()
            world.advance(100)
            quick = asyncio.ensure_future(call("GET", HOME, second))
            quick_gate = await entered.get()

            for method, path, status in (
                ("GET", "/api/v1/rails", 200),
                ("GET", "/api/v1/recommendations/household-members", 200),
                ("GET", "/api/v1/search?q=home", 200),
                ("HEAD", HOME, 405),
                ("POST", HOME, 405),
                ("GET", f"{HOME}/", 307),
                ("GET", "/home", 404),
            ):
                assert (await call(method, path, first)).status_code == status
            blend = await call(
                "POST", "/api/v1/recommendations/household-blend", first, user_ids=[1, 2]
            )
            assert blend.json()["id"] == "household-blend"
            assert emitted.getvalue() == ""

            world.advance(200)
            quick_gate.set()
            assert (await quick).status_code == 200
            world.advance(400)
            slow_gate.set()
            assert (await slow).status_code == 200

    asyncio.run(scenario())

    assert emitted.getvalue() == (
        _line(total_ms=200, recommended_ms=200, rec_profile_ms=200)
        + _line(total_ms=700, recommended_ms=700, rec_profile_ms=700)
    )


def test_timings_change_neither_the_app_contract_nor_general_logging(tmp_path: Path) -> None:
    names = (None, "tasterr", "httpx", "uvicorn", "uvicorn.access", "uvicorn.error")

    def logging_state() -> list[tuple[int, bool, bool, list[logging.Handler]]]:
        loggers = [logging.getLogger(name) for name in names]
        return [(log.level, log.propagate, log.disabled, list(log.handlers)) for log in loggers]

    before = logging_state()
    disabled, enabled, _ = [create_app(_settings(tmp_path, on)) for on in (False, True, True)]

    assert type(enabled) is type(disabled)
    assert enabled.openapi() == disabled.openapi()
    assert logging_state() == before


def test_a_fresh_process_writes_one_line_to_stderr(tmp_path: Path) -> None:
    script = f"""
from fastapi.testclient import TestClient
from tasterr.main import create_app
create_app()
with TestClient(create_app()) as client:
    client.cookies.set("{COOKIE_NAME}", "{SENTINEL}")
    assert client.get("{HOME}?q={SENTINEL}").status_code == 401
    assert client.get("/api/v1/rails").status_code == 401
"""
    result = subprocess.run(
        [sys.executable, "-W", "ignore", "-c", script],
        cwd=tmp_path,
        env=os.environ
        | {
            "DATABASE_PATH": str(tmp_path / "tasterr.db"),
            "TASTERR_SECRET_KEY": SECRET,
            "TASTERR_HOME_TIMINGS": "true",
        },
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == ""
    assert re.fullmatch(
        "home_timings " + " ".join(rf"{n}=\d+" for n in NAMES) + "\n", result.stderr
    )
