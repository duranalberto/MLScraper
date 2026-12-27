"""Shared relational persistence logic for the MySQL and SQLite backends.

Every :class:`PersistenceBackend` method whose SQL can be written once and
parameterized by a small :class:`~utils.db.dialect.SqlDialect` lives here, so
the business rules (Compare-And-Swap semantics, keyset pagination, upsert
shapes) exist in exactly one place instead of two drifting copies.

Two methods are deliberately **not** here, and stay backend-specific on
:class:`utils.db.mysql_backend.MySQLPersistenceBackend` and
:class:`utils.db.sqlite_backend.SQLitePersistenceBackend`:

- ``ensure_schema``: DDL and schema-upgrade checks are inherently
  dialect-specific (``information_schema`` vs ``PRAGMA table_info``).
- ``upsert_search``: the ``searches`` table has *two* independent unique
  constraints (``(provider, job_id)`` and ``storage_path``). SQLite's
  ``ON CONFLICT(columns)`` can only target one constraint at a time, so a
  single upsert statement can't handle a conflict on either one the way
  MySQL's engine-wide ``ON DUPLICATE KEY UPDATE`` does. Rewriting MySQL's
  side to match (select-then-branch) would trade its atomic upsert for a
  check-then-act race window, so each backend keeps its own implementation.

Abstract requirements on subclasses: a ``self._dialect`` (:class:`SqlDialect`)
attribute, a ``self._transaction()`` context manager yielding a DB-API
cursor, and their own ``ensure_schema``/``upsert_search``.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from contextlib import AbstractContextManager
from datetime import datetime as datetime_lib
from typing import Any, Sequence

from .dialect import SqlDialect
from .models import (
    MAX_DB_HISTORY,
    BlockCooldownRecord,
    DealKind,
    NotificationEventRecord,
    NotificationRuleRecord,
    ResultsAvailability,
    ResultsSort,
    ScrapeRunRecord,
    SearchArticleState,
    SearchRecord,
    StoreRecord,
    StoreSnapshot,
    _decode_offset_cursor,
    _decode_page_cursor,
    _encode_offset_cursor,
    _encode_page_cursor,
    _json_dumps_compact,
    row_to_notification_rule_record,
    row_to_search_record,
    row_to_store_record,
)
from .schema import normalize_provider_key

# Every order ends on the article id, so ties keep the same order between pages.
_RESULTS_ORDER_BY: dict[ResultsSort, str] = {
    "recent": "sa.last_seen_at DESC, sa.article_id DESC",
    "drop": (
        "CASE WHEN prev.price > 0 AND prev.price > a.price "
        "THEN (prev.price - a.price) / prev.price ELSE 0 END DESC, a.id DESC"
    ),
    "price_asc": "a.price ASC, a.id DESC",
    "price_desc": "a.price DESC, a.id DESC",
}

# The newest history row with a price holds the price before the current one.
_PREVIOUS_PRICE_JOIN = """
    LEFT JOIN article_history prev ON prev.id = (
        SELECT MAX(h.id) FROM article_history h
        WHERE h.article_id = a.id AND h.price IS NOT NULL
    )
"""


# Per kind: the old price, the join that supplies it and the kind's own condition.
# For drops, the current price took effect at the first history row after the
# priced one (only title changes write those), else at the last update.
_DEAL_SOURCES: dict[DealKind, tuple[str, str, str]] = {
    "drops": (
        "prev.price",
        _PREVIOUS_PRICE_JOIN,
        """COALESCE(
            (SELECT h.recorded_at FROM article_history h
             WHERE h.article_id = a.id AND h.id > prev.id
             ORDER BY h.id LIMIT 1),
            a.last_updated
        ) >= {p}""",
    ),
    "lowest": ("a.highest_price", "", "a.price <= a.lowest_price"),
}

# Where an article is active in a search that is turned on.
_ACTIVE_MEMBERSHIPS = """FROM search_articles sa
    JOIN searches s ON s.id = sa.search_id
    WHERE sa.article_id = a.id AND sa.status = 'active' AND s.is_enabled = 1"""

# Highest prices above this are placeholders, not real prices.
_MAX_DEAL_PRICE = 1_000_000


def _to_dict(row: Any) -> dict[str, Any]:
    """Return ``row`` as a plain ``dict`` without copying one that already is.

    MySQL's ``DictCursor`` rows are already plain ``dict`` instances; only
    SQLite's ``sqlite3.Row`` objects actually need the ``dict(...)`` conversion.
    """
    return row if isinstance(row, dict) else dict(row)


def _to_block_cooldown(row: Any) -> BlockCooldownRecord:
    """Return the record for one ``block_cooldowns`` row."""
    d_row = _to_dict(row)
    return BlockCooldownRecord(
        provider=str(d_row["provider"]),
        search_id=int(d_row["search_id"]),
        reason=str(d_row["reason"]),
        consecutive_blocks=int(d_row["consecutive_blocks"]),
        blocked_until_epoch=float(d_row["blocked_until_epoch"]),
    )


class RelationalPersistenceBackend(ABC):
    """Dialect-parameterized base shared by the MySQL and SQLite backends."""

    _dialect: SqlDialect

    @abstractmethod
    def _transaction(self) -> AbstractContextManager[Any]:
        """Yield a DB-API cursor; commit on success, roll back on exception."""

    @abstractmethod
    def ensure_schema(self) -> None:
        """Create the relational schema if absent and apply any pending upgrades."""

    # ------------------------------------------------------------------
    # Searches
    # ------------------------------------------------------------------

    def mark_unlisted_searches_disabled(
        self,
        enabled_storage_paths: set[str],
        *,
        provider: str | None = None,
    ) -> None:
        self.ensure_schema()
        p = self._dialect.placeholder
        with self._transaction() as cursor:
            if not enabled_storage_paths:
                if provider:
                    cursor.execute(
                        f"UPDATE searches SET is_enabled = 0 WHERE provider = {p}",
                        (normalize_provider_key(provider),),
                    )
                else:
                    cursor.execute("UPDATE searches SET is_enabled = 0")
                return

            placeholders = self._dialect.placeholders(len(enabled_storage_paths))
            params: list[Any] = list(enabled_storage_paths)
            if provider:
                params.append(normalize_provider_key(provider))
                cursor.execute(
                    f"UPDATE searches SET is_enabled = 0 "
                    f"WHERE storage_path NOT IN ({placeholders}) AND provider = {p}",
                    params,
                )
            else:
                cursor.execute(
                    f"UPDATE searches SET is_enabled = 0 "
                    f"WHERE storage_path NOT IN ({placeholders})",
                    params,
                )

    def list_searches_by_provider(self, provider: str) -> list[SearchRecord]:
        self.ensure_schema()
        p = self._dialect.placeholder
        provider_key = normalize_provider_key(provider)
        with self._transaction() as cursor:
            cursor.execute(
                f"SELECT * FROM searches WHERE provider = {p} ORDER BY id ASC", (provider_key,)
            )
            return [row_to_search_record(_to_dict(r)) for r in cursor.fetchall()]

    def get_search(self, search_id: int) -> SearchRecord | None:
        self.ensure_schema()
        p = self._dialect.placeholder
        with self._transaction() as cursor:
            cursor.execute(f"SELECT * FROM searches WHERE id = {p}", (search_id,))
            row = cursor.fetchone()
            return row_to_search_record(_to_dict(row)) if row else None

    def set_job_schedule(self, search_id: int, schedule_interval_seconds: int | None) -> None:
        self.ensure_schema()
        p = self._dialect.placeholder
        with self._transaction() as cursor:
            cursor.execute(
                f"UPDATE searches SET schedule_interval_seconds = {p} WHERE id = {p}",
                (schedule_interval_seconds, search_id),
            )

    def get_job_schedule(self, search_id: int) -> int | None:
        self.ensure_schema()
        p = self._dialect.placeholder
        with self._transaction() as cursor:
            cursor.execute(
                f"SELECT schedule_interval_seconds FROM searches WHERE id = {p}", (search_id,)
            )
            row = cursor.fetchone()
            value = _to_dict(row).get("schedule_interval_seconds") if row else None
            return int(value) if value is not None else None

    # ------------------------------------------------------------------
    # Store snapshot hydration
    # ------------------------------------------------------------------

    def load_store_snapshot(self, provider: str) -> StoreSnapshot:
        self.ensure_schema()
        p = self._dialect.placeholder
        provider_key = normalize_provider_key(provider)
        snapshot = StoreSnapshot(provider=provider_key)

        with self._transaction() as cursor:
            cursor.execute(
                f"SELECT * FROM articles WHERE provider = {p} ORDER BY id ASC",
                (provider_key,),
            )
            articles = [_to_dict(r) for r in cursor.fetchall()]
            snapshot.articles = articles
            article_ids = [int(row["id"]) for row in articles]
            identifier_by_id = {int(row["id"]): str(row["identifier"]) for row in articles}

            if article_ids:
                id_placeholders = self._dialect.placeholders(len(article_ids))
                cursor.execute(
                    f"""
                    SELECT * FROM article_history
                    WHERE article_id IN ({id_placeholders})
                    ORDER BY id DESC
                    """,
                    article_ids,
                )
                for h_row in cursor.fetchall():
                    d_row = _to_dict(h_row)
                    aid = int(d_row["article_id"])
                    bucket = snapshot.history_by_article_id.setdefault(aid, [])
                    if len(bucket) < MAX_DB_HISTORY:
                        bucket.append(d_row)

                cursor.execute(
                    f"""
                    SELECT * FROM article_status_history
                    WHERE article_id IN ({id_placeholders})
                    ORDER BY id DESC
                    """,
                    article_ids,
                )
                for sh_row in cursor.fetchall():
                    d_row = _to_dict(sh_row)
                    aid = int(d_row["article_id"])
                    bucket = snapshot.status_history_by_article_id.setdefault(aid, [])
                    if len(bucket) < MAX_DB_HISTORY:
                        bucket.append(d_row)

            cursor.execute(f"SELECT * FROM searches WHERE provider = {p}", (provider_key,))
            search_rows = [_to_dict(r) for r in cursor.fetchall()]
            enabled_by_search_id: dict[int, bool] = {}
            for s_row in search_rows:
                record = row_to_search_record(s_row)
                snapshot.searches_by_storage_path[record.storage_path] = record
                enabled_by_search_id[record.id] = record.is_enabled

            if search_rows:
                s_ids = [int(s["id"]) for s in search_rows]
                s_placeholders = self._dialect.placeholders(len(s_ids))
                cursor.execute(
                    f"SELECT * FROM search_articles WHERE search_id IN ({s_placeholders})",
                    s_ids,
                )
                for sa_row in cursor.fetchall():
                    d_row = _to_dict(sa_row)
                    aid = int(d_row["article_id"])
                    sid = int(d_row["search_id"])
                    ident = identifier_by_id.get(aid)
                    if not ident:
                        continue
                    state = SearchArticleState(
                        search_id=sid,
                        article_id=aid,
                        identifier=ident,
                        status=str(d_row["status"]),
                        hold_misses=int(d_row["hold_misses"] or 0),
                        first_seen_at=str(d_row["first_seen_at"]),
                        last_seen_at=str(d_row["last_seen_at"]),
                        is_search_enabled=enabled_by_search_id.get(sid, True),
                    )
                    snapshot.search_articles_by_search_id.setdefault(sid, []).append(state)

        return snapshot

    # ------------------------------------------------------------------
    # Articles
    # ------------------------------------------------------------------

    def insert_or_get_article(
        self,
        *,
        provider: str,
        identifier: str,
        title: str,
        price: float,
        initial_price: float,
        lowest_price: float,
        lowest_price_at: str | None,
        highest_price: float,
        highest_price_at: str | None,
        url: str,
        status: str,
        hold_misses: int,
        created_at: str,
        last_updated: str | None,
        last_fetched_epoch: float,
        search_id: int | None = None,
        search_status: str = "active",
        search_hold_misses: int = 0,
        record_initial_status: bool = True,
    ) -> tuple[int, bool, dict[str, Any] | None]:
        self.ensure_schema()
        p = self._dialect.placeholder
        provider_key = normalize_provider_key(provider)
        with self._transaction() as cursor:
            cursor.execute(
                f"SELECT * FROM articles WHERE provider = {p} AND identifier = {p} LIMIT 1",
                (provider_key, identifier),
            )
            existing = cursor.fetchone()
            if existing is not None:
                d_existing = _to_dict(existing)
                article_id = int(d_existing["id"])
                if search_id is not None:
                    self._upsert_search_article_cursor(
                        cursor,
                        search_id=search_id,
                        article_id=article_id,
                        status=search_status,
                        hold_misses=search_hold_misses,
                        first_seen_at=created_at,
                        last_seen_at=last_updated or created_at,
                    )
                return article_id, False, d_existing

            cursor.execute(
                f"""
                INSERT INTO articles (
                    provider, identifier, title, price,
                    initial_price, lowest_price, lowest_price_at,
                    highest_price, highest_price_at, url,
                    status, hold_misses, created_at, last_updated,
                    last_fetched_epoch, version
                )
                VALUES ({self._dialect.placeholders(15)}, 1)
                """,
                (
                    provider_key,
                    identifier,
                    title,
                    price,
                    initial_price,
                    lowest_price,
                    lowest_price_at,
                    highest_price,
                    highest_price_at,
                    url or "",
                    status,
                    hold_misses,
                    created_at,
                    last_updated,
                    last_fetched_epoch,
                ),
            )
            article_id = int(cursor.lastrowid or 0)
            if record_initial_status and status in ("active", "finished"):
                cursor.execute(
                    f"""
                    INSERT INTO article_status_history (article_id, recorded_at, status)
                    VALUES ({p}, {p}, {p})
                    """,
                    (article_id, created_at, status),
                )
            if search_id is not None:
                self._upsert_search_article_cursor(
                    cursor,
                    search_id=search_id,
                    article_id=article_id,
                    status=search_status,
                    hold_misses=search_hold_misses,
                    first_seen_at=created_at,
                    last_seen_at=last_updated or created_at,
                )
            return article_id, True, None

    def cas_update_article(
        self,
        *,
        article_id: int,
        new_title: str,
        new_price: float,
        lowest_price: float,
        lowest_price_at: str | None,
        highest_price: float,
        highest_price_at: str | None,
        url: str,
        status: str,
        hold_misses: int,
        last_updated: str,
        last_fetched_epoch: float,
        history_entry: dict[str, Any] | None = None,
        status_history_entry: dict[str, Any] | None = None,
    ) -> tuple[bool, dict[str, Any] | None]:
        self.ensure_schema()
        p = self._dialect.placeholder
        with self._transaction() as cursor:
            cursor.execute(
                f"""
                UPDATE articles
                SET title = {p},
                    price = {p},
                    lowest_price = {p},
                    lowest_price_at = {p},
                    highest_price = {p},
                    highest_price_at = {p},
                    url = COALESCE(NULLIF({p}, ''), url),
                    status = {p},
                    hold_misses = {p},
                    last_updated = {p},
                    last_fetched_epoch = {self._dialect.greatest('last_fetched_epoch', p)},
                    version = version + 1
                WHERE id = {p}
                  AND (ABS(price - {p}) >= 0.0001 OR title != {p})
                  AND last_fetched_epoch <= {p}
                """,
                (
                    new_title,
                    new_price,
                    lowest_price,
                    lowest_price_at,
                    highest_price,
                    highest_price_at,
                    url or "",
                    status,
                    hold_misses,
                    last_updated,
                    last_fetched_epoch,
                    article_id,
                    new_price,
                    new_title,
                    last_fetched_epoch,
                ),
            )
            if cursor.rowcount == 0:
                cursor.execute(f"SELECT * FROM articles WHERE id = {p}", (article_id,))
                current = cursor.fetchone()
                return False, _to_dict(current) if current else None

            if history_entry is not None:
                cursor.execute(
                    f"""
                    INSERT INTO article_history (article_id, recorded_at, title, price)
                    VALUES ({p}, {p}, {p}, {p})
                    """,
                    (
                        article_id,
                        str(history_entry["datetime"]),
                        history_entry.get("title"),
                        history_entry.get("price"),
                    ),
                )

            if status_history_entry is not None:
                cursor.execute(
                    f"""
                    INSERT INTO article_status_history (article_id, recorded_at, status)
                    VALUES ({p}, {p}, {p})
                    """,
                    (
                        article_id,
                        str(status_history_entry["datetime"]),
                        str(status_history_entry["status"]),
                    ),
                )

            return True, None

    def update_article_status(
        self,
        *,
        article_id: int,
        status: str,
        hold_misses: int,
        last_fetched_epoch: float | None = None,
        status_history_entry: dict[str, Any] | None = None,
    ) -> None:
        self.ensure_schema()
        p = self._dialect.placeholder
        with self._transaction() as cursor:
            if last_fetched_epoch is not None:
                cursor.execute(
                    f"""
                    UPDATE articles
                    SET status = {p},
                        hold_misses = {p},
                        last_fetched_epoch = {self._dialect.greatest('last_fetched_epoch', p)}
                    WHERE id = {p}
                    """,
                    (status, hold_misses, last_fetched_epoch, article_id),
                )
            else:
                cursor.execute(
                    f"""
                    UPDATE articles
                    SET status = {p},
                        hold_misses = {p}
                    WHERE id = {p}
                    """,
                    (status, hold_misses, article_id),
                )

            if status_history_entry is not None:
                cursor.execute(
                    f"""
                    INSERT INTO article_status_history (article_id, recorded_at, status)
                    VALUES ({p}, {p}, {p})
                    """,
                    (
                        article_id,
                        str(status_history_entry["datetime"]),
                        str(status_history_entry["status"]),
                    ),
                )

    def get_article(self, article_id: int) -> dict[str, Any] | None:
        self.ensure_schema()
        p = self._dialect.placeholder
        with self._transaction() as cursor:
            cursor.execute(f"SELECT * FROM articles WHERE id = {p}", (article_id,))
            row = cursor.fetchone()
            return _to_dict(row) if row else None

    def get_article_history(self, article_id: int) -> list[dict[str, Any]]:
        self.ensure_schema()
        p = self._dialect.placeholder
        with self._transaction() as cursor:
            cursor.execute(
                f"SELECT * FROM article_history WHERE article_id = {p} ORDER BY id DESC",
                (article_id,),
            )
            return [_to_dict(r) for r in cursor.fetchall()]

    def get_recent_prices(
        self, article_ids: Sequence[int], *, limit: int = 12
    ) -> dict[int, list[float]]:
        """Return the newest recorded old prices of several articles in one query.

        Args:
            article_ids: Articles to look up.
            limit: Maximum number of prices per article.

        Returns:
            Prices by article id, newest first. Articles without a recorded
            price are absent.
        """
        if not article_ids:
            return {}
        self.ensure_schema()
        p = self._dialect.placeholder
        with self._transaction() as cursor:
            cursor.execute(
                f"""
                SELECT article_id, price
                FROM (
                    SELECT article_id, price,
                           ROW_NUMBER() OVER (PARTITION BY article_id ORDER BY id DESC) AS rn
                    FROM article_history
                    WHERE article_id IN ({self._dialect.placeholders(len(article_ids))})
                      AND price IS NOT NULL
                ) recent
                WHERE rn <= {p}
                ORDER BY article_id, rn
                """,
                [*article_ids, limit],
            )
            rows = [_to_dict(r) for r in cursor.fetchall()]
        prices: dict[int, list[float]] = {}
        for row in rows:
            prices.setdefault(int(row["article_id"]), []).append(float(row["price"]))
        return prices

    def get_article_preview(self, article_id: int) -> tuple[str | None, str | None]:
        self.ensure_schema()
        p = self._dialect.placeholder
        with self._transaction() as cursor:
            cursor.execute(
                f"SELECT preview_image_url, preview_checked_at FROM articles WHERE id = {p}",
                (article_id,),
            )
            row = cursor.fetchone()
            if not row:
                return None, None
            d_row = _to_dict(row)
            return d_row.get("preview_image_url"), d_row.get("preview_checked_at")

    def set_article_preview(self, article_id: int, image_url: str | None, checked_at: str) -> None:
        self.ensure_schema()
        p = self._dialect.placeholder
        with self._transaction() as cursor:
            cursor.execute(
                f"UPDATE articles SET preview_image_url = {p}, preview_checked_at = {p} "
                f"WHERE id = {p}",
                (image_url, checked_at, article_id),
            )

    def count_articles_for_search(self, search_id: int) -> int:
        self.ensure_schema()
        p = self._dialect.placeholder
        with self._transaction() as cursor:
            cursor.execute(
                f"SELECT COUNT(*) AS cnt FROM search_articles WHERE search_id = {p}", (search_id,)
            )
            row = cursor.fetchone()
            return int(_to_dict(row)["cnt"]) if row else 0

    def list_searches_for_article(self, article_id: int) -> list[dict[str, Any]]:
        self.ensure_schema()
        p = self._dialect.placeholder
        with self._transaction() as cursor:
            cursor.execute(
                f"""
                SELECT s.*, sa.status AS search_status, sa.first_seen_at, sa.last_seen_at
                FROM search_articles sa
                JOIN searches s ON s.id = sa.search_id
                WHERE sa.article_id = {p}
                ORDER BY sa.last_seen_at DESC
                """,
                (article_id,),
            )
            return [_to_dict(r) for r in cursor.fetchall()]

    def list_search_articles_page(
        self,
        search_id: int,
        *,
        cursor: str | None = None,
        limit: int = 20,
        sort: ResultsSort = "recent",
        availability: ResultsAvailability = "all",
    ) -> tuple[list[dict[str, Any]], str | None]:
        self.ensure_schema()
        p = self._dialect.placeholder
        where = [f"sa.search_id = {p}"]
        params: list[Any] = [search_id]
        if availability == "available":
            statuses = ("active", "on_hold")
            where.append(f"sa.status IN ({self._dialect.placeholders(len(statuses))})")
            params.extend(statuses)

        join = _PREVIOUS_PRICE_JOIN if sort == "drop" else ""
        offset = 0
        offset_clause = ""
        if sort == "recent" and cursor:
            last_seen_at, last_article_id = _decode_page_cursor(cursor)
            where.append(
                f"(sa.last_seen_at < {p} OR (sa.last_seen_at = {p} AND sa.article_id < {p}))"
            )
            params.extend([last_seen_at, last_seen_at, last_article_id])
        params.append(limit + 1)
        if sort != "recent":
            if cursor:
                offset = _decode_offset_cursor(cursor, sort, availability)
            offset_clause = f" OFFSET {p}"
            params.append(offset)

        with self._transaction() as db_cursor:
            db_cursor.execute(
                f"""
                SELECT a.*, sa.status AS search_status, sa.first_seen_at, sa.last_seen_at,
                       sa.article_id
                FROM search_articles sa
                JOIN articles a ON a.id = sa.article_id
                {join}
                WHERE {" AND ".join(where)}
                ORDER BY {_RESULTS_ORDER_BY[sort]}
                LIMIT {p}{offset_clause}
                """,
                params,
            )
            rows = [_to_dict(r) for r in db_cursor.fetchall()]

        page = rows[:limit]
        if len(rows) <= limit or not page:
            return page, None
        if sort == "recent":
            last = page[-1]
            return page, _encode_page_cursor(str(last["last_seen_at"]), int(last["article_id"]))
        return page, _encode_offset_cursor(sort, availability, offset + limit)

    def list_deals(
        self,
        kind: DealKind,
        *,
        since: str,
        min_percent: float,
        provider: str | None = None,
        limit: int = 12,
    ) -> list[dict[str, Any]]:
        """Return deals on active products of enabled searches, largest percentage first.

        Args:
            kind: ``drops`` for products whose latest price change is a drop,
                ``lowest`` for products at their lowest recorded price.
            since: Oldest drop to list, as a stored local time. Only ``drops``
                uses it.
            min_percent: Smallest unrounded percentage below the old price.
            provider: Store key to limit the list to.
            limit: Maximum number of rows.

        Returns:
            Rows with ``article_id``, ``provider``, ``title``, ``price``,
            ``old_price`` and ``last_seen_at`` (the newest among the enabled
            searches where the product is active).
        """
        self.ensure_schema()
        p = self._dialect.placeholder
        old_price, join, condition = _DEAL_SOURCES[kind]
        # Whole cents keep an exact percentage exact despite binary floats.
        cut_cents = f"ROUND(({old_price} - a.price) * 100)"
        old_cents = f"ROUND({old_price} * 100)"
        where = [
            "a.status = 'active'",
            f"EXISTS (SELECT 1 {_ACTIVE_MEMBERSHIPS})",
            "a.price > 0",
            f"a.highest_price <= {p}",
            f"{old_price} > a.price",
            f"{cut_cents} * 100 >= {old_cents} * {p}",
            condition.format(p=p),
        ]
        params: list[Any] = [_MAX_DEAL_PRICE, min_percent]
        if kind == "drops":
            params.append(since)
        if provider:
            where.append(f"a.provider = {p}")
            params.append(provider)
        params.append(limit)

        with self._transaction() as cursor:
            cursor.execute(
                f"""
                SELECT a.id AS article_id, a.provider, a.title, a.price,
                       {old_price} AS old_price,
                       (SELECT MAX(sa.last_seen_at) {_ACTIVE_MEMBERSHIPS}) AS last_seen_at
                FROM articles a
                {join}
                WHERE {" AND ".join(where)}
                ORDER BY {cut_cents} * 1e0 / {old_cents} DESC, a.id DESC
                LIMIT {p}
                """,
                params,
            )
            return [_to_dict(r) for r in cursor.fetchall()]

    def search_articles_by_title(
        self,
        words: Sequence[str],
        *,
        limit: int = 10,
    ) -> list[dict[str, Any]]:
        """Return products whose title contains every word, current ones first.

        Args:
            words: Parts of the title to match literally, in any order. Repeats
                that differ only in case count once.
            limit: Maximum number of rows.

        Returns:
            Rows with ``article_id``, ``provider``, ``title``, ``price``,
            ``is_current`` (active, and active in an enabled search) and
            ``last_seen_at`` (the newest in any search, or ``None``). Current
            products come first, then by newest update. Empty without words.
        """
        distinct = {word.lower(): word for word in words}.values()
        if not distinct:
            return []
        self.ensure_schema()
        p = self._dialect.placeholder
        # "!" escapes the LIKE wildcards, and itself, so every word is literal text.
        patterns = [
            "%" + word.replace("!", "!!").replace("%", "!%").replace("_", "!_") + "%"
            for word in distinct
        ]
        where = [f"a.title LIKE {p} ESCAPE '!'"] * len(patterns)

        with self._transaction() as cursor:
            cursor.execute(
                f"""
                SELECT a.id AS article_id, a.provider, a.title, a.price,
                       CASE WHEN a.status = 'active'
                                 AND EXISTS (SELECT 1 {_ACTIVE_MEMBERSHIPS})
                            THEN 1 ELSE 0 END AS is_current,
                       (SELECT MAX(sa.last_seen_at) FROM search_articles sa
                        WHERE sa.article_id = a.id) AS last_seen_at
                FROM articles a
                WHERE {" AND ".join(where)}
                ORDER BY is_current DESC,
                         COALESCE(a.last_updated, a.created_at) DESC,
                         a.id DESC
                LIMIT {p}
                """,
                [*patterns, limit],
            )
            return [_to_dict(r) for r in cursor.fetchall()]

    def _upsert_search_article_cursor(
        self,
        cursor: Any,
        *,
        search_id: int,
        article_id: int,
        status: str,
        hold_misses: int,
        first_seen_at: str,
        last_seen_at: str,
    ) -> None:
        p = self._dialect.placeholder
        tail = self._dialect.upsert_tail(
            ["search_id", "article_id"], ["status", "hold_misses", "last_seen_at"]
        )
        cursor.execute(
            f"""
            INSERT INTO search_articles (
                search_id, article_id, status, hold_misses, first_seen_at, last_seen_at
            )
            VALUES ({p}, {p}, {p}, {p}, {p}, {p})
            {tail}
            """,
            (search_id, article_id, status, hold_misses, first_seen_at, last_seen_at),
        )

    # ------------------------------------------------------------------
    # Search cycle flush (memberships, global status, telemetry)
    # ------------------------------------------------------------------

    def flush_search_cycle(
        self,
        *,
        search_id: int,
        is_first_run: bool,
        last_status: str,
        blocked_reason: str | None,
        last_synced_at: str,
        memberships: Sequence[SearchArticleState],
        global_status_updates: Sequence[tuple[int, str, int, dict[str, Any] | None]] = (),
        scrape_run: ScrapeRunRecord | None = None,
    ) -> None:
        self.ensure_schema()
        p = self._dialect.placeholder
        with self._transaction() as cursor:
            if memberships:
                tail = self._dialect.upsert_tail(
                    ["search_id", "article_id"], ["status", "hold_misses", "last_seen_at"]
                )
                cursor.executemany(
                    f"""
                    INSERT INTO search_articles (
                        search_id, article_id, status, hold_misses, first_seen_at, last_seen_at
                    )
                    VALUES ({p}, {p}, {p}, {p}, {p}, {p})
                    {tail}
                    """,
                    [
                        (
                            search_id,
                            item.article_id,
                            item.status,
                            item.hold_misses,
                            item.first_seen_at,
                            item.last_seen_at,
                        )
                        for item in memberships
                    ],
                )

            for article_id, status, hold_misses, status_entry in global_status_updates:
                cursor.execute(
                    f"UPDATE articles SET status = {p}, hold_misses = {p} WHERE id = {p}",
                    (status, hold_misses, article_id),
                )
                if status_entry is not None:
                    cursor.execute(
                        f"""
                        INSERT INTO article_status_history (article_id, recorded_at, status)
                        VALUES ({p}, {p}, {p})
                        """,
                        (
                            article_id,
                            str(status_entry["datetime"]),
                            str(status_entry["status"]),
                        ),
                    )

            cursor.execute(
                f"""
                UPDATE searches
                SET is_first_run = {p},
                    last_status = {p},
                    blocked_reason = {p},
                    last_synced_at = {p}
                WHERE id = {p}
                """,
                (1 if is_first_run else 0, last_status, blocked_reason, last_synced_at, search_id),
            )

            if scrape_run is not None:
                cursor.execute(
                    f"""
                    INSERT INTO scrape_runs (
                        search_id, provider, started_at, finished_at, duration_s,
                        pages_fetched, scraped_count, new_count, updated_count,
                        missing_count, status, error_reason
                    )
                    VALUES ({self._dialect.placeholders(12)})
                    """,
                    (
                        scrape_run.search_id,
                        normalize_provider_key(scrape_run.provider),
                        scrape_run.started_at,
                        scrape_run.finished_at,
                        scrape_run.duration_s,
                        scrape_run.pages_fetched,
                        scrape_run.scraped_count,
                        scrape_run.new_count,
                        scrape_run.updated_count,
                        scrape_run.missing_count,
                        scrape_run.status,
                        scrape_run.error_reason,
                    ),
                )

    # ------------------------------------------------------------------
    # Notification events
    # ------------------------------------------------------------------

    def record_notification_event(self, event: NotificationEventRecord) -> int:
        self.ensure_schema()
        with self._transaction() as cursor:
            cursor.execute(
                f"""
                INSERT INTO notification_events (
                    article_id, search_id, event_type, old_price, new_price,
                    percent_change, observer_name, delivery_status, error_message, created_at
                )
                VALUES ({self._dialect.placeholders(10)})
                """,
                (
                    event.article_id,
                    event.search_id,
                    event.event_type,
                    event.old_price,
                    event.new_price,
                    event.percent_change,
                    event.observer_name,
                    event.delivery_status,
                    event.error_message,
                    event.created_at,
                ),
            )
            return int(cursor.lastrowid or 0)

    def has_notification_event(
        self,
        *,
        article_id: int,
        event_type: str,
        new_price: float,
        observer_name: str = "telegram",
    ) -> bool:
        self.ensure_schema()
        p = self._dialect.placeholder
        with self._transaction() as cursor:
            cursor.execute(
                f"""
                SELECT id FROM notification_events
                WHERE article_id = {p}
                  AND event_type = {p}
                  AND ABS(new_price - {p}) < 0.005
                  AND observer_name = {p}
                  AND delivery_status = 'sent'
                LIMIT 1
                """,
                (article_id, event_type, new_price, observer_name),
            )
            return cursor.fetchone() is not None

    # ------------------------------------------------------------------
    # Provider URL cache
    # ------------------------------------------------------------------

    def get_cached_url(self, provider: str, cache_key: str) -> tuple[str, str] | None:
        self.ensure_schema()
        p = self._dialect.placeholder
        provider_key = normalize_provider_key(provider)
        with self._transaction() as cursor:
            cursor.execute(
                f"""
                SELECT resolved_segment, resolved_url
                FROM provider_url_cache
                WHERE provider = {p} AND cache_key = {p}
                LIMIT 1
                """,
                (provider_key, cache_key),
            )
            row = cursor.fetchone()
            if not row:
                return None
            d_row = _to_dict(row)
            return str(d_row["resolved_segment"]), str(d_row["resolved_url"])

    def set_cached_url(
        self,
        *,
        provider: str,
        cache_key: str,
        resolved_segment: str,
        resolved_url: str,
        updated_at: str | None = None,
    ) -> None:
        self.ensure_schema()
        p = self._dialect.placeholder
        provider_key = normalize_provider_key(provider)
        ts = updated_at or str(datetime_lib.now())
        tail = self._dialect.upsert_tail(
            ["provider", "cache_key"], ["resolved_segment", "resolved_url", "updated_at"]
        )
        with self._transaction() as cursor:
            cursor.execute(
                f"""
                INSERT INTO provider_url_cache (
                    provider, cache_key, resolved_segment, resolved_url, updated_at
                )
                VALUES ({p}, {p}, {p}, {p}, {p})
                {tail}
                """,
                (provider_key, cache_key, resolved_segment, resolved_url, ts),
            )

    # ------------------------------------------------------------------
    # Run history
    # ------------------------------------------------------------------

    def last_run_starts(self, provider: str) -> dict[int, str]:
        """Return the latest ``scrape_runs.started_at`` of each search of ``provider``."""
        self.ensure_schema()
        p = self._dialect.placeholder
        with self._transaction() as cursor:
            # Joining through searches lets MySQL use (search_id, started_at).
            cursor.execute(
                f"""
                SELECT s.id AS search_id, MAX(r.started_at) AS last_started_at
                FROM searches s JOIN scrape_runs r ON r.search_id = s.id
                WHERE s.provider = {p} GROUP BY s.id
                """,
                (normalize_provider_key(provider),),
            )
            rows = [_to_dict(row) for row in cursor.fetchall()]
        return {int(row["search_id"]): str(row["last_started_at"]) for row in rows}

    # ------------------------------------------------------------------
    # Block cooldowns
    # ------------------------------------------------------------------

    def _select_block_cooldown(
        self, cursor: Any, provider_key: str, search_id: int
    ) -> BlockCooldownRecord | None:
        p = self._dialect.placeholder
        cursor.execute(
            f"""
            SELECT provider, search_id, reason, consecutive_blocks, blocked_until_epoch
            FROM block_cooldowns
            WHERE provider = {p} AND search_id = {p}
            """,
            (provider_key, search_id),
        )
        row = cursor.fetchone()
        return _to_block_cooldown(row) if row else None

    def get_block_cooldown(self, provider: str, search_id: int) -> BlockCooldownRecord | None:
        self.ensure_schema()
        with self._transaction() as cursor:
            return self._select_block_cooldown(cursor, normalize_provider_key(provider), search_id)

    def list_block_cooldowns(self, provider: str) -> list[BlockCooldownRecord]:
        self.ensure_schema()
        p = self._dialect.placeholder
        with self._transaction() as cursor:
            cursor.execute(
                f"""
                SELECT provider, search_id, reason, consecutive_blocks, blocked_until_epoch
                FROM block_cooldowns
                WHERE provider = {p}
                """,
                (normalize_provider_key(provider),),
            )
            return [_to_block_cooldown(row) for row in cursor.fetchall()]

    def record_block(
        self,
        *,
        provider: str,
        search_id: int,
        reason: str,
        base_seconds: float,
        max_seconds: float,
        now: float,
    ) -> BlockCooldownRecord:
        self.ensure_schema()
        p = self._dialect.placeholder
        provider_key = normalize_provider_key(provider)
        timestamp = str(datetime_lib.now())
        tail = self._dialect.upsert_tail(["provider", "search_id"], ["updated_at"])
        with self._transaction() as cursor:
            # The placeholder upsert locks the row on MySQL before it is read,
            # avoiding a SELECT ... FOR UPDATE gap-lock deadlock on a missing row.
            cursor.execute(
                f"""
                INSERT INTO block_cooldowns (
                    provider, search_id, reason, consecutive_blocks,
                    blocked_until_epoch, updated_at
                )
                VALUES ({p}, {p}, {p}, {p}, {p}, {p})
                {tail}
                """,
                (provider_key, search_id, reason, 0, 0.0, timestamp),
            )
            current = self._select_block_cooldown(cursor, provider_key, search_id)
            assert current is not None
            if current.blocked_until_epoch > now:
                return current

            count = current.consecutive_blocks + 1
            duration = min(
                base_seconds * 2 ** min(count - 1, 16),
                max(base_seconds, max_seconds),
            )
            record = BlockCooldownRecord(provider_key, search_id, reason, count, now + duration)
            cursor.execute(
                f"""
                UPDATE block_cooldowns
                SET reason = {p}, consecutive_blocks = {p},
                    blocked_until_epoch = {p}, updated_at = {p}
                WHERE provider = {p} AND search_id = {p}
                """,
                (reason, count, record.blocked_until_epoch, timestamp, provider_key, search_id),
            )
            return record

    def clear_block_cooldown(
        self, provider: str, search_id: int, *, run_started_epoch: float
    ) -> None:
        self.ensure_schema()
        p = self._dialect.placeholder
        with self._transaction() as cursor:
            cursor.execute(
                f"""
                DELETE FROM block_cooldowns
                WHERE provider = {p} AND search_id = {p} AND blocked_until_epoch <= {p}
                """,
                (normalize_provider_key(provider), search_id, run_started_epoch),
            )

    # ------------------------------------------------------------------
    # Stores
    # ------------------------------------------------------------------

    def upsert_store(
        self, store_key: str, *, display_name: str, is_enabled: bool = True
    ) -> StoreRecord:
        self.ensure_schema()
        p = self._dialect.placeholder
        key = normalize_provider_key(store_key)
        now = str(datetime_lib.now())
        tail = self._dialect.upsert_tail(
            ["store_key"], ["display_name", "is_enabled", "updated_at"]
        )
        with self._transaction() as cursor:
            cursor.execute(
                f"""
                INSERT INTO stores (store_key, display_name, is_enabled, created_at, updated_at)
                VALUES ({p}, {p}, {p}, {p}, {p})
                {tail}
                """,
                (key, display_name, 1 if is_enabled else 0, now, now),
            )
            cursor.execute(f"SELECT * FROM stores WHERE store_key = {p}", (key,))
            row = cursor.fetchone()
            assert row is not None
            return row_to_store_record(_to_dict(row))

    def get_store(self, store_key: str) -> StoreRecord | None:
        self.ensure_schema()
        p = self._dialect.placeholder
        key = normalize_provider_key(store_key)
        with self._transaction() as cursor:
            cursor.execute(f"SELECT * FROM stores WHERE store_key = {p}", (key,))
            row = cursor.fetchone()
            return row_to_store_record(_to_dict(row)) if row else None

    def list_stores(self) -> list[StoreRecord]:
        self.ensure_schema()
        with self._transaction() as cursor:
            cursor.execute("SELECT * FROM stores ORDER BY store_key ASC")
            return [row_to_store_record(_to_dict(r)) for r in cursor.fetchall()]

    def set_store_schedule(self, store_key: str, schedule_interval_seconds: int | None) -> None:
        self.ensure_schema()
        p = self._dialect.placeholder
        key = normalize_provider_key(store_key)
        with self._transaction() as cursor:
            cursor.execute(
                f"UPDATE stores SET schedule_interval_seconds = {p}, updated_at = {p} "
                f"WHERE store_key = {p}",
                (schedule_interval_seconds, str(datetime_lib.now()), key),
            )

    # ------------------------------------------------------------------
    # Notification rules
    # ------------------------------------------------------------------

    def list_store_notification_rules(self, store_key: str) -> list[NotificationRuleRecord]:
        self.ensure_schema()
        p = self._dialect.placeholder
        key = normalize_provider_key(store_key)
        with self._transaction() as cursor:
            cursor.execute(f"SELECT * FROM store_notification_rules WHERE store_key = {p}", (key,))
            return [
                row_to_notification_rule_record(_to_dict(r), scope="store", scope_key=key)
                for r in cursor.fetchall()
            ]

    def upsert_store_notification_rule(
        self,
        store_key: str,
        event_type: str,
        *,
        mode: str,
        threshold_percent: float | None = None,
        channel_kind: str = "telegram",
        channel_config: dict[str, Any] | None = None,
        is_enabled: bool = True,
    ) -> NotificationRuleRecord:
        self.ensure_schema()
        p = self._dialect.placeholder
        key = normalize_provider_key(store_key)
        now = str(datetime_lib.now())
        config_json = _json_dumps_compact(channel_config)
        tail = self._dialect.upsert_tail(
            ["store_key", "event_type"],
            [
                "mode",
                "threshold_percent",
                "channel_kind",
                "channel_config",
                "is_enabled",
                "updated_at",
            ],
        )
        with self._transaction() as cursor:
            cursor.execute(
                f"""
                INSERT INTO store_notification_rules (
                    store_key, event_type, mode, threshold_percent,
                    channel_kind, channel_config, is_enabled, updated_at
                )
                VALUES ({self._dialect.placeholders(8)})
                {tail}
                """,
                (
                    key,
                    event_type,
                    mode,
                    threshold_percent,
                    channel_kind,
                    config_json,
                    1 if is_enabled else 0,
                    now,
                ),
            )
            cursor.execute(
                f"SELECT * FROM store_notification_rules "
                f"WHERE store_key = {p} AND event_type = {p}",
                (key, event_type),
            )
            row = cursor.fetchone()
            assert row is not None
            return row_to_notification_rule_record(_to_dict(row), scope="store", scope_key=key)

    def list_job_notification_rules(self, search_id: int) -> list[NotificationRuleRecord]:
        self.ensure_schema()
        p = self._dialect.placeholder
        with self._transaction() as cursor:
            cursor.execute(
                f"SELECT * FROM job_notification_rules WHERE search_id = {p}", (search_id,)
            )
            return [
                row_to_notification_rule_record(_to_dict(r), scope="job", scope_key=str(search_id))
                for r in cursor.fetchall()
            ]

    def upsert_job_notification_rule(
        self,
        search_id: int,
        event_type: str,
        *,
        mode: str,
        threshold_percent: float | None = None,
        channel_kind: str = "telegram",
        channel_config: dict[str, Any] | None = None,
        is_enabled: bool = True,
    ) -> NotificationRuleRecord:
        self.ensure_schema()
        p = self._dialect.placeholder
        now = str(datetime_lib.now())
        config_json = _json_dumps_compact(channel_config)
        tail = self._dialect.upsert_tail(
            ["search_id", "event_type"],
            [
                "mode",
                "threshold_percent",
                "channel_kind",
                "channel_config",
                "is_enabled",
                "updated_at",
            ],
        )
        with self._transaction() as cursor:
            cursor.execute(
                f"""
                INSERT INTO job_notification_rules (
                    search_id, event_type, mode, threshold_percent,
                    channel_kind, channel_config, is_enabled, updated_at
                )
                VALUES ({self._dialect.placeholders(8)})
                {tail}
                """,
                (
                    search_id,
                    event_type,
                    mode,
                    threshold_percent,
                    channel_kind,
                    config_json,
                    1 if is_enabled else 0,
                    now,
                ),
            )
            cursor.execute(
                f"SELECT * FROM job_notification_rules "
                f"WHERE search_id = {p} AND event_type = {p}",
                (search_id, event_type),
            )
            row = cursor.fetchone()
            assert row is not None
            return row_to_notification_rule_record(
                _to_dict(row), scope="job", scope_key=str(search_id)
            )
