"""Per-article-identifier thread and asyncio lock registry.

Pulled out of :class:`shared.articles.catalog.ProviderCatalog`, which held
these two lazily-created lock dicts directly. The registry's own creation
lock only ever guards the lazy get-or-create of a lock *object*; it is
released before the returned lock is ever acquired, so giving it a lock of
its own (rather than reusing the catalog's) changes nothing about ordering
or reentrancy.
"""

from __future__ import annotations

import asyncio
import threading


class ArticleLockRegistry:
    """Lazily creates and caches one thread lock and one asyncio lock per identifier."""

    def __init__(self) -> None:
        self._thread_locks: dict[str, threading.RLock] = {}
        self._async_locks: dict[str, asyncio.Lock] = {}
        self._creation_lock = threading.RLock()

    def thread_lock(self, identifier: str) -> threading.RLock:
        """Return the per-article :class:`threading.RLock` for ``identifier``."""
        with self._creation_lock:
            lock = self._thread_locks.get(identifier)
            if lock is None:
                lock = threading.RLock()
                self._thread_locks[identifier] = lock
            return lock

    def async_lock(self, identifier: str) -> asyncio.Lock:
        """Return the per-article :class:`asyncio.Lock` for ``identifier``."""
        with self._creation_lock:
            lock = self._async_locks.get(identifier)
            if lock is None:
                lock = asyncio.Lock()
                self._async_locks[identifier] = lock
            return lock
