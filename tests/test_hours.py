"""Tests for fries.osm.hours, driven through its public functions."""

from datetime import UTC, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest
from freezegun import freeze_time

from fries.osm.hours import (
    SEARCH_HORIZON_DAYS,
    KnownHours,
    OpenStatus,
    UnknownHours,
    UnknownReason,
    parse_hours,
)

LONDON = ZoneInfo("Europe/London")
NEW_YORK = ZoneInfo("America/New_York")
UNITED_KINGDOM = "GB"

TYPICAL = "Mo-Fr 11:00-23:00; Sa,Su 12:00-24:00; PH off"
LATE_NIGHT = "Mo-Su 18:00-02:00"
ALWAYS = "24/7"
NEVER = "off"

# 2026-12-07 is a Monday, so 2026-12-06 is the Sunday before it.
SUNDAY = "2026-12-06"
MONDAY = "2026-12-07"
WEDNESDAY = "2026-12-09"
CHRISTMAS_DAY = "2026-12-25"  # a Friday
CHRISTMAS_EVE = "2026-12-24"


def local_now(frozen: str) -> datetime:
    """The frozen clock, expressed in London."""
    with freeze_time(frozen):
        return datetime.now(LONDON)


def parsed(raw: str | None, **kwargs) -> KnownHours:
    hours = parse_hours(raw, **kwargs)
    assert isinstance(hours, KnownHours)
    return hours


class TestOrdinaryWeek:
    def test_open_during_the_day(self):
        now = local_now(f"{WEDNESDAY} 12:00")
        hours = parsed(TYPICAL)
        assert hours.status(now) is OpenStatus.OPEN
        assert hours.closes_at(now) == datetime(2026, 12, 9, 23, 0, tzinfo=LONDON)

    def test_closed_before_opening(self):
        now = local_now(f"{WEDNESDAY} 09:00")
        hours = parsed(TYPICAL)
        assert hours.status(now) is OpenStatus.CLOSED
        assert hours.closes_at(now) is None
        assert hours.opens_next_at(now) == datetime(2026, 12, 9, 11, 0, tzinfo=LONDON)

    def test_open_place_reports_the_next_opening_after_it_closes(self):
        now = local_now(f"{WEDNESDAY} 12:00")
        assert parsed(TYPICAL).opens_next_at(now) == datetime(
            2026, 12, 10, 11, 0, tzinfo=LONDON
        )


class TestAcrossMidnight:
    def test_open_before_midnight_closes_after_it(self):
        now = local_now(f"{WEDNESDAY} 23:30")
        hours = parsed(LATE_NIGHT)
        assert hours.status(now) is OpenStatus.OPEN
        assert hours.closes_at(now) == datetime(2026, 12, 10, 2, 0, tzinfo=LONDON)

    def test_still_open_after_midnight_on_the_next_day(self):
        now = local_now("2026-12-10 01:00")
        hours = parsed(LATE_NIGHT)
        assert hours.status(now) is OpenStatus.OPEN
        assert hours.closes_at(now) == datetime(2026, 12, 10, 2, 0, tzinfo=LONDON)

    def test_closed_in_the_small_hours_after_it_has_shut(self):
        now = local_now("2026-12-10 03:00")
        hours = parsed(LATE_NIGHT)
        assert hours.status(now) is OpenStatus.CLOSED
        assert hours.opens_next_at(now) == datetime(2026, 12, 10, 18, 0, tzinfo=LONDON)

    def test_twenty_four_hundred_means_midnight(self):
        # Saturday 12:00-24:00 ends at the start of Sunday.
        now = local_now("2026-12-05 23:30")
        assert parsed(TYPICAL).closes_at(now) == datetime(
            2026, 12, 6, 0, 0, tzinfo=LONDON
        )


class TestAcrossTheWeekBoundary:
    def test_sunday_night_session_closes_on_monday(self):
        now = local_now(f"{SUNDAY} 23:30")
        hours = parsed("Su 18:00-02:00")
        assert hours.status(now) is OpenStatus.OPEN
        assert hours.closes_at(now) == datetime(2026, 12, 7, 2, 0, tzinfo=LONDON)

    def test_sunday_closed_place_opens_on_monday(self):
        now = local_now(f"{SUNDAY} 20:00")
        hours = parsed("Mo-Sa 11:00-22:00")
        assert hours.status(now) is OpenStatus.CLOSED
        assert hours.opens_next_at(now) == datetime(2026, 12, 7, 11, 0, tzinfo=LONDON)

    def test_open_on_the_last_evening_of_the_week_opens_next_on_monday(self):
        now = local_now(f"{SUNDAY} 20:00")
        hours = parsed("Mo,Su 11:00-22:00")
        assert hours.opens_next_at(now) == datetime(2026, 12, 7, 11, 0, tzinfo=LONDON)


class TestAlwaysAndNever:
    def test_twenty_four_seven_never_closes(self):
        now = local_now(f"{MONDAY} 04:00")
        hours = parsed(ALWAYS)
        assert hours.status(now) is OpenStatus.OPEN
        assert hours.closes_at(now) is None
        assert hours.opens_next_at(now) is None

    def test_off_never_opens(self):
        now = local_now(f"{MONDAY} 12:00")
        hours = parsed(NEVER)
        assert hours.status(now) is OpenStatus.CLOSED
        assert hours.closes_at(now) is None
        assert hours.opens_next_at(now) is None


class TestPublicHolidays:
    def test_ph_off_closes_the_place_on_christmas_day_given_a_country(self):
        now = local_now(f"{CHRISTMAS_DAY} 12:00")
        hours = parsed(TYPICAL, country=UNITED_KINGDOM)
        assert hours.status(now) is OpenStatus.CLOSED

    def test_ph_off_has_no_effect_on_the_day_before(self):
        now = local_now(f"{CHRISTMAS_EVE} 12:00")
        hours = parsed(TYPICAL, country=UNITED_KINGDOM)
        assert hours.status(now) is OpenStatus.OPEN

    def test_without_a_country_public_holidays_are_ignored(self):
        now = local_now(f"{CHRISTMAS_DAY} 12:00")
        assert parsed(TYPICAL).status(now) is OpenStatus.OPEN

    def test_unknown_country_code_is_a_programming_error(self):
        with pytest.raises(ValueError, match="ZZ"):
            parse_hours(TYPICAL, country="ZZ")


class TestSyntaxCoverage:
    def test_week_numbers(self):
        # Week 50 of 2026 starts on Monday 2026-12-07; week 49 does not match.
        hours = parsed("week 50 Mo-Fr 09:00-17:00")
        assert hours.status(local_now(f"{MONDAY} 12:00")) is OpenStatus.OPEN
        assert hours.status(local_now("2026-11-30 12:00")) is OpenStatus.CLOSED

    def test_comment_does_not_stop_parsing(self):
        hours = parsed('Mo-Fr 09:00-17:00 "by appointment"')
        assert hours.status(local_now(f"{WEDNESDAY} 12:00")) is OpenStatus.OPEN

    def test_unknown_modifier_gives_unknown_status(self):
        hours = parsed('Mo-Fr 09:00-17:00 unknown "call ahead"')
        assert hours.status(local_now(f"{WEDNESDAY} 12:00")) is OpenStatus.UNKNOWN


class TestTimeZones:
    def test_answers_follow_the_zone_of_the_datetime_given(self):
        # 22:30 in New York on 1 July: this place is on New York time.
        now = datetime(2026, 7, 1, 22, 30, tzinfo=NEW_YORK)
        hours = parsed("Mo-Su 11:00-23:00")
        assert hours.status(now) is OpenStatus.OPEN
        assert hours.closes_at(now) == datetime(2026, 7, 1, 23, 0, tzinfo=NEW_YORK)

    def test_british_summer_time_is_respected_across_the_clock_change(self):
        # Clocks went forward on 2026-03-29. 23:30 on the Saturday before is
        # GMT; the next opening on Sunday morning is BST.
        now = datetime(2026, 3, 28, 23, 30, tzinfo=LONDON)
        reopening = parsed("Mo-Su 11:00-23:00").opens_next_at(now)
        assert reopening == datetime(2026, 3, 29, 11, 0, tzinfo=LONDON)
        assert reopening.utcoffset() == timedelta(hours=1)

    def test_naive_datetime_is_rejected(self):
        hours = parsed(ALWAYS)
        with pytest.raises(ValueError, match="timezone-aware"):
            hours.status(datetime(2026, 12, 9, 12, 0))


class TestMissingAndUnparsable:
    @pytest.mark.parametrize("raw", [None, "", "   "])
    def test_missing_value_is_unknown_not_an_error(self, raw):
        hours = parse_hours(raw)
        assert isinstance(hours, UnknownHours)
        assert hours.reason is UnknownReason.MISSING
        assert hours.raw == raw

    def test_unparsable_value_is_unknown_with_the_parsers_message(self):
        hours = parse_hours("whenever the grill is hot")
        assert isinstance(hours, UnknownHours)
        assert hours.reason is UnknownReason.UNPARSABLE
        assert hours.raw == "whenever the grill is hot"
        assert hours.detail

    @pytest.mark.parametrize("raw", [None, "not hours at all"])
    def test_unknown_hours_answers_every_question_with_unknown(self, raw):
        now = local_now(f"{WEDNESDAY} 12:00")
        hours = parse_hours(raw)
        assert hours.status(now) is OpenStatus.UNKNOWN
        assert hours.closes_at(now) is None
        assert hours.opens_next_at(now) is None

    def test_unknown_hours_also_insists_on_an_aware_datetime(self):
        with pytest.raises(ValueError, match="timezone-aware"):
            parse_hours(None).status(datetime(2026, 12, 9, 12, 0))


class TestStatusAndCommentBoundaries:
    """The parser's next_change stops at comment and state changes; we do not."""

    UNKNOWN_HOURS = 'Mo-Fr 09:00-17:00 unknown "call ahead"'
    # A comma adds a rule; a semicolon would make the second one replace the
    # first for the same days, so the place would be closed at 10:00.
    DRIVE_THROUGH = 'Mo-Su 06:00-23:00, Mo-Su 23:00-02:00 "drive-through"'

    def test_unknown_period_does_not_count_as_opening(self):
        hours = parsed(self.UNKNOWN_HOURS)
        now = local_now(f"{WEDNESDAY} 12:00")
        assert hours.status(now) is OpenStatus.UNKNOWN
        assert hours.opens_next_at(now) is None

    def test_change_to_unknown_is_not_an_opening(self):
        hours = parsed(self.UNKNOWN_HOURS)
        assert hours.opens_next_at(local_now(f"{WEDNESDAY} 08:00")) is None

    def test_unknown_period_is_not_open_so_nothing_closes(self):
        hours = parsed(self.UNKNOWN_HOURS)
        assert hours.closes_at(local_now(f"{WEDNESDAY} 12:00")) is None

    def test_a_comment_change_mid_session_does_not_end_it(self):
        hours = parsed(self.DRIVE_THROUGH)
        now = local_now(f"{WEDNESDAY} 10:00")
        assert hours.closes_at(now) == datetime(2026, 12, 10, 2, 0, tzinfo=LONDON)

    def test_opens_next_skips_a_comment_change_inside_the_current_session(self):
        hours = parsed(self.DRIVE_THROUGH)
        now = local_now(f"{WEDNESDAY} 10:00")
        assert hours.opens_next_at(now) == datetime(2026, 12, 10, 6, 0, tzinfo=LONDON)

    def test_opening_beyond_the_search_horizon_is_not_found(self):
        now = local_now(f"{WEDNESDAY} 12:00")
        far_future = now + timedelta(days=SEARCH_HORIZON_DAYS + 30)
        hours = parsed(f"{far_future:%Y %b %d} 10:00-11:00")
        assert hours.status(now) is OpenStatus.CLOSED
        assert hours.opens_next_at(now) is None

    def test_opening_inside_the_search_horizon_is_found(self):
        now = local_now(f"{WEDNESDAY} 12:00")
        later = now + timedelta(days=SEARCH_HORIZON_DAYS // 2)
        hours = parsed(f"{later:%Y %b %d} 10:00-11:00")
        assert hours.opens_next_at(now) == later.replace(hour=10, minute=0)


class TestFixedOffsetTimeZones:
    """A datetime whose tzinfo is not a ZoneInfo is read as local wall-clock."""

    PLUS_TWO = timezone(timedelta(hours=2))

    @pytest.mark.parametrize("zone", [UTC, PLUS_TWO])
    def test_status_closes_at_and_opens_next_at(self, zone):
        hours = parsed("Mo-Fr 11:00-23:00")
        now = datetime(2026, 12, 9, 12, 0, tzinfo=zone)
        assert hours.status(now) is OpenStatus.OPEN
        assert hours.closes_at(now) == datetime(2026, 12, 9, 23, 0, tzinfo=zone)
        assert hours.opens_next_at(now) == datetime(2026, 12, 10, 11, 0, tzinfo=zone)

    @pytest.mark.parametrize("zone", [UTC, PLUS_TWO])
    def test_closed_outside_hours(self, zone):
        now = datetime(2026, 12, 9, 5, 0, tzinfo=zone)
        assert parsed("Mo-Fr 11:00-23:00").status(now) is OpenStatus.CLOSED

    @pytest.mark.parametrize("zone", [UTC, PLUS_TWO])
    def test_across_midnight(self, zone):
        now = datetime(2026, 12, 9, 23, 30, tzinfo=zone)
        hours = parsed(LATE_NIGHT)
        assert hours.status(now) is OpenStatus.OPEN
        assert hours.closes_at(now) == datetime(2026, 12, 10, 2, 0, tzinfo=zone)


class TestDaylightSavingFallBack:
    """Clocks in London went back at 02:00 BST on Sunday 2026-10-25."""

    def test_closes_at_after_the_repeated_hour_is_in_greenwich_mean_time(self):
        now = datetime(2026, 10, 24, 23, 0, tzinfo=LONDON)  # BST, UTC+1
        closing = parsed("Mo-Su 22:00-04:00").closes_at(now)
        assert closing == datetime(2026, 10, 25, 4, 0, tzinfo=LONDON)
        assert closing.utcoffset() == timedelta(0)

    def test_real_time_until_closing_is_an_hour_more_than_the_wall_clock_shows(self):
        now = datetime(2026, 10, 24, 23, 0, tzinfo=LONDON)
        closing = parsed("Mo-Su 22:00-04:00").closes_at(now)
        assert closing - now.astimezone(UTC) == timedelta(
            hours=6
        )  # 23:00 to 04:00 reads as 5
