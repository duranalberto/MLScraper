"""Smoke tests for the SPA-fallback static mount in app.py.

Confirms the built frontend (frontend/dist) is served at ``/``, that
client-side routes (e.g. ``/stores/az``) fall back to the SPA shell instead
of 404ing, and that the SPA mount doesn't swallow ``/health`` or ``/api/...``.
"""

from __future__ import annotations

import os
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from app import DEFAULT_PORT, app, format_public_url, get_server_host, get_server_port
from shared.settings.resolver import set_settings_resolver
from utils.db import SQLitePersistenceBackend, set_persistence_backend

_FRONTEND_DIST = Path(__file__).parent.parent / "frontend" / "dist"


@unittest.skipUnless(
    _FRONTEND_DIST.is_dir(), "frontend/dist not built; run `npm run build` in frontend/"
)
class SpaStaticTests(unittest.TestCase):
    def setUp(self) -> None:
        self.backend = SQLitePersistenceBackend(":memory:")
        self.backend.ensure_schema()
        set_persistence_backend(self.backend)
        set_settings_resolver(None)
        self.client = TestClient(app)

    def tearDown(self) -> None:
        set_persistence_backend(None)
        set_settings_resolver(None)
        self.backend.close()

    def test_root_serves_spa_shell(self) -> None:
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn('<div id="root">', response.text)

    def test_client_side_route_falls_back_to_spa_shell(self) -> None:
        response = self.client.get("/stores/az")
        self.assertEqual(response.status_code, 200)
        self.assertIn('<div id="root">', response.text)

    def test_nested_client_side_route_falls_back_to_spa_shell(self) -> None:
        response = self.client.get("/articles/42")
        self.assertEqual(response.status_code, 200)
        self.assertIn('<div id="root">', response.text)

    def test_health_route_is_not_swallowed_by_spa_mount(self) -> None:
        response = self.client.get("/health")
        # 503 while the Scrapper is still "starting" is expected per app.py's
        # own docstring; what matters here is that it's app.py's JSON health
        # handler answering, not the SPA fallback.
        self.assertIn(response.status_code, (200, 503))
        body = response.json()
        self.assertNotIn("root", body)

    def test_api_route_is_not_swallowed_by_spa_mount(self) -> None:
        response = self.client.get("/api/stores")
        self.assertEqual(response.status_code, 200)
        keys = {row["store_key"] for row in response.json()}
        self.assertEqual(keys, {"az", "ml", "lv", "ph"})


class ServerConfigTests(unittest.TestCase):
    def test_default_port_is_unprivileged_8000(self) -> None:
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("PORT", None)
            self.assertEqual(get_server_port(), DEFAULT_PORT)
            self.assertEqual(get_server_port(), 8000)

    def test_port_env_override_and_validation(self) -> None:
        with patch.dict(os.environ, {"PORT": "9090"}):
            self.assertEqual(get_server_port(), 9090)
        with patch.dict(os.environ, {"PORT": "not-a-port"}):
            with self.assertRaises(ValueError):
                get_server_port()
        with patch.dict(os.environ, {"PORT": "70000"}):
            with self.assertRaises(ValueError):
                get_server_port()

    def test_host_and_public_url_formatting(self) -> None:
        with patch.dict(os.environ, {"HOST": "0.0.0.0"}):
            self.assertEqual(get_server_host(), "0.0.0.0")
        self.assertEqual(format_public_url("0.0.0.0", 8000), "http://localhost:8000")
        self.assertEqual(format_public_url("0.0.0.0", 80), "http://localhost")
        self.assertEqual(format_public_url("127.0.0.1", 8080), "http://127.0.0.1:8080")


if __name__ == "__main__":
    unittest.main()
