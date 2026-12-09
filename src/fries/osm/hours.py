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
from dataclasses import dataclass, field
from datetime import datetime
from typing import Final
from zoneinfo import ZoneInfo

import opening_hours

__all__ = [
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

    def _parsed_for(self, now: datetime) -> opening_hours.OpeningHours:
        _require_aware(now)
        if isinstance(now.tzinfo, ZoneInfo):
            return opening_hours.OpeningHours(
                self.raw, timezone=now.tzinfo, country=self._country
            )
        return self._parsed

    def status(self, now: datetime) -> OpenStatus:
        """Open, closed, or unknown (a rule marked ``unknown`` matched)."""
        state, _comment = self._parsed_for(now).state(now)
        if state == _PARSER_UNKNOWN:
            return OpenStatus.UNKNOWN
        if state == _PARSER_OPEN:
            return OpenStatus.OPEN
        return OpenStatus.CLOSED

    def closes_at(self, now: datetime) -> datetime | None:
        """When the current opening period ends.

        ``None`` when the place is not open at ``now``, or never closes
        (``24/7``).
        """
        if self.status(now) is not OpenStatus.OPEN:
            return None
        return self._parsed_for(now).next_change(now)

    def opens_next_at(self, now: datetime) -> datetime | None:
        """When the place next opens, strictly after ``now``.

        If it is open at ``now``, this is the opening after the current period
        ends. ``None`` when it never opens again (``off``), or never closes
        (``24/7``).
        """
        parsed = self._parsed_for(now)
        change = parsed.next_change(now)
        if change is None:
            return None
        if self.status(now) is not OpenStatus.OPEN:
            return change
        # Open now: the next change is the closing time, so the opening
        # we want is the change after that.
        return parsed.next_change(change)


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
