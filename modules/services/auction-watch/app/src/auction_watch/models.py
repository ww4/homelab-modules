"""The one lot shape every source produces."""

from __future__ import annotations

from pydantic import BaseModel


class Lot(BaseModel):
    site: str                      # "hibid", "govdeals"
    lot_id: str                    # the site's own id, as text
    auction_id: str | None = None
    auction_name: str | None = None
    seller: str | None = None      # auctioneer / selling agency
    category: str | None = None    # the search label that found it
    title: str
    description: str | None = None
    make: str | None = None
    model: str | None = None
    year: int | None = None
    hours: int | None = None
    city: str | None = None
    state: str | None = None
    zip: str | None = None
    distance_miles: float | None = None
    closes_at: str | None = None   # ISO 8601, site-local time as given
    current_bid: float | None = None
    bid_count: int | None = None
    url: str
    photo_url: str | None = None   # full size
    thumb_url: str | None = None
    picture_count: int | None = None
