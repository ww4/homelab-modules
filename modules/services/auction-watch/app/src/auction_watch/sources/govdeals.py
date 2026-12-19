"""GovDeals: the search API its own pages call.

govdeals.com renders in the browser; the lots come from Liquidity Services'
search service (`<maestroUrl>/search/list`), which the page calls with an
API key published in the page's own configuration. The operator approved
calling it the same way (2026-12-18). The key and URLs are read from the
public home page at the start of every run, never stored, so a rotated key
is picked up rather than baked in.

No login, no bidding; same 5 s pace as every other request.
"""

from __future__ import annotations

import json
import logging
import re
import uuid
from collections.abc import AsyncIterator

import httpx

from .. import extract
from ..config import GovDealsConfig
from ..models import Lot
from .base import Blocked, Pacer, check_blocked

log = logging.getLogger(__name__)

HOME = "https://www.govdeals.com/"


class SiteChanged(Exception):
    """The page no longer carries what the collector needs: a broken source, not a quiet night."""


def page_settings(html: str) -> dict[str, str]:
    out = {}
    for k in ("maestroUrl", "maestroApiKey", "optimizerServerUrlAssets"):
        m = re.search(rf'"{k}"\s*:\s*"([^"]+)"', html)
        if not m:
            raise SiteChanged(f"govdeals.com no longer publishes {k}")
        out[k] = m.group(1)
    return out


def to_lot(r: dict, assets_url: str, brands: list[str]) -> Lot:
    title = (r.get("assetShortDescription") or "").strip() or f"Asset {r.get('assetId')}"
    make = (r.get("makebrand") or "").strip() or None
    model = (r.get("model") or "").strip() or None
    if not make:
        make, guessed = extract.make_model(title, brands)
        model = model or guessed
    year = r.get("modelYear")
    try:
        year = int(year) if year else extract.year(title)
    except ValueError:
        year = extract.year(title)
    photo = r.get("photo")
    base = f"{assets_url}/photos/{r['accountId']}/{photo}" if photo else None
    sep = "&" if base and "?" in base else "?"
    return Lot(
        site="govdeals",
        lot_id=f"{r['accountId']}-{r['assetId']}",
        auction_id=str(r.get("auctionId")) if r.get("auctionId") is not None else None,
        auction_name=r.get("displayEventId"),
        seller=r.get("companyName"),
        category=r.get("categoryDescription"),
        title=title,
        description=r.get("assetLongDescription"),
        make=make,
        model=model,
        year=year,
        hours=extract.hours(title),
        city=r.get("locationCity"),
        state=r.get("locationState"),
        zip=r.get("locationZip"),
        closes_at=r.get("assetAuctionEndDateUtc"),
        current_bid=r.get("currentBid"),
        bid_count=r.get("bidCount"),
        url=f"https://www.govdeals.com/asset/{r['assetId']}/{r['accountId']}",
        photo_url=f"{base}{sep}w=1200" if base else None,
        thumb_url=f"{base}{sep}w=350" if base else None,
    )


class GovDeals:
    name = "govdeals"

    def __init__(self, cfg: GovDealsConfig, http: httpx.AsyncClient, pacer: Pacer, brands: list[str]) -> None:
        self.cfg = cfg
        self.http = http
        self.pacer = pacer
        self.brands = brands
        self.requests = 0

    async def _settings(self) -> dict[str, str]:
        await self.pacer.wait()
        self.requests += 1
        r = await self.http.get(HOME)
        check_blocked(r)
        r.raise_for_status()
        return page_settings(r.text)

    async def _page(self, s: dict[str, str], page: int) -> tuple[list[dict], int]:
        await self.pacer.wait()
        self.requests += 1
        body = {
            "businessId": "GD",
            "categoryIds": ",".join(self.cfg.categories),
            "page": page,
            "displayRows": self.cfg.page_size,
            "requestType": "search",
            "responseStyle": "productsOnly",
            "facets": [],
            "facetsFilter": [],
            "sortField": "auctionclose",
            "sortOrder": "asc",
        }
        r = await self.http.post(
            f"{s['maestroUrl']}/search/list",
            content=json.dumps(body),
            headers={
                "Content-Type": "application/json",
                "Origin": "https://www.govdeals.com",
                "Referer": HOME,
                "x-api-key": s["maestroApiKey"],
                "x-user-id": "-1",
                "x-api-correlation-id": str(uuid.uuid4()),
            },
        )
        check_blocked(r)
        r.raise_for_status()
        data = r.json()
        if "assetSearchResults" not in data:
            raise SiteChanged(f"search/list answered without assetSearchResults: {str(data)[:200]}")
        return data["assetSearchResults"] or [], int(r.headers.get("x-total-count") or 0)

    async def lots(self) -> AsyncIterator[Lot]:
        s = await self._settings()
        states = {x.upper() for x in self.cfg.states}
        page = 1
        while page <= self.cfg.max_pages:
            rows, total = await self._page(s, page)
            log.info("govdeals page %d: %d rows of %d", page, len(rows), total)
            for row in rows:
                if row.get("isSoldAuction"):
                    continue
                if states and (row.get("locationState") or "").upper() not in states:
                    continue
                yield to_lot(row, s["optimizerServerUrlAssets"], self.brands)
            if not rows or page * self.cfg.page_size >= total:
                break
            page += 1
        else:
            log.warning("govdeals: stopped at max_pages=%d", self.cfg.max_pages)
