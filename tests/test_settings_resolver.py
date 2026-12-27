"""Tests for the system -> store -> job config override hierarchy resolver."""

from __future__ import annotations

import unittest
from datetime import time
from unittest.mock import patch

from shared.config.job_rules import JobRule
from shared.config.notifications import NotificationDefaults, NotificationRuleDefault
from shared.config.scheduling import CheckTimes, SchedulingDefaults
from shared.settings.resolver import SettingsResolver
from utils.db import SQLitePersistenceBackend


def make_resolver(backend=None) -> SettingsResolver:
    return SettingsResolver(
        backend=backend,
        scheduling_defaults=SchedulingDefaults(
            default_interval_seconds=400,
            store_interval_seconds={"az": 600, "ml": 300},
        ),
        notification_defaults=NotificationDefaults(
            rules={
                "new_item": NotificationRuleDefault(mode="always"),
                "price_drop": NotificationRuleDefault(mode="threshold", threshold_percent=14),
            }
        ),
    )


class ScheduleResolutionTests(unittest.TestCase):
    def test_system_default_applies_without_a_backend(self) -> None:
        resolver = make_resolver(backend=None)

        self.assertEqual(resolver.get_schedule_interval("az"), 600)
        self.assertEqual(resolver.get_schedule_interval("ml"), 300)
        self.assertEqual(resolver.get_schedule_interval("unknown-store"), 400)

    def test_store_override_wins_over_system_default(self) -> None:
        backend = SQLitePersistenceBackend(":memory:")
        backend.upsert_store("az", display_name="Amazon")
        backend.set_store_schedule("az", 111)
        resolver = make_resolver(backend=backend)

        self.assertEqual(resolver.get_schedule_interval("az"), 111)

    def test_job_override_wins_over_store_override(self) -> None:
        backend = SQLitePersistenceBackend(":memory:")
        backend.upsert_store("az", display_name="Amazon")
        backend.set_store_schedule("az", 111)
        search = backend.upsert_search(
            provider="az", job_id="job-1", storage_path="amazon/job-1.json"
        )
        backend.set_job_schedule(search.id, 222)
        resolver = make_resolver(backend=backend)

        self.assertEqual(resolver.get_schedule_interval("az", search.id), 222)
        # A sibling job with no override still falls back to the store override.
        other_search = backend.upsert_search(
            provider="az", job_id="job-2", storage_path="amazon/job-2.json"
        )
        self.assertEqual(resolver.get_schedule_interval("az", other_search.id), 111)

    def test_invalidate_job_forces_a_fresh_read(self) -> None:
        backend = SQLitePersistenceBackend(":memory:")
        search = backend.upsert_search(
            provider="az", job_id="job-1", storage_path="amazon/job-1.json"
        )
        resolver = make_resolver(backend=backend)

        self.assertEqual(resolver.get_schedule_interval("az", search.id), 600)

        backend.set_job_schedule(search.id, 5000)
        # Cached value is stale until invalidated.
        self.assertEqual(resolver.get_schedule_interval("az", search.id), 600)
        resolver.invalidate_job(search.id)
        self.assertEqual(resolver.get_schedule_interval("az", search.id), 5000)


CHECK_TIMES = CheckTimes((time(10, 30), time(20, 30)), "America/Mexico_City")


def make_check_time_resolver(backend=None) -> SettingsResolver:
    return SettingsResolver(
        backend=backend,
        scheduling_defaults=SchedulingDefaults(
            default_interval_seconds=400,
            store_check_times={"ph": CHECK_TIMES},
        ),
        notification_defaults=NotificationDefaults(rules={}),
    )


class CheckTimeResolutionTests(unittest.TestCase):
    def test_check_times_apply_only_without_an_override(self) -> None:
        resolver = make_check_time_resolver()

        self.assertEqual(resolver.get_check_times("ph"), CHECK_TIMES)
        self.assertEqual(resolver.get_schedule_interval("ph"), 43200)
        self.assertIsNone(resolver.get_check_times("az"))
        self.assertEqual(resolver.get_schedule_interval("az"), 400)

    def test_job_beats_store_beats_check_times_and_clearing_restores_them(self) -> None:
        backend = SQLitePersistenceBackend(":memory:")
        backend.upsert_store("ph", display_name="Palacio")
        search = backend.upsert_search(provider="ph", job_id="job-1", storage_path="ph/1.json")
        resolver = make_check_time_resolver(backend)
        self.assertEqual(resolver.get_check_times("ph", search.id), CHECK_TIMES)

        backend.set_store_schedule("ph", 900)
        resolver.invalidate_store("ph")
        self.assertIsNone(resolver.get_check_times("ph", search.id))
        self.assertEqual(resolver.get_schedule_interval("ph", search.id), 900)

        backend.set_job_schedule(search.id, 1800)
        resolver.invalidate_job(search.id)
        self.assertIsNone(resolver.get_check_times("ph", search.id))
        self.assertEqual(resolver.get_schedule_interval("ph", search.id), 1800)

        backend.set_job_schedule(search.id, None)
        backend.set_store_schedule("ph", None)
        resolver.invalidate_job(search.id)
        resolver.invalidate_store("ph")
        self.assertEqual(resolver.get_check_times("ph", search.id), CHECK_TIMES)
        self.assertEqual(resolver.get_schedule_interval("ph", search.id), 43200)


class JobRuleResolutionTests(unittest.TestCase):
    """``ph`` is checked at 10:30 and 20:30; ``az`` runs every 600 seconds."""

    LOW = JobRule(importance="low", check_every=2)

    def setUp(self) -> None:
        self.backend = SQLitePersistenceBackend(":memory:")
        self.addCleanup(self.backend.close)
        self.backend.upsert_store("ph", display_name="Palacio")
        self.backend.upsert_store("az", display_name="Amazon")
        self.resolver = SettingsResolver(
            backend=self.backend,
            scheduling_defaults=SchedulingDefaults(
                default_interval_seconds=400,
                store_interval_seconds={"az": 600},
                store_check_times={"ph": CHECK_TIMES},
            ),
            notification_defaults=NotificationDefaults(rules={}),
        )

    def job(self, name: str, provider: str = "ph", rule: JobRule | None = None) -> int:
        search = self.backend.upsert_search(
            provider=provider, job_id=name, storage_path=f"{provider}/{name}.json"
        )
        if rule is not None:
            self.resolver.set_job_rule(search.id, rule)
        return search.id

    def schedule(self, search_id: int, provider: str = "ph") -> tuple[float, list[str] | None]:
        times = self.resolver.get_check_times(provider, search_id)
        return (
            self.resolver.get_schedule_interval(provider, search_id),
            None if times is None else times.labels,
        )

    def set_store(self, seconds: int | None, store: str = "ph") -> None:
        self.backend.set_store_schedule(store, seconds)
        self.resolver.invalidate_store(store)

    def test_a_level_divides_the_store_schedule_and_follows_store_overrides(self) -> None:
        checked = self.job("a", rule=self.LOW)
        timed = self.job("b", "az", self.LOW)

        self.assertEqual(self.schedule(checked), (86400, ["10:30"]))
        self.assertEqual(self.schedule(timed, "az"), (1200, None))
        self.assertEqual(self.resolver.get_job_importance(checked), "low")

        self.set_store(900)
        self.assertEqual(self.schedule(checked), (1800, None))
        self.set_store(None)
        self.assertEqual(self.schedule(checked), (86400, ["10:30"]))

    def test_settings_page_beats_own_schedule_beats_level(self) -> None:
        own = CheckTimes((time(12, 0),), CHECK_TIMES.timezone)
        search_id = self.job("a", rule=JobRule("low", 6, schedule=own))
        self.assertEqual(self.schedule(search_id), (86400, ["12:00"]))

        self.backend.set_job_schedule(search_id, 50000)
        self.resolver.invalidate_job(search_id)
        self.assertEqual(self.schedule(search_id), (50000, None))

        self.backend.set_job_schedule(search_id, None)
        self.resolver.invalidate_job(search_id)
        self.assertEqual(self.schedule(search_id), (86400, ["12:00"]))

    def test_an_unregistered_job_keeps_the_store_schedule(self) -> None:
        search_id = self.job("a")

        self.assertEqual(self.schedule(search_id), (43200, ["10:30", "20:30"]))
        self.assertIsNone(self.resolver.get_job_importance(search_id))

    def test_a_faster_own_schedule_uses_the_store_and_warns_once(self) -> None:
        search_id = self.job("Apple", rule=JobRule("low", 1, schedule=630.0))

        with self.assertLogs("shared.settings.resolver", level="WARNING") as logs:
            for _ in range(3):
                self.assertEqual(self.schedule(search_id), (43200, ["10:30", "20:30"]))
                self.resolver.invalidate_job(search_id)

        self.assertEqual(
            [record.getMessage() for record in logs.records],
            [
                "Job 'Apple' (store 'ph'): overrides.schedule 630 s is faster than the "
                "store; using the store value."
            ],
        )

    def test_a_closer_gap_across_midnight_is_faster(self) -> None:
        own = CheckTimes((time(0, 30), time(23, 30)), CHECK_TIMES.timezone)
        search_id = self.job("a", rule=JobRule(schedule=own))

        with self.assertLogs("shared.settings.resolver", level="WARNING") as logs:
            self.assertEqual(self.schedule(search_id), (43200, ["10:30", "20:30"]))

        self.assertIn("overrides.schedule 00:30, 23:30", logs.output[0])

    def test_a_stale_fast_settings_interval_is_ignored_with_one_warning(self) -> None:
        plain = self.job("plain")
        low = self.job("low", rule=self.LOW)
        for search_id in (plain, low):
            self.backend.set_job_schedule(search_id, 60)

        with self.assertLogs("shared.settings.resolver", level="WARNING") as logs:
            for _ in range(2):
                self.assertEqual(self.schedule(plain), (43200, ["10:30", "20:30"]))
                self.assertEqual(self.schedule(low), (86400, ["10:30"]))
                self.resolver.invalidate_store("ph")

        self.assertEqual(len(logs.output), 2, logs.output)
        self.assertIn("Job 'plain' (store 'ph'): Settings page interval 60 s", logs.output[0])
        self.assertIn("Job 'low' (store 'ph'): Settings page interval 60 s", logs.output[1])

    def test_slowing_the_store_logs_each_newly_broken_rule_once(self) -> None:
        search_id = self.job("a", rule=JobRule(schedule=50000.0))
        self.backend.set_job_schedule(search_id, 100000)
        with self.assertNoLogs("shared.settings.resolver", level="WARNING"):
            self.assertEqual(self.schedule(search_id), (100000, None))

        # 60000 s breaks only the own schedule, hidden by the Settings interval.
        with self.assertLogs("shared.settings.resolver", level="WARNING") as logs:
            self.set_store(60000)
            self.assertEqual(self.schedule(search_id), (100000, None))
        self.assertEqual(len(logs.output), 1)
        self.assertIn("overrides.schedule", logs.output[0])

        with self.assertLogs("shared.settings.resolver", level="WARNING") as logs:
            self.set_store(200000)
            self.assertEqual(self.schedule(search_id), (200000, None))
        self.assertEqual(len(logs.output), 1)
        self.assertIn("Settings page interval", logs.output[0])

        # Recovering and breaking again is logged again.
        with self.assertNoLogs("shared.settings.resolver", level="WARNING"):
            self.set_store(None)
            self.schedule(search_id)
        with self.assertLogs("shared.settings.resolver", level="WARNING"):
            self.set_store(60000)
            self.schedule(search_id)

    def test_a_failed_read_is_not_cached_and_does_not_repeat_the_warning(self) -> None:
        search_id = self.job("a", rule=JobRule(schedule=60.0))
        with self.assertLogs("shared.settings.resolver", level="WARNING"):
            self.schedule(search_id)
        self.resolver.invalidate_job(search_id)

        with patch.object(self.backend, "get_job_schedule", side_effect=RuntimeError("down")):
            with self.assertRaises(RuntimeError):
                self.resolver.get_check_times("ph", search_id)

        with self.assertNoLogs("shared.settings.resolver", level="WARNING"):
            self.assertEqual(self.schedule(search_id), (43200, ["10:30", "20:30"]))


class NotificationRuleResolutionTests(unittest.TestCase):
    def test_system_default_applies_without_a_backend(self) -> None:
        resolver = make_resolver(backend=None)

        new_item = resolver.get_notification_rule("az", None, "new_item")
        self.assertEqual(new_item.mode, "always")

        price_drop = resolver.get_notification_rule("az", None, "price_drop")
        self.assertEqual(price_drop.mode, "threshold")
        self.assertEqual(price_drop.threshold_percent, 14)

    def test_store_rule_overrides_system_default(self) -> None:
        backend = SQLitePersistenceBackend(":memory:")
        backend.upsert_store("az", display_name="Amazon")
        backend.upsert_store_notification_rule("az", "new_item", mode="off")
        resolver = make_resolver(backend=backend)

        rule = resolver.get_notification_rule("az", None, "new_item")
        self.assertEqual(rule.mode, "off")

    def test_job_rule_overrides_store_rule_and_carries_channel_config(self) -> None:
        backend = SQLitePersistenceBackend(":memory:")
        backend.upsert_store("az", display_name="Amazon")
        backend.upsert_store_notification_rule("az", "new_item", mode="off")
        search = backend.upsert_search(
            provider="az", job_id="job-1", storage_path="amazon/job-1.json"
        )
        backend.upsert_job_notification_rule(
            search.id, "new_item", mode="always", channel_config={"chat_id": "12345"}
        )
        resolver = make_resolver(backend=backend)

        job_rule = resolver.get_notification_rule("az", search.id, "new_item")
        self.assertEqual(job_rule.mode, "always")
        self.assertEqual(job_rule.channel_config, {"chat_id": "12345"})

        # A sibling job with no override falls back to the store's "off" rule.
        other_search = backend.upsert_search(
            provider="az", job_id="job-2", storage_path="amazon/job-2.json"
        )
        sibling_rule = resolver.get_notification_rule("az", other_search.id, "new_item")
        self.assertEqual(sibling_rule.mode, "off")

    def test_disabled_rule_is_skipped_in_favor_of_the_next_tier(self) -> None:
        backend = SQLitePersistenceBackend(":memory:")
        backend.upsert_store("az", display_name="Amazon")
        backend.upsert_store_notification_rule("az", "new_item", mode="off")
        search = backend.upsert_search(
            provider="az", job_id="job-1", storage_path="amazon/job-1.json"
        )
        backend.upsert_job_notification_rule(search.id, "new_item", mode="always", is_enabled=False)
        resolver = make_resolver(backend=backend)

        rule = resolver.get_notification_rule("az", search.id, "new_item")
        self.assertEqual(rule.mode, "off")

    def test_invalidate_store_forces_a_fresh_read(self) -> None:
        backend = SQLitePersistenceBackend(":memory:")
        backend.upsert_store("az", display_name="Amazon")
        resolver = make_resolver(backend=backend)

        self.assertEqual(resolver.get_notification_rule("az", None, "new_item").mode, "always")

        backend.upsert_store_notification_rule("az", "new_item", mode="off")
        self.assertEqual(resolver.get_notification_rule("az", None, "new_item").mode, "always")
        resolver.invalidate_store("az")
        self.assertEqual(resolver.get_notification_rule("az", None, "new_item").mode, "off")


if __name__ == "__main__":
    unittest.main()
