from __future__ import annotations

import asyncio
import unittest
from typing import Any, cast
from unittest.mock import AsyncMock, Mock, patch

from aiohttp import ClientError

from shared.scraping import motor_config
from shared.scraping.fetchers import AioHttpFetcher, BrowserFetcher


class FetcherDummyMotor:
    FETCH_TIMEOUT_SECONDS: int = 5
    MAX_RATE_LIMIT_RETRIES = 2
    RATE_LIMIT_SLEEP_CAP = 30
    BLOCKED_BACKOFF_SECONDS = 10
    BROWSER_WAIT_SELECTOR = "section.results"
    BROWSER_BLOCK_SELECTORS: tuple[str, ...] = ()
    debug = False

    def __init__(self) -> None:
        self.blocked_reason: str | None = None
        self.blocked_cooldown: float | int | None = None
        self.blocked_persist: bool | None = None

    def _retry_after_delay(self, value: str | None) -> float:
        if value is None:
            return 0.0
        return min(float(value), float(self.RATE_LIMIT_SLEEP_CAP))

    def mark_blocked(
        self, reason: str, cooldown: float | int | None = None, *, persist: bool = False
    ) -> None:
        self.blocked_reason = reason
        self.blocked_cooldown = cooldown
        self.blocked_persist = persist


class FakeResponse:
    def __init__(self, status: int, text: str = "", headers: dict[str, str] | None = None) -> None:
        self.status = status
        self._text = text
        self.headers = headers or {}

    async def __aenter__(self) -> "FakeResponse":
        return self

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> bool:
        return False

    async def text(self) -> str:
        return self._text


class FakeSession:
    def __init__(self, results: list[FakeResponse | Exception]) -> None:
        self.results = results
        self.calls = 0

    def get(self, *args: Any, **kwargs: Any) -> FakeResponse:
        self.calls += 1
        result = self.results.pop(0)
        if isinstance(result, Exception):
            raise result
        return result


class FakeLocator:
    def __init__(self, count: int, should_raise: bool = False) -> None:
        self.count_value = count
        self.should_raise = should_raise

    async def count(self) -> int:
        if self.should_raise:
            raise RuntimeError("selector failed")
        return self.count_value


class FakePage:
    def __init__(
        self,
        *,
        selectors: dict[str, int] | None = None,
        content: str = "<html></html>",
        url: str = "https://example.test",
        goto_error: Exception | None = None,
        selector_error: bool = False,
        response: Any = None,
    ) -> None:
        self.selectors = selectors or {}
        self._content = content
        self.url = url
        self.goto_error = goto_error
        self.selector_error = selector_error
        self.response = response
        self.closed = False

    async def goto(self, *args: Any, **kwargs: Any) -> Any:
        if self.goto_error:
            raise self.goto_error
        return self.response

    def locator(self, selector: str) -> FakeLocator:
        return FakeLocator(self.selectors.get(selector, 0), self.selector_error)

    async def content(self) -> str:
        return self._content

    async def close(self) -> None:
        self.closed = True


class FakeContext:
    def __init__(self, page: FakePage) -> None:
        self.page = page

    async def new_page(self) -> FakePage:
        return self.page


class AioHttpFetcherTests(unittest.IsolatedAsyncioTestCase):
    async def test_rate_limit_responses_mark_motor_blocked_after_configured_limit(self) -> None:
        motor = FetcherDummyMotor()
        session = FakeSession(
            [
                FakeResponse(429, headers={"Retry-After": "2"}),
                FakeResponse(429, headers={"Retry-After": "3"}),
            ]
        )

        with patch("shared.scraping.fetchers.asyncio.sleep", new=AsyncMock()) as sleep:
            html = await AioHttpFetcher().fetch(motor, session, "https://example.test", retries=5)  # type: ignore[arg-type]

        self.assertIsNone(html)
        self.assertEqual(session.calls, 2)
        self.assertEqual(motor.blocked_reason, "http_429_rate_limited")
        self.assertEqual(motor.blocked_cooldown, 10)
        self.assertTrue(motor.blocked_persist)
        self.assertEqual(sleep.await_count, 2)

    async def test_403_breaks_without_retrying(self) -> None:
        motor = FetcherDummyMotor()
        session = FakeSession([FakeResponse(403)])

        with patch("shared.scraping.fetchers.asyncio.sleep", new=AsyncMock()) as sleep:
            html = await AioHttpFetcher().fetch(motor, session, "https://example.test", retries=3)  # type: ignore[arg-type]

        self.assertIsNone(html)
        self.assertEqual(session.calls, 1)
        sleep.assert_not_awaited()

    async def test_liverpool_404_retries_and_can_recover(self) -> None:
        motor = FetcherDummyMotor()
        session = FakeSession([FakeResponse(404), FakeResponse(200, "<html>ok</html>")])

        with patch("shared.scraping.fetchers.asyncio.sleep", new=AsyncMock()) as sleep:
            html = await AioHttpFetcher().fetch(
                motor,
                cast(Any, session),
                "https://www.liverpool.com.mx/tienda/zapatos/N-token",
                retries=2,
            )

        self.assertEqual(html, "<html>ok</html>")
        self.assertEqual(session.calls, 2)
        sleep.assert_awaited_once()

    async def test_declarative_retryable_status_codes_on_motor_are_retried(self) -> None:
        motor = FetcherDummyMotor()
        motor.RETRYABLE_STATUS_CODES = (404,)  # type: ignore[attr-defined]
        session = FakeSession([FakeResponse(404), FakeResponse(200, "<html>recovered</html>")])

        with patch("shared.scraping.fetchers.asyncio.sleep", new=AsyncMock()) as sleep:
            html = await AioHttpFetcher().fetch(
                motor,
                cast(Any, session),
                "https://example.test/custom-provider",
                retries=2,
            )

        self.assertEqual(html, "<html>recovered</html>")
        self.assertEqual(session.calls, 2)
        sleep.assert_awaited_once()

    async def test_non_liverpool_404_still_breaks_without_retrying(self) -> None:
        motor = FetcherDummyMotor()
        session = FakeSession([FakeResponse(404), FakeResponse(200, "<html>ok</html>")])

        with patch("shared.scraping.fetchers.asyncio.sleep", new=AsyncMock()) as sleep:
            html = await AioHttpFetcher().fetch(
                motor,
                cast(Any, session),
                "https://example.test/not-found",
                retries=2,
            )

        self.assertIsNone(html)
        self.assertEqual(session.calls, 1)
        sleep.assert_not_awaited()

    async def test_transient_client_error_retries_and_returns_later_success(self) -> None:
        motor = FetcherDummyMotor()
        session = FakeSession([ClientError("temporary"), FakeResponse(200, "<html>ok</html>")])

        with patch("shared.scraping.fetchers.asyncio.sleep", new=AsyncMock()) as sleep:
            html = await AioHttpFetcher().fetch(motor, session, "https://example.test", retries=2)  # type: ignore[arg-type]

        self.assertEqual(html, "<html>ok</html>")
        self.assertEqual(session.calls, 2)
        sleep.assert_awaited_once()


class BrowserFetcherEdgeTests(unittest.IsolatedAsyncioTestCase):
    async def test_browser_startup_error_marks_blocked(self) -> None:
        motor = FetcherDummyMotor()
        fetcher = BrowserFetcher()
        fetcher._get_context = AsyncMock(side_effect=RuntimeError("no browser"))  # type: ignore[method-assign]

        html = await fetcher.fetch(motor, None, "https://example.test")

        self.assertIsNone(html)
        self.assertEqual(motor.blocked_reason, "browser_startup_error")
        self.assertFalse(motor.blocked_persist)

    async def test_browser_navigation_timeout_marks_timeout_and_closes_page(self) -> None:
        motor = FetcherDummyMotor()
        page = FakePage(goto_error=TimeoutError("slow"))
        fetcher = BrowserFetcher()
        fetcher._get_context = AsyncMock(return_value=FakeContext(page))  # type: ignore[method-assign]

        html = await fetcher.fetch(motor, None, "https://example.test")

        self.assertIsNone(html)
        self.assertEqual(motor.blocked_reason, "browser_timeout")
        self.assertFalse(motor.blocked_persist)
        self.assertTrue(page.closed)

    async def test_empty_browser_content_marks_empty_content(self) -> None:
        motor = FetcherDummyMotor()
        page = FakePage(selectors={"section.results": 1}, content="  ")
        fetcher = BrowserFetcher()
        fetcher._get_context = AsyncMock(return_value=FakeContext(page))  # type: ignore[method-assign]

        html = await fetcher.fetch(motor, None, "https://example.test")

        self.assertIsNone(html)
        self.assertEqual(motor.blocked_reason, "browser_empty_content")
        self.assertFalse(motor.blocked_persist)

    async def test_url_block_selector_does_not_query_locator(self) -> None:
        motor = FetcherDummyMotor()
        motor.BROWSER_BLOCK_SELECTORS = ("url*=account-verification",)
        page = Mock(url="https://example.test/account-verification")

        blocked = await BrowserFetcher()._is_blocked(page, motor.BROWSER_BLOCK_SELECTORS)

        self.assertTrue(blocked)
        page.locator.assert_not_called()

    async def test_selector_errors_are_treated_as_missing_selectors(self) -> None:
        page = FakePage(selector_error=True)

        self.assertFalse(await BrowserFetcher._selector_exists(page, "section.results"))

    async def test_get_context_uses_cors_safe_headers_and_chromium_user_agent(self) -> None:
        fetcher = BrowserFetcher()
        fetcher._context = None
        fake_context = Mock()
        fake_context.add_init_script = AsyncMock()
        fake_browser = Mock()
        fake_browser.new_context = AsyncMock(return_value=fake_context)
        fake_pw = Mock()
        fake_pw.chromium.launch = AsyncMock(return_value=fake_browser)
        fake_pw_cm = Mock()
        fake_pw_cm.start = AsyncMock(return_value=fake_pw)

        with (
            patch(
                "shared.scraping.fetchers.get_random_header",
                return_value={
                    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) Version/18.6 Safari/605.1.15",
                    "Accept-Language": "es-MX,es;q=0.9",
                    "Sec-Fetch-Mode": "navigate",
                    "Cache-Control": "no-cache",
                },
            ),
            patch("playwright.async_api.async_playwright", return_value=fake_pw_cm),
        ):
            context = await fetcher._get_context()

        self.assertIs(context, fake_context)
        call_kwargs = fake_browser.new_context.call_args.kwargs
        self.assertIn("Chrome/", call_kwargs["user_agent"])
        self.assertEqual(
            call_kwargs["extra_http_headers"],
            {"Accept-Language": "es-MX,es;q=0.9"},
        )
        fake_context.add_init_script.assert_awaited_once()
        fetcher._context = None


class FakeNavigationResponse:
    def __init__(self, status: int = 200, headers: dict[str, str] | None = None) -> None:
        self.status = status
        self.headers = headers or {}


class BrowserChallengeDetectionTests(unittest.IsolatedAsyncioTestCase):
    """Bot challenges and rate limits seen by the headless browser."""

    async def _fetch(self, motor: FetcherDummyMotor, page: FakePage) -> str | None:
        fetcher = BrowserFetcher()
        fetcher._get_context = AsyncMock(return_value=FakeContext(page))  # type: ignore[method-assign]
        fetcher._wait_for_page = AsyncMock(wraps=fetcher._wait_for_page)  # type: ignore[method-assign]
        self.wait_for_page = fetcher._wait_for_page
        return await fetcher.fetch(motor, None, "https://example.test")

    async def test_cf_mitigated_challenge_is_reported_without_waiting(self) -> None:
        motor = FetcherDummyMotor()
        page = FakePage(response=FakeNavigationResponse(403, {"cf-mitigated": "challenge"}))

        html = await self._fetch(motor, page)

        self.assertIsNone(html)
        self.assertEqual(motor.blocked_reason, "cloudflare_challenge")
        self.assertEqual(motor.blocked_cooldown, 10)
        self.assertTrue(motor.blocked_persist)
        self.wait_for_page.assert_not_awaited()
        self.assertTrue(page.closed)

    async def test_rate_limited_response_uses_the_longer_cooldown(self) -> None:
        for status, headers, cooldown in (
            (429, {"retry-after": "25"}, 25.0),
            (503, {"retry-after": "2"}, 10.0),
        ):
            with self.subTest(status=status):
                motor = FetcherDummyMotor()
                page = FakePage(response=FakeNavigationResponse(status, headers))

                html = await self._fetch(motor, page)

                self.assertIsNone(html)
                self.assertEqual(motor.blocked_reason, f"http_{status}_rate_limited")
                self.assertEqual(motor.blocked_cooldown, cooldown)
                self.assertTrue(motor.blocked_persist)
                self.wait_for_page.assert_not_awaited()
                self.assertTrue(page.closed)

    async def test_missing_response_waits_for_the_page_as_before(self) -> None:
        motor = FetcherDummyMotor()
        page = FakePage(selectors={"section.results": 1}, content="<html>ok</html>")

        self.assertEqual(await self._fetch(motor, page), "<html>ok</html>")
        self.assertIsNone(motor.blocked_reason)

    async def test_shipped_palacio_selectors_block_challenge_pages_on_first_poll(self) -> None:
        selectors = tuple(
            motor_config.lookup_class_config(motor_config.load_motor_config(), "PalacioDeHierro")[
                "BROWSER_BLOCK_SELECTORS"
            ]
        )
        pages = {
            "challenge url": FakePage(url="https://example.test/tablets/?__cf_chl_rt_tk=abc"),
            "spanish body": FakePage(
                selectors={"body:has-text('Verificación de seguridad en curso')": 1}
            ),
        }
        for name, page in pages.items():
            with self.subTest(name):
                motor = FetcherDummyMotor()
                motor.BROWSER_BLOCK_SELECTORS = selectors

                with patch("shared.scraping.fetchers.asyncio.sleep", new=AsyncMock()) as sleep:
                    html = await self._fetch(motor, page)

                self.assertIsNone(html)
                self.assertEqual(motor.blocked_reason, "browser_blocked")
                self.assertTrue(motor.blocked_persist)
                sleep.assert_not_awaited()

    async def test_normal_page_with_challenge_platform_script_is_not_blocked(self) -> None:
        motor = FetcherDummyMotor()
        motor.BROWSER_BLOCK_SELECTORS = tuple(
            motor_config.lookup_class_config(motor_config.load_motor_config(), "PalacioDeHierro")[
                "BROWSER_BLOCK_SELECTORS"
            ]
        )
        content = '<script src="/cdn-cgi/challenge-platform/scripts/jsd/main.js"></script>'
        page = FakePage(selectors={"section.results": 1}, content=content)

        self.assertEqual(await self._fetch(motor, page), content)
        self.assertIsNone(motor.blocked_reason)

    async def test_cloudflare_served_pages_without_a_challenge_are_returned(self) -> None:
        for status, headers in (
            (200, {"server": "cloudflare", "cf-ray": "abc", "cf-cache-status": "HIT"}),
            (403, {"server": "cloudflare"}),
            (200, {"cf-mitigated": "other"}),
        ):
            with self.subTest(status=status, headers=headers):
                motor = FetcherDummyMotor()
                page = FakePage(
                    selectors={"section.results": 1},
                    content="<html>ok</html>",
                    response=FakeNavigationResponse(status, headers),
                )

                self.assertEqual(await self._fetch(motor, page), "<html>ok</html>")
                self.assertIsNone(motor.blocked_reason)

    async def test_navigation_error_and_wait_timeout_are_not_persisted(self) -> None:
        for name, page, reason in (
            ("navigation", FakePage(goto_error=RuntimeError("reset")), "browser_navigation_error"),
            ("wait", FakePage(), "browser_timeout"),
        ):
            with self.subTest(name):
                motor = FetcherDummyMotor()
                loop = Mock()
                loop.time.side_effect = [0.0, 0.0, 10.0]

                with (
                    patch("shared.scraping.fetchers.asyncio.get_running_loop", return_value=loop),
                    patch("shared.scraping.fetchers.asyncio.sleep", new=AsyncMock()),
                ):
                    self.assertIsNone(await self._fetch(motor, page))

                self.assertEqual(motor.blocked_reason, reason)
                self.assertFalse(motor.blocked_persist)


class FakeBrowser:
    def __init__(self) -> None:
        self.connected = True

    def is_connected(self) -> bool:
        return self.connected


class CrashablePage(FakePage):
    """Page whose browser can die while navigating or while waiting for content."""

    def __init__(self, context: "CrashableContext", crash_on: str | None) -> None:
        super().__init__(selectors={"section.results": 1}, content="<html>ok</html>")
        self.context = context
        self.crash_on = crash_on

    async def goto(self, *args: Any, **kwargs: Any) -> Any:
        await asyncio.sleep(0)
        if self.crash_on == "goto":
            self.context.browser.connected = False
        if not self.context.browser.connected:
            raise RuntimeError("Target page, context or browser has been closed")
        if self.crash_on == "wait":
            self.context.browser.connected = False
            self.selector_error = True
        return None


class CrashableContext:
    def __init__(self, crash_on: str | None = None) -> None:
        self.browser = FakeBrowser()
        self.crash_on = crash_on
        self.add_init_script = AsyncMock()
        self.close = AsyncMock()

    async def new_page(self) -> CrashablePage:
        if not self.browser.connected:
            raise RuntimeError("Target page, context or browser has been closed")
        return CrashablePage(self, self.crash_on)


class BrowserRelaunchTests(unittest.IsolatedAsyncioTestCase):
    """A dead Chromium process must not take browser stores down until a restart."""

    def _fetcher(self, *contexts: CrashableContext) -> BrowserFetcher:
        remaining = list(contexts)

        async def launch(**_: Any) -> Any:
            context = remaining.pop(0)
            return Mock(
                new_context=AsyncMock(return_value=context),
                is_connected=context.browser.is_connected,
                close=AsyncMock(),
            )

        self.launch = AsyncMock(side_effect=launch)
        playwright = Mock(stop=AsyncMock())
        playwright.chromium.launch = self.launch
        manager = Mock(start=AsyncMock(return_value=playwright))
        patcher = patch("playwright.async_api.async_playwright", return_value=manager)
        patcher.start()
        self.addCleanup(patcher.stop)
        fetcher = BrowserFetcher()
        fetcher._lock = asyncio.Lock()
        return fetcher

    async def test_browser_that_died_between_fetches_is_replaced(self) -> None:
        first, second = CrashableContext(), CrashableContext()
        fetcher = self._fetcher(first, second)
        self.assertIsNotNone(await fetcher.fetch(FetcherDummyMotor(), None, "https://x.test"))
        first.browser.connected = False
        motor = FetcherDummyMotor()

        html = await fetcher.fetch(motor, None, "https://x.test")

        self.assertEqual(html, "<html>ok</html>")
        self.assertIsNone(motor.blocked_reason)
        self.assertEqual(self.launch.await_count, 2)
        first.close.assert_awaited_once()

    async def test_crash_during_a_fetch_is_retried_once_on_a_new_browser(self) -> None:
        for crash_on in ("goto", "wait"):
            with self.subTest(crash_on):
                fetcher = self._fetcher(CrashableContext(crash_on), CrashableContext())
                motor = FetcherDummyMotor()

                with patch("shared.scraping.fetchers.asyncio.sleep", new=AsyncMock()):
                    html = await fetcher.fetch(motor, None, "https://x.test")

                self.assertEqual(html, "<html>ok</html>")
                self.assertIsNone(motor.blocked_reason)
                self.assertEqual(self.launch.await_count, 2)

    async def test_second_crash_gives_up_without_a_persisted_block(self) -> None:
        fetcher = self._fetcher(*(CrashableContext("goto") for _ in range(3)))
        motor = FetcherDummyMotor()

        self.assertIsNone(await fetcher.fetch(motor, None, "https://x.test"))

        self.assertEqual(motor.blocked_reason, "browser_navigation_error")
        self.assertFalse(motor.blocked_persist)
        self.assertEqual(self.launch.await_count, 2)

    async def test_errors_and_challenges_on_a_live_browser_are_not_retried(self) -> None:
        challenge = FakeNavigationResponse(403, {"cf-mitigated": "challenge"})
        for page, reason in (
            (FakePage(goto_error=RuntimeError("reset")), "browser_navigation_error"),
            (FakePage(goto_error=TimeoutError("slow")), "browser_timeout"),
            (FakePage(response=challenge), "cloudflare_challenge"),
        ):
            with self.subTest(reason):
                context = CrashableContext()
                context.new_page = AsyncMock(return_value=page)  # type: ignore[method-assign]
                fetcher = self._fetcher(context, CrashableContext())
                motor = FetcherDummyMotor()

                self.assertIsNone(await fetcher.fetch(motor, None, "https://x.test"))

                self.assertEqual(motor.blocked_reason, reason)
                context.new_page.assert_awaited_once()
                self.assertEqual(self.launch.await_count, 1)

    async def test_two_fetches_hit_by_one_crash_share_one_relaunch(self) -> None:
        fetcher = self._fetcher(CrashableContext("goto"), CrashableContext(), CrashableContext())
        motors = [FetcherDummyMotor(), FetcherDummyMotor()]

        pages = await asyncio.gather(*(fetcher.fetch(m, None, "https://x.test") for m in motors))

        self.assertEqual(pages, ["<html>ok</html>"] * 2)
        self.assertEqual([m.blocked_reason for m in motors], [None, None])
        self.assertEqual(self.launch.await_count, 2)

    async def test_context_that_cannot_open_pages_is_replaced(self) -> None:
        """A dead Playwright driver leaves ``is_connected()`` stuck on ``True``."""
        broken = CrashableContext()
        broken.new_page = AsyncMock(  # type: ignore[method-assign]
            side_effect=RuntimeError("Connection closed while reading from the driver")
        )
        fetcher = self._fetcher(broken, CrashableContext())
        motor = FetcherDummyMotor()

        self.assertEqual(await fetcher.fetch(motor, None, "https://x.test"), "<html>ok</html>")

        self.assertIsNone(motor.blocked_reason)
        self.assertEqual(self.launch.await_count, 2)

    async def test_sibling_of_a_discarded_browser_is_retried(self) -> None:
        """Replacing a live browser must not cost the other store's job a cooldown."""
        for phase in ("goto", "wait"):
            with self.subTest(phase):
                shared = CrashableContext()
                sibling_page = CrashablePage(shared, None)
                navigating, replaced = asyncio.Event(), asyncio.Event()

                async def goto(*args: Any, **kwargs: Any) -> None:
                    navigating.set()
                    await replaced.wait()
                    sibling_page.selector_error = True
                    if phase == "goto":
                        raise RuntimeError("Target page, context or browser has been closed")

                sibling_page.goto = goto  # type: ignore[method-assign]
                shared.new_page = AsyncMock(  # type: ignore[method-assign]
                    side_effect=[sibling_page, RuntimeError("Cannot open a page")]
                )
                fetcher = self._fetcher(shared, CrashableContext())
                sibling, other = FetcherDummyMotor(), FetcherDummyMotor()
                sibling.FETCH_TIMEOUT_SECONDS = 1

                task = asyncio.create_task(fetcher.fetch(sibling, None, "https://a.test"))
                await navigating.wait()
                self.assertIsNotNone(await fetcher.fetch(other, None, "https://b.test"))
                replaced.set()

                self.assertEqual(await task, "<html>ok</html>")
                self.assertIsNone(sibling.blocked_reason)
                self.assertEqual(self.launch.await_count, 2)
