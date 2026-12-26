from __future__ import annotations

import asyncio
import time
import unittest
from typing import Any, cast
from unittest.mock import AsyncMock, Mock, patch

from aiohttp import ClientSession

from shared.articles.article import Article
from shared.articles.catalog import reset_provider_catalogs
from shared.scraping.fetchers import get_fetcher
from shared.scraping.motor import Motor
from shared.scraping.page_strategy import PageScrapeResult
from tests.helpers import empty_article_storage
from utils.db import SQLitePersistenceBackend, run_db_async, set_persistence_backend


class ScriptedMotor(Motor):
    PROVIDER_KEY = "scripted"

    def __init__(
        self,
        pages: list[Any],
        *,
        job_id: str = "Scripted Search",
        storage_path: str = "tests/scripted.json",
    ) -> None:
        self.pages = pages
        self.fetched_urls: list[str] = []
        super().__init__(
            job_id=job_id,
            url="https://example.test/page-1",
            storage_path=storage_path,
            debug=False,
        )
        self.PAGE_DELAY_RANGE = (0.0, 0.0)

    def scrape_page(self, body: dict) -> Any:
        result = self.pages.pop(0)
        if isinstance(result, Exception):
            raise result
        return result

    async def _fetch(
        self,
        session: ClientSession,
        url: str,
        retries: int = 3,
    ) -> str | None:
        self.fetched_urls.append(url)
        return "<html></html>"


def make_motor(pages: list[tuple[list[dict], str | None] | Exception]) -> ScriptedMotor:
    with empty_article_storage():
        return ScriptedMotor(pages)


class MotorScrapePageTests(unittest.IsolatedAsyncioTestCase):
    async def test_fetch_failure_marks_scrape_incomplete_and_stops_page(self) -> None:
        motor = make_motor([])
        motor._fetch = AsyncMock(return_value=None)  # type: ignore[method-assign]
        results: list[Article] = []

        next_url = await motor._scrape_page(
            session=cast(ClientSession, None),
            current_url=motor.url,
            results=results,
            caller=None,
            silent=True,
        )

        self.assertIsNone(next_url)
        self.assertTrue(motor._scrape_incomplete)
        self.assertEqual(motor.blocked_reason, "fetch_failed")
        self.assertEqual(results, [])

    async def test_parser_exception_marks_parse_error(self) -> None:
        motor = make_motor([RuntimeError("bad markup")])
        results: list[Article] = []

        next_url = await motor._scrape_page(
            session=cast(ClientSession, None),
            current_url=motor.url,
            results=results,
            caller=None,
            silent=True,
        )

        self.assertIsNone(next_url)
        self.assertTrue(motor._scrape_incomplete)
        self.assertEqual(motor.blocked_reason, "parse_error")

    async def test_empty_paginated_page_marks_incomplete_without_reconciling(self) -> None:
        motor = make_motor([([], "https://example.test/page-2")])
        motor.BLOCKED_BACKOFF_SECONDS = 25
        results: list[Article] = []

        next_url = await motor._scrape_page(
            session=cast(ClientSession, None),
            current_url=motor.url,
            results=results,
            caller=None,
            silent=True,
        )

        self.assertIsNone(next_url)
        self.assertTrue(motor._scrape_incomplete)
        self.assertEqual(motor.blocked_reason, "empty_paginated_page")

    async def test_new_item_callback_includes_job_id_and_initial_flag(self) -> None:
        motor = make_motor(
            [
                (
                    [
                        {
                            "identifier": "item",
                            "title": "Console",
                            "price": 100.0,
                            "url": "https://example.test/item",
                        }
                    ],
                    None,
                )
            ]
        )
        caller = AsyncMock()
        results: list[Article] = []

        await motor._scrape_page(
            session=cast(ClientSession, None),
            current_url=motor.url,
            results=results,
            caller=caller,
            silent=True,
        )

        caller.assert_awaited_once()
        call = caller.await_args
        assert call is not None
        kwargs = call.kwargs
        self.assertEqual(kwargs["broadcast_type"], "new_element")
        self.assertEqual(kwargs["element"]["job_id"], "Scripted Search")
        self.assertEqual(kwargs["element"]["provider"], "scripted")
        self.assertTrue(kwargs["element"]["is_initial_scrape"])

    async def test_updated_item_callback_uses_is_updated_payload_without_initial_flag(self) -> None:
        motor = make_motor(
            [
                (
                    [
                        {
                            "identifier": "item",
                            "title": "Console",
                            "price": 80.0,
                            "url": "https://example.test/item",
                        }
                    ],
                    None,
                )
            ]
        )
        motor.is_first_run = False
        motor.save(
            Article(
                "item",
                "Console",
                100.0,
                "https://example.test/item",
                datetime="2026-01-01",
            )
        )
        caller = AsyncMock()
        results: list[Article] = []

        await motor._scrape_page(
            session=cast(ClientSession, None),
            current_url=motor.url,
            results=results,
            caller=caller,
            silent=True,
        )

        call = caller.await_args
        assert call is not None
        kwargs = call.kwargs
        self.assertEqual(kwargs["broadcast_type"], "is_updated")
        self.assertEqual(kwargs["element"]["provider"], "scripted")
        self.assertEqual(kwargs["element"]["history"][0]["price"], 100.0)
        self.assertNotIn("is_initial_scrape", kwargs["element"])


class MotorScrapeIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def test_completed_scrape_reconciles_missing_active_item_to_on_hold(self) -> None:
        motor = make_motor([([], None)])
        motor.active.add(Article("missing", "Missing", 10.0))
        motor.flush_cycle = AsyncMock()  # type: ignore[method-assign]

        await motor.scrape(silent=True)

        self.assertEqual(len(motor.active), 0)
        self.assertEqual([article.identifier for article in motor.on_hold], ["missing"])
        motor.flush_cycle.assert_awaited_once()

    async def test_incomplete_scrape_skips_missing_item_reconciliation(self) -> None:
        motor = make_motor([])
        motor.active.add(Article("existing", "Existing", 10.0))
        motor._fetch = AsyncMock(return_value=None)  # type: ignore[method-assign]
        motor.flush_cycle = AsyncMock()  # type: ignore[method-assign]

        await motor.scrape(silent=True)

        self.assertEqual([article.identifier for article in motor.active], ["existing"])
        self.assertEqual(len(motor.on_hold), 0)
        motor.flush_cycle.assert_awaited_once()

    async def test_blocked_until_skips_scrape_without_saving(self) -> None:
        motor = make_motor([([], None)])
        motor.flush_cycle = AsyncMock()  # type: ignore[method-assign]
        motor.mark_blocked("rate_limited", cooldown=60)

        await motor.scrape(silent=True)

        self.assertEqual(motor.fetched_urls, [])
        motor.flush_cycle.assert_not_awaited()

    async def test_fresh_session_per_page_fetches_each_page_with_new_session(self) -> None:
        motor = make_motor(
            [
                (
                    [{"identifier": "one", "title": "One", "price": 1.0}],
                    "https://example.test/page-2",
                ),
                ([{"identifier": "two", "title": "Two", "price": 2.0}], None),
            ]
        )
        motor.FRESH_SESSION_PER_PAGE = True
        motor.flush_cycle = AsyncMock()  # type: ignore[method-assign]

        with patch("shared.scraping.motor.asyncio.sleep", new=AsyncMock()):
            await motor.scrape(silent=True)

        self.assertEqual(
            motor.fetched_urls, ["https://example.test/page-1", "https://example.test/page-2"]
        )
        self.assertEqual([article.identifier for article in motor.active], ["two", "one"])

    async def test_first_run_logs_single_notification_skip_notice(self) -> None:
        motor = make_motor(
            [
                (
                    [
                        {"identifier": "one", "title": "One", "price": 1.0},
                        {"identifier": "two", "title": "Two", "price": 2.0},
                    ],
                    None,
                )
            ]
        )
        caller = AsyncMock()
        motor.flush_cycle = AsyncMock()  # type: ignore[method-assign]

        with patch("shared.scraping.motor.logger") as logger:
            await motor.scrape(caller=caller, silent=False)

        skip_logs = [
            call
            for call in logger.info.call_args_list
            if "first run: Telegram notifications will be skipped" in call.args[0]
        ]
        self.assertEqual(len(skip_logs), 1)
        self.assertEqual(caller.await_count, 2)


class MotorUtilityTests(unittest.IsolatedAsyncioTestCase):
    async def test_mark_blocked_sets_deadline(self) -> None:
        motor = make_motor([])

        motor.mark_blocked("blocked", cooldown=10)

        self.assertEqual(motor.blocked_reason, "blocked")
        self.assertAlmostEqual(motor.blocked_until, time.time() + 10, delta=5)

    async def test_retry_after_delay_caps_and_defaults_values(self) -> None:
        motor = make_motor([])
        motor.RATE_LIMIT_SLEEP_CAP = 30

        self.assertEqual(motor._retry_after_delay(None), 60.0)
        self.assertEqual(motor._retry_after_delay("bad"), 60.0)
        self.assertEqual(motor._retry_after_delay("-1"), 0.0)
        self.assertEqual(motor._retry_after_delay("120"), 30.0)


class PageScrapeStrategyTests(unittest.IsolatedAsyncioTestCase):
    async def test_browser_fetch_strategy_does_not_open_aiohttp_client_session(self) -> None:
        motor = make_motor([([{"identifier": "one", "title": "One", "price": 10.0}], None)])
        motor.FETCH_STRATEGY = "browser"
        motor.flush_cycle = AsyncMock()  # type: ignore[method-assign]

        with patch(
            "shared.scraping.motor.ClientSession",
            side_effect=AssertionError("ClientSession should not be created for browser strategy"),
        ):
            await motor.scrape(silent=True)

        self.assertEqual([article.identifier for article in motor.active], ["one"])


def item(identifier: str) -> dict[str, Any]:
    return {"identifier": identifier, "title": identifier, "price": 1.0}


def captcha_page() -> PageScrapeResult:
    return PageScrapeResult(items=[], next_url=None, blocked_reason="captcha", incomplete=True)


class SharedBackendTestCase(unittest.IsolatedAsyncioTestCase):
    """Sibling motors of one store sharing a single in-memory database."""

    def setUp(self) -> None:
        reset_provider_catalogs()
        self.backend = SQLitePersistenceBackend(":memory:")
        self.backend.ensure_schema()
        set_persistence_backend(self.backend)

    def tearDown(self) -> None:
        set_persistence_backend(None)
        reset_provider_catalogs()
        self.backend.close()

    def make(self, name: str, pages: list[Any], *, scope: str = "store") -> ScriptedMotor:
        motor = ScriptedMotor(pages, job_id=name, storage_path=f"tests/{name}.json")
        motor.BLOCKED_BACKOFF_SECONDS = 1800
        motor.BLOCK_COOLDOWN_SCOPE = scope
        return motor

    def row(self, search_id: int = 0) -> Any:
        return self.backend.get_block_cooldown("scripted", search_id)

    def seed(self, *, age: float = 0.0, search_id: int = 0) -> Any:
        """Record a 1800s block that happened ``age`` seconds ago."""
        return self.backend.record_block(
            provider="scripted",
            search_id=search_id,
            reason="captcha",
            base_seconds=1800,
            max_seconds=21600,
            now=time.time() - age,
        )

    def runs(self) -> list[tuple[str, str | None]]:
        rows = self.backend._conn.execute(
            "SELECT status, error_reason FROM scrape_runs ORDER BY id"
        ).fetchall()
        return [(row["status"], row["error_reason"]) for row in rows]


class MotorBlockCooldownTests(SharedBackendTestCase):
    async def test_store_scope_block_stops_siblings_before_they_fetch(self) -> None:
        blocked = self.make("first", [captcha_page()])
        sibling = self.make("second", [([item("a")], None)])

        await blocked.scrape(silent=True)
        runs_after_block = self.runs()
        await sibling.scrape(silent=True)

        self.assertEqual(self.row().reason, "captcha")
        self.assertEqual(self.row().consecutive_blocks, 1)
        self.assertIsNone(self.row(blocked.search_id))
        self.assertEqual(sibling.fetched_urls, [])
        self.assertEqual(sibling.blocked_reason, "captcha")
        self.assertEqual(self.runs(), runs_after_block)

    async def test_job_scope_block_leaves_siblings_fetching(self) -> None:
        blocked = self.make("first", [captcha_page()], scope="job")
        sibling = self.make("second", [([item("a")], None)], scope="job")

        await blocked.scrape(silent=True)
        await sibling.scrape(silent=True)

        self.assertEqual(self.row(blocked.search_id).reason, "captcha")
        self.assertIsNone(self.row())
        self.assertEqual(len(sibling.fetched_urls), 1)

    async def test_store_sibling_mid_pagination_stops_after_the_page_delay(self) -> None:
        motor = self.make("first", [([item("a")], "https://example.test/page-2")])
        motor.active.add(Article("unseen", "Unseen", 1.0))

        async def sibling_blocks() -> None:
            self.seed()

        motor._sleep_before_next_page = sibling_blocks  # type: ignore[method-assign]

        await motor.scrape(silent=True)

        self.assertEqual(len(motor.fetched_urls), 1)
        self.assertEqual(self.runs(), [("incomplete", "store_cooldown")])
        self.assertIn("unseen", [article.identifier for article in motor.active])
        self.assertEqual(len(motor.on_hold), 0)
        self.assertEqual((self.row().reason, self.row().consecutive_blocks), ("captcha", 1))

    async def test_job_scope_does_not_recheck_between_pages(self) -> None:
        motor = self.make(
            "first",
            [([item("a")], "https://example.test/page-2"), ([item("b")], None)],
            scope="job",
        )

        async def block_appears() -> None:
            self.seed(search_id=motor.search_id)

        motor._sleep_before_next_page = block_appears  # type: ignore[method-assign]

        await motor.scrape(silent=True)

        self.assertEqual(len(motor.fetched_urls), 2)

    async def test_cooldown_survives_a_restart_until_it_expires(self) -> None:
        await self.make("first", [captcha_page()]).scrape(silent=True)
        reset_provider_catalogs()
        restarted = self.make("first", [([item("a")], None)])

        await restarted.scrape(silent=True)
        self.assertEqual(restarted.fetched_urls, [])

        self.backend._conn.execute("UPDATE block_cooldowns SET blocked_until_epoch = 1")
        await restarted.scrape(silent=True)
        self.assertEqual(len(restarted.fetched_urls), 1)

    async def test_ok_run_after_expiry_clears_the_cooldown(self) -> None:
        self.seed(age=4000)

        await self.make("first", [([item("a")], None)]).scrape(silent=True)

        self.assertIsNone(self.row())

    async def test_ok_run_that_started_before_a_block_keeps_it(self) -> None:
        self.seed(age=4000)
        motor = self.make("first", [([item("a")], None)])

        async def fetch_while_sibling_blocks(session, url, retries=3):
            self.seed()
            return "<html></html>"

        motor._fetch = fetch_while_sibling_blocks  # type: ignore[method-assign]

        await motor.scrape(silent=True)

        self.assertEqual(self.row().consecutive_blocks, 2)

    async def test_incomplete_run_keeps_the_cooldown(self) -> None:
        expired = self.seed(age=4000)
        motor = self.make("first", [])
        motor._fetch = AsyncMock(return_value=None)  # type: ignore[method-assign]

        await motor.scrape(silent=True)

        self.assertEqual(self.row(), expired)

    async def test_transient_and_zero_cooldown_blocks_write_no_row(self) -> None:
        for name, reason, cooldown, persist in (
            ("timeout", "browser_timeout", 1800, False),
            ("zero", "captcha", 0, True),
        ):
            with self.subTest(name):
                motor = self.make(name, [])

                async def fail(session, url, retries=3):
                    motor.mark_blocked(reason, cooldown, persist=persist)
                    return None

                motor._fetch = fail  # type: ignore[method-assign]

                await motor.scrape(silent=True)

                self.assertIsNone(self.row())
                self.assertEqual(motor.blocked_reason, reason)
                self.assertEqual(motor.blocked_until > 0, cooldown > 0)

    async def test_empty_paginated_page_writes_no_row(self) -> None:
        motor = self.make("first", [([], "https://example.test/page-2")])

        await motor.scrape(silent=True)

        self.assertEqual(motor.blocked_reason, "empty_paginated_page")
        self.assertIsNone(self.row())

    async def test_database_errors_are_logged_and_the_memory_cooldown_remains(self) -> None:
        for method in ("get_block_cooldown", "record_block"):
            with self.subTest(method):
                motor = self.make(method, [captcha_page()])
                with (
                    patch.object(self.backend, method, side_effect=RuntimeError("db down")),
                    patch("shared.scraping.motor.logger") as logger,
                ):
                    await motor.scrape(silent=True)
                    await motor.scrape(silent=True)

                self.assertTrue(logger.warning.called)
                logger.error.assert_not_called()
                self.assertEqual(len(motor.fetched_urls), 1)
                self.backend._conn.execute("DELETE FROM block_cooldowns")

    async def test_failed_clear_is_logged_and_does_not_raise(self) -> None:
        self.seed(age=4000)
        motor = self.make("first", [([item("a")], None)])

        with (
            patch.object(self.backend, "clear_block_cooldown", side_effect=RuntimeError("down")),
            patch("shared.scraping.motor.logger") as logger,
        ):
            await motor.scrape(silent=True)

        logger.warning.assert_called_once()
        self.assertEqual(self.runs(), [("ok", None)])

    async def test_cooldown_database_calls_leave_the_event_loop(self) -> None:
        self.seed(age=4000, search_id=0)
        offloaded: list[str] = []

        async def spy(fn: Any, *args: Any, **kwargs: Any) -> Any:
            offloaded.append(fn.__name__)
            return await run_db_async(fn, *args, **kwargs)

        with patch("shared.scraping.motor.run_db_async", new=spy):
            await self.make("first", [([item("a")], None)]).scrape(silent=True)
            await self.make("second", [captcha_page()]).scrape(silent=True)

        self.assertEqual(
            set(offloaded), {"get_block_cooldown", "record_block", "clear_block_cooldown"}
        )


class MotorRepeatedPageTests(SharedBackendTestCase):
    PAGE_2 = "https://example.test/page-2"

    def guarded(self, pages: list[Any], *, stop: bool = True) -> ScriptedMotor:
        motor = self.make("first", pages)
        motor.STOP_ON_REPEATED_PAGE = stop
        motor.active.add(Article("unseen", "Unseen", 1.0))
        return motor

    async def test_repeated_page_stops_without_reconciling_or_blocking(self) -> None:
        for name, next_url in (("with next", "https://example.test/page-3"), ("last", None)):
            with self.subTest(name):
                self.tearDown()
                self.setUp()
                motor = self.guarded(
                    [
                        ([item("a"), item("b")], self.PAGE_2),
                        ([item("b"), item("a")], next_url),
                    ]
                )
                caller = AsyncMock()

                await motor.scrape(caller=caller, silent=True)

                self.assertEqual(len(motor.fetched_urls), 2)
                self.assertEqual(caller.await_count, 2)
                self.assertEqual(self.runs(), [("incomplete", "repeated_page")])
                scraped = self.backend._conn.execute("SELECT scraped_count FROM scrape_runs")
                self.assertEqual(scraped.fetchone()[0], 2)
                self.assertIn("unseen", [article.identifier for article in motor.active])
                self.assertEqual(len(motor.on_hold), 0)
                self.assertEqual(motor.blocked_until, 0.0)
                self.assertIsNone(self.row())

    async def test_page_with_one_new_identifier_continues(self) -> None:
        motor = self.guarded(
            [
                ([item("a")], self.PAGE_2),
                ([item("a"), Article("b", "B", 1.0)], "https://example.test/page-3"),
                ([item("c")], None),
            ]
        )

        await motor.scrape(silent=True)

        self.assertEqual(len(motor.fetched_urls), 3)
        self.assertEqual(self.runs(), [("ok", None)])

    async def test_identifiers_are_forgotten_between_cycles(self) -> None:
        motor = self.guarded([([item("a")], None), ([item("a")], None)])

        await motor.scrape(silent=True)
        await motor.scrape(silent=True)

        self.assertEqual(self.runs(), [("ok", None), ("ok", None)])

    async def test_guard_off_keeps_following_repeated_pages(self) -> None:
        motor = self.guarded(
            [([item("a")], self.PAGE_2), ([item("a")], None)],
            stop=False,
        )

        await motor.scrape(silent=True)

        self.assertEqual(len(motor.fetched_urls), 2)
        self.assertEqual(self.runs(), [("ok", None)])
        self.assertEqual([article.identifier for article in motor.on_hold], ["unseen"])

    async def test_repeated_page_run_clears_an_expired_cooldown(self) -> None:
        self.seed(age=4000)
        motor = self.guarded([([item("a")], self.PAGE_2), ([item("a")], None)])

        await motor.scrape(silent=True)

        self.assertEqual(self.runs(), [("incomplete", "repeated_page")])
        self.assertIsNone(self.row())


class BrowserScriptedMotor(ScriptedMotor):
    """Scripted pages, but fetched through the registered browser fetcher."""

    _fetch = Motor._fetch


class MotorCooldownOrderingTests(SharedBackendTestCase):
    """Event ordering between sibling runs, cancellation and escalation resets."""

    PAGE_2 = "https://example.test/page-2"

    @staticmethod
    def gated_fetch(motor: ScriptedMotor, arrived: asyncio.Event, release: asyncio.Event) -> None:
        async def fetch(session, url, retries=3):
            motor.fetched_urls.append(url)
            arrived.set()
            await release.wait()
            return "<html></html>"

        motor._fetch = fetch  # type: ignore[method-assign]

    async def test_block_on_a_later_page_keeps_earlier_items_and_records_one_episode(
        self,
    ) -> None:
        motor = self.make("first", [([item("a")], self.PAGE_2), captcha_page()])
        motor.active.add(Article("unseen", "Unseen", 1.0))
        sibling = self.make("second", [([item("z")], None)])

        await motor.scrape(silent=True)
        await sibling.scrape(silent=True)

        self.assertEqual(self.runs(), [("blocked", "captcha")])
        self.assertEqual({article.identifier for article in motor.active}, {"a", "unseen"})
        self.assertEqual(self.row().consecutive_blocks, 1)
        self.assertEqual(sibling.fetched_urls, [])

    async def test_two_in_flight_motors_blocked_together_record_one_episode(self) -> None:
        motors = [self.make(name, [captcha_page()]) for name in ("first", "second")]
        release = asyncio.Event()
        arrived = [asyncio.Event() for _ in motors]
        for motor, event in zip(motors, arrived):
            self.gated_fetch(motor, event, release)
        tasks = [asyncio.create_task(motor.scrape(silent=True)) for motor in motors]
        await asyncio.gather(*(event.wait() for event in arrived))
        before = time.time()
        release.set()
        await asyncio.gather(*tasks)

        self.assertEqual(self.row().consecutive_blocks, 1)
        self.assertLess(self.row().blocked_until_epoch, before + 1800 + 5)

    async def test_clean_sibling_finishing_after_a_block_keeps_the_new_episode(self) -> None:
        self.seed(age=4000)
        clean = self.make("clean", [([item("a")], None)])
        blocked = self.make("blocked", [captcha_page()])
        arrived, release = asyncio.Event(), asyncio.Event()
        self.gated_fetch(clean, arrived, release)

        task = asyncio.create_task(clean.scrape(silent=True))
        await arrived.wait()
        await blocked.scrape(silent=True)
        release.set()
        await task

        self.assertEqual(self.row().consecutive_blocks, 2)
        self.assertGreater(self.row().blocked_until_epoch, time.time() + 3500)

    async def test_cancelled_run_keeps_the_escalation(self) -> None:
        expired = self.seed(age=4000)
        motor = self.make("first", [([item("a")], self.PAGE_2)])
        motor._sleep_before_next_page = AsyncMock(  # type: ignore[method-assign]
            side_effect=asyncio.CancelledError
        )

        with self.assertRaises(asyncio.CancelledError):
            await motor.scrape(silent=True)

        self.assertEqual(self.row(), expired)

    async def test_incomplete_runs_do_not_reset_the_escalation(self) -> None:
        cases: dict[str, Any] = {
            "missing results": PageScrapeResult(
                items=[], next_url=None, incomplete_reason="results_missing", incomplete=True
            ),
            "parse error": ValueError("bad page"),
            "empty paginated page": ([], self.PAGE_2),
        }
        for name, page in cases.items():
            with self.subTest(name):
                self.tearDown()
                self.setUp()
                expired = self.seed(age=4000)

                await self.make("first", [page]).scrape(silent=True)

                self.assertEqual(self.row(), expired)

    async def test_run_stopped_by_store_cooldown_keeps_the_sibling_row(self) -> None:
        self.seed(age=4000)
        motor = self.make("first", [([item("a")], self.PAGE_2)])

        async def sibling_blocks() -> None:
            self.seed()

        motor._sleep_before_next_page = sibling_blocks  # type: ignore[method-assign]

        await motor.scrape(silent=True)

        self.assertEqual(self.runs(), [("incomplete", "store_cooldown")])
        self.assertEqual(self.row().consecutive_blocks, 2)

    async def test_restart_after_expiry_escalates_from_the_stored_count(self) -> None:
        self.seed(age=4000)
        reset_provider_catalogs()
        before = time.time()

        await self.make("first", [captcha_page()]).scrape(silent=True)

        self.assertEqual(self.row().consecutive_blocks, 2)
        self.assertGreaterEqual(self.row().blocked_until_epoch, before + 3600)

    async def test_failed_recheck_between_pages_continues_the_run(self) -> None:
        motor = self.make("first", [([item("a")], self.PAGE_2), ([item("b")], None)])
        real = self.backend.get_block_cooldown

        with (
            patch.object(
                self.backend,
                "get_block_cooldown",
                side_effect=[real("scripted", 0), RuntimeError("db down")],
            ),
            patch("shared.scraping.motor.logger") as logger,
        ):
            await motor.scrape(silent=True)

        logger.warning.assert_called_once()
        self.assertEqual(self.runs(), [("ok", None)])


class MotorBrowserRefusalIntegrationTests(SharedBackendTestCase):
    """Browser fetcher, motor and database together, with a fake Playwright page."""

    async def scrape_with_page(self, page: Any) -> ScriptedMotor:
        motor = BrowserScriptedMotor([], job_id="browser", storage_path="tests/browser.json")
        motor.FETCH_STRATEGY = "browser"
        motor.BLOCKED_BACKOFF_SECONDS = 1800
        context = AsyncMock()
        context.new_page.return_value = page
        with patch.object(
            get_fetcher("browser"), "_get_context", new=AsyncMock(return_value=context)
        ):
            await motor.scrape(silent=True)
        return motor

    async def test_one_429_response_persists_a_cooldown(self) -> None:
        page = AsyncMock()
        page.goto.return_value = Mock(status=429, headers={"retry-after": "Wed, 21 Oct 2026"})

        await self.scrape_with_page(page)

        self.assertEqual(self.row().reason, "http_429_rate_limited")
        self.assertEqual(self.runs(), [("blocked", "http_429_rate_limited")])

    async def test_navigation_errors_stay_in_memory_only(self) -> None:
        for error, reason in (
            (RuntimeError("net::ERR_CONNECTION_RESET"), "browser_navigation_error"),
            (TimeoutError("slow"), "browser_timeout"),
        ):
            with self.subTest(reason):
                page = AsyncMock()
                page.goto.side_effect = error

                motor = await self.scrape_with_page(page)

                self.assertEqual(motor.blocked_reason, reason)
                self.assertGreater(motor.blocked_until, 0)
                self.assertIsNone(self.row())


class MotorRepeatedPageEdgeTests(SharedBackendTestCase):
    PAGE_2 = "https://example.test/page-2"

    def guarded(self, pages: list[Any]) -> ScriptedMotor:
        motor = self.make("first", pages)
        motor.STOP_ON_REPEATED_PAGE = True
        return motor

    @staticmethod
    def broadcast_ids(caller: AsyncMock) -> list[str]:
        return [call.kwargs["element"]["identifier"] for call in caller.await_args_list]

    async def test_duplicates_inside_page_one_are_broadcast_once(self) -> None:
        motor = self.guarded(
            [([item("a"), item("a"), item("b")], self.PAGE_2), ([item("b"), item("a")], None)]
        )
        caller = AsyncMock()

        await motor.scrape(caller=caller, silent=True)

        self.assertEqual(self.broadcast_ids(caller), ["a", "b"])
        self.assertEqual(self.runs(), [("incomplete", "repeated_page")])

    async def test_partial_overlap_broadcasts_each_item_once_and_completes(self) -> None:
        motor = self.guarded(
            [([item("a"), item("b")], self.PAGE_2), ([item("b"), item("c")], None)]
        )
        caller = AsyncMock()

        await motor.scrape(caller=caller, silent=True)

        self.assertEqual(self.broadcast_ids(caller), ["a", "b", "c"])
        self.assertEqual(self.runs(), [("ok", None)])

    async def test_repeat_is_detected_when_items_cannot_be_saved(self) -> None:
        broken = {"identifier": "broken"}
        motor = self.guarded([([broken], self.PAGE_2), ([broken], "https://example.test/page-3")])

        await motor.scrape(silent=True)

        self.assertEqual(len(motor.fetched_urls), 2)
        self.assertEqual(self.runs(), [("incomplete", "repeated_page")])

    async def test_first_run_blocked_outright_stays_silent_on_first_success(self) -> None:
        motor = self.make("first", [captcha_page(), ([item("a")], None)])
        caller = AsyncMock()

        await motor.scrape(caller=caller, silent=True)
        self.assertTrue(motor.is_first_run)
        self.backend._conn.execute("UPDATE block_cooldowns SET blocked_until_epoch = 1")
        motor.blocked_until = 0.0
        await motor.scrape(caller=caller, silent=True)

        self.assertTrue(caller.await_args_list[0].kwargs["element"]["is_initial_scrape"])


class MotorStorePauseTests(SharedBackendTestCase):
    """Job-scope cooldowns plus the store pause held in the ``search_id`` 0 row."""

    PAGE_2 = "https://example.test/page-2"

    def job(self, name: str, pages: list[Any], *, threshold: int = 2) -> ScriptedMotor:
        motor = self.make(name, pages, scope="job")
        motor.STORE_PAUSE_AFTER_BLOCKED_JOBS = threshold
        return motor

    def expire(self, motor: ScriptedMotor | None = None) -> None:
        """Expire every row, and ``motor``'s in-memory wait."""
        self.backend._conn.execute("UPDATE block_cooldowns SET blocked_until_epoch = 1")
        if motor is not None:
            motor.blocked_until = 0.0

    async def test_two_newly_blocked_jobs_pause_the_store(self) -> None:
        first = self.job("first", [captcha_page()])
        second = self.job("second", [captcha_page()])
        third = self.job("third", [([item("a")], None)])

        await first.scrape(silent=True)
        self.assertIsNone(self.row())
        await second.scrape(silent=True)
        await third.scrape(silent=True)

        store = self.row()
        self.assertEqual((store.reason, store.consecutive_blocks), ("captcha", 1))
        self.assertEqual(third.fetched_urls, [])
        self.assertTrue(third.skipped)
        self.assertEqual(third.resume_at, store.blocked_until_epoch)
        self.assertIn(store, second.active_cooldowns)

    async def test_resume_at_is_the_row_expiry_after_a_block_and_a_skip(self) -> None:
        motor = self.job("first", [captcha_page()])

        await motor.scrape(silent=True)
        expiry = self.row(motor.search_id).blocked_until_epoch
        self.assertEqual(motor.resume_at, expiry)
        self.assertFalse(motor.skipped)
        attempted_at = motor.last_attempt_at
        self.assertTrue(attempted_at)

        for blocked_until in (motor.blocked_until, 0.0):
            with self.subTest(blocked_until=blocked_until):
                motor.blocked_until = blocked_until
                await motor.scrape(silent=True)

                self.assertTrue(motor.skipped)
                self.assertEqual(motor.resume_at, expiry)
                self.assertEqual(motor.last_attempt_at, attempted_at)
                self.assertEqual(motor.blocked_reason, "captcha")

    async def test_refusal_in_flight_during_a_pause_does_not_count_towards_the_next(self) -> None:
        first = self.job("first", [captcha_page()])
        second = self.job("second", [captcha_page()])
        late = self.job("late", [captcha_page()])

        async def fetch_while_the_store_is_paused(session, url, retries=3):
            await first.scrape(silent=True)
            await second.scrape(silent=True)
            return "<html></html>"

        late._fetch = fetch_while_the_store_is_paused  # type: ignore[method-assign]
        await late.scrape(silent=True)

        store = self.row()
        self.assertEqual(store.consecutive_blocks, 1)
        self.assertEqual(late.catalog.blocked_streak, set())
        self.assertIn(store, late.active_cooldowns)
        self.expire()
        await self.job("other", [captcha_page()]).scrape(silent=True)
        self.assertEqual(self.row().consecutive_blocks, 1)

    async def test_one_job_blocked_repeatedly_does_not_pause_the_store(self) -> None:
        motor = self.job("first", [captcha_page(), captcha_page()])

        await motor.scrape(silent=True)
        self.expire(motor)
        await motor.scrape(silent=True)

        self.assertEqual(self.row(motor.search_id).consecutive_blocks, 2)
        self.assertIsNone(self.row())

    async def test_a_served_job_between_two_blocks_prevents_the_pause(self) -> None:
        await self.job("first", [captcha_page()]).scrape(silent=True)
        await self.job("ok", [([item("a")], None)]).scrape(silent=True)
        await self.job("second", [captcha_page()]).scrape(silent=True)

        self.assertIsNone(self.row())

    async def test_timeouts_do_not_pause_the_store(self) -> None:
        for name in ("first", "second"):
            motor = self.job(name, [])

            async def timeout(session, url, retries=3, motor=motor):
                motor.mark_blocked("browser_timeout", 1800)
                return None

            motor._fetch = timeout  # type: ignore[method-assign]
            await motor.scrape(silent=True)
            self.assertEqual(motor.resume_at, motor.blocked_until)
            self.assertGreater(motor.resume_at, time.time() + 1700)

        self.assertIsNone(self.row())

    async def test_threshold_zero_never_pauses_the_store(self) -> None:
        for name in ("first", "second", "third"):
            await self.job(name, [captcha_page()], threshold=0).scrape(silent=True)

        self.assertIsNone(self.row())

    async def test_known_bad_jobs_without_a_store_row_do_not_pause_the_store(self) -> None:
        motors = [self.job(name, [captcha_page()]) for name in ("first", "second")]
        for motor in motors:
            self.seed(age=4000, search_id=motor.search_id)

        for motor in motors:
            await motor.scrape(silent=True)

        self.assertEqual([self.row(motor.search_id).consecutive_blocks for motor in motors], [2, 2])
        self.assertIsNone(self.row())

    async def test_nothing_served_since_the_pause_starts_a_longer_second_episode(self) -> None:
        motors = [self.job(name, [captcha_page(), captcha_page()]) for name in ("first", "second")]
        for motor in motors:
            await motor.scrape(silent=True)
        self.expire()
        before = time.time()

        for motor in motors:
            motor.blocked_until = 0.0
            await motor.scrape(silent=True)

        store = self.row()
        self.assertEqual(store.consecutive_blocks, 2)
        self.assertGreaterEqual(store.blocked_until_epoch, before + 3600)

    async def test_store_row_stops_a_job_scope_motor_before_it_starts(self) -> None:
        self.seed()
        motor = self.job("first", [([item("a")], None)])

        await motor.scrape(silent=True)

        self.assertEqual(motor.fetched_urls, [])
        self.assertEqual(self.runs(), [])
        self.assertEqual(motor.blocked_reason, "captcha")

    async def test_store_row_stops_a_job_scope_motor_between_pages(self) -> None:
        motor = self.job("first", [([item("a")], self.PAGE_2)])
        motor.active.add(Article("unseen", "Unseen", 1.0))

        async def store_pauses() -> None:
            self.seed()

        motor._sleep_before_next_page = store_pauses  # type: ignore[method-assign]

        await motor.scrape(silent=True)

        self.assertEqual(len(motor.fetched_urls), 1)
        self.assertEqual(self.runs(), [("incomplete", "store_cooldown")])
        self.assertEqual(len(motor.on_hold), 0)
        self.assertEqual(motor.resume_at, self.row().blocked_until_epoch)

    async def test_served_run_clears_the_expired_job_and_store_rows(self) -> None:
        for name, pages, outcome in (
            ("complete", [([item("a")], None)], ("ok", None)),
            (
                "repeated page",
                [([item("a")], self.PAGE_2), ([item("a")], None)],
                ("incomplete", "repeated_page"),
            ),
        ):
            with self.subTest(name):
                motor = self.job(name, pages)
                motor.STOP_ON_REPEATED_PAGE = True
                self.seed(age=4000)
                self.seed(age=4000, search_id=motor.search_id)

                await motor.scrape(silent=True)

                self.assertEqual(self.runs()[-1], outcome)
                self.assertIsNone(self.row())
                self.assertIsNone(self.row(motor.search_id))

    async def test_run_that_started_before_new_blocks_keeps_both_rows(self) -> None:
        motor = self.job("first", [([item("a")], None)])
        self.seed(age=4000)
        self.seed(age=4000, search_id=motor.search_id)

        async def fetch_while_blocked(session, url, retries=3):
            self.seed()
            self.seed(search_id=motor.search_id)
            return "<html></html>"

        motor._fetch = fetch_while_blocked  # type: ignore[method-assign]

        await motor.scrape(silent=True)

        self.assertEqual(self.row().consecutive_blocks, 2)
        self.assertEqual(self.row(motor.search_id).consecutive_blocks, 2)
