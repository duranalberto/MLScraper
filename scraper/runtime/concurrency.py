"""Per-provider scrape concurrency limiting."""

from __future__ import annotations

import asyncio
from collections import Counter
import logging
import random
from typing import Awaitable, Callable

from shared.scraping.motor import Motor

DEFAULT_PROVIDER_CONCURRENCY = 1


class ProviderConcurrencyLimiter:
    """Owns each provider's semaphore, configured limit, and active/queued job counts.

    ``on_change`` is invoked after every state change (semaphore creation,
    queued/active transitions) so a collaborator such as
    :class:`scraper.runtime.health.ProviderHealthTracker` can keep its
    snapshot current without this class knowing health tracking exists.
    """

    def __init__(
        self,
        *,
        logger: logging.Logger,
        on_change: Callable[[], None] | None = None,
    ) -> None:
        self._logger = logger
        self._on_change = on_change
        self._semaphores: dict[str, asyncio.Semaphore] = {}
        self._limits: dict[str, int] = {}
        self._active: Counter[str] = Counter()
        self._waiting: Counter[str] = Counter()

    @property
    def providers(self) -> list[str]:
        """Return every provider that has a configured concurrency limit."""
        return list(self._limits)

    def configured_limit(self, provider: str, limit: int | None) -> int:
        """Register (or validate) ``provider``'s concurrency limit and return it.

        The first call for a provider wins: a later call with a different
        ``limit`` is logged and ignored. ``None`` or a sub-1 value falls back
        to :data:`DEFAULT_PROVIDER_CONCURRENCY` (invalid values are also logged).
        """
        existing = self._limits.get(provider)
        if limit is None:
            limit = DEFAULT_PROVIDER_CONCURRENCY
        elif limit < 1:
            if existing is None:
                self._logger.warning(
                    "Provider '%s' requested invalid concurrency %d; clamping to 1.",
                    provider,
                    limit,
                )
            limit = 1

        if existing is None:
            self._limits[provider] = limit
        elif existing != limit:
            self._logger.warning(
                "Provider '%s' requested concurrency %d but already has %d; "
                "keeping the first configured value.",
                provider,
                limit,
                existing,
            )
            limit = existing
        return limit

    def limit_for(self, provider: str) -> int:
        """Return ``provider``'s configured limit without registering a new one."""
        return self._limits.get(provider, DEFAULT_PROVIDER_CONCURRENCY)

    def active_count(self, provider: str) -> int:
        return max(0, self._active.get(provider, 0))

    def waiting_count(self, provider: str) -> int:
        return max(0, self._waiting.get(provider, 0))

    def _get_semaphore(self, provider: str, limit: int | None) -> asyncio.Semaphore:
        resolved_limit = self.configured_limit(provider, limit)
        semaphore = self._semaphores.get(provider)
        if semaphore is None:
            self._semaphores[provider] = asyncio.Semaphore(resolved_limit)
            self._notify()
        return self._semaphores[provider]

    def _notify(self) -> None:
        if self._on_change:
            self._on_change()

    async def run(self, motor: Motor, broadcast: Callable[..., Awaitable[None]]) -> None:
        """Scrape ``motor`` once its provider's concurrency semaphore is free.

        Exceptions from the scrape itself are logged and swallowed so one
        motor's failure never cancels its sibling motors.
        While the slot is still held, waits ``motor.JOB_DELAY_RANGE`` seconds
        before handing it to the next job.
        """
        provider = motor.provider_key
        semaphore = self._get_semaphore(provider, motor.CONCURRENCY_LIMIT)
        acquired = False
        self._waiting[provider] += 1
        self._notify()
        try:
            async with semaphore:
                acquired = True
                self._waiting[provider] -= 1
                self._active[provider] += 1
                self._notify()
                try:
                    await motor.scrape(caller=broadcast, silent=True)
                except Exception:
                    self._log_failure(motor)
                finally:
                    self._active[provider] -= 1
                    self._notify()
                await self._wait_between_jobs(motor)
        except Exception:
            self._log_failure(motor)
        finally:
            if not acquired:
                self._waiting[provider] -= 1
            self._notify()

    def _log_failure(self, motor: Motor) -> None:
        self._logger.exception(
            "Motor '%s' (%s) failed during scrape; continuing with the remaining motors.",
            motor.job_id,
            motor.provider_key,
        )

    async def _wait_between_jobs(self, motor: Motor) -> None:
        """Space out two jobs of one store, unless no request is coming next."""
        low, high = getattr(motor, "JOB_DELAY_RANGE", None) or (0.0, 0.0)
        if high <= 0 or not self.waiting_count(motor.provider_key):
            return
        if getattr(motor, "skipped", False):
            return
        # A row with search_id 0 pauses the whole store.
        if any(row.search_id == 0 for row in getattr(motor, "active_cooldowns", ())):
            return
        await asyncio.sleep(random.uniform(low, high))
