from __future__ import annotations

from contextlib import contextmanager
from typing import Iterator

from shared.articles.catalog import reset_provider_catalogs
from utils.db import SQLitePersistenceBackend, set_persistence_backend


@contextmanager
def empty_article_storage() -> Iterator[None]:
    """Give Motor construction a fresh, empty in-memory SQLite backend.

    A database is mandatory (see ``utils/db/registry.py``), so tests that
    build a real provider ``Motor`` need *some* active backend rather than
    local data on disk. A throwaway ``:memory:`` SQLite database gives the
    same "starts with nothing" guarantee the old JSON-file mock gave, without
    touching the filesystem or a real MySQL server.
    """
    backend = SQLitePersistenceBackend(":memory:")
    backend.ensure_schema()
    set_persistence_backend(backend)
    try:
        yield
    finally:
        # Clear the *global* lookaside so the next test starts fresh. Don't
        # close `backend` here: a motor constructed inside this block keeps
        # its own direct reference and may still use it after the block exits
        # (e.g. `await motor.scrape(...)` called outside the `with`).
        set_persistence_backend(None)
        reset_provider_catalogs()
