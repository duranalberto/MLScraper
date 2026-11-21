"""Mercado Libre provider motor implementation."""

from __future__ import annotations

from shared.scraping.motor import Motor

from .parser import MercadoLibreSearchPageStrategy


class MercadoLibre(Motor):
    """Mercado Libre scraping motor supporting DOM and Nordic JSON state strategies."""

    PROVIDER_KEY = "ml"
    PAGE_STRATEGY = MercadoLibreSearchPageStrategy()
