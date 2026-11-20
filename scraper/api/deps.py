"""Shared FastAPI dependencies for the stores/jobs/articles API."""

from __future__ import annotations

from fastapi import HTTPException

from shared.stores import display_name_for
from utils.db import PersistenceBackend, get_persistence_backend


def require_backend() -> PersistenceBackend:
    """Return the active persistence backend, or 503 when none is configured.

    The system -> store -> job override hierarchy needs a database to store
    store/job overrides, so every endpoint beyond ``/health`` requires one.
    """
    backend = get_persistence_backend()
    if backend is None:
        raise HTTPException(
            status_code=503,
            detail=(
                "A database persistence backend is required for this endpoint. "
                "Set PERSISTENCE_BACKEND=mysql or sqlite and the DB_* environment "
                "variables, see docs/CONFIGURATION.md."
            ),
        )
    return backend


def ensure_store_seeded(backend: PersistenceBackend, store_key: str) -> None:
    """Make sure ``store_key`` has a ``stores`` row before reading/writing its settings."""
    if backend.get_store(store_key) is None:
        backend.upsert_store(store_key, display_name=display_name_for(store_key))
