"""Bounded selection and scheduling for advertised Plex connections."""

import asyncio
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from functools import cached_property
from urllib.parse import urlsplit

from pydantic import BaseModel, StrictBool, StrictStr

from tasterr.plex_routes import PlexAttempt, PlexHint, PlexRouting


class PlexConnection(BaseModel):
    uri: StrictStr
    local: StrictBool = False
    relay: StrictBool = False

    @cached_property
    def base_url(self) -> str | None:
        return _validated_connection_url(self.uri)

    @property
    def category(self) -> int:
        return 2 if self.relay else 0 if self.local else 1


@dataclass(eq=False, repr=False)
class Candidate:
    machine: str
    base_url: str
    category: int
    route_id: str
    attempt: PlexAttempt | None = None
    preferred: bool = False
    cooling: bool = False
    latency_ms: int | None = None
    version: str | None = None


def _validated_connection_url(uri: str) -> str | None:
    if (
        not uri.isascii()
        or not uri.isprintable()
        or uri.startswith(" ")
        or "?" in uri
        or "#" in uri
    ):
        return None
    try:
        parsed = urlsplit(uri)
        port = parsed.port
    except ValueError:
        return None
    host = parsed.hostname or ""
    if (
        parsed.scheme != "https"
        or not host.endswith(".plex.direct")
        or len(host) > 253
        or any(
            not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
            for label in host.split(".")
        )
        or port is None
        or port < 1
        or parsed.username is not None
        or parsed.password is not None
        or parsed.path not in ("", "/")
    ):
        return None
    return f"https://{host}:{port}"


def select_routes(
    machine: str,
    connections: list[PlexConnection],
    limit: int,
    routing: PlexRouting | None,
    hint: PlexHint | None,
) -> list[Candidate]:
    eligible: dict[str, Candidate] = {}
    for item in sorted(connections, key=lambda item: (item.category, item.uri)):
        url = item.base_url
        if url is None or url in eligible:
            continue
        route_id = routing.route_id(machine, url) if routing else ""
        eligible[url] = Candidate(machine, url, item.category, route_id)

    explicit = routing.preferred if routing else None
    cooling = hint.cooldown() if hint else None
    advertised = {item.route_id for item in eligible.values()}
    if hint and hint.learned not in advertised:
        hint.learned = None
    preferred = explicit
    if preferred not in advertised or preferred == cooling:
        preferred = hint.learned if hint else None
    for route in eligible.values():
        route.cooling = route.route_id == cooling
        route.preferred = not route.cooling and route.route_id == preferred
        if hint:
            chosen = route.route_id == explicit and not route.cooling
            route.attempt = PlexAttempt(hint, route.route_id, chosen)

    ranked = sorted(eligible.values(), key=lambda item: item.cooling)
    reserved: dict[int, Candidate] = {}
    for route in ranked:
        if route.preferred or route.category not in reserved:
            reserved[route.category] = route
    selected = set(reserved.values())
    for route in ranked:
        if len(selected) == limit:
            break
        selected.add(route)
    return [route for route in eligible.values() if route in selected]


def deadline_expired(deadline: float | None) -> bool:
    # A response can arrive after the budget but before asyncio delivers cancellation.
    return deadline is not None and asyncio.get_running_loop().time() >= deadline


async def choose_route(
    routes: list[Candidate],
    probe: Callable[[Candidate], Awaitable[bool]],
    *,
    deadline: float | None = None,
) -> Candidate | None:
    async def check(route: Candidate) -> bool:
        success = await probe(route)
        if not success and route.attempt:
            route.attempt.failed()
        return success

    active = [route for route in routes if not route.cooling]
    preferred = next((route for route in active if route.preferred), None)
    tasks: dict[Candidate, asyncio.Task[bool]] = {}
    try:
        if preferred:
            first = tasks[preferred] = asyncio.create_task(check(preferred))
            done, _ = await asyncio.wait([first], timeout=0.5)
            if done and first.result():
                return preferred
        for route in active:
            if route is not preferred:
                tasks[route] = asyncio.create_task(check(route))

        if preferred is None:
            for route in active:
                if await tasks[route]:
                    return route
        else:
            pending = set(tasks.values())
            while pending:
                done, pending = await asyncio.wait(pending, return_when=asyncio.FIRST_COMPLETED)
                # A timely winner can share this batch with an expired probe.
                expired = {task for task in done if isinstance(task.exception(), TimeoutError)}
                done -= expired
                for route in active:
                    if tasks[route] not in done or not tasks[route].result():
                        continue
                    # An explicit loser cools even if it verified in the same batch.
                    first = tasks[preferred]
                    if (
                        route is not preferred
                        and preferred.attempt
                        and preferred.attempt.explicit
                        and first not in expired
                        and not deadline_expired(deadline)
                        and (not first.done() or first.result())
                    ):
                        preferred.attempt.failed()
                    return route
                if expired:
                    raise TimeoutError

        for route in routes:
            if route.cooling and await check(route):
                return route
        return None
    finally:
        for task in tasks.values():
            task.cancel()
        await asyncio.gather(*tasks.values(), return_exceptions=True)
