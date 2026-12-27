"""Job (search) endpoints: list under a store, job detail, settings, results feed.

Maps to the website's search/job page: resolved config, settings panel,
paginated history, and the live WebSocket feed.
"""

from __future__ import annotations

import math
from typing import Optional

from fastapi import APIRouter, HTTPException, Query, WebSocket, WebSocketDisconnect

from scraper.api.deps import check_time_fields, require_backend
from scraper.api.schemas import (
    NOTIFICATION_EVENT_TYPES,
    ArticleSummaryOut,
    ArticlesPageOut,
    JobDetailOut,
    JobOut,
    NotificationRuleOut,
    SettingsIn,
)
from scraper.api.websocket import get_job_stream_hub
from shared.settings.resolver import get_settings_resolver
from utils.db import PersistenceBackend, ResultsAvailability, ResultsSort, SearchRecord

router = APIRouter(tags=["jobs"])


def _get_search_or_404(backend: PersistenceBackend, search_id: int) -> SearchRecord:
    search = backend.get_search(search_id)
    if search is None:
        raise HTTPException(status_code=404, detail=f"No job with id {search_id}.")
    return search


def _job_out(backend: PersistenceBackend, search: SearchRecord) -> JobOut:
    resolver = get_settings_resolver()
    return JobOut(
        search_id=search.id,
        provider=search.provider,
        job_id=search.job_id,
        query_text=search.query_text,
        last_status=search.last_status,
        article_count=backend.count_articles_for_search(search.id),
        resolved_schedule_interval_seconds=resolver.get_schedule_interval(
            search.provider, search.id
        ),
        **check_time_fields(search.provider, search.id),
        importance=resolver.get_job_importance(search.id),
    )


_PRICE_TREND_POINTS = 12


def _previous_price_and_change(
    old_prices: list[float], price: float
) -> tuple[Optional[float], Optional[float]]:
    """Derive ``(previous_price, percent_change)`` from the recorded old prices.

    ``article_history`` rows record the price as it was *before* each change,
    so the newest one is already the observation strictly before the current
    ``price``.

    Args:
        old_prices: Recorded old prices, newest first.
        price: Current price.

    Returns:
        Both values ``None`` without history; ``percent_change`` also ``None``
        when the previous price is 0.
    """
    if not old_prices:
        return None, None
    previous_price = old_prices[0]
    if previous_price == 0:
        return previous_price, None
    return previous_price, round((price - previous_price) / previous_price * 100, 1)


def _price_trend(old_prices: list[float], price: float) -> list[float]:
    """Build the price series behind an article's mini graph.

    Old prices of 0 or less are skipped, the current price is added, equal
    neighbors are merged and the last ``_PRICE_TREND_POINTS`` are kept.

    Args:
        old_prices: Recorded old prices, newest first.
        price: Current price.

    Returns:
        Prices oldest first, ending with the current one.
    """
    trend: list[float] = []
    for point in [*(old for old in reversed(old_prices) if old > 0), price]:
        if not trend or point != trend[-1]:
            trend.append(point)
    return trend[-_PRICE_TREND_POINTS:]


def _notification_rules_out(provider: str, search_id: int) -> list[NotificationRuleOut]:
    resolver = get_settings_resolver()
    return [
        NotificationRuleOut(
            event_type=event_type,
            mode=rule.mode,
            threshold_percent=rule.threshold_percent,
            channel_kind=rule.channel_kind,
            channel_config=rule.channel_config,
        )
        for event_type in NOTIFICATION_EVENT_TYPES
        for rule in (resolver.get_notification_rule(provider, search_id, event_type),)
    ]


@router.get("/api/stores/{store_key}/jobs", response_model=list[JobOut])
def list_jobs_for_store(store_key: str) -> list[JobOut]:
    backend = require_backend()
    return [_job_out(backend, search) for search in backend.list_searches_by_provider(store_key)]


@router.get("/api/jobs/{search_id}", response_model=JobDetailOut)
def get_job(search_id: int) -> JobDetailOut:
    backend = require_backend()
    search = _get_search_or_404(backend, search_id)
    resolver = get_settings_resolver()
    return JobDetailOut(
        search_id=search.id,
        provider=search.provider,
        job_id=search.job_id,
        query_text=search.query_text,
        last_status=search.last_status,
        article_count=backend.count_articles_for_search(search.id),
        resolved_schedule_interval_seconds=resolver.get_schedule_interval(
            search.provider, search.id
        ),
        **check_time_fields(search.provider, search.id),
        importance=resolver.get_job_importance(search.id),
        schedule_interval_seconds_override=backend.get_job_schedule(search.id),
        is_first_run=search.is_first_run,
        last_synced_at=search.last_synced_at,
        notification_rules=_notification_rules_out(search.provider, search.id),
    )


@router.patch("/api/jobs/{search_id}/settings", response_model=JobDetailOut)
def update_job_settings(search_id: int, payload: SettingsIn) -> JobDetailOut:
    backend = require_backend()
    search = _get_search_or_404(backend, search_id)
    resolver = get_settings_resolver()

    interval = payload.schedule_interval_seconds
    if interval is not None:
        # Checked before any write, so a refused request changes nothing.
        minimum = resolver.get_schedule_interval(search.provider)
        if interval < minimum:
            raise HTTPException(
                status_code=400,
                detail=(
                    "This job cannot run more often than its store. "
                    f"Use at least {math.ceil(minimum)} seconds or reset to default."
                ),
            )

    if "schedule_interval_seconds" in payload.model_fields_set:
        backend.set_job_schedule(search_id, payload.schedule_interval_seconds)

    if payload.notification_rules is not None:
        for rule in payload.notification_rules:
            if rule.event_type not in NOTIFICATION_EVENT_TYPES:
                raise HTTPException(
                    status_code=400, detail=f"Unknown event_type '{rule.event_type}'."
                )
            backend.upsert_job_notification_rule(
                search_id,
                rule.event_type,
                mode=rule.mode,
                threshold_percent=rule.threshold_percent,
                channel_kind=rule.channel_kind,
                channel_config=rule.channel_config,
                is_enabled=rule.is_enabled,
            )

    resolver.invalidate_job(search_id)
    return get_job(search_id)


@router.get("/api/jobs/{search_id}/results", response_model=ArticlesPageOut)
def get_job_results(
    search_id: int,
    cursor: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    sort: ResultsSort = Query(default="recent"),
    availability: ResultsAvailability = Query(default="all"),
) -> ArticlesPageOut:
    backend = require_backend()
    _get_search_or_404(backend, search_id)
    try:
        rows, next_cursor = backend.list_search_articles_page(
            search_id, cursor=cursor, limit=limit, sort=sort, availability=availability
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=400, detail="This page link has expired. Reload the results."
        ) from exc
    recent_prices = backend.get_recent_prices(
        [int(row["article_id"]) for row in rows], limit=_PRICE_TREND_POINTS
    )
    items = []
    for row in rows:
        article_id = int(row["article_id"])
        price = float(row["price"])
        old_prices = recent_prices.get(article_id, [])
        previous_price, percent_change = _previous_price_and_change(old_prices, price)
        items.append(
            ArticleSummaryOut(
                article_id=article_id,
                identifier=str(row["identifier"]),
                title=str(row["title"]),
                price=price,
                previous_price=previous_price,
                percent_change=percent_change,
                price_trend=_price_trend(old_prices, price),
                url=str(row["url"]),
                search_status=str(row["search_status"]),
                first_seen_at=str(row["first_seen_at"]),
                last_seen_at=str(row["last_seen_at"]),
            )
        )
    return ArticlesPageOut(items=items, next_cursor=next_cursor)


@router.websocket("/api/jobs/{search_id}/stream")
async def job_stream(websocket: WebSocket, search_id: int) -> None:
    """Live feed: every new/updated article for this job, regardless of notification rules."""
    await websocket.accept()
    hub = get_job_stream_hub()
    hub.subscribe(search_id, websocket)
    try:
        while True:
            # This endpoint only pushes; we just need to detect disconnects.
            await websocket.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        hub.unsubscribe(search_id, websocket)
