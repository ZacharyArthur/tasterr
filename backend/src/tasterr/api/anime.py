"""Session-gated seasonal browsing. Only an explicit match can query TMDB."""

import asyncio
import re
from datetime import datetime, timedelta, timezone
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from tasterr.auth.deps import require_session
from tasterr.catalog.anime_match import match_title, search_text
from tasterr.catalog.models import MediaType
from tasterr.clients.errors import UpstreamUnavailable
from tasterr.clients.fribb import FribbClient, Index
from tasterr.clients.tenrai import QUARTERS, AnimeEntry, AnimeFormat, TenraiClient
from tasterr.clients.tmdb import TmdbClient
from tasterr.settings import Settings, get_settings

router = APIRouter(prefix="/anime/seasons", dependencies=[Depends(require_session)])
JAPAN = timezone(timedelta(hours=9))
MATCH_TIMEOUT = 10.0
MAX_MAL_ID = 2_147_483_647


class AnimePeriod(BaseModel):
    year: int
    season: Literal["winter", "spring", "summer", "fall"]


class AnimeInventory(BaseModel):
    current: AnimePeriod
    seasons: list[AnimePeriod]


class AnimeTarget(BaseModel):
    media_type: MediaType
    id: int


class AnimeCard(BaseModel):
    mal_id: int
    title: str
    format: AnimeFormat
    continuing: bool
    members: int | None
    mal_score: float | None
    poster_url: str | None
    search_text: str
    resolution: Literal["direct", "lookup", "search"]
    target: AnimeTarget | None


class AnimeListing(BaseModel):
    entries: list[AnimeCard]


class AnimeMatch(BaseModel):
    target: AnimeTarget | None


def _current_period() -> AnimePeriod:
    now = datetime.now(JAPAN)
    return AnimePeriod(year=now.year, season=QUARTERS[(now.month - 1) // 3])


@router.get("")
async def anime_inventory(request: Request) -> AnimeInventory:
    tenrai: TenraiClient = request.app.state.tenrai
    pairs = await tenrai.inventory()
    return AnimeInventory(
        current=_current_period(),
        seasons=[AnimePeriod.model_validate({"year": y, "season": q}) for y, q in pairs],
    )


async def _entries(tenrai: TenraiClient, year: str, season: str) -> list[AnimeEntry]:
    if not re.fullmatch("[1-9][0-9]{3}", year) or season not in QUARTERS:
        raise HTTPException(status_code=422, detail="Invalid season")
    if (int(year), season) not in await tenrai.inventory():
        raise HTTPException(status_code=404, detail="Season not found")
    return await tenrai.season(int(year), season)


def _expected_type(entry: AnimeEntry) -> MediaType | None:
    if entry.format == "TV":
        return "tv"
    if entry.format == "Movie":
        return "movie"
    return None


def _card(entry: AnimeEntry, index: Index | None) -> AnimeCard:
    expected = _expected_type(entry)
    target = None
    resolution: Literal["direct", "lookup", "search"] = "search"
    if index is not None:
        mapping = index.get(entry.mal_id)
        if mapping and (expected is None or mapping[0] == expected):
            target = AnimeTarget(media_type=mapping[0], id=mapping[1])
            resolution = "direct"
        # A present but unusable mapping is a conflict, never evidence of absence.
        elif entry.mal_id not in index and expected is not None and entry.start_year is not None:
            resolution = "lookup"
    return AnimeCard(
        mal_id=entry.mal_id,
        title=entry.title,
        format=entry.format,
        continuing=entry.continuing,
        members=entry.members,
        mal_score=entry.score,
        poster_url=entry.poster_url,
        search_text=search_text(entry.title, entry.format, entry.episodes),
        resolution=resolution,
        target=target,
    )


@router.get("/{year}/{season}")
async def anime_listing(request: Request, year: str, season: str) -> AnimeListing:
    entries = await _entries(request.app.state.tenrai, year, season)
    fribb: FribbClient = request.app.state.fribb
    index = await fribb.index() if entries else None
    return AnimeListing(entries=[_card(entry, index) for entry in entries])


@router.get("/{year}/{season}/{mal_id}/match")
async def anime_match(
    request: Request,
    year: str,
    season: str,
    mal_id: str,
    settings: Annotated[Settings, Depends(get_settings)],
) -> AnimeMatch:
    if not re.fullmatch("[1-9][0-9]{0,9}", mal_id) or int(mal_id) > MAX_MAL_ID:
        raise HTTPException(status_code=422, detail="Invalid anime ID")
    try:
        async with asyncio.timeout(MATCH_TIMEOUT):
            entries = await _entries(request.app.state.tenrai, year, season)
            selected = int(mal_id)
            entry = next((item for item in entries if item.mal_id == selected), None)
            if entry is None:
                raise HTTPException(status_code=404, detail="Anime not found")

            fribb: FribbClient = request.app.state.fribb
            card = _card(entry, await fribb.index())
            media = _expected_type(entry)
            if card.resolution != "lookup" or media is None:
                return AnimeMatch(target=card.target)

            key = settings.tmdb_api_key
            client = TmdbClient(
                request.app.state.http,
                key.get_secret_value() if key else None,
                request.app.state.catalog_cache,
            )
            found = await match_title(
                client,
                media_type=media,
                title=entry.title,
                primary=entry.primary,
                japanese=entry.japanese,
                start_year=entry.start_year,
            )
            return AnimeMatch(target=AnimeTarget(media_type=media, id=found) if found else None)
    except TimeoutError:
        raise UpstreamUnavailable("anime match timed out") from None
