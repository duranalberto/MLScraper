"""Static-file serving helper for a built single-page-application bundle.

`fastapi.staticfiles.StaticFiles(html=True)` serves `index.html` for a
directory-root request, but still returns a 404 for any other unmatched path
(e.g. a client-side route like `/stores/az`). `SPAStaticFiles` falls back to
serving `index.html` with a 200 for any path that isn't a real file on disk,
so client-side routing survives a direct load or a page refresh.
"""

from __future__ import annotations

from starlette.requests import Request
from starlette.responses import Response
from starlette.staticfiles import StaticFiles
from starlette.types import Scope


class SPAStaticFiles(StaticFiles):
    """`StaticFiles` that falls back to `index.html` instead of 404ing.

    Used to serve a built SPA (e.g. a Vite/React `dist/` directory) where the
    client-side router owns paths that don't correspond to real files.
    """

    async def get_response(self, path: str, scope: Scope) -> Response:
        try:
            return await super().get_response(path, scope)
        except Exception as exc:  # noqa: BLE001 - re-raise anything but a 404
            if getattr(exc, "status_code", None) != 404:
                raise
            request = Request(scope)
            return await super().get_response("index.html", request.scope)
