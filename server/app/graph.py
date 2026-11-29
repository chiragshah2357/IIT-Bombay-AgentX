"""LangGraph orchestration (design §6).

clarify → ask_user ⏸ → plan → discover → store_worker ×N (parallel, hard time budget) → collect
→ deals → trust → rank → END

Speed target: results within ~35 s of the shopper's answers. One question round only; card offers are
shown as "with card" instead of asking a second question; the ranker checks the match rules itself.
"""
from __future__ import annotations

import asyncio
import os
import time

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Send, interrupt

from . import trust as trust_rules
from .agents import clarifier, discovery, planner, ranker, store_worker
from .context import get_ctx
from .pricing import effective_price
from .state import Listing, ProductSpec, ShopState, StoreResult, StoreTarget

SEARCH_BUDGET_S = float(os.getenv("AGENTX_SEARCH_BUDGET_S", "30"))  # store phase, all workers


async def clarify(state: ShopState):
    ctx = get_ctx(state["run_id"])
    await ctx.emit("Clarifier", "start", "working out what's missing from the request")
    res = await clarifier.run(ctx, state["request"], state.get("context", ""))
    await ctx.emit("Clarifier", "done", f"{res.product_summary} — {len(res.questions)} question(s)",
                   {"known": res.known, "category": res.category})
    return {"clarify": res.model_dump(mode="json")}


def ask_user(state: ShopState):
    questions = state["clarify"].get("questions", [])
    if not questions:
        return {"answers": {}}
    answers = interrupt({"kind": "questions", "questions": questions})
    return {"answers": answers}


async def plan(state: ShopState):
    ctx = get_ctx(state["run_id"])
    await ctx.emit("Query planner", "start", "turning answers into a product spec")
    spec = await planner.run(ctx, state["request"], state["clarify"], state.get("answers", {}),
                             state.get("context", ""))
    ctx.mark("planned")
    await ctx.emit("Query planner", "done", f"searching for “{spec.search_query}”", spec.model_dump(mode="json"))
    return {"spec": spec.model_dump(mode="json")}


async def discover(state: ShopState):
    ctx = get_ctx(state["run_id"])
    ctx.search_deadline = time.time() + SEARCH_BUDGET_S
    targets = discovery.run(ProductSpec(**state["spec"]))
    names = [t.store for t in targets if t.kind != "discover"]
    extra = " + web search for brand sites" if any(t.kind == "discover" for t in targets) else ""
    await ctx.emit("Store discovery", "done", f"{len(names)} stores: " + ", ".join(names) + extra,
                   [t.model_dump() for t in targets])
    return {"targets": [t.model_dump() for t in targets]}


def fan_out(state: ShopState):
    return [Send("store_worker", {"run_id": state["run_id"], "target": t, "spec": state["spec"]})
            for t in state["targets"]]


def _remaining(ctx) -> float:
    return max(0.5, getattr(ctx, "search_deadline", time.time() + SEARCH_BUDGET_S) - time.time())


async def _timed(ctx, target: StoreTarget, spec: ProductSpec, timeout: float) -> StoreResult:
    """Run one store worker; at the deadline keep whatever it already verified."""
    result = StoreResult(store=target.store, url=target.url, status="ok")
    try:
        return await asyncio.wait_for(store_worker.run(ctx, target, spec, result), timeout)
    except asyncio.TimeoutError:
        result.note = f"stopped at the {SEARCH_BUDGET_S:.0f} s time budget"
        if not result.listings:
            result.status = "timeout"
        await ctx.emit(f"Store worker · {target.store}", "warn", result.note)
        return result


async def store_worker_node(payload: dict):
    ctx = get_ctx(payload["run_id"])
    target, spec = StoreTarget(**payload["target"]), ProductSpec(**payload["spec"])
    if target.kind == "discover":  # web-search worker: find extra stores, then visit them
        await ctx.emit("Store discovery", "start", "web-searching for brand sites and other stores")
        try:
            found = await asyncio.wait_for(discovery.web_targets(ctx, spec), _remaining(ctx))
        except asyncio.TimeoutError:
            await ctx.emit("Store discovery", "warn", "web search hit the time budget; skipped")
            return {"store_results": []}
        await ctx.emit("Store discovery", "done",
                       f"found {len(found)} more: " + (", ".join(t.store for t in found) or "none"))
        results = [await _timed(ctx, t, spec, _remaining(ctx)) for t in found]
        return {"store_results": [r.model_dump(mode="json") for r in results]}
    res = await _timed(ctx, target, spec, _remaining(ctx))
    return {"store_results": [res.model_dump(mode="json")]}


async def collect(state: ShopState):
    ctx = get_ctx(state["run_id"])
    ctx.mark("stores_done")
    listings, seen = [], set()
    for l in (l for r in state.get("store_results", []) for l in r["listings"]):
        key = (l["store"], l["title"].strip().lower(), l["price"])
        if key not in seen:  # stores sometimes list the same item twice
            seen.add(key)
            listings.append(l)
    ok = sum(r["status"] == "ok" for r in state.get("store_results", []))
    await ctx.emit("Orchestrator", "info", f"{len(listings)} verified listings from {ok} store(s)")
    return {"listings": listings}


async def deals(state: ShopState):
    ctx = get_ctx(state["run_id"])
    eff = {}
    for l in state.get("listings", []):
        # saved cards (Settings) apply their bank offers; otherwise they're listed as "with card"
        e = effective_price(Listing(**l), state.get("banks") or None)
        eff[l["id"]] = e.model_dump(mode="json")
        if e.applied or e.unlock_hint:
            await ctx.emit("Deals", "info", f"{l['store']}: ₹{l['price']:,.0f} → ₹{e.unit_price:,.0f}"
                           + (f" · {e.unlock_hint}" if e.unlock_hint else ""))
    await ctx.emit("Deals", "done", f"effective prices for {len(eff)} listing(s)")
    return {"effective": eff}


async def trust(state: ShopState):
    ctx = get_ctx(state["run_id"])
    out = {l["id"]: trust_rules.assess(Listing(**l)) for l in state.get("listings", [])}
    await ctx.emit("Trust", "done", f"checked sellers and ratings for {len(out)} listing(s)")
    return {"trust": out}


async def rank(state: ShopState):
    ctx = get_ctx(state["run_id"])
    if not state.get("listings"):
        await ctx.emit("Ranker", "done", "no verified listings to rank")
        return {"ranking": [], "summary": "No store returned a verified matching listing. See the store table for why."}
    await ctx.emit("Ranker", "start", "ranking with budget, delivery, trust and payment")
    out = await ranker.run(ctx, ProductSpec(**state["spec"]), state.get("answers", {}), state["listings"],
                           state.get("effective", {}), state.get("trust", {}), state.get("context", ""))
    ctx.mark("ranked")
    await ctx.emit("Ranker", "done", out.summary)
    return {"ranking": [r.model_dump() for r in out.ranking], "summary": out.summary}


def build_graph():
    g = StateGraph(ShopState)
    g.add_node("clarify", clarify)
    g.add_node("ask_user", ask_user)
    g.add_node("plan", plan)
    g.add_node("discover", discover)
    g.add_node("store_worker", store_worker_node)
    g.add_node("collect", collect)
    g.add_node("deals", deals)
    g.add_node("trust", trust)
    g.add_node("rank", rank)
    g.add_edge(START, "clarify")
    g.add_edge("clarify", "ask_user")
    g.add_edge("ask_user", "plan")
    g.add_edge("plan", "discover")
    g.add_conditional_edges("discover", fan_out, ["store_worker"])
    g.add_edge("store_worker", "collect")
    g.add_edge("collect", "deals")
    g.add_edge("deals", "trust")
    g.add_edge("trust", "rank")
    g.add_edge("rank", END)
    return g.compile(checkpointer=InMemorySaver())


GRAPH = build_graph()
