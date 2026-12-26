"""Scheduler order, cooldown-aware rescheduling and pause logging."""

from __future__ import annotations

import asyncio
from contextlib import contextmanager
from time import localtime, strftime, time
from typing import Any, Iterator, cast
import unittest
from unittest.mock import MagicMock, patch

from scraper.runtime import orchestrator as orchestrator_module
from scraper.runtime.config import RuntimeConfig
from scraper.runtime.notifications import NotificationDispatcher
from scraper.runtime.orchestrator import Scrapper
from shared.articles.catalog import reset_provider_catalogs
from shared.scraping.motor import Motor
from shared.settings.resolver import SettingsResolver
from tests.test_motor_flow import ScriptedMotor, SharedBackendTestCase, captcha_page, item

INTERVAL = 400.0


class Clock:
    """A settable epoch shared by the scheduler and the motors."""

    def __init__(self) -> None:
        self.now = time()

    def time(self) -> float:
        return self.now


class ScheduledMotor(ScriptedMotor):
    """Serves one item, or a challenge while ``refused``, and notes start order."""

    refused = False
    timeout = False
    started: list[str] = []

    def scrape_page(self, body: dict) -> Any:
        return captcha_page() if self.refused else ([item(self.job_id)], None)

    async def _fetch(self, session: Any, url: str, retries: int = 3) -> str | None:
        self.fetched_urls.append(url)
        self.started.append(self.job_id)
        if self.timeout:
            self.mark_blocked("browser_timeout", 1800)
            return None
        return "<html></html>"


class OtherStoreMotor(ScheduledMotor):
    PROVIDER_KEY = "other"


class SchedulerTestCase(SharedBackendTestCase):
    def setUp(self) -> None:
        super().setUp()
        ScheduledMotor.started = []

    def job(
        self,
        name: str,
        *,
        scope: str = "job",
        refused: bool = False,
        threshold: int = 0,
        cls: type[ScheduledMotor] = ScheduledMotor,
    ) -> ScheduledMotor:
        motor = cls([], job_id=name, storage_path=f"tests/{name}.json")
        motor.BLOCKED_BACKOFF_SECONDS = 3600
        motor.BLOCK_COOLDOWN_SCOPE = scope
        motor.STORE_PAUSE_AFTER_BLOCKED_JOBS = threshold
        motor.CONCURRENCY_LIMIT = 1
        motor.refused = refused
        return motor

    @staticmethod
    def scrapper(motors: list[ScheduledMotor], *, interval: float = INTERVAL) -> Scrapper:
        resolver = MagicMock(spec=SettingsResolver)
        resolver.get_schedule_interval.return_value = interval
        resolver.get_check_times.return_value = None
        return Scrapper(
            notifier=NotificationDispatcher(orchestrator_module.logger),
            motors=cast(list[Motor], motors),
            runtime_config=RuntimeConfig(backoff_initial=1, backoff_max=1),
            settings_resolver=resolver,
        )

    @staticmethod
    @contextmanager
    def clocked() -> Iterator[Clock]:
        clock = Clock()
        with (
            patch.object(orchestrator_module, "time", clock.time),
            patch("shared.scraping.motor.time", clock),
        ):
            yield clock

    @staticmethod
    async def run_cycle(scrapper: Scrapper, motors: list[Any], provider: str = "scripted") -> None:
        await scrapper._run_due_motors(provider, cast(list[Motor], motors))

    async def tick(self, scrapper: Scrapper, clock: Clock) -> None:
        for provider, motors in scrapper._motors_by_provider.items():
            due = [m for m in motors if scrapper._next_run_at.get(id(m), 0.0) <= clock.now]
            if due:
                await self.run_cycle(scrapper, due, provider)

    def expire(self, *motors: ScheduledMotor) -> None:
        self.backend._conn.execute("UPDATE block_cooldowns SET blocked_until_epoch = 1")
        for motor in motors:
            motor.blocked_until = 0.0

    @staticmethod
    def next_run(scrapper: Scrapper, motor: ScheduledMotor) -> float:
        return scrapper._next_run_at[id(motor)]


class RunOrderTests(SchedulerTestCase):
    async def test_due_jobs_start_least_recently_attempted_first(self) -> None:
        motors = [self.job(name) for name in ("late", "new-1", "early", "new-2")]
        motors[0].last_attempt_at = "2026-01-02 00:00:00"
        motors[2].last_attempt_at = "2026-01-01 00:00:00"

        await self.run_cycle(self.scrapper(motors), motors)

        self.assertEqual(ScheduledMotor.started, ["new-1", "new-2", "early", "late"])

    async def test_only_runs_that_were_not_skipped_update_the_last_attempt(self) -> None:
        skipped = self.job("skipped")
        skipped.last_attempt_at = "2026-01-01 00:00:00"
        self.seed(search_id=skipped.search_id)
        blocked = self.job("blocked", refused=True)
        failed = self.job("failed")
        failed.timeout = True
        crashed = self.job("crashed")

        async def crash(session: Any, url: str, retries: int = 3) -> str:
            raise RuntimeError("boom")

        crashed._fetch = crash  # type: ignore[method-assign]
        motors = [skipped, blocked, failed, crashed]

        with patch("shared.scraping.motor.logger"):
            await self.run_cycle(self.scrapper(motors), motors)

        self.assertEqual(skipped.last_attempt_at, "2026-01-01 00:00:00")
        for motor in (blocked, failed, crashed):
            with self.subTest(motor.job_id):
                self.assertTrue(motor.last_attempt_at)

    async def test_jobs_behind_a_store_block_go_first_next_cycle(self) -> None:
        names = [str(number) for number in range(1, 13)]
        motors = [self.job(name, scope="store", refused=name == "6") for name in names]
        scrapper = self.scrapper(motors)
        await self.run_cycle(scrapper, motors)
        self.assertEqual(ScheduledMotor.started, names[:6])

        ScheduledMotor.started.clear()
        motors[5].refused = False
        self.expire(*motors)
        await self.run_cycle(scrapper, motors)

        self.assertEqual(ScheduledMotor.started, names[6:] + names[:6])


class RestartOrderTests(SchedulerTestCase):
    async def run_loop(self, scrapper: Scrapper, motors: list[ScheduledMotor]) -> None:
        """Run the provider loop for a few ticks with every job due each tick."""
        scrapper._tick_seconds = 0.001
        task = asyncio.create_task(
            scrapper._run_provider_loop("scripted", cast(list[Motor], motors))
        )
        try:
            async with asyncio.timeout(2):
                while len(ScheduledMotor.started) < 2 * len(motors):
                    await asyncio.sleep(0.001)
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    async def previous_process(self) -> None:
        motors = [self.job(name) for name in ("b", "a")]
        await self.run_cycle(self.scrapper(motors), motors)
        reset_provider_catalogs()
        ScheduledMotor.started.clear()

    async def test_order_is_restored_from_run_history_with_one_query(self) -> None:
        await self.previous_process()
        motors = [self.job(name) for name in ("a", "b", "c")]

        with patch.object(
            self.backend, "last_run_starts", wraps=self.backend.last_run_starts
        ) as query:
            await self.run_loop(self.scrapper(motors, interval=0.0), motors)

        self.assertEqual(ScheduledMotor.started[:3], ["c", "b", "a"])
        query.assert_called_once_with("scripted")

    async def test_failed_history_query_warns_once_and_keeps_config_order(self) -> None:
        await self.previous_process()
        motors = [self.job(name) for name in ("a", "b", "c")]

        with (
            patch.object(self.backend, "last_run_starts", side_effect=RuntimeError("down")),
            patch.object(orchestrator_module, "logger") as logger,
        ):
            await self.run_loop(self.scrapper(motors, interval=0.0), motors)

        self.assertEqual(ScheduledMotor.started[:3], ["a", "b", "c"])
        logger.warning.assert_called_once()


class RescheduleTests(SchedulerTestCase):
    async def test_next_run_waits_for_a_persisted_block_and_a_persisted_skip(self) -> None:
        with self.clocked() as clock:
            blocked = self.job("blocked", refused=True)
            skipped = self.job("skipped")
            seeded = self.seed(search_id=skipped.search_id)
            motors = [blocked, skipped]
            scrapper = self.scrapper(motors)

            await self.run_cycle(scrapper, motors)

            row = self.row(blocked.search_id)
            self.assertEqual(row.blocked_until_epoch, clock.now + 3600)
            self.assertEqual(self.next_run(scrapper, blocked), row.blocked_until_epoch)
            self.assertEqual(self.next_run(scrapper, skipped), seeded.blocked_until_epoch)

    async def test_next_run_waits_for_an_in_memory_block(self) -> None:
        with self.clocked() as clock:
            motor = self.job("slow")
            motor.timeout = True
            scrapper = self.scrapper([motor])

            await self.run_cycle(scrapper, [motor])

            self.assertEqual(self.next_run(scrapper, motor), clock.now + 1800)

    async def test_next_run_keeps_the_interval_when_it_is_longer(self) -> None:
        with self.clocked() as clock:
            motor = self.job("blocked", refused=True)
            scrapper = self.scrapper([motor], interval=7200)

            await self.run_cycle(scrapper, [motor])

            self.assertEqual(self.next_run(scrapper, motor), clock.now + 7200)

    async def test_store_pause_moves_every_job_of_that_store_only(self) -> None:
        for scope, threshold, due_count in (("store", 0, 1), ("job", 2, 2)):
            with self.subTest(scope=scope):
                self.tearDown()
                self.setUp()
                with self.clocked():
                    motors = [
                        self.job(name, scope=scope, refused=True, threshold=threshold)
                        for name in ("first", "second", "third")
                    ]
                    other = self.job("elsewhere", cls=OtherStoreMotor)
                    scrapper = self.scrapper([*motors, other])

                    await self.run_cycle(scrapper, motors[:due_count])

                    expiry = self.row().blocked_until_epoch
                    for motor in motors:
                        self.assertEqual(self.next_run(scrapper, motor), expiry)
                    self.assertEqual(self.next_run(scrapper, other), 0.0)


class PauseLogTests(SchedulerTestCase):
    @staticmethod
    def lines(logger: MagicMock, level: str) -> list[str]:
        return [call.args[0] % call.args[1:] for call in getattr(logger, level).call_args_list]

    async def test_one_store_episode_logs_one_line(self) -> None:
        with (
            self.clocked() as clock,
            patch.object(orchestrator_module, "logger") as logger,
            patch("shared.scraping.motor.logger") as motor_logger,
        ):
            motors = [
                self.job(name, scope="store", refused=name == "first")
                for name in ("first", "second", "third")
            ]
            for motor in motors:
                motor.debug = True
            scrapper = self.scrapper(motors)
            start = clock.now

            for _ in range(9):
                await self.tick(scrapper, clock)
                clock.now += INTERVAL

        resumes = strftime("%Y-%m-%d %H:%M %Z", localtime(start + 3600))
        self.assertEqual(
            self.lines(logger, "warning"),
            [f"Provider 'scripted': 3 job(s) paused (captcha), resuming from {resumes}."],
        )
        every_line = [str(call) for call in [*logger.mock_calls, *motor_logger.mock_calls]]
        self.assertFalse([line for line in every_line if "Skipping '" in line])

    async def test_job_pauses_count_due_jobs_and_name_each_reason(self) -> None:
        with (
            self.clocked() as clock,
            patch.object(orchestrator_module, "logger") as logger,
        ):
            blocked = self.job("blocked", refused=True)
            slow = self.job("slow")
            slow.timeout = True
            motors = [blocked, slow, self.job("fine")]

            await self.run_cycle(self.scrapper(motors), motors)

        resumes = strftime("%Y-%m-%d %H:%M %Z", localtime(clock.now + 1800))
        self.assertEqual(
            self.lines(logger, "warning"),
            [
                "Provider 'scripted': 2 job(s) paused (browser_timeout, captcha), "
                f"resuming from {resumes}."
            ],
        )

    async def test_run_line_counts_only_jobs_that_ran(self) -> None:
        with patch.object(orchestrator_module, "logger") as logger:
            skipped, ran = self.job("skipped"), self.job("ran")
            self.seed(search_id=skipped.search_id)
            motors = [skipped, ran]
            scrapper = self.scrapper(motors)

            await self.run_cycle(scrapper, motors)
            self.assertIn("ran 1 due job(s)", self.lines(logger, "info")[-1])

            logger.reset_mock()
            await self.run_cycle(scrapper, [skipped])
            self.assertFalse([line for line in self.lines(logger, "info") if " ran " in line])


class PalacioScheduleScenarioTests(SchedulerTestCase):
    async def test_two_refused_searches_do_not_keep_pausing_four_categories(self) -> None:
        with self.clocked() as clock, patch.object(orchestrator_module, "logger"):
            searches = [self.job(f"search-{n}", refused=True, threshold=2) for n in range(1, 3)]
            categories = [self.job(f"category-{n}", threshold=2) for n in range(1, 5)]
            motors = [*searches, *categories]
            scrapper = self.scrapper(motors)
            served = False
            pauses_after_served = 0

            for _ in range(int(30 * 3600 / INTERVAL)):
                await self.tick(scrapper, clock)
                served = served or any(motor.fetched_urls for motor in categories)
                if served and self.row() is not None:
                    pauses_after_served += 1
                clock.now += INTERVAL

        self.assertTrue(served)
        self.assertEqual(pauses_after_served, 0)
        for motor in searches:
            self.assertGreaterEqual(self.row(motor.search_id).consecutive_blocks, 5)
        self.assertGreater(len(categories[0].fetched_urls), 200)


if __name__ == "__main__":
    unittest.main()
