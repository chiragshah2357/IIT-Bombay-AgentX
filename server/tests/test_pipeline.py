"""End-to-end run of the whole graph with a fake browser and a fake Claude (no network, no tokens).

Exercises: questions interrupt + resume, parallel store workers, a blocked store, the evidence guard
dropping a hallucinated price, the bank-card follow-up question, effective prices and the HTML report.
"""
import base64

import pytest

import app.evidence as evidence
from app import context
from app.agents import clarifier, discovery, extractor, planner, ranker
from app.agents.discovery import FoundStore, FoundStores
from app.agents.extractor import PageListing, ProductPage, SearchListings
from app.agents.ranker import RankingOut
from app.runner import run_shopping
from app.state import KV, ClarifyResult, Offer, Payment, ProductSpec, Question, RankedItem

PNG = "data:image/png;base64," + base64.b64encode(b"\x89PNG fake").decode()

SPEC = ProductSpec(category="fashion", name="Nike Pegasus 41 men's running shoe, UK 9", brand="Nike",
                   budget_max=6000, pincode="400076", urgency="1–2 days", search_query="nike pegasus 41",
                   match_rules=["Nike Pegasus 41", "UK 9 available"])


def page(url, text, links=(), blocked=None):
    return {"url": url, "title": url, "text": text, "links": [{"text": t, "href": h} for t, h in links],
            "jsonld": None, "meta": {}, "blocked": blocked, "screenshot": PNG}


PAGES = {
    "amazon.in/s": page("https://www.amazon.in/s?k=nike", "Nike Pegasus 41 ₹5,000",
                        [("Nike Pegasus 41", "https://www.amazon.in/dp/PEG41")]),
    "amazon.in/dp": page("https://www.amazon.in/dp/PEG41", "Nike Pegasus 41\nPrice ₹5,000.00\nCash on Delivery available"),
    "flipkart.com/search": page("https://www.flipkart.com/search?q=nike", "Pegasus ₹5,200 · 10% off with HDFC cards",
                                [("Pegasus 41", "https://www.flipkart.com/p/peg41"),
                                 ("Pegasus 41 again", "https://www.flipkart.com/p/peg41-b")]),
    "flipkart.com/p/peg41-b": page("https://www.flipkart.com/p/peg41-b", "Pegasus 41 ₹5,300"),
    "flipkart.com/p/peg41": page("https://www.flipkart.com/p/peg41", "Pegasus 41 ₹5,200 · 10% off with HDFC cards"),
    "myntra.com": page("https://www.myntra.com/x", "Access denied", blocked="access denied"),
    "nike.com": page("https://www.nike.com/in/t/pegasus-41", "Pegasus 41 MRP : ₹ 6,000 Buy 2, min ₹7,500, 20% off"),
}


async def fake_request(cmd, timeout=60, url="", **_):
    for key, p in PAGES.items():
        if key in url:
            return dict(p)
    return page(url, "No results found")


def card(i, title, price, quote, offers=(), cod="unknown", official=False):
    return PageListing(link_index=i, title=title, price=price, mrp=0, rating=0, review_count=0, delivery="",
                       seller="", official_store=official, variant="", cod=cod, offers=list(offers),
                       evidence_quote=quote)


async def fake_structured(ctx, agent, system, user, schema, max_tokens=16000, effort=None, thinking=None, images=None):
    ctx.add_usage(agent, None)
    if schema is ClarifyResult:
        return ClarifyResult(category="fashion", product_summary="Nike running shoes", known=[KV(key="brand", value="Nike")],
                             questions=[Question(id="size", text="Your UK size?", options=["8", "9", "10"]),
                                        Question(id="budget", text="Budget?", options=["Under ₹6,000", "Above"])])
    if schema is ProductSpec:
        return SPEC
    if schema is FoundStores:
        return FoundStores(stores=[FoundStore(store="Nike", url="https://www.nike.com/in/t/pegasus-41", official=True),
                                   FoundStore(store="Fake", url="https://invented.example/shoe")])
    if schema is SearchListings:
        if "flipkart" in user:
            return SearchListings(note="", listings=[
                card(0, "Pegasus 41", 5200, "Pegasus ₹5,200", offers=["10% off with HDFC cards"]),
                card(1, "Pegasus 41 b", 4100, "₹4,100"),  # hallucinated price: not on the page -> dropped
            ])
        if "amazon" in user:
            return SearchListings(note="", listings=[card(0, "Nike Pegasus 41", 5000, "Nike Pegasus 41 ₹5,000", cod="yes")])
        return SearchListings(listings=[], note="nothing relevant")
    if schema is ProductPage:
        if "nike.com" in user:
            return ProductPage(is_product_page=True, matches_spec=True, mismatch_reason="",
                               listing=card(-1, "Nike Pegasus 41", 6000, "MRP : ₹ 6,000", official=True,
                                            offers=["Buy 2, min ₹7,500, 20% off"]))
        return ProductPage(is_product_page=False, matches_spec=False, mismatch_reason="not a product",
                           listing=card(-1, "", 0, ""))
    if schema is RankingOut:
        return RankingOut(ranking=[RankedItem(rank=1, listing_id="flipkart-1", reasons=["cheapest with your HDFC card"]),
                                   RankedItem(rank=2, listing_id="amazon-1", reasons=["COD available"]),
                                   RankedItem(rank=3, listing_id="ghost-9", reasons=["invented id"])],
                          summary="Flipkart with HDFC is cheapest.")
    raise AssertionError(f"unexpected schema {schema}")


async def fake_web_search(ctx, agent, system, user, max_uses=3, effort=None):
    return "Official store: https://www.nike.com/in/t/pegasus-41"


@pytest.fixture
def offline(monkeypatch, tmp_path):
    monkeypatch.setattr(evidence, "REPORTS_DIR", tmp_path)
    monkeypatch.setattr(context.local_browser, "request", fake_request)
    for mod in (clarifier, planner, discovery, extractor, ranker):
        monkeypatch.setattr(mod, "structured", fake_structured)
    monkeypatch.setattr(discovery, "web_search_text", fake_web_search)
    monkeypatch.setattr(discovery, "WEB_SEARCH", True)
    return tmp_path


async def test_full_run_offline(offline):
    asked = []

    async def answers(run_id, questions):
        asked.append([q["id"] for q in questions])
        return {"size": "9", "budget": "Under ₹6,000"}

    events = []

    async def sink(e):
        events.append(e)

    res = await run_shopping("nike running shoes", answers, sink, run_id="t1")

    assert res["error"] is None
    assert asked == [["size", "budget"]]  # one question round only
    stores = {s["store"]: s for s in res["stores"]}
    assert stores["Myntra"]["status"] == "blocked"
    assert "Fake" not in stores  # URL the web search never returned is not visited
    assert stores["Nike"]["status"] == "ok"
    assert stores["Flipkart"]["count"] == 1  # the hallucinated ₹4,100 listing was dropped

    eff = res["state"]["effective"]
    assert eff["flipkart-1"]["unit_price"] == 5200  # card offer shown, not assumed
    assert eff["flipkart-1"]["possible"] == ["10% off with HDFC cards"]
    assert res["search_s"] is not None and res["search_s"] < 30  # offline run: well inside the budget
    assert eff["nike-1"]["unlock_unit_price"] == 4800  # buy-2 offer explained

    assert [r["store"] for r in res["rows"]] == ["Flipkart", "Amazon"]  # invented ranker id dropped
    assert res["rows"][1]["payment"]["cod"] is True

    report = offline / "t1" / "report.html"
    assert report.exists() and "Pegasus" in report.read_text(encoding="utf-8")
    assert (offline / "t1" / "trace.json").exists()
    assert any((offline / "t1" / "screens").iterdir())
    assert any(e["agent"] == "Store worker · Myntra" and e["status"] == "blocked" for e in events)
