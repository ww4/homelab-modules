"""HiBid: the public GraphQL lot search the hibid.com pages themselves call.

No login, no bidding. One query per page of 100 lots, 5 s apart
(robots.txt Crawl-delay). Only /graphql and lot pages are touched, none of
the robots.txt Disallow paths.
"""

from __future__ import annotations

import logging
import re
from collections.abc import AsyncIterator
from datetime import datetime, timedelta, timezone

import httpx

from .. import extract
from ..config import HiBidConfig, HiBidSearch
from ..models import Lot
from .base import Blocked, Pacer, check_blocked

log = logging.getLogger(__name__)

ENDPOINT = "https://hibid.com/graphql"

QUERY = """
query LotSearch($pageNumber: Int!, $pageLength: Int!, $category: CategoryId, $zip: String, $miles: Int) {
  lotSearch(
    input: {category: $category, zip: $zip, miles: $miles, status: OPEN, countAsView: false}
    pageNumber: $pageNumber
    pageLength: $pageLength
    sortDirection: DESC
  ) {
    pagedResults {
      totalCount
      results {
        id
        lead
        description
        lotNumber
        pictureCount
        featuredPicture { fullSizeLocation hdThumbnailLocation thumbnailLocation }
        lotState { highBid bidCount timeLeftSeconds isClosed status }
        auction {
          id eventName eventCity eventState eventZip bidCloseDateTime distanceMiles
          auctioneer { name }
        }
      }
    }
  }
}
"""


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:80] or "lot"


def _clean(html: str | None) -> str | None:
    if not html:
        return None
    text = re.sub(r"<br\s*/?>|</p>", "\n", html, flags=re.I)
    text = re.sub(r"<[^>]+>", "", text)
    text = re.sub(r"&nbsp;", " ", text)
    text = re.sub(r"&amp;", "&", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip() or None


def to_lot(r: dict, search: HiBidSearch, brands: list[str]) -> Lot:
    a = r.get("auction") or {}
    st = r.get("lotState") or {}
    pic = r.get("featuredPicture") or {}
    title = (r.get("lead") or "").strip() or f"Lot {r.get('lotNumber')}"
    desc = _clean(r.get("description"))
    text = f"{title}\n{desc or ''}"
    make, model = extract.make_model(title, brands)
    # A lot closes on its own soft-close clock, often well after the auction's
    # nominal bidCloseDateTime (which is also in the auctioneer's local time,
    # no zone). timeLeftSeconds is exact, so prefer it, as UTC.
    left = st.get("timeLeftSeconds")
    if left and left > 0:
        closes = (datetime.now(timezone.utc) + timedelta(seconds=left)).isoformat(timespec="seconds").replace("+00:00", "Z")
    else:
        closes = a.get("bidCloseDateTime")
    full = pic.get("fullSizeLocation")
    thumb = pic.get("thumbnailLocation") or (f"{full}&h=350&w=350" if full else None)
    return Lot(
        site="hibid",
        lot_id=str(r["id"]),
        auction_id=str(a.get("id")) if a.get("id") else None,
        auction_name=a.get("eventName"),
        seller=(a.get("auctioneer") or {}).get("name"),
        category=search.label or str(search.category),
        title=title,
        description=desc,
        make=make,
        model=model,
        year=extract.year(title),
        hours=extract.hours(text),
        city=a.get("eventCity"),
        state=a.get("eventState"),
        zip=a.get("eventZip"),
        distance_miles=a.get("distanceMiles"),
        closes_at=closes,
        current_bid=st.get("highBid"),
        bid_count=st.get("bidCount"),
        url=f"https://hibid.com/lot/{r['id']}/{_slug(title)}",
        photo_url=full,
        thumb_url=thumb,
        picture_count=r.get("pictureCount"),
    )


class HiBid:
    name = "hibid"

    def __init__(self, cfg: HiBidConfig, http: httpx.AsyncClient, pacer: Pacer, brands: list[str]) -> None:
        self.cfg = cfg
        self.http = http
        self.pacer = pacer
        self.brands = brands
        self.requests = 0

    async def _page(self, search: HiBidSearch, page: int) -> dict:
        await self.pacer.wait()
        self.requests += 1
        variables = {"pageNumber": page, "pageLength": self.cfg.page_length, "category": search.category}
        if search.zip and search.miles:
            variables |= {"zip": search.zip, "miles": search.miles}
        r = await self.http.post(
            ENDPOINT,
            json={"operationName": "LotSearch", "query": QUERY, "variables": variables},
            headers={"Origin": "https://hibid.com", "Referer": "https://hibid.com/"},
        )
        check_blocked(r)
        r.raise_for_status()
        body = r.json()
        if body.get("errors"):
            msg = "; ".join(e.get("message", "?") for e in body["errors"])
            if any(w in msg.lower() for w in ("rate", "throttl", "forbidden", "denied")):
                raise Blocked(f"HiBid GraphQL: {msg}")
            raise RuntimeError(f"HiBid GraphQL error: {msg}")
        return body["data"]["lotSearch"]["pagedResults"]

    async def lots(self) -> AsyncIterator[Lot]:
        seen: set[str] = set()
        for search in self.cfg.searches:
            page = 1
            while page <= self.cfg.max_pages:
                res = await self._page(search, page)
                rows = res.get("results") or []
                total = res.get("totalCount") or 0
                log.info("hibid %s page %d: %d rows of %d", search.label or search.category, page, len(rows), total)
                for row in rows:
                    if (row.get("lotState") or {}).get("isClosed"):
                        continue
                    lot = to_lot(row, search, self.brands)
                    if lot.lot_id in seen:
                        continue
                    seen.add(lot.lot_id)
                    yield lot
                if not rows or page * self.cfg.page_length >= total:
                    break
                page += 1
            else:
                log.warning("hibid %s: stopped at max_pages=%d; raise it to see the rest", search.label, self.cfg.max_pages)
