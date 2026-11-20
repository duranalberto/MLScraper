"""Canonical store registry.

A "store" is the same entity the rest of the codebase calls a "provider"
(``az``/``lv``/``ml``/``ph``, see :func:`utils.db.normalize_provider_key`).
This module is the single place that maps those keys to a display name for
the new settings/API layer, so the hierarchy introduced in
``shared/settings/resolver.py`` has one canonical list of stores to seed and
iterate, instead of re-deriving it from motor classes or job entries.
"""

from __future__ import annotations

STORE_DISPLAY_NAMES: dict[str, str] = {
    "az": "Amazon",
    "ml": "Mercado Libre",
    "lv": "Liverpool",
    "ph": "Palacio de Hierro",
}


def display_name_for(store_key: str) -> str:
    """Return the display name for ``store_key``, defaulting to the key itself."""
    return STORE_DISPLAY_NAMES.get(store_key, store_key)
