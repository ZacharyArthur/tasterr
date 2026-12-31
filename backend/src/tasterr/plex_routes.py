"""Process-local Plex routing. Only opaque IDs outlive a discovery."""

import hmac
import time
from dataclasses import dataclass
from datetime import datetime
from typing import Literal
from weakref import WeakSet

from cachetools import LRUCache

type _Link = tuple[int, int, datetime]
type _Health = Literal["untested", "working", "fallback", "unavailable"]


@dataclass
class PlexHint:
    learned: str | None = None
    cooling: str | None = None
    until: float = 0

    def cooldown(self) -> str | None:
        return self.cooling if time.monotonic() < self.until else None


@dataclass(frozen=True, repr=False)
class PlexAttempt:
    hint: PlexHint
    route_id: str
    explicit: bool

    def failed(self) -> None:
        if self.hint.learned == self.route_id:
            self.hint.learned = None
        if self.explicit:
            self.hint.cooling = self.route_id
            self.hint.until = time.monotonic() + 15 * 60


@dataclass
class PlexObservation:
    health: _Health = "untested"
    latency_ms: int | None = None

    def record(self, preferred: str | None, verified: list[tuple[str, int]]) -> None:
        if not verified:
            self.health = "unavailable"
            return
        timings = dict(verified)
        self.health = "working" if preferred is None or preferred in timings else "fallback"
        self.latency_ms = timings.get(preferred, verified[0][1]) if preferred else verified[0][1]


def _encode(value: str) -> bytes:
    data = value.encode()
    return len(data).to_bytes(4) + data


@dataclass(eq=False)
class PlexRead:
    """Track a pending read before settings and the link have finished loading."""

    user_id: int
    removed: bool = False
    preference_changed: bool = False


@dataclass(eq=False, repr=False)
class PlexRouting:
    link: _Link
    _secret: bytes
    preferred: str | None
    _learning: LRUCache[_Link, dict[str, PlexHint]]
    _observations: LRUCache[_Link, PlexObservation]
    _read: PlexRead

    @property
    def removed(self) -> bool:
        return self._read.removed

    @property
    def active(self) -> bool:
        return not self.removed and not self._read.preference_changed

    def server_id(self, machine: str) -> str:
        data = b"tasterr:plex-server:v1\0" + _encode(machine)
        return hmac.digest(self._secret, data, "sha256").hex()

    def route_id(self, machine: str, base_url: str) -> str:
        data = b"tasterr:plex-route:v1\0" + _encode(machine) + _encode(base_url)
        return hmac.digest(self._secret, data, "sha256").hex()

    def hints(self) -> dict[str, PlexHint]:
        return self._learning.setdefault(self.link, {}) if self.active else {}

    def observation(self) -> PlexObservation:
        if not self.active:
            return PlexObservation()
        return self._observations.setdefault(self.link, PlexObservation())


class PlexRoutes:
    def __init__(self, *, maxsize: int = 256) -> None:
        self._learning: LRUCache[_Link, dict[str, PlexHint]] = LRUCache(maxsize)
        self._observations: LRUCache[_Link, PlexObservation] = LRUCache(maxsize)
        self._reads: WeakSet[PlexRead] = WeakSet()

    def begin(self, user_id: int) -> PlexRead:
        read = PlexRead(user_id)
        self._reads.add(read)
        return read

    def bind(
        self,
        user_id: int,
        link_id: int,
        linked_at: datetime,
        secret: str,
        preferred: str | None,
        *,
        read: PlexRead | None = None,
    ) -> PlexRouting:
        if read is not None and read.user_id != user_id:
            raise ValueError("Plex read belongs to a different user")
        return PlexRouting(
            (user_id, link_id, linked_at),
            secret.encode(),
            preferred,
            self._learning,
            self._observations,
            read or self.begin(user_id),
        )

    def status(self, user_id: int, link_id: int, linked_at: datetime) -> tuple[_Health, int | None]:
        last = self._observations.get((user_id, link_id, linked_at))
        return (last.health, last.latency_ms) if last else ("untested", None)

    def clear_user(self, user_id: int) -> None:
        for read in self._reads:
            if read.user_id == user_id:
                read.removed = True
        for cache in (self._learning, self._observations):
            for link in list(cache):
                if link[0] == user_id:
                    del cache[link]

    def change_preference(self, *, reset: bool) -> None:
        for read in self._reads:
            read.preference_changed = True
        self._observations.clear()
        if reset:
            self._learning.clear()
            return
        # Replace entries so requests holding the old ones cannot publish late results.
        for link, hints in self._learning.items():
            self._learning[link] = {
                key: PlexHint(learned=hint.learned) for key, hint in hints.items()
            }
