"""Deals endpoint: recent price drops and products at their lowest recorded price.

Maps to the website's home page (deals list).
"""

from __future__ import annotations

from datetime import datetime, timedelta

from fastapi import APIRouter, HTTPException, Query

from scraper.api.deps import require_backend
from scraper.api.schemas import DealOut
from shared.stores import STORE_DISPLAY_NAMES
from utils.db import DealKind

router = APIRouter(prefix="/api/deals", tags=["deals"])


@router.get("", response_model=list[DealOut])
def list_deals(
    kind: DealKind = "drops",
    days: int = Query(7, ge=1, le=90),
    min_percent: float = Query(5, ge=0, le=100),
    store: str | None = None,
    limit: int = Query(12, ge=1, le=50),
) -> list[DealOut]:
    """Return the best current deals, largest percentage first.

    Args:
        kind: ``drops`` for recent price drops, ``lowest`` for products at their
            lowest recorded price.
        days: Age limit of a drop. Ignored by ``lowest``.
        min_percent: Smallest percentage below the old price to list.
        store: Store key to limit the list to; empty or omitted for all stores.
        limit: Maximum number of deals.

    Returns:
        The deals, empty when there are none.

    Raises:
        HTTPException: 400 when ``store`` is not a known store key.
    """
    if store and store not in STORE_DISPLAY_NAMES:
        raise HTTPException(status_code=400, detail=f"Unknown store '{store}'.")
    rows = require_backend().list_deals(
        kind,
        since=str(datetime.now() - timedelta(days=days)),
        min_percent=min_percent,
        provider=store or None,
        limit=limit,
    )
    deals: list[DealOut] = []
    for row in rows:
        price, old_price = float(row["price"]), float(row["old_price"])
        deals.append(
            DealOut(
                article_id=int(row["article_id"]),
                provider=str(row["provider"]),
                title=str(row["title"]),
                price=price,
                old_price=old_price,
                percent_below=round((old_price - price) / old_price * 100, 1),
                last_seen_at=str(row["last_seen_at"]),
            )
        )
    return deals
