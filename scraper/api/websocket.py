"""Live-feed WebSocket hub.

Every scrape result (new or updated article) is published here regardless of
notification rules: the website's live feed always shows everything, while
notification rules (``shared/settings/resolver.py``) only control whether a
message is pushed to a channel like Telegram. See
``Scrapper._broadcast`` for the publish side and
``scraper/api/routers/jobs.py`` for the subscribe side.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Protocol, runtime_checkable

logger = logging.getLogger(__name__)


@runtime_checkable
class WebSocketLike(Protocol):
    """The only thing the hub needs from a WebSocket connection."""

    async def send_json(self, data: Any) -> None: ...


class JobStreamHub:
    """Fans out scrape events to WebSocket subscribers, keyed by ``search_id``."""

    def __init__(self) -> None:
        self._subscribers: dict[int, set[WebSocketLike]] = {}

    def subscribe(self, search_id: int, websocket: WebSocketLike) -> None:
        self._subscribers.setdefault(search_id, set()).add(websocket)

    def unsubscribe(self, search_id: int, websocket: WebSocketLike) -> None:
        subscribers = self._subscribers.get(search_id)
        if subscribers is None:
            return
        subscribers.discard(websocket)
        if not subscribers:
            del self._subscribers[search_id]

    async def publish(self, search_id: int, payload: dict[str, Any]) -> None:
        """Push ``payload`` to every subscriber of ``search_id``, if any."""
        if search_id <= 0:
            return
        subscribers = list(self._subscribers.get(search_id, ()))
        if not subscribers:
            return
        await asyncio.gather(
            *(self._send_safe(search_id, ws, payload) for ws in subscribers),
            return_exceptions=True,
        )

    async def _send_safe(
        self, search_id: int, websocket: WebSocketLike, payload: dict[str, Any]
    ) -> None:
        try:
            await websocket.send_json(payload)
        except Exception:
            logger.debug("Dropping dead WebSocket subscriber for search_id=%s", search_id)
            self.unsubscribe(search_id, websocket)


_HUB: JobStreamHub | None = None


def get_job_stream_hub() -> JobStreamHub:
    """Return the process-wide :class:`JobStreamHub` singleton."""
    global _HUB
    if _HUB is None:
        _HUB = JobStreamHub()
    return _HUB
