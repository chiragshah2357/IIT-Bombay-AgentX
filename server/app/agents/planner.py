"""Query planner agent: request + answers -> one precise product spec and a search query."""
from __future__ import annotations

import json

from ..llm import structured
from ..state import ProductSpec

SYSTEM = """You are the Query Planner agent in a shopping assistant for Indian online stores.
Turn the shopper's request, the clarifier's notes and the shopper's answers into one product spec.

- `name`: the canonical description of what to buy, as specific as the answers allow.
- `brand`: only if the shopper named one or clearly implied one.
- `budget_min` / `budget_max`: the budget range in INR ("₹500–₹1,000" -> 500 / 1000; "Under ₹500" -> null / 500;
  "Above ₹2,000" -> 2000 / null). Both null if no budget was given. These become the stores' own price filters.
- `pincode`: 6 digits if given, else null. `urgency`: copy the urgency answer if given.
- `search_query`: 2-4 words, exactly what a shopper types into Amazon: product type + brand/model if named +
  at most one key spec (e.g. "coffee beans", "french press coffee", "nike pegasus 41", "anc earbuds").
  Never add use-case words (running, gym, office), budget, pincode or adjectives like "best"/"premium".
  Everything else goes in match_rules, which are checked against the results.
- `match_rules`: 2-5 short, checkable rules a listing must satisfy (e.g. "UK size 9 available",
  "ground coffee, not instant", "pack of 1, 250 g or more"). Do not include price rules.
- `category`: keep the clarifier's category unless the answers clearly change it."""


async def run(ctx, request: str, clarify: dict, answers: dict[str, str], context: str = "") -> ProductSpec:
    qa = {q["text"]: answers.get(q["id"], "(not answered)") for q in clarify.get("questions", [])}
    user = (f"Request: {request}\n\nClarifier notes: {json.dumps({k: clarify[k] for k in ('category', 'product_summary', 'known')}, ensure_ascii=False)}\n\n"
            f"Answers: {json.dumps(qa, ensure_ascii=False)}"
            + (f"\n\nShopper context (saved details and learned preferences; answers above win):\n{context}"
               if context else ""))
    return await structured(ctx, "Query planner", SYSTEM, user, ProductSpec)
