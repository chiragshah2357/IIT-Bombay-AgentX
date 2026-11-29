import asyncio

from app import evidence, graph
from app.context import RunContext
from app.state import Listing, ProductSpec, StoreTarget

SPEC = ProductSpec(category="general", name="coffee", search_query="coffee")


async def test_slow_store_is_cut_at_the_budget_but_keeps_verified_listings(monkeypatch, tmp_path):
    monkeypatch.setattr(evidence, "REPORTS_DIR", tmp_path)

    async def slow_run(ctx, target, spec, result):
        result.listings.append(Listing(id="amazon-1", store="Amazon", title="Coffee", url="u", price=450,
                                       evidence_quote="₹450"))
        await asyncio.sleep(5)  # stuck on a slow page
        return result

    monkeypatch.setattr(graph.store_worker, "run", slow_run)
    ctx = RunContext("t-budget", "coffee")
    res = await graph._timed(ctx, StoreTarget(store="Amazon", url="u"), SPEC, timeout=0.1)
    assert res.status == "ok" and len(res.listings) == 1
    assert "time budget" in res.note


async def test_slow_store_with_nothing_is_marked_timeout(monkeypatch, tmp_path):
    monkeypatch.setattr(evidence, "REPORTS_DIR", tmp_path)

    async def stuck(ctx, target, spec, result):
        await asyncio.sleep(5)
        return result

    monkeypatch.setattr(graph.store_worker, "run", stuck)
    ctx = RunContext("t-budget2", "coffee")
    res = await graph._timed(ctx, StoreTarget(store="Ajio", url="u"), SPEC, timeout=0.1)
    assert res.status == "timeout" and res.listings == []
