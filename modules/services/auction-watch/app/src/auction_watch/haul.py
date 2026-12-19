"""Rough operating weight of excavators and dozers from the model number.

The dealer doesn't want machines that are hard to haul (a big excavator
needs a lowboy and permits, which is why they go cheap). Model numbers
encode size closely enough for a yes/no, brand by brand. Unknown is None,
never a guess: the rules leave an unknown size alone.
"""

from __future__ import annotations

import re

# (brand pattern, model regex, tonnes from the match)
_EXCAVATOR = [
    # Cat 3xx: the last two digits are the class in tonnes (305 → 5, 336 → 36).
    (r"\b(cat|caterpillar)\b", r"\b3(\d\d)[A-Z]?\b", lambda m: float(m.group(1))),
    # Cat M3xx wheeled: same (M313 → 13).
    (r"\b(cat|caterpillar)\b", r"\bM3(\d\d)[A-Z]?\b", lambda m: float(m.group(1))),
    # Deere: 3 digits → first two are tonnes (245 → 24, 350 → 35);
    # compact 2 digits + letter are tenths (35G → 3.5, 60P → 6).
    (r"\b(john deere|deere|jd)\b", r"\b(\d{3})\s?[A-Z]{0,2}\b", lambda m: float(m.group(1)[:2])),
    (r"\b(john deere|deere|jd)\b", r"\b(\d{2})\s?[A-Z]\b", lambda m: float(m.group(1)) / 10),
    # Komatsu PC, Hyundai HX/R, Hitachi ZX/EX, Volvo EC, Case CX, Kobelco SK,
    # Doosan DX: three digits are tens of kg x100 (PC490 → 49, HX140 → 14).
    (r".", r"\b(?:PC|HX|R|ZX|EX|EC|CX|SK|DX|ECR)\s?-?(\d{3})", lambda m: float(m.group(1)) / 10),
    (r".", r"\b(?:PC|HX|R|ZX|EX|EC|CX|SK|DX|ECR)\s?-?(\d{2})\b", lambda m: float(m.group(1)) / 10),
    # Link-Belt 130X/210X/350X: first two digits (350X → 35).
    (r"\blink[- ]?belt\b", r"\b(\d{3})\s?X", lambda m: float(m.group(1)[:2])),
    # Volvo wheeled EW: tens (EW170 → 17).
    (r".", r"\bEW\s?-?(\d{3})", lambda m: float(m.group(1)) / 10),
    # Kubota KX/U, Bobcat E, Takeuchi TB, Yanmar ViO: compact by definition.
    (r".", r"\b(?:KX|U|E|TB|ViO|VIO)\s?-?(\d{2,3})", lambda m: min(float(m.group(1)) / 10, 9.9)),
]

_DOZER = [
    # Cat D3–D11: D8 and up is lowboy-and-permit territory.
    (r"\b(cat|caterpillar)\b", r"\bD(\d{1,2})[A-Z]?\b", lambda m: {3: 8, 4: 9, 5: 12, 6: 20, 7: 25, 8: 38, 9: 49, 10: 66, 11: 104}.get(int(m.group(1)))),
    # Komatsu D31–D475.
    (r"\bkomatsu\b", r"\bD(\d{2,3})", lambda m: float(m.group(1)) / 2.5),
    # Deere 450–1050.
    (r"\b(john deere|deere|jd)\b", r"\b(\d{3,4})[A-Z]\b", lambda m: float(m.group(1)) / 40),
]


def _first(rules, title: str) -> float | None:
    for brand, model, size in rules:
        if re.search(brand, title, re.I):
            m = re.search(model, title, re.I)
            if m:
                return size(m)
    return None


def tonnes(equip_type: str | None, title: str) -> float | None:
    if equip_type == "Excavators":
        return _first(_EXCAVATOR, title)
    if equip_type == "Dozers":
        t = _first(_DOZER, title)
        return float(t) if t is not None else None
    return None
