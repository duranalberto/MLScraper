"""Simulated multi-day scheduling runs and cooldown edge cases.

The real provider loop, factories, motor configs, scheduling defaults and
in-memory SQLite are used; only the clock, the sleeps and the fetch are faked.
"""

from __future__ import annotations

import asyncio
from collections import defaultdict
from contextlib import contextmanager
from datetime import datetime, timedelta
import random
from types import SimpleNamespace
from typing import Any, Callable, Iterator, cast
import unittest
from unittest.mock import MagicMock, patch

from scraper.jobs.factories import DEFAULT_FACTORIES
from scraper.jobs.registry import MotorEntry, build_motors
from scraper.runtime import orchestrator as orchestrator_module
from scraper.runtime.config import RuntimeConfig
from scraper.runtime.notifications import NotificationDispatcher
from scraper.runtime.orchestrator import Scrapper
from shared.articles.catalog import reset_provider_catalogs
from shared.config.scheduling import SchedulingDefaults
from shared.scraping.motor import Motor
from shared.settings.resolver import SettingsResolver
from tests.test_motor_flow import ScriptedMotor, SharedBackendTestCase, captcha_page, item

HOUR = 3600.0
FETCH_SECONDS = 20.0
START = 1_800_000_000.0

AMAZON_CHALLENGE = (
    '<html><head><meta http-equiv="refresh" content="5; URL=\'/s?bm-verify=x\'">'
    "</head><body></body></html>"
)

PALACIO_JOBS: list[MotorEntry] = [
    {"provider": "ph", "job_id": "Macbook", "query": "macbook"},
    {"provider": "ph", "job_id": "Apple", "query": "apple"},
    {"provider": "ph", "job_id": "Computadoras", "page": "computo", "brands": ["apple"]},
    {"provider": "ph", "job_id": "Electrodomesticos", "page": "electrodomesticos"},
    {"provider": "ph", "job_id": "Linea Blanca", "page": "linea_blanca"},
    {"provider": "ph", "job_id": "Videojuegos", "page": "videojuegos"},
]
SEARCHES = ("Macbook", "Apple")

AMAZON_JOBS: list[MotorEntry] = [
    {"provider": "az", "job_id": f"job-{n:02d}", "query": f"query {n}"} for n in range(1, 13)
]


class SimClock:
    """Simulated wall clock patched into the scheduler and the motors."""

    def __init__(self) -> None:
        self.now = START
        self._ticks = 0

    def time(self) -> float:
        return self.now

    def datetime_now(self) -> datetime:
        self._ticks += 1
        return datetime.fromtimestamp(self.now) + timedelta(microseconds=self._ticks)


class Simulation:
    """Drives ``Scrapper._run_provider_loop`` for one provider over simulated time."""

    def __init__(
        self,
        backend: Any,
        jobs: list[MotorEntry],
        refuses: Callable[["Simulation", Motor, int], bool],
        *,
        pages: int = 1,
    ) -> None:
        self.backend = backend
        self.clock = SimClock()
        self.refuses = refuses
        self.pages = pages
        self.motors = build_motors(jobs, DEFAULT_FACTORIES)
        self.provider = self.motors[0].provider_key
        self.requests: list[tuple[float, str]] = []
        self.served: dict[str, list[float]] = defaultdict(list)
        self.violations: list[str] = []
        self.episodes: list[tuple[float, int, int, float]] = []
        self.started: list[str] = []
        for motor in self.motors:
            self._fake(motor)
        self.scrapper = Scrapper(
            notifier=NotificationDispatcher(orchestrator_module.logger),
            motors=self.motors,
            runtime_config=RuntimeConfig(backoff_initial=1, backoff_max=1),
            settings_resolver=SettingsResolver(
                backend=backend,
                scheduling_defaults=SchedulingDefaults(
                    default_interval_seconds=400,
                    store_interval_seconds={"az": 600, "ph": 400},
                ),
            ),
        )
        self.logger = MagicMock()

    @property
    def hours(self) -> float:
        return (self.clock.now - START) / HOUR

    def row(self, search_id: int = 0) -> Any:
        return self.backend.get_block_cooldown(self.provider, search_id)

    def _fake(self, motor: Motor) -> None:
        motor.PAGE_DELAY_RANGE = (0.0, 0.0)
        motor.JOB_DELAY_RANGE = (0, 0)
        original_scrape_page = motor.scrape_page

        async def fetch(session: Any, url: str, retries: int = 3) -> str | None:
            ids = [0, motor.search_id] if motor.BLOCK_COOLDOWN_SCOPE == "job" else [0]
            for search_id in ids:
                row = self.row(search_id)
                if row is not None and row.blocked_until_epoch > self.clock.now:
                    self.violations.append(f"{motor.job_id} at {self.hours:.2f}h row {search_id}")
            page = 2 if "#page2" in url else 1
            self.requests.append((self.clock.now, motor.job_id))
            if page == 1:
                self.started.append(motor.job_id)
            self.clock.now += FETCH_SECONDS
            if self.refuses(self, motor, page):
                if motor.FETCH_STRATEGY == "browser":
                    motor.mark_blocked(
                        "browser_blocked", motor.BLOCKED_BACKOFF_SECONDS, persist=True
                    )
                    return None
                return AMAZON_CHALLENGE
            return "OK2" if page == 2 else "OK"

        def scrape_page(body: dict) -> Any:
            content = body["content"]
            if not content.startswith("OK"):
                return original_scrape_page(body)
            if content == "OK" and self.pages == 2:
                return [item(f"{motor.job_id}-1")], body["url"] + "#page2"
            self.served[motor.job_id].append(self.clock.now)
            return [item(f"{motor.job_id}-{content}")], None

        motor._fetch = fetch  # type: ignore[method-assign]
        motor.scrape_page = scrape_page  # type: ignore[method-assign]

    async def run_until(self, hours: float) -> None:
        end = START + hours * HOUR
        real_record = self.backend.record_block

        def record_block(**kwargs: Any) -> Any:
            before = self.row(kwargs["search_id"])
            record = real_record(**kwargs)
            if before is None or before.blocked_until_epoch <= kwargs["now"]:
                self.episodes.append(
                    (
                        kwargs["now"],
                        record.search_id,
                        record.consecutive_blocks,
                        record.blocked_until_epoch - kwargs["now"],
                    )
                )
            return record

        async def sleep(seconds: float) -> None:
            self.clock.now += seconds
            if self.clock.now >= end:
                raise asyncio.CancelledError

        fake_asyncio = SimpleNamespace(sleep=sleep, gather=asyncio.gather)
        with (
            patch.object(orchestrator_module, "time", self.clock.time),
            patch.object(orchestrator_module, "asyncio", fake_asyncio),
            patch.object(orchestrator_module, "logger", self.logger),
            patch("shared.scraping.motor.time", self.clock),
            patch(
                "shared.scraping.motor.datetime_lib",
                SimpleNamespace(now=self.clock.datetime_now),
            ),
            patch("shared.scraping.motor.logger"),
            patch.object(self.backend, "record_block", record_block),
        ):
            try:
                await self.scrapper._run_provider_loop(self.provider, self.motors)
            except asyncio.CancelledError:
                pass

    def pause_lines(self) -> list[str]:
        return [c.args[0] % c.args[1:] for c in self.logger.warning.call_args_list]

    def max_gap(self, job_id: str, start_h: float, end_h: float) -> float:
        """Longest time in hours without a served run of ``job_id`` inside a window."""
        start, end = START + start_h * HOUR, START + end_h * HOUR
        points = [start, *(t for t in self.served[job_id] if start <= t < end), end]
        return max(b - a for a, b in zip(points, points[1:])) / HOUR

    def waits(self, search_id: int, start_h: float, end_h: float) -> list[float]:
        """Hours of each new episode of one cooldown row recorded inside a window."""
        return [
            round(duration / HOUR, 2)
            for now, row_id, _, duration in self.episodes
            if row_id == search_id and start_h <= (now - START) / HOUR < end_h
        ]


class PalacioSimulationTests(SharedBackendTestCase):
    async def test_five_days_of_bad_searches_and_one_store_wide_block(self) -> None:
        def refuses(sim: Simulation, motor: Motor, page: int) -> bool:
            if 48 <= sim.hours < 72 or 96 <= sim.hours < 96.5:
                return True
            return sim.hours < 48 and motor.job_id in SEARCHES

        sim = Simulation(self.backend, PALACIO_JOBS, refuses)
        self.assertEqual([m.CONCURRENCY_LIMIT for m in sim.motors], [1] * 6)

        await sim.run_until(120)

        self.assertEqual(sim.violations, [])
        categories = [m for m in sim.motors if m.job_id not in SEARCHES]
        searches = [m for m in sim.motors if m.job_id in SEARCHES]

        # Days 1-2: at most the one empty-database pause, then none.
        self.assertLessEqual(len(sim.waits(0, 0, 48)), 1)
        self.assertEqual(sim.waits(0, 2, 48), [])
        for motor in categories:
            self.assertLess(sim.max_gap(motor.job_id, 2, 48), 0.25, motor.job_id)
        for motor in searches:
            self.assertEqual(sim.waits(motor.search_id, 0, 48)[:5], [1, 2, 4, 6, 6])

        # Store-wide block: the store wait escalates and requests stay few.
        store_waits = sim.waits(0, 48, 72)
        self.assertEqual(store_waits[:4], [1, 2, 4, 6])
        self.assertEqual(set(store_waits[4:]), {6})
        refused = [t for t, _ in sim.requests if 48 <= (t - START) / HOUR < 72]
        self.assertLessEqual(len(refused), 4 * len(store_waits) + 4)

        # Recovery: every job is served again within the longest wait.
        for motor in sim.motors:
            with self.subTest(motor.job_id):
                self.assertLess(sim.max_gap(motor.job_id, 72, 96), 6.25)
        for motor in categories:
            self.assertLess(sim.max_gap(motor.job_id, 84, 96), 0.25)

        # A later short block starts again from one base step.
        self.assertEqual(sim.waits(0, 96, 120), [1])
        for motor in sim.motors:
            with self.subTest(motor.job_id):
                self.assertLessEqual(set(sim.waits(motor.search_id, 96, 120)), {1})
                self.assertLess(sim.max_gap(motor.job_id, 98, 120), 0.25)
                self.assertIsNone(sim.row(motor.search_id))
        self.assertIsNone(sim.row())


class AmazonSimulationTests(SharedBackendTestCase):
    async def test_varying_block_positions_starve_no_job(self) -> None:
        for seed, pages in ((1, 1), (2, 2), (3, 2)):
            with self.subTest(seed=seed, pages=pages):
                self.tearDown()
                self.setUp()
                rng = random.Random(seed)
                state = {"left": rng.randint(1, 14)}

                def refuses(sim: Simulation, motor: Motor, page: int) -> bool:
                    if 24 <= sim.hours < 48:
                        return True
                    if sim.hours >= 48:
                        return False
                    state["left"] -= 1
                    if state["left"] > 0:
                        return False
                    state["left"] = rng.randint(1, 14)
                    return True

                sim = Simulation(self.backend, AMAZON_JOBS, refuses, pages=pages)
                await sim.run_until(72)

                self.assertEqual(sim.violations, [])
                # Under random blocks every job keeps an equal share of attempts.
                attempts = [
                    sum(1 for t, j in sim.requests if j == m.job_id and t < START + 24 * HOUR)
                    for m in sim.motors
                ]
                starts = [sim.started.count(m.job_id) for m in sim.motors]
                if pages == 1:
                    self.assertLessEqual(max(attempts) - min(attempts), 2, attempts)
                self.assertGreater(min(starts), 0)
                for motor in sim.motors:
                    self.assertTrue([t for t in sim.served[motor.job_id] if t < START + 24 * HOUR])
                    self.assertLess(sim.max_gap(motor.job_id, 48, 72), 6.25, motor.job_id)
                    self.assertLess(sim.max_gap(motor.job_id, 56, 72), 0.35, motor.job_id)
                waits = sim.waits(0, 25, 48)
                self.assertEqual(waits[-3:], [6, 6, 6])
                self.assertEqual(waits, sorted(waits))
                self.assertIsNone(sim.row())
                # One pause line per store episode, naming every job.
                lines = sim.pause_lines()
                self.assertEqual(len(lines), len(sim.waits(0, 0, 72)))
                self.assertTrue(all("12 job(s) paused (amazon_bot_challenge)" in x for x in lines))

    async def test_one_always_refused_job_does_not_starve_the_others(self) -> None:
        sim = Simulation(self.backend, AMAZON_JOBS, lambda s, m, p: m.job_id == "job-06")

        await sim.run_until(48)

        self.assertEqual(sim.violations, [])
        self.assertEqual(
            sim.started[:18],
            [f"job-{n:02d}" for n in (*range(1, 7), *range(7, 13), *range(1, 7))],
        )
        for motor in sim.motors:
            if motor.job_id != "job-06":
                self.assertLess(sim.max_gap(motor.job_id, 0, 48), 1.0, motor.job_id)
        self.assertEqual(set(sim.waits(0, 0, 48)), {0.5})


class SchedulerFailureSimulationTests(SharedBackendTestCase):
    async def test_an_intermittently_failing_cycle_never_strands_a_job(self) -> None:
        sim = Simulation(self.backend, AMAZON_JOBS, lambda s, m, p: s.hours < 1)
        resolver = sim.scrapper.settings_resolver
        real = resolver.get_schedule_interval
        calls = {"n": 0}

        def interval(store: str, search_id: int | None = None) -> float:
            calls["n"] += 1
            if calls["n"] % 7 == 0:
                raise RuntimeError("database down")
            return real(store, search_id)

        with patch.object(resolver, "get_schedule_interval", interval):
            await sim.run_until(12)

        self.assertEqual(sim.violations, [])
        for motor in sim.motors:
            self.assertLess(sim.max_gap(motor.job_id, 4, 12), 0.5, motor.job_id)


class SchedulerEdgeTests(SharedBackendTestCase):
    """Edge cases around order, pauses, persistence failures and settings."""

    def scripted(
        self, name: str, pages: list[Any], *, scope: str = "job", threshold: int = 2
    ) -> ScriptedMotor:
        motor = self.make(name, pages, scope=scope)
        motor.STORE_PAUSE_AFTER_BLOCKED_JOBS = threshold
        return motor

    def scrapper(self, motors: list[Any], resolver: Any = None) -> Scrapper:
        return Scrapper(
            notifier=NotificationDispatcher(orchestrator_module.logger),
            motors=cast(list[Motor], motors),
            runtime_config=RuntimeConfig(backoff_initial=1, backoff_max=1),
            settings_resolver=resolver or SettingsResolver(backend=self.backend),
        )

    @staticmethod
    async def cycle(scrapper: Scrapper, motors: list[Any]) -> None:
        await scrapper._run_due_motors("scripted", cast(list[Motor], motors))

    @staticmethod
    @contextmanager
    def quiet() -> Iterator[tuple[MagicMock, MagicMock]]:
        with (
            patch.object(orchestrator_module, "logger") as scheduler_log,
            patch("shared.scraping.motor.logger") as motor_log,
        ):
            yield scheduler_log, motor_log

    @staticmethod
    def hold_until_both_in_flight(motors: list[ScriptedMotor]) -> None:
        """Keep the first two fetches open together, so the race is deterministic."""
        barrier = asyncio.Barrier(2)

        for motor in motors[:2]:

            async def fetch(session: Any, url: str, retries: int = 3, motor: Any = motor) -> str:
                motor.fetched_urls.append(url)
                async with asyncio.timeout(2):
                    await barrier.wait()
                return "<html></html>"

            motor._fetch = fetch  # type: ignore[method-assign]

    async def test_two_slots_store_scope_record_one_episode_and_one_line(self) -> None:
        motors = [
            self.scripted(name, [captcha_page()], scope="store", threshold=0)
            for name in ("a", "b", "c", "d")
        ]
        for motor in motors:
            motor.CONCURRENCY_LIMIT = 2
        self.hold_until_both_in_flight(motors)

        with self.quiet() as (log, _):
            await self.cycle(self.scrapper(motors), motors)

        self.assertEqual([len(m.fetched_urls) for m in motors], [1, 1, 0, 0])
        self.assertEqual(self.row().consecutive_blocks, 1)
        self.assertEqual(log.warning.call_count, 1)

    async def test_two_slots_job_scope_two_blocks_make_one_store_episode(self) -> None:
        motors = [self.scripted(name, [captcha_page()]) for name in ("a", "b", "c", "d")]
        for motor in motors:
            motor.CONCURRENCY_LIMIT = 2
        self.hold_until_both_in_flight(motors)

        async def in_order(fn: Any, *args: Any, **kwargs: Any) -> Any:
            return fn(*args, **kwargs)

        # On worker threads, the first job may free its slot before the second
        # block is saved, and a third job then legitimately starts.
        with (
            patch("shared.scraping.motor.run_db_async", in_order),
            self.quiet() as (log, _),
        ):
            await self.cycle(self.scrapper(motors), motors)

        self.assertEqual([len(m.fetched_urls) for m in motors], [1, 1, 0, 0])
        self.assertEqual(self.row().consecutive_blocks, 1)
        self.assertEqual(log.warning.call_count, 1)

    async def test_an_incomplete_run_neither_counts_nor_resets_the_streak(self) -> None:
        first = self.scripted("first", [captcha_page()])
        broken = self.scripted("broken", [RuntimeError("markup")])
        second = self.scripted("second", [captcha_page()])

        with self.quiet():
            await first.scrape(silent=True)
            await broken.scrape(silent=True)
            self.assertEqual(first.catalog.blocked_streak, {first.search_id})
            await second.scrape(silent=True)

        self.assertIsNotNone(self.row())

    async def test_a_restart_forgets_the_streak(self) -> None:
        with self.quiet():
            await self.scripted("first", [captcha_page()]).scrape(silent=True)
            reset_provider_catalogs()
            await self.scripted("second", [captcha_page()]).scrape(silent=True)

        self.assertIsNone(self.row())

    async def test_restart_during_a_store_pause_makes_no_request_and_logs_once(self) -> None:
        self.seed()
        motors = [self.scripted(name, []) for name in ("a", "b", "c")]
        scrapper = self.scrapper(motors)

        with self.quiet() as (log, _):
            await self.cycle(scrapper, motors)

        self.assertEqual([m.fetched_urls for m in motors], [[], [], []])
        self.assertEqual(log.warning.call_count, 1)
        self.assertEqual(log.info.call_args_list, [])
        health = scrapper.health["providers"]["scripted"]
        self.assertEqual((health["status"], health["blocked_jobs"]), ("ok", 3))
        self.assertEqual(health["block_reasons"], ["captcha"])
        self.assertEqual((health["active_jobs"], health["queued_jobs"]), (0, 0))

    async def test_failed_store_row_write_keeps_the_job_wait_and_the_scheduler(self) -> None:
        motors = [self.scripted(name, [captcha_page()]) for name in ("a", "b")]
        real = self.backend.record_block

        def record_block(**kwargs: Any) -> Any:
            if kwargs["search_id"] == 0:
                raise RuntimeError("down")
            return real(**kwargs)

        scrapper = self.scrapper(motors)
        with (
            self.quiet() as (_, motor_log),
            patch.object(self.backend, "record_block", record_block),
        ):
            await self.cycle(scrapper, motors)

        self.assertIsNone(self.row())
        self.assertEqual(motor_log.warning.call_count, 1)
        for motor in motors:
            self.assertEqual(
                scrapper._next_run_at[id(motor)], self.row(motor.search_id).blocked_until_epoch
            )

    async def test_failed_cooldown_reads_and_writes_still_reschedule(self) -> None:
        motor = self.scripted("a", [captcha_page()])
        scrapper = self.scrapper([motor])

        with (
            self.quiet(),
            patch.object(self.backend, "get_block_cooldown", side_effect=RuntimeError("down")),
            patch.object(self.backend, "record_block", side_effect=RuntimeError("down")),
        ):
            await self.cycle(scrapper, [motor])

        self.assertEqual(scrapper._next_run_at[id(motor)], motor.blocked_until)
        self.assertGreater(motor.blocked_until, 0)

    async def test_a_failed_flush_does_not_leave_the_job_unscheduled(self) -> None:
        motor = self.scripted("a", [([item("a")], None), ([item("a")], None)])
        scrapper = self.scrapper([motor])

        async def flush() -> None:
            raise RuntimeError("down")

        motor.flush_cycle = flush  # type: ignore[method-assign]
        with self.quiet(), patch.object(scrapper._limiter, "_logger"):
            await self.cycle(scrapper, [motor])

        self.assertGreater(scrapper._next_run_at[id(motor)], 0)
        self.assertFalse(motor.skipped)

    async def test_malformed_or_missing_started_at_does_not_stop_ordering(self) -> None:
        motors = [self.scripted(name, []) for name in ("bad", "new", "old")]
        history = {motors[0].search_id: "not a date", motors[2].search_id: "2026-01-01"}

        with patch.object(self.backend, "last_run_starts", return_value=history):
            await self.scrapper(motors)._load_run_history("scripted", cast(list[Motor], motors))

        ordered = sorted(motors, key=lambda motor: motor.last_attempt_at)
        self.assertEqual([m.job_id for m in ordered], ["new", "old", "bad"])

    async def test_job_and_store_interval_overrides_still_apply(self) -> None:
        motors = [self.scripted(name, [([item(name)], None)]) for name in ("job", "store")]
        self.backend.upsert_store("scripted", display_name="Scripted")
        self.backend.set_store_schedule("scripted", 900)
        self.backend.set_job_schedule(motors[0].search_id, 50_000)
        scrapper = self.scrapper(motors)

        with self.quiet(), patch.object(orchestrator_module, "time", return_value=START):
            await self.cycle(scrapper, motors)

        self.assertEqual([scrapper._next_run_at[id(m)] - START for m in motors], [50_000.0, 900.0])


if __name__ == "__main__":
    unittest.main()
