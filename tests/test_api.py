"""Functional tests for the stores/jobs/articles HTTP + WebSocket API."""

from __future__ import annotations

import unittest

from fastapi.testclient import TestClient

from app import app
from shared.settings.resolver import set_settings_resolver
from utils.db import SQLitePersistenceBackend, set_persistence_backend


class ApiTestCase(unittest.TestCase):
    """Base class wiring a fresh in-memory SQLite backend per test."""

    def setUp(self) -> None:
        self.backend = SQLitePersistenceBackend(":memory:")
        self.backend.ensure_schema()
        set_persistence_backend(self.backend)
        set_settings_resolver(None)  # force a fresh resolver bound to self.backend
        self.client = TestClient(app)

    def tearDown(self) -> None:
        set_persistence_backend(None)
        set_settings_resolver(None)
        self.backend.close()


class StoresApiTests(ApiTestCase):
    def test_list_stores_seeds_and_returns_all_canonical_stores(self) -> None:
        response = self.client.get("/api/stores")

        self.assertEqual(response.status_code, 200)
        keys = {row["store_key"] for row in response.json()}
        self.assertEqual(keys, {"az", "ml", "lv", "ph"})

    def test_store_detail_reports_resolved_system_defaults(self) -> None:
        response = self.client.get("/api/stores/az")

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["schedule_interval_seconds_override"], None)
        self.assertGreater(body["resolved_schedule_interval_seconds"], 0)
        event_types = {rule["event_type"] for rule in body["notification_rules"]}
        self.assertEqual(event_types, {"new_item", "price_drop"})

    def test_patch_store_settings_overrides_schedule_and_rule(self) -> None:
        patch_response = self.client.patch(
            "/api/stores/az/settings",
            json={
                "schedule_interval_seconds": 123,
                "notification_rules": [{"event_type": "new_item", "mode": "off"}],
            },
        )
        self.assertEqual(patch_response.status_code, 200)
        body = patch_response.json()
        self.assertEqual(body["schedule_interval_seconds_override"], 123)
        self.assertEqual(body["resolved_schedule_interval_seconds"], 123)
        new_item_rule = next(r for r in body["notification_rules"] if r["event_type"] == "new_item")
        self.assertEqual(new_item_rule["mode"], "off")

    def test_patch_store_settings_rejects_unknown_event_type(self) -> None:
        response = self.client.patch(
            "/api/stores/az/settings",
            json={"notification_rules": [{"event_type": "bogus", "mode": "off"}]},
        )
        self.assertEqual(response.status_code, 400)


class JobsApiTests(ApiTestCase):
    def _make_job(self, *, provider: str = "az", job_id: str = "job-1") -> int:
        search = self.backend.upsert_search(
            provider=provider, job_id=job_id, storage_path=f"{provider}/{job_id}.json"
        )
        return search.id

    def test_list_jobs_for_store_reports_resolved_interval(self) -> None:
        self._make_job()

        response = self.client.get("/api/stores/az/jobs")

        self.assertEqual(response.status_code, 200)
        jobs = response.json()
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0]["provider"], "az")
        self.assertEqual(jobs[0]["article_count"], 0)

    def test_get_job_404_for_unknown_id(self) -> None:
        response = self.client.get("/api/jobs/9999")
        self.assertEqual(response.status_code, 404)

    def test_patch_job_settings_overrides_independently_of_store(self) -> None:
        search_id = self._make_job()
        self.client.patch("/api/stores/az/settings", json={"schedule_interval_seconds": 500})

        patch_response = self.client.patch(
            f"/api/jobs/{search_id}/settings",
            json={"schedule_interval_seconds": 30},
        )

        self.assertEqual(patch_response.status_code, 200)
        body = patch_response.json()
        self.assertEqual(body["schedule_interval_seconds_override"], 30)
        self.assertEqual(body["resolved_schedule_interval_seconds"], 30)

        # The store itself is unaffected by the job-level override.
        store_body = self.client.get("/api/stores/az").json()
        self.assertEqual(store_body["resolved_schedule_interval_seconds"], 500)

    def test_results_pagination_walks_every_article_once(self) -> None:
        search_id = self._make_job()
        for i in range(5):
            self.backend.insert_or_get_article(
                provider="az",
                identifier=f"ASIN{i}",
                title=f"Item {i}",
                price=10.0 + i,
                initial_price=10.0 + i,
                lowest_price=10.0 + i,
                lowest_price_at=None,
                highest_price=10.0 + i,
                highest_price_at=None,
                url=f"https://example.test/{i}",
                status="active",
                hold_misses=0,
                created_at=f"2026-01-0{i + 1}T00:00:00Z",
                last_updated=f"2026-01-0{i + 1}T00:00:00Z",
                last_fetched_epoch=0.0,
                search_id=search_id,
                search_status="active",
                search_hold_misses=0,
            )

        seen_ids: list[int] = []
        cursor = None
        for _ in range(10):  # safety bound against an infinite-loop bug
            response = self.client.get(
                f"/api/jobs/{search_id}/results",
                params={"limit": 2, **({"cursor": cursor} if cursor else {})},
            )
            self.assertEqual(response.status_code, 200)
            body = response.json()
            seen_ids.extend(row["article_id"] for row in body["items"])
            cursor = body["next_cursor"]
            if cursor is None:
                break

        self.assertEqual(len(seen_ids), 5)
        self.assertEqual(len(set(seen_ids)), 5)  # no duplicates across pages


class ArticlesApiTests(ApiTestCase):
    def test_article_detail_includes_history_and_appears_in(self) -> None:
        search = self.backend.upsert_search(
            provider="az", job_id="job-1", storage_path="az/job-1.json"
        )
        article_id, _, _ = self.backend.insert_or_get_article(
            provider="az",
            identifier="ASIN1",
            title="Original title",
            price=100.0,
            initial_price=100.0,
            lowest_price=100.0,
            lowest_price_at=None,
            highest_price=100.0,
            highest_price_at=None,
            url="https://example.test/item",
            status="active",
            hold_misses=0,
            created_at="2026-01-01T00:00:00Z",
            last_updated="2026-01-01T00:00:00Z",
            last_fetched_epoch=0.0,
            search_id=search.id,
            search_status="active",
            search_hold_misses=0,
        )
        self.backend.cas_update_article(
            article_id=article_id,
            new_title="Updated title",
            new_price=80.0,
            lowest_price=80.0,
            lowest_price_at="2026-01-02T00:00:00Z",
            highest_price=100.0,
            highest_price_at="2026-01-01T00:00:00Z",
            url="https://example.test/item",
            status="active",
            hold_misses=0,
            last_updated="2026-01-02T00:00:00Z",
            last_fetched_epoch=1.0,
            history_entry={
                "datetime": "2026-01-01T00:00:00Z",
                "title": "Original title",
                "price": 100.0,
            },
        )

        response = self.client.get(f"/api/articles/{article_id}")

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["title"], "Updated title")
        self.assertEqual(len(body["history"]), 1)
        self.assertEqual(body["history"][0]["title"], "Original title")
        self.assertEqual(len(body["appears_in"]), 1)
        self.assertEqual(body["appears_in"][0]["job_id"], "job-1")

    def test_article_detail_404_for_unknown_id(self) -> None:
        response = self.client.get("/api/articles/9999")
        self.assertEqual(response.status_code, 404)


class JobStreamWebSocketTests(ApiTestCase):
    def test_connecting_and_disconnecting_manages_the_hub_subscription(self) -> None:
        search = self.backend.upsert_search(
            provider="az", job_id="job-1", storage_path="az/job-1.json"
        )
        from scraper.api.websocket import get_job_stream_hub

        hub = get_job_stream_hub()
        with self.client.websocket_connect(f"/api/jobs/{search.id}/stream"):
            self.assertEqual(len(hub._subscribers.get(search.id, set())), 1)

        self.assertNotIn(search.id, hub._subscribers)


if __name__ == "__main__":
    unittest.main()
