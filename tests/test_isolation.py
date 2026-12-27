"""Guard that the test suite can never reach the configured operational database."""

from __future__ import annotations

import socket
import unittest

from utils.db import (
    SQLitePersistenceBackend,
    get_persistence_backend,
    set_persistence_backend,
)
from utils.db.models import DatabaseConfig


class DatabaseIsolationTests(unittest.TestCase):
    """The implicit persistence fallback must stay in memory during tests."""

    def setUp(self) -> None:
        set_persistence_backend(None)
        self.addCleanup(set_persistence_backend, None)

    def test_environment_selects_sqlite(self) -> None:
        self.assertEqual(DatabaseConfig.from_env().backend, "sqlite")

    def test_fallback_backend_is_in_memory_sqlite(self) -> None:
        backend = get_persistence_backend()

        self.assertIsInstance(backend, SQLitePersistenceBackend)
        self.assertEqual(str(getattr(backend, "database_path")), ":memory:")

    def test_connections_beyond_this_machine_are_refused(self) -> None:
        # 192.0.2.1 is reserved for documentation and never routed.
        with self.assertRaisesRegex(OSError, "must not reach the network"):
            socket.create_connection(("192.0.2.1", 80), timeout=0.1)
        with self.assertRaisesRegex(OSError, "must not reach the network"):
            socket.getaddrinfo("example.invalid", 443)


if __name__ == "__main__":
    unittest.main()
