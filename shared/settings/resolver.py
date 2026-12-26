"""Resolves the system -> store -> job config override hierarchy.

System defaults are read once at startup from YAML
(``shared/config/scheduling.py``, ``shared/config/notifications.py``).
Store- and job-level overrides live in the database (``utils/db/``:
``stores``, ``searches.schedule_interval_seconds``,
``store_notification_rules``, ``job_notification_rules``) so the API can
edit and persist them live. See docs/CONFIGURATION.md.
"""

from __future__ import annotations

from dataclasses import dataclass
import logging
import threading
from typing import Optional

from shared.config.notifications import NotificationDefaults, load_notification_defaults
from shared.config.scheduling import CheckTimes, SchedulingDefaults, load_scheduling_defaults
from utils.db import PersistenceBackend, get_persistence_backend

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ResolvedNotificationRule:
    """The notification rule that applies to one (store, job, event_type)."""

    mode: str
    threshold_percent: Optional[float]
    channel_kind: str
    channel_config: Optional[dict]


class SettingsResolver:
    """Resolves the system -> store -> job config override hierarchy.

    Precedence (most specific wins): job DB override > store DB override >
    system YAML default. Results are cached in-process for the resolver's
    lifetime; any code that writes a store/job override must call
    `invalidate_store`/`invalidate_job` afterwards so the next read picks it
    up.
    """

    def __init__(
        self,
        *,
        backend: PersistenceBackend | None = None,
        scheduling_defaults: SchedulingDefaults | None = None,
        notification_defaults: NotificationDefaults | None = None,
    ) -> None:
        self._backend_override = backend
        self._scheduling_defaults = scheduling_defaults or load_scheduling_defaults()
        self._notification_defaults = notification_defaults or load_notification_defaults()
        self._lock = threading.RLock()
        self._schedule_cache: dict[tuple[str, Optional[int]], tuple[float, CheckTimes | None]] = {}
        self._rule_cache: dict[tuple[str, Optional[int], str], ResolvedNotificationRule] = {}

    def _backend(self) -> PersistenceBackend | None:
        if self._backend_override is not None:
            return self._backend_override
        try:
            return get_persistence_backend()
        except RuntimeError as exc:
            # Store/job overrides are an optional enhancement on top of the
            # mandatory system YAML defaults; an unreachable or misconfigured
            # database just means no override applies, not a hard failure
            # here — but still worth a log line since it silently masks every
            # store/job override until the backend is fixed.
            logger.warning("No persistence backend for settings overrides: %s", exc)
            return None

    # ------------------------------------------------------------------
    # Scheduling
    # ------------------------------------------------------------------

    def get_schedule_interval(self, store_key: str, search_id: int | None = None) -> float:
        """Return the interval in seconds; with check times, the average one."""
        return self._schedule(store_key, search_id)[0]

    def get_check_times(self, store_key: str, search_id: int | None = None) -> CheckTimes | None:
        """Return the check times in effect.

        Args:
            store_key: Store to resolve.
            search_id: Job to resolve, or ``None`` for the store level.

        Returns:
            The store's check times, or ``None`` when a job or store override
            exists or the store is configured with an interval.
        """
        return self._schedule(store_key, search_id)[1]

    def _schedule(self, store_key: str, search_id: int | None) -> tuple[float, CheckTimes | None]:
        cache_key = (store_key, search_id)
        with self._lock:
            cached = self._schedule_cache.get(cache_key)
            if cached is not None:
                return cached

        resolved = self._resolve_schedule(store_key, search_id)

        with self._lock:
            self._schedule_cache[cache_key] = resolved
        return resolved

    def _resolve_schedule(
        self, store_key: str, search_id: int | None
    ) -> tuple[float, CheckTimes | None]:
        backend = self._backend()
        if backend is not None:
            if search_id is not None:
                job_override = backend.get_job_schedule(search_id)
                if job_override is not None:
                    return float(job_override), None
            store = backend.get_store(store_key)
            if store is not None and store.schedule_interval_seconds is not None:
                return float(store.schedule_interval_seconds), None
        defaults = self._scheduling_defaults
        return defaults.for_store(store_key), defaults.check_times_for(store_key)

    # ------------------------------------------------------------------
    # Notifications
    # ------------------------------------------------------------------

    def get_notification_rule(
        self, store_key: str, search_id: int | None, event_type: str
    ) -> ResolvedNotificationRule:
        cache_key = (store_key, search_id, event_type)
        with self._lock:
            cached = self._rule_cache.get(cache_key)
            if cached is not None:
                return cached

        resolved = self._resolve_notification_rule(store_key, search_id, event_type)

        with self._lock:
            self._rule_cache[cache_key] = resolved
        return resolved

    def _resolve_notification_rule(
        self, store_key: str, search_id: int | None, event_type: str
    ) -> ResolvedNotificationRule:
        backend = self._backend()
        if backend is not None:
            if search_id is not None:
                for rule in backend.list_job_notification_rules(search_id):
                    if rule.event_type == event_type and rule.is_enabled:
                        return ResolvedNotificationRule(
                            mode=rule.mode,
                            threshold_percent=rule.threshold_percent,
                            channel_kind=rule.channel_kind,
                            channel_config=rule.channel_config,
                        )
            for rule in backend.list_store_notification_rules(store_key):
                if rule.event_type == event_type and rule.is_enabled:
                    return ResolvedNotificationRule(
                        mode=rule.mode,
                        threshold_percent=rule.threshold_percent,
                        channel_kind=rule.channel_kind,
                        channel_config=rule.channel_config,
                    )

        default = self._notification_defaults.for_event(event_type)
        return ResolvedNotificationRule(
            mode=default.mode,
            threshold_percent=default.threshold_percent,
            channel_kind="telegram",
            channel_config=None,
        )

    # ------------------------------------------------------------------
    # Cache invalidation (call after writing a store/job override)
    # ------------------------------------------------------------------

    def invalidate_store(self, store_key: str) -> None:
        with self._lock:
            self._schedule_cache = {
                key: value for key, value in self._schedule_cache.items() if key[0] != store_key
            }
            self._rule_cache = {
                key: value for key, value in self._rule_cache.items() if key[0] != store_key
            }

    def invalidate_job(self, search_id: int) -> None:
        with self._lock:
            self._schedule_cache = {
                key: value for key, value in self._schedule_cache.items() if key[1] != search_id
            }
            self._rule_cache = {
                key: value for key, value in self._rule_cache.items() if key[1] != search_id
            }


_RESOLVER_LOCK = threading.RLock()
_RESOLVER: SettingsResolver | None = None


def get_settings_resolver() -> SettingsResolver:
    """Return the process-wide :class:`SettingsResolver` singleton."""
    global _RESOLVER
    with _RESOLVER_LOCK:
        if _RESOLVER is None:
            _RESOLVER = SettingsResolver()
        return _RESOLVER


def set_settings_resolver(resolver: SettingsResolver | None) -> None:
    """Explicitly set (or clear) the process-wide resolver singleton. Used by tests."""
    global _RESOLVER
    with _RESOLVER_LOCK:
        _RESOLVER = resolver
