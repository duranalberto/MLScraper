"""Guard that the test suite can never reach the configured operational database."""

from __future__ import annotations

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


if __name__ == "__main__":
    unittest.main()
