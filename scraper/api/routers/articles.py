"""Article endpoints: title search, detail, history and every job it appears in."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query
from pydantic import StringConstraints

from scraper.api.deps import require_backend
from scraper.api.schemas import (
    ArticleAppearsInOut,
    ArticleDetailOut,
    ArticleHistoryEntryOut,
    ArticlePreviewOut,
    ArticleSearchOut,
)
from utils.og_image import fetch_og_image

router = APIRouter(prefix="/api/articles", tags=["articles"])

_PREVIEW_SUCCESS_TTL = timedelta(days=30)
_PREVIEW_FAILURE_TTL = timedelta(days=7)


# Declared before "/{article_id}", which would otherwise capture "search".
@router.get("/search", response_model=list[ArticleSearchOut])
def search_articles(
    q: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=2, max_length=100), Query()
    ],
    limit: Annotated[int, Query(ge=1, le=20)] = 10,
) -> list[ArticleSearchOut]:
    """Find saved products by title, without contacting any store.

    Args:
        q: Words that must all be in the title, separated by whitespace.
        limit: Maximum number of products.

    Returns:
        Matching products, current ones first, then by newest update.
    """
    rows = require_backend().search_articles_by_title(q.split(), limit=limit)
    return [
        ArticleSearchOut(
            article_id=int(row["article_id"]),
            provider=str(row["provider"]),
            title=str(row["title"]),
            price=float(row["price"]),
            is_current=bool(row["is_current"]),
            last_seen_at=row["last_seen_at"],
        )
        for row in rows
    ]


@router.get("/{article_id}", response_model=ArticleDetailOut)
def get_article(article_id: int) -> ArticleDetailOut:
    backend = require_backend()
    article = backend.get_article(article_id)
    if article is None:
        raise HTTPException(status_code=404, detail=f"No article with id {article_id}.")

    history = backend.get_article_history(article_id)
    appears_in = backend.list_searches_for_article(article_id)

    return ArticleDetailOut(
        article_id=int(article["id"]),
        provider=str(article["provider"]),
        identifier=str(article["identifier"]),
        title=str(article["title"]),
        price=float(article["price"]),
        initial_price=float(article["initial_price"]),
        lowest_price=float(article["lowest_price"]),
        lowest_price_at=article.get("lowest_price_at"),
        highest_price=float(article["highest_price"]),
        highest_price_at=article.get("highest_price_at"),
        url=str(article["url"]),
        status=str(article["status"]),
        created_at=str(article["created_at"]),
        last_updated=article.get("last_updated"),
        history=[
            ArticleHistoryEntryOut(
                recorded_at=str(row["recorded_at"]),
                title=row.get("title"),
                price=row.get("price"),
            )
            for row in history
        ],
        appears_in=[
            ArticleAppearsInOut(
                search_id=int(row["id"]),
                provider=str(row["provider"]),
                job_id=str(row["job_id"]),
                query_text=row.get("query_text"),
                search_status=str(row["search_status"]),
                last_seen_at=str(row["last_seen_at"]),
            )
            for row in appears_in
        ],
    )


@router.get("/{article_id}/preview", response_model=ArticlePreviewOut)
def get_article_preview(article_id: int, cached_only: bool = False) -> ArticlePreviewOut:
    """Return the product's preview image, fetching the store page only when needed.

    Args:
        article_id: Identifier of the article to preview.
        cached_only: When true, answer from the stored preview alone (even if it
            has expired) and never contact the store.

    Returns:
        The preview image URL, or ``None`` when no image is known.

    Raises:
        HTTPException: 404 when no article has ``article_id``.
    """
    backend = require_backend()
    article = backend.get_article(article_id)
    if article is None:
        raise HTTPException(status_code=404, detail=f"No article with id {article_id}.")

    image_url, checked_at = backend.get_article_preview(article_id)
    if cached_only:
        return ArticlePreviewOut(image_url=image_url)

    is_cache_hit = False
    if checked_at is not None:
        try:
            checked_at_dt = datetime.fromisoformat(checked_at)
            ttl = _PREVIEW_SUCCESS_TTL if image_url is not None else _PREVIEW_FAILURE_TTL
            is_cache_hit = datetime.now() - checked_at_dt < ttl
        except ValueError:
            is_cache_hit = False

    if is_cache_hit:
        return ArticlePreviewOut(image_url=image_url)

    image_url = asyncio.run(fetch_og_image(str(article["url"])))
    backend.set_article_preview(article_id, image_url, checked_at=str(datetime.now()))
    return ArticlePreviewOut(image_url=image_url)
