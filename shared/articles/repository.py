"""Article persistence repository backed by a relational :class:`ProviderCatalog`."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from utils.db import ScrapeRunRecord, run_db_async

from .stream import Stream

if TYPE_CHECKING:
    from .catalog import ProviderCatalog

logger = logging.getLogger(__name__)


class ArticleRepository:
    """Hydrate and flush a search motor's streams through its store's :class:`ProviderCatalog`."""

    def __init__(
        self,
        storage_path: str,
        active: Stream,
        on_hold: Stream,
        finished: Stream,
        create_article: Any,
        debug: bool = True,
        *,
        catalog: ProviderCatalog,
        search_id: int = 0,
    ) -> None:
        self.storage_path = storage_path
        self.active = active
        self.on_hold = on_hold
        self.finished = finished
        self.create_article = create_article
        self.debug = debug
        self.catalog = catalog
        self.search_id = search_id

    def load(self) -> None:
        """Hydrate ``active``, ``on_hold``, and ``finished`` from the store's catalog."""
        self.catalog.ensure_hydrated(self.create_article)
        loaded = self.catalog.hydrate_search_streams(
            search_id=self.search_id,
            active=self.active,
            on_hold=self.on_hold,
            finished=self.finished,
        )
        if self.debug:
            logger.info(
                "Loaded %d article(s) from DB catalog for '%s' (active=%d, on_hold=%d, finished=%d).",
                loaded,
                self.storage_path,
                len(self.active),
                len(self.on_hold),
                len(self.finished),
            )

    async def save(
        self,
        articles: Any,
        *,
        is_first_run: bool = False,
        last_status: str = "ok",
        blocked_reason: str | None = None,
        global_status_updates: list[tuple[int, str, int, dict[str, Any] | None]] | None = None,
        scrape_run: ScrapeRunRecord | None = None,
    ) -> None:
        self.active.order_by_time()
        self.on_hold.order_by_time()
        self.finished.order_by_time()

        await run_db_async(
            self.catalog.flush_search_cycle,
            search_id=self.search_id,
            is_first_run=is_first_run,
            last_status=last_status,
            blocked_reason=blocked_reason,
            global_status_updates=global_status_updates,
            scrape_run=scrape_run,
        )
