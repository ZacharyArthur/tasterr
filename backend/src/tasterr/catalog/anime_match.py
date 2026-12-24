"""Click-only TMDB identity checks and the independent manual Search fallback."""

import asyncio
import re
import unicodedata
from datetime import date

from tasterr.catalog.service import MAX_QUERY_LENGTH
from tasterr.clients.errors import UpstreamUnavailable
from tasterr.clients.tmdb import MediaType, TmdbClient, TmdbMatchTitle

MATCH_SECONDS = 5
_SUFFIX = re.compile(
    r"(?:^|(?<![\s,:\u2010-\u2015-])[\s,:\u2010-\u2015-]+)"
    r"(?:(?:season|part)\s+\d+|\d+(?:st|nd|rd|th)\s+(?:season|part))$",
    re.IGNORECASE,
)


def search_text(title: str, format_name: str, episodes: int | None) -> str:
    text = title.strip()
    if format_name == "TV" or (format_name == "ONA" and episodes is not None and episodes > 1):
        while match := _SUFFIX.search(text):
            text = text[: match.start()]
    return (text or title.strip())[:MAX_QUERY_LENGTH].rstrip()


def _normalize(text: str) -> str:
    folded = unicodedata.normalize("NFKC", text).casefold()
    return "".join(char for char in folded if char.isalnum())


def _select(
    rows: list[TmdbMatchTitle], media_type: MediaType, aliases: set[str], start_year: int
) -> int | None:
    seen: dict[int, TmdbMatchTitle] = {}
    candidate = None
    for row in rows:
        if row.media_type != media_type:
            continue
        if seen.setdefault(row.id, row) != row:
            return None
        if media_type == "movie":
            names, aired = (row.title, row.original_title), row.release_date
        else:
            names, aired = (row.name, row.original_name), row.first_air_date
        if row.original_language != "ja" or (row.genre_ids and 16 not in row.genre_ids):
            continue
        titles = {_normalize(name) for name in names if name}
        titles.discard("")
        if not titles:
            return None
        if titles.isdisjoint(aliases):
            continue
        try:
            year = date.fromisoformat(aired or "").year
        except ValueError:
            return None
        if year != start_year:
            continue
        # An unclassified rival could be the same anime.
        if not row.genre_ids:
            return None
        if candidate is not None and candidate != row.id:
            return None
        candidate = row.id
    return candidate


async def match_title(
    client: TmdbClient,
    *,
    media_type: MediaType,
    title: str,
    primary: str,
    japanese: str | None,
    start_year: int | None,
) -> int | None:
    if start_year is None:
        return None
    aliases = {_normalize(name) for name in (title, primary, japanese) if name}
    aliases.discard("")
    if not aliases:
        return None

    queries = [title]
    if japanese and japanese != title:
        queries.append(japanese)
    rows: list[TmdbMatchTitle] = []
    try:
        async with asyncio.timeout(MATCH_SECONDS):
            for query in queries:
                results = await client.identity_search(query)
                if results is None:
                    return None
                rows.extend(results)
    except TimeoutError:
        raise UpstreamUnavailable("tmdb match timed out") from None
    return _select(rows, media_type, aliases, start_year)
