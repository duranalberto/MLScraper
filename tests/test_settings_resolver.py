"""Tests for the system -> store -> job config override hierarchy resolver."""

from __future__ import annotations

import unittest

from shared.config.notifications import NotificationDefaults, NotificationRuleDefault
from shared.config.scheduling import SchedulingDefaults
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
        backend.set_job_schedule(search.id, 22)
        resolver = make_resolver(backend=backend)

        self.assertEqual(resolver.get_schedule_interval("az", search.id), 22)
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

        backend.set_job_schedule(search.id, 5)
        # Cached value is stale until invalidated.
        self.assertEqual(resolver.get_schedule_interval("az", search.id), 600)
        resolver.invalidate_job(search.id)
        self.assertEqual(resolver.get_schedule_interval("az", search.id), 5)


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
