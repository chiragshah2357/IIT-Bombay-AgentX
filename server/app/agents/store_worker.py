"""Store worker agent: one per store, run in parallel.

Registry stores: open ONE search-results page and read the top results straight from the result cards
(no product pages are opened, which keeps a run fast). Stores found by web search usually give a product
URL, so that single product page is read instead. Every price must pass the evidence guard.
"""
from __future__ import annotations

import os
import re

from ..bridge import BridgeError
from ..guard import price_in_text
from ..llm import LLMError
from ..pricing import parse_offer
from ..state import Listing, Payment, ProductSpec, StoreResult, StoreTarget
from ..stores import store_for_url
from . import extractor

PER_STORE = int(os.getenv("AGENTX_PER_STORE", "4"))
GENERIC_HINT = "Unknown store layout: find product title, '₹' price, MRP, rating, seller, delivery and offers."


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def _page_text(page: dict) -> str:
    return (page.get("text") or "") + " " + str(page.get("jsonld") or "") + " " + str(page.get("meta") or "")


def _price_problem(price: float | None, quote: str, page: dict) -> str | None:
    """Return a reason to reject, or None if the price passes the evidence guard."""
    if price is None:
        return "no price shown"
    if not price_in_text(price, _page_text(page)):
        return f"price ₹{price:,.0f} not found on the page"
    if quote and not price_in_text(price, quote):
        return "evidence quote doesn't contain the price"
    return None


def to_listing(item: extractor.PageListing, listing_id: str, store: str, url: str, screenshot) -> Listing:
    """Flat model output -> Listing: 0 / '' mean 'not shown'; offer text parsed into numbers by code."""
    delivery = item.delivery or None
    return Listing(
        id=listing_id, store=store, url=url, screenshot=screenshot, title=item.title, price=item.price,
        mrp=item.mrp or None, rating=item.rating or None, review_count=item.review_count or None,
        delivery_text=delivery, delivery_fee=0.0 if delivery and "free" in delivery.lower() else None,
        seller=item.seller or None, is_official=True if item.official_store else None,
        variant=item.variant or None,
        payment=Payment(cod={"yes": True, "no": False}.get(item.cod)),
        offers=[parse_offer(t) for t in item.offers if t.strip()],
        evidence_quote=item.evidence_quote or f"₹{item.price:,.0f} (found in page text)",
    )


async def _from_search_page(ctx, target: StoreTarget, spec: ProductSpec, result: StoreResult) -> None:
    store, agent = target.store, f"Store worker · {target.store}"
    page = await ctx.browse(target.url, f"{store} search")
    if page.get("screenshot"):
        result.screenshots.append(page["screenshot"])
    if page.get("blocked"):
        result.status, result.note = "blocked", f"store showed a bot check / block page ({page['blocked']})"
        await ctx.emit(agent, "blocked", result.note)
        return
    if page.get("needs_location"):
        result.status = "needs_location"
        result.note = (f"{store} wants a delivery location before showing products — use 'Set store locations' "
                       "once and set your pincode there")
        await ctx.emit(agent, "warn", result.note)
        return
    reg = store_for_url(target.url)
    found = await extractor.search_listings(ctx, store, reg.hint if reg else GENERIC_HINT, page, spec, PER_STORE)
    links = page.get("links", [])
    for item in found.listings[:PER_STORE]:
        problem = _price_problem(item.price, item.evidence_quote, page)
        if problem:
            await ctx.emit(agent, "info", f"skipped {item.title[:60]}: {problem}")
            continue
        url = links[item.link_index]["href"] if 0 <= item.link_index < len(links) else page.get("url") or target.url
        listing = to_listing(item, f"{_slug(store)}-{len(result.listings) + 1}", store, url, page.get("screenshot"))
        result.listings.append(listing)
        await ctx.emit(agent, "ok", f"{listing.title[:70]} — ₹{listing.price:,.0f}", {"listing_id": listing.id})
    if not result.listings and found.note:
        result.note = found.note


async def _from_product_page(ctx, target: StoreTarget, spec: ProductSpec, result: StoreResult) -> None:
    store, agent = target.store, f"Store worker · {target.store}"
    page = await ctx.browse(target.url, f"{store} product")
    if page.get("screenshot"):
        result.screenshots.append(page["screenshot"])
    if page.get("blocked"):
        result.status, result.note = "blocked", f"page showed a bot check / block page ({page['blocked']})"
        await ctx.emit(agent, "blocked", result.note)
        return
    ext = await extractor.product_details(ctx, store, page, spec)
    if not ext.is_product_page or not ext.matches_spec:
        result.note = "not a product page" if not ext.is_product_page else f"doesn't match: {ext.mismatch_reason or 'spec'}"
        await ctx.emit(agent, "info", result.note)
        return
    item = ext.listing
    problem = _price_problem(item.price, item.evidence_quote, page)
    if problem:
        result.note = problem
        await ctx.emit(agent, "info", f"skipped {item.title[:60]}: {problem}")
        return
    listing = to_listing(item, f"{_slug(store)}-1", store, page.get("url") or target.url, page.get("screenshot"))
    result.listings.append(listing)
    await ctx.emit(agent, "ok", f"{listing.title[:70]} — ₹{listing.price:,.0f}", {"listing_id": listing.id})


async def run(ctx, target: StoreTarget, spec: ProductSpec, result: StoreResult | None = None) -> StoreResult:
    """`result` may be passed in so a caller that times out still keeps the listings verified so far."""
    agent = f"Store worker · {target.store}"
    result = result or StoreResult(store=target.store, url=target.url, status="ok")
    await ctx.emit(agent, "start", f"reading {'product' if target.kind == 'product' else 'search results'} page")
    try:
        if target.kind == "product":
            await _from_product_page(ctx, target, spec, result)
        else:
            await _from_search_page(ctx, target, spec, result)
    except (BridgeError, LLMError) as e:
        result.status, result.note = "error", str(e)
        await ctx.emit(agent, "error", str(e))
        return result
    if not result.listings and result.status == "ok":
        result.status, result.note = "no_results", result.note or "no verified matching listing"
    await ctx.emit(agent, "done", f"{len(result.listings)} verified listing(s)")
    return result
