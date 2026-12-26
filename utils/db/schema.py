"""Relational schema DDL and the provider/store key-normalization helper.

Defines the 12-table MySQL/MariaDB and SQLite DDL used by
:class:`utils.db.mysql_backend.MySQLPersistenceBackend` and
:class:`utils.db.sqlite_backend.SQLitePersistenceBackend`, and
:func:`normalize_provider_key`, the single place that maps a provider name or
storage-path prefix to its canonical short store key (``az``/``lv``/``ml``/``ph``).
"""

from __future__ import annotations

PROVIDER_STORAGE_PREFIX_TO_KEY: dict[str, str] = {
    "amazon": "az",
    "liverpool": "lv",
    "mercado_libre": "ml",
    "palacio_de_hierro": "ph",
    "az": "az",
    "lv": "lv",
    "ml": "ml",
    "ph": "ph",
}


def normalize_provider_key(provider_or_path: str) -> str:
    """Normalize a provider key or storage path prefix to canonical short key."""
    cleaned = str(provider_or_path or "").strip().lower()
    if "/" in cleaned:
        cleaned = cleaned.split("/", 1)[0]
    return PROVIDER_STORAGE_PREFIX_TO_KEY.get(cleaned, cleaned or "unknown")


# ---------------------------------------------------------------------------
# Complete 12-Table MySQL 8.0 / MariaDB DDL Specification
# ---------------------------------------------------------------------------

MYSQL_SCHEMA_DDL: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS articles (
        id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
        provider VARCHAR(16) NOT NULL COMMENT 'Store key: az, lv, ml, ph',
        identifier VARCHAR(2048) NOT NULL COMMENT 'Store-native product ID (ASIN, MLM, SKU, or legacy URL)',
        title TEXT NOT NULL,
        price DECIMAL(16, 2) NOT NULL DEFAULT 0.00,
        initial_price DECIMAL(16, 2) NOT NULL DEFAULT 0.00 COMMENT 'Price when first discovered',
        lowest_price DECIMAL(16, 2) NOT NULL DEFAULT 0.00 COMMENT 'All-time lowest price observed',
        lowest_price_at VARCHAR(64) DEFAULT NULL COMMENT 'Timestamp when lowest_price was observed',
        highest_price DECIMAL(16, 2) NOT NULL DEFAULT 0.00 COMMENT 'All-time highest price observed',
        highest_price_at VARCHAR(64) DEFAULT NULL COMMENT 'Timestamp when highest_price was observed',
        url TEXT NOT NULL,
        status VARCHAR(32) NOT NULL DEFAULT 'active' COMMENT 'Store-global status: active | on_hold | finished',
        hold_misses INT NOT NULL DEFAULT 0 COMMENT 'Store-global summary miss counter',
        created_at VARCHAR(64) NOT NULL COMMENT 'First seen timestamp (matches Article.datetime)',
        last_updated VARCHAR(64) DEFAULT NULL COMMENT 'Last price/title update timestamp',
        last_fetched_epoch DOUBLE NOT NULL DEFAULT 0.0 COMMENT 'Monotonic epoch guard against stale CDN pages',
        version BIGINT UNSIGNED NOT NULL DEFAULT 1 COMMENT 'Optimistic concurrency version counter',
        PRIMARY KEY (id),
        UNIQUE KEY uk_articles_provider_identifier (provider, identifier(512)),
        KEY idx_articles_provider_status (provider, status),
        KEY idx_articles_last_updated (provider, last_updated)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """,
    """
    CREATE TABLE IF NOT EXISTS article_history (
        id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
        article_id BIGINT UNSIGNED NOT NULL,
        recorded_at VARCHAR(64) NOT NULL COMMENT 'Timestamp associated with the previous state',
        title TEXT DEFAULT NULL COMMENT 'Previous title if title changed',
        price DECIMAL(16, 2) DEFAULT NULL COMMENT 'Previous price if price changed',
        PRIMARY KEY (id),
        KEY idx_article_history_article_id (article_id, id),
        CONSTRAINT fk_article_history_article
            FOREIGN KEY (article_id) REFERENCES articles (id)
            ON DELETE CASCADE
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """,
    """
    CREATE TABLE IF NOT EXISTS article_status_history (
        id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
        article_id BIGINT UNSIGNED NOT NULL,
        recorded_at VARCHAR(64) NOT NULL,
        status VARCHAR(32) NOT NULL COMMENT 'Lifecycle transition: active | finished',
        PRIMARY KEY (id),
        KEY idx_article_status_history_article_id (article_id, id),
        CONSTRAINT fk_article_status_history_article
            FOREIGN KEY (article_id) REFERENCES articles (id)
            ON DELETE CASCADE
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """,
    """
    CREATE TABLE IF NOT EXISTS searches (
        id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
        provider VARCHAR(16) NOT NULL COMMENT 'Store key: az, lv, ml, ph',
        job_id VARCHAR(255) NOT NULL COMMENT 'Human-readable job_id from jobs.yaml',
        storage_path VARCHAR(255) NOT NULL COMMENT 'Stable unique search key, e.g. amazon/macbook.json (not a file path)',
        is_enabled TINYINT(1) NOT NULL DEFAULT 1 COMMENT '1 if active in jobs.yaml, 0 if archived/commented-out',
        is_first_run TINYINT(1) NOT NULL DEFAULT 1 COMMENT '1 until the search completes its first scrape cycle',
        query_text TEXT DEFAULT NULL COMMENT 'Search query string if query-based',
        resolved_url TEXT DEFAULT NULL COMMENT 'Target entry URL built by provider factory',
        filter_config JSON DEFAULT NULL COMMENT 'JSON object of seller, brand, page, category, state, talla',
        last_status VARCHAR(32) DEFAULT NULL COMMENT 'ok | incomplete | blocked',
        blocked_reason VARCHAR(128) DEFAULT NULL COMMENT 'Last anti-bot or HTTP error code if blocked',
        last_synced_at VARCHAR(64) DEFAULT NULL COMMENT 'Timestamp of last completed scrape cycle',
        PRIMARY KEY (id),
        UNIQUE KEY uk_searches_provider_job_id (provider, job_id),
        UNIQUE KEY uk_searches_storage_path (storage_path),
        KEY idx_searches_provider_enabled (provider, is_enabled)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """,
    """
    CREATE TABLE IF NOT EXISTS search_articles (
        search_id BIGINT UNSIGNED NOT NULL,
        article_id BIGINT UNSIGNED NOT NULL,
        status VARCHAR(32) NOT NULL DEFAULT 'active' COMMENT 'Per-search status: active | on_hold | finished',
        hold_misses INT NOT NULL DEFAULT 0 COMMENT 'Consecutive missed scrape cycles in this specific search',
        first_seen_at VARCHAR(64) NOT NULL,
        last_seen_at VARCHAR(64) NOT NULL,
        PRIMARY KEY (search_id, article_id),
        KEY idx_search_articles_article_status (article_id, status),
        KEY idx_search_articles_search_status (search_id, status),
        CONSTRAINT fk_search_articles_search
            FOREIGN KEY (search_id) REFERENCES searches (id)
            ON DELETE CASCADE,
        CONSTRAINT fk_search_articles_article
            FOREIGN KEY (article_id) REFERENCES articles (id)
            ON DELETE CASCADE
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """,
    """
    CREATE TABLE IF NOT EXISTS notification_events (
        id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
        article_id BIGINT UNSIGNED NOT NULL,
        search_id BIGINT UNSIGNED DEFAULT NULL,
        event_type VARCHAR(32) NOT NULL COMMENT 'new_element | price_drop',
        old_price DECIMAL(16, 2) DEFAULT NULL,
        new_price DECIMAL(16, 2) NOT NULL,
        percent_change DECIMAL(8, 2) DEFAULT NULL,
        observer_name VARCHAR(64) NOT NULL DEFAULT 'telegram',
        delivery_status VARCHAR(32) NOT NULL DEFAULT 'sent' COMMENT 'sent | failed',
        error_message TEXT DEFAULT NULL,
        created_at VARCHAR(64) NOT NULL,
        PRIMARY KEY (id),
        KEY idx_notification_events_article (article_id, event_type, new_price),
        KEY idx_notification_events_created_at (created_at),
        CONSTRAINT fk_notification_events_article
            FOREIGN KEY (article_id) REFERENCES articles (id)
            ON DELETE CASCADE,
        CONSTRAINT fk_notification_events_search
            FOREIGN KEY (search_id) REFERENCES searches (id)
            ON DELETE SET NULL
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """,
    """
    CREATE TABLE IF NOT EXISTS scrape_runs (
        id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
        search_id BIGINT UNSIGNED NOT NULL,
        provider VARCHAR(16) NOT NULL,
        started_at VARCHAR(64) NOT NULL,
        finished_at VARCHAR(64) NOT NULL,
        duration_s DOUBLE NOT NULL DEFAULT 0.0,
        pages_fetched INT NOT NULL DEFAULT 0,
        scraped_count INT NOT NULL DEFAULT 0,
        new_count INT NOT NULL DEFAULT 0,
        updated_count INT NOT NULL DEFAULT 0,
        missing_count INT NOT NULL DEFAULT 0,
        status VARCHAR(32) NOT NULL COMMENT 'ok | incomplete | blocked',
        error_reason VARCHAR(128) DEFAULT NULL,
        PRIMARY KEY (id),
        KEY idx_scrape_runs_search_started (search_id, started_at),
        KEY idx_scrape_runs_provider_status (provider, status),
        CONSTRAINT fk_scrape_runs_search
            FOREIGN KEY (search_id) REFERENCES searches (id)
            ON DELETE CASCADE
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """,
    """
    CREATE TABLE IF NOT EXISTS provider_url_cache (
        provider VARCHAR(16) NOT NULL,
        cache_key VARCHAR(255) NOT NULL COMMENT 'e.g. query::page_name',
        resolved_segment TEXT NOT NULL,
        resolved_url TEXT NOT NULL,
        updated_at VARCHAR(64) NOT NULL,
        PRIMARY KEY (provider, cache_key)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """,
    """
    CREATE TABLE IF NOT EXISTS stores (
        store_key VARCHAR(16) NOT NULL COMMENT 'Canonical store/provider key: az, lv, ml, ph',
        display_name VARCHAR(64) NOT NULL,
        is_enabled TINYINT(1) NOT NULL DEFAULT 1,
        schedule_interval_seconds INT DEFAULT NULL COMMENT 'Store-level override; NULL inherits system default',
        created_at VARCHAR(64) NOT NULL,
        updated_at VARCHAR(64) NOT NULL,
        PRIMARY KEY (store_key)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """,
    """
    CREATE TABLE IF NOT EXISTS store_notification_rules (
        id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
        store_key VARCHAR(16) NOT NULL,
        event_type VARCHAR(32) NOT NULL COMMENT 'new_item | price_drop',
        mode VARCHAR(16) NOT NULL COMMENT 'off | always | threshold',
        threshold_percent DECIMAL(6, 2) DEFAULT NULL,
        channel_kind VARCHAR(32) NOT NULL DEFAULT 'telegram',
        channel_config JSON DEFAULT NULL COMMENT 'e.g. {"chat_id": "..."}',
        is_enabled TINYINT(1) NOT NULL DEFAULT 1,
        updated_at VARCHAR(64) NOT NULL,
        PRIMARY KEY (id),
        UNIQUE KEY uk_store_notification_rules (store_key, event_type),
        CONSTRAINT fk_store_notification_rules_store
            FOREIGN KEY (store_key) REFERENCES stores (store_key)
            ON DELETE CASCADE
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """,
    """
    CREATE TABLE IF NOT EXISTS job_notification_rules (
        id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
        search_id BIGINT UNSIGNED NOT NULL,
        event_type VARCHAR(32) NOT NULL COMMENT 'new_item | price_drop',
        mode VARCHAR(16) NOT NULL COMMENT 'off | always | threshold',
        threshold_percent DECIMAL(6, 2) DEFAULT NULL,
        channel_kind VARCHAR(32) NOT NULL DEFAULT 'telegram',
        channel_config JSON DEFAULT NULL COMMENT 'e.g. {"chat_id": "..."}',
        is_enabled TINYINT(1) NOT NULL DEFAULT 1,
        updated_at VARCHAR(64) NOT NULL,
        PRIMARY KEY (id),
        UNIQUE KEY uk_job_notification_rules (search_id, event_type),
        CONSTRAINT fk_job_notification_rules_search
            FOREIGN KEY (search_id) REFERENCES searches (id)
            ON DELETE CASCADE
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """,
    """
    CREATE TABLE IF NOT EXISTS block_cooldowns (
        provider VARCHAR(16) NOT NULL COMMENT 'Store key: az, lv, ml, ph',
        search_id BIGINT UNSIGNED NOT NULL DEFAULT 0 COMMENT '0 = whole store',
        reason VARCHAR(128) NOT NULL,
        consecutive_blocks INT NOT NULL DEFAULT 0,
        blocked_until_epoch DOUBLE NOT NULL DEFAULT 0,
        updated_at VARCHAR(64) NOT NULL,
        PRIMARY KEY (provider, search_id)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """,
)

SQLITE_SCHEMA_DDL: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS articles (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        provider TEXT NOT NULL,
        identifier TEXT NOT NULL,
        title TEXT NOT NULL,
        price REAL NOT NULL DEFAULT 0.0,
        initial_price REAL NOT NULL DEFAULT 0.0,
        lowest_price REAL NOT NULL DEFAULT 0.0,
        lowest_price_at TEXT DEFAULT NULL,
        highest_price REAL NOT NULL DEFAULT 0.0,
        highest_price_at TEXT DEFAULT NULL,
        url TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'active',
        hold_misses INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL,
        last_updated TEXT DEFAULT NULL,
        last_fetched_epoch REAL NOT NULL DEFAULT 0.0,
        version INTEGER NOT NULL DEFAULT 1,
        UNIQUE (provider, identifier)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS article_history (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        article_id INTEGER NOT NULL,
        recorded_at TEXT NOT NULL,
        title TEXT DEFAULT NULL,
        price REAL DEFAULT NULL,
        FOREIGN KEY (article_id) REFERENCES articles (id) ON DELETE CASCADE
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS article_status_history (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        article_id INTEGER NOT NULL,
        recorded_at TEXT NOT NULL,
        status TEXT NOT NULL,
        FOREIGN KEY (article_id) REFERENCES articles (id) ON DELETE CASCADE
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS searches (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        provider TEXT NOT NULL,
        job_id TEXT NOT NULL,
        storage_path TEXT NOT NULL,
        is_enabled INTEGER NOT NULL DEFAULT 1,
        is_first_run INTEGER NOT NULL DEFAULT 1,
        query_text TEXT DEFAULT NULL,
        resolved_url TEXT DEFAULT NULL,
        filter_config TEXT DEFAULT NULL,
        last_status TEXT DEFAULT NULL,
        blocked_reason TEXT DEFAULT NULL,
        last_synced_at TEXT DEFAULT NULL,
        UNIQUE (provider, job_id),
        UNIQUE (storage_path)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS search_articles (
        search_id INTEGER NOT NULL,
        article_id INTEGER NOT NULL,
        status TEXT NOT NULL DEFAULT 'active',
        hold_misses INTEGER NOT NULL DEFAULT 0,
        first_seen_at TEXT NOT NULL,
        last_seen_at TEXT NOT NULL,
        PRIMARY KEY (search_id, article_id),
        FOREIGN KEY (search_id) REFERENCES searches (id) ON DELETE CASCADE,
        FOREIGN KEY (article_id) REFERENCES articles (id) ON DELETE CASCADE
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS notification_events (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        article_id INTEGER NOT NULL,
        search_id INTEGER DEFAULT NULL,
        event_type TEXT NOT NULL,
        old_price REAL DEFAULT NULL,
        new_price REAL NOT NULL,
        percent_change REAL DEFAULT NULL,
        observer_name TEXT NOT NULL DEFAULT 'telegram',
        delivery_status TEXT NOT NULL DEFAULT 'sent',
        error_message TEXT DEFAULT NULL,
        created_at TEXT NOT NULL,
        FOREIGN KEY (article_id) REFERENCES articles (id) ON DELETE CASCADE,
        FOREIGN KEY (search_id) REFERENCES searches (id) ON DELETE SET NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS scrape_runs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        search_id INTEGER NOT NULL,
        provider TEXT NOT NULL,
        started_at TEXT NOT NULL,
        finished_at TEXT NOT NULL,
        duration_s REAL NOT NULL DEFAULT 0.0,
        pages_fetched INTEGER NOT NULL DEFAULT 0,
        scraped_count INTEGER NOT NULL DEFAULT 0,
        new_count INTEGER NOT NULL DEFAULT 0,
        updated_count INTEGER NOT NULL DEFAULT 0,
        missing_count INTEGER NOT NULL DEFAULT 0,
        status TEXT NOT NULL,
        error_reason TEXT DEFAULT NULL,
        FOREIGN KEY (search_id) REFERENCES searches (id) ON DELETE CASCADE
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS provider_url_cache (
        provider TEXT NOT NULL,
        cache_key TEXT NOT NULL,
        resolved_segment TEXT NOT NULL,
        resolved_url TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        PRIMARY KEY (provider, cache_key)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS stores (
        store_key TEXT PRIMARY KEY,
        display_name TEXT NOT NULL,
        is_enabled INTEGER NOT NULL DEFAULT 1,
        schedule_interval_seconds INTEGER DEFAULT NULL,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS store_notification_rules (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        store_key TEXT NOT NULL,
        event_type TEXT NOT NULL,
        mode TEXT NOT NULL,
        threshold_percent REAL DEFAULT NULL,
        channel_kind TEXT NOT NULL DEFAULT 'telegram',
        channel_config TEXT DEFAULT NULL,
        is_enabled INTEGER NOT NULL DEFAULT 1,
        updated_at TEXT NOT NULL,
        UNIQUE (store_key, event_type),
        FOREIGN KEY (store_key) REFERENCES stores (store_key) ON DELETE CASCADE
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS job_notification_rules (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        search_id INTEGER NOT NULL,
        event_type TEXT NOT NULL,
        mode TEXT NOT NULL,
        threshold_percent REAL DEFAULT NULL,
        channel_kind TEXT NOT NULL DEFAULT 'telegram',
        channel_config TEXT DEFAULT NULL,
        is_enabled INTEGER NOT NULL DEFAULT 1,
        updated_at TEXT NOT NULL,
        UNIQUE (search_id, event_type),
        FOREIGN KEY (search_id) REFERENCES searches (id) ON DELETE CASCADE
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS block_cooldowns (
        provider TEXT NOT NULL,
        search_id INTEGER NOT NULL DEFAULT 0,
        reason TEXT NOT NULL,
        consecutive_blocks INTEGER NOT NULL DEFAULT 0,
        blocked_until_epoch REAL NOT NULL DEFAULT 0,
        updated_at TEXT NOT NULL,
        PRIMARY KEY (provider, search_id)
    )
    """,
)
