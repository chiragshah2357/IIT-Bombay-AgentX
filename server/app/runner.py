"""Runs one shopping request through the graph, pausing for the shopper's answers."""
from __future__ import annotations

import time
import uuid
from typing import Awaitable, Callable, Optional

from langgraph.types import Command

from .context import EventSink, RunContext, drop_ctx
from .graph import GRAPH

AnswerFn = Callable[[str, list[dict]], Awaitable[dict[str, str]]]


def new_run_id(prefix: str = "run") -> str:
    return f"{prefix}-{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:4]}"


def result_rows(state: dict) -> list[dict]:
    """Ranking joined with listing + effective price + trust, ready for the side panel."""
    listings = {l["id"]: l for l in state.get("listings", [])}
    rows = []
    for r in state.get("ranking", []):
        l = listings.get(r["listing_id"])
        if not l:
            continue
        e = state.get("effective", {}).get(l["id"], {})
        t = state.get("trust", {}).get(l["id"], {})
        rows.append({
            "rank": r["rank"], "store": l["store"], "title": l["title"], "url": l["url"],
            "variant": l.get("variant"), "price": l["price"], "mrp": l.get("mrp"),
            "effective": e.get("unit_price"), "unlock_hint": e.get("unlock_hint"), "possible": e.get("possible", []),
            "applied": e.get("applied", []), "payment": l.get("payment", {}), "delivery": l.get("delivery_text"),
            "rating": l.get("rating"), "review_count": l.get("review_count"), "official": l.get("is_official"),
            "adjusted_rating": t.get("adjusted_rating"), "reasons": r["reasons"], "caveats": r.get("caveats", []),
        })
    return rows


async def run_shopping(request: str, answer_fn: AnswerFn, sink: Optional[EventSink] = None,
                       run_id: Optional[str] = None, context: str = "", banks: Optional[list[str]] = None) -> dict:
    run_id = run_id or new_run_id()
    ctx = RunContext(run_id, request, sink)
    config = {"configurable": {"thread_id": run_id}, "recursion_limit": 60}
    inp: object = {"run_id": run_id, "request": request, "context": context, "banks": banks}
    error = None
    await ctx.emit("Orchestrator", "start", f"new request: “{request}”")
    try:
        while True:
            pending = None
            async for chunk in GRAPH.astream(inp, config, stream_mode="updates"):
                if "__interrupt__" in chunk:
                    pending = chunk["__interrupt__"][0].value
            if not pending:
                break
            questions = pending["questions"]
            await ctx.emit("Orchestrator", "waiting", f"asking {len(questions)} question(s)")
            answers = await answer_fn(run_id, questions)
            ctx.answered_at = ctx.answered_at or time.time()
            for q in questions:
                ctx.qa.append({"id": q["id"], "text": q["text"], "options": q.get("options", []),
                               "answer": answers.get(q["id"], "")})
            inp = Command(resume=answers)
    except Exception as e:  # keep the evidence even when a run fails
        error = f"{type(e).__name__}: {e}"
        await ctx.emit("Orchestrator", "error", error)
    state = (await GRAPH.aget_state(config)).values
    search_s = round(time.time() - ctx.answered_at, 1) if ctx.answered_at else None
    ctx.timing["results_after_answers_s"] = search_s
    report = ctx.recorder.write(state, ctx)
    await ctx.emit("Orchestrator", "done",
                   f"results {search_s:.0f}s after your answers" if search_s is not None
                   else f"finished in {time.time() - ctx.started:.0f}s", ctx.timing)
    result = {
        "run_id": run_id, "error": error, "state": state, "rows": result_rows(state),
        "summary": state.get("summary", ""), "report_path": str(report),
        "report_url": f"/reports/{run_id}/report.html", "usage": ctx.total_tokens(),
        "stores": [{"store": r["store"], "status": r["status"], "count": len(r["listings"]), "note": r["note"]}
                   for r in state.get("store_results", [])],
        "questions": ctx.qa, "duration_s": round(time.time() - ctx.started, 1), "search_s": search_s,
        "timing": ctx.timing,
    }
    drop_ctx(run_id)
    return result
