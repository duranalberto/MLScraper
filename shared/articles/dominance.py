"""Strict Status Dominance rule for cross-search store-global article status.

Pulled out of :class:`shared.articles.catalog.ProviderCatalog` so the rule
itself — pure data in, pure data out, no locking, no I/O — can be reasoned
about and tested in isolation from catalog hydration, persistence, and
locking concerns.
"""

from __future__ import annotations

from typing import Sequence

from utils.db import SearchArticleState

from .status import Status


def compute_dominant_status(states: Sequence[SearchArticleState]) -> tuple[Status, int]:
    """Compute the store-global ``(status, hold_misses)`` for one article.

    Strict Dominance: the article is ``active`` if any ``states`` entry is
    active, ``on_hold`` if none are active but at least one is on hold (using
    the smallest ``hold_misses`` among the on-hold entries), and ``finished``
    only when every entry has finished. Callers should pass only the
    *enabled* search memberships when any exist, falling back to all of them
    otherwise — this function has no opinion on which states are eligible,
    only on how to combine whichever states it's given.
    """
    if any(state.status == Status.active.value for state in states):
        return Status.active, 0

    on_hold_states = [state for state in states if state.status == Status.on_hold.value]
    if on_hold_states:
        return Status.on_hold, min(max(1, state.hold_misses) for state in on_hold_states)

    return Status.finished, 0
