"""Router agent: reads the conversation and decides what the new message needs.

search  - a new product to shop for          -> full agent pipeline
refine  - change the last search             -> pipeline again, no questions
answer  - a question about results shown     -> reply from those results only
chat    - greeting / help / off-topic        -> short reply, steer back to shopping
"""
from __future__ import annotations

import json
from typing import Literal

from pydantic import BaseModel, Field

from ..llm import structured


class RouteDecision(BaseModel):
    action: Literal["search", "refine", "answer", "chat"]
    search_request: str = Field(description="for search/refine: one standalone shopping request that carries every "
                                            "constraint from the conversation; '' otherwise")
    reply: str = Field(description="for answer/chat: the reply to show; '' otherwise")
    title: str = Field(description="3-5 word title for this chat, e.g. 'Coffee for French press'")


SYSTEM = """You are the Router agent of a shopping assistant for Indian online stores.
Decide what the shopper's newest message needs:
- "search": they want to shop for a product not searched yet in this chat.
- "refine": they change the last search (cheaper, only COD, other size/colour/brand, faster delivery, more options).
  Write search_request as the previous request plus the change, as one standalone sentence.
- "answer": they ask about results already shown (which has COD, compare two, is #2 official...). Answer ONLY from
  the results in the conversation; if the data doesn't say, say so plainly and offer to refine the search.
- "chat": greetings, thanks, how the assistant works, or off-topic. Reply in one or two sentences and steer
  back to shopping.
If a photo was attached, the description of the product in it is given; treat "find this" as search.
Replies are short, plain and friendly. Prices in ₹. Never invent prices, stock or delivery dates."""


def _transcript(messages: list[dict], limit: int = 14) -> str:
    lines = []
    for m in messages[-limit:]:
        if m["role"] == "user":
            lines.append("Shopper: " + m.get("text", "") + (" [attached a photo]" if m.get("image") else ""))
        elif m.get("kind") == "result":
            res = m.get("result", {})
            rows = [{k: r.get(k) for k in ("rank", "store", "title", "price", "effective", "delivery", "payment",
                                            "rating", "official")} for r in res.get("rows", [])[:5]]
            lines.append(f"Assistant showed results for “{m.get('request', '')}”: {json.dumps(rows, ensure_ascii=False)}")
        elif m.get("text"):
            lines.append("Assistant: " + m["text"])
    return "\n".join(lines) or "(new chat)"


async def run(ctx, messages: list[dict], new_text: str, photo: str | None, profile_note: str) -> RouteDecision:
    user = (f"What we know about the shopper:\n{profile_note or '(nothing yet)'}\n\n"
            f"Conversation so far:\n{_transcript(messages)}\n\n"
            f"Newest message: {new_text or '(no text)'}" + (f"\nAttached photo shows: {photo}" if photo else ""))
    return await structured(ctx, "Router", SYSTEM, user, RouteDecision)
