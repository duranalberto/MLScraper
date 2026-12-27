"""
Orchestrator — runs all motors on a schedule and routes notification events.
"""

from __future__ import annotations

import asyncio
from collections import Counter, deque
from datetime import datetime
import logging
from time import gmtime, localtime, strftime, time
from typing import Any, Sequence

from scraper.api.websocket import JobStreamHub, get_job_stream_hub
from scraper.jobs.generator import get_motors
from scraper.runtime.concurrency import ProviderConcurrencyLimiter
from scraper.runtime.config import RuntimeConfig, load_runtime_config
from scraper.runtime.health import ProviderHealthTracker
from scraper.runtime.notifications import NotificationDispatcher, NotificationObserver
from shared.config.scheduling import CheckTimes
from shared.scraping.fetchers import close_fetchers
from shared.scraping.motor import Motor
from shared.settings.resolver import SettingsResolver, get_settings_resolver
from utils.db import get_persistence_backend, run_db_async

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
logger = logging.getLogger(__name__)

# Scheduler poll granularity. Not user-configurable: each job's own schedule
# comes from SettingsResolver (system -> store -> job override hierarchy); this
# just bounds how promptly a newly-due job is noticed.
_SCHEDULER_TICK_SECONDS = 15
# A run that started this close before a check time covers that check.
_CHECK_COVERAGE_SECONDS = 3600
# A last attempt further in the future than this is ignored (clock moved back).
_CLOCK_SLACK_SECONDS = 3600


class Scrapper:
    """Runtime orchestrator scheduling per-provider scrape loops and async notifications."""

    def __init__(
        self,
        *,
        notifier: NotificationDispatcher,
        runtime_config: RuntimeConfig | None = None,
        observers: Sequence[NotificationObserver] | None = None,
        motors: list[Motor] | None = None,
        settings_resolver: SettingsResolver | None = None,
        stream_hub: JobStreamHub | None = None,
    ) -> None:
        self.runtime_config = runtime_config or load_runtime_config()
        self.notifier: NotificationDispatcher = notifier
        if observers:
            for observer in observers:
                self.notifier.add_observer(observer)
        self.settings_resolver = settings_resolver or get_settings_resolver()
        self.stream_hub = stream_hub or get_job_stream_hub()
        self._tick_seconds: float = _SCHEDULER_TICK_SECONDS

        self.motors: list[Motor] = get_motors() if motors is None else motors
        self._next_run_at: dict[int, float] = {id(motor): 0.0 for motor in self.motors}
        # Per job: end of the last batch (interval schedules), recent failed
        # attempt starts and the earliest retry. Per store: end of a store pause.
        self._interval_from: dict[int, float] = {}
        self._failures: dict[int, deque[float]] = {}
        self._retry_at: dict[int, float] = {}
        self._held_until: dict[str, float] = {}
        self._motors_by_provider: dict[str, list[Motor]] = {}
        self._health_tracker = ProviderHealthTracker(len(self.motors))
        self._limiter = ProviderConcurrencyLimiter(logger=logger, on_change=self._refresh_health)
        self._health_tracker.set_job_counts(Counter(motor.provider_key for motor in self.motors))
        for motor in self.motors:
            rule = getattr(motor, "job_rule", None)
            if rule is not None:
                self.settings_resolver.set_job_rule(motor.search_id, rule)
            self._motors_by_provider.setdefault(motor.provider_key, []).append(motor)
            self._limiter.configured_limit(motor.provider_key, motor.CONCURRENCY_LIMIT)
            self._health_tracker.ensure_cycle(motor.provider_key)
        self._refresh_health()
        if not self.motors:
            logger.critical(
                "No motors were loaded. Check config/jobs.yaml and provider factories. "
                "The scraper will idle until restarted with a valid config."
            )
        else:
            logger.info("Scrapper ready with %d motor(s).", len(self.motors))
            for provider, stats in self.health["providers"].items():
                logger.info(
                    "Provider '%s' ready with %d job(s), concurrency=%d.",
                    provider,
                    stats["job_count"],
                    stats["configured_limit"],
                )

    def add_observer(self, observer: NotificationObserver) -> None:
        """Register an additional :class:`NotificationObserver` on the dispatcher."""
        self.notifier.add_observer(observer)

    @property
    def health(self) -> dict[str, Any]:
        """Live orchestrator/provider health snapshot (see ``GET /health``)."""
        return self._health_tracker.health

    async def run(self) -> None:
        if not self.motors:
            self.health["status"] = "idle_no_motors"
            logger.warning("Scraper run() has no motors — idling. Restart with a valid config.")
            while True:
                await asyncio.sleep(3600)

        logger.info("Scraper service started.")
        self.health["status"] = "running"
        if hasattr(self.notifier, "start"):
            self.notifier.start()

        provider_tasks = [
            asyncio.create_task(
                self._run_provider_loop(provider, motors),
                name=f"scraper-provider-{provider}",
            )
            for provider, motors in self._motors_by_provider.items()
        ]
        try:
            await asyncio.gather(*provider_tasks)
        finally:
            for task in provider_tasks:
                if not task.done():
                    task.cancel()
            if hasattr(self.notifier, "stop"):
                await self.notifier.stop(drain=False)
            await close_fetchers()

    async def _run_provider_loop(self, provider: str, motors: list[Motor]) -> None:
        """Poll every `_SCHEDULER_TICK_SECONDS`, scraping only the motors that are due.

        Each motor's own schedule (check times or an interval) comes from
        `SettingsResolver` (system -> store -> job override hierarchy), so jobs
        within the same provider/store can run on different schedules.
        """
        await self._load_run_history(provider, motors)
        backoff = self.runtime_config.backoff_initial

        while True:
            due_motors = self._due_motors(motors, time())

            if due_motors:
                try:
                    await self._run_due_motors(provider, due_motors)
                except Exception as exc:
                    provider_health = self._health_tracker.ensure_cycle(provider)
                    provider_health.update(
                        {
                            "status": "error",
                            "last_error": str(exc),
                        }
                    )
                    self._refresh_health()
                    logger.error("Error during provider '%s' scraping cycle: %s", provider, exc)
                    logger.info(
                        "Provider '%s' backing off for %.2fs before retrying.",
                        provider,
                        backoff,
                    )
                    await asyncio.sleep(backoff)
                    backoff = min(backoff * 2, self.runtime_config.backoff_max)
                    continue

                backoff = self.runtime_config.backoff_initial

            await asyncio.sleep(self._tick_seconds)

    def _due_motors(self, motors: list[Motor], now: float) -> list[Motor]:
        """Recompute every job's next run and return the ones due at ``now``."""
        failed = self._schedule_jobs(motors, now)
        return [
            motor
            for motor in motors
            if id(motor) not in failed and self._next_run_at.get(id(motor), 0.0) <= now
        ]

    def _schedule_jobs(self, motors: list[Motor], now: float) -> set[int]:
        """Store each job's next run; return the jobs whose settings could not be read."""
        failed: set[int] = set()
        error: Exception | None = None
        for motor in motors:
            try:
                self._next_run_at[id(motor)] = self._next_run(motor, now)
            except Exception as exc:
                failed.add(id(motor))
                error = exc
        if failed:
            logger.warning(
                "Could not read the schedule of %d job(s), retrying on the next tick: %s",
                len(failed),
                error,
            )
        return failed

    def _next_run(self, motor: Motor, now: float) -> float:
        """Return the epoch from which ``motor`` is due, given its schedule and holds."""
        key = id(motor)
        hold = max(getattr(motor, "resume_at", 0.0), self._held_until.get(motor.provider_key, 0.0))
        search_id = motor.search_id or None
        times = self.settings_resolver.get_check_times(motor.provider_key, search_id)
        if times is None:
            base = self._interval_from.get(key)
            if base is None or base > now + _CLOCK_SLACK_SECONDS:
                return hold
            interval = self.settings_resolver.get_schedule_interval(motor.provider_key, search_id)
            return max(base + interval, hold)
        attempted = getattr(motor, "last_attempt_epoch", 0.0)
        if not 0 < attempted <= now + _CLOCK_SLACK_SECONDS:
            return hold
        due = self._next_check(times, attempted)
        failures = self._failures.get(key)
        # Retries stop once RETRY_LIMIT + 1 failures belong to the same check.
        if failures and not (
            len(failures) == failures.maxlen and self._next_check(times, failures[0]) > failures[-1]
        ):
            due = min(due, self._retry_at[key])
        return max(due, hold)

    @staticmethod
    def _next_check(times: CheckTimes, started: float) -> float:
        """Return the first check not covered by a run that started at ``started``."""
        return times.next_after(started + _CHECK_COVERAGE_SECONDS)

    def _record_failure(self, motor: Motor, started: float, retry_at: float) -> None:
        key = id(motor)
        if key not in self._failures:
            self._failures[key] = deque(maxlen=self.runtime_config.retry_limit + 1)
        self._failures[key].append(started)
        self._retry_at[key] = retry_at

    def _record_result(self, motor: Motor, now: float) -> None:
        """Note the outcome of a finished batch for one of its jobs."""
        self._interval_from[id(motor)] = now
        if getattr(motor, "skipped", False):
            return
        if getattr(motor, "last_attempt_served", True):
            self._failures.pop(id(motor), None)
            return
        # A persisted cooldown alone decides the wait.
        delay = 0.0
        if not getattr(motor, "active_cooldowns", None):
            delay = self.runtime_config.retry_delay_seconds
        self._record_failure(motor, getattr(motor, "last_attempt_epoch", 0.0), now + delay)

    async def _load_run_history(self, provider: str, motors: list[Motor]) -> None:
        """Restore each motor's last attempt and its result across a restart."""
        try:
            starts = await run_db_async(get_persistence_backend().last_run_starts, provider)
            for motor in motors:
                motor.last_attempt_at = starts.get(motor.search_id, "")
                started = self._parse_start(motor.last_attempt_at)
                if started is None:
                    continue
                motor.last_attempt_epoch = started
                self._interval_from[id(motor)] = started
                if not getattr(motor, "last_attempt_served", True):
                    self._record_failure(
                        motor, started, started + self.runtime_config.retry_delay_seconds
                    )
        except Exception:
            logger.warning(
                "Could not load run history for '%s'; running its jobs now, in config order.",
                provider,
                exc_info=True,
            )

    @staticmethod
    def _parse_start(text: str) -> float | None:
        # Saved as naive local time, which is how timestamp() reads it back.
        try:
            return datetime.fromisoformat(text).timestamp()
        except ValueError:
            return None

    async def _run_due_motors(self, provider: str, due_motors: list[Motor]) -> None:
        start_time = time()
        started_at = self._utc_timestamp()
        provider_health = self._health_tracker.ensure_cycle(provider)
        provider_health.update(
            {
                "status": "running",
                "last_cycle_started_at": started_at,
                "last_error": None,
            }
        )
        self._refresh_health()

        # Jobs with a rule start last, so a block caused by one cannot hold up the
        # others; within each group the least recently attempted goes first. The
        # sort is stable and the semaphore FIFO.
        ordered = sorted(
            due_motors,
            key=lambda motor: (
                getattr(motor, "job_rule", None) is not None,
                getattr(motor, "last_attempt_at", ""),
            ),
        )
        await asyncio.gather(*(self._limiter.run(motor, self._broadcast) for motor in ordered))

        now = time()
        for motor in due_motors:
            self._record_result(motor, now)
        self._schedule_jobs(due_motors, now)
        self._apply_pauses(provider, due_motors, now)

        duration = now - start_time
        finished_at = self._utc_timestamp()
        provider_health = self._health_tracker.ensure_cycle(provider)
        provider_health.update(
            {
                "status": "ok",
                "last_cycle_finished_at": finished_at,
                "last_cycle_duration_s": round(duration, 2),
                "cycle_count": provider_health["cycle_count"] + 1,
                "last_error": None,
            }
        )
        self.health.update(
            {
                "status": "ok",
                "last_cycle_finished_at": finished_at,
                "last_cycle_duration_s": round(duration, 2),
            }
        )
        self._refresh_health()
        ran = sum(1 for motor in due_motors if not getattr(motor, "skipped", False))
        if ran:
            logger.info("Provider '%s' ran %d due job(s) in %.2fs.", provider, ran, duration)

    def _apply_pauses(self, provider: str, due_motors: list[Motor], now: float) -> None:
        """Hold back every job during a store pause and log what is paused."""
        paused = [motor for motor in due_motors if getattr(motor, "resume_at", 0.0) > now]
        if not paused:
            return
        reasons = sorted({motor.blocked_reason for motor in paused if motor.blocked_reason})
        store_until = max(
            (
                row.blocked_until_epoch
                for motor in due_motors
                for row in getattr(motor, "active_cooldowns", ())
                if row.search_id == 0
            ),
            default=0.0,
        )
        if store_until > now:
            paused = self._motors_by_provider.get(provider, due_motors)
            self._held_until[provider] = store_until
            self._schedule_jobs(paused, now)
        resumes = min(self._next_run_at[id(motor)] for motor in paused)
        logger.warning(
            "Provider '%s': %d job(s) paused (%s), resuming from %s.",
            provider,
            len(paused),
            ", ".join(reasons),
            strftime("%Y-%m-%d %H:%M %Z", localtime(resumes)),
        )

    def _refresh_health(self) -> None:
        self._health_tracker.refresh(motors=self.motors, limiter=self._limiter)

    async def _broadcast(self, broadcast_type: str, element: dict) -> None:
        # The live website feed shows every scrape result unconditionally;
        # self.notifier separately applies notification rules (Telegram, etc.)
        # on top of the same raw event.
        search_id = int(element.get("search_id") or 0)
        await asyncio.gather(
            self.notifier.broadcast(broadcast_type, element),
            self.stream_hub.publish(search_id, {"broadcast_type": broadcast_type, **element}),
        )

    @staticmethod
    def _utc_timestamp() -> str:
        return strftime("%Y-%m-%dT%H:%M:%SZ", gmtime())
