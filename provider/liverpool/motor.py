"""Liverpool provider motor implementation."""

from __future__ import annotations

from shared.scraping.motor import Motor

from .parser import LiverpoolListingPageStrategy


class Liverpool(Motor):
    """Liverpool scraping motor supporting Next.js RSC and legacy payloads."""

    PROVIDER_KEY = "lv"
    RETRYABLE_STATUS_CODES = (404,)
    PAGE_STRATEGY = LiverpoolListingPageStrategy()
