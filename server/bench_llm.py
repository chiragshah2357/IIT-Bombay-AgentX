"""Times real Claude calls with the current settings (uses your API key; costs a few cents).

    python bench_llm.py
"""
import asyncio
import time

import app.main  # noqa: F401  (loads .env)
from app import llm
from app.agents import clarifier, planner
from app.context import RunContext


async def main():
    ctx = RunContext("bench", "bench", record=False)
    print(f"model={llm.MODEL} effort={llm.EFFORT} fast_effort={llm.FAST_EFFORT}")
    t = time.time()
    res = await clarifier.run(ctx, "good quality coffee")
    print(f"clarifier: {time.time() - t:.1f}s, {len(res.questions)} questions")
    answers = {q.id: (q.options[0] if q.options else "400057") for q in res.questions}
    t = time.time()
    spec = await planner.run(ctx, "good quality coffee", res.model_dump(mode="json"), answers)
    print(f"planner:   {time.time() - t:.1f}s -> {spec.search_query!r}")
    t = time.time()
    notes = await llm.web_search_text(ctx, "bench", "Find Indian online stores selling this product. List URLs.",
                                      f"Product: {spec.name}")
    print(f"web search: {time.time() - t:.1f}s, {len(notes)} chars")
    print("tokens:", ctx.total_tokens())


asyncio.run(main())
