from __future__ import annotations

import unittest
from typing import Any
from unittest.mock import patch

from aiohttp import ClientError

from utils.og_image import fetch_og_image


class FakeResponse:
    def __init__(self, status: int, text: str = "") -> None:
        self.status = status
        self._text = text

    async def __aenter__(self) -> "FakeResponse":
        return self

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> bool:
        return False

    async def text(self) -> str:
        return self._text


class FakeSession:
    def __init__(self, result: FakeResponse | Exception) -> None:
        self.result = result

    def get(self, *args: Any, **kwargs: Any) -> FakeResponse:
        if isinstance(self.result, Exception):
            raise self.result
        return self.result

    async def __aenter__(self) -> "FakeSession":
        return self

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> bool:
        return False


class FetchOgImageTests(unittest.IsolatedAsyncioTestCase):
    async def test_returns_og_image_when_present(self) -> None:
        html = """
        <html><head>
        <meta property="og:image" content="https://example.test/og.jpg">
        </head></html>
        """
        with patch(
            "utils.og_image.ClientSession",
            return_value=FakeSession(FakeResponse(200, html)),
        ):
            result = await fetch_og_image("https://example.test/page")

        self.assertEqual(result, "https://example.test/og.jpg")

    async def test_falls_back_to_twitter_image_when_og_image_absent(self) -> None:
        html = """
        <html><head>
        <meta name="twitter:image" content="https://example.test/tw.jpg">
        </head></html>
        """
        with patch(
            "utils.og_image.ClientSession",
            return_value=FakeSession(FakeResponse(200, html)),
        ):
            result = await fetch_og_image("https://example.test/page")

        self.assertEqual(result, "https://example.test/tw.jpg")

    async def test_non_200_response_returns_none(self) -> None:
        with patch(
            "utils.og_image.ClientSession",
            return_value=FakeSession(FakeResponse(404, "")),
        ):
            result = await fetch_og_image("https://example.test/page")

        self.assertIsNone(result)

    async def test_malformed_or_empty_html_returns_none(self) -> None:
        with patch(
            "utils.og_image.ClientSession",
            return_value=FakeSession(FakeResponse(200, "")),
        ):
            result = await fetch_og_image("https://example.test/page")

        self.assertIsNone(result)

    async def test_relative_image_url_is_resolved_via_urljoin(self) -> None:
        html = """
        <html><head>
        <meta property="og:image" content="/static/og.jpg">
        </head></html>
        """
        with patch(
            "utils.og_image.ClientSession",
            return_value=FakeSession(FakeResponse(200, html)),
        ):
            result = await fetch_og_image("https://example.test/page/sub")

        self.assertEqual(result, "https://example.test/static/og.jpg")

    async def test_client_error_returns_none_instead_of_propagating(self) -> None:
        with patch(
            "utils.og_image.ClientSession",
            return_value=FakeSession(ClientError("boom")),
        ):
            result = await fetch_og_image("https://example.test/page")

        self.assertIsNone(result)

    async def test_timeout_returns_none_instead_of_propagating(self) -> None:
        with patch(
            "utils.og_image.ClientSession",
            return_value=FakeSession(TimeoutError("slow")),
        ):
            result = await fetch_og_image("https://example.test/page")

        self.assertIsNone(result)


if __name__ == "__main__":
    unittest.main()
