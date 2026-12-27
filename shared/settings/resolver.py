"""Resolves the system -> store -> job config override hierarchy.

A job's schedule can also come from its ``jobs.yaml`` rule, which the scraper
registers with :meth:`SettingsResolver.set_job_rule`. The store is the floor.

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

from shared.config.job_rules import JobRule
from shared.config.notifications import NotificationDefaults, load_notification_defaults
from shared.config.scheduling import (
    CheckTimes,
    Schedule,
    SchedulingDefaults,
    every_nth,
    is_faster,
    load_scheduling_defaults,
)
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

    Notification rules: job DB override > store DB override > system YAML
    default. A job's schedule: job DB override > ``overrides.schedule`` >
    importance level > store, where the store's is its DB override or the YAML
    default. A job value faster than the store is not used.

    Results are cached in-process for the resolver's lifetime; any code that
    writes a store/job override must call `invalidate_store`/`invalidate_job`
    afterwards so the next read picks it up.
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
        self._job_rules: dict[int, JobRule] = {}
        # Per job, the schedule sources that were faster than the store.
        self._broken: dict[int, set[str]] = {}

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

    def set_job_rule(self, search_id: int, rule: JobRule) -> None:
        """Register a job's ``jobs.yaml`` rule.

        Args:
            search_id: Job the rule belongs to.
            rule: Parsed rule of the job.
        """
        with self._lock:
            self._job_rules[search_id] = rule
        self.invalidate_job(search_id)

    def get_job_importance(self, search_id: int) -> str | None:
        """Return the job's importance level name, or ``None`` without one."""
        rule = self._job_rules.get(search_id)
        return None if rule is None else rule.importance

    def get_schedule_interval(self, store_key: str, search_id: int | None = None) -> float:
        """Return the interval in seconds; with check times, the average one."""
        return self._schedule(store_key, search_id)[0]

    def get_check_times(self, store_key: str, search_id: int | None = None) -> CheckTimes | None:
        """Return the check times in effect.

        Args:
            store_key: Store to resolve.
            search_id: Job to resolve, or ``None`` for the store level.

        Returns:
            The job's share of the store's check times or its own times, or
            ``None`` when an interval applies.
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
        row = None if backend is None else backend.get_store(store_key)
        defaults = self._scheduling_defaults
        store: Schedule = defaults.check_times_for(store_key) or defaults.for_store(store_key)
        if row is not None and row.schedule_interval_seconds is not None:
            store = float(row.schedule_interval_seconds)

        schedule = (
            store if search_id is None else self._job_schedule(backend, store_key, search_id, store)
        )
        if isinstance(schedule, CheckTimes):
            return 86400 / len(schedule.times), schedule
        return schedule, None

    def _job_schedule(
        self,
        backend: PersistenceBackend | None,
        store_key: str,
        search_id: int,
        store: Schedule,
    ) -> Schedule:
        """Apply the job's Settings interval and rule, never faster than ``store``."""
        saved = None if backend is None else backend.get_job_schedule(search_id)
        rule = self._job_rules.get(search_id)
        own = None if rule is None else rule.schedule

        broken: dict[str, str] = {}
        if saved is not None and is_faster(float(saved), store):
            broken["Settings page interval"] = f"{saved} s is faster than the store; ignoring it."
            saved = None
        if own is not None and is_faster(own, store):
            text = ", ".join(own.labels) if isinstance(own, CheckTimes) else f"{own:g} s"
            broken["overrides.schedule"] = (
                f"{text} is faster than the store; using the store value."
            )
            own = store
        self._warn_broken(backend, store_key, search_id, broken)

        if saved is not None:
            return float(saved)
        if own is not None:
            return own
        return store if rule is None else every_nth(store, rule.check_every)

    def _warn_broken(
        self,
        backend: PersistenceBackend | None,
        store_key: str,
        search_id: int,
        broken: dict[str, str],
    ) -> None:
        """Log the sources that were not already broken the last time."""
        with self._lock:
            new = [source for source in broken if source not in self._broken.get(search_id, ())]
        if new:
            record = None if backend is None else backend.get_search(search_id)
            name = search_id if record is None else record.job_id
        with self._lock:
            self._broken[search_id] = set(broken)
        for source in new:
            logger.warning("Job %r (store %r): %s %s", name, store_key, source, broken[source])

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
