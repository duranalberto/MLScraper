"""MySQL / MariaDB implementation of :class:`utils.db.models.PersistenceBackend`."""

from __future__ import annotations

from contextlib import contextmanager
import threading
from typing import Any, Iterator

import pymysql
from pymysql.cursors import DictCursor

from .dialect import MySQLDialect
from .models import DatabaseConfig, SearchRecord, _json_dumps_compact, row_to_search_record
from .relational_backend import RelationalPersistenceBackend
from .schema import MYSQL_SCHEMA_DDL, normalize_provider_key


class MySQLPersistenceBackend(RelationalPersistenceBackend):
    """MySQL / MariaDB implementation of :class:`PersistenceBackend` using PyMySQL."""

    def __init__(self, config: DatabaseConfig | None = None) -> None:
        self.config = config or DatabaseConfig.from_env()
        self._dialect = MySQLDialect()
        self._schema_ensured = False
        self._lock = threading.RLock()

    def _connect(self) -> pymysql.connections.Connection:
        return pymysql.connect(
            host=self.config.host,
            port=self.config.port,
            user=self.config.user,
            password=self.config.password,
            database=self.config.database,
            charset="utf8mb4",
            cursorclass=DictCursor,
            autocommit=False,
            connect_timeout=5,
            read_timeout=30,
            write_timeout=30,
        )

    @contextmanager
    def _transaction(self) -> Iterator[Any]:
        conn = self._connect()
        try:
            with conn.cursor() as cursor:
                yield cursor
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def ping(self) -> bool:
        """Return ``True`` when the MySQL server is reachable."""
        try:
            conn = self._connect()
            conn.close()
            return True
        except Exception:
            return False

    def ensure_schema(self) -> None:
        """Create all 8 relational tables if they do not exist and upgrade column widths if needed."""
        with self._lock:
            if self._schema_ensured:
                return
            with self._transaction() as cursor:
                for ddl in MYSQL_SCHEMA_DDL:
                    cursor.execute(ddl)
                # Ensure legacy VARCHAR(128) identifier column is widened to VARCHAR(2048)
                cursor.execute("""
                    SELECT CHARACTER_MAXIMUM_LENGTH
                    FROM information_schema.COLUMNS
                    WHERE TABLE_SCHEMA = DATABASE()
                      AND TABLE_NAME = 'articles'
                      AND COLUMN_NAME = 'identifier'
                    """)
                col_info = cursor.fetchone()
                if (
                    isinstance(col_info, dict)
                    and col_info.get("CHARACTER_MAXIMUM_LENGTH") is not None
                    and int(col_info["CHARACTER_MAXIMUM_LENGTH"]) < 2048
                ):
                    cursor.execute(
                        "ALTER TABLE articles DROP INDEX uk_articles_provider_identifier"
                    )
                    cursor.execute("""
                        ALTER TABLE articles
                        MODIFY COLUMN identifier VARCHAR(2048) NOT NULL,
                        MODIFY COLUMN price DECIMAL(16, 2) NOT NULL DEFAULT 0.00,
                        MODIFY COLUMN initial_price DECIMAL(16, 2) NOT NULL DEFAULT 0.00,
                        MODIFY COLUMN lowest_price DECIMAL(16, 2) NOT NULL DEFAULT 0.00,
                        MODIFY COLUMN highest_price DECIMAL(16, 2) NOT NULL DEFAULT 0.00,
                        ADD UNIQUE KEY uk_articles_provider_identifier (provider, identifier(512))
                        """)
                    cursor.execute(
                        "ALTER TABLE article_history MODIFY COLUMN price DECIMAL(16, 2) DEFAULT NULL"
                    )
                # Ensure the job-level schedule override column exists on upgrades.
                cursor.execute("""
                    SELECT COLUMN_NAME
                    FROM information_schema.COLUMNS
                    WHERE TABLE_SCHEMA = DATABASE()
                      AND TABLE_NAME = 'searches'
                      AND COLUMN_NAME = 'schedule_interval_seconds'
                    """)
                if cursor.fetchone() is None:
                    cursor.execute(
                        "ALTER TABLE searches ADD COLUMN schedule_interval_seconds INT DEFAULT NULL "
                        "COMMENT 'Job-level override; NULL inherits store/system default'"
                    )
                # Ensure the Open Graph preview image cache columns exist on upgrades.
                cursor.execute("""
                    SELECT COLUMN_NAME
                    FROM information_schema.COLUMNS
                    WHERE TABLE_SCHEMA = DATABASE()
                      AND TABLE_NAME = 'articles'
                      AND COLUMN_NAME = 'preview_image_url'
                    """)
                if cursor.fetchone() is None:
                    cursor.execute(
                        "ALTER TABLE articles ADD COLUMN preview_image_url TEXT DEFAULT NULL "
                        "COMMENT 'Resolved og:image/twitter:image URL, NULL if unresolved'"
                    )
                    cursor.execute(
                        "ALTER TABLE articles ADD COLUMN preview_checked_at VARCHAR(64) DEFAULT NULL "
                        "COMMENT 'Timestamp of the last preview image resolution attempt'"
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
        """Insert or update a search in one atomic statement.

        ``searches`` has two independent unique constraints
        (``(provider, job_id)`` and ``storage_path``), which MySQL's
        engine-wide ``ON DUPLICATE KEY UPDATE`` handles regardless of which
        one a conflict hits. SQLite's ``ON CONFLICT(columns)`` can only
        target one constraint, so it cannot share this statement — see
        :mod:`utils.db.relational_backend` for why.
        """
        self.ensure_schema()
        provider_key = normalize_provider_key(provider)
        filter_json = _json_dumps_compact(filter_config)
        enabled_int = 1 if is_enabled else 0

        with self._transaction() as cursor:
            cursor.execute(
                """
                INSERT INTO searches (
                    provider, job_id, storage_path, is_enabled, is_first_run,
                    query_text, resolved_url, filter_config
                )
                VALUES (%s, %s, %s, %s, 1, %s, %s, %s)
                ON DUPLICATE KEY UPDATE
                    id = LAST_INSERT_ID(id),
                    provider = VALUES(provider),
                    job_id = VALUES(job_id),
                    storage_path = VALUES(storage_path),
                    is_enabled = VALUES(is_enabled),
                    query_text = COALESCE(VALUES(query_text), query_text),
                    resolved_url = COALESCE(VALUES(resolved_url), resolved_url),
                    filter_config = COALESCE(VALUES(filter_config), filter_config)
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
            cursor.execute(
                "SELECT * FROM searches WHERE storage_path = %s OR (provider = %s AND job_id = %s) LIMIT 1",
                (storage_path, provider_key, job_id),
            )
            row = cursor.fetchone()
            assert row is not None
            return row_to_search_record(dict(row))
