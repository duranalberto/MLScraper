"""Palacio de Hierro provider motor implementation."""

from __future__ import annotations

from shared.scraping.motor import Motor
from shared.scraping.page_strategy import PageScrapeStrategy

from .parser import BASE_DOMAIN, DEFAULT_PAGE_SIZE, PalacioConstructorPageStrategy

_DEFAULT_PAGE_SIZE = DEFAULT_PAGE_SIZE


class PalacioDeHierro(Motor):
    """Scrape Palacio de Hierro search and category listing pages."""

    PROVIDER_KEY = "ph"
    BASE_DOMAIN = BASE_DOMAIN
    PAGE_STRATEGY = PalacioConstructorPageStrategy(base_domain=BASE_DOMAIN)

    def __init__(
        self,
        job_id: str,
        url: str,
        *,
        storage_path: str,
        page_strategy: PageScrapeStrategy | None = None,
    ) -> None:
        strategy = page_strategy or PalacioConstructorPageStrategy(base_domain=self.BASE_DOMAIN)
        super().__init__(
            job_id,
            url,
            storage_path=storage_path,
            page_strategy=strategy,
        )
