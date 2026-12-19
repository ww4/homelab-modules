"""Pull year, make, model and hours out of a free-text title."""

from __future__ import annotations

import re

_YEAR = re.compile(r"\b(19[4-9]\d|20[0-4]\d)\b")
_HOURS = re.compile(r"\b(\d{1,3}(?:,\d{3})+|\d{1,6})\s*(?:hrs?|hours|hr)\b", re.I)
_HOURS_LABEL = re.compile(r"\bhours?\s*[:\-]?\s*(\d{1,3}(?:,\d{3})+|\d{1,6})\b", re.I)


_SHORT_YEAR = re.compile(r"(?:^|\s)['’](\d{2})\b")  # "'10 JD 1770NT"


def year(text: str) -> int | None:
    m = _YEAR.search(text)
    if m:
        return int(m.group(1))
    m = _SHORT_YEAR.search(text)
    if m:
        yy = int(m.group(1))
        return 2000 + yy if yy <= 40 else 1900 + yy
    return None


def hours(text: str) -> int | None:
    m = _HOURS.search(text) or _HOURS_LABEL.search(text)
    if not m:
        return None
    return int(m.group(1).replace(",", ""))


def make_model(title: str, brands: list[str]) -> tuple[str | None, str | None]:
    """The first known brand in the title, and the word or two after it."""
    best: tuple[int, str] | None = None
    for b in sorted(brands, key=len, reverse=True):
        m = re.search(rf"(?<![\w]){re.escape(b)}(?![\w])", title, re.I)
        if m and (best is None or m.start() < best[0]):
            best = (m.start(), b)
    if best is None:
        return None, None
    start, brand = best
    rest = title[start + len(brand):].strip(" -,:")
    words = [w for w in rest.split() if not _YEAR.fullmatch(w)]
    model = " ".join(words[:2]) or None
    return brand, model
