"""Tests for the live-feed WebSocket hub."""

from __future__ import annotations

import unittest
from typing import Any

from scraper.api.websocket import JobStreamHub


class FakeWebSocket:
    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.received: list[dict[str, Any]] = []

    async def send_json(self, data: dict[str, Any]) -> None:
        if self.fail:
            raise ConnectionError("socket closed")
        self.received.append(data)


class JobStreamHubTests(unittest.IsolatedAsyncioTestCase):
    async def test_publish_fans_out_to_every_subscriber_of_that_job(self) -> None:
        hub = JobStreamHub()
        ws_a, ws_b = FakeWebSocket(), FakeWebSocket()
        hub.subscribe(1, ws_a)
        hub.subscribe(1, ws_b)

        await hub.publish(1, {"title": "New item"})

        self.assertEqual(ws_a.received, [{"title": "New item"}])
        self.assertEqual(ws_b.received, [{"title": "New item"}])

    async def test_publish_does_not_cross_wires_between_jobs(self) -> None:
        hub = JobStreamHub()
        ws_job1, ws_job2 = FakeWebSocket(), FakeWebSocket()
        hub.subscribe(1, ws_job1)
        hub.subscribe(2, ws_job2)

        await hub.publish(1, {"title": "For job 1"})

        self.assertEqual(ws_job1.received, [{"title": "For job 1"}])
        self.assertEqual(ws_job2.received, [])

    async def test_publish_with_no_search_id_is_a_no_op(self) -> None:
        hub = JobStreamHub()
        ws = FakeWebSocket()
        hub.subscribe(1, ws)

        await hub.publish(0, {"title": "No search id"})

        self.assertEqual(ws.received, [])

    async def test_dead_subscriber_is_dropped_without_affecting_others(self) -> None:
        hub = JobStreamHub()
        dead, alive = FakeWebSocket(fail=True), FakeWebSocket()
        hub.subscribe(1, dead)
        hub.subscribe(1, alive)

        await hub.publish(1, {"title": "Event"})

        self.assertEqual(alive.received, [{"title": "Event"}])
        # The failing socket was unsubscribed as a side effect.
        await hub.publish(1, {"title": "Second event"})
        self.assertEqual(alive.received, [{"title": "Event"}, {"title": "Second event"}])

    async def test_unsubscribe_removes_the_job_entry_once_empty(self) -> None:
        hub = JobStreamHub()
        ws = FakeWebSocket()
        hub.subscribe(1, ws)
        hub.unsubscribe(1, ws)

        self.assertNotIn(1, hub._subscribers)


if __name__ == "__main__":
    unittest.main()
