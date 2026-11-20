"""Server-side Open Graph image resolver.

Fetches a target URL and extracts its ``og:image`` (falling back to
``twitter:image``) meta tag, the same way Telegram's own link-preview bot
resolves a page's preview image. This replaces the frontend's prior reliance
on the public, rate-limited Microlink API.
"""

from __future__ import annotations

from urllib.parse import urljoin

from aiohttp import ClientError, ClientSession, ClientTimeout
from bs4 import BeautifulSoup

from utils.headers import get_random_header


async def fetch_og_image(url: str) -> str | None:
    """Fetch ``url`` and return its resolved ``og:image`` URL, or ``None``.

    Returns ``None`` on any failure: non-200 status, timeout, network error,
    missing tag, or malformed HTML. Never raises.
    """
    try:
        async with ClientSession() as session:
            async with session.get(
                url,
                headers=get_random_header(),
                timeout=ClientTimeout(total=8),
            ) as resp:
                if resp.status != 200:
                    return None
                html = await resp.text()
    except ClientError, TimeoutError:  # PEP 758 bare multi-exception (Python 3.14+)
        return None

    try:
        soup = BeautifulSoup(html, "lxml")
        tag = soup.find("meta", property="og:image") or soup.find(
            "meta", attrs={"name": "twitter:image"}
        )
        if tag is None:
            return None
        content = tag.get("content")
        if not content:
            return None
        return urljoin(url, str(content))
    except Exception:
        return None
