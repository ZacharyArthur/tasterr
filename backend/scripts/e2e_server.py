# FastAPI consumes these nested handlers through decorators at runtime.
# pyright: reportUnusedFunction=false

"""Hermetic real-backend server for the Playwright smoke journey.

The normal application serves the compiled SPA and uses its normal database,
session, catalog, and request paths. The upstream services are replaced with
small local fixtures mounted under a test-only API prefix.
"""

from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC
from math import ceil
from os import environ, utime
from pathlib import Path
from shutil import copyfile, copytree
from tempfile import TemporaryDirectory
from typing import Annotated, Literal

import uvicorn
from fastapi import APIRouter, Depends, FastAPI, Header
from fastapi.responses import JSONResponse
from pydantic import BaseModel, SecretStr
from pydantic_settings import BaseSettings, PydanticBaseSettingsSource
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.types import Receive, Scope, Send

from tasterr.auth.deps import AuthedSession, get_db, require_session
from tasterr.clients import fribb, tenrai, tmdb, trakt
from tasterr.clients.seerr import SeerrPermission
from tasterr.db.models import LinkedAccount, User, utcnow
from tasterr.main import HASHED_BUNDLE, SpaFallback, create_app
from tasterr.recommend.store import record_signal
from tasterr.settings import Settings

HOST = "127.0.0.1"
PORT = int(environ.get("TASTERR_E2E_PORT", "8765"))
ORIGIN = f"http://{HOST}:{PORT}"
FIXTURE_PREFIX = "/api/_e2e"
DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"
TMDB_BASE = f"{ORIGIN}{FIXTURE_PREFIX}/tmdb/3"
SEERR_BASE = f"{ORIGIN}{FIXTURE_PREFIX}/seerr"
E2E_EMAIL = "viewer@example.invalid"
E2E_PASSWORD = "placeholder-password"
E2E_SEERR_COOKIE = "connect.sid=e2e-session"
SCREENSHOTS = environ.get("TASTERR_E2E_SCREENSHOTS") == "1"
JELLYFIN_USER_ID = f"{1:032x}"


class FixtureSettings(Settings):
    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        # Captures must never inherit operator credentials or destinations.
        return (init_settings,)


class LocalLoginBody(BaseModel):
    email: str
    password: str


class RequestBody(BaseModel):
    mediaType: Literal["movie", "tv"]
    mediaId: int
    seasons: Literal["all"] | list[int] | None = None
    is4k: bool = False
    serverId: int | None = None
    profileId: int | None = None
    rootFolder: str | None = None


@dataclass(frozen=True)
class E2EHarness:
    app: FastAPI
    root: Path
    settings: Settings


def _summary(tmdb_id: int, media_type: Literal["movie", "tv"] = "movie") -> dict[str, object]:
    title = f"Fixture {'Movie' if media_type == 'movie' else 'Show'} {tmdb_id}"
    item: dict[str, object] = {
        "id": tmdb_id,
        "media_type": media_type,
        "overview": "Invented catalog data used only by the local browser smoke.",
        "poster_path": f"/fixture-poster-{tmdb_id}.svg" if SCREENSHOTS else None,
        "backdrop_path": f"/fixture-backdrop-{tmdb_id}.svg" if SCREENSHOTS else None,
        "vote_average": 8.1,
        "popularity": 100.0 - tmdb_id % 10,
        "genre_ids": [28],
        "original_language": "en",
    }
    if media_type == "movie":
        item.update(title=title, release_date="2026-01-15")
    else:
        item.update(name=title, first_air_date="2026-01-15")
    return item


def _page(media_type: Literal["movie", "tv"] = "movie") -> dict[str, object]:
    results = [_summary(tmdb_id, media_type) for tmdb_id in range(101, 129 if SCREENSHOTS else 108)]
    return {"page": 1, "total_pages": 1, "total_results": len(results), "results": results}


MULTI_SEASON_SHOW = 106
ANIME_MOVIE, ANIME_RELATED_MOVIE, ANIME_PARTIAL_SHOW = 301, 302, 303
# Seerr MediaStatus: 4 partially available, 5 available.
LIBRARY_STATUS = {102: 5, 104: 5, ANIME_PARTIAL_SHOW: 4}


def _anime(mal_id: int, title: str, members: int, kind: str = "TV") -> dict[str, object]:
    poster = f"https://cdn.myanimelist.net/images/anime/1000/{mal_id}"
    return {
        "mal_id": mal_id,
        "images": {
            "jpg": {"image_url": f"{poster}.jpg", "large_image_url": f"{poster}l.jpg"},
        },
        "title": f"Romanized {title}",
        "title_english": title,
        "title_japanese": f"架空の作品{mal_id}",
        "type": kind,
        "episodes": 1 if kind == "Movie" else 12,
        "aired": {"from": "2026-01-10T00:00:00+00:00", "to": None},
        "rating": "PG-13 - Teens 13 or older",
        "score": 8.25,
        "members": members,
        "season": "winter",
        "year": 2026,
        "genres": [{"mal_id": 1, "type": "anime", "name": "Action"}],
        "explicit_genres": [],
    }


# Ascending MAL ID, like the upstream read. The journey titles have the fewest
# members, so they render below a screenful of filler.
WINTER_ANIME = [
    *(_anime(90000 + n, f"Winter Filler {n}", 100_000 - n) for n in range(1, 31)),
    _anime(90101, "Copper Comet", 300, "Movie"),
    _anime(90102, "Harbor Signals Season 2", 200),
    _anime(90103, "Ember Lantern Season 3 Part 2", 100),
]


def _seasons() -> list[dict[str, object]]:
    return [
        {
            "season_number": n,
            "name": "Specials" if n == 0 else f"Season {n}",
            "episode_count": 4 if n == 0 else 10,
            "air_date": "2026-01-15",
        }
        for n in range(4)
    ]


def _detail(tmdb_id: int, media_type: Literal["movie", "tv"]) -> dict[str, object]:
    title = f"Fixture {'Movie' if media_type == 'movie' else 'Show'} {tmdb_id}"
    detail: dict[str, object] = {
        "id": tmdb_id,
        "overview": "Invented detail data served by the local E2E fixture.",
        "poster_path": f"/fixture-poster-{tmdb_id}.svg" if SCREENSHOTS else None,
        "backdrop_path": f"/fixture-backdrop-{tmdb_id}.svg" if SCREENSHOTS else None,
        "vote_average": 8.1,
        "vote_count": 500,
        "popularity": 90.0,
        "original_language": "en",
        "tagline": "A deterministic test fixture",
        "genres": [{"id": 28, "name": "Action"}],
        "videos": {"results": []},
        "images": {"logos": []},
        "credits": {"cast": [], "crew": []},
        "recommendations": {
            "page": 1,
            "total_pages": 1,
            "results": [_summary(ANIME_RELATED_MOVIE)] if tmdb_id == ANIME_MOVIE else [],
        },
        "similar": {"page": 1, "total_pages": 1, "results": []},
        "watch/providers": {"results": {"US": {"flatrate": [], "rent": [], "buy": []}}},
        "release_dates": {
            "results": [{"iso_3166_1": "US", "release_dates": [{"certification": "PG"}]}]
        },
        "content_ratings": {"results": [{"iso_3166_1": "US", "rating": "TV-PG"}]},
        "keywords": {"keywords": [{"id": 1, "name": "fixture"}]},
    }
    if media_type == "movie":
        detail.update(title=title, release_date="2026-01-15", runtime=101)
    else:
        detail.update(
            name=title,
            first_air_date="2026-01-15",
            episode_run_time=[45],
            number_of_seasons=3 if tmdb_id == MULTI_SEASON_SHOW else 1,
            seasons=_seasons() if tmdb_id == MULTI_SEASON_SHOW else [],
            created_by=[],
        )
    return detail


def build_fixture_router() -> APIRouter:
    router = APIRouter(prefix=FIXTURE_PREFIX, include_in_schema=False)
    states: dict[tuple[str, int], dict[str, int]] = {}

    if SCREENSHOTS:

        @router.post("/screenshots/seed", status_code=204)
        async def _seed_screenshots(
            db: Annotated[AsyncSession, Depends(get_db)],
            authed: Annotated[AuthedSession, Depends(require_session)],
        ) -> None:
            guest = User(display_name="Demo guest", taste_onboarding_seen=True)
            db.add(guest)
            await db.flush()
            db.add(
                LinkedAccount(
                    user_id=authed.user.id,
                    provider="jellyfin",
                    external_id=JELLYFIN_USER_ID,
                    display_name="Demo Jellyfin member",
                    sync_attempted_at=utcnow(),
                    sync_synced_at=utcnow(),
                )
            )
            for tmdb_id in (200, 201):
                await record_signal(db, authed.user.id, "movie", tmdb_id, "watched_jellyfin")
            for tmdb_id in (202, 203):
                await record_signal(db, guest.id, "movie", tmdb_id, "request")
            await db.commit()

        @router.get("/jellyfin/UserItems/Resume")
        async def _resume() -> dict[str, object]:
            return {
                "Items": [
                    {
                        "Id": f"{tmdb_id:032x}",
                        "Type": "Movie",
                        "ProviderIds": {"Tmdb": str(tmdb_id)},
                        "RunTimeTicks": 10000,
                        "UserData": {
                            "LastPlayedDate": "2026-10-30T18:00:00Z",
                            "PlaybackPositionTicks": (tmdb_id - 100) * 1500,
                        },
                    }
                    for tmdb_id in range(101, 105)
                ],
                "TotalRecordCount": 4,
            }

        @router.get("/jellyfin/Shows/NextUp")
        @router.get("/jellyfin/Items")
        async def _empty_jellyfin_items() -> dict[str, object]:
            return {"Items": [], "TotalRecordCount": 0}

    @router.post("/trakt/oauth/device/code")
    async def _trakt_device() -> dict[str, object]:
        return {
            "device_code": "e2e-device",
            "user_code": "TEST1234",
            "interval": 1,
            "expires_in": 600,
            "verification_url": "https://untrusted.invalid",
        }

    @router.post("/trakt/oauth/device/token")
    async def _trakt_token() -> dict[str, object]:
        return {
            "access_token": "e2e-access",
            "refresh_token": "e2e-refresh",
            "created_at": int(utcnow().replace(tzinfo=UTC).timestamp()),
            "expires_in": 3600,
        }

    @router.get("/trakt/users/settings")
    async def _trakt_user() -> dict[str, object]:
        return {"user": {"username": "Fixture Trakt member", "ids": {"uuid": "e2e-trakt-uuid"}}}

    @router.get("/trakt/sync/history/{kind}")
    async def _trakt_history(kind: str) -> JSONResponse:
        items = (
            [{"movie": {"ids": {"tmdb": 105}}, "watched_at": utcnow().isoformat() + "Z"}]
            if kind == "movies"
            else []
        )
        return JSONResponse(
            items, headers={"X-Pagination-Page-Count": "1", "X-Pagination-Limit": "250"}
        )

    @router.get("/trakt/sync/last_activities")
    async def _trakt_activities() -> dict[str, object]:
        return {}

    @router.get("/seerr/api/v1/user/{user_id}")
    async def _user(user_id: int) -> dict[str, int]:
        return {
            "id": user_id,
            "permissions": SeerrPermission.REQUEST
            | SeerrPermission.REQUEST_4K
            | SeerrPermission.REQUEST_ADVANCED,
        }

    @router.get("/seerr/api/v1/settings/public")
    async def _public_settings() -> dict[str, bool | int]:
        return {
            "enableSpecialEpisodes": True,
            "partialRequestsEnabled": True,
            "mediaServerType": 1,
            "mediaServerLogin": True,
            "localLogin": True,
        }

    @router.get("/seerr/api/v1/service/{service}")
    async def _servers(service: Literal["radarr", "sonarr"]) -> list[dict[str, object]]:
        return [
            {
                "id": number,
                "name": f"{service} {'4K' if number else 'Standard'}",
                "is4k": bool(number),
                "isDefault": True,
                "activeProfileId": 7,
                "activeDirectory": "/4k" if number else "/media",
            }
            for number in (0, 1)
        ]

    @router.get("/seerr/api/v1/service/{service}/{server_id}")
    async def _server_detail(
        service: Literal["radarr", "sonarr"], server_id: int
    ) -> dict[str, object]:
        server = (await _servers(service))[server_id]
        return {
            "server": server,
            "profiles": [{"id": 7, "name": "Default"}],
            "rootFolders": [{"id": 1, "path": server["activeDirectory"]}],
        }

    @router.get("/ready")
    async def _ready() -> dict[str, bool]:
        return {"ready": True}

    @router.post("/seerr/api/v1/auth/local")
    async def _local_login(payload: LocalLoginBody) -> JSONResponse:
        if payload.email != E2E_EMAIL or payload.password != E2E_PASSWORD:
            return JSONResponse(status_code=401, content={"message": "Invalid credentials"})
        response = JSONResponse({"id": 7001, "email": E2E_EMAIL})
        response.set_cookie("connect.sid", "e2e-session", httponly=True)
        return response

    @router.get("/seerr/api/v1/auth/me")
    async def _auth_me(cookie: Annotated[str | None, Header()] = None) -> JSONResponse:
        if cookie != E2E_SEERR_COOKIE:
            return JSONResponse(status_code=403, content={"message": "Invalid session"})
        return JSONResponse({**await _user(7001), "displayName": "E2E Viewer", "email": E2E_EMAIL})

    @router.get("/seerr/api/v1/request")
    async def _request_history() -> dict[str, list[object]]:
        return {"results": []}

    @router.post("/seerr/api/v1/request")
    async def _create_request(
        payload: RequestBody, cookie: Annotated[str | None, Header()] = None
    ) -> JSONResponse:
        if cookie != E2E_SEERR_COOKIE:
            return JSONResponse(status_code=403, content={"message": "Invalid session"})
        if payload.mediaType == "tv" and not payload.seasons:
            return JSONResponse(status_code=422, content={"message": "Seasons required"})
        if payload.mediaType == "tv" and payload.mediaId == 105 and payload.seasons != "all":
            return JSONResponse(status_code=422, content={"message": "Whole series required"})
        if payload.mediaId < 1:
            return JSONResponse(status_code=422, content={"message": "Invalid title"})
        info = states.setdefault(
            (payload.mediaType, payload.mediaId),
            {"status": LIBRARY_STATUS.get(payload.mediaId, 1), "status4k": 1},
        )
        info["status4k" if payload.is4k else "status"] = 2
        return JSONResponse(status_code=201, content={"media": info})

    @router.get("/seerr/api/v1/{media_type}/{tmdb_id}")
    async def _media_status(media_type: Literal["movie", "tv"], tmdb_id: int) -> JSONResponse:
        info = states.get((media_type, tmdb_id))
        if info is None and tmdb_id in LIBRARY_STATUS:
            info = {"status": LIBRARY_STATUS[tmdb_id], "status4k": 1}
        if info is not None:
            return JSONResponse(content={"mediaInfo": info})
        return JSONResponse(status_code=404, content={"message": "Not requested"})

    @router.get("/tmdb/3/genre/{media_type}/list")
    async def _genres(media_type: Literal["movie", "tv"]) -> dict[str, list[object]]:
        del media_type
        return {"genres": []}

    @router.get("/tmdb/3/trending/{media_type}/{window}")
    async def _trending(media_type: str, window: str) -> dict[str, object]:
        del media_type, window
        return _page()

    @router.get("/tmdb/3/discover/{media_type}")
    async def _discover(media_type: Literal["movie", "tv"]) -> dict[str, object]:
        return _page(media_type)

    @router.get("/tmdb/3/search/multi")
    async def _search() -> dict[str, object]:
        return _page()

    @router.get("/tmdb/3/{media_type}/{tmdb_id}")
    async def _title_detail(media_type: Literal["movie", "tv"], tmdb_id: int) -> dict[str, object]:
        return _detail(tmdb_id, media_type)

    @router.get("/tenrai/v1/seasons")
    async def _anime_seasons() -> dict[str, object]:
        # Fixed past quarters keep the default selection independent of the clock.
        return {
            "pagination": {"last_visible_page": 1, "has_next_page": False},
            "data": [{"year": 2026, "seasons": ["winter", "spring"]}],
        }

    @router.get("/tenrai/v1/seasons/{year}/{season}")
    async def _anime_season(
        year: int, season: str, page: int = 1, limit: int = 25
    ) -> dict[str, object]:
        entries = WINTER_ANIME if (year, season) == (2026, "winter") else []
        shown = entries[(page - 1) * limit : page * limit]
        last_page = max(1, ceil(len(entries) / limit))
        return {
            "pagination": {
                "last_visible_page": last_page,
                "has_next_page": page < last_page,
                "current_page": page,
                "items": {"count": len(shown), "total": len(entries), "per_page": limit},
            },
            "data": shown,
        }

    @router.get("/fribb/anime-list-full.json")
    async def _anime_mappings() -> list[dict[str, object]]:
        # Ember Lantern is deliberately absent, so it stays unresolved.
        return [
            {"mal_id": 90101, "type": "MOVIE", "themoviedb_id": {"movie": [ANIME_MOVIE]}},
            {"mal_id": 90102, "type": "TV", "themoviedb_id": {"tv": ANIME_PARTIAL_SHOW}},
        ]

    return router


@contextmanager
def e2e_harness(static_dir: Path | None = None) -> Generator[E2EHarness]:
    """Build the normal app around disposable state, then remove all state."""
    compiled_spa = static_dir or DIST
    original_tmdb_base = tmdb.BASE
    original_trakt_auth, original_trakt_api = trakt.AUTH_BASE, trakt.API_BASE
    original_tenrai_base, original_fribb_base = tenrai.BASE, fribb.BASE
    with TemporaryDirectory(prefix="tasterr-e2e-") as temporary:
        root = Path(temporary)
        settings = FixtureSettings(
            tmdb_api_key=SecretStr("e2e-tmdb-placeholder"),
            seerr_internal_url=SEERR_BASE,
            seerr_api_key=SecretStr("e2e-seerr-placeholder"),
            tasterr_secret_key=SecretStr("e2e-session-placeholder"),
            trakt_client_id=SecretStr("e2e-trakt-placeholder"),
            jellyfin_internal_url=f"{ORIGIN}{FIXTURE_PREFIX}/jellyfin" if SCREENSHOTS else None,
            jellyfin_api_key=SecretStr("e2e-jellyfin-placeholder") if SCREENSHOTS else None,
            database_path=root / "tasterr.db",
            static_dir=compiled_spa,
        )
        tmdb.BASE = TMDB_BASE
        trakt.AUTH_BASE = trakt.API_BASE = f"{ORIGIN}{FIXTURE_PREFIX}/trakt"
        tenrai.BASE = f"{ORIGIN}{FIXTURE_PREFIX}/tenrai/v1"
        fribb.BASE = f"{ORIGIN}{FIXTURE_PREFIX}/fribb/anime-list-full.json"
        try:
            app = create_app(settings)
            app.include_router(build_fixture_router())
            yield E2EHarness(app=app, root=root, settings=settings)
        finally:
            tmdb.BASE = original_tmdb_base
            trakt.AUTH_BASE, trakt.API_BASE = original_trakt_auth, original_trakt_api
            tenrai.BASE, fribb.BASE = original_tenrai_base, original_fribb_base


def main() -> None:
    if not (DIST / "index.html").is_file():
        raise SystemExit("Frontend build missing. Run 'just e2e' to build and test the app.")
    with TemporaryDirectory() as temp, e2e_harness(copytree(DIST, Path(temp) / "app")) as harness:
        index = harness.settings.static_dir / "index.html"
        current = index.read_bytes()

        @harness.app.post(f"{FIXTURE_PREFIX}/shell")
        async def _switch_shell(previous: bool) -> None:
            # Age the disposable page so Chromium can reuse it heuristically without no-cache.
            index.write_bytes(b"<title>Previous build</title>" if previous else current)
            if previous:
                utime(index, (1_700_000_000, 1_700_000_000))

        # Serve a runnable older Home while /index.html already reports the new build.
        old_root = Path(temp) / "previous"
        old_root.mkdir()
        older = current
        for asset in (index.parent / "assets").iterdir():
            if HASHED_BUNDLE.fullmatch(f"assets/{asset.name}") and asset.name.encode() in current:
                alias = asset.with_name(f"index-old00001{asset.suffix}")
                copyfile(asset, alias)
                older = older.replace(asset.name.encode(), alias.name.encode())
        (old_root / "index.html").write_bytes(older)
        old_home = SpaFallback(harness.app, old_root)
        mode = "current"

        @harness.app.post(f"{FIXTURE_PREFIX}/upgrade")
        async def _upgrade(home: Literal["once", "always", "current"]) -> None:
            nonlocal mode
            mode = home

        async def serve(scope: Scope, receive: Receive, send: Send) -> None:
            nonlocal mode
            if scope["type"] == "http" and scope["path"] == "/" and mode != "current":
                if mode == "once":
                    mode = "current"
                await old_home(scope, receive, send)
                return
            await harness.app(scope, receive, send)

        uvicorn.run(serve, host=HOST, port=PORT, log_level="warning")


if __name__ == "__main__":
    main()
