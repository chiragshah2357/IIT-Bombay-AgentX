"""Data shapes shared by every agent (design §7) and the LangGraph state."""
from __future__ import annotations

import operator
from typing import Annotated, Any, Literal, Optional, TypedDict

from pydantic import BaseModel, Field


class KV(BaseModel):
    """Key/value pair. (Structured outputs need fixed object keys, so no free-form dicts in model schemas.)"""
    key: str
    value: str


# ---------- clarifying questions ----------
class Question(BaseModel):
    id: str = Field(description="short snake_case id, e.g. budget, pincode, urgency, shoe_size")
    text: str
    options: list[str] = Field(description="2-6 tap-to-answer options; empty only for free-text answers such as a pincode")
    allow_free_text: bool = True


class ClarifyResult(BaseModel):
    category: Literal["fashion", "beauty", "grocery", "electronics", "home", "sports", "general"]
    product_summary: str = Field(description="one line: what the shopper seems to want")
    known: list[KV] = Field(default_factory=list, description="attributes already stated in the request")
    questions: list[Question] = Field(description="3-4 questions, most decision-relevant first")


# ---------- the product being shopped for ----------
class ProductSpec(BaseModel):
    category: str
    name: str = Field(description="canonical product description, e.g. 'Nike Pegasus 41 men's running shoe, UK 9'")
    brand: Optional[str] = None
    attributes: list[KV] = Field(default_factory=list)
    budget_min: Optional[float] = Field(default=None, description="INR, lower end of a budget range")
    budget_max: Optional[float] = Field(default=None, description="INR")
    pincode: Optional[str] = None
    urgency: Optional[str] = Field(default=None, description="'1-2 days' or 'can wait for a deal'")
    search_query: str = Field(description="what to type into a store search box")
    match_rules: list[str] = Field(default_factory=list, description="what a listing must satisfy to count as a match")


class StoreTarget(BaseModel):
    store: str
    url: str
    kind: Literal["search", "product", "discover"] = "search"
    source: Literal["registry", "web_search"] = "registry"


# ---------- listings, offers, payment ----------
class Payment(BaseModel):
    """True / False / None (= not shown on the page, reported as 'unknown')."""
    cod: Optional[bool] = None
    card: Optional[bool] = None
    upi: Optional[bool] = None
    emi: Optional[bool] = None


class Offer(BaseModel):
    kind: Literal["bank", "coupon", "bundle", "sale", "other"]
    text: str = Field(description="offer as written on the page")
    percent_off: Optional[float] = None
    flat_off: Optional[float] = None
    max_discount: Optional[float] = None
    min_cart_value: Optional[float] = None
    min_qty: Optional[int] = None
    bank: Optional[str] = Field(default=None, description="bank name if the offer needs a specific card")


class Listing(BaseModel):
    id: str = ""
    store: str
    title: str
    url: str
    price: float
    mrp: Optional[float] = None
    delivery_fee: Optional[float] = None
    delivery_text: Optional[str] = None
    rating: Optional[float] = None
    review_count: Optional[int] = None
    seller: Optional[str] = None
    is_official: Optional[bool] = None
    variant: Optional[str] = None
    in_stock: Optional[bool] = None
    payment: Payment = Field(default_factory=Payment)
    offers: list[Offer] = Field(default_factory=list)
    return_policy: Optional[str] = None
    evidence_quote: str = Field(description="exact page text the price was read from")
    screenshot: Optional[str] = None


class EffectivePrice(BaseModel):
    unit_price: float
    total: float
    qty: int = 1
    applied: list[str] = Field(default_factory=list)
    possible: list[str] = Field(default_factory=list, description="bank offers that apply only if the shopper has that card")
    unlock_hint: Optional[str] = None
    unlock_qty: Optional[int] = None
    unlock_unit_price: Optional[float] = None
    caveats: list[str] = Field(default_factory=list)


class StoreResult(BaseModel):
    store: str
    url: str
    status: Literal["ok", "blocked", "no_results", "error", "timeout", "needs_location"]
    note: str = ""
    listings: list[Listing] = Field(default_factory=list)
    screenshots: list[str] = Field(default_factory=list)


class RankedItem(BaseModel):
    rank: int
    listing_id: str
    reasons: list[str]
    caveats: list[str] = Field(default_factory=list)


# ---------- LangGraph state ----------
class ShopState(TypedDict, total=False):
    run_id: str
    request: str
    context: str
    banks: Optional[list[str]]
    clarify: dict[str, Any]
    answers: dict[str, str]
    spec: dict[str, Any]
    targets: list[dict[str, Any]]
    store_results: Annotated[list[dict[str, Any]], operator.add]
    listings: list[dict[str, Any]]
    effective: dict[str, dict[str, Any]]
    trust: dict[str, dict[str, Any]]
    ranking: list[dict[str, Any]]
    summary: str
