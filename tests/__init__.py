"""Offline test suite.

Importing this package pins persistence to a throwaway in-memory SQLite database
before any test module loads. Without it, code that falls back to
``get_persistence_backend()`` would use the ``DB_*`` settings of the Dev Container
and write test rows into the real MariaDB database.
"""

import os

os.environ["PERSISTENCE_BACKEND"] = "sqlite"
os.environ["SQLITE_DB_PATH"] = ":memory:"
