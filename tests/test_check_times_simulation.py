"""Multi-day simulations of check-time scheduling with the shipped configuration.

The real provider loop, factories, motors, motor config, scheduling defaults and
in-memory SQLite are used; only the clock, the sleeps and the fetch are faked.
"""

from __future__ import annotations

import asyncio
from collections import Counter
from datetime import datetime, time as clock_time
import math
import random
from types import SimpleNamespace
from typing import Any, Callable, NamedTuple, cast
import unittest
from unittest.mock import MagicMock, patch
from zoneinfo import ZoneInfo

from scraper.jobs.factories import DEFAULT_FACTORIES
from scraper.jobs.registry import MotorEntry, build_motors
from scraper.runtime import concurrency as concurrency_module
from scraper.runtime import orchestrator as orchestrator_module
from scraper.runtime.concurrency import ProviderConcurrencyLimiter
from scraper.runtime.config import RuntimeConfig, load_runtime_config
from scraper.runtime.notifications import NotificationDispatcher
from scraper.runtime.orchestrator import Scrapper
from shared.articles.catalog import reset_provider_catalogs
from shared.config.job_rules import JobRule
from shared.config.scheduling import CheckTimes, SchedulingDefaults, load_scheduling_defaults
from shared.scraping.motor import Motor
from shared.settings.resolver import SettingsResolver
from tests.test_motor_flow import SharedBackendTestCase, item

MEXICO = ZoneInfo("America/Mexico_City")
HOUR = 3600.0
TICK = 15
FETCH_SECONDS = 20.0

# As many jobs per store as config/jobs.yaml has today.
JOBS: dict[str, list[MotorEntry]] = {
    "az": [{"provider": "az", "job_id": f"az-{n:02d}", "query": f"q {n}"} for n in range(12)],
    "ml": [{"provider": "ml", "job_id": "ml-0", "query": "nintendo"}],
    "lv": [
        {"provider": "lv", "job_id": "lv-0", "page": "Apple"},
        {"provider": "lv", "job_id": "lv-1", "category": "playstation"},
        {"provider": "lv", "job_id": "lv-2", "category": "juegos_nintendo"},
    ],
    "ph": [
        {"provider": "ph", "job_id": "ph-0", "query": "macbook"},
        {"provider": "ph", "job_id": "ph-1", "query": "apple"},
        {"provider": "ph", "job_id": "ph-2", "page": "computo", "brands": ["apple"]},
        {"provider": "ph", "job_id": "ph-3", "page": "electrodomesticos"},
        {"provider": "ph", "job_id": "ph-4", "page": "linea_blanca"},
        {"provider": "ph", "job_id": "ph-5", "page": "videojuegos"},
    ],
}
CHECKS_PER_DAY = {"az": 6, "ml": 4, "lv": 3, "ph": 2}

AMAZON_CHALLENGE = (
    '<html><head><meta http-equiv="refresh" content="5; URL=\'/s?bm-verify=x\'">'
    "</head><body></body></html>"
)


def at(day: int, label: str = "00:00", zone: ZoneInfo = MEXICO, month: int = 3) -> float:
    """Return the epoch of a clock time on a day of 2026."""
    value = clock_time.fromisoformat(label)
    return datetime.combine(datetime(2026, month, day), value, tzinfo=zone).timestamp()


def clock_label(epoch: float) -> str:
    return datetime.fromtimestamp(epoch, MEXICO).strftime("%d %H:%M")


class Run(NamedTuple):
    start: float
    job: str
    served: bool


class World:
    """One store simulated across any number of application processes."""

    def __init__(
        self,
        backend: Any,
        store: str,
        start: float,
        *,
        outcome: Callable[[str], str] = lambda job: "ok",
        pages: int = 1,
        defaults: SchedulingDefaults | None = None,
        runtime: RuntimeConfig | None = None,
        rules: dict[str, JobRule] | None = None,
    ) -> None:
        self.backend = backend
        self.store = store
        self.now = start
        self.outcome = outcome
        self.pages = pages
        self.defaults = defaults or load_scheduling_defaults()
        self.runtime = runtime or load_runtime_config()
        self.rules = rules or {}
        self.requests: list[tuple[float, str]] = []
        self.runs: list[Run] = []
        self.violations: list[str] = []
        self.aborted = 0
        self.openings: list[float] = []
        self.ticks = 0
        self.events: list[tuple[float, Callable[[], None]]] = []
        self.scrapper: Scrapper
        self.motors: list[Motor]
        self._stop = 0.0
        self._task: asyncio.Task[None]
        self._real_sleep = asyncio.sleep
        self._micros = 0

    def time(self) -> float:
        return self.now

    def stop_at(self, when: float) -> None:
        """Change when the running process ends."""
        self._stop = when

    def _datetime_now(self) -> datetime:
        self._micros = self._micros % 999_999 + 1
        return datetime.fromtimestamp(self.now).replace(microsecond=self._micros)

    async def _advance(self, seconds: float) -> None:
        self.now += seconds
        while self.events and self.events[0][0] <= self.now:
            self.events.pop(0)[1]()
        if self.now >= self._stop:
            # The process ends: every task of the loop is cancelled, as on shutdown.
            self._task.cancel()
        await self._real_sleep(0)

    async def _tick(self, seconds: float) -> None:
        """Sleep between ticks, jumping over ticks on which nothing can be due."""
        self.ticks += 1
        if seconds != TICK:
            return await self._advance(seconds)
        upcoming = min(self.scrapper._next_run_at[id(m)] for m in self.motors)
        if self.events:
            upcoming = min(upcoming, self.events[0][0])
        upcoming = min(upcoming, self._stop)
        await self._advance(TICK * max(1, math.ceil((upcoming - self.now) / TICK)))

    def _boot(self) -> None:
        reset_provider_catalogs()
        entries = [
            {**entry, "job_rule": self.rules.get(entry["job_id"])} for entry in JOBS[self.store]
        ]
        # Building a Liverpool job asks the live store for its URL.
        with patch(
            "scraper.jobs.factories.build_liverpool_url",
            lambda **_: "https://example.invalid/liverpool",
        ):
            self.motors = build_motors(entries, DEFAULT_FACTORIES)
        for motor in self.motors:
            self._fake(motor)
        self.scrapper = Scrapper(
            notifier=NotificationDispatcher(orchestrator_module.logger),
            motors=self.motors,
            runtime_config=self.runtime,
            settings_resolver=SettingsResolver(
                backend=self.backend, scheduling_defaults=self.defaults
            ),
        )

    def _fake(self, motor: Motor) -> None:
        real_scrape = motor.scrape
        real_parse = motor.scrape_page

        async def scrape(caller: Any = None, silent: bool = False) -> None:
            start = self.now
            try:
                await real_scrape(caller=caller, silent=silent)
            except asyncio.CancelledError:
                self.aborted += 1
                raise
            except Exception:
                self.runs.append(Run(start, motor.job_id, False))
                raise
            if not motor.skipped:
                self.runs.append(Run(start, motor.job_id, motor.last_attempt_served))

        async def fetch(session: Any, url: str, retries: int = 3) -> str | None:
            ids = [0, motor.search_id] if motor.BLOCK_COOLDOWN_SCOPE == "job" else [0]
            for search_id in ids:
                row = self.backend.get_block_cooldown(self.store, search_id)
                if row is not None and row.blocked_until_epoch > self.now:
                    self.violations.append(f"{motor.job_id} {clock_label(self.now)}")
            self.requests.append((self.now, motor.job_id))
            await self._advance(FETCH_SECONDS)
            outcome = self.outcome(motor.job_id)
            if outcome == "timeout":
                motor.mark_blocked("browser_timeout", motor.BLOCKED_BACKOFF_SECONDS)
                return None
            if outcome == "blocked":
                if motor.FETCH_STRATEGY != "browser":
                    return AMAZON_CHALLENGE
                motor.mark_blocked("browser_blocked", motor.BLOCKED_BACKOFF_SECONDS, persist=True)
                return None
            if outcome == "crash":
                return "CRASH"
            return f"OK {url.partition('#')[2] or 1}"

        def scrape_page(body: dict) -> Any:
            content = body["content"]
            if content == "CRASH":
                raise RuntimeError("markup changed")
            if not content.startswith("OK"):
                return real_parse(body)
            page = int(content.split()[1])
            more = f"{body['url'].partition('#')[0]}#{page + 1}" if page < self.pages else None
            return [item(f"{motor.job_id}-{page}")], more

        motor.scrape = scrape  # type: ignore[method-assign]
        motor._fetch = fetch  # type: ignore[method-assign]
        motor.scrape_page = scrape_page  # type: ignore[method-assign]

    async def run(self, until: float) -> None:
        """Start a new application process and run it until ``until``."""
        self._stop = until
        self._boot()
        fake_asyncio = SimpleNamespace(sleep=self._tick, gather=asyncio.gather)
        fake_wait = SimpleNamespace(sleep=self._advance, Semaphore=asyncio.Semaphore)
        with (
            patch.object(orchestrator_module, "time", self.time),
            patch.object(orchestrator_module, "asyncio", fake_asyncio),
            patch.object(orchestrator_module, "logger"),
            patch.object(concurrency_module, "asyncio", fake_wait),
            patch.object(self.scrapper._limiter, "_logger"),
            patch("shared.scraping.motor.time", self),
            patch("shared.scraping.motor.asyncio", SimpleNamespace(sleep=self._advance)),
            patch("shared.scraping.motor.datetime_lib", SimpleNamespace(now=self._datetime_now)),
            patch("shared.scraping.motor.logger"),
        ):
            self._task = asyncio.ensure_future(
                self.scrapper._run_provider_loop(self.store, self.motors)
            )
            try:
                await self._task
            except asyncio.CancelledError:
                if not self._task.cancelled():
                    raise
        self.now = self._stop

    def starts(self, job: str, *, served: bool | None = None) -> list[float]:
        return [r.start for r in self.runs if r.job == job and served in (None, r.served)]

    def job_ids(self) -> list[str]:
        return [str(entry["job_id"]) for entry in JOBS[self.store]]

    def checks(self, start: float, end: float) -> list[float]:
        times = self.defaults.check_times_for(self.store)
        assert times is not None
        found: list[float] = []
        moment = times.next_after(start - 1)
        while moment < end:
            found.append(moment)
            moment = times.next_after(moment)
        return found


class SimulationTestCase(SharedBackendTestCase):
    def setUp(self) -> None:
        super().setUp()
        # Page and job delays are drawn from the global generator.
        state = random.getstate()
        self.addCleanup(random.setstate, state)
        random.seed(20261226)

    def fresh_database(self) -> None:
        self.tearDown()
        SharedBackendTestCase.setUp(self)

    def assert_each_check_served(self, world: World, first: float, last: float) -> None:
        """Every check window is served, and no run repeats an already covered check.

        A check due before the app opens that day is owed until three hours after it.
        """
        times = world.defaults.check_times_for(world.store)
        assert times is not None
        for job in world.job_ids():
            served = world.starts(job, served=True)
            for check in world.checks(first, last):
                deadline = times.next_after(check)
                for opened in world.openings:
                    if 0 < opened - check < 12 * HOUR and deadline < opened + 3 * HOUR:
                        deadline = opened + 3 * HOUR
                window = (check - HOUR, deadline)
                self.assertTrue(
                    any(window[0] <= s < window[1] for s in served),
                    f"{world.store} {job}: check {clock_label(check)} was lost",
                )
            for earlier, later in zip(served, served[1:]):
                self.assertGreaterEqual(
                    later,
                    times.next_after(earlier + HOUR),
                    f"{job}: {clock_label(earlier)} and {clock_label(later)} serve one check",
                )


class AlwaysOnTests(SimulationTestCase):
    async def test_every_job_runs_once_per_check_time(self) -> None:
        for store, per_day in CHECKS_PER_DAY.items():
            with self.subTest(store):
                self.fresh_database()
                world = World(self.backend, store, at(9, "22:00"), pages=2)

                await world.run(at(12, "23:00"))

                checks = world.checks(at(10), at(13))
                self.assertEqual(len(checks), 3 * per_day)
                for job in world.job_ids():
                    starts = [s for s in world.starts(job) if s >= at(10)]
                    self.assertEqual(len(starts), len(checks), job)
                    for check, start in zip(checks, starts):
                        self.assertTrue(0 <= start - check < 80 * 60, (job, clock_label(start)))
                in_window = [j for t, j in world.requests if t >= at(10)]
                self.assertEqual(len(in_window), 2 * len(checks) * len(world.job_ids()))
                self.assertEqual(world.violations, [])

    async def test_an_amazon_batch_takes_45_to_80_minutes_and_waits_between_jobs(self) -> None:
        world = World(self.backend, "az", at(10, "12:00"), pages=2)

        await world.run(at(10, "14:00"))

        starts = [run.start for run in world.runs]
        self.assertEqual(len(starts), 12)
        self.assertTrue(45 * 60 <= starts[-1] - starts[0] <= 80 * 60, starts[-1] - starts[0])
        # Two fetches and one page delay, then at least the job delay.
        for earlier, later in zip(starts, starts[1:]):
            self.assertGreaterEqual(later - earlier, 2 * FETCH_SECONDS + 15 + 180)

    async def test_a_check_inside_an_amazon_batch_repeats_only_uncovered_jobs(self) -> None:
        for label in ("10:45", "11:05"):
            with self.subTest(label):
                self.fresh_database()
                world = World(self.backend, "az", at(10, label))

                await world.run(at(10, "14:00"))

                uncovered = 0
                for job in world.job_ids():
                    starts = world.starts(job)
                    repeats = starts[0] < at(10, "11:00")
                    uncovered += repeats
                    self.assertEqual(len(starts), 2 if repeats else 1, (job, starts))
                self.assertEqual(uncovered > 0, label == "10:45")


class RealisticUsageTests(SimulationTestCase):
    """The app is on from about 09:20 to 01:00 and restarted several times a day."""

    DAYS = 5

    async def use_the_app(self, store: str, seed: int, **options: Any) -> World:
        rng = random.Random(seed)
        world = World(self.backend, store, at(10, "09:20"), **options)
        for day in range(10, 10 + self.DAYS):
            opened = at(day, "09:20") + rng.uniform(0, 100 * 60)
            closed = at(day + 1, "01:00")
            world.openings.append(opened)
            checks = world.checks(opened + HOUR, closed - 2 * HOUR)
            # One restart inside the batch of a check, two at random moments.
            cuts = [rng.choice(checks) + rng.uniform(5, 45 * 60)]
            cuts += [rng.uniform(opened, closed - HOUR) for _ in range(2)]
            for cut in [*sorted(cuts), closed]:
                world.now = opened
                await world.run(cut)
                opened = cut + rng.uniform(20, 300)
        return world

    async def test_restarts_neither_lose_nor_double_a_check(self) -> None:
        aborted = 0
        for store, per_day in CHECKS_PER_DAY.items():
            for seed in (1, 2):
                with self.subTest(store=store, seed=seed):
                    self.fresh_database()

                    world = await self.use_the_app(store, seed, pages=2)

                    aborted += world.aborted
                    self.assert_each_check_served(world, at(10, "09:00"), at(14, "21:00"))
                    nominal = self.DAYS * per_day * len(world.job_ids())
                    self.assertLessEqual(len(world.runs), nominal)
                    self.assertGreaterEqual(len(world.runs), nominal * 0.8)
                    # Only a run cut off by a restart may repeat its requests.
                    self.assertLessEqual(
                        len(world.requests), 2 * (len(world.runs) + world.aborted), store
                    )
                    self.assertEqual(world.violations, [])
        self.assertGreater(aborted, 0, "no restart ever interrupted a run")

    async def test_restarts_never_send_a_request_into_an_active_cooldown(self) -> None:
        for store, job in (("az", "az-05"), ("ph", "ph-0")):
            with self.subTest(store):
                self.fresh_database()

                world = await self.use_the_app(
                    store, 3, outcome=lambda name, bad=job: "blocked" if name == bad else "ok"
                )

                self.assertEqual(world.violations, [])
                self.assertGreater(len(world.starts(job, served=False)), 0)
                # Three tries per check, plus at most one per process start.
                processes = self.DAYS * 4
                limit = 3 * self.DAYS * CHECKS_PER_DAY[store] + processes
                self.assertLessEqual(len(world.starts(job)), limit)
                for other in world.job_ids():
                    if other != job:
                        self.assertGreaterEqual(
                            len(world.starts(other, served=True)),
                            self.DAYS * CHECKS_PER_DAY[store] * 0.7,
                            other,
                        )

    async def test_a_restart_during_the_wait_between_jobs_owes_only_the_rest(self) -> None:
        world = World(self.backend, "az", at(10, "12:00"))
        # One 20 s fetch, then a wait of at least 180 s.
        await world.run(at(10, "12:00") + 100)
        first = [run.job for run in world.runs]
        self.assertEqual((len(first), world.aborted), (1, 0))

        world.now = at(10, "12:05")
        await world.run(at(10, "14:00"))

        self.assertEqual(Counter(run.job for run in world.runs), Counter(world.job_ids()))


class FailingStoreTests(SimulationTestCase):
    async def simulate(
        self, store: str, bad: dict[str, str], *, days: int = 3, **options: Any
    ) -> World:
        world = World(
            self.backend,
            store,
            at(9, "22:00"),
            outcome=lambda job: bad.get(job, "ok"),
            **options,
        )
        await world.run(at(10 + days, "06:00"))
        return world

    def assert_bounded(self, world: World, bad: dict[str, str], *, days: int = 3) -> None:
        """Failing jobs stay within the retry limit and never loop."""
        per_day = CHECKS_PER_DAY[world.store]
        for job in bad:
            attempts = [s for s in world.starts(job) if s >= at(10, "06:00")]
            self.assertGreater(len(attempts), 0, f"{job} was never due again")
            self.assertLessEqual(len(attempts), 3 * per_day * days, job)
            for earlier, later in zip(attempts, attempts[1:]):
                self.assertGreaterEqual(later - earlier, 1800, (job, clock_label(later)))
        self.assertEqual(world.violations, [])

    async def test_an_always_blocked_amazon_job_does_not_starve_the_store(self) -> None:
        bad = {"az-05": "blocked"}

        world = await self.simulate("az", bad)

        self.assert_bounded(world, bad)
        for job in world.job_ids():
            if job not in bad:
                for check in world.checks(at(10), at(12, "18:00")):
                    self.assertTrue(
                        any(check - HOUR <= s < check + 4 * HOUR for s in world.starts(job)),
                        (job, clock_label(check)),
                    )

    async def test_blocked_and_timing_out_palacio_jobs_stay_bounded(self) -> None:
        for bad in (
            {"ph-0": "blocked"},
            {"ph-0": "blocked", "ph-1": "blocked"},
            {"ph-3": "timeout"},
            {"ph-2": "crash"},
        ):
            with self.subTest(**bad):
                self.fresh_database()

                world = await self.simulate("ph", bad)

                self.assert_bounded(world, bad)
                for job in world.job_ids():
                    if job not in bad:
                        self.assertGreaterEqual(len(world.starts(job, served=True)), 5, job)

    async def test_a_timing_out_job_is_tried_three_times_per_check(self) -> None:
        for store in ("ml", "ph"):
            with self.subTest(store):
                self.fresh_database()
                job = f"{store}-0"

                world = await self.simulate(store, {job: "timeout"})

                attempts = [s for s in world.starts(job) if s >= at(10, "06:00")]
                self.assertEqual(len(attempts), 3 * CHECKS_PER_DAY[store] * 3)

    async def test_failed_cooldown_writes_do_not_cause_a_loop(self) -> None:
        for store, job in (("az", "az-05"), ("ph", "ph-0")):
            with self.subTest(store):
                self.fresh_database()
                with patch.object(self.backend, "record_block", side_effect=RuntimeError("down")):
                    world = await self.simulate(store, {job: "blocked"})

                self.assert_bounded(world, {job: "blocked"})

    async def test_retry_limit_zero_tries_once_per_check(self) -> None:
        runtime = RuntimeConfig(1, 1, retry_limit=0)
        bad = {"lv-0": "crash"}

        world = await self.simulate("lv", bad, runtime=runtime)

        self.assertEqual(len([s for s in world.starts("lv-0") if s >= at(10, "06:00")]), 3 * 3)

    async def test_a_failing_save_stays_within_the_retry_limit(self) -> None:
        async def failing_flush(motor: Motor) -> None:
            raise RuntimeError("database down")

        with patch.object(Motor, "flush_cycle", failing_flush):
            world = await self.simulate("lv", {})

        self.assert_bounded(world, {job: "crash" for job in world.job_ids()})

    async def test_a_failing_settings_read_neither_loops_nor_strands(self) -> None:
        real = SettingsResolver.get_check_times
        calls = {"n": 0}

        def flaky(resolver: SettingsResolver, store: str, search_id: int | None = None) -> Any:
            calls["n"] += 1
            if calls["n"] % 3 == 0:
                raise RuntimeError("database down")
            return real(resolver, store, search_id)

        with patch.object(SettingsResolver, "get_check_times", flaky):
            world = await self.simulate("lv", {})

        self.assert_each_check_served(world, at(10), at(12, "21:00"))
        self.assertEqual(len([r for r in world.runs if r.start >= at(10)]), 27)


class OverrideAndClockTests(SimulationTestCase):
    async def test_overrides_set_changed_and_cleared_on_an_idle_store(self) -> None:
        world = World(self.backend, "lv", at(10, "09:30"))
        self.backend.upsert_store("lv", display_name="Liverpool")

        def store_override(seconds: int | None) -> Callable[[], None]:
            def apply() -> None:
                self.backend.set_store_schedule("lv", seconds)
                world.scrapper.settings_resolver.invalidate_store("lv")

            return apply

        def job_override(seconds: int | None) -> Callable[[], None]:
            def apply() -> None:
                search_id = world.motors[0].search_id
                self.backend.set_job_schedule(search_id, seconds)
                world.scrapper.settings_resolver.invalidate_job(search_id)

            return apply

        world.events = [
            (at(10, "10:40"), store_override(7200)),
            (at(10, "11:00"), store_override(3600)),
            (at(10, "11:30"), job_override(7200)),
            (at(10, "12:40"), job_override(None)),
            (at(10, "12:45"), store_override(None)),
        ]

        await world.run(at(10, "20:00"))

        def labels(job: str) -> list[str]:
            return [clock_label(s)[3:] for s in world.starts(job)]

        # The hourly override is already overdue at 11:00; 09:30 and 15:00 are check runs.
        other = labels("lv-1")
        self.assertEqual(len(other), 4, other)
        self.assertEqual((other[1][:3], other[2][:3], other[3][:3]), ("11:", "12:", "15:"))
        overridden = labels("lv-0")
        self.assertEqual([x[:3] for x in overridden], ["09:", "11:", "12:", "15:"])
        self.assertGreaterEqual(overridden[2], "12:40")
        self.assertLess(other[2], "12:40")

    async def test_a_clock_stepped_inside_a_running_loop(self) -> None:
        for step, extra in ((-1800, 0), (-3 * HOUR, 1), (24 * HOUR, 1)):
            with self.subTest(step=step):
                self.fresh_database()
                world = World(self.backend, "ml", at(10, "10:00"))

                def jump(world: World = world, step: float = step) -> None:
                    world.now += step
                    world.stop_at(world.now + HOUR)

                world.events = [(at(10, "11:00"), jump)]
                await world.run(at(20))

                self.assertEqual(len(world.runs), 1 + extra, world.runs)

    async def test_first_start_runs_once_and_an_immediate_restart_runs_nothing(self) -> None:
        world = World(self.backend, "ph", at(10, "03:00"))
        await world.run(at(10, "05:00"))
        self.assertEqual(len(world.runs), 6)

        await world.run(at(10, "07:00"))

        self.assertEqual(len(world.requests), 6)

    async def test_a_malformed_saved_start_runs_the_job_once(self) -> None:
        world = World(self.backend, "ph", at(10, "03:00"))
        await world.run(at(10, "05:00"))
        ids = [motor.search_id for motor in world.motors]

        with patch.object(
            self.backend, "last_run_starts", return_value={ids[0]: "not a date", ids[1]: ""}
        ):
            await world.run(at(10, "07:00"))

        self.assertEqual(Counter(r.job for r in world.runs[6:]), Counter(world.job_ids()))

    async def test_each_time_runs_once_a_day_across_dst_changes(self) -> None:
        zone = ZoneInfo("America/New_York")
        times = CheckTimes((clock_time(2, 30), clock_time(12, 0)), "America/New_York")
        defaults = SchedulingDefaults(400, store_check_times={"ml": times})
        # Each span is three calendar days around the change.
        for first, last in (((3, 7), (3, 10)), ((10, 31), (11, 3))):
            with self.subTest(first=first):
                self.fresh_database()
                start = at(first[1], "02:00", zone, first[0])
                end = at(last[1], "02:00", zone, last[0])
                world = World(self.backend, "ml", start, defaults=defaults)

                await world.run(end)

                days = Counter(datetime.fromtimestamp(r.start, zone).date() for r in world.runs)
                # On the first day the first-start run is the one that covers 02:30.
                self.assertEqual(set(days.values()), {2}, days)


class JobRuleSimulationTests(SimulationTestCase):
    RULE = JobRule("low", check_every=2)

    async def simulate(self, outcome: str) -> World:
        world = World(
            self.backend,
            "ph",
            at(9, "22:00"),
            rules={"ph-3": self.RULE},
            outcome=lambda job: outcome if job == "ph-3" else "ok",
        )
        await world.run(at(13, "06:00"))
        return world

    async def test_a_half_frequency_job_runs_at_the_first_check_of_each_day(self) -> None:
        world = await self.simulate("ok")

        for job in world.job_ids():
            starts = [s for s in world.starts(job) if s >= at(10, "06:00")]
            self.assertEqual(len(starts), 3 if job == "ph-3" else 6, job)
        for day, start in zip((10, 11, 12), world.starts("ph-3")[1:]):
            self.assertTrue(0 <= start - at(day, "10:30") < 80 * 60, clock_label(start))
        self.assertEqual(world.violations, [])

    async def test_a_once_a_day_job_that_times_out_is_tried_three_times_a_day(self) -> None:
        world = await self.simulate("timeout")

        attempts = [s for s in world.starts("ph-3") if s >= at(10, "06:00")]
        days = Counter(clock_label(s)[:2] for s in attempts)
        self.assertEqual(days, {"10": 3, "11": 3, "12": 3})


class JobWaitSlotTests(unittest.IsolatedAsyncioTestCase):
    async def test_cancelling_two_waiting_slots_leaves_no_active_or_queued_job(self) -> None:
        limiter = ProviderConcurrencyLimiter(logger=MagicMock())
        waits: list[float] = []

        async def wait(seconds: float) -> None:
            waits.append(seconds)
            await asyncio.Event().wait()

        async def scrape(**kwargs: Any) -> None:
            await asyncio.sleep(0)

        motors = [
            cast(
                Motor,
                SimpleNamespace(
                    provider_key="s",
                    job_id=str(n),
                    CONCURRENCY_LIMIT=2,
                    JOB_DELAY_RANGE=(180, 360),
                    scrape=scrape,
                ),
            )
            for n in range(5)
        ]
        fake = SimpleNamespace(sleep=wait, Semaphore=asyncio.Semaphore)
        with patch.object(concurrency_module, "asyncio", fake):
            batch = asyncio.ensure_future(
                asyncio.gather(*(limiter.run(m, MagicMock()) for m in motors))
            )
            async with asyncio.timeout(1):
                while len(waits) < 2:
                    await asyncio.sleep(0)
            self.assertEqual((limiter.active_count("s"), limiter.waiting_count("s")), (0, 3))

            batch.cancel()
            with self.assertRaises(asyncio.CancelledError):
                async with asyncio.timeout(1):
                    await batch

        self.assertEqual((limiter.active_count("s"), limiter.waiting_count("s")), (0, 0))


if __name__ == "__main__":
    unittest.main()
