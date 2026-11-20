"""Article endpoint: detail, price/title history, and every job it appears in."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

from scraper.api.deps import require_backend
from scraper.api.schemas import (
    ArticleAppearsInOut,
    ArticleDetailOut,
    ArticleHistoryEntryOut,
)

router = APIRouter(prefix="/api/articles", tags=["articles"])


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
            )
            for row in appears_in
        ],
    )
