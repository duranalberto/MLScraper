"""Data transfer objects and the :class:`PersistenceBackend` contract.

Defines the dataclasses passed to and returned from every relational
persistence backend, the :class:`PersistenceBackend` ``Protocol`` both
:class:`utils.db.mysql_backend.MySQLPersistenceBackend` and
:class:`utils.db.sqlite_backend.SQLitePersistenceBackend` implement, and the
small JSON/keyset-cursor helpers shared by both backends.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime as datetime_lib
import json
import os
from typing import Any, Literal, Optional, Protocol, Sequence, runtime_checkable

MAX_DB_HISTORY = 100

ResultsSort = Literal["recent", "drop", "price_asc", "price_desc"]
ResultsAvailability = Literal["all", "available"]
DealKind = Literal["drops", "lowest"]


# ---------------------------------------------------------------------------
# Data Transfer Objects
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class DatabaseConfig:
    """Connection parameters for the persistence layer."""

    host: str = "127.0.0.1"
    port: int = 3306
    user: str = "mlscraper"
    password: str = "mlscraper"
    database: str = "mlscraper"
    backend: str = "auto"

    @staticmethod
    def from_env() -> DatabaseConfig:
        """Load database configuration from environment variables."""
        return DatabaseConfig(
            host=os.environ.get("DB_HOST", "127.0.0.1"),
            port=int(os.environ.get("DB_PORT", "3306")),
            user=os.environ.get("DB_USER", "mlscraper"),
            password=os.environ.get("DB_PASSWORD", "mlscraper"),
            database=os.environ.get("DB_NAME", "mlscraper"),
            backend=os.environ.get("PERSISTENCE_BACKEND", "auto").strip().lower(),
        )


@dataclass
class SearchRecord:
    """Row representation for the ``searches`` table."""

    id: int
    provider: str
    job_id: str
    storage_path: str
    is_enabled: bool = True
    is_first_run: bool = True
    query_text: Optional[str] = None
    resolved_url: Optional[str] = None
    filter_config: Optional[dict[str, Any]] = None
    last_status: Optional[str] = None
    blocked_reason: Optional[str] = None
    last_synced_at: Optional[str] = None


@dataclass
class SearchArticleState:
    """Per-search article membership state stored in ``search_articles``."""

    search_id: int
    article_id: int
    identifier: str
    status: str = "active"
    hold_misses: int = 0
    first_seen_at: str = ""
    last_seen_at: str = ""
    is_search_enabled: bool = True


@dataclass
class ScrapeRunRecord:
    """Telemetry record for a single search scrape cycle in ``scrape_runs``."""

    search_id: int
    provider: str
    started_at: str
    finished_at: str
    duration_s: float
    pages_fetched: int
    scraped_count: int
    new_count: int
    updated_count: int
    missing_count: int
    status: str
    error_reason: Optional[str] = None


@dataclass(frozen=True)
class BlockCooldownRecord:
    """Row representation for the ``block_cooldowns`` table.

    Attributes:
        provider: Canonical store key.
        search_id: Search the cooldown applies to, or ``0`` for the whole store.
        reason: Machine-readable reason of the latest block.
        consecutive_blocks: Block episodes since the last successful run.
        blocked_until_epoch: Unix time at which the cooldown expires.
    """

    provider: str
    search_id: int
    reason: str
    consecutive_blocks: int
    blocked_until_epoch: float


@dataclass
class NotificationEventRecord:
    """Audit record for a notification event in ``notification_events``."""

    article_id: int
    search_id: Optional[int]
    event_type: str
    old_price: Optional[float]
    new_price: float
    percent_change: Optional[float]
    observer_name: str = "telegram"
    delivery_status: str = "sent"
    error_message: Optional[str] = None
    created_at: str = field(default_factory=lambda: str(datetime_lib.now()))


@dataclass
class StoreSnapshot:
    """Bulk-hydrated store state loaded from the database on startup."""

    provider: str
    articles: list[dict[str, Any]] = field(default_factory=list)
    history_by_article_id: dict[int, list[dict[str, Any]]] = field(default_factory=dict)
    status_history_by_article_id: dict[int, list[dict[str, Any]]] = field(default_factory=dict)
    searches_by_storage_path: dict[str, SearchRecord] = field(default_factory=dict)
    search_articles_by_search_id: dict[int, list[SearchArticleState]] = field(default_factory=dict)


@dataclass
class StoreRecord:
    """Row representation for the ``stores`` table (store-level schedule override)."""

    store_key: str
    display_name: str
    is_enabled: bool = True
    schedule_interval_seconds: Optional[int] = None
    created_at: str = ""
    updated_at: str = ""


@dataclass
class NotificationRuleRecord:
    """Row representation for ``store_notification_rules`` / ``job_notification_rules``."""

    id: int
    scope: str  # "store" | "job"
    scope_key: str  # store_key, or str(search_id) for job scope
    event_type: str  # "new_item" | "price_drop"
    mode: str  # "off" | "always" | "threshold"
    threshold_percent: Optional[float] = None
    channel_kind: str = "telegram"
    channel_config: Optional[dict[str, Any]] = None
    is_enabled: bool = True
    updated_at: str = ""


# ---------------------------------------------------------------------------
# Persistence Backend Protocol
# ---------------------------------------------------------------------------


@runtime_checkable
class PersistenceBackend(Protocol):
    """Protocol implemented by relational persistence backends (MySQL and SQLite)."""

    def ensure_schema(self) -> None:
        """Create all 12 relational tables and indexes if they do not exist."""
        ...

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
        """Insert or update a search definition and return its :class:`SearchRecord`."""
        ...

    def mark_unlisted_searches_disabled(
        self,
        enabled_storage_paths: set[str],
        *,
        provider: str | None = None,
    ) -> None:
        """Set ``is_enabled = 0`` for searches not present in ``enabled_storage_paths``."""
        ...

    def load_store_snapshot(self, provider: str) -> StoreSnapshot:
        """Bulk-load all canonical articles, histories, searches, and memberships for a store."""
        ...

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
        """Atomically insert a new store article or return the existing row."""
        ...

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
        """Atomically update an article only when price or title actually differs in the DB."""
        ...

    def update_article_status(
        self,
        *,
        article_id: int,
        status: str,
        hold_misses: int,
        last_fetched_epoch: float | None = None,
        status_history_entry: dict[str, Any] | None = None,
    ) -> None:
        """Persist a store-global status and hold_misses update for an article."""
        ...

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
        """Batch-commit search memberships, global status updates, and cycle telemetry."""
        ...

    def record_notification_event(self, event: NotificationEventRecord) -> int:
        """Insert a notification event audit row and return its ID."""
        ...

    def has_notification_event(
        self,
        *,
        article_id: int,
        event_type: str,
        new_price: float,
        observer_name: str = "telegram",
    ) -> bool:
        """Return ``True`` if a sent notification already exists for the same transition."""
        ...

    def get_cached_url(self, provider: str, cache_key: str) -> tuple[str, str] | None:
        """Return ``(resolved_segment, resolved_url)`` from ``provider_url_cache`` if present."""
        ...

    def set_cached_url(
        self,
        *,
        provider: str,
        cache_key: str,
        resolved_segment: str,
        resolved_url: str,
        updated_at: str | None = None,
    ) -> None:
        """Upsert a resolved URL segment into ``provider_url_cache``."""
        ...

    def last_run_starts(self, provider: str) -> dict[int, str]:
        """Return ``{search_id: latest run started_at}`` for one provider's searches."""
        ...

    def get_block_cooldown(self, provider: str, search_id: int) -> BlockCooldownRecord | None:
        """Return the cooldown row for ``(provider, search_id)``, expired or not."""
        ...

    def list_block_cooldowns(self, provider: str) -> list[BlockCooldownRecord]:
        """Return every cooldown row of ``provider``, expired or not."""
        ...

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
        """Start or return the current block episode, doubling the wait per episode."""
        ...

    def clear_block_cooldown(
        self, provider: str, search_id: int, *, run_started_epoch: float
    ) -> None:
        """Delete a cooldown that had already expired when the run started."""
        ...

    def upsert_store(
        self, store_key: str, *, display_name: str, is_enabled: bool = True
    ) -> StoreRecord:
        """Insert or update a store row and return its :class:`StoreRecord`."""
        ...

    def get_store(self, store_key: str) -> StoreRecord | None:
        """Return the :class:`StoreRecord` for ``store_key``, or ``None``."""
        ...

    def list_stores(self) -> list[StoreRecord]:
        """Return every configured store, ordered by key."""
        ...

    def set_store_schedule(self, store_key: str, schedule_interval_seconds: int | None) -> None:
        """Set (or clear, with ``None``) the store-level schedule override."""
        ...

    def set_job_schedule(self, search_id: int, schedule_interval_seconds: int | None) -> None:
        """Set (or clear, with ``None``) the job-level schedule override."""
        ...

    def get_job_schedule(self, search_id: int) -> int | None:
        """Return the job-level schedule override in seconds, or ``None`` if unset."""
        ...

    def list_store_notification_rules(self, store_key: str) -> list[NotificationRuleRecord]:
        """Return every notification rule override set at the store level."""
        ...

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
        """Insert or update a store-level notification rule override."""
        ...

    def list_job_notification_rules(self, search_id: int) -> list[NotificationRuleRecord]:
        """Return every notification rule override set at the job level."""
        ...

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
        """Insert or update a job-level notification rule override."""
        ...

    def list_searches_by_provider(self, provider: str) -> list[SearchRecord]:
        """Return every search row for ``provider`` (store page's job list)."""
        ...

    def get_search(self, search_id: int) -> SearchRecord | None:
        """Return the :class:`SearchRecord` for ``search_id``, or ``None``."""
        ...

    def count_articles_for_search(self, search_id: int) -> int:
        """Return how many articles are linked to ``search_id``."""
        ...

    def get_article(self, article_id: int) -> dict[str, Any] | None:
        """Return the raw ``articles`` row for ``article_id``, or ``None``."""
        ...

    def get_article_history(self, article_id: int) -> list[dict[str, Any]]:
        """Return ``article_history`` rows for ``article_id``, most recent first."""
        ...

    def get_recent_prices(
        self, article_ids: Sequence[int], *, limit: int = 12
    ) -> dict[int, list[float]]:
        """Return up to ``limit`` recorded old prices per article, newest first.

        Articles without a recorded price are absent from the result.
        """
        ...

    def get_article_preview(self, article_id: int) -> tuple[str | None, str | None]:
        """Return ``(preview_image_url, preview_checked_at)``, or ``(None, None)`` if unset."""
        ...

    def set_article_preview(self, article_id: int, image_url: str | None, checked_at: str) -> None:
        """Persist the resolved (or failed, as ``None``) preview image and the check timestamp."""
        ...

    def list_searches_for_article(self, article_id: int) -> list[dict[str, Any]]:
        """Return every search (with per-search status) that ``article_id`` appears in."""
        ...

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

        ``drops`` lists products whose latest price change is a drop dated
        ``since`` or later; ``lowest`` ignores ``since`` and lists products at
        their lowest recorded price. Each row has ``article_id``, ``provider``,
        ``title``, ``price``, ``old_price`` and ``last_seen_at``, the newest
        among the enabled searches where the product is active.
        """
        ...

    def search_articles_by_title(
        self,
        words: Sequence[str],
        *,
        limit: int = 10,
    ) -> list[dict[str, Any]]:
        """Return products whose title contains every word, current ones first.

        Words match literally, in any order. Each row has ``article_id``,
        ``provider``, ``title``, ``price``, ``is_current`` (active, and active
        in an enabled search) and ``last_seen_at``, the newest in any search or
        ``None``. No words give no rows.
        """
        ...

    def list_search_articles_page(
        self,
        search_id: int,
        *,
        cursor: str | None = None,
        limit: int = 20,
        sort: ResultsSort = "recent",
        availability: ResultsAvailability = "all",
    ) -> tuple[list[dict[str, Any]], str | None]:
        """Return one page of the articles found by ``search_id``.

        Args:
            search_id: The search whose articles are listed.
            cursor: Opaque value returned with the previous page, or ``None``
                for the first page.
            limit: Maximum number of rows in the page.
            sort: ``recent`` orders by last-seen time (keyset pagination).
                ``drop`` orders by the largest percentage drop from the last
                recorded price, ``price_asc`` and ``price_desc`` by current
                price; these three use offset pagination. Ties go to the
                newest article id.
            availability: ``available`` keeps only articles whose status in this
                search is ``active`` or ``on_hold``.

        Returns:
            The rows and the cursor for the next page, or ``None`` when there
            are no more rows.

        Raises:
            ValueError: If ``cursor`` is malformed, or comes from another sort
                or, for offset pagination, another availability.
        """
        ...


# ---------------------------------------------------------------------------
# Shared JSON and Keyset-Cursor Helpers
# ---------------------------------------------------------------------------


def _json_dumps_compact(data: dict[str, Any] | None) -> str | None:
    if not data:
        return None
    return json.dumps(data, ensure_ascii=False, sort_keys=True)


def _encode_page_cursor(last_seen_at: str, article_id: int) -> str:
    return f"{last_seen_at}::{article_id}"


def _decode_page_cursor(cursor: str) -> tuple[str, int]:
    last_seen_at, _, article_id = cursor.rpartition("::")
    datetime_lib.fromisoformat(last_seen_at)  # raises ValueError if it is not a date
    return last_seen_at, _decode_cursor_number(article_id)


def _encode_offset_cursor(sort: str, availability: str, offset: int) -> str:
    return f"{sort}:{availability}:{offset}"


def _decode_offset_cursor(cursor: str, sort: str, availability: str) -> int:
    prefix = f"{sort}:{availability}:"
    if not cursor.startswith(prefix):
        raise ValueError("Cursor belongs to another sort or availability.")
    return _decode_cursor_number(cursor.removeprefix(prefix))


def _decode_cursor_number(text: str) -> int:
    # The length limit keeps the value inside a signed 64-bit database integer.
    if not (text.isascii() and text.isdigit() and len(text) <= 18):
        raise ValueError("Cursor does not end in a valid number.")
    return int(text)


def _json_loads_dict(raw: Any) -> dict[str, Any] | None:
    if not raw:
        return None
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, (bytes, bytearray)):
        raw = raw.decode("utf-8", errors="replace")
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw)
            return parsed if isinstance(parsed, dict) else None
        except ValueError:
            return None
    return None


# ---------------------------------------------------------------------------
# Shared Row Mappers
# ---------------------------------------------------------------------------
#
# Pure dict-in, dataclass-out mappers with no SQL dialect dependency. Callers
# must pass a plain ``dict`` row (e.g. via ``dict(row)``), never a driver's
# native row object, since ``sqlite3.Row`` does not support ``.get()``.


def row_to_store_record(row: dict[str, Any]) -> StoreRecord:
    return StoreRecord(
        store_key=str(row["store_key"]),
        display_name=str(row["display_name"]),
        is_enabled=bool(row.get("is_enabled", 1)),
        schedule_interval_seconds=row.get("schedule_interval_seconds"),
        created_at=str(row.get("created_at") or ""),
        updated_at=str(row.get("updated_at") or ""),
    )


def row_to_notification_rule_record(
    row: dict[str, Any], *, scope: str, scope_key: str
) -> NotificationRuleRecord:
    return NotificationRuleRecord(
        id=int(row["id"]),
        scope=scope,
        scope_key=scope_key,
        event_type=str(row["event_type"]),
        mode=str(row["mode"]),
        threshold_percent=row.get("threshold_percent"),
        channel_kind=str(row.get("channel_kind") or "telegram"),
        channel_config=_json_loads_dict(row.get("channel_config")),
        is_enabled=bool(row.get("is_enabled", 1)),
        updated_at=str(row.get("updated_at") or ""),
    )


def row_to_search_record(row: dict[str, Any]) -> SearchRecord:
    return SearchRecord(
        id=int(row["id"]),
        provider=str(row["provider"]),
        job_id=str(row["job_id"]),
        storage_path=str(row["storage_path"]),
        is_enabled=bool(row.get("is_enabled", 1)),
        is_first_run=bool(row.get("is_first_run", 1)),
        query_text=row.get("query_text"),
        resolved_url=row.get("resolved_url"),
        filter_config=_json_loads_dict(row.get("filter_config")),
        last_status=row.get("last_status"),
        blocked_reason=row.get("blocked_reason"),
        last_synced_at=row.get("last_synced_at"),
    )
