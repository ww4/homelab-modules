"""Keep / Maybe / Skip from an editable TOML file. No AI here.

Two layers, both in rules.toml:

1. Lists: junk sellers, junk brands, junk title openings and keywords are
   Skip; serious brands are what "good equipment" looks like.
2. Value: what kind of thing the lot is (a machine, an implement, or
   something else), how new it is, its current bid, and how far away it is.
   The buyer is a used-equipment dealer: he picks up anywhere in the country
   when it's high value, but small or tired things are only worth it nearby.

Every verdict carries a one-line reason so a wrong call can be traced to the
rule that made it. Phase 2 hook: `Verdict.source` says who decided; an AI
scorer for the Maybe pile writes its own source.
"""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel, Field

from .models import Lot


class _Keep(BaseModel):
    brands: list[str] = Field(default_factory=list)
    keywords: list[str] = Field(default_factory=list)


class _Skip(BaseModel):
    brands: list[str] = Field(default_factory=list)
    sellers: list[str] = Field(default_factory=list)
    # Title openings that mark import junk ("New 72in skid steer grapple").
    # Checked after the keep brands, so "New Holland" and "New Idea" are safe.
    title_prefixes: list[str] = Field(default_factory=list)
    keywords: list[str] = Field(default_factory=list)
    # Junk even when a serious brand is named: "SDEE 22 Mini Excavator
    # (Kubota Diesel Engine)" is an import with a Kubota engine in it.
    always: list[str] = Field(default_factory=list)


class _Value(BaseModel):
    # Within this many miles of [home] is "near". Lots with no usable
    # location count as near, so a missing ZIP never hides anything.
    near_miles: float = 300
    # A current bid at or above this is worth a look from anywhere.
    high_bid: float = 10000
    # A machine this new is worth a look from anywhere.
    recent_year: int = 2010
    # Near: a good-brand implement is Keep once recent or bid to this.
    implement_bid: float = 2500
    # Near, but not a machine or implement, with a bid under this: Skip.
    small_bid: float = 500
    machines: list[str] = Field(default_factory=list)
    # Words that make a lot an attachment FOR a machine ("excavator bucket",
    # "skid steer forks"): it is judged as an implement, not as the machine.
    attachments: list[str] = Field(default_factory=list)
    implements: list[str] = Field(default_factory=list)
    # Consumables and parts: Skip unless the bid says otherwise.
    low_value: list[str] = Field(default_factory=list)


class Rules(BaseModel):
    keep: _Keep = Field(default_factory=_Keep)
    skip: _Skip = Field(default_factory=_Skip)
    value: _Value = Field(default_factory=_Value)

    @classmethod
    def load(cls, path: Path) -> "Rules":
        with path.open("rb") as f:
            return cls.model_validate(tomllib.load(f))

    def all_brands(self) -> list[str]:
        return self.keep.brands + self.skip.brands


@dataclass(frozen=True)
class Verdict:
    label: str    # "keep" | "maybe" | "skip"
    reason: str
    source: str = "rules"


def _find(words: list[str], text: str) -> str | None:
    for w in words:
        if w and re.search(rf"(?<![\w]){re.escape(w)}(?![\w])", text, re.I):
            return w
    return None


def _money(n: float | None) -> str:
    return f"${n:,.0f}" if n else "no bids"


def classify(lot: Lot, rules: Rules) -> Verdict:
    title = lot.title or ""
    body = f"{title}\n{lot.description or ''}"
    seller = lot.seller or ""
    v = rules.value
    bid = lot.current_bid or 0
    dist = lot.distance_miles
    far = dist is not None and dist > v.near_miles
    where = f"{dist:,.0f} mi" if dist is not None else "distance unknown"

    # 1. Junk, whatever the price or place.
    if hit := _find(rules.skip.sellers, seller):
        return Verdict("skip", f"junk seller: {hit}")
    # Junk brands count only in the title: a description often says
    # "fits AGT" or "compare to Landhonor" about a real machine.
    if hit := _find(rules.skip.brands, title):
        return Verdict("skip", f"junk brand: {hit}")
    if hit := _find(rules.skip.always, title):
        return Verdict("skip", f"junk: {hit}")
    brand = _find(rules.keep.brands, title)
    if not brand:
        for p in rules.skip.title_prefixes:
            if p and title.lower().startswith(p.lower()):
                return Verdict("skip", f"junk title: starts with {p.strip()!r}")
        if hit := _find(rules.skip.keywords, body):
            return Verdict("skip", f"junk keyword: {hit}")

    # 2. What is it, and is it valuable?
    kind = ("implement" if _find(v.attachments, title)
            else "machine" if _find(v.machines, title)
            else "implement" if _find(v.implements, title) or _find(rules.keep.keywords, title)
            else "other")
    low = _find(v.low_value, title)
    recent = lot.year is not None and lot.year >= v.recent_year
    high = bid >= v.high_bid or (kind == "machine" and recent)
    why_high = (f"bid {_money(bid)}" if bid >= v.high_bid else f"{lot.year} {kind}")

    if low and not high:
        return Verdict("skip", f"low value: {low} ({_money(bid)})")

    # 3. Far away: only high value is worth a trip.
    if far:
        if high:
            return Verdict("keep", f"high value ({why_high}), {where}")
        if kind == "machine" and brand:
            return Verdict("maybe", f"{brand} machine but {where}; check the price")
        return Verdict("skip", f"{where} and not high value ({kind}, {_money(bid)})")

    # 4. Near: any real equipment is worth a look.
    if high:
        return Verdict("keep", f"high value ({why_high}), {where}")
    if kind == "machine":
        return Verdict("keep" if brand else "maybe", f"{'brand: ' + brand + ', ' if brand else ''}machine, {where}")
    if kind == "implement":
        # Implements run cheap: a 5 ft rotary cutter at $30 is a tired one.
        # Keep only the serious ones: a good brand that is recent or already
        # bid up. Everything else stays one click away in Maybe.
        if brand and (recent or bid >= v.implement_bid):
            return Verdict("keep", f"{brand} implement, {lot.year or _money(bid)}, {where}")
        return Verdict("maybe", f"implement{', ' + brand if brand else ''}, {_money(bid)}, {where}")
    if brand:
        return Verdict("maybe", f"brand: {brand}, but not a machine or implement (parts?)")
    if bid >= v.small_bid:
        return Verdict("maybe", f"{_money(bid)} bid, {where}")
    if hit := _find(rules.keep.brands, body):
        return Verdict("maybe", f"brand in description only: {hit}")
    return Verdict("skip", f"small item ({_money(bid)}), not a machine or implement")
