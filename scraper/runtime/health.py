"""Per-provider and orchestrator-wide health-state tracking."""

from __future__ import annotations

from collections import Counter
from typing import Any, Protocol


class ConcurrencySnapshot(Protocol):
    """The read-only concurrency view a :class:`ProviderHealthTracker` reads from."""

    @property
    def providers(self) -> list[str]: ...

    def limit_for(self, provider: str) -> int: ...

    def active_count(self, provider: str) -> int: ...

    def waiting_count(self, provider: str) -> int: ...


class ProviderHealthTracker:
    """Owns per-provider scrape-cycle status and the orchestrator-wide health snapshot."""

    def __init__(self, motor_count: int) -> None:
        self.health: dict[str, Any] = {
            "status": "starting",
            "last_cycle_finished_at": None,
            "last_cycle_duration_s": None,
            "motor_count": motor_count,
            "providers": {},
        }
        self._job_counts: Counter[str] = Counter()
        self._cycle_health: dict[str, dict[str, Any]] = {}

    def set_job_counts(self, job_counts: Counter[str]) -> None:
        self._job_counts = job_counts

    def ensure_cycle(self, provider: str) -> dict[str, Any]:
        """Return (creating if absent) the per-cycle status dict for ``provider``."""
        return self._cycle_health.setdefault(
            provider,
            {
                "status": "idle",
                "last_cycle_started_at": None,
                "last_cycle_finished_at": None,
                "last_cycle_duration_s": None,
                "cycle_count": 0,
                "last_error": None,
            },
        )

    def refresh(self, *, motors: list[Any], limiter: ConcurrencySnapshot) -> None:
        """Recompute ``self.health['providers']`` from current cycle and concurrency state."""
        providers = set(self._job_counts) | set(self._cycle_health) | set(limiter.providers)

        blocked_counts: Counter[str] = Counter()
        reasons_by_provider: dict[str, set[str]] = {}
        for motor in motors:
            reason = getattr(motor, "blocked_reason", None)
            if reason:
                provider_key = motor.provider_key
                blocked_counts[provider_key] += 1
                reasons_by_provider.setdefault(provider_key, set()).add(str(reason))
                providers.add(provider_key)

        self.health["providers"] = {
            provider: {
                **self.ensure_cycle(provider),
                "configured_limit": limiter.limit_for(provider),
                "job_count": self._job_counts.get(provider, 0),
                "active_jobs": limiter.active_count(provider),
                "queued_jobs": limiter.waiting_count(provider),
                "blocked_jobs": blocked_counts.get(provider, 0),
                "block_reasons": sorted(reasons_by_provider.get(provider, ())),
            }
            for provider in sorted(providers)
        }
