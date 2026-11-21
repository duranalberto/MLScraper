"""Process-wide active :class:`PersistenceBackend` resolution and selection.

Resolves ``PERSISTENCE_BACKEND`` (``mysql`` / ``sqlite`` / ``auto``) into the
single active backend instance the rest of the app reads through
:func:`get_persistence_backend`, and bridges synchronous backend calls onto
the asyncio event loop via :func:`run_db_async`.

A database is mandatory: there is no file-based fallback.
:func:`get_persistence_backend` always returns a working backend or raises.
A few best-effort callers (notification-event dedup, the Liverpool URL cache)
only want an *already active* backend and are fine operating without one
rather than forcing a new connection — those call :func:`get_active_backend`
instead, which returns ``None`` rather than initializing or raising.
"""

from __future__ import annotations

import asyncio
import os
import threading
from typing import Any

from .models import DatabaseConfig, PersistenceBackend
from .mysql_backend import MySQLPersistenceBackend
from .sqlite_backend import SQLitePersistenceBackend

_ACTIVE_BACKEND: PersistenceBackend | None = None
_BACKEND_LOCK = threading.RLock()
_UNSUPPORTED_BACKEND_VALUES = ("json", "file", "none", "disabled")


def set_persistence_backend(backend: PersistenceBackend | None) -> None:
    """Explicitly override the active :class:`PersistenceBackend` (or ``None`` to clear it)."""
    global _ACTIVE_BACKEND
    with _BACKEND_LOCK:
        _ACTIVE_BACKEND = backend


def get_active_backend() -> PersistenceBackend | None:
    """Return the active :class:`PersistenceBackend` if one is already initialized.

    Never initializes a new connection and never raises; a caller that is
    fine operating without a backend (best-effort caching, dedup lookups)
    uses this instead of :func:`get_persistence_backend`.
    """
    with _BACKEND_LOCK:
        return _ACTIVE_BACKEND


def get_persistence_backend() -> PersistenceBackend:
    """Return the active :class:`PersistenceBackend`, initializing one if needed.

    Raises :class:`RuntimeError` if none is configured or reachable.
    """
    global _ACTIVE_BACKEND
    with _BACKEND_LOCK:
        if _ACTIVE_BACKEND is not None:
            return _ACTIVE_BACKEND

        cfg = DatabaseConfig.from_env()
        if cfg.backend in _UNSUPPORTED_BACKEND_VALUES:
            raise RuntimeError(
                f"PERSISTENCE_BACKEND={cfg.backend!r} disables persistence, which MLScraper "
                "requires; set it to 'mysql', 'sqlite', or 'auto'."
            )
        if cfg.backend == "sqlite":
            sqlite_path = os.environ.get("SQLITE_DB_PATH", ":memory:")
            _ACTIVE_BACKEND = SQLitePersistenceBackend(sqlite_path)
            _ACTIVE_BACKEND.ensure_schema()
            return _ACTIVE_BACKEND

        mysql_backend = MySQLPersistenceBackend(cfg)
        if cfg.backend == "mysql":
            mysql_backend.ensure_schema()
            _ACTIVE_BACKEND = mysql_backend
            return _ACTIVE_BACKEND

        # "auto": a database is mandatory, so require MySQL to be reachable.
        if mysql_backend.ping():
            mysql_backend.ensure_schema()
            _ACTIVE_BACKEND = mysql_backend
            return _ACTIVE_BACKEND
        raise RuntimeError(
            "No persistence backend is reachable (PERSISTENCE_BACKEND=auto could not reach "
            "MySQL). Set DB_HOST/DB_PORT/DB_USER/DB_PASSWORD/DB_NAME for MySQL, or set "
            "PERSISTENCE_BACKEND=sqlite for a local/test database — see docs/CONFIGURATION.md."
        )


async def run_db_async(fn: Any, *args: Any, **kwargs: Any) -> Any:
    """Execute a synchronous database callable on the default thread-pool executor."""
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, lambda: fn(*args, **kwargs))
