"""Opt-in Home timings: one line of fixed numeric fields per request, nothing else."""

import logging
from collections.abc import Generator
from contextlib import contextmanager, suppress
from contextvars import ContextVar
from dataclasses import dataclass
from time import monotonic
from typing import TextIO

from tasterr.runtime_settings import RailType

_DETAILS = {
    RailType.CONTINUE_WATCHING: (
        "continue_discovery_ms",
        "continue_verify_ms",
        "continue_fetch_ms",
        "continue_metadata_ms",
        "continue_resolve_ms",
    ),
    RailType.RECOMMENDED: (
        "rec_profile_ms",
        "rec_candidates_ms",
        "rec_enrich_ms",
        "rec_availability_ms",
        "rec_rank_ms",
    ),
}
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
    *_DETAILS[RailType.CONTINUE_WATCHING],
    *_DETAILS[RailType.RECOMMENDED],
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


def _clock() -> float | None:
    with suppress(Exception):
        return monotonic()
    return None


def _record(seconds: dict[str, float], field: str, start: float | None, end: float | None) -> None:
    if start is None or end is None:
        return
    # Never let bookkeeping mask a failure in the measured operation.
    with suppress(Exception):
        elapsed = max(0.0, end - start)
        if field == "rec_availability_ms":
            seconds[field] += elapsed  # Sequential eligibility and library checks.
        else:
            seconds[field] = max(seconds[field], elapsed)


@dataclass
class _Row:
    fields: tuple[str, ...]
    seconds: dict[str, float] | None

    def finish(self, field: str, start: float | None) -> None:
        if self.seconds is not None:
            _record(self.seconds, field, start, _clock())


_row = ContextVar[_Row | None]("home_timing_row", default=None)


@contextmanager
def measure_detail(field: str) -> Generator[None]:
    row = _row.get()
    if row is None or row.seconds is None or field not in row.fields:
        yield
        return
    start = _clock()
    try:
        yield
    finally:
        row.finish(field, start)


class HomeTimings:
    """Durations of a single Home request, in seconds until logged."""

    def __init__(self) -> None:
        self._started = _clock()
        self._composition_started = False
        self._composing: float | None = None
        self._seconds: dict[str, float] = dict.fromkeys(FIELDS, 0.0)

    def start_composition(self) -> None:
        self._composition_started = True
        self._composing = _clock()

    @contextmanager
    def measure(self, rail_type: RailType) -> Generator[None]:
        stage = _STAGES.get(rail_type, "catalog_ms")
        row = None
        token = None
        if fields := _DETAILS.get(rail_type):
            with suppress(Exception):
                row = _Row(fields, self._seconds)
                token = _row.set(row)
        started = _clock()
        try:
            yield
        finally:
            if row is not None:
                # A child task can outlive the fetch with a copy of this context.
                row.seconds = None
            if token is not None:
                with suppress(Exception):
                    _row.reset(token)
            _record(self._seconds, stage, started, _clock())

    def log(self) -> None:
        ended = _clock()
        composing = self._composing if self._composition_started else ended
        _record(self._seconds, "total_ms", self._started, ended)
        _record(self._seconds, "setup_ms", self._started, composing)
        fields = " ".join(f"{name}={round(self._seconds[name] * 1000)}" for name in FIELDS)
        _logger.info("home_timings %s", fields)
