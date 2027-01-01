"""Offline signed-in Home comparison. See CONTRIBUTING.md for the paired run."""

import asyncio
import os
import socket
import sys
import time
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from typing import cast
from unittest.mock import patch

import httpx
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from tasterr import cache, main
from tasterr.auth.cookies import COOKIE_NAME
from tasterr.auth.sessions import mint_session
from tasterr.catalog.models import HomeFeed
from tasterr.clients import tmdb
from tasterr.clients.http import create_http_client
from tasterr.db.models import LinkedAccount, Profile, User, utcnow
from tasterr.db.runtime_settings import save_runtime_settings
from tasterr.rails import registry
from tasterr.recommend import service, store
from tasterr.runtime_settings import RuntimeSettings
from tasterr.settings import Settings

NOW = datetime(2026, 1, 15, 12)
SAMPLES = 3
DELAY_MS = 10
GENRES = [{"id": i, "name": f"Genre {i}"} for i in range(1, 7)]
AGES = {"cold": None, "warm": 0, "6m": 360, "50m": 3000, "7h": 25200, "profile": 0}


def page(start: int, media: str = "movie") -> dict[str, object]:
    return {
        "results": [
            {"id": i, "media_type": media, "title": f"Title {i}", "backdrop_path": f"/{i}.jpg"}
            for i in range(start, start + 20)
        ]
    }


def detail(i: int) -> dict[str, object]:
    result: dict[str, object] = {
        "id": i,
        "title": f"Title {i}",
        "genres": GENRES[:2] if i < 380 else GENRES[2:3],
        "vote_average": 6 + i / 200,
        "vote_count": 500,
        "watch/providers": {"results": {"US": {"flatrate": [{"provider_id": 8}] if i % 2 else []}}},
    }
    if 21 <= i <= 23:
        start = 100 + (i - 21) * 30  # Ten titles overlap with the next source.
        result.update(recommendations=page(start), similar=page(start + 20))
    return result


def fixture(request: httpx.Request) -> tuple[str, dict[str, object]]:
    url = request.url
    assert request.method == "GET"
    match url.host, url.path.strip("/").split("/"):
        case "jellyfin.invalid", ["UserItems", "Resume"]:
            items = [
                {
                    "Id": f"{i:032x}",
                    "Type": "Movie",
                    "ProviderIds": {"Tmdb": str(i)},
                    "RunTimeTicks": 100,
                    "UserData": {"LastPlayedDate": NOW.isoformat(), "PlaybackPositionTicks": 50},
                }
                for i in range(30, 34)
            ]
            return "resume", {"Items": items, "TotalRecordCount": len(items)}
        case "jellyfin.invalid", ["Shows", "NextUp"] | ["Items"]:
            return "resume", {"Items": [], "TotalRecordCount": 0}
        case "seerr.invalid", ["api", "v1", "movie" | "tv", key] if key.isdecimal():
            return "scoring", {"mediaInfo": {"status": 5 if int(key) % 3 == 0 else 1}}
        case "tmdb.invalid", ["trending", "all", "day"]:
            return "trending", page(300)
        case "tmdb.invalid", ["genre", "movie", "list"]:
            return "genres", {"genres": GENRES}
        case "tmdb.invalid", ["discover", ("movie" | "tv") as media]:
            genre = int(url.params.get("with_genres", "0"))
            if genre in (1, 2):
                return "top_genres", page(180 + 20 * genre)
            if genre:
                return "explore", page(320 + 20 * genre)
            if url.params["sort_by"] == "primary_release_date.desc":
                assert url.params["primary_release_date.lte"] == NOW.date().isoformat()
                return "discover", page(360)
            return "discover", page(320 if media == "movie" else 340, media)
        case "tmdb.invalid", ["movie" | "tv", key] if key.isdecimal():
            i = int(key)
            if url.params["language"] == "en-US":
                return "facts", detail(i)
            if i <= 20:
                return "list", detail(i)
            if i <= 23:
                return "sources", detail(i)
            return "display", detail(i)
        case _:
            raise AssertionError("Unhandled provider request")


class Providers:
    def __init__(self) -> None:
        self.calls: Counter[str] = Counter()
        self.active: Counter[str] = Counter()
        self.peak: Counter[str] = Counter()
        self.failed = False

    async def respond(self, request: httpx.Request) -> httpx.Response:
        try:
            category, body = fixture(request)
        except Exception:
            self.failed = True  # A degraded rail can swallow a transport error.
            raise
        self.calls[category] += 1
        self.active[category] += 1
        self.peak[category] = max(self.peak[category], self.active[category])
        self.peak["total"] = max(self.peak["total"], self.active.total())
        try:
            await asyncio.sleep(DELAY_MS / 1000)
            return httpx.Response(200, json=body)
        finally:
            self.active[category] -= 1


async def seed(db: AsyncSession) -> str:
    db.add(User(id=1, display_name="Viewer"))
    await db.flush()
    db.add(
        LinkedAccount(
            user_id=1,
            provider="jellyfin",
            external_id=f"{1:032x}",
            display_name="Viewer",
            sync_attempted_at=utcnow(),
        )
    )
    # Separate display details from English taste facts to exercise all three source reads.
    await save_runtime_settings(db, RuntimeSettings(language="es-ES", service_ids=[8]))
    for i in range(1, 24):
        kind = "watchlist" if i <= 20 else "request"
        await store.record_signal(db, 1, "movie", i, kind, NOW - timedelta(hours=24 - i))
    return await mint_session(db, 1)


def check_counts(name: str, calls: Counter[str]) -> None:
    expected: Counter[str] = Counter()
    if name == "cold":
        expected.update(facts=313, genres=1)
    if name in ("cold", "7h"):
        expected.update(list=20, sources=3, display=9)
    if name in ("cold", "7h", "50m"):
        expected.update(trending=1, discover=3, top_genres=2, explore=4)
    if name not in ("warm", "profile"):
        assert calls["scoring"] > 0
        expected.update(resume=3, scoring=calls["scoring"])
    assert calls == expected, (name, calls, expected)


async def sample(name: str) -> tuple[float, bytes, Providers]:
    providers = Providers()
    offset = 0
    monotonic = time.monotonic
    clock = SimpleNamespace(monotonic=lambda: monotonic() + offset)
    http = create_http_client(httpx.MockTransport(providers.respond))
    with (
        TemporaryDirectory(dir="/tmp") as root,
        patch.object(cache, "time", clock),
        patch.object(main, "create_http_client", lambda: http),
    ):
        path = Path(root) / "home.db"
        key = SecretStr("fixture")
        settings = Settings(
            database_path=path,
            static_dir=Path(root),
            tmdb_api_key=key,
            seerr_internal_url="https://seerr.invalid",
            seerr_api_key=key,
            jellyfin_internal_url="https://jellyfin.invalid",
            jellyfin_api_key=key,
            tasterr_secret_key=key,
        )
        assert not os.environ and settings.database_path == path and not path.exists()
        app = main.create_app(settings)
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://home.invalid"
            ) as client,
        ):
            sessions = cast("async_sessionmaker[AsyncSession]", app.state.sessionmaker)
            async with sessions() as db:
                client.cookies.set(COOKIE_NAME, await seed(db))
            prime = None
            age = AGES[name]
            if age is not None:
                prime = await client.get("/api/v1/home")
                prime.raise_for_status()
                check_counts("cold", providers.calls)
                providers.calls.clear()
                providers.peak.clear()
                if name == "profile":
                    async with sessions() as db:
                        profile = await db.get(Profile, 1)
                        assert profile and profile.computed_at == NOW
                        profile.computed_at -= timedelta(hours=25)
                        await db.commit()
                before = monotonic()
                offset = age
                assert time.monotonic is monotonic
                assert before <= asyncio.get_running_loop().time() <= monotonic()
            start = time.perf_counter()
            response = await client.get("/api/v1/home")
            elapsed = (time.perf_counter() - start) * 1000
            response.raise_for_status()
            assert not providers.failed
            check_counts(name, providers.calls)
            if prime is not None:
                assert response.content == prime.content
            async with sessions() as db:
                profile = await db.get(Profile, 1)
                assert profile and profile.computed_at == NOW
    return elapsed, response.content, providers


async def benchmark() -> None:
    reference: bytes | None = None
    for name in AGES:
        times: list[float] = []
        peaks: Counter[str] = Counter()
        counts: Counter[str] | None = None
        for _ in range(SAMPLES):
            elapsed, feed, providers = await sample(name)
            if reference is None:
                parsed = HomeFeed.model_validate_json(feed)
                assert len(parsed.rails) == 9 and len(parsed.hero) == 5
                reference = feed
            assert feed == reference, name
            assert counts is None or counts == providers.calls
            counts = providers.calls
            peaks |= providers.peak
            times.append(elapsed)
        print(
            f"{name} median={median(times):.1f}ms worst={max(times):.1f}ms",
            f"calls={dict(counts or {})} peaks={dict(peaks) or {'total': 0}}",
            file=sys.stderr,
        )
    assert reference
    print(reference.decode())


if __name__ == "__main__":
    day = SimpleNamespace(today=NOW.date)
    with (
        patch.object(os, "environ", dict[str, str]()),
        patch.object(socket.socket, "connect", side_effect=AssertionError("Offline")) as net,
        patch.object(tmdb, "BASE", "https://tmdb.invalid"),
        patch.object(registry, "date", day),
        patch.object(service, "date", day),
        patch.object(service, "utcnow", lambda: NOW),
        patch.object(store, "utcnow", lambda: NOW),
    ):
        asyncio.run(benchmark())
        net.assert_not_called()
