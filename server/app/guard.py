"""Anti-hallucination guard: a price only counts if it is literally on the page."""
from __future__ import annotations

import re
from typing import Optional

_NUM = re.compile(r"(?<![\d.,])\d[\d,]*(?:\.\d+)?(?!\d)")
_PRICE = re.compile(r"(?:₹|rs\.?|inr)?\s*(\d[\d,]*(?:\.\d+)?)", re.IGNORECASE)


def _to_float(token: str) -> Optional[float]:
    token = token.rstrip(",").replace(",", "")
    try:
        return float(token)
    except ValueError:
        return None


def parse_price(text: str) -> Optional[float]:
    m = _PRICE.search(text or "")
    return _to_float(m.group(1)) if m else None


def numbers_in(text: str) -> list[float]:
    out = []
    for tok in _NUM.findall(text or ""):
        v = _to_float(tok)
        if v is not None:
            out.append(v)
    return out


def price_in_text(price: float, text: str) -> bool:
    return any(abs(v - price) < 0.5 for v in numbers_in(text))
