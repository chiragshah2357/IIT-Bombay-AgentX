"""Effective-price math. Plain code on purpose: the model never does arithmetic.

Stacking rule (stated as a caveat in results): at most one bank offer plus the
single best non-bank offer apply together; offers in the same group don't stack.
"""
from __future__ import annotations

import math
import re
from typing import Optional

from .state import EffectivePrice, Listing, Offer

BANKS = ["HDFC", "ICICI", "SBI", "Axis", "Kotak", "IDFC", "HSBC", "IndusInd", "Yes Bank", "RBL", "AU", "BOB",
         "Bank of Baroda", "Federal", "OneCard", "Citi", "Amex", "American Express", "Standard Chartered", "DBS"]
_AMT = r"(?:₹|rs\.?|inr)\s*([\d,]+(?:\.\d+)?)"


def _num(s: str) -> float:
    return float(s.replace(",", ""))


def parse_offer(text: str) -> Offer:
    """Offer text as written on the page -> numbers the pricing math can use. Unknown shapes stay 'other'."""
    t = text.lower()
    bank = next((b for b in BANKS if re.search(rf"\b{re.escape(b.lower())}\b", t)), None)
    pct = re.search(r"(\d+(?:\.\d+)?)\s*%", t)
    cap = re.search(r"up\s*to\s*" + _AMT, t)
    flat = re.search(_AMT + r"\s*(?:instant\s*)?(?:off|discount|cashback)", t)
    min_cart = re.search(r"(?:min(?:imum)?\.?|above|over|orders?\s+of)\s*(?:order|purchase|cart|spend)?\s*"
                         r"(?:value|amount)?\s*(?:of)?\s*" + _AMT, t)
    qty = re.search(r"buy\s*(\d+)", t)
    offer = Offer(
        kind="other", text=text,
        percent_off=float(pct.group(1)) if pct else None,
        flat_off=_num(flat.group(1)) if flat and not pct else None,
        max_discount=_num(cap.group(1)) if cap else None,
        min_cart_value=_num(min_cart.group(1)) if min_cart else None,
        min_qty=int(qty.group(1)) if qty and int(qty.group(1)) > 1 else None,
        bank=bank,
    )
    if bank:
        offer.kind = "bank"
    elif offer.min_qty:
        offer.kind = "bundle"
    elif "coupon" in t:
        offer.kind = "coupon"
    elif offer.percent_off or offer.flat_off:
        offer.kind = "sale"
    return offer


def _discount(offer: Offer, base: float) -> float:
    if offer.percent_off:
        d = base * offer.percent_off / 100
    elif offer.flat_off:
        d = offer.flat_off
    else:
        return 0.0
    if offer.max_discount is not None:
        d = min(d, offer.max_discount)
    return d


def _qualifies(offer: Offer, qty: int, base: float) -> bool:
    if offer.min_qty and qty < offer.min_qty:
        return False
    if offer.min_cart_value and base < offer.min_cart_value:
        return False
    return True


def _has_card(offer: Offer, user_banks: Optional[list[str]]) -> Optional[bool]:
    """True/False if we know the shopper's cards, None if we don't."""
    if not offer.bank:
        return True
    if user_banks is None:
        return None
    wanted = offer.bank.lower()
    return any(b.lower() in wanted or wanted in b.lower() for b in user_banks)


def _price_at(listing: Listing, offers: list[Offer], user_banks, qty: int):
    base = listing.price * qty + (listing.delivery_fee or 0.0)
    best_bank: tuple[float, Optional[Offer]] = (0.0, None)
    best_other: tuple[float, Optional[Offer]] = (0.0, None)
    possible: list[str] = []
    for o in offers:
        if not _qualifies(o, qty, base):
            continue
        card = _has_card(o, user_banks)
        d = _discount(o, base)
        if o.kind == "bank" or o.bank:
            if card is None:
                possible.append(o.text)
            elif card and d > best_bank[0]:
                best_bank = (d, o)
        elif d > best_other[0]:
            best_other = (d, o)
    applied = [o for _, o in (best_other, best_bank) if o is not None]
    total = max(0.0, base - best_bank[0] - best_other[0])
    return total, [o.text for o in applied], possible


def effective_price(listing: Listing, user_banks: Optional[list[str]], qty: int = 1) -> EffectivePrice:
    offers = listing.offers
    total, applied, possible = _price_at(listing, offers, user_banks, qty)
    eff = EffectivePrice(
        unit_price=round(total / qty, 2),
        total=round(total, 2),
        qty=qty,
        applied=applied,
        possible=possible,
    )
    if listing.delivery_fee is None:
        eff.caveats.append("delivery fee not shown")
    if len(applied) > 1:
        eff.caveats.append("assumes one bank offer stacks with one store offer")

    # Offers locked behind quantity / cart value: show what unlocking them is worth.
    best_hint = None
    for o in offers:
        if _qualifies(o, qty, listing.price * qty + (listing.delivery_fee or 0.0)):
            continue
        if _has_card(o, user_banks) is False:
            continue
        need = max(o.min_qty or 1, math.ceil((o.min_cart_value or 0) / listing.price) if listing.price else 1, qty)
        t, _, _ = _price_at(listing, offers, user_banks, need)
        unit = round(t / need, 2)
        if unit < eff.unit_price and (best_hint is None or unit < best_hint[1]):
            best_hint = (need, unit, o)
    if best_hint:
        need, unit, o = best_hint
        eff.unlock_qty = need
        eff.unlock_unit_price = unit
        eff.unlock_hint = f"Buy {need}: ₹{unit:,.0f} each effective ({o.text})"
    return eff
