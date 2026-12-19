"""Shared polite HTTP for every source: one request at a time, a fixed gap,
and a hard stop (never a retry-harder) when a site says no."""

from __future__ import annotations

import asyncio
import logging
import time

import httpx

from ..config import Politeness

log = logging.getLogger(__name__)


class Blocked(Exception):
    """The site refused us (403/429, a challenge page). Stop and report; do not evade."""


class Pacer:
    def __init__(self, delay_s: float) -> None:
        self.delay_s = delay_s
        self._last = 0.0

    async def wait(self) -> None:
        gap = self.delay_s - (time.monotonic() - self._last)
        if gap > 0:
            await asyncio.sleep(gap)
        self._last = time.monotonic()


def client(p: Politeness, proxy: str | None) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        headers={"User-Agent": p.user_agent, "Accept-Language": "en-US,en;q=0.9"},
        timeout=p.timeout_s,
        follow_redirects=True,
        proxy=proxy,
    )


def check_blocked(r: httpx.Response) -> None:
    if r.status_code in (401, 403, 429):
        raise Blocked(f"HTTP {r.status_code} from {r.request.url.host}")
    ct = r.headers.get("content-type", "")
    if "text/html" in ct and any(s in r.text[:5000].lower() for s in ("captcha", "cf-challenge", "access denied")):
        raise Blocked(f"challenge page from {r.request.url.host}")
