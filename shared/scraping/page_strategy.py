"""Strategy contracts and result value objects for scraping listing pages.

Providers implement :class:`PageScrapeStrategy` to parse a single fetched HTML
document into a :class:`PageScrapeResult`.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol, runtime_checkable


@dataclass(frozen=True)
class PageScrapeResult:
    """Normalized result produced by a page-scraping strategy.

    Args:
        items: Extracted product dictionaries with ``identifier``, ``title``,
            ``price``, and ``url``.
        next_url: URL of the next page when pagination continues, or ``None``.
        blocked_reason: Machine-readable reason when anti-bot or login gating
            was detected on the page.
        incomplete_reason: Machine-readable reason when the expected results
            container or payload was missing.
        incomplete: Boolean flag indicating the page could not be parsed
            completely and missing-item reconciliation must be skipped.
    """

    items: list[dict[str, Any]]
    next_url: str | None = None
    blocked_reason: str | None = None
    incomplete_reason: str | None = None
    incomplete: bool = False

    @property
    def is_incomplete(self) -> bool:
        """Return ``True`` when the page failed completeness or block checks."""
        return bool(self.incomplete or self.blocked_reason or self.incomplete_reason)


@runtime_checkable
class PageScrapeStrategy(Protocol):
    """Strategy contract for extracting items and pagination from a page."""

    def parse_page(
        self,
        content: str,
        url: str,
        *,
        job_id: str = "",
    ) -> PageScrapeResult:
        """Parse fetched page ``content`` from ``url`` into a :class:`PageScrapeResult`."""
        ...
