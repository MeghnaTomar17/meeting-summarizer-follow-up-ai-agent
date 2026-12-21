"""Deterministic deadline resolution: reference date, year policy, ambiguity."""

from __future__ import annotations

import sys
import unittest
from datetime import date, datetime, time, timezone
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from shared.utils.deadlines import (  # noqa: E402
    DeadlineRepresentationError,
    deadline_instant,
    is_date_only,
    is_grounded,
    parse_deadline_text,
    resolve_task_deadline,
)

IST = "Asia/Kolkata"
# Sunday 20 December 2026: the Infrastructure / Atlas / Onboarding fixtures.
REF = date(2026, 12, 20)


def resolve(text, *, ref=REF, tz=IST, model=None, source=None):
    return resolve_task_deadline(
        due_text=text,
        model_due_date=model,
        reference_date=ref,
        timezone_name=tz,
        source_text=source,
    )


class YearlessDatesUseTheMeetingReference(unittest.TestCase):
    def test_infrastructure_fixture_deadlines_land_in_2026_not_2023(self) -> None:
        for text, expected in (
            ("December 27", date(2026, 12, 27)),
            ("December 23", date(2026, 12, 23)),
            ("December 26", date(2026, 12, 26)),
            ("Dec 24", date(2026, 12, 24)),
        ):
            with self.subTest(text=text):
                deadline = resolve(text)
                self.assertIsNotNone(deadline)
                local = deadline.due_at.astimezone(deadline.due_at.tzinfo).date()
                self.assertEqual(local.year, 2026)
                self.assertEqual(
                    parse_deadline_text(text, reference_date=REF)[0], expected
                )

    def test_date_only_deadline_is_end_of_local_day_and_flagged(self) -> None:
        deadline = resolve("December 27")
        self.assertTrue(deadline.date_only)
        self.assertEqual(
            deadline.due_at, datetime(2026, 12, 27, 18, 29, 59, 999999, tzinfo=timezone.utc)
        )
        self.assertTrue(is_date_only(deadline.due_at))

    def test_meeting_day_itself_is_allowed(self) -> None:
        self.assertEqual(
            parse_deadline_text("December 20", reference_date=REF)[0], REF
        )

    def test_year_boundary_rolls_into_next_year(self) -> None:
        ref = date(2026, 12, 28)
        self.assertEqual(
            parse_deadline_text("January 5", reference_date=ref)[0], date(2027, 1, 5)
        )

    def test_distant_yearless_date_is_ambiguous_not_guessed(self) -> None:
        # The next 20 December is 351 days after a 3 January meeting.
        self.assertIsNone(
            parse_deadline_text("December 20", reference_date=date(2027, 1, 3))
        )

    def test_feb_29_waits_for_a_real_leap_day(self) -> None:
        # 2027 has no 29 February; 2028-02-29 is 71 days after a 20 December 2027 meeting
        self.assertEqual(
            parse_deadline_text("February 29", reference_date=date(2027, 12, 20))[0],
            date(2028, 2, 29),
        )
        # ...but 364 days after a 1 March 2027 meeting, which is too far to trust.
        self.assertIsNone(
            parse_deadline_text("February 29", reference_date=date(2027, 3, 1))
        )

    def test_date_formats(self) -> None:
        for text in ("22 December", "22nd December", "December 22nd", "Dec. 22", "22 Dec"):
            with self.subTest(text=text):
                self.assertEqual(
                    parse_deadline_text(text, reference_date=REF)[0], date(2026, 12, 22)
                )


class ExplicitDatesAndTimes(unittest.TestCase):
    def test_explicit_year_is_preserved_even_when_not_the_meeting_year(self) -> None:
        self.assertEqual(
            parse_deadline_text("December 27, 2023", reference_date=REF)[0],
            date(2023, 12, 27),
        )
        self.assertEqual(
            parse_deadline_text("2027-01-15", reference_date=REF)[0], date(2027, 1, 15)
        )

    def test_explicit_time_is_kept_and_not_date_only(self) -> None:
        deadline = resolve("December 22, 5 PM")
        self.assertFalse(deadline.date_only)
        # 17:00 IST is 11:30 UTC.
        self.assertEqual(
            deadline.due_at, datetime(2026, 12, 22, 11, 30, tzinfo=timezone.utc)
        )
        self.assertFalse(is_date_only(deadline.due_at))

    def test_clock_time_variants(self) -> None:
        cases = {
            "December 22 at 5:30 pm": time(17, 30),
            "Dec 23 noon": time(12, 0),
            "Dec 23 9 AM": time(9, 0),
            "December 23, 17:00": time(17, 0),
            "Dec 23 6 p.m.": time(18, 0),
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(
                    parse_deadline_text(text, reference_date=REF)[1], expected
                )

    def test_wrong_dates_and_times_are_refused_rather_than_guessed(self) -> None:
        wrong_date = (
            "Dec 23 2000",            # a misread time, not the year 2000
            "Monday the 28th",        # the day number would be silently dropped
            "Friday 12/23",
            "Friday the 25th",
            "Dec 22 to 24",
        )
        for text in wrong_date:
            with self.subTest(text=text):
                self.assertIsNone(parse_deadline_text(text, reference_date=REF))
        self.assertEqual(parse_deadline_text("Dec 23 1930 hours", reference_date=REF),
                         (date(2026, 12, 23), time(19, 30)))
        date_only = ("December 23 1800", "Dec 23 5:00", "Dec 23 12 AM", "Dec 22 5 PM EST", "Dec 22 5 PM IST", "Dec 22 5 PM +05:30")
        for text in date_only:
            with self.subTest(text=text):
                self.assertIsNone(parse_deadline_text(text, reference_date=REF)[1])
        self.assertEqual(parse_deadline_text("Dec 22 09:30", reference_date=REF)[1], time(9, 30))
        self.assertEqual(parse_deadline_text("Dec 22 17:00", reference_date=REF)[1], time(17, 0))

    def test_a_far_explicit_year_is_ambiguous_but_a_near_one_is_kept(self) -> None:
        self.assertEqual(parse_deadline_text("December 27, 2023", reference_date=REF)[0], date(2023, 12, 27))
        self.assertIsNone(parse_deadline_text("December 27, 2000", reference_date=REF))
        self.assertEqual(parse_deadline_text("December 27, 2000", reference_date=None)[0], date(2000, 12, 27))
        self.assertIsNone(parse_deadline_text("December 27, 1930", reference_date=None))

    def test_conflicting_times_keep_the_date_but_drop_the_time(self) -> None:
        parsed = parse_deadline_text("December 22, 5 PM or 6 PM", reference_date=REF)
        self.assertEqual(parsed, (date(2026, 12, 22), None))

    def test_timezone_changes_the_instant_and_can_change_the_utc_day(self) -> None:
        los_angeles = resolve("December 22", tz="America/Los_Angeles")
        self.assertEqual(
            los_angeles.due_at,
            datetime(2026, 12, 23, 7, 59, 59, 999999, tzinfo=timezone.utc),
        )
        self.assertTrue(is_date_only(los_angeles.due_at))

    def test_nonexistent_local_time_in_a_dst_gap_is_rejected(self) -> None:
        # 02:30 does not exist in New York on 2026-03-08.
        with self.assertRaises(DeadlineRepresentationError):
            deadline_instant(date(2026, 3, 8), time(2, 30), "America/New_York")
        with self.assertRaises(DeadlineRepresentationError):
            deadline_instant(date(2011, 12, 30), None, "Pacific/Apia")

    def test_unknown_timezone_is_an_error_not_a_guess(self) -> None:
        with self.assertRaises(DeadlineRepresentationError):
            resolve("December 23", tz="Invalid/Timezone")


class RelativeAndAmbiguousPhrases(unittest.TestCase):
    def test_today_tomorrow_and_bare_weekday(self) -> None:
        self.assertEqual(parse_deadline_text("today", reference_date=REF)[0], REF)
        self.assertEqual(
            parse_deadline_text("tomorrow morning", reference_date=REF)[0],
            date(2026, 12, 21),
        )
        # 2026-12-20 is a Sunday; Friday is 25 December.
        self.assertEqual(
            parse_deadline_text("by Friday", reference_date=REF)[0], date(2026, 12, 25)
        )
        self.assertEqual(
            parse_deadline_text("this Friday", reference_date=REF)[0], date(2026, 12, 25)
        )
        # Same weekday as the meeting means the following week, not today.
        self.assertEqual(
            parse_deadline_text("Sunday", reference_date=REF)[0], date(2026, 12, 27)
        )

    def test_ambiguous_phrases_yield_no_deadline(self) -> None:
        for text in (
            "next Friday",
            "last Friday",
            "next week",
            "end of the month",
            "12/23",
            "the 23rd",
            "December 22 to December 24",
            "Dec 22-24",              # a range is not a single deadline
            "22-24 December",
            "December 22 to 24",
            "Dec 22 or 23",
            "December 22 and 23",
            "soon",
            "5 PM",  # a time without any date
        ):
            with self.subTest(text=text):
                self.assertIsNone(parse_deadline_text(text, reference_date=REF))

    def test_times_and_ordinary_text_after_a_date_are_not_mistaken_for_a_range(self) -> None:
        for text, expected in (
            ("December 22, 5 PM to 6 PM", (date(2026, 12, 22), None)),   # conflicting times: date only
            ("Dec 22 17:00 to 18:00", (date(2026, 12, 22), None)),
            ("December 22 at 5 pm", (date(2026, 12, 22), time(17, 0))),
            ("by Dec 22 - end of day", (date(2026, 12, 22), None)),
        ):
            with self.subTest(text=text):
                self.assertEqual(parse_deadline_text(text, reference_date=REF), expected)

    def test_invalid_calendar_dates_are_rejected(self) -> None:
        self.assertIsNone(parse_deadline_text("February 30, 2027", reference_date=REF))
        self.assertIsNone(parse_deadline_text("2027-13-40", reference_date=REF))


class MissingReferenceOrTimezone(unittest.TestCase):
    def test_without_a_reference_only_explicit_full_dates_resolve(self) -> None:
        self.assertIsNone(resolve("December 23", ref=None))
        self.assertIsNone(resolve("tomorrow", ref=None))
        self.assertIsNone(resolve("Friday", ref=None))
        explicit = resolve("December 23, 2026", ref=None)
        self.assertEqual(
            explicit.due_at, datetime(2026, 12, 23, 18, 29, 59, 999999, tzinfo=timezone.utc)
        )

    def test_a_resolved_deadline_without_a_timezone_cannot_be_represented(self) -> None:
        with self.assertRaises(DeadlineRepresentationError):
            resolve("December 23, 2026", tz=None)
        with self.assertRaises(DeadlineRepresentationError):
            resolve(None, tz=None, model=date(2026, 12, 23))

    def test_text_that_resolves_to_nothing_never_raises_even_without_a_timezone(self) -> None:
        for text in ("soon", "next Friday", "sometime in Q1", "the 23rd", "Dec 22-24"):
            with self.subTest(text=text):
                self.assertIsNone(resolve(text, tz=None))

    def test_no_stated_deadline_stays_null_with_or_without_a_timezone(self) -> None:
        self.assertIsNone(resolve(None))
        self.assertIsNone(resolve(None, tz=None))


class ModelSuppliedValuesAreNotTrusted(unittest.TestCase):
    def test_model_year_is_ignored_when_it_quoted_words_without_a_year(self) -> None:
        # The recorded defect: "December 27" came back as 2023-12-27.
        deadline = resolve("December 27", model=date(2023, 12, 27))
        self.assertEqual(
            deadline.due_at, datetime(2026, 12, 27, 18, 29, 59, 999999, tzinfo=timezone.utc)
        )

    def test_unparseable_quote_ignores_the_models_own_arithmetic(self) -> None:
        self.assertIsNone(resolve("next Friday", model=date(2026, 12, 25)))

    def test_unquoted_model_date_must_fall_after_the_meeting(self) -> None:
        source = "Please send it by December 27, and the old plan was dated December 19."
        self.assertIsNone(resolve(None, model=date(2023, 12, 27), source=source))
        self.assertIsNone(resolve(None, model=date(2026, 12, 19), source=source))
        self.assertIsNone(resolve(None, model=date(2028, 1, 1), source=source))
        accepted = resolve(None, model=date(2026, 12, 27), source=source)
        self.assertTrue(accepted.date_only)
        self.assertIsNone(resolve(None, model=date(2026, 12, 27), ref=None, source=source))

    def test_a_plausible_unquoted_model_date_is_not_evidence(self) -> None:
        # The meeting is on 20 Dec 2026; the transcript never states 28 December for this task.
        source = "Priya will send the plan by December 22 and Rohan owns the rollout."
        self.assertIsNone(resolve(None, model=date(2026, 12, 28), source=source))
        self.assertIsNone(resolve(None, model=date(2026, 12, 28)))            # no source: cannot be grounded
        self.assertIsNone(resolve(None, model=date(2026, 12, 28), source=""))
        # ...but the same date IS accepted when the text itself states it, in any supported spelling.
        for stated in ("by December 28", "by 28 Dec", "by 2026-12-28", "by Dec 28th"):
            with self.subTest(stated=stated):
                self.assertEqual(
                    resolve(None, model=date(2026, 12, 28), source=f"Rohan will deploy {stated}.").due_at.date(),
                    date(2026, 12, 28))


class QuotedWordsMustComeFromTheTranscript(unittest.TestCase):
    SOURCE = "Priya, please implement idempotency protection and fix both tests by December 22, 5 PM."

    def test_quote_matches_ignoring_case_and_punctuation(self) -> None:
        self.assertTrue(is_grounded("december 22 5 pm", self.SOURCE))
        self.assertTrue(is_grounded("December 22, 5 PM", self.SOURCE))

    def test_invented_or_altered_quote_is_rejected(self) -> None:
        self.assertFalse(is_grounded("December 22, 2023", self.SOURCE))
        self.assertFalse(is_grounded("December 2", self.SOURCE))
        self.assertFalse(is_grounded("", self.SOURCE))
        self.assertIsNone(resolve("December 27, 2023", source=self.SOURCE))

    def test_grounded_quote_resolves(self) -> None:
        deadline = resolve("December 22, 5 PM", source=self.SOURCE)
        self.assertEqual(
            deadline.due_at, datetime(2026, 12, 22, 11, 30, tzinfo=timezone.utc)
        )


if __name__ == "__main__":
    unittest.main()
