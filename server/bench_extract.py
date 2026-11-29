"""Times the search-page extraction call on a realistic-size fake results page (uses your API key).

    python bench_extract.py
"""
import asyncio
import random
import sys
import time

import app.main  # noqa: F401  (loads .env)
from app import llm
from app.agents import extractor
from app.context import RunContext
from app.state import ProductSpec

sys.stdout.reconfigure(encoding="utf-8")
random.seed(1)
BRANDS = ["boAt", "Noise", "OnePlus", "realme", "JBL", "Sony", "Boult", "pTron", "Mivi", "Samsung"]


def fake_page():
    cards, links = [], []
    for i in range(40):
        b = random.choice(BRANDS)
        price = random.randint(899, 4999)
        title = f"{b} Airdopes {100 + i} TWS Earbuds with ANC, 50H Playtime, ENx Mic, IPX5 Sweat Resistant"
        cards.append(f"Sponsored\n{title}\n{random.uniform(3.6, 4.6):.1f} out of 5 stars ({random.randint(50, 90000):,})\n"
                     f"₹{price:,}\nM.R.P: ₹{price * 3:,} ({random.randint(40, 80)}% off)\nFREE delivery Tue, 2 Dec\n"
                     f"Save extra with No Cost EMI\nAdd to cart")
        links.append({"text": title, "href": f"https://www.amazon.in/dp/B0{i:08d}"})
    for i in range(200):
        links.append({"text": f"Nav link {i}", "href": f"https://www.amazon.in/nav/{i}"})
    text = "Results\n" + "\n\n".join(cards) + "\n\n" + "Footer text about Amazon. " * 600
    return {"url": "https://www.amazon.in/s?k=earbuds", "title": "Amazon.in : earbuds", "text": text, "links": links,
            "jsonld": None, "meta": {}}


async def main():
    ctx = RunContext("bench", "bench", record=False)
    spec = ProductSpec(category="electronics", name="ANC wireless earbuds for running under ₹3,000",
                       budget_max=3000, search_query="ANC wireless earbuds sweatproof running",
                       match_rules=["true wireless earbuds", "active noise cancellation", "sweat resistant"])
    page = fake_page()
    print(f"model={llm.MODEL} fast_effort={llm.FAST_EFFORT} thinking={llm.FAST_THINKING}")
    for _ in range(2):
        t = time.time()
        out = await extractor.search_listings(ctx, "Amazon", "", page, spec, 3)
        print(f"search extraction: {time.time() - t:.1f}s, {len(out.listings)} listings, usage={ctx.usage}")
        ctx.usage.clear()


asyncio.run(main())
