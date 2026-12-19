"""Keep / Maybe / Skip from an editable TOML list. No AI here.

Phase 2 hook: `classify` returns "maybe" for anything the lists don't
decide, and `Verdict.source` says who decided. A scorer that looks at the
Maybe pile can overwrite those rows later without touching this file.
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
    # Title openings that mark import junk ("New 72in skid steer grapple").
    # Checked after the keep brands, so "New Holland" and "New Idea" are safe.
    title_prefixes: list[str] = Field(default_factory=list)
    sellers: list[str] = Field(default_factory=list)
    keywords: list[str] = Field(default_factory=list)


class Rules(BaseModel):
    keep: _Keep = Field(default_factory=_Keep)
    skip: _Skip = Field(default_factory=_Skip)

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


def classify(lot: Lot, rules: Rules) -> Verdict:
    title = lot.title or ""
    body = f"{title}\n{lot.description or ''}"
    seller = lot.seller or ""

    if hit := _find(rules.skip.sellers, seller):
        return Verdict("skip", f"junk seller: {hit}")
    # Junk brands count only in the title: a description often says
    # "fits AGT" or "compare to Landhonor" about a real machine.
    if hit := _find(rules.skip.brands, title):
        return Verdict("skip", f"junk brand: {hit}")
    if hit := _find(rules.keep.brands, title):
        return Verdict("keep", f"brand: {hit}")
    if hit := _find(rules.keep.keywords, title):
        return Verdict("keep", f"keyword: {hit}")
    for p in rules.skip.title_prefixes:
        if p and title.lower().startswith(p.lower()):
            return Verdict("skip", f"junk title: starts with {p.strip()!r}")
    if hit := _find(rules.skip.keywords, body):
        return Verdict("skip", f"junk keyword: {hit}")
    if hit := _find(rules.keep.brands, body):
        return Verdict("maybe", f"brand in description only: {hit}")
    return Verdict("maybe", "no rule matched")
