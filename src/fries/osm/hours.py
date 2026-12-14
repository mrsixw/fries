"""Opening hours: is a place open, when does it close, when does it open next?

This is the only module in fries that imports the ``opening_hours`` parser
(the ``opening-hours-py`` package, see ``docs/adr/0001-opening-hours-parser.md``).
Everything else asks questions of the types defined here, so the parser can be
swapped without touching a caller.

Time zones: opening hours are local wall-clock times, so the caller passes an
aware ``datetime`` already expressed in the place's own zone. This module does
not look zones up from coordinates. When ``now.tzinfo`` is a ``ZoneInfo`` the
parser uses it, which keeps answers right across a daylight-saving change.

Public holidays: a rule such as ``PH off`` only has an effect when the caller
supplies an ISO 3166-1 country code. Without one, public holidays are ignored.
"""

from __future__ import annotations

import enum
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta, tzinfo
from typing import Final
from zoneinfo import ZoneInfo

import opening_hours

__all__ = [
    "SEARCH_HORIZON",
    "SEARCH_HORIZON_DAYS",
    "Hours",
    "KnownHours",
    "OpenStatus",
    "UnknownHours",
    "UnknownReason",
    "parse_hours",
]

# The parser reports these as plain strings and enum members; naming the
# parser's own "unknown" state once keeps the mapping below readable.
_PARSER_UNKNOWN: Final = opening_hours.State.UNKNOWN
_PARSER_OPEN: Final = opening_hours.State.OPEN
# How far ahead to look for a change of status before concluding there is none.
# A year covers every yearly rule; `off` or `unknown`-only values give None.
SEARCH_HORIZON_DAYS: Final = 366
SEARCH_HORIZON: Final = timedelta(days=SEARCH_HORIZON_DAYS)


class OpenStatus(enum.Enum):
    """Whether a place is open at a given moment."""

    OPEN = "open"
    CLOSED = "closed"
    UNKNOWN = "unknown"


class UnknownReason(enum.Enum):
    """Why an ``opening_hours`` value could not be used."""

    MISSING = "missing"
    UNPARSABLE = "unparsable"


def _require_aware(now: datetime) -> None:
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be a timezone-aware datetime")


@dataclass(frozen=True)
class UnknownHours:
    """Stands in for an ``opening_hours`` value that cannot be answered from.

    ``reason`` says whether the tag was absent or present but not valid
    ``opening_hours`` syntax; ``detail`` carries the parser's message in the
    second case. Every question gets the honest answer: unknown.
    """

    raw: str | None
    reason: UnknownReason
    detail: str = ""

    def status(self, now: datetime) -> OpenStatus:
        _require_aware(now)
        return OpenStatus.UNKNOWN

    def closes_at(self, now: datetime) -> datetime | None:
        _require_aware(now)
        return None

    def opens_next_at(self, now: datetime) -> datetime | None:
        _require_aware(now)
        return None


@dataclass(frozen=True)
class KnownHours:
    """A parsed ``opening_hours`` value."""

    raw: str
    _parsed: opening_hours.OpeningHours = field(repr=False, compare=False)
    _country: str | None = field(default=None, repr=False)

    def _evaluator(self, now: datetime) -> _Evaluator:
        """Parse once for this call, in the zone of ``now``."""
        _require_aware(now)
        tzinfo = now.tzinfo
        if isinstance(tzinfo, ZoneInfo):
            parsed = opening_hours.OpeningHours(
                self.raw, timezone=tzinfo, country=self._country
            )
            return _Evaluator(parsed, None)
        # The parser only accepts a named zone for an aware datetime. A fixed
        # offset has no name, so hand it the local wall-clock time and put the
        # offset back on whatever it returns.
        parsed = opening_hours.OpeningHours(self.raw, country=self._country)
        return _Evaluator(parsed, tzinfo)

    def status(self, now: datetime) -> OpenStatus:
        """Open, closed, or unknown (a rule marked ``unknown`` matched)."""
        return self._evaluator(now).status_at(now)

    def closes_at(self, now: datetime) -> datetime | None:
        """When the current opening period ends.

        ``None`` when the place is not open at ``now``, when it never closes
        (``24/7``), or when no end falls within the search horizon. A change
        of comment alone does not end it; a change to closed or to
        ``unknown`` does.
        """
        evaluator = self._evaluator(now)
        if evaluator.status_at(now) is not OpenStatus.OPEN:
            return None
        return evaluator.first_status_change(now, _is_not_open)

    def opens_next_at(self, now: datetime) -> datetime | None:
        """When the place next opens, strictly after ``now``.

        If it is open at ``now``, this is the opening after the current period
        ends. ``None`` when it never opens again (``off``), never closes
        (``24/7``), or does not open within the search horizon. Only a change
        to genuinely open counts: a change to ``unknown`` does not.
        """
        evaluator = self._evaluator(now)
        start = now
        if evaluator.status_at(now) is OpenStatus.OPEN:
            end = evaluator.first_status_change(now, _is_not_open)
            if end is None:
                return None
            start = end
        return evaluator.first_status_change(start, _is_open)


def _is_open(status: OpenStatus) -> bool:
    return status is OpenStatus.OPEN


def _is_not_open(status: OpenStatus) -> bool:
    return status is not OpenStatus.OPEN


class _Evaluator:
    """Asks the parser questions in the caller's zone."""

    def __init__(
        self, parsed: opening_hours.OpeningHours, fixed_zone: tzinfo | None
    ) -> None:
        self._parsed = parsed
        self._fixed_zone = fixed_zone

    def _to_parser(self, at: datetime) -> datetime:
        return at if self._fixed_zone is None else at.replace(tzinfo=None)

    def _from_parser(self, at: datetime) -> datetime:
        return at if self._fixed_zone is None else at.replace(tzinfo=self._fixed_zone)

    def status_at(self, at: datetime) -> OpenStatus:
        state, _comment = self._parsed.state(self._to_parser(at))
        if state == _PARSER_UNKNOWN:
            return OpenStatus.UNKNOWN
        if state == _PARSER_OPEN:
            return OpenStatus.OPEN
        return OpenStatus.CLOSED

    def first_status_change(
        self, start: datetime, wanted: Callable[[OpenStatus], bool]
    ) -> datetime | None:
        """The first moment after ``start`` whose status satisfies ``wanted``.

        The parser's ``next_change`` stops at every change of state *or
        comment*, so it is stepped until the status itself is the one asked
        for, and gives up after ``SEARCH_HORIZON``.
        """
        limit = start + SEARCH_HORIZON
        current = start
        while True:
            raw = self._parsed.next_change(self._to_parser(current))
            if raw is None:
                return None
            following = self._from_parser(raw)
            if following > limit:
                return None
            if wanted(self.status_at(following)):
                return following
            current = following


Hours = KnownHours | UnknownHours


def parse_hours(raw: str | None, *, country: str | None = None) -> Hours:
    """Parse a raw ``opening_hours`` tag into something that answers questions.

    A missing or blank value gives ``UnknownHours(reason=MISSING)``. A value
    that is not valid ``opening_hours`` syntax gives
    ``UnknownHours(reason=UNPARSABLE)``. Neither raises, because real OSM data
    contains both and one bad tag must not stop a list of places being shown.

    ``country`` is an ISO 3166-1 alpha-2 code used to load public holidays for
    rules such as ``PH off``. An unrecognised code is a programming error and
    raises ``ValueError``.
    """
    if raw is None or not raw.strip():
        return UnknownHours(raw=raw, reason=UnknownReason.MISSING)
    try:
        parsed = opening_hours.OpeningHours(raw, country=country)
    except opening_hours.ParserError as error:
        return UnknownHours(raw=raw, reason=UnknownReason.UNPARSABLE, detail=str(error))
    except opening_hours.UnknownCountryError as error:
        raise ValueError(str(error)) from error
    return KnownHours(raw=raw, _parsed=parsed, _country=country)
