"""
Orchestrator — runs all motors on a schedule and routes notification events.
"""

from __future__ import annotations

import asyncio
from collections import Counter
import logging
from time import gmtime, localtime, strftime, time
from typing import Any, Sequence

from scraper.api.websocket import JobStreamHub, get_job_stream_hub
from scraper.jobs.generator import get_motors
from scraper.runtime.concurrency import ProviderConcurrencyLimiter
from scraper.runtime.config import RuntimeConfig, load_runtime_config
from scraper.runtime.health import ProviderHealthTracker
from scraper.runtime.notifications import NotificationDispatcher, NotificationObserver
from shared.scraping.fetchers import close_fetchers
from shared.scraping.motor import Motor
from shared.settings.resolver import SettingsResolver, get_settings_resolver
from utils.db import get_persistence_backend, run_db_async

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
logger = logging.getLogger(__name__)

# Scheduler poll granularity. Not user-configurable: each job's own cadence
# comes from SettingsResolver.get_schedule_interval (system -> store -> job
# override hierarchy); this just bounds how promptly a newly-due job is
# noticed.
_SCHEDULER_TICK_SECONDS = 15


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
        self._motors_by_provider: dict[str, list[Motor]] = {}
        self._health_tracker = ProviderHealthTracker(len(self.motors))
        self._limiter = ProviderConcurrencyLimiter(logger=logger, on_change=self._refresh_health)
        self._health_tracker.set_job_counts(Counter(motor.provider_key for motor in self.motors))
        for motor in self.motors:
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

        Each motor's own cadence comes from `SettingsResolver.get_schedule_interval`
        (system -> store -> job override hierarchy), so jobs within the same
        provider/store can run at different frequencies.
        """
        await self._load_run_history(provider, motors)
        backoff = self.runtime_config.backoff_initial

        while True:
            due_motors = [
                motor for motor in motors if self._next_run_at.get(id(motor), 0.0) <= time()
            ]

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

    async def _load_run_history(self, provider: str, motors: list[Motor]) -> None:
        """Restore each motor's last attempt time so run order survives a restart."""
        try:
            starts = await run_db_async(get_persistence_backend().last_run_starts, provider)
            for motor in motors:
                motor.last_attempt_at = starts.get(motor.search_id, "")
        except Exception:
            logger.warning(
                "Could not load run history for '%s'; using config order.",
                provider,
                exc_info=True,
            )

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

        # Least recently attempted first; the sort is stable and the semaphore FIFO.
        ordered = sorted(due_motors, key=lambda motor: getattr(motor, "last_attempt_at", ""))
        await asyncio.gather(*(self._limiter.run(motor, self._broadcast) for motor in ordered))

        now = time()
        for motor in due_motors:
            interval = self.settings_resolver.get_schedule_interval(
                motor.provider_key, motor.search_id or None
            )
            self._next_run_at[id(motor)] = max(now + interval, getattr(motor, "resume_at", 0.0))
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
            for motor in paused:
                self._next_run_at[id(motor)] = max(
                    self._next_run_at.get(id(motor), 0.0), store_until
                )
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
