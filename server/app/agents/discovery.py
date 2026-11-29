"""Store discovery agent: registry stores for the category + web search for brand sites and others."""
from __future__ import annotations

import os
import re

from pydantic import BaseModel, Field

from ..llm import FAST_EFFORT, LLMError, structured, web_search_text
from ..state import ProductSpec, StoreTarget
from ..stores import STORES, store_for_url, stores_for

MAX_EXTRA = int(os.getenv("AGENTX_MAX_EXTRA_STORES", "2"))
WEB_SEARCH = os.getenv("AGENTX_WEB_SEARCH", "0") == "1"

SEARCH_SYSTEM = """You are the Store Discovery agent in a shopping assistant for India.
Use web search to find where the product can be bought online in India, OTHER than these stores
which we already check: {known}.
Prefer, in order: the brand's official Indian online store, then other reputable Indian online stores.
For each, give the store name and the most specific product or search page URL you found.
Only list URLs that appeared in your search results. Skip marketplaces outside India, review sites,
price-comparison sites, blogs and news."""

PICK_SYSTEM = """From the research notes, list at most {n} online stores in India that sell the product,
excluding: {known}. Use only URLs that appear verbatim in the notes. Mark an official brand store as such."""


class FoundStore(BaseModel):
    store: str
    url: str
    official: bool = False


class FoundStores(BaseModel):
    stores: list[FoundStore] = Field(default_factory=list)


WEB_SEARCH_TARGET = "Web search"


def run(spec: ProductSpec) -> list[StoreTarget]:
    """Registry stores for the category, plus one 'discover' target: a worker that web-searches for brand
    sites and other stores and then visits them, running alongside the registry store workers."""
    targets = [StoreTarget(store=s.name, url=s.search_url(spec.search_query, spec.budget_min, spec.budget_max))
               for s in stores_for(spec.category)]
    if WEB_SEARCH:  # off by default: it took ~20 s and its finds arrived after the time budget
        targets.append(StoreTarget(store=WEB_SEARCH_TARGET, url="", kind="discover", source="web_search"))
    return targets


async def web_targets(ctx, spec: ProductSpec) -> list[StoreTarget]:
    known = ", ".join(s.name for s in STORES)
    try:
        notes = await web_search_text(
            ctx, "Store discovery", SEARCH_SYSTEM.format(known=known),
            f"Product: {spec.name}\nBrand: {spec.brand or 'unknown'}\nSearch phrase: {spec.search_query}",
            max_uses=1,
        )
        found = await structured(ctx, "Store discovery", PICK_SYSTEM.format(n=MAX_EXTRA, known=known),
                                 f"Research notes:\n{notes}", FoundStores, effort=FAST_EFFORT)
    except LLMError as e:
        await ctx.emit("Store discovery", "warn", f"web search skipped: {e}")
        return []
    urls_in_notes = set(re.findall(r"https?://[^\s)\]>\"']+", notes))
    targets: list[StoreTarget] = []
    for f in found.stores[:MAX_EXTRA]:
        url = f.url.rstrip(".,")
        if store_for_url(url) or not any(url.startswith(u.rstrip(".,")) or u.startswith(url) for u in urls_in_notes):
            continue  # already a registry store, or a URL the model didn't actually find
        targets.append(StoreTarget(store=f.store, url=url, kind="product" if "/search" not in url else "search",
                                   source="web_search"))
    return targets
