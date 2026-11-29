"""Extractor: reads one store page (text + links + structured data) into candidates or a listing."""
from __future__ import annotations

import json
import os
from urllib.parse import urlparse
from typing import Literal

from pydantic import BaseModel, Field

from ..llm import FAST_EFFORT, FAST_THINKING, page_block, structured
from ..state import ProductSpec

MAX_TEXT = int(os.getenv("AGENTX_MAX_PAGE_CHARS", "25000"))
MAX_LINKS = 150


def useful_links(page: dict, limit: int = MAX_LINKS) -> list[tuple[int, dict]]:
    """Product links on a results page have long, descriptive text; nav/footer links don't.
    Keeps original indices so a candidate's link_index still points into page['links']."""
    links = list(enumerate(page.get("links", [])))
    host = urlparse(page.get("url") or "").netloc.split(":")[0].removeprefix("www.")
    def same_site(l): return host and host in urlparse(l.get("href", "")).netloc
    good = [(i, l) for i, l in links if len(l.get("text", "")) >= 15 and same_site(l)]
    if len(good) < 30:  # unusual layout: fall back to everything
        good = links
    return good[:limit]


def _page_payload(page: dict, with_links: bool) -> str:
    parts = [f"URL: {page.get('url')}\nTitle: {page.get('title')}"]
    if page.get("jsonld"):
        parts.append("Structured data (JSON-LD):\n" + json.dumps(page["jsonld"], ensure_ascii=False)[:8000])
    if page.get("meta"):
        parts.append("Meta tags:\n" + json.dumps(page["meta"], ensure_ascii=False)[:2000])
    if with_links:
        parts.append("Links (index · text · url):\n" + "\n".join(
            f"[{i}] {l.get('text', '')[:120]} · {l.get('href')}" for i, l in useful_links(page)))
    parts.append("Visible text:\n" + (page.get("text") or "")[:MAX_TEXT])
    return "\n\n".join(parts)


# ---------- what Claude returns: deliberately FLAT ----------
# Structured outputs compile the schema into a grammar; nested optional objects made it "too complex"
# (a 400 / very slow first call). So every field is required and plain, with "" / 0 meaning "not shown".
# Offer text is parsed into numbers by code (pricing.parse_offer), not by the model.
class PageListing(BaseModel):
    link_index: int = Field(description="index of this result's product link in the Links list; -1 on a product page")
    title: str
    price: float = Field(description="current price in INR for one unit")
    mrp: float = Field(description="MRP / struck-through price, 0 if not shown")
    rating: float = Field(description="star rating, 0 if not shown")
    review_count: int = Field(description="number of ratings/reviews, 0 if not shown")
    delivery: str = Field(description="delivery text exactly as shown, '' if not shown")
    seller: str = Field(description="seller name if shown, else ''")
    official_store: bool = Field(description="true only if sold by the brand itself / its official store")
    variant: str = Field(description="size / pack / colour shown, else ''")
    cod: Literal["yes", "no", "unknown"] = Field(description="cash on delivery, only if the page says so")
    offers: list[str] = Field(description="each offer exactly as written (bank offers, coupons, buy-2 deals)")
    evidence_quote: str = Field(description="exact short page text containing the price")


class SearchListings(BaseModel):
    listings: list[PageListing] = Field(description="best matches first")
    note: str = Field(description="why nothing matched, else ''")


class ProductPage(BaseModel):
    is_product_page: bool
    matches_spec: bool
    mismatch_reason: str = Field(description="'' if it matches")
    listing: PageListing


RULES = """Extract only what the page shows; never invent a value (use 0 / '' / 'unknown').
- price: the current price for ONE unit (not MRP, not EMI per month, not a price after a bank offer).
- evidence_quote: copy the exact short snippet of page text containing that price.
- offers: copy each offer line as written; don't compute anything."""

SEARCH_SYSTEM = """You are a Store Worker agent reading a search-results page from {store}.
Store hint: {hint}
Return the top {n} results that best satisfy the product spec and its match rules, best first, reading
everything from the result cards. Prefer organic results over sponsored ones when equally good. Skip
accessories, refurbished items, different products, and anything clearly over the budget.
link_index = the index of that result's product link in the Links list.
""" + RULES

PRODUCT_SYSTEM = """You are a Store Worker agent reading a product page from {store}. Set link_index to -1.
""" + RULES


async def search_listings(ctx, store: str, hint: str, page: dict, spec: ProductSpec, n: int) -> SearchListings:
    user = f"Product spec: {spec.model_dump_json()}\n\n" + page_block(store, _page_payload(page, with_links=True))
    return await structured(ctx, f"Store worker · {store}", SEARCH_SYSTEM.format(store=store, hint=hint, n=n),
                            user, SearchListings, effort=FAST_EFFORT, thinking=FAST_THINKING)


async def product_details(ctx, store: str, page: dict, spec: ProductSpec) -> ProductPage:
    user = f"Product spec: {spec.model_dump_json()}\n\n" + page_block(store, _page_payload(page, with_links=False))
    return await structured(ctx, f"Store worker · {store}", PRODUCT_SYSTEM.format(store=store), user,
                            ProductPage, effort=FAST_EFFORT, thinking=FAST_THINKING)
