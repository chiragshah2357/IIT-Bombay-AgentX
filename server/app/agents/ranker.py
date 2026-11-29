"""Ranker agent: final ranked list with reasons. It ranks; code supplies every number."""
from __future__ import annotations

import json

from pydantic import BaseModel, Field

from ..llm import structured
from ..state import ProductSpec, RankedItem


class RankingOut(BaseModel):
    ranking: list[RankedItem] = Field(description="every listing that genuinely fits, best first, at most 10")
    summary: str = Field(description="2-3 sentences for the shopper: the pick and the main trade-off")


SYSTEM = """You are the Ranker agent. Rank the candidate listings for this shopper, best first.
Include EVERY listing that genuinely fits (up to 10), including several from the same store when they are
different good options (e.g. two Nike models on Amazon); leave out only ones that don't fit.
First drop listings that clearly don't satisfy the spec's match rules (wrong product, size or pack).
Then weigh, in this order: closest match to the spec → within budget (use effective_price)
→ delivery speed if urgency is '1–2 days' (deals matter more if they can wait) → trust (official seller,
adjusted rating, review count) → payment flexibility (COD available is a plus when unknown preferences).
Reasons must be short and may only cite facts and numbers present in the data. Never invent prices,
delivery dates or offers. Mention when a bundle/bank offer is what makes a listing cheapest.
Use caveats for 'payment unknown', 'delivery not confirmed for your pincode', 'third-party seller'."""


async def run(ctx, spec: ProductSpec, answers: dict, listings: list[dict], effective: dict, trust: dict,
              context: str = "") -> RankingOut:
    rows = []
    for l in listings:
        e, t = effective.get(l["id"], {}), trust.get(l["id"], {})
        rows.append({
            "id": l["id"], "store": l["store"], "title": l["title"], "variant": l.get("variant"),
            "price": l["price"], "mrp": l.get("mrp"),
            "effective_price": e.get("unit_price"), "offers_applied": e.get("applied"),
            "bank_offers_if_card": e.get("possible"), "unlock_hint": e.get("unlock_hint"),
            "delivery": l.get("delivery_text"), "payment": l.get("payment"),
            "rating": l.get("rating"), "review_count": l.get("review_count"),
            "adjusted_rating": t.get("adjusted_rating"), "official_seller": l.get("is_official"),
            "trust_notes": t.get("notes"), "in_stock": l.get("in_stock"),
        })
    user = (f"Spec: {spec.model_dump_json()}\nShopper answers: {json.dumps(answers, ensure_ascii=False)}\n"
            + (f"Shopper context: {context}\n" if context else "") + "\n"
            f"Candidates: {json.dumps(rows, ensure_ascii=False)}")
    out = await structured(ctx, "Ranker", SYSTEM, user, RankingOut)
    valid = {l["id"] for l in listings}
    seen: set[str] = set()
    ranking = []
    for r in out.ranking:
        if r.listing_id in valid and r.listing_id not in seen:
            seen.add(r.listing_id)
            r.rank = len(ranking) + 1
            ranking.append(r)
    out.ranking = ranking[:10]
    return out
