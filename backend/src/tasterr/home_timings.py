"""Opt-in Home timings: one line of fixed numeric fields per request, nothing else."""

import logging
from collections.abc import Generator
from contextlib import contextmanager
from time import monotonic
from typing import TextIO

from tasterr.runtime_settings import RailType

FIELDS = (
    "total_ms",
    "setup_ms",
    "catalog_ms",
    "continue_ms",
    "my_list_ms",
    "recommended_ms",
    "more_like_ms",
    "unexpected_ms",
    "hero_ms",
)
# Every other Home rail is an ordinary catalog fetch.
_STAGES = {
    RailType.CONTINUE_WATCHING: "continue_ms",
    RailType.MY_LIST: "my_list_ms",
    RailType.RECOMMENDED: "recommended_ms",
    RailType.MORE_LIKE: "more_like_ms",
    RailType.UNEXPECTED_PICKS: "unexpected_ms",
    RailType.HERO: "hero_ms",
}


class _StderrHandler(logging.StreamHandler[TextIO]):
    def handleError(self, record: logging.LogRecord) -> None:
        """Drop the line: the default prints a traceback, including request errors."""


# Configured once on import, so repeated app creation never adds a second handler.
_handler = _StderrHandler()
_handler.setFormatter(logging.Formatter("%(message)s"))
_logger = logging.getLogger("tasterr.home_timings")
_logger.setLevel(logging.INFO)
_logger.propagate = False
_logger.addHandler(_handler)


class HomeTimings:
    """Durations of a single Home request, in seconds until logged."""

    def __init__(self) -> None:
        self._started = monotonic()
        self._composing: float | None = None
        self._seconds: dict[str, float] = dict.fromkeys(FIELDS, 0.0)

    def start_composition(self) -> None:
        self._composing = monotonic()

    @contextmanager
    def measure(self, rail_type: RailType) -> Generator[None]:
        stage = _STAGES.get(rail_type, "catalog_ms")
        started = monotonic()
        try:
            yield
        finally:
            # Catalog fetches overlap and share a field, so keep the longest.
            self._seconds[stage] = max(self._seconds[stage], monotonic() - started)

    def log(self) -> None:
        ended = monotonic()
        composing = self._composing if self._composing is not None else ended
        self._seconds["total_ms"] = ended - self._started
        self._seconds["setup_ms"] = composing - self._started
        fields = " ".join(f"{name}={round(self._seconds[name] * 1000)}" for name in FIELDS)
        _logger.info("home_timings %s", fields)
