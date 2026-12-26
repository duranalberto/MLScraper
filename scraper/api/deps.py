"""Shared FastAPI dependencies for the stores/jobs/articles API."""

from __future__ import annotations

from typing import Any

from fastapi import HTTPException

from shared.settings.resolver import get_settings_resolver
from shared.stores import display_name_for
from utils.db import PersistenceBackend, get_persistence_backend


def require_backend() -> PersistenceBackend:
    """Return the active persistence backend, or 503 when none is reachable.

    The system -> store -> job override hierarchy needs a database to store
    store/job overrides, so every endpoint beyond ``/health`` requires one.
    """
    try:
        return get_persistence_backend()
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


def ensure_store_seeded(backend: PersistenceBackend, store_key: str) -> None:
    """Make sure ``store_key`` has a ``stores`` row before reading/writing its settings."""
    if backend.get_store(store_key) is None:
        backend.upsert_store(store_key, display_name=display_name_for(store_key))


def check_time_fields(store_key: str, search_id: int | None = None) -> dict[str, Any]:
    """Return the ``check_times``/``check_timezone`` response fields.

    Args:
        store_key: Store being described.
        search_id: Job being described, or ``None`` for the store itself.

    Returns:
        Both fields, ``None`` while an interval is in effect.
    """
    times = get_settings_resolver().get_check_times(store_key, search_id)
    return {
        "check_times": times.labels if times else None,
        "check_timezone": times.timezone if times else None,
    }
