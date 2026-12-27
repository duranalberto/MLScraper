"""Store endpoints: list stores, store detail, store-level settings override.

Maps to the website's home page (store list) and store page.
"""

from __future__ import annotations

from datetime import datetime, timezone
from math import ceil
from time import time
from typing import Any

from fastapi import APIRouter, HTTPException

from scraper.api.deps import check_time_fields, ensure_store_seeded, require_backend
from scraper.api.schemas import (
    NOTIFICATION_EVENT_TYPES,
    NotificationRuleOut,
    SettingsIn,
    StoreDetailOut,
    StoreOut,
)
from shared.settings.resolver import get_settings_resolver
from shared.stores import STORE_DISPLAY_NAMES
from utils.db import PersistenceBackend

router = APIRouter(prefix="/api/stores", tags=["stores"])


def _notification_rules_out(store_key: str) -> list[NotificationRuleOut]:
    resolver = get_settings_resolver()
    return [
        NotificationRuleOut(
            event_type=event_type,
            mode=rule.mode,
            threshold_percent=rule.threshold_percent,
            channel_kind=rule.channel_kind,
            channel_config=rule.channel_config,
        )
        for event_type in NOTIFICATION_EVENT_TYPES
        for rule in (resolver.get_notification_rule(store_key, None, event_type),)
    ]


def _health_fields(backend: PersistenceBackend, store_key: str) -> dict[str, Any]:
    """Return the job count and health fields shared by the list and the detail.

    Args:
        backend: Persistence backend holding the searches and cooldowns.
        store_key: Store being described.

    Returns:
        The ``job_count``, ``enabled_job_count``, ``blocked_job_count``,
        ``incomplete_job_count``, ``last_checked_at``, ``paused_until`` and
        ``pause_covers_all`` fields.
    """
    searches = backend.list_searches_by_provider(store_key)
    enabled = [search for search in searches if search.is_enabled]
    now = time()
    # Active pause ends in whole seconds, rounded up so none appears to end early.
    pauses = {
        row.search_id: ceil(row.blocked_until_epoch)
        for row in backend.list_block_cooldowns(store_key)
        if row.blocked_until_epoch > now
    }
    store_end = pauses.get(0, 0)
    search_ends = [max(pauses.get(search.id, 0), store_end) for search in enabled]
    paused_until = max([store_end, *search_ends])
    covers_all = False
    if paused_until:
        # One second of slack: rows refused in one cycle can straddle a second.
        covers_all = all(end >= paused_until - 1 for end in search_ends)
    return {
        "job_count": len(searches),
        "enabled_job_count": len(enabled),
        "blocked_job_count": sum(search.last_status == "blocked" for search in enabled),
        # The scraper counts a repeated page as served.
        "incomplete_job_count": sum(
            search.last_status == "incomplete" and search.blocked_reason != "repeated_page"
            for search in enabled
        ),
        "last_checked_at": max(
            (search.last_synced_at for search in enabled if search.last_synced_at), default=None
        ),
        "paused_until": (
            datetime.fromtimestamp(paused_until, timezone.utc).isoformat() if paused_until else None
        ),
        "pause_covers_all": covers_all,
    }


@router.get("", response_model=list[StoreOut])
def list_stores() -> list[StoreOut]:
    backend = require_backend()
    resolver = get_settings_resolver()
    out: list[StoreOut] = []
    for store_key, display_name in STORE_DISPLAY_NAMES.items():
        ensure_store_seeded(backend, store_key)
        store = backend.get_store(store_key)
        assert store is not None
        out.append(
            StoreOut(
                store_key=store_key,
                display_name=display_name,
                is_enabled=store.is_enabled,
                resolved_schedule_interval_seconds=resolver.get_schedule_interval(store_key),
                **check_time_fields(store_key),
                **_health_fields(backend, store_key),
            )
        )
    return out


@router.get("/{store_key}", response_model=StoreDetailOut)
def get_store(store_key: str) -> StoreDetailOut:
    backend = require_backend()
    ensure_store_seeded(backend, store_key)
    store = backend.get_store(store_key)
    assert store is not None
    resolver = get_settings_resolver()
    return StoreDetailOut(
        store_key=store_key,
        display_name=store.display_name,
        is_enabled=store.is_enabled,
        resolved_schedule_interval_seconds=resolver.get_schedule_interval(store_key),
        **check_time_fields(store_key),
        **_health_fields(backend, store_key),
        schedule_interval_seconds_override=store.schedule_interval_seconds,
        notification_rules=_notification_rules_out(store_key),
    )


@router.patch("/{store_key}/settings", response_model=StoreDetailOut)
def update_store_settings(store_key: str, payload: SettingsIn) -> StoreDetailOut:
    backend = require_backend()
    ensure_store_seeded(backend, store_key)
    resolver = get_settings_resolver()

    if "schedule_interval_seconds" in payload.model_fields_set:
        backend.set_store_schedule(store_key, payload.schedule_interval_seconds)

    if payload.notification_rules is not None:
        for rule in payload.notification_rules:
            if rule.event_type not in NOTIFICATION_EVENT_TYPES:
                raise HTTPException(
                    status_code=400, detail=f"Unknown event_type '{rule.event_type}'."
                )
            backend.upsert_store_notification_rule(
                store_key,
                rule.event_type,
                mode=rule.mode,
                threshold_percent=rule.threshold_percent,
                channel_kind=rule.channel_kind,
                channel_config=rule.channel_config,
                is_enabled=rule.is_enabled,
            )

    resolver.invalidate_store(store_key)
    return get_store(store_key)
