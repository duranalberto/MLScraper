from __future__ import annotations

import asyncio
import unittest
from unittest.mock import Mock

from scraper.runtime.notifications import (
    NotificationDispatcher,
    NotificationEvent,
    NotificationEventType,
    evaluate_notification_event,
    parse_price,
)
from scraper.runtime.telegram_notifications import TelegramNotifier, TelegramObserver
from shared.config.notifications import NotificationDefaults, NotificationRuleDefault
from shared.config.scheduling import SchedulingDefaults
from shared.settings.resolver import SettingsResolver, set_settings_resolver
from utils.db import set_persistence_backend


class ParsePriceTests(unittest.TestCase):
    def test_parse_price_accepts_numeric_and_comma_separated_strings(self) -> None:
        self.assertEqual(parse_price(123), 123.0)
        self.assertEqual(parse_price(123.45), 123.45)
        self.assertEqual(parse_price("1,234.50"), 1234.5)

    def test_parse_price_returns_none_for_empty_or_unparseable_values(self) -> None:
        self.assertIsNone(parse_price(None))
        self.assertIsNone(parse_price(""))
        self.assertIsNone(parse_price("not a price"))
        self.assertIsNone(parse_price(object()))


def make_resolver(backend=None) -> SettingsResolver:
    return SettingsResolver(
        backend=backend,
        scheduling_defaults=SchedulingDefaults(default_interval_seconds=400),
        notification_defaults=NotificationDefaults(
            rules={
                "new_item": NotificationRuleDefault(mode="always"),
                "price_drop": NotificationRuleDefault(mode="threshold", threshold_percent=14),
            }
        ),
    )


class RuleDrivenEvaluationTests(unittest.TestCase):
    """evaluate_notification_event honors the resolved per-store/per-job rule."""

    def test_new_item_mode_off_is_silent_but_not_due_to_initial_scrape(self) -> None:
        from utils.db import SQLitePersistenceBackend

        backend = SQLitePersistenceBackend(":memory:")
        backend.upsert_store("az", display_name="Amazon")
        backend.upsert_store_notification_rule("az", "new_item", mode="off")
        resolver = make_resolver(backend=backend)
        logger = Mock()

        event = evaluate_notification_event(
            broadcast_type="new_element",
            element={"provider": "az", "title": "New arrival", "is_initial_scrape": False},
            logger=logger,
            resolver=resolver,
        )

        self.assertIsNone(event)

    def test_new_item_mode_always_emits_with_resolved_channel_config(self) -> None:
        from utils.db import SQLitePersistenceBackend

        backend = SQLitePersistenceBackend(":memory:")
        backend.upsert_store("az", display_name="Amazon")
        backend.upsert_store_notification_rule(
            "az", "new_item", mode="always", channel_config={"chat_id": "999"}
        )
        resolver = make_resolver(backend=backend)
        logger = Mock()

        event = evaluate_notification_event(
            broadcast_type="new_element",
            element={"provider": "az", "title": "New arrival", "is_initial_scrape": False},
            logger=logger,
            resolver=resolver,
        )

        self.assertIsNotNone(event)
        assert event is not None
        self.assertEqual(event.channel_config, {"chat_id": "999"})

    def test_price_drop_mode_always_emits_even_below_default_threshold(self) -> None:
        from utils.db import SQLitePersistenceBackend

        backend = SQLitePersistenceBackend(":memory:")
        backend.upsert_store("az", display_name="Amazon")
        backend.upsert_store_notification_rule("az", "price_drop", mode="always")
        resolver = make_resolver(backend=backend)
        logger = Mock()

        event = evaluate_notification_event(
            broadcast_type="is_updated",
            element={
                "provider": "az",
                "title": "Small drop",
                "price": 99.0,
                "history": [{"price": 100.0, "datetime": "2026-01-01"}],
            },
            logger=logger,
            resolver=resolver,
        )

        self.assertIsNotNone(event)
        assert event is not None
        self.assertEqual(event.event_type, NotificationEventType.PRICE_DROP)

    def test_price_drop_mode_off_is_silent(self) -> None:
        from utils.db import SQLitePersistenceBackend

        backend = SQLitePersistenceBackend(":memory:")
        backend.upsert_store("az", display_name="Amazon")
        backend.upsert_store_notification_rule("az", "price_drop", mode="off")
        resolver = make_resolver(backend=backend)
        logger = Mock()

        event = evaluate_notification_event(
            broadcast_type="is_updated",
            element={
                "provider": "az",
                "title": "Huge drop",
                "price": 10.0,
                "history": [{"price": 100.0, "datetime": "2026-01-01"}],
            },
            logger=logger,
            resolver=resolver,
        )

        self.assertIsNone(event)

    def test_job_rule_overrides_store_rule(self) -> None:
        from utils.db import SQLitePersistenceBackend

        backend = SQLitePersistenceBackend(":memory:")
        backend.upsert_store("az", display_name="Amazon")
        backend.upsert_store_notification_rule("az", "new_item", mode="off")
        search = backend.upsert_search(
            provider="az", job_id="job-1", storage_path="amazon/job-1.json"
        )
        backend.upsert_job_notification_rule(search.id, "new_item", mode="always")
        resolver = make_resolver(backend=backend)
        logger = Mock()

        event = evaluate_notification_event(
            broadcast_type="new_element",
            element={
                "provider": "az",
                "search_id": search.id,
                "title": "New arrival",
                "is_initial_scrape": False,
            },
            logger=logger,
            resolver=resolver,
        )

        self.assertIsNotNone(event)


class NotificationDispatcherQueueAndObserverTests(unittest.IsolatedAsyncioTestCase):
    """Broadcasting with no explicit resolver falls back to the process-wide
    ``SettingsResolver`` singleton, which lazily resolves (and globally caches)
    a persistence backend — reset both so that cache doesn't leak into later
    tests that expect no backend to be active."""

    def tearDown(self) -> None:
        set_settings_resolver(None)
        set_persistence_backend(None)

    async def test_running_dispatcher_enqueues_without_blocking_caller(self) -> None:
        observer_started = asyncio.Event()
        release_observer = asyncio.Event()
        received: list[NotificationEvent] = []

        class SlowObserver:
            async def notify(self, event: NotificationEvent) -> None:
                observer_started.set()
                await release_observer.wait()
                received.append(event)

        dispatcher = NotificationDispatcher(Mock(), observers=[SlowObserver()])
        dispatcher.start()
        try:
            await asyncio.wait_for(
                dispatcher.broadcast(
                    "new_element",
                    {
                        "job_id": "Macbook",
                        "title": "MacBook Pro",
                        "price": 25000.0,
                        "url": "https://example.test/mac",
                        "is_initial_scrape": False,
                    },
                ),
                timeout=0.05,
            )
            await asyncio.wait_for(observer_started.wait(), timeout=0.5)
            self.assertEqual(len(received), 0)

            release_observer.set()
            await dispatcher.stop(drain=True)
            self.assertEqual(len(received), 1)
            self.assertEqual(received[0].event_type, NotificationEventType.NEW_ELEMENT)
        finally:
            release_observer.set()
            await dispatcher.stop(drain=False)

    async def test_dispatcher_fans_out_to_multiple_observers_and_isolates_failures(self) -> None:
        events_a: list[NotificationEvent] = []
        events_b: list[NotificationEvent] = []

        class FailingObserver:
            async def notify(self, event: NotificationEvent) -> None:
                raise RuntimeError("observer transport down")

        class RecordingObserver:
            def __init__(self, target: list[NotificationEvent]) -> None:
                self.target = target

            async def notify(self, event: NotificationEvent) -> None:
                self.target.append(event)

        logger = Mock()
        obs_a = RecordingObserver(events_a)
        obs_b = RecordingObserver(events_b)
        dispatcher = TelegramNotifier(logger, observers=[obs_a, FailingObserver()])
        dispatcher.add_observer(obs_b)
        dispatcher.start()
        try:
            await dispatcher.broadcast(
                "is_updated",
                {
                    "title": "Switch 2",
                    "price": 8000.0,
                    "url": "https://example.test/switch2",
                    "history": [{"price": 10000.0, "datetime": "2026-01-01"}],
                },
            )
            await dispatcher.stop(drain=True)
        finally:
            await dispatcher.stop(drain=False)

        self.assertEqual(len(events_a), 1)
        self.assertEqual(len(events_b), 1)
        self.assertEqual(events_a[0].event_type, NotificationEventType.PRICE_DROP)
        self.assertEqual(events_a[0].element["percent_change"], "20.00")
        logger.error.assert_called_once()
        self.assertIsInstance(TelegramObserver(), object)
