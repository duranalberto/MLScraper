"""Functional tests for the stores/jobs/articles HTTP + WebSocket API."""

from __future__ import annotations

import unittest
from datetime import datetime, time, timedelta
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from app import app
from shared.config.job_rules import JobRule
from shared.config.scheduling import CheckTimes, SchedulingDefaults
from shared.settings.resolver import SettingsResolver, set_settings_resolver
from utils.db import SearchArticleState, SQLitePersistenceBackend, set_persistence_backend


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
            json={"schedule_interval_seconds": 900},
        )

        self.assertEqual(patch_response.status_code, 200)
        body = patch_response.json()
        self.assertEqual(body["schedule_interval_seconds_override"], 900)
        self.assertEqual(body["resolved_schedule_interval_seconds"], 900)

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

    def test_results_report_previous_price_and_percent_change(self) -> None:
        search_id = self._make_job()
        article_id, _, _ = self.backend.insert_or_get_article(
            provider="az",
            identifier="ASIN-DROP",
            title="Dropping Item",
            price=100.0,
            initial_price=100.0,
            lowest_price=100.0,
            lowest_price_at=None,
            highest_price=100.0,
            highest_price_at=None,
            url="https://example.test/drop",
            status="active",
            hold_misses=0,
            created_at="2026-01-01T00:00:00Z",
            last_updated="2026-01-01T00:00:00Z",
            last_fetched_epoch=0.0,
            search_id=search_id,
            search_status="active",
            search_hold_misses=0,
        )
        # Record a price change: the history row stores the OLD price (100.0)
        # and the article's current price becomes 85.0 (a 15% drop).
        self.backend.cas_update_article(
            article_id=article_id,
            new_title="Dropping Item",
            new_price=85.0,
            lowest_price=85.0,
            lowest_price_at="2026-01-02T00:00:00Z",
            highest_price=100.0,
            highest_price_at="2026-01-01T00:00:00Z",
            url="https://example.test/drop",
            status="active",
            hold_misses=0,
            last_updated="2026-01-02T00:00:00Z",
            last_fetched_epoch=1.0,
            history_entry={"datetime": "2026-01-01T00:00:00Z", "price": 100.0},
        )

        single_article_id, _, _ = self.backend.insert_or_get_article(
            provider="az",
            identifier="ASIN-ONLY-ONE",
            title="Single Observation Item",
            price=50.0,
            initial_price=50.0,
            lowest_price=50.0,
            lowest_price_at=None,
            highest_price=50.0,
            highest_price_at=None,
            url="https://example.test/only-one",
            status="active",
            hold_misses=0,
            created_at="2026-01-01T00:00:00Z",
            last_updated="2026-01-01T00:00:00Z",
            last_fetched_epoch=0.0,
            search_id=search_id,
            search_status="active",
            search_hold_misses=0,
        )

        response = self.client.get(f"/api/jobs/{search_id}/results", params={"limit": 10})
        self.assertEqual(response.status_code, 200)
        items = {row["article_id"]: row for row in response.json()["items"]}

        dropped = items[article_id]
        self.assertEqual(dropped["price"], 85.0)
        self.assertEqual(dropped["previous_price"], 100.0)
        self.assertEqual(dropped["percent_change"], -15.0)

        single = items[single_article_id]
        self.assertIsNone(single["previous_price"])
        self.assertIsNone(single["percent_change"])


class JobResultsSortTests(ApiTestCase):
    """Sorting, availability filtering and cursors of ``GET /api/jobs/{id}/results``."""

    SORTS = ("recent", "drop", "price_asc", "price_desc")

    def setUp(self) -> None:
        super().setUp()
        self.search_id = self.backend.upsert_search(
            provider="az", job_id="job-1", storage_path="az/job-1.json"
        ).id
        # Two products share a price and a last-seen time, to exercise ties.
        self.same_a = self._seed("same-a", [50.0], day=1, status="on_hold")
        self.same_b = self._seed("same-b", [50.0], day=1)
        # Older prices below the current one: only the newest recorded price counts.
        self.drop50 = self._seed("drop50", [80.0, 200.0, 100.0], day=3)
        # A smaller percentage but a larger amount than the 50% drop.
        self.drop10 = self._seed("drop10", [2000.0, 1800.0], day=4)
        self.rise = self._seed("rise", [80.0, 120.0], day=5, status="finished")
        self.zero = self._seed("zero", [0.0, 30.0], day=6)
        self.unchanged = self._seed("unchanged", [500.0], day=7)
        # A newer title-only history row carries no price and must be skipped.
        entry = {"datetime": "2026-01-09T00:00:00Z", "title": "drop10"}
        self._update(self.drop10, 1800.0, entry, title="drop10 renamed")

    def _seed(self, name: str, prices: list[float], *, day: int, status: str = "active") -> int:
        """Insert a product and replay ``prices``, oldest first; the last one is current."""
        seen_at = f"2026-01-0{day}T00:00:00Z"
        article_id, _, _ = self.backend.insert_or_get_article(
            provider="az",
            identifier=name,
            title=name,
            price=prices[0],
            initial_price=prices[0],
            lowest_price=prices[0],
            lowest_price_at=None,
            highest_price=prices[0],
            highest_price_at=None,
            url=f"https://example.test/{name}",
            status="active",
            hold_misses=0,
            created_at=seen_at,
            last_updated=seen_at,
            last_fetched_epoch=0.0,
            search_id=self.search_id,
            search_status=status,
            search_hold_misses=0,
        )
        for old_price, new_price in zip(prices, prices[1:]):
            self._update(article_id, new_price, {"datetime": seen_at, "price": old_price})
        return article_id

    def _update(
        self, article_id: int, price: float, history_entry: dict, title: str | None = None
    ) -> None:
        article = self.backend.get_article(article_id)
        assert article is not None
        updated, _ = self.backend.cas_update_article(
            article_id=article_id,
            new_title=title or article["title"],
            new_price=price,
            lowest_price=price,
            lowest_price_at=None,
            highest_price=price,
            highest_price_at=None,
            url=article["url"],
            status="active",
            hold_misses=0,
            last_updated=article["last_updated"],
            last_fetched_epoch=article["last_fetched_epoch"] + 1,
            history_entry=history_entry,
        )
        self.assertTrue(updated, "the update changed nothing, so no history was written")

    def _get(self, **params: object):
        return self.client.get(f"/api/jobs/{self.search_id}/results", params=params)

    def _page(self, **params: object) -> tuple[list[int], str | None]:
        response = self._get(**params)
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        return [row["article_id"] for row in body["items"]], body["next_cursor"]

    def _ids(self, **params: object) -> list[int]:
        return self._page(limit=100, **params)[0]

    def test_every_sort_walks_every_product_once_in_order(self) -> None:
        for sort in self.SORTS:
            for availability, total in (("all", 7), ("available", 6)):
                with self.subTest(sort=sort, availability=availability):
                    expected = self._ids(sort=sort, availability=availability)
                    seen: list[int] = []
                    cursor = None
                    for _ in range(10):  # safety bound against an infinite-loop bug
                        ids, cursor = self._page(
                            sort=sort,
                            availability=availability,
                            limit=2,
                            **({"cursor": cursor} if cursor else {}),
                        )
                        seen.extend(ids)
                        if cursor is None:
                            break
                    self.assertEqual(seen, expected)
                    self.assertEqual(len(set(seen)), total)
                    self.assertEqual(len(seen), total)

    def test_drop_sort_puts_the_largest_percentage_drop_first(self) -> None:
        self.assertEqual(
            self._ids(sort="drop"),
            [
                self.drop50,
                self.drop10,
                self.unchanged,
                self.zero,
                self.rise,
                self.same_b,
                self.same_a,
            ],
        )

    def test_price_sorts_break_ties_by_newest_id(self) -> None:
        self.assertEqual(
            self._ids(sort="price_asc"),
            [
                self.zero,
                self.same_b,
                self.same_a,
                self.drop50,
                self.rise,
                self.unchanged,
                self.drop10,
            ],
        )
        self.assertEqual(
            self._ids(sort="price_desc"),
            [
                self.drop10,
                self.unchanged,
                self.rise,
                self.drop50,
                self.same_b,
                self.same_a,
                self.zero,
            ],
        )

    def test_available_hides_finished_products_and_keeps_on_hold_ones(self) -> None:
        for sort in self.SORTS:
            with self.subTest(sort=sort):
                ids = self._ids(sort=sort, availability="available")
                self.assertNotIn(self.rise, ids)
                self.assertIn(self.same_a, ids)

    def test_defaults_are_recent_and_all(self) -> None:
        self.assertEqual(
            self._page(limit=2), self._page(limit=2, sort="recent", availability="all")
        )

    def test_recent_cursor_works_with_another_availability(self) -> None:
        _, cursor = self._page(limit=2)
        ids, _ = self._page(limit=2, cursor=cursor, availability="available")
        self.assertEqual(ids, [self.drop10, self.drop50])

    def test_cursor_from_another_sort_or_availability_is_rejected(self) -> None:
        cursors = {sort: self._page(sort=sort, limit=2)[1] for sort in self.SORTS}
        for sort in self.SORTS:
            for other, cursor in cursors.items():
                if sort != other:
                    with self.subTest(sort=sort, cursor_from=other):
                        self.assertEqual(self._get(sort=sort, cursor=cursor).status_code, 400)
        for sort in self.SORTS[1:]:
            with self.subTest(sort=sort, availability="available"):
                response = self._get(sort=sort, availability="available", cursor=cursors[sort])
                self.assertEqual(response.status_code, 400)

    def test_malformed_cursor_is_rejected(self) -> None:
        huge = "9" * 30
        for cursor in (
            "garbage",
            "x::y",
            "x::5",
            "2026-01-01T00:00:00Z::y",
            f"2026-01-01T00:00:00Z::{huge}",
            "drop:all:-1",
            "drop:all:abc",
            f"drop:all:{huge}",
        ):
            for sort in ("recent", "drop"):
                with self.subTest(sort=sort, cursor=cursor):
                    response = self._get(sort=sort, cursor=cursor)
                    self.assertEqual(response.status_code, 400)
                    self.assertEqual(
                        response.json()["detail"],
                        "This page link has expired. Reload the results.",
                    )

    def test_unknown_sort_or_availability_is_unprocessable(self) -> None:
        for params in ({"sort": "bogus"}, {"availability": "bogus"}):
            with self.subTest(**params):
                self.assertEqual(self._get(**params).status_code, 422)


class JobResultsPriceTrendTests(ApiTestCase):
    """``price_trend`` of ``GET /api/jobs/{id}/results`` and its price lookup."""

    def setUp(self) -> None:
        super().setUp()
        self.search_id = self.backend.upsert_search(
            provider="az", job_id="job-1", storage_path="az/job-1.json"
        ).id

    def _seed(self, name: str, old_prices: list[float], current: float) -> int:
        """Insert a product with ``old_prices`` recorded oldest first, priced at ``current``."""
        start = current + 999 if old_prices else current
        article_id, _, _ = self.backend.insert_or_get_article(
            provider="az",
            identifier=name,
            title=name,
            price=start,
            initial_price=start,
            lowest_price=start,
            lowest_price_at=None,
            highest_price=start,
            highest_price_at=None,
            url=f"https://example.test/{name}",
            status="active",
            hold_misses=0,
            created_at="2026-01-01T00:00:00Z",
            last_updated="2026-01-01T00:00:00Z",
            last_fetched_epoch=0.0,
            search_id=self.search_id,
            search_status="active",
            search_hold_misses=0,
        )
        # An update that changes nothing is ignored, so every step but the last
        # moves to a throwaway price.
        for i, old_price in enumerate(old_prices):
            step = current if i == len(old_prices) - 1 else current + 1000 + i
            self._update(article_id, step, {"price": old_price})
        return article_id

    def _update(
        self, article_id: int, price: float, history_entry: dict, title: str | None = None
    ) -> None:
        article = self.backend.get_article(article_id)
        assert article is not None
        updated, _ = self.backend.cas_update_article(
            article_id=article_id,
            new_title=title or article["title"],
            new_price=price,
            lowest_price=price,
            lowest_price_at=None,
            highest_price=price,
            highest_price_at=None,
            url=article["url"],
            status="active",
            hold_misses=0,
            last_updated=article["last_updated"],
            last_fetched_epoch=article["last_fetched_epoch"] + 1,
            history_entry={"datetime": "2026-01-02T00:00:00Z", **history_entry},
        )
        self.assertTrue(updated, "the update changed nothing, so no history was written")

    def _items(self) -> dict[int, dict]:
        response = self.client.get(f"/api/jobs/{self.search_id}/results", params={"limit": 100})
        self.assertEqual(response.status_code, 200, response.text)
        return {row["article_id"]: row for row in response.json()["items"]}

    def test_price_trend_follows_the_recorded_prices(self) -> None:
        cases: dict[str, tuple[list[float], float, list[float]]] = {
            "no-history": ([], 50.0, [50.0]),
            "one-drop": ([100.0], 85.0, [100.0, 85.0]),
            "repeats": ([100.0, 100.0, 90.0], 90.0, [100.0, 90.0]),
            "zero": ([100.0, 0.0, 90.0], 80.0, [100.0, 90.0, 80.0]),
            "long": ([float(n) for n in range(1, 16)], 16.0, [float(n) for n in range(5, 17)]),
            "title-only": ([100.0], 85.0, [100.0, 85.0]),
        }
        ids = {name: self._seed(name, old, current) for name, (old, current, _) in cases.items()}
        self._update(ids["title-only"], 85.0, {"title": "title-only"}, title="Renamed")

        items = self._items()

        for name, (_, _, trend) in cases.items():
            with self.subTest(name):
                self.assertEqual(items[ids[name]]["price_trend"], trend)

    def test_previous_price_keeps_zero_and_unchanged_prices(self) -> None:
        zero = self._seed("zero", [0.0], 30.0)
        same = self._seed("same", [90.0], 90.0)

        items = self._items()

        self.assertEqual(items[zero]["previous_price"], 0.0)
        self.assertIsNone(items[zero]["percent_change"])
        self.assertEqual(items[zero]["price_trend"], [30.0])
        self.assertEqual(items[same]["previous_price"], 90.0)
        self.assertEqual(items[same]["percent_change"], 0.0)
        self.assertEqual(items[same]["price_trend"], [90.0])

    def test_get_recent_prices_groups_newest_first_up_to_the_limit(self) -> None:
        long = self._seed("long", [1.0, 2.0, 3.0], 4.0)
        short = self._seed("short", [100.0], 85.0)
        none = self._seed("none", [], 50.0)
        self._update(short, 85.0, {"title": "short"}, title="Renamed")

        self.assertEqual(
            self.backend.get_recent_prices([long, short, none], limit=2),
            {long: [3.0, 2.0], short: [100.0]},
        )
        self.assertEqual(self.backend.get_recent_prices([long, none]), {long: [3.0, 2.0, 1.0]})

    def test_get_recent_prices_of_no_articles_runs_no_query(self) -> None:
        with patch.object(self.backend, "_transaction") as transaction:
            self.assertEqual(self.backend.get_recent_prices([]), {})
        transaction.assert_not_called()

    def test_a_results_page_reads_the_history_once(self) -> None:
        for i in range(3):
            self._seed(f"item-{i}", [100.0], 90.0)

        with (
            patch.object(
                self.backend, "get_recent_prices", wraps=self.backend.get_recent_prices
            ) as recent,
            patch.object(self.backend, "get_article_history") as history,
        ):
            self.assertEqual(len(self._items()), 3)

        recent.assert_called_once()
        history.assert_not_called()


class CheckTimesApiTests(ApiTestCase):
    FIELDS = ("check_times", "check_timezone")
    CHECKED = (["10:30", "20:30"], "America/Mexico_City")

    def setUp(self) -> None:
        super().setUp()
        times = CheckTimes((time(10, 30), time(20, 30)), "America/Mexico_City")
        set_settings_resolver(
            SettingsResolver(
                backend=self.backend,
                scheduling_defaults=SchedulingDefaults(
                    default_interval_seconds=400, store_check_times={"ph": times}
                ),
            )
        )
        self.search_id = self.backend.upsert_search(
            provider="ph", job_id="job-1", storage_path="ph/job-1.json"
        ).id

    def fields(self, body: dict) -> tuple:
        return tuple(body[name] for name in self.FIELDS)

    def bodies(self) -> list[dict]:
        """One body from each of the four responses that carry a schedule."""
        stores = self.client.get("/api/stores").json()
        return [
            next(row for row in stores if row["store_key"] == "ph"),
            self.client.get("/api/stores/ph").json(),
            self.client.get("/api/stores/ph/jobs").json()[0],
            self.client.get(f"/api/jobs/{self.search_id}").json(),
        ]

    def test_check_times_are_reported_without_an_override(self) -> None:
        for body in self.bodies():
            self.assertEqual(self.fields(body), self.CHECKED)
            self.assertEqual(body["resolved_schedule_interval_seconds"], 43200)
        az = self.client.get("/api/stores/az").json()
        self.assertEqual(self.fields(az), (None, None))

    def test_check_times_are_null_under_an_override_and_return_when_cleared(self) -> None:
        url = f"/api/jobs/{self.search_id}/settings"

        body = self.client.patch(url, json={"schedule_interval_seconds": 86400}).json()
        self.assertEqual(self.fields(body), (None, None))
        self.assertEqual(body["resolved_schedule_interval_seconds"], 86400)

        body = self.client.patch(url, json={"schedule_interval_seconds": None}).json()
        self.assertEqual(self.fields(body), self.CHECKED)

        self.client.patch("/api/stores/ph/settings", json={"schedule_interval_seconds": 900})
        for body in self.bodies():
            self.assertEqual(self.fields(body), (None, None))


class JobFloorApiTests(ApiTestCase):
    """``ph`` is checked at 10:30 and 20:30, so its floor is 43200 seconds."""

    def setUp(self) -> None:
        super().setUp()
        times = CheckTimes((time(10, 30), time(20, 30)), "America/Mexico_City")
        self.resolver = SettingsResolver(
            backend=self.backend,
            scheduling_defaults=SchedulingDefaults(
                default_interval_seconds=400, store_check_times={"ph": times}
            ),
        )
        set_settings_resolver(self.resolver)
        self.search_id = self.backend.upsert_search(
            provider="ph", job_id="job-1", storage_path="ph/job-1.json"
        ).id
        self.url = f"/api/jobs/{self.search_id}/settings"

    def test_a_too_fast_interval_is_refused_and_nothing_is_written(self) -> None:
        response = self.client.patch(
            self.url,
            json={
                "schedule_interval_seconds": 43199,
                "notification_rules": [{"event_type": "new_item", "mode": "off"}],
            },
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            response.json()["detail"],
            "This job cannot run more often than its store. "
            "Use at least 43200 seconds or reset to default.",
        )
        self.assertIsNone(self.backend.get_job_schedule(self.search_id))
        self.assertEqual(self.backend.list_job_notification_rules(self.search_id), [])

    def test_the_minimum_is_rounded_up(self) -> None:
        with patch.object(self.resolver, "get_schedule_interval", return_value=6646.15):
            response = self.client.patch(self.url, json={"schedule_interval_seconds": 6646})

        self.assertIn("at least 6647 seconds", response.json()["detail"])

    def test_the_store_value_is_accepted_and_null_clears(self) -> None:
        response = self.client.patch(self.url, json={"schedule_interval_seconds": 43200})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.backend.get_job_schedule(self.search_id), 43200)

        response = self.client.patch(self.url, json={"schedule_interval_seconds": None})
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(self.backend.get_job_schedule(self.search_id))

    def test_a_store_interval_is_not_checked(self) -> None:
        response = self.client.patch(
            "/api/stores/ph/settings", json={"schedule_interval_seconds": 60}
        )

        self.assertEqual(response.status_code, 200)

    def test_job_responses_include_the_importance(self) -> None:
        def importances() -> list:
            return [
                self.client.get("/api/stores/ph/jobs").json()[0]["importance"],
                self.client.get(f"/api/jobs/{self.search_id}").json()["importance"],
            ]

        self.assertEqual(importances(), [None, None])
        self.resolver.set_job_rule(self.search_id, JobRule("low", check_every=2))
        self.assertEqual(importances(), ["low", "low"])


def _epoch(clock: str) -> float:
    """Return the Unix time of ``HH:MM[:SS[.f]]`` UTC on 2026-12-27."""
    return datetime.fromisoformat(f"2026-12-27T{clock}+00:00").timestamp()


def _utc(clock: str) -> str:
    return f"2026-12-27T{clock}+00:00"


class StoreHealthApiTests(ApiTestCase):
    """Store health fields on the list and detail responses; the clock reads 12:00 UTC."""

    FIELDS = (
        "job_count",
        "enabled_job_count",
        "blocked_job_count",
        "incomplete_job_count",
        "last_checked_at",
        "paused_until",
        "pause_covers_all",
    )

    def setUp(self) -> None:
        super().setUp()
        clock = patch("scraper.api.routers.stores.time", return_value=_epoch("12:00"))
        clock.start()
        self.addCleanup(clock.stop)

    def _search(
        self,
        job_id: str,
        *,
        provider: str = "az",
        last_status: str | None = None,
        synced_at: str = "2026-12-27 05:00:00",
        blocked_reason: str | None = None,
    ) -> int:
        search_id = self.backend.upsert_search(
            provider=provider, job_id=job_id, storage_path=f"{provider}/{job_id}.json"
        ).id
        if last_status is not None:
            self.backend.flush_search_cycle(
                search_id=search_id,
                is_first_run=False,
                last_status=last_status,
                blocked_reason=blocked_reason,
                last_synced_at=synced_at,
                memberships=[],
            )
        return search_id

    def _disable_all_but(self, *job_ids: str) -> None:
        self.backend.mark_unlisted_searches_disabled(
            {f"az/{job_id}.json" for job_id in job_ids}, provider="az"
        )

    def _pause(self, search_id: int, until: str, *, provider: str = "az") -> None:
        self.backend.record_block(
            provider=provider,
            search_id=search_id,
            reason="captcha",
            base_seconds=_epoch(until),
            max_seconds=_epoch(until),
            now=0.0,
        )

    def health(self, store_key: str = "az") -> dict:
        """Return the health fields, checked to be equal on the list and the detail."""
        rows = self.client.get("/api/stores").json()
        listed = next(row for row in rows if row["store_key"] == store_key)
        detail = self.client.get(f"/api/stores/{store_key}").json()
        fields = {name: listed[name] for name in self.FIELDS}
        self.assertEqual({name: detail[name] for name in self.FIELDS}, fields)
        return fields

    def assert_pause(self, paused_until: str | None, covers_all: bool) -> None:
        body = self.health()
        self.assertEqual(
            (body["paused_until"], body["pause_covers_all"]), (paused_until, covers_all)
        )

    def test_counts_only_enabled_searches_as_enabled_or_blocked(self) -> None:
        self._search("blocked", last_status="blocked")
        self._search("ok", last_status="ok")
        self._search("off", last_status="blocked")
        self._disable_all_but("blocked", "ok")

        body = self.health()

        self.assertEqual(
            (body["job_count"], body["enabled_job_count"], body["blocked_job_count"]), (3, 2, 1)
        )

    def test_incomplete_count_leaves_out_served_blocked_and_disabled_searches(self) -> None:
        self._search("failed", last_status="incomplete")
        self._search("cooldown", last_status="incomplete", blocked_reason="store_cooldown")
        self._search("repeated", last_status="incomplete", blocked_reason="repeated_page")
        self._search("blocked", last_status="blocked", blocked_reason="captcha")
        self._search("ok", last_status="ok")
        self._search("off", last_status="incomplete")
        self._disable_all_but("failed", "cooldown", "repeated", "blocked", "ok")

        body = self.health()

        self.assertEqual((body["incomplete_job_count"], body["blocked_job_count"]), (2, 1))

    def test_last_checked_at_is_the_newest_stored_string_of_an_enabled_search(self) -> None:
        self._search("old", last_status="ok", synced_at="2026-12-27 01:00:00.000001")
        self._search("new", last_status="ok", synced_at="2026-12-27 02:00:00.500000")
        self._search("off", last_status="ok", synced_at="2026-12-27 03:00:00")
        self._search("never")
        self._disable_all_but("old", "new", "never")

        self.assertEqual(self.health()["last_checked_at"], "2026-12-27 02:00:00.500000")

    def test_store_without_searches_reports_no_health(self) -> None:
        self.assertEqual(
            self.health(),
            {
                "job_count": 0,
                "enabled_job_count": 0,
                "blocked_job_count": 0,
                "incomplete_job_count": 0,
                "last_checked_at": None,
                "paused_until": None,
                "pause_covers_all": False,
            },
        )

    def test_store_row_pauses_every_search(self) -> None:
        self._search("a")
        self._search("b")
        self._pause(0, "14:00")

        self.assert_pause(_utc("14:00:00"), True)

    def test_store_row_counts_without_enabled_searches(self) -> None:
        self._search("off")
        self._disable_all_but()
        self._pause(0, "14:00")

        self.assert_pause(_utc("14:00:00"), True)

    def test_one_paused_search_of_two_does_not_cover_all(self) -> None:
        self._pause(self._search("a"), "14:00")
        self._search("b")

        self.assert_pause(_utc("14:00:00"), False)

    def test_searches_paused_until_the_same_time_cover_all(self) -> None:
        self._pause(self._search("a"), "14:00")
        self._pause(self._search("b"), "14:00")

        self.assert_pause(_utc("14:00:00"), True)

    def test_searches_paused_until_different_times_do_not_cover_all(self) -> None:
        self._pause(self._search("a"), "14:00")
        self._pause(self._search("b"), "18:00")

        self.assert_pause(_utc("18:00:00"), False)

    def test_later_search_pause_outlasts_the_store_row(self) -> None:
        self._pause(self._search("a"), "18:00")
        self._search("b")
        self._pause(0, "14:00")

        self.assert_pause(_utc("18:00:00"), False)

    def test_later_store_row_outlasts_every_search_pause(self) -> None:
        self._pause(self._search("a"), "14:00")
        self._search("b")
        self._pause(0, "18:00")

        self.assert_pause(_utc("18:00:00"), True)

    def test_ends_tenths_of_a_second_apart_cover_all_and_round_up(self) -> None:
        self._pause(self._search("a"), "14:00:00.200")
        self._pause(self._search("b"), "14:00:00.600")

        self.assert_pause(_utc("14:00:01"), True)

    def test_ends_two_seconds_apart_do_not_cover_all(self) -> None:
        self._pause(self._search("a"), "14:00:00")
        self._pause(self._search("b"), "14:00:02")

        self.assert_pause(_utc("14:00:02"), False)

    def test_ends_on_both_sides_of_a_whole_second_cover_all(self) -> None:
        self._pause(self._search("a"), "14:00:00.900")
        self._pause(self._search("b"), "14:00:01.200")

        self.assert_pause(_utc("14:00:02"), True)

    def test_expired_rows_and_rows_ending_now_are_ignored(self) -> None:
        self._pause(self._search("a"), "11:00")
        self._pause(0, "12:00")

        self.assert_pause(None, False)

    def test_pause_of_a_disabled_search_is_ignored(self) -> None:
        self._search("on")
        self._pause(self._search("off"), "14:00")
        self._disable_all_but("on")

        self.assert_pause(None, False)

    def test_pause_on_another_store_is_ignored(self) -> None:
        self._search("a")
        self._pause(0, "14:00", provider="lv")
        self._pause(self._search("b", provider="lv"), "14:00", provider="lv")

        self.assert_pause(None, False)


class DealsApiTests(ApiTestCase):
    """``GET /api/deals``; the app clock reads 2026-12-27 12:00."""

    NOW = datetime(2026, 12, 27, 12)

    def setUp(self) -> None:
        super().setUp()
        clock = patch("scraper.api.routers.deals.datetime")
        clock.start().now.return_value = self.NOW
        self.addCleanup(clock.stop)
        self.searches: dict[str, int] = {}

    def _ago(self, **delta: float) -> str:
        return str(self.NOW - timedelta(**delta))

    def _search(self, job_id: str = "on", provider: str = "az") -> int:
        key = f"{provider}/{job_id}.json"
        if key not in self.searches:
            self.searches[key] = self.backend.upsert_search(
                provider=provider, job_id=job_id, storage_path=key
            ).id
        return self.searches[key]

    def _product(
        self,
        name: str,
        price: float,
        *,
        before: float | None = None,
        changed_at: str | None = None,
        titled_at: tuple[str, ...] = (),
        lowest: float | None = None,
        highest: float | None = None,
        provider: str = "az",
        job_id: str = "on",
        status: str = "active",
        search_status: str = "active",
    ) -> int:
        """Store a product the way the scraper does.

        ``before`` is the price until ``changed_at`` (default: one day ago); each
        time in ``titled_at`` is a later title-only change.
        """
        changed_at = changed_at or self._ago(days=1)
        first_seen = self._ago(days=60)
        old = price if before is None else before
        lowest = min(price, old) if lowest is None else lowest
        highest = max(price, old) if highest is None else highest
        article_id, _, _ = self.backend.insert_or_get_article(
            provider=provider,
            identifier=name,
            title=name,
            price=old,
            initial_price=old,
            lowest_price=lowest,
            lowest_price_at=None,
            highest_price=highest,
            highest_price_at=None,
            url=f"https://example.test/{name}",
            status=status,
            hold_misses=0,
            created_at=first_seen,
            last_updated=first_seen if before is not None else changed_at,
            last_fetched_epoch=0.0,
            search_id=self._search(job_id, provider),
            search_status=search_status,
        )
        changes = [(price, name, {"datetime": first_seen, "price": old}, changed_at)]
        if before is None:
            changes = []
        previous_at, title = changed_at, name
        for index, at in enumerate(titled_at):
            changes.append(
                (price, f"{name} {index}", {"datetime": previous_at, "title": title}, at)
            )
            previous_at, title = at, f"{name} {index}"
        for epoch, (new_price, new_title, entry, updated_at) in enumerate(changes, start=1):
            updated, _ = self.backend.cas_update_article(
                article_id=article_id,
                new_title=new_title,
                new_price=new_price,
                lowest_price=lowest,
                lowest_price_at=None,
                highest_price=highest,
                highest_price_at=None,
                url=f"https://example.test/{name}",
                status=status,
                hold_misses=0,
                last_updated=updated_at,
                last_fetched_epoch=float(epoch),
                history_entry=entry,
            )
            self.assertTrue(updated, "no history was written")
        return article_id

    def _deals(self, **params: object) -> list[dict]:
        response = self.client.get("/api/deals", params=params)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def _ids(self, **params: object) -> list[int]:
        return [row["article_id"] for row in self._deals(**params)]

    def test_drops_are_ranked_by_percentage_with_ties_by_newest_id(self) -> None:
        ten = self._product("ten", 90.0, before=100.0)
        fifty = self._product("fifty", 50.0, before=100.0)
        twenty = self._product("twenty", 80.0, before=100.0)
        twenty_too = self._product("twenty-too", 160.0, before=200.0)

        self.assertEqual(self._ids(), [fifty, twenty_too, twenty, ten])
        self.assertEqual(self._ids(kind="drops", limit=2), [fifty, twenty_too])

    def test_row_fields_use_one_decimal(self) -> None:
        article_id = self._product("third", 2.0, before=3.0)

        self.assertEqual(
            self._deals(),
            [
                {
                    "article_id": article_id,
                    "provider": "az",
                    "title": "third",
                    "price": 2.0,
                    "old_price": 3.0,
                    "percent_below": 33.3,
                    "last_seen_at": self._ago(days=60),
                }
            ],
        )

    def test_drops_skip_a_rise_and_a_price_equal_to_the_recorded_one(self) -> None:
        self._product("rise", 120.0, before=100.0)
        article_id = self._product("same", 90.0, before=200.0)
        article = self.backend.get_article(article_id)
        assert article is not None
        updated, _ = self.backend.cas_update_article(
            article_id=article_id,
            new_title="same renamed",
            new_price=90.0,
            lowest_price=90.0,
            lowest_price_at=None,
            highest_price=200.0,
            highest_price_at=None,
            url=article["url"],
            status="active",
            hold_misses=0,
            last_updated=self._ago(hours=1),
            last_fetched_epoch=article["last_fetched_epoch"] + 1,
            history_entry={"datetime": self._ago(days=1), "price": 90.0},
        )
        self.assertTrue(updated)

        self.assertEqual(self._ids(min_percent=0), [])

    def test_drop_window_starts_at_the_exact_cutoff(self) -> None:
        inside = self._product("inside", 50.0, before=100.0, changed_at=self._ago(days=7))
        self._product("outside", 50.0, before=100.0, changed_at=self._ago(days=7, seconds=1))

        self.assertEqual(self._ids(days=7), [inside])

    def test_title_changes_do_not_move_the_drop_date(self) -> None:
        for titled_at in ((self._ago(days=1),), (self._ago(days=2), self._ago(days=1))):
            with self.subTest(title_changes=len(titled_at)):
                article_id = self._product(
                    f"renamed-{len(titled_at)}",
                    50.0,
                    before=100.0,
                    changed_at=self._ago(days=10),
                    titled_at=titled_at,
                )

                self.assertNotIn(article_id, self._ids(days=7))
                self.assertIn(article_id, self._ids(days=30))

    def test_recent_drop_stays_listed_after_a_title_change(self) -> None:
        article_id = self._product("renamed", 50.0, before=100.0, titled_at=(self._ago(hours=1),))

        self.assertEqual(self._ids(), [article_id])

    def test_drop_without_a_known_date_is_not_listed(self) -> None:
        article_id = self._product("undated", 50.0, before=100.0)
        with self.backend._transaction() as cursor:
            cursor.execute("UPDATE articles SET last_updated = NULL WHERE id = ?", (article_id,))

        self.assertEqual(self._ids(days=90), [])

    def test_minimum_percentage_is_inclusive_and_uses_the_unrounded_value(self) -> None:
        five = self._product("five", 950.0, before=1000.0)
        cents = self._product("cents", 1.33, before=1.40)
        self._product("four-nine", 951.0, before=1000.0)
        self._product("rounds-to-five", 950.4, before=1000.0)

        self.assertEqual(self._ids(), [cents, five])

    def test_lowest_compares_with_the_highest_price_however_old(self) -> None:
        article_id = self._product(
            "low", 60.0, before=70.0, highest=100.0, changed_at=self._ago(days=400)
        )

        self.assertEqual(
            self._deals(kind="lowest"),
            [
                {
                    "article_id": article_id,
                    "provider": "az",
                    "title": "low",
                    "price": 60.0,
                    "old_price": 100.0,
                    "percent_below": 40.0,
                    "last_seen_at": self._ago(days=60),
                }
            ],
        )

    def test_lowest_skips_products_above_their_lowest_or_never_changed(self) -> None:
        self._product("above", 60.0, before=100.0, lowest=50.0)
        self._product("unchanged", 60.0)

        self.assertEqual(self._ids(kind="lowest"), [])
        self.assertEqual(self._ids(kind="lowest", min_percent=0), [])

    def test_lowest_is_ranked_and_filtered_by_percentage(self) -> None:
        ten = self._product("ten", 90.0, before=100.0)
        half = self._product("half", 50.0, before=100.0)
        five = self._product("five", 1.33, before=1.40)
        self._product("four-nine", 951.0, before=1000.0)

        self.assertEqual(self._ids(kind="lowest"), [half, ten, five])

    def test_placeholder_highest_prices_are_left_out(self) -> None:
        limit = self._product("limit", 500.0, before=1_000_000.0)
        self._product("over", 500.0, before=1_000_000.01)

        for kind in ("drops", "lowest"):
            with self.subTest(kind=kind):
                self.assertEqual(self._ids(kind=kind), [limit])

    def test_zero_prices_are_not_deals(self) -> None:
        self._product("free-now", 0.0, before=100.0)
        self._product("free-before", 30.0, before=0.0)

        for kind in ("drops", "lowest"):
            with self.subTest(kind=kind):
                self.assertEqual(self._ids(kind=kind, min_percent=0), [])

    def test_only_products_active_in_an_enabled_search_are_listed_once(self) -> None:
        listed = self._product("listed", 50.0, before=100.0)
        self._product("on-hold", 50.0, before=100.0, status="on_hold")
        self._product("finished", 50.0, before=100.0, status="finished")
        self._product("disabled-only", 50.0, before=100.0, job_id="off")
        self._product("finished-here", 50.0, before=100.0, search_status="finished")
        self._product("finished-here", 50.0, job_id="off")
        self._product("listed", 50.0, job_id="also-on")
        self.backend.mark_unlisted_searches_disabled({"az/on.json", "az/also-on.json"})

        for kind in ("drops", "lowest"):
            with self.subTest(kind=kind):
                self.assertEqual(self._ids(kind=kind), [listed])

    def test_last_seen_is_the_newest_of_the_enabled_searches_where_active(self) -> None:
        article_id = self._product("seen", 50.0, before=100.0)
        for job_id, search_status, seen_at in (
            ("also-on", "active", self._ago(days=3)),
            ("on-hold-here", "on_hold", self._ago(hours=2)),
            ("off", "active", self._ago(hours=1)),
        ):
            self.backend.flush_search_cycle(
                search_id=self._search(job_id),
                is_first_run=False,
                last_status="ok",
                blocked_reason=None,
                last_synced_at=seen_at,
                memberships=[
                    SearchArticleState(
                        search_id=self._search(job_id),
                        article_id=article_id,
                        identifier="seen",
                        status=search_status,
                        first_seen_at=seen_at,
                        last_seen_at=seen_at,
                    )
                ],
            )
        self.backend.mark_unlisted_searches_disabled(
            {"az/on.json", "az/also-on.json", "az/on-hold-here.json"}
        )

        for kind in ("drops", "lowest"):
            with self.subTest(kind=kind):
                rows = self._deals(kind=kind)
                self.assertEqual(
                    [(row["article_id"], row["last_seen_at"]) for row in rows],
                    [(article_id, self._ago(days=3))],
                )

    def test_store_filter(self) -> None:
        amazon = self._product("amazon", 50.0, before=100.0)
        liverpool = self._product("liverpool", 60.0, before=100.0, provider="lv")

        for kind in ("drops", "lowest"):
            with self.subTest(kind=kind):
                self.assertEqual(self._ids(kind=kind, store="az"), [amazon])
                self.assertEqual(self._ids(kind=kind, store=""), [amazon, liverpool])

    def test_unknown_store_is_rejected(self) -> None:
        response = self.client.get("/api/deals", params={"store": "bogus"})

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["detail"], "Unknown store 'bogus'.")

    def test_out_of_range_parameters_are_rejected(self) -> None:
        for params in (
            {"kind": "bogus"},
            {"days": 0},
            {"days": 91},
            {"min_percent": -1},
            {"min_percent": 101},
            {"limit": 0},
            {"limit": 51},
        ):
            with self.subTest(params=params):
                self.assertEqual(self.client.get("/api/deals", params=params).status_code, 422)


class ArticleSearchApiTests(ApiTestCase):
    """``GET /api/articles/search``."""

    MAY = "2026-05-10 09:00:00"
    JUNE = "2026-06-10 09:00:00"
    TODAY = "2026-12-27 09:00:00"

    def _search(self, job_id: str = "on") -> int:
        return self.backend.upsert_search(
            provider="az", job_id=job_id, storage_path=f"az/{job_id}.json"
        ).id

    def _product(
        self,
        title: str,
        *,
        price: float = 100.0,
        status: str = "active",
        job_id: str | None = "on",
        created_at: str = "2026-01-01 00:00:00",
        last_updated: str | None = MAY,
    ) -> int:
        """Store a product, or add ``job_id`` to the one already stored as ``title``."""
        article_id, _, _ = self.backend.insert_or_get_article(
            provider="az",
            identifier=title,
            title=title,
            price=price,
            initial_price=price,
            lowest_price=price,
            lowest_price_at=None,
            highest_price=price,
            highest_price_at=None,
            url="https://example.test/item",
            status=status,
            hold_misses=0,
            created_at=created_at,
            last_updated=last_updated,
            last_fetched_epoch=0.0,
            search_id=None if job_id is None else self._search(job_id),
        )
        return article_id

    def _find(self, q: str, **params: object) -> list[dict]:
        response = self.client.get("/api/articles/search", params={"q": q, **params})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def _ids(self, q: str, **params: object) -> list[int]:
        return [row["article_id"] for row in self._find(q, **params)]

    def test_row_fields(self) -> None:
        article_id = self._product("Consola Nintendo Switch OLED", price=6499.5)

        self.assertEqual(
            self._find("nintendo"),
            [
                {
                    "article_id": article_id,
                    "provider": "az",
                    "title": "Consola Nintendo Switch OLED",
                    "price": 6499.5,
                    "is_current": True,
                    "last_seen_at": self.MAY,
                }
            ],
        )

    def test_words_match_in_any_order_case_and_as_parts_of_words(self) -> None:
        article_id = self._product("Consola Nintendo Switch OLED")

        for q in ("switch nintendo", "SWITCH", "nint", "  switch \t  nintendo  "):
            with self.subTest(q=q):
                self.assertEqual(self._ids(q), [article_id])

    def test_every_word_must_match(self) -> None:
        self._product("Consola Nintendo Switch OLED")

        self.assertEqual(self._find("nintendo xbox"), [])

    def test_wildcards_and_the_escape_character_match_literally(self) -> None:
        cases = (
            ("100%", "Funda 100% algodón", "Funda 1000 piezas"),
            ("a_b", "a_b", "axb"),
            ("c!d", "c!d", "cd"),
            ("e\\f", "e\\f", "ef"),
            ("d'or", "Perfume d'or", "Perfume dor"),
        )
        for q, literal, other in cases:
            with self.subTest(q=q):
                article_id = self._product(literal)
                self._product(other)

                self.assertEqual(self._ids(q), [article_id])

    def test_a_current_product_comes_before_a_newer_finished_one(self) -> None:
        current = self._product("switch current")
        finished = self._product("switch finished", status="finished", last_updated=self.TODAY)

        rows = self._find("switch")

        self.assertEqual(
            [(row["article_id"], row["is_current"]) for row in rows],
            [(current, True), (finished, False)],
        )

    def test_a_product_of_a_turned_off_search_is_not_current(self) -> None:
        current = self._product("switch current")
        old = self._product("switch old", job_id="off", last_updated=self.TODAY)
        self.backend.mark_unlisted_searches_disabled({"az/on.json"})

        rows = self._find("switch")

        self.assertEqual(
            [(row["article_id"], row["is_current"], row["last_seen_at"]) for row in rows],
            [(current, True, self.MAY), (old, False, self.TODAY)],
        )

    def test_a_product_in_no_search_has_no_last_sighting(self) -> None:
        self._product("switch alone", job_id=None)

        (row,) = self._find("switch")

        self.assertEqual((row["is_current"], row["last_seen_at"]), (False, None))

    def test_newest_update_first_then_newest_id(self) -> None:
        newest = self._product("switch newest", last_updated=self.TODAY)
        never_updated = self._product("switch new", created_at=self.JUNE, last_updated=None)
        older = self._product("switch older")
        older_too = self._product("switch older too")

        self.assertEqual(self._ids("switch"), [newest, never_updated, older_too, older])

    def test_a_product_in_two_searches_is_listed_once(self) -> None:
        article_id = self._product("switch")
        self._product("switch", job_id="also-on", last_updated=self.TODAY)

        rows = self._find("switch")

        self.assertEqual(
            [(row["article_id"], row["last_seen_at"]) for row in rows],
            [(article_id, self.TODAY)],
        )

    def test_last_sighting_includes_turned_off_searches(self) -> None:
        self._product("switch")
        self._product("switch", job_id="off", last_updated=self.TODAY)
        self.backend.mark_unlisted_searches_disabled({"az/on.json"})

        (row,) = self._find("switch")

        self.assertEqual((row["is_current"], row["last_seen_at"]), (True, self.TODAY))

    def test_limit_defaults_to_ten(self) -> None:
        for index in range(12):
            self._product(f"switch {index}")

        self.assertEqual(len(self._ids("switch")), 10)
        self.assertEqual(len(self._ids("switch", limit=3)), 3)
        self.assertEqual(len(self._ids("switch", limit=20)), 12)

    def test_length_is_checked_after_trimming(self) -> None:
        self.assertEqual(self._find("  ab  "), [])
        self.assertEqual(self._find(f"  {'a' * 100}  "), [])

    def test_bad_parameters_are_rejected(self) -> None:
        cases: tuple[dict[str, object], ...] = (
            {},
            {"q": " a "},
            {"q": "a" * 101},
            {"q": "switch", "limit": 0},
            {"q": "switch", "limit": 21},
        )
        for params in cases:
            with self.subTest(params=params):
                response = self.client.get("/api/articles/search", params=params)

                self.assertEqual(response.status_code, 422, response.text)

    def test_the_backend_finds_nothing_without_words(self) -> None:
        self._product("switch")

        self.assertEqual(self.backend.search_articles_by_title([]), [])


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
        self.assertEqual(body["appears_in"][0]["last_seen_at"], "2026-01-01T00:00:00Z")

    def test_article_detail_404_for_unknown_id(self) -> None:
        response = self.client.get("/api/articles/9999")
        self.assertEqual(response.status_code, 404)

    def test_article_preview_404_for_unknown_id(self) -> None:
        response = self.client.get("/api/articles/9999/preview")
        self.assertEqual(response.status_code, 404)

    def test_article_preview_cache_miss_resolves_and_persists(self) -> None:
        search = self.backend.upsert_search(
            provider="az", job_id="job-1", storage_path="az/job-1.json"
        )
        article_id, _, _ = self.backend.insert_or_get_article(
            provider="az",
            identifier="ASIN1",
            title="Title",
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

        mock_fetch = AsyncMock(return_value="https://example.test/og.jpg")
        with patch("scraper.api.routers.articles.fetch_og_image", mock_fetch):
            response = self.client.get(f"/api/articles/{article_id}/preview")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["image_url"], "https://example.test/og.jpg")
        mock_fetch.assert_awaited_once()

        image_url, checked_at = self.backend.get_article_preview(article_id)
        self.assertEqual(image_url, "https://example.test/og.jpg")
        self.assertIsNotNone(checked_at)

    def test_article_preview_cache_hit_does_not_refetch(self) -> None:
        search = self.backend.upsert_search(
            provider="az", job_id="job-2", storage_path="az/job-2.json"
        )
        article_id, _, _ = self.backend.insert_or_get_article(
            provider="az",
            identifier="ASIN2",
            title="Title",
            price=100.0,
            initial_price=100.0,
            lowest_price=100.0,
            lowest_price_at=None,
            highest_price=100.0,
            highest_price_at=None,
            url="https://example.test/item2",
            status="active",
            hold_misses=0,
            created_at="2026-01-01T00:00:00Z",
            last_updated="2026-01-01T00:00:00Z",
            last_fetched_epoch=0.0,
            search_id=search.id,
            search_status="active",
            search_hold_misses=0,
        )

        first_mock = AsyncMock(return_value="https://example.test/first.jpg")
        with patch("scraper.api.routers.articles.fetch_og_image", first_mock):
            first_response = self.client.get(f"/api/articles/{article_id}/preview")
        self.assertEqual(first_response.status_code, 200)
        self.assertEqual(first_response.json()["image_url"], "https://example.test/first.jpg")

        second_mock = AsyncMock(return_value="https://example.test/second.jpg")
        with patch("scraper.api.routers.articles.fetch_og_image", second_mock):
            second_response = self.client.get(f"/api/articles/{article_id}/preview")

        self.assertEqual(second_response.status_code, 200)
        self.assertEqual(second_response.json()["image_url"], "https://example.test/first.jpg")
        second_mock.assert_not_awaited()

    def test_article_preview_cached_only_without_cache_never_fetches(self) -> None:
        search = self.backend.upsert_search(
            provider="az", job_id="job-3", storage_path="az/job-3.json"
        )
        article_id, _, _ = self.backend.insert_or_get_article(
            provider="az",
            identifier="ASIN3",
            title="Title",
            price=100.0,
            initial_price=100.0,
            lowest_price=100.0,
            lowest_price_at=None,
            highest_price=100.0,
            highest_price_at=None,
            url="https://example.test/item3",
            status="active",
            hold_misses=0,
            created_at="2026-01-01T00:00:00Z",
            last_updated="2026-01-01T00:00:00Z",
            last_fetched_epoch=0.0,
            search_id=search.id,
            search_status="active",
            search_hold_misses=0,
        )

        mock_fetch = AsyncMock(return_value="https://example.test/og.jpg")
        with patch("scraper.api.routers.articles.fetch_og_image", mock_fetch):
            response = self.client.get(f"/api/articles/{article_id}/preview?cached_only=true")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"image_url": None})
        mock_fetch.assert_not_awaited()

        image_url, checked_at = self.backend.get_article_preview(article_id)
        self.assertIsNone(image_url)
        self.assertIsNone(checked_at)

    def test_article_preview_cached_only_returns_expired_cached_image(self) -> None:
        search = self.backend.upsert_search(
            provider="az", job_id="job-4", storage_path="az/job-4.json"
        )
        article_id, _, _ = self.backend.insert_or_get_article(
            provider="az",
            identifier="ASIN4",
            title="Title",
            price=100.0,
            initial_price=100.0,
            lowest_price=100.0,
            lowest_price_at=None,
            highest_price=100.0,
            highest_price_at=None,
            url="https://example.test/item4",
            status="active",
            hold_misses=0,
            created_at="2026-01-01T00:00:00Z",
            last_updated="2026-01-01T00:00:00Z",
            last_fetched_epoch=0.0,
            search_id=search.id,
            search_status="active",
            search_hold_misses=0,
        )
        expired_checked_at = "2020-01-01T00:00:00"
        self.backend.set_article_preview(
            article_id, "https://example.test/cached.jpg", checked_at=expired_checked_at
        )

        mock_fetch = AsyncMock(return_value="https://example.test/fresh.jpg")
        with patch("scraper.api.routers.articles.fetch_og_image", mock_fetch):
            response = self.client.get(f"/api/articles/{article_id}/preview?cached_only=true")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["image_url"], "https://example.test/cached.jpg")
        mock_fetch.assert_not_awaited()

        image_url, checked_at = self.backend.get_article_preview(article_id)
        self.assertEqual(image_url, "https://example.test/cached.jpg")
        self.assertEqual(checked_at, expired_checked_at)

    def test_article_preview_cached_only_404_for_unknown_id(self) -> None:
        response = self.client.get("/api/articles/9999/preview?cached_only=true")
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
