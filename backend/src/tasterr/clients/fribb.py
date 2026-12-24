"""One shared, on-demand snapshot of Fribb's public MAL to TMDB mappings."""

import asyncio
import logging
from contextlib import suppress
from time import monotonic
from typing import Annotated, TypedDict

import httpx
from pydantic import Field, TypeAdapter, ValidationError

from tasterr.catalog.models import MAX_TMDB_ID, MediaType
from tasterr.clients.http import TIMEOUT_SECONDS

BASE = "https://raw.githubusercontent.com/Fribb/anime-lists/master/anime-list-full.json"
MAX_RESPONSE_BYTES = 16 * 1024 * 1024
REFRESH_SECONDS = 30
READER_SECONDS = 3
COOLDOWN_SECONDS = 5 * 60
FRESH_SECONDS = 24 * 3600
STALE_SECONDS = 7 * FRESH_SECONDS
_logger = logging.getLogger(__name__)

type Target = tuple[MediaType, int]
type Index = dict[int, Target | None]
type _Id = Annotated[int, Field(gt=0, le=MAX_TMDB_ID)]


class _Row(TypedDict, total=False):
    mal_id: _Id
    themoviedb_id: object


_ROWS = TypeAdapter(list[_Row])
_TARGETS = TypeAdapter(dict[MediaType, _Id | list[_Id]])


def _target(value: object) -> Target | None:
    try:
        targets = _TARGETS.validate_python(value, strict=True)
    except ValidationError:
        return None
    if len(targets) != 1:
        return None
    ((kind, ids),) = targets.items()
    if isinstance(ids, int):
        return kind, ids
    if len(set(ids)) != 1:
        return None
    return kind, ids[0]


def _parse(data: bytearray) -> Index:
    index: Index = {}
    for row in _ROWS.validate_json(data, strict=True):
        if "mal_id" not in row or "themoviedb_id" not in row:
            continue
        key = row["mal_id"]
        target = _target(row["themoviedb_id"])
        # Once a declaration is malformed or conflicting, later rows cannot clear it.
        if index.setdefault(key, target) != target:
            index[key] = None
    if not index:
        # An empty feed cannot establish that every title lacks a mapping.
        raise ValueError("empty mapping index")
    return index


class FribbClient:
    def __init__(self, http: httpx.AsyncClient) -> None:
        self._http = http
        self._index: Index | None = None
        self._fresh_until = 0.0
        self._retry_at = 0.0
        self._task: asyncio.Task[None] | None = None

    async def index(self) -> Index | None:
        """Only a missing key in a usable snapshot confirms absence."""
        now = monotonic()
        if now >= self._fresh_until and now >= self._retry_at:
            if self._task is None or self._task.done():
                self._task = asyncio.create_task(self._refresh())
            with suppress(TimeoutError):
                async with asyncio.timeout(READER_SECONDS):
                    await asyncio.shield(self._task)
        return self._index if monotonic() < self._fresh_until + STALE_SECONDS else None

    async def _refresh(self) -> None:
        try:
            async with asyncio.timeout(REFRESH_SECONDS):
                data = bytearray()
                async with self._http.stream(
                    "GET", BASE, timeout=TIMEOUT_SECONDS, follow_redirects=False
                ) as response:
                    if response.status_code != 200:
                        raise ValueError
                    async for chunk in response.aiter_bytes():
                        if len(data) + len(chunk) > MAX_RESPONSE_BYTES:
                            raise ValueError
                        data.extend(chunk)
                snapshot = await asyncio.to_thread(_parse, data)
        except (httpx.HTTPError, TimeoutError, ValueError):
            self._retry_at = monotonic() + COOLDOWN_SECONDS
            _logger.warning("Fribb refresh failed")
            return
        self._index = snapshot
        self._fresh_until = monotonic() + FRESH_SECONDS

    async def close(self) -> None:
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
