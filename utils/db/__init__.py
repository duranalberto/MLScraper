"""Relational database engine, DDL schema, and persistence backends.

This package implements the relational persistence layer for MLScraper across
the following tables:

1. ``articles``: Store-global canonical product records keyed by
   ``(provider, identifier)`` with price watermarks (``initial_price``,
   ``lowest_price``, ``highest_price``), monotonic fetch epoch guard
   (``last_fetched_epoch``), and optimistic concurrency counter (``version``).
2. ``article_history``: Chronological price and title change log per article.
3. ``article_status_history``: Store-global ``active`` / ``finished`` lifecycle
   transition log per article.
4. ``searches``: Configured and historical search jobs with query/filter
   configuration, active/archived flag (``is_enabled``), and cycle status.
5. ``search_articles``: Many-to-many join table linking searches to canonical
   store articles with per-search ``status`` and ``hold_misses``.
6. ``notification_events``: Audit and idempotency log of dispatched alerts.
7. ``scrape_runs``: Per-cycle execution telemetry and anti-bot block diagnostics.
8. ``provider_url_cache``: Persistent cache of resolved provider URL tokens
   (such as Liverpool's encrypted seller-filtered URL segments).
9. ``stores``: One row per canonical store/provider key, holding the
   store-level schedule override (NULL inherits the system YAML default).
10. ``store_notification_rules``: Store-level notification rule overrides (mode,
    threshold, channel config) resolved by
    :class:`shared.settings.resolver.SettingsResolver`.
11. ``job_notification_rules``: Same shape, scoped to one search.
12. ``block_cooldowns``: Persisted, escalating cooldown after a bot challenge
    or rate limit, per store (``search_id`` 0) or per search.

Split across submodules by responsibility:

- :mod:`utils.db.schema`: DDL and :func:`normalize_provider_key`.
- :mod:`utils.db.models`: DTOs and the :class:`PersistenceBackend` contract.
- :mod:`utils.db.dialect`: SQL differences between MySQL and SQLite.
- :mod:`utils.db.relational_backend`: persistence logic shared by both backends.
- :mod:`utils.db.mysql_backend` / :mod:`utils.db.sqlite_backend`: the two
  concrete relational backends.
- :mod:`utils.db.registry`: process-wide active-backend resolution.

This file re-exports the combined public surface so existing
``from utils.db import ...`` imports keep working unchanged.
"""

from __future__ import annotations

from .models import (
    MAX_DB_HISTORY,
    BlockCooldownRecord,
    DatabaseConfig,
    DealKind,
    NotificationEventRecord,
    NotificationRuleRecord,
    PersistenceBackend,
    ResultsAvailability,
    ResultsSort,
    ScrapeRunRecord,
    SearchArticleState,
    SearchRecord,
    StoreRecord,
    StoreSnapshot,
)
from .mysql_backend import MySQLPersistenceBackend
from .registry import (
    get_active_backend,
    get_persistence_backend,
    run_db_async,
    set_persistence_backend,
)
from .schema import (
    MYSQL_SCHEMA_DDL,
    PROVIDER_STORAGE_PREFIX_TO_KEY,
    SQLITE_SCHEMA_DDL,
    normalize_provider_key,
)
from .sqlite_backend import SQLitePersistenceBackend

__all__ = [
    "MAX_DB_HISTORY",
    "MYSQL_SCHEMA_DDL",
    "PROVIDER_STORAGE_PREFIX_TO_KEY",
    "SQLITE_SCHEMA_DDL",
    "BlockCooldownRecord",
    "DatabaseConfig",
    "DealKind",
    "MySQLPersistenceBackend",
    "NotificationEventRecord",
    "NotificationRuleRecord",
    "PersistenceBackend",
    "ResultsAvailability",
    "ResultsSort",
    "SQLitePersistenceBackend",
    "ScrapeRunRecord",
    "SearchArticleState",
    "SearchRecord",
    "StoreRecord",
    "StoreSnapshot",
    "get_active_backend",
    "get_persistence_backend",
    "normalize_provider_key",
    "run_db_async",
    "set_persistence_backend",
]
