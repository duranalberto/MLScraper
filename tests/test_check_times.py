"""Clock-time scheduling: the pure next-check calculation and the scheduler."""

from __future__ import annotations

from datetime import datetime, time as clock_time, timezone
import os
import time
from types import SimpleNamespace
from typing import Any, cast
import unittest
from unittest.mock import AsyncMock, MagicMock, patch
from zoneinfo import ZoneInfo

from scraper.runtime import orchestrator as orchestrator_module
from scraper.runtime.config import RuntimeConfig
from scraper.runtime.notifications import NotificationDispatcher
from scraper.runtime.orchestrator import Scrapper
from shared.articles.catalog import reset_provider_catalogs
from shared.config.job_rules import JobRule
from shared.config.scheduling import CheckTimes, SchedulingDefaults
from shared.scraping.motor import Motor
from shared.settings.resolver import SettingsResolver
from tests.test_motor_flow import ScriptedMotor, SharedBackendTestCase, captcha_page, item
from tests.test_orchestrator_cooldowns import Clock, ScheduledMotor, SchedulerTestCase

MEXICO = "America/Mexico_City"


def utc(*parts: int) -> float:
    return datetime(*parts, tzinfo=timezone.utc).timestamp()


def check_times(*labels: str, zone: str = MEXICO) -> CheckTimes:
    return CheckTimes(tuple(clock_time.fromisoformat(label) for label in labels), zone)


class NextAfterTests(unittest.TestCase):
    """Mexico City is UTC-6 all year."""

    times = check_times("09:30", "20:30")

    def test_before_at_and_after_a_check_time(self) -> None:
        check = utc(2026, 3, 10, 15, 30)

        self.assertEqual(self.times.next_after(check - 1), check)
        self.assertEqual(self.times.next_after(check), utc(2026, 3, 11, 2, 30))
        self.assertEqual(self.times.next_after(check + 1), utc(2026, 3, 11, 2, 30))

    def test_rolls_over_midnight(self) -> None:
        self.assertEqual(self.times.next_after(utc(2026, 3, 11, 3, 0)), utc(2026, 3, 11, 15, 30))

    def test_dst_gap_runs_once_shifted_by_the_gap(self) -> None:
        # New York skips 02:00-03:00 on 2026-03-08.
        times = check_times("02:30", "03:15", zone="America/New_York")
        start = utc(2026, 3, 8, 6, 0)

        first = times.next_after(start)
        second = times.next_after(first)

        self.assertEqual(first, utc(2026, 3, 8, 7, 15))
        self.assertEqual(second, utc(2026, 3, 8, 7, 30))
        self.assertEqual(times.next_after(second), utc(2026, 3, 9, 6, 30))

    def test_dst_repeat_runs_once_at_the_first_occurrence(self) -> None:
        # New York repeats 01:00-02:00 on 2026-11-01.
        times = check_times("01:30", zone="America/New_York")

        first = times.next_after(utc(2026, 11, 1, 4, 0))

        self.assertEqual(first, utc(2026, 11, 1, 5, 30))
        self.assertEqual(times.next_after(first), utc(2026, 11, 2, 6, 30))


class MotorAttemptTests(SharedBackendTestCase):
    async def run_motor(self, name: str, pages: list) -> ScriptedMotor:
        motor = self.make(name, pages, scope="job")
        with patch("shared.scraping.motor.logger"):
            await motor.scrape(silent=True)
        return motor

    async def test_a_run_records_its_start_and_whether_the_store_served_it(self) -> None:
        cases = {
            "ok": ([([item("a")], None)], True),
            "blocked": ([captcha_page()], False),
            "crashed-parse": ([RuntimeError("markup")], False),
        }
        for name, (pages, served) in cases.items():
            with self.subTest(name), patch("shared.scraping.motor.time.time", return_value=5e9):
                motor = await self.run_motor(name, pages)

                self.assertEqual(motor.last_attempt_epoch, 5e9)
                self.assertIs(motor.last_attempt_served, served)

    async def test_a_failed_save_counts_as_not_served(self) -> None:
        motor = self.make("flush", [([item("a")], None)], scope="job")
        motor.flush_cycle = AsyncMock(side_effect=RuntimeError("down"))  # type: ignore[method-assign]

        with self.assertRaises(RuntimeError):
            await motor.scrape(silent=True)

        self.assertFalse(motor.last_attempt_served)

    async def test_a_restart_restores_the_result_of_the_last_run(self) -> None:
        await self.run_motor("good", [([item("a")], None)])
        await self.run_motor("bad", [RuntimeError("markup")])
        reset_provider_catalogs()

        self.assertTrue(self.make("good", [], scope="job").last_attempt_served)
        self.assertFalse(self.make("bad", [], scope="job").last_attempt_served)


DAILY = check_times("09:30", "15:00", "20:30")


def at(day: int, label: str) -> float:
    """Return the epoch of a Mexico City clock time in March 2026."""
    value = clock_time.fromisoformat(label)
    return datetime.combine(datetime(2026, 3, day), value, tzinfo=ZoneInfo(MEXICO)).timestamp()


class CheckedMotor(ScheduledMotor):
    """A scheduled motor whose store can be down and whose fetch takes time."""

    down = False
    fetch_seconds = 0.0
    clock: Clock

    async def _fetch(self, session: Any, url: str, retries: int = 3) -> str | None:
        html = await super()._fetch(session, url, retries)
        self.clock.now += self.fetch_seconds
        return None if self.down else html


class CheckTimeTestCase(SchedulerTestCase):
    """Drives the scheduler tick by tick over a settable clock."""

    def setUp(self) -> None:
        super().setUp()
        self.clock = Clock()
        self.clock.now = at(10, "09:30")
        for patcher in (
            patch.object(orchestrator_module, "time", self.clock.time),
            patch("shared.scraping.motor.time", self.clock),
            patch(
                "shared.scraping.motor.datetime_lib",
                SimpleNamespace(now=lambda: datetime.fromtimestamp(self.clock.now)),
            ),
            patch("shared.scraping.motor.logger"),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        logger_patcher = patch.object(orchestrator_module, "logger")
        self.log = logger_patcher.start()
        self.addCleanup(logger_patcher.stop)

    async def start(
        self,
        *names: str,
        times: CheckTimes | None = DAILY,
        rules: dict[str, JobRule] | None = None,
        **options: Any,
    ) -> tuple[Scrapper, list[CheckedMotor]]:
        """Build a fresh process: new catalog, motors, scheduler and run history."""
        reset_provider_catalogs()
        motors = [cast(CheckedMotor, self.job(n, cls=CheckedMotor, **options)) for n in names]
        for motor in motors:
            motor.clock = self.clock
            motor.job_rule = (rules or {}).get(motor.job_id)
        defaults = SchedulingDefaults(
            default_interval_seconds=400,
            store_check_times={} if times is None else {"scripted": times},
        )
        scrapper = Scrapper(
            notifier=NotificationDispatcher(orchestrator_module.logger),
            motors=cast(list[Motor], motors),
            runtime_config=RuntimeConfig(backoff_initial=1, backoff_max=1),
            settings_resolver=SettingsResolver(backend=self.backend, scheduling_defaults=defaults),
        )
        await scrapper._load_run_history("scripted", cast(list[Motor], motors))
        ScheduledMotor.started.clear()
        return scrapper, motors

    async def tick_at(self, scrapper: Scrapper, when: float | None = None) -> list[str]:
        """Run one scheduler tick and return the jobs that made a request."""
        if when is not None:
            self.clock.now = when
        ScheduledMotor.started.clear()
        for provider, motors in scrapper._motors_by_provider.items():
            due = scrapper._due_motors(motors, self.clock.now)
            if due:
                await scrapper._run_due_motors(provider, due)
        return list(ScheduledMotor.started)


class RestartTests(CheckTimeTestCase):
    async def test_a_restart_runs_only_missed_checks_and_each_job_once(self) -> None:
        scrapper, _ = await self.start("a", "b")
        self.assertEqual(await self.tick_at(scrapper, at(10, "09:40")), ["a", "b"])

        for moment in (at(10, "09:41"), at(10, "14:59")):
            scrapper, _ = await self.start("a", "b")
            self.assertEqual(await self.tick_at(scrapper, moment), [])

        for moment in (at(10, "15:00"), at(13, "16:00")):
            scrapper, _ = await self.start("a", "b")
            self.assertEqual(await self.tick_at(scrapper, moment), ["a", "b"])
            self.assertEqual(await self.tick_at(scrapper, moment + 15), [])

    async def test_an_interval_job_waits_out_its_interval_after_a_restart(self) -> None:
        start = self.clock.now
        scrapper, _ = await self.start("a", times=None)
        await self.tick_at(scrapper)

        scrapper, _ = await self.start("a", times=None)

        self.assertEqual(await self.tick_at(scrapper, start + 399), [])
        self.assertEqual(await self.tick_at(scrapper, start + 400), ["a"])

    async def test_saved_local_times_map_to_the_right_check_in_another_zone(self) -> None:
        previous = os.environ.get("TZ")

        def restore() -> None:
            if previous is None:
                os.environ.pop("TZ", None)
            else:
                os.environ["TZ"] = previous
            time.tzset()

        self.addCleanup(restore)
        os.environ["TZ"] = "America/Los_Angeles"
        time.tzset()
        scrapper, _ = await self.start("a")
        await self.tick_at(scrapper, at(10, "09:40"))

        scrapper, motors = await self.start("a")

        self.assertEqual(motors[0].last_attempt_epoch, at(10, "09:40"))
        self.assertEqual(await self.tick_at(scrapper, at(10, "14:59")), [])
        self.assertEqual(await self.tick_at(scrapper, at(10, "15:00")), ["a"])

    async def test_due_jobs_keep_least_recently_attempted_order(self) -> None:
        for name, label in (("b", "09:30"), ("a", "09:35")):
            scrapper, _ = await self.start(name)
            await self.tick_at(scrapper, at(10, label))

        scrapper, _ = await self.start("a", "b", "new")

        self.assertEqual(await self.tick_at(scrapper, at(11, "09:30")), ["new", "b", "a"])

    async def test_a_failed_last_run_retries_after_a_restart(self) -> None:
        scrapper, motors = await self.start("a")
        motors[0].down = True
        await self.tick_at(scrapper)

        scrapper, _ = await self.start("a")

        self.assertEqual(await self.tick_at(scrapper, at(10, "09:59")), [])
        self.assertEqual(await self.tick_at(scrapper, at(10, "10:00")), ["a"])

    async def test_a_restart_makes_no_request_before_a_cooldown_expires(self) -> None:
        scrapper, _ = await self.start("a", refused=True)
        await self.tick_at(scrapper)

        scrapper, _ = await self.start("a")

        self.assertEqual(await self.tick_at(scrapper, at(10, "10:00")), [])
        self.assertEqual(await self.tick_at(scrapper, at(10, "10:29")), [])
        self.assertEqual(await self.tick_at(scrapper, at(10, "10:30")), ["a"])


class CheckCoverageTests(CheckTimeTestCase):
    async def test_a_catch_up_within_an_hour_covers_the_check(self) -> None:
        for started, repeated in (("09:20", []), ("08:20", ["a"])):
            with self.subTest(started):
                self.tearDown()
                self.setUp()
                scrapper, _ = await self.start("a")
                self.assertEqual(await self.tick_at(scrapper, at(10, started)), ["a"])

                self.assertEqual(await self.tick_at(scrapper, at(10, "09:30")), repeated)

    async def test_a_failed_run_just_before_a_check_still_retries(self) -> None:
        scrapper, motors = await self.start("a")
        motors[0].down = True
        await self.tick_at(scrapper, at(10, "09:20"))

        self.assertEqual(await self.tick_at(scrapper, at(10, "09:50")), ["a"])

    async def test_a_check_passing_mid_batch_reruns_only_jobs_started_before_it(self) -> None:
        scrapper, motors = await self.start("a", "b", "c")
        for motor in motors:
            motor.fetch_seconds = 75 * 60

        self.assertEqual(await self.tick_at(scrapper, at(10, "13:50")), ["a", "b", "c"])

        self.assertEqual(await self.tick_at(scrapper), ["a"])
        self.assertEqual(await self.tick_at(scrapper), [])


class RetryTests(CheckTimeTestCase):
    async def test_a_failed_run_retries_twice_after_the_batch_per_check(self) -> None:
        scrapper, motors = await self.start("a")
        motors[0].down = True
        motors[0].fetch_seconds = 60

        self.assertEqual(await self.tick_at(scrapper), ["a"])
        for _ in range(2):
            end = self.clock.now
            self.assertEqual(await self.tick_at(scrapper, end + 1799), [])
            self.assertEqual(await self.tick_at(scrapper, end + 1800), ["a"])
        self.assertEqual(await self.tick_at(scrapper, at(10, "14:59")), [])

        self.assertEqual(await self.tick_at(scrapper, at(10, "15:00")), ["a"])
        for _ in range(2):
            self.assertEqual(await self.tick_at(scrapper, self.clock.now + 1800), ["a"])
        self.assertEqual(await self.tick_at(scrapper, at(10, "20:29")), [])

    async def test_a_timeout_retries_about_thirty_minutes_later(self) -> None:
        scrapper, motors = await self.start("a")
        motors[0].timeout = True
        await self.tick_at(scrapper)

        self.assertEqual(await self.tick_at(scrapper, at(10, "09:59")), [])
        self.assertEqual(await self.tick_at(scrapper, at(10, "10:00")), ["a"])

    async def test_a_repeated_page_does_not_retry(self) -> None:
        scrapper, motors = await self.start("a")
        motors[0].STOP_ON_REPEATED_PAGE = True
        motors[0].scrape_page = lambda body: ([item("a")], body["url"] + "+")

        await self.tick_at(scrapper)

        self.assertEqual(motors[0].blocked_reason, "repeated_page")
        self.assertEqual(await self.tick_at(scrapper, at(10, "14:59")), [])

    async def test_a_blocked_job_retries_at_cooldown_expiry_at_most_twice(self) -> None:
        scrapper, motors = await self.start("a", refused=True)
        motors[0].BLOCKED_BACKOFF_SECONDS = 600
        await self.tick_at(scrapper)

        for expiry in (at(10, "09:40"), at(10, "10:00")):
            self.assertEqual(await self.tick_at(scrapper, expiry - 1), [])
            self.assertEqual(await self.tick_at(scrapper, expiry), ["a"])
        self.assertEqual(await self.tick_at(scrapper, at(10, "10:40")), [])
        self.assertEqual(await self.tick_at(scrapper, at(10, "14:59")), [])
        self.assertEqual(await self.tick_at(scrapper, at(10, "15:00")), ["a"])

    async def test_a_store_pause_holds_that_store_and_logs_one_line(self) -> None:
        scrapper, motors = await self.start("a", "b", "c", scope="store")
        motors[0].refused = True
        self.assertEqual(await self.tick_at(scrapper), ["a"])
        motors[0].refused = False

        self.assertEqual(await self.tick_at(scrapper, at(10, "10:29")), [])
        self.assertEqual(self.log.warning.call_count, 1)
        self.assertEqual(await self.tick_at(scrapper, at(10, "10:30")), ["b", "c", "a"])


class JobRuleSchedulingTests(CheckTimeTestCase):
    async def test_rules_reach_the_given_resolver_and_warn_once_across_ticks(self) -> None:
        with patch("shared.settings.resolver.logger") as log:
            scrapper, motors = await self.start(
                "a", "b", rules={"a": JobRule("low", schedule=60.0)}
            )
            for minute in range(31, 41):
                await self.tick_at(scrapper, at(10, f"09:{minute}"))

        resolver = scrapper.settings_resolver
        self.assertEqual(resolver.get_job_importance(motors[0].search_id), "low")
        self.assertIsNone(resolver.get_job_importance(motors[1].search_id))
        self.assertEqual(log.warning.call_count, 1)

    async def test_an_interval_job_in_a_check_time_store_has_no_quick_retry(self) -> None:
        scrapper, motors = await self.start("a", rules={"a": JobRule(schedule=90000.0)})
        motors[0].down = True
        start = self.clock.now
        self.assertEqual(await self.tick_at(scrapper), ["a"])

        for moment in (start + 1800, at(10, "15:00"), start + 89999):
            self.assertEqual(await self.tick_at(scrapper, moment), [])
        self.assertEqual(await self.tick_at(scrapper, start + 90000), ["a"])

    async def test_jobs_with_a_rule_start_last_each_group_oldest_first(self) -> None:
        rules = {"a": JobRule("low"), "c": JobRule("low")}
        for name, label in (("c", "09:30"), ("b", "09:32"), ("a", "09:35")):
            scrapper, _ = await self.start(name, rules=rules)
            await self.tick_at(scrapper, at(10, label))

        scrapper, _ = await self.start("a", "b", "c", "new", rules=rules)

        self.assertEqual(await self.tick_at(scrapper, at(11, "09:30")), ["new", "b", "c", "a"])


class SettingsAndClockTests(CheckTimeTestCase):
    async def test_an_override_on_an_idle_store_applies_within_one_tick(self) -> None:
        scrapper, motors = await self.start("a")
        await self.tick_at(scrapper)
        search_id = motors[0].search_id

        self.backend.set_job_schedule(search_id, 28800)
        scrapper.settings_resolver.invalidate_job(search_id)
        self.assertEqual(await self.tick_at(scrapper, at(10, "15:00")), [])
        self.assertEqual(await self.tick_at(scrapper, at(10, "17:30")), ["a"])

        self.backend.set_job_schedule(search_id, None)
        scrapper.settings_resolver.invalidate_job(search_id)
        self.assertEqual(await self.tick_at(scrapper, at(10, "17:35")), [])
        self.assertEqual(scrapper._next_run_at[id(motors[0])], at(10, "20:30"))

    async def test_a_clock_moved_back_does_not_run_a_check_twice(self) -> None:
        scrapper, _ = await self.start("a")
        await self.tick_at(scrapper)

        self.assertEqual(await self.tick_at(scrapper, at(10, "08:31")), [])
        self.assertEqual(await self.tick_at(scrapper, at(10, "09:30")), [])

    async def test_a_jump_forward_runs_missed_checks_once(self) -> None:
        scrapper, _ = await self.start("a")
        await self.tick_at(scrapper)

        self.assertEqual(await self.tick_at(scrapper, at(14, "12:00")), ["a"])
        self.assertEqual(await self.tick_at(scrapper, at(14, "12:01")), [])

    async def test_a_last_attempt_far_in_the_future_counts_as_never(self) -> None:
        for times in (DAILY, None):
            with self.subTest(times=times):
                self.tearDown()
                self.setUp()
                scrapper, _ = await self.start("a", times=times)
                await self.tick_at(scrapper, at(12, "09:30"))

                scrapper, _ = await self.start("a", times=times)

                self.assertEqual(await self.tick_at(scrapper, at(10, "12:00")), ["a"])
                self.assertEqual(await self.tick_at(scrapper, at(10, "12:01")), [])

    async def test_a_failed_settings_read_skips_one_job_for_one_tick(self) -> None:
        scrapper, motors = await self.start("a", "b")
        resolver = scrapper.settings_resolver
        real = resolver.get_check_times
        broken = {motors[0].search_id}

        def read(store: str, search_id: int | None = None) -> CheckTimes | None:
            if search_id in broken:
                raise RuntimeError("database down")
            return real(store, search_id)

        resolver.get_check_times = MagicMock(side_effect=read)  # type: ignore[method-assign]
        self.assertEqual(await self.tick_at(scrapper), ["b"])
        self.assertEqual(self.log.warning.call_count, 1)

        broken.clear()
        self.assertEqual(await self.tick_at(scrapper), ["a"])


if __name__ == "__main__":
    unittest.main()
