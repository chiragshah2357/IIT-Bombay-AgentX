"""Store registry (design §9). Adding a store = adding one entry here."""
from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import quote_plus

ALL = ("general", "fashion", "beauty", "grocery", "electronics", "home", "sports")


@dataclass(frozen=True)
class Store:
    name: str
    domain: str
    search_template: str  # {q} = url-encoded query, {slug} = dash-joined words
    categories: tuple[str, ...]
    hint: str
    price_filter: str = ""  # appended when a budget is known; {lo}/{hi} in rupees, {lo_paise}/{hi_paise}

    def search_url(self, query: str, min_price: float | None = None, max_price: float | None = None) -> str:
        """The store's own search, with its price filter applied when the store supports one (verified live
        for Amazon and Flipkart). Filtering at the store means the top results are already in budget."""
        slug = re.sub(r"[^a-z0-9]+", "-", query.lower()).strip("-")
        url = self.search_template.format(q=quote_plus(query), slug=slug)
        if self.price_filter and (min_price or max_price):
            url += self.price_filter.format(
                lo=int(min_price) if min_price else "Min", hi=int(max_price) if max_price else "Max",
                lo_paise=int(min_price * 100) if min_price else "", hi_paise=int(max_price * 100) if max_price else "")
        return url


STORES: list[Store] = [
    Store("Amazon", "amazon.in", "https://www.amazon.in/s?k={q}", ALL,
          "Results are cards with title, '₹' price, star rating and rating count; skip 'Sponsored' if better organic matches exist.",
          "&rh=p_36%3A{lo_paise}-{hi_paise}"),
    Store("Flipkart", "flipkart.com", "https://www.flipkart.com/search?q={q}", ALL,
          "Results show title, rating, review count, '₹' price, struck-through MRP and '% off' (MRP and '% off' can run together, e.g. '₹4,99980% off' = MRP ₹4,999, 80% off).",
          "&p%5B%5D=facets.price_range.from%3D{lo}&p%5B%5D=facets.price_range.to%3D{hi}"),
    Store("Myntra", "myntra.com", "https://www.myntra.com/{slug}?rawQuery={q}", ("fashion", "beauty", "sports"),
          "Fashion grid: brand, product name, 'Rs.' price, MRP and discount."),
    Store("Ajio", "ajio.com", "https://www.ajio.com/search/?text={q}", ("fashion", "sports"),
          "Fashion grid: brand, name, '₹' price, MRP, '% off', and 'Offer price' when a coupon applies."),
    Store("Nykaa", "nykaa.com", "https://www.nykaa.com/search/result/?q={q}", ("beauty",),
          "Beauty grid: name with shade/size, '₹' price, MRP, rating and review count."),
    Store("Purplle", "purplle.com", "https://www.purplle.com/search?q={q}", ("beauty",),
          "Beauty grid: name, size, '₹' price, MRP, '% off', rating."),
    Store("Nykaa Fashion", "nykaafashion.com", "https://www.nykaafashion.com/catalogsearch/result/?q={q}", ("fashion",),
          "Fashion grid: brand, name, '₹' price, MRP, discount."),
    Store("Decathlon", "decathlon.in", "https://www.decathlon.in/search?query={q}", ("sports", "fashion"),
          "Sports gear grid: name, '₹' price, rating. Mostly Decathlon's own brands (Kalenji, Kiprun, Quechua...)."),
    Store("BigBasket", "bigbasket.com", "https://www.bigbasket.com/ps/?q={q}", ("grocery",),
          "Grocery cards: brand, name, pack size, '₹' price, MRP; availability depends on delivery location."),
    Store("JioMart", "jiomart.com", "https://www.jiomart.com/search/{q}", ("grocery", "general", "electronics", "home"),
          "Cards: name, pack size, '₹' price, MRP. Needs a delivery location set."),
    Store("Croma", "croma.com", "https://www.croma.com/searchB?q={q}", ("electronics",),
          "Electronics list: name, '₹' price, MRP, rating, offers line. Needs a delivery location set."),
    Store("Reliance Digital", "reliancedigital.in", "https://www.reliancedigital.in/products?q={q}", ("electronics",),
          "Electronics grid: name, '₹' price, MRP, offers."),
    Store("Vijay Sales", "vijaysales.com", "https://www.vijaysales.com/search-listing?q={q}", ("electronics",),
          "Electronics list: name, '₹' price, MRP, offers."),
    Store("Pepperfry", "pepperfry.com", "https://www.pepperfry.com/site_product/search?q={q}", ("home",),
          "Furniture/home grid: name, '₹' price, MRP, discount."),
    Store("Tata CLiQ", "tatacliq.com", "https://www.tatacliq.com/search/?searchCategory=all&text={q}",
          ("electronics", "fashion", "home", "beauty", "general", "sports"),
          "Grid: brand, name, '₹' price, MRP, discount."),
    Store("Snapdeal", "snapdeal.com", "https://www.snapdeal.com/search?keyword={q}",
          ("general", "fashion", "home", "electronics", "sports", "beauty"),
          "Grid: name, '₹' price, MRP, '% off', rating. Many third-party sellers; check the match carefully."),
]


MAX_STORES = 10


def stores_for(category: str) -> list[Store]:
    """Stores that sell this kind of product, most useful first, at most 10 (verified to load with prices)."""
    cat = category if category in ALL else "general"
    return [s for s in STORES if cat in s.categories][:MAX_STORES]


def store_for_url(url: str) -> Store | None:
    return next((s for s in STORES if s.domain in url), None)
