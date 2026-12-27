"""Pydantic request/response models for the stores/jobs/articles API."""

from __future__ import annotations

from typing import Any, Optional

from pydantic import BaseModel

NOTIFICATION_EVENT_TYPES = ("new_item", "price_drop")


class NotificationRuleOut(BaseModel):
    event_type: str
    mode: str
    threshold_percent: Optional[float] = None
    channel_kind: str = "telegram"
    channel_config: Optional[dict[str, Any]] = None


class NotificationRuleIn(BaseModel):
    event_type: str
    mode: str
    threshold_percent: Optional[float] = None
    channel_kind: str = "telegram"
    channel_config: Optional[dict[str, Any]] = None
    is_enabled: bool = True


class SettingsIn(BaseModel):
    """PATCH body for a store's or a job's settings.

    A field left out of the request body is untouched. Passing
    ``schedule_interval_seconds: null`` explicitly clears that override (so
    the level falls back to its parent in the hierarchy).
    """

    schedule_interval_seconds: Optional[int] = None
    notification_rules: Optional[list[NotificationRuleIn]] = None


class StoreOut(BaseModel):
    store_key: str
    display_name: str
    is_enabled: bool
    job_count: int
    resolved_schedule_interval_seconds: float
    check_times: Optional[list[str]] = None
    check_timezone: Optional[str] = None
    enabled_job_count: int
    blocked_job_count: int
    incomplete_job_count: int
    last_checked_at: Optional[str] = None
    paused_until: Optional[str] = None
    pause_covers_all: bool = False


class StoreDetailOut(StoreOut):
    schedule_interval_seconds_override: Optional[int] = None
    notification_rules: list[NotificationRuleOut]


class JobOut(BaseModel):
    search_id: int
    provider: str
    job_id: str
    query_text: Optional[str] = None
    last_status: Optional[str] = None
    article_count: int
    resolved_schedule_interval_seconds: float
    check_times: Optional[list[str]] = None
    check_timezone: Optional[str] = None
    importance: Optional[str] = None


class JobDetailOut(JobOut):
    schedule_interval_seconds_override: Optional[int] = None
    is_first_run: bool
    last_synced_at: Optional[str] = None
    notification_rules: list[NotificationRuleOut]


class DealOut(BaseModel):
    """One deal on the home page.

    ``old_price`` is the price before the drop for ``drops``, and the highest
    recorded price for ``lowest``. ``last_seen_at`` is the newest time the
    product was seen by an enabled search where it is active, as stored (local
    time without a zone).
    """

    article_id: int
    provider: str
    title: str
    price: float
    old_price: float
    percent_below: float
    last_seen_at: str


class ArticleSummaryOut(BaseModel):
    article_id: int
    identifier: str
    title: str
    price: float
    previous_price: Optional[float] = None
    percent_change: Optional[float] = None
    price_trend: list[float]
    url: str
    search_status: str
    first_seen_at: str
    last_seen_at: str


class ArticlesPageOut(BaseModel):
    items: list[ArticleSummaryOut]
    next_cursor: Optional[str] = None


class ArticleSearchOut(BaseModel):
    """One product found by title.

    ``is_current`` means the product is active, and active in a search that is
    turned on. ``last_seen_at`` is the newest sighting in any search, as stored
    (local time without a zone).
    """

    article_id: int
    provider: str
    title: str
    price: float
    is_current: bool
    last_seen_at: Optional[str] = None


class ArticleAppearsInOut(BaseModel):
    search_id: int
    provider: str
    job_id: str
    query_text: Optional[str] = None
    search_status: str
    last_seen_at: str


class ArticleHistoryEntryOut(BaseModel):
    recorded_at: str
    title: Optional[str] = None
    price: Optional[float] = None


class ArticlePreviewOut(BaseModel):
    image_url: Optional[str] = None


class ArticleDetailOut(BaseModel):
    article_id: int
    provider: str
    identifier: str
    title: str
    price: float
    initial_price: float
    lowest_price: float
    lowest_price_at: Optional[str] = None
    highest_price: float
    highest_price_at: Optional[str] = None
    url: str
    status: str
    created_at: str
    last_updated: Optional[str] = None
    history: list[ArticleHistoryEntryOut]
    appears_in: list[ArticleAppearsInOut]
