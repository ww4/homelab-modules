"""Rough distance between two US ZIP codes, from 3-digit ZIP prefix centroids.

data/zip3.json is derived from the US Census Bureau 2023 ZCTA Gazetteer
(public domain): the mean internal point of every ZCTA sharing a 3-digit
prefix. Good to a few tens of miles, which is all "is this nearby?" needs.
"""

from __future__ import annotations

import json
import math
import re
from functools import lru_cache
from importlib import resources


@lru_cache(maxsize=1)
def _table() -> dict[str, list[float]]:
    return json.loads((resources.files("auction_watch") / "data" / "zip3.json").read_text())


def point(zip_code: str | None) -> tuple[float, float] | None:
    digits = re.sub(r"\D", "", str(zip_code or ""))[:5]
    if len(digits) < 4:
        return None
    p = _table().get(digits.zfill(5)[:3])  # "2108" lost its leading zero somewhere
    return (p[0], p[1]) if p else None


def miles(a: str | tuple[float, float] | None, b: str | None) -> float | None:
    """Miles from a (a ZIP, or an exact (lat, lon)) to ZIP b."""
    pa = a if isinstance(a, tuple) else point(a)
    pb = point(b)
    if not pa or not pb:
        return None
    lat1, lon1, lat2, lon2 = map(math.radians, (*pa, *pb))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 3958.8 * 2 * math.asin(math.sqrt(h))
