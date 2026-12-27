"""Per-job importance levels and overrides: schedule helpers and rule parsing."""

from __future__ import annotations

from datetime import time
import math
from typing import Any
import unittest

from shared.config.job_rules import JobRule, parse_job_rule
from shared.config.scheduling import CheckTimes, every_nth, is_faster

MEXICO = "America/Mexico_City"
WHERE = "Job 'Apple' (store 'ph')"
LEVELS = {
    "low": {"check_every": 2, "delay_factor": 1.5},
    "minimal": {"check_every": 6, "delay_factor": 2},
    "bare": {},
}


def check_times(*labels: str) -> CheckTimes:
    return CheckTimes(tuple(time.fromisoformat(label) for label in labels), MEXICO)


SHIPPED = {
    "az": check_times("00:30", "09:30", "12:00", "14:30", "17:30", "20:30"),
    "ml": check_times("10:00", "14:00", "18:00", "22:00"),
    "lv": check_times("09:30", "15:00", "20:30"),
    "ph": check_times("10:30", "20:30"),
}


class EveryNthTests(unittest.TestCase):
    def test_every_second_check(self) -> None:
        cases = {
            "ph": ["10:30"],
            "az": ["00:30", "12:00", "17:30"],
            "lv": ["09:30", "20:30"],
        }
        for store, labels in cases.items():
            with self.subTest(store):
                self.assertEqual(every_nth(SHIPPED[store], 2), check_times(*labels))

    def test_a_large_divisor_keeps_the_first_time_only(self) -> None:
        for store, times in SHIPPED.items():
            with self.subTest(store):
                self.assertEqual(every_nth(times, 6), check_times(times.labels[0]))

    def test_an_interval_is_multiplied_and_one_changes_nothing(self) -> None:
        self.assertEqual(every_nth(400.0, 3), 1200.0)
        self.assertEqual(every_nth(400.0, 1), 400.0)
        self.assertEqual(every_nth(SHIPPED["az"], 1), SHIPPED["az"])


class IsFasterTests(unittest.TestCase):
    def test_floor(self) -> None:
        ph = SHIPPED["ph"]
        cases = {
            "interval below": (399.0, 400.0, True),
            "interval equal": (400.0, 400.0, False),
            "interval above": (401.0, 400.0, False),
            "more runs per day": (check_times("08:00", "14:00", "20:00"), ph, True),
            "same times": (ph, ph, False),
            "one daily time": (check_times("12:00"), ph, False),
            "smaller gap": (check_times("10:30", "19:30"), ph, True),
            "smaller gap across midnight": (check_times("00:30", "23:30"), ph, True),
            "interval equal to the average": (43200.0, ph, False),
            "interval below the average": (43199.0, ph, True),
            "times against a slower interval": (check_times("10:30"), 90000.0, True),
            "single time against a day": (check_times("10:30"), 86400.0, False),
        }
        for name, (job, store, expected) in cases.items():
            with self.subTest(name):
                self.assertIs(is_faster(job, store), expected)


class ParseJobRuleTests(unittest.TestCase):
    def parse(self, entry: dict[str, Any], levels: Any = LEVELS) -> JobRule | None:
        return parse_job_rule(entry, levels, MEXICO, WHERE)

    def parse_quietly(self, entry: dict[str, Any], levels: Any = LEVELS) -> JobRule | None:
        with self.assertNoLogs("shared.config.job_rules", level="WARNING"):
            return self.parse(entry, levels)

    def parse_warning(
        self, entry: dict[str, Any], *fragments: str, levels: Any = LEVELS
    ) -> JobRule | None:
        with self.assertLogs("shared.config.job_rules", level="WARNING") as logs:
            rule = self.parse(entry, levels)
        self.assertEqual(len(logs.output), 1, logs.output)
        for fragment in (WHERE, *fragments):
            self.assertIn(fragment, logs.output[0])
        return rule

    def test_no_keys_and_null_keys_mean_no_rule(self) -> None:
        for entry in (
            {},
            {"importance": None, "overrides": None},
            {"overrides": {}},
            {"overrides": {"schedule": None, "page_delay_range": None}},
        ):
            with self.subTest(entry=entry):
                self.assertIsNone(self.parse_quietly(entry))

    def test_a_level_and_own_values(self) -> None:
        self.assertEqual(
            self.parse_quietly({"importance": "low"}),
            JobRule(importance="low", check_every=2, delay_factor=1.5),
        )
        self.assertEqual(self.parse_quietly({"importance": "bare"}), JobRule(importance="bare"))
        overrides = {
            "schedule": ["10:30"],
            "page_delay_range": [20, 40],
            "job_delay_range": [300.5, 600],
        }
        self.assertEqual(
            self.parse_quietly({"importance": "low", "overrides": overrides}),
            JobRule(
                importance="low",
                check_every=2,
                delay_factor=1.5,
                schedule=check_times("10:30"),
                delays={"page_delay_range": (20.0, 40.0), "job_delay_range": (300.5, 600.0)},
            ),
        )
        self.assertEqual(
            self.parse_quietly({"overrides": {"schedule": 90000}}), JobRule(schedule=90000.0)
        )

    def test_level_names_are_case_sensitive_and_unknown_ones_are_listed(self) -> None:
        for name in ("Low", "urgent", ["low"], 3):
            with self.subTest(name=name):
                self.assertIsNone(
                    self.parse_warning({"importance": name}, "importance", "bare, low, minimal")
                )

    def test_a_non_mapping_level_or_level_list_is_unknown(self) -> None:
        for levels in ({"low": 2}, {"low": None}, ["low"], None):
            with self.subTest(levels=levels):
                self.assertIsNone(
                    self.parse_warning({"importance": "low"}, "importance", levels=levels)
                )

    def test_a_broken_part_of_a_level_keeps_the_rest(self) -> None:
        cases = {
            "check_every zero": ({"check_every": 0, "delay_factor": 2}, (1, 2.0)),
            "check_every float": ({"check_every": 1.5, "delay_factor": 2}, (1, 2.0)),
            "check_every bool": ({"check_every": True, "delay_factor": 2}, (1, 2.0)),
            "delay_factor below one": ({"check_every": 2, "delay_factor": 0.5}, (2, 1.0)),
            "delay_factor nan": ({"check_every": 2, "delay_factor": math.nan}, (2, 1.0)),
            "delay_factor inf": ({"check_every": 2, "delay_factor": math.inf}, (2, 1.0)),
            "check_every too large": ({"check_every": 10**308, "delay_factor": 2}, (1, 2.0)),
            "delay_factor too large": ({"check_every": 2, "delay_factor": 1e308}, (2, 1.0)),
            "delay_factor bool": ({"check_every": 2, "delay_factor": True}, (2, 1.0)),
            "unknown key": ({"check_every": 2, "every": 3}, (2, 1.0)),
        }
        for name, (level, (every, factor)) in cases.items():
            with self.subTest(name):
                rule = self.parse_warning(
                    {"importance": "x"}, "importance_levels.x", levels={"x": level}
                )
                self.assertEqual(rule, JobRule("x", every, factor))

    def test_a_broken_schedule_falls_back_to_the_store_not_the_level(self) -> None:
        for value in ([630], [], ["25:00"], math.nan, math.inf, 1e20, 0, True, "10:30", {"a": 1}):
            with self.subTest(value=value):
                rule = self.parse_warning(
                    {"importance": "low", "overrides": {"schedule": value}}, "overrides.schedule"
                )
                self.assertEqual(rule, JobRule("low", 1, 1.5))

    def test_a_broken_range_falls_back_to_the_store(self) -> None:
        for value in ([40, 20], [20], ["a", "b"], [-1, 5], [True, 5], [1, math.inf], 20):
            with self.subTest(value=value):
                rule = self.parse_warning(
                    {"importance": "low", "overrides": {"page_delay_range": value}},
                    "overrides.page_delay_range",
                )
                self.assertEqual(rule, JobRule("low", 2, 1.5, delays={"page_delay_range": None}))

    def test_an_unknown_override_key_is_warned_and_ignored(self) -> None:
        rule = self.parse_warning(
            {"overrides": {"shedule": ["10:30"], "schedule": ["10:30"]}}, "shedule"
        )

        self.assertEqual(rule, JobRule(schedule=check_times("10:30")))

    def test_overrides_that_are_not_a_mapping_are_ignored(self) -> None:
        rule = self.parse_warning({"importance": "low", "overrides": ["10:30"]}, "overrides")

        self.assertEqual(rule, JobRule("low", 2, 1.5))

    def test_a_rule_with_nothing_usable_is_no_rule(self) -> None:
        self.assertIsNone(
            self.parse_warning({"overrides": {"page_delay_range": [2, 1]}}, "page_delay_range")
        )


if __name__ == "__main__":
    unittest.main()
