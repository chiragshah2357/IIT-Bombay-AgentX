"""Test-suite runner: our own benchmark (design §10).

Each case in testcases/cases.yaml runs through the full pipeline. A simulated shopper (Claude, given the
case's hidden preferences) answers whatever questions the Clarifier asks. Checks are then scored and
written to reports/<suite>/summary.html, with a link to every case's evidence report.

Start it from the side panel ("Run test suite") or, with the server running:
    python -m app.run_tests            # all cases
    python -m app.run_tests coffee-french-press nike-pegasus
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import yaml
from jinja2 import Template
from pydantic import BaseModel, Field

from .context import RunContext
from .evidence import REPORTS_DIR, ROOT
from .llm import structured
from .runner import new_run_id, run_shopping

CASES_FILE = ROOT / "testcases" / "cases.yaml"


class ShopperAnswer(BaseModel):
    question_id: str
    answer: str = Field(description="an offered option's exact text when one fits")


class ShopperAnswers(BaseModel):
    answers: list[ShopperAnswer]


class QuestionJudgement(BaseModel):
    score: int = Field(description="1-5: are these the right questions for buying this product?")
    reason: str


def load_cases(only: list[str] | None = None) -> list[dict]:
    cases = yaml.safe_load(CASES_FILE.read_text(encoding="utf-8"))["cases"]
    return [c for c in cases if not only or c["id"] in only]


def simulated_shopper(case: dict, ctx: RunContext):
    async def answer(_run_id: str, questions: list[dict]) -> dict[str, str]:
        system = ("You are role-playing a shopper answering a shopping assistant's questions. "
                  "Answer from your profile only. When an offered option fits, reply with that option's exact text. "
                  "If your profile doesn't say, pick the most typical option.")
        user = (f"Your profile: {json.dumps(case['shopper'], ensure_ascii=False)}\n\n"
                f"Questions: {json.dumps(questions, ensure_ascii=False)}")
        out = await structured(ctx, "Simulated shopper", system, user, ShopperAnswers)
        given = {a.question_id: a.answer for a in out.answers}
        return {q["id"]: given.get(q["id"], "") for q in questions}
    return answer


async def judge_questions(ctx: RunContext, request: str, qa: list[dict]) -> QuestionJudgement:
    return await structured(
        ctx, "Question judge",
        "You grade a shopping assistant. Score 5 if every question is relevant to this product and would change "
        "the recommendation, and nothing important is missing; 1 if they are generic or irrelevant.",
        f"Request: {request}\nQuestions asked: {json.dumps([q['text'] for q in qa], ensure_ascii=False)}",
        QuestionJudgement)


def score_case(case: dict, res: dict, judgement: QuestionJudgement | None) -> list[dict]:
    exp = case.get("expect", {})
    stores = res["stores"]
    ok_stores = [s for s in stores if s["status"] == "ok"]
    rows = res["rows"]
    budget = (res["state"].get("spec") or {}).get("budget_max")
    checks = [
        ("≥3 stores checked", len(stores) >= 3, f"{len(stores)} checked"),
        ("≥2 stores returned verified listings", len(ok_stores) >= 2, f"{len(ok_stores)} ok"),
        ("≤5 questions asked", len(res["questions"]) <= 5, f"{len(res['questions'])} asked"),
        ("questions relevant (judge ≥4/5)", bool(judgement and judgement.score >= 4),
         f"{judgement.score}/5 — {judgement.reason}" if judgement else "not judged"),
        ("produced a ranking", bool(rows), f"{len(rows)} ranked"),
        ("top pick within budget", (not budget) or bool(rows and (rows[0]["effective"] or rows[0]["price"]) <= budget),
         f"budget {budget}, top {rows[0]['effective'] if rows else None}"),
        ("payment options reported for top pick", bool(rows) and isinstance(rows[0]["payment"], dict),
         json.dumps(rows[0]["payment"]) if rows else "—"),
    ]
    for store in exp.get("must_check", []):
        checks.append((f"checked {store}", any(s["store"] == store for s in stores), ""))
    return [{"name": n, "passed": bool(p), "detail": d} for n, p, d in checks]


SUMMARY = Template("""<!DOCTYPE html><html><head><meta charset="utf-8"><title>Alpaca test suite</title>
<style>body{font:14px/1.5 system-ui,sans-serif;max-width:1100px;margin:32px auto;padding:0 24px;color:#1b1f24}
table{width:100%;border-collapse:collapse}td,th{border-bottom:1px solid #e3e6ea;padding:6px 8px;text-align:left;vertical-align:top}
.p{color:#1f7a4d}.f{color:#b3261e}.muted{color:#5b6470}</style></head><body>
<h1>Alpaca test suite · {{ passed }}/{{ total }} cases passed</h1>
<p class="muted">{{ when }} · avg {{ avg_s }} s per case · {{ "{:,}".format(tokens) }} tokens total</p>
<table><tr><th>Case</th><th>Checks</th><th>Top pick</th><th>Evidence</th></tr>
{% for c in cases %}<tr><td><b class="{{ 'p' if c.passed else 'f' }}">{{ '✓' if c.passed else '✗' }} {{ c.id }}</b><br>
<span class="muted">“{{ c.request }}”</span>{% if c.error %}<br><span class="f">{{ c.error }}</span>{% endif %}</td>
<td>{% for k in c.checks %}<div class="{{ 'p' if k.passed else 'f' }}">{{ '✓' if k.passed else '✗' }} {{ k.name }}
<span class="muted">{{ k.detail }}</span></div>{% endfor %}</td>
<td>{% if c.top %}{{ c.top.store }} · ₹{{ "{:,.0f}".format(c.top.effective or c.top.price) }}<br>
<span class="muted">{{ c.top.title }}</span>{% else %}—{% endif %}</td>
<td><a href="../{{ c.run_id }}/report.html">report</a> · {{ c.duration_s }} s</td></tr>{% endfor %}</table></body></html>""")


async def run_suite(sink=None, only: list[str] | None = None) -> dict:
    suite_id = new_run_id("suite")
    out_dir = REPORTS_DIR / suite_id
    out_dir.mkdir(parents=True, exist_ok=True)
    results = []
    for case in load_cases(only):
        run_id = new_run_id(case["id"])
        helper = RunContext(f"{run_id}-helper", case["request"], record=False)  # simulated shopper + judge tokens
        if sink:
            await sink({"type": "event", "run_id": run_id, "agent": "Test suite", "status": "start",
                        "message": f"case {case['id']}: “{case['request']}”", "t": 0})
        res = await run_shopping(case["request"], simulated_shopper(case, helper), sink, run_id=run_id)
        judgement = None
        if res["questions"]:
            try:
                judgement = await judge_questions(helper, case["request"], res["questions"])
            except Exception:
                judgement = None
        checks = score_case(case, res, judgement)
        results.append({"id": case["id"], "request": case["request"], "run_id": run_id, "error": res["error"],
                        "checks": checks, "passed": all(c["passed"] for c in checks) and not res["error"],
                        "top": res["rows"][0] if res["rows"] else None, "duration_s": res["duration_s"],
                        "tokens": sum(res["usage"].values()) + sum(helper.total_tokens().values())})
        if sink:
            await sink({"type": "event", "run_id": run_id, "agent": "Test suite",
                        "status": "ok" if results[-1]["passed"] else "warn",
                        "message": f"case {case['id']}: {sum(c['passed'] for c in checks)}/{len(checks)} checks", "t": 0})
    passed = sum(r["passed"] for r in results)
    html = SUMMARY.render(cases=results, passed=passed, total=len(results), when=time.strftime("%Y-%m-%d %H:%M"),
                          avg_s=round(sum(r["duration_s"] for r in results) / max(len(results), 1), 1),
                          tokens=sum(r["tokens"] for r in results))
    (out_dir / "summary.html").write_text(html, encoding="utf-8")
    (out_dir / "summary.json").write_text(json.dumps(results, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    return {"url": f"/reports/{suite_id}/summary.html", "passed": passed, "total": len(results)}


if __name__ == "__main__":
    import httpx

    only = ",".join(sys.argv[1:]) or None
    r = httpx.post("http://localhost:8000/api/run-tests", params={"only": only} if only else None, timeout=10)
    print(r.json(), "— watch progress in the side panel's Agents tab; summary goes to reports/suite-*/summary.html")
