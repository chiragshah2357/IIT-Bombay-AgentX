"""Preference agent: turns past chats into a short shopper profile the other agents use."""
from __future__ import annotations

import json

from pydantic import BaseModel, Field

from ..llm import structured
from ..state import KV


class LearnedPrefs(BaseModel):
    facts: list[KV] = Field(description="stable preferences, e.g. shoe size: UK 8; prefers: Nike; coffee: ground, "
                                        "medium roast; usual budget for earbuds: under ₹3,000")
    summary: str = Field(description="2-3 sentences describing this shopper's preferences")


SYSTEM = """You are the Preference agent of a shopping assistant. Update what we know about this shopper from
their latest chat: sizes, brands they chose or rejected, budgets, payment preferences (COD, cards), delivery
urgency, product styles. Keep facts that still hold, drop ones the shopper contradicted, never store anything
sensitive (no card numbers, no passwords). At most 12 facts."""


async def run(ctx, previous: dict, chat_messages: list[dict]) -> LearnedPrefs:
    turns = []
    for m in chat_messages[-20:]:
        if m["role"] == "user":
            turns.append("Shopper: " + m.get("text", ""))
        elif m.get("kind") == "result":
            qa = [f"{q.get('text')} -> {q.get('answer')}" for q in m.get("result", {}).get("questions", [])]
            top = (m.get("result", {}).get("rows") or [{}])[0]
            turns.append(f"Search “{m.get('request', '')}”; answers: {qa}; top pick: {top.get('title')} "
                         f"({top.get('store')}, ₹{top.get('price')})")
    user = (f"What we knew before: {json.dumps({'facts': previous.get('facts', []), 'summary': previous.get('summary', '')}, ensure_ascii=False)}\n\n"
            "Latest chat:\n" + "\n".join(turns))
    return await structured(ctx, "Preferences", SYSTEM, user, LearnedPrefs)
