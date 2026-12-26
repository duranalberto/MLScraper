"""SQLite implementation of :class:`utils.db.models.PersistenceBackend`.

Used as an explicit ``PERSISTENCE_BACKEND=sqlite`` production option and as
the deterministic in-memory test double for the full persistence contract.
"""

from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
import sqlite3
import threading
from typing import Any, Iterator

from .dialect import SQLiteDialect
from .models import SearchRecord, _json_dumps_compact, row_to_search_record
from .relational_backend import RelationalPersistenceBackend
from .schema import SQLITE_SCHEMA_DDL, normalize_provider_key


class SQLitePersistenceBackend(RelationalPersistenceBackend):
    """Relational SQLite implementation of :class:`PersistenceBackend`.

    Mirrors the exact 12-table schema and atomic Compare-And-Swap semantics of
    :class:`~utils.db.mysql_backend.MySQLPersistenceBackend` for deterministic
    in-memory or file-backed testing and local environments where a MySQL
    daemon is not running.
    """

    def __init__(self, database_path: str | Path = ":memory:") -> None:
        self.database_path = str(database_path)
        self._dialect = SQLiteDialect()
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(self.database_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._schema_ensured = False

    def close(self) -> None:
        """Close the underlying SQLite connection."""
        with self._lock:
            self._conn.close()

    @contextmanager
    def _transaction(self) -> Iterator[sqlite3.Cursor]:
        with self._lock:
            cursor = self._conn.cursor()
            try:
                yield cursor
                self._conn.commit()
            except Exception:
                self._conn.rollback()
                raise
            finally:
                cursor.close()

    def ensure_schema(self) -> None:
        with self._lock:
            if self._schema_ensured:
                return
            with self._transaction() as cursor:
                for ddl in SQLITE_SCHEMA_DDL:
                    cursor.execute(ddl)
                cursor.execute("PRAGMA table_info(searches)")
                existing_cols = {row[1] for row in cursor.fetchall()}
                if "schedule_interval_seconds" not in existing_cols:
                    cursor.execute(
                        "ALTER TABLE searches ADD COLUMN schedule_interval_seconds INTEGER DEFAULT NULL"
                    )
                cursor.execute("PRAGMA table_info(articles)")
                existing_article_cols = {row[1] for row in cursor.fetchall()}
                if "preview_image_url" not in existing_article_cols:
                    cursor.execute(
                        "ALTER TABLE articles ADD COLUMN preview_image_url TEXT DEFAULT NULL"
                    )
                    cursor.execute(
                        "ALTER TABLE articles ADD COLUMN preview_checked_at TEXT DEFAULT NULL"
                    )
            self._schema_ensured = True

    def upsert_search(
        self,
        *,
        provider: str,
        job_id: str,
        storage_path: str,
        is_enabled: bool = True,
        query_text: str | None = None,
        resolved_url: str | None = None,
        filter_config: dict[str, Any] | None = None,
    ) -> SearchRecord:
        """Insert or update a search via an explicit select-then-branch.

        ``searches`` has two independent unique constraints
        (``(provider, job_id)`` and ``storage_path``); SQLite's
        ``ON CONFLICT(columns)`` can only target one, so this can't be a
        single upsert statement the way MySQL's can — see
        :mod:`utils.db.relational_backend` for why.
        """
        self.ensure_schema()
        provider_key = normalize_provider_key(provider)
        filter_json = _json_dumps_compact(filter_config)
        enabled_int = 1 if is_enabled else 0

        with self._transaction() as cursor:
            cursor.execute(
                """
                SELECT * FROM searches
                WHERE storage_path = ? OR (provider = ? AND job_id = ?)
                LIMIT 1
                """,
                (storage_path, provider_key, job_id),
            )
            existing = cursor.fetchone()
            if existing is None:
                cursor.execute(
                    """
                    INSERT INTO searches (
                        provider, job_id, storage_path, is_enabled, is_first_run,
                        query_text, resolved_url, filter_config
                    )
                    VALUES (?, ?, ?, ?, 1, ?, ?, ?)
                    """,
                    (
                        provider_key,
                        job_id,
                        storage_path,
                        enabled_int,
                        query_text,
                        resolved_url,
                        filter_json,
                    ),
                )
            else:
                cursor.execute(
                    """
                    UPDATE searches
                    SET provider = ?,
                        job_id = ?,
                        storage_path = ?,
                        is_enabled = ?,
                        query_text = COALESCE(?, query_text),
                        resolved_url = COALESCE(?, resolved_url),
                        filter_config = COALESCE(?, filter_config)
                    WHERE id = ?
                    """,
                    (
                        provider_key,
                        job_id,
                        storage_path,
                        enabled_int,
                        query_text,
                        resolved_url,
                        filter_json,
                        int(existing["id"]),
                    ),
                )

            cursor.execute(
                """
                SELECT * FROM searches
                WHERE storage_path = ? OR (provider = ? AND job_id = ?)
                LIMIT 1
                """,
                (storage_path, provider_key, job_id),
            )
            row = cursor.fetchone()
            assert row is not None
            return row_to_search_record(dict(row))
