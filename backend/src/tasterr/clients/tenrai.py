"""Bounded, credential-free reads of the public MyAnimeList catalog via Tenrai.

Only complete, sanitized loads are cached. Calls are serialized process-wide, and
a throttled or blocked response suppresses every key until its cooldown ends.
"""

import asyncio
import logging
import re
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Annotated, Literal, TypeVar

import httpx
from pydantic import BaseModel, BeforeValidator, ConfigDict, Field

from tasterr.cache import Cache, CacheOpts
from tasterr.clients.errors import UpstreamUnavailable

BASE = "https://api.tenrai.org/v1"
TIMEOUT_SECONDS = 10.0
LOAD_SECONDS = 30.0
CALL_GAP_SECONDS = 0.5
FAILURE_COOLDOWN_SECONDS = 30.0
DEFAULT_RETRY_AFTER = 60
MAX_RETRY_AFTER = 86_400
MAX_RESPONSE_BYTES = 4 * 1024 * 1024
MAX_PAGES = 20
PAGE_SIZE = 100
OPTS = CacheOpts(ttl=6 * 60 * 60, stale=24 * 60 * 60)

QUARTERS = ("winter", "spring", "summer", "fall")
AnimeFormat = Literal["TV", "Movie", "ONA", "OVA", "Special", "TV Special"]
_FORMATS: dict[str | None, AnimeFormat] = {
    "TV": "TV",
    "Movie": "Movie",
    "ONA": "ONA",
    "OVA": "OVA",
    "Special": "Special",
    "TV Special": "TV Special",
}
_EXPLICIT_GENRES = {"hentai", "erotica"}
# MAL serves the large rendition of a numeric image under an "l" suffix.
_POSTER = re.compile(
    r"https://cdn\.myanimelist\.net/images/anime/[0-9]+/[0-9]+l?\.(?:jpg|jpeg|png|webp)"
)

logger = logging.getLogger("tasterr.tenrai")
M = TypeVar("M", bound=BaseModel)
T = TypeVar("T")


@dataclass(frozen=True, slots=True)
class AnimeEntry:
    mal_id: int
    title: str
    primary: str
    japanese: str | None
    format: AnimeFormat
    episodes: int | None
    start_year: int | None
    continuing: bool
    members: int | None
    score: float | None
    poster_url: str | None


def _lower(value: object) -> object:
    return value.lower() if isinstance(value, str) else value


class _Model(BaseModel):
    model_config = ConfigDict(strict=True, extra="ignore", allow_inf_nan=False)


class _InventoryPagination(_Model):
    has_next_page: bool
    current_page: int = Field(default=1, ge=1, le=1)
    last_visible_page: int = Field(default=1, ge=0, le=1)


class _InventoryYear(_Model):
    year: int = Field(ge=1000, le=9999)
    seasons: list[Annotated[Literal["winter", "spring", "summer", "fall"], BeforeValidator(_lower)]]


class _Inventory(_Model):
    pagination: _InventoryPagination
    data: list[_InventoryYear]


class _Items(_Model):
    total: int = Field(ge=0, le=MAX_PAGES * PAGE_SIZE)


class _SeasonPagination(_Model):
    has_next_page: bool
    items: _Items
    current_page: int | None = Field(default=None, ge=1)
    last_visible_page: int | None = Field(default=None, ge=0)


class _Named(_Model):
    name: str


class _Aired(_Model):
    start: str | None = Field(default=None, alias="from")


class _ImageUrls(_Model):
    image_url: str | None = None
    large_image_url: str | None = None


class _Images(_Model):
    jpg: _ImageUrls | None = None


class _Anime(_Model):
    mal_id: int = Field(gt=0, le=2**31 - 1)
    title: str = Field(min_length=1)
    title_english: str | None = None
    title_japanese: str | None = None
    type: str | None = None
    rating: str | None = None
    genres: tuple[_Named, ...] = ()
    explicit_genres: tuple[_Named, ...] = ()
    episodes: int | None = Field(default=None, ge=0)
    members: int | None = Field(default=None, ge=0)
    score: float | None = Field(default=None, ge=0, le=10)
    year: int | None = None
    season: str | None = None
    aired: _Aired | None = None
    images: _Images | None = None


class _SeasonPage(_Model):
    pagination: _SeasonPagination
    data: list[_Anime] = Field(max_length=PAGE_SIZE)


class _Throttled(UpstreamUnavailable):
    """Tenrai refused this call; every key is now cooling down."""


class _Suppressed(UpstreamUnavailable):
    """No call was made because a cooldown is active."""


class TenraiClient:
    """One instance is shared process-wide: it owns the cache, pacing and cooldowns."""

    def __init__(self, http: httpx.AsyncClient) -> None:
        self._http = http
        self._cache = Cache(maxsize=32)
        self._slot = asyncio.Lock()
        self._next_call = 0.0
        self._blocked_until = 0.0
        self._failed_until: dict[str, float] = {}

    async def inventory(self) -> list[tuple[int, str]]:
        """Published (year, season) pairs in calendar order."""
        return await self._cached("inventory", self._read_inventory)

    async def season(self, year: int, season: str) -> list[AnimeEntry]:
        """Every eligible entry of one published season, most members first."""
        quarter = (year, QUARTERS.index(season))
        return await self._cached(f"{year}/{season}", lambda: self._read_season(quarter))

    async def _cached(self, key: str, read: Callable[[], Awaitable[T]]) -> T:
        # A cancelled match may release the same-key cache lock to a queued reader.
        deadline = asyncio.get_running_loop().time() + LOAD_SECONDS

        async def load() -> T:
            if time.monotonic() < self._failed_until.get(key, 0.0):
                raise _Suppressed("tenrai cooling down")
            try:
                async with asyncio.timeout_at(deadline):
                    return await read()
            except _Suppressed:
                raise
            except _Throttled:
                logger.warning("tenrai: load throttled")
                raise
            except (UpstreamUnavailable, TimeoutError):
                self._failed_until[key] = time.monotonic() + FAILURE_COOLDOWN_SECONDS
                logger.warning("tenrai: load failed")
                raise UpstreamUnavailable("tenrai load failed") from None

        return await self._cache.cached(key, OPTS, load)

    async def _read_inventory(self) -> list[tuple[int, str]]:
        page = await self._get("/seasons", {}, _Inventory)
        if page.pagination.has_next_page:
            raise UpstreamUnavailable("tenrai incomplete inventory")
        pairs = {(row.year, season) for row in page.data for season in row.seasons}
        return sorted(pairs, key=lambda pair: (pair[0], QUARTERS.index(pair[1])))

    async def _read_season(self, quarter: tuple[int, int]) -> list[AnimeEntry]:
        path = f"/seasons/{quarter[0]}/{QUARTERS[quarter[1]]}"
        rows: dict[int, _Anime | None] = {}
        total: int | None = None
        last_page: int | None = None
        for number in range(1, MAX_PAGES + 1):
            page = await self._get(
                path,
                {
                    "continuing": "true",
                    "order_by": "mal_id",
                    "sort": "asc",
                    "limit": PAGE_SIZE,
                    "page": number,
                },
                _SeasonPage,
            )
            paging = page.pagination
            if total is not None and paging.items.total != total:
                raise UpstreamUnavailable("tenrai inconsistent total")
            total = paging.items.total
            if "current_page" in paging.model_fields_set and paging.current_page != number:
                raise UpstreamUnavailable("tenrai unexpected page")
            if "last_visible_page" in paging.model_fields_set:
                last = paging.last_visible_page
                if last is None or (last_page is not None and last != last_page):
                    raise UpstreamUnavailable("tenrai inconsistent last page")
                last_page = last
            if last_page is not None:
                # An empty season may report zero pages on the first read.
                final = 1 if last_page == 0 and total == 0 else last_page
                if number > final or paging.has_next_page != (number < final):
                    raise UpstreamUnavailable("tenrai inconsistent pagination")
            for row in page.data:
                # Explicit metadata on any page vetoes the entire ID, but still counts.
                if _explicit(row):
                    rows[row.mal_id] = None
                else:
                    rows.setdefault(row.mal_id, row)
            if not paging.has_next_page:
                break
        else:
            raise UpstreamUnavailable("tenrai too many pages")
        if len(rows) != total:
            raise UpstreamUnavailable("tenrai incomplete season")
        entries = [
            entry
            for row in rows.values()
            if row is not None and (entry := _normalize(row, quarter))
        ]
        return sorted(entries, key=lambda e: (e.members is None, -(e.members or 0), e.mal_id))

    async def _get(self, path: str, params: dict[str, str | int], model: type[M]) -> M:
        async with self._slot:
            if time.monotonic() < self._blocked_until:
                raise _Suppressed("tenrai cooling down")
            await asyncio.sleep(max(0.0, self._next_call - time.monotonic()))
            try:
                async with (
                    asyncio.timeout(TIMEOUT_SECONDS),
                    self._http.stream(
                        "GET",
                        BASE + path,
                        params=params,
                        timeout=TIMEOUT_SECONDS,
                        follow_redirects=False,
                    ) as response,
                ):
                    if response.status_code in (403, 429, 503):
                        self._blocked_until = time.monotonic() + _retry_after(response)
                        raise _Throttled("tenrai throttled")
                    if response.status_code != 200:
                        raise UpstreamUnavailable("tenrai unavailable")
                    data = bytearray()
                    async for chunk in response.aiter_bytes():
                        if len(data) + len(chunk) > MAX_RESPONSE_BYTES:
                            raise UpstreamUnavailable("tenrai response too large")
                        data.extend(chunk)
            except (httpx.HTTPError, TimeoutError):
                raise UpstreamUnavailable("tenrai request failed") from None
            finally:
                self._next_call = time.monotonic() + CALL_GAP_SECONDS
        try:
            return model.model_validate_json(bytes(data))
        except ValueError:
            raise UpstreamUnavailable("tenrai invalid response") from None


def _retry_after(response: httpx.Response) -> int:
    value = response.headers.get("Retry-After", "")
    try:
        seconds = int(value) if value.isdecimal() else DEFAULT_RETRY_AFTER
    except ValueError:  # Python refuses to convert absurdly long digit strings.
        seconds = DEFAULT_RETRY_AFTER
    return min(max(seconds, 1), MAX_RETRY_AFTER)


def _explicit(row: _Anime) -> bool:
    return (row.rating or "").strip().lower().startswith("rx") or any(
        genre.name.strip().lower() in _EXPLICIT_GENRES
        for genre in (*row.genres, *row.explicit_genres)
    )


def _normalize(row: _Anime, quarter: tuple[int, int]) -> AnimeEntry | None:
    kind = _FORMATS.get(row.type)
    if kind is None:
        return None
    title = (row.title_english or "").strip() or row.title.strip()
    if not title:
        raise UpstreamUnavailable("tenrai missing title")
    premiere = (row.season or "").lower()
    return AnimeEntry(
        mal_id=row.mal_id,
        title=title,
        primary=row.title,
        japanese=(row.title_japanese or "").strip() or None,
        format=kind,
        episodes=row.episodes,
        start_year=_start_year(row.aired),
        continuing=kind == "TV"
        and row.year is not None
        and 1000 <= row.year <= 9999
        and premiere in QUARTERS
        and (row.year, QUARTERS.index(premiere)) < quarter,
        members=row.members,
        score=row.score,
        poster_url=_poster_url(row.images),
    )


def _start_year(aired: _Aired | None) -> int | None:
    # Tenrai shortens partly known dates to "2027" or "2027-04".
    value = (aired and aired.start) or ""
    if re.fullmatch(r"[0-9]{4}", value):
        value += "-01-01"
    elif re.fullmatch(r"[0-9]{4}-[0-9]{2}", value):
        value += "-01"
    elif not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}(?:T[0-9]{2}:[0-9]{2}.*)?", value):
        return None
    try:
        return datetime.fromisoformat(value).year
    except ValueError:
        return None


def _poster_url(images: _Images | None) -> str | None:
    if images is None or images.jpg is None:
        return None
    for url in (images.jpg.large_image_url, images.jpg.image_url):
        if url is not None and _POSTER.fullmatch(url):
            return url
    return None
