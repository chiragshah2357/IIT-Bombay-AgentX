# AgentX Shopper Implementation Plan

> **For agentic workers:** implemented natively in one session (user said "build it"). Steps use checkbox syntax.

**Goal:** Chrome extension + local Python multi-agent server that turns a vague shopping request into a ranked, evidence-backed cross-store comparison.

**Architecture:** MV3 extension browses in an unfocused "agent window" and returns page text/links/screenshots over `ws/browser`; side panel talks to the server over `ws/ui`. FastAPI server runs a LangGraph graph of Claude agents (`claude-opus-5-5`, effort `high`, structured outputs, server-side fallbacks). Numbers (effective price, adjusted rating) are computed by plain code, never by the model.

**Tech Stack:** Python 3.13, FastAPI, uvicorn, LangGraph 1.x, anthropic SDK 2.x, Pydantic 2, Jinja2, PyYAML, pytest; plain-JS Chrome extension (no build).

**Spec:** `docs/design.md`

## Global Constraints

- Model `claude-opus-5-5`, effort `high`, overridable via `AGENTX_MODEL` / `AGENTX_EFFORT`.
- Every listing must carry an `evidence_quote`, and its price must appear in the page text, or it is dropped.
- Never checkout, pay, or bypass CAPTCHAs; blocked pages → store status `blocked`.
- Page text is passed to the model as delimited data, never as instructions.
- 3–4 clarifying questions max (budget, pincode, urgency + product-specific), skip known attributes.
- Server on `localhost:8000`; reports served at `/reports/<run_id>/report.html`.

## Review Focus

1. Offer with both min quantity and min cart value (Nike buy-2 / ₹7,500) → per-unit effective price at the unlocking quantity. Test: `test_bundle_offer_unlock_hint`.
2. Bank offer when the user's cards are unknown → not applied, listed as possible. Test: `test_bank_offer_unknown_cards_not_applied`.
3. Model returns a price not on the page → listing dropped. Test: `test_price_not_in_page_is_rejected`.
4. Extension disconnects mid-run → pending browse commands fail fast, store marked `error`, run continues. Test: `test_disconnect_fails_pending`.
5. Price formats `₹5,000`, `Rs. 5000`, `5,000.00`, `₹ 4,799` → parsed the same. Test: `test_price_formats_match`.

---

### Task 1: Server core (models, registry, pure logic)
**Files:** `server/app/state.py`, `server/app/stores.py`, `server/app/pricing.py`, `server/app/trust.py`, `server/app/guard.py`, `server/tests/test_pricing.py`, `test_trust.py`, `test_guard.py`, `test_stores.py`
**Produces:** Pydantic models from design §7; `stores_for(category: str) -> list[Store]`, `Store.search_url(query) -> str`; `effective_price(listing, user_banks: list[str] | None, qty=1) -> EffectivePrice` (offers come from `listing.offers`); `adjusted_rating(rating, count) -> float | None`; `parse_price(text) -> float | None`, `price_in_text(price, text) -> bool`.
- [ ] Write failing tests (Review Focus 1, 2, 3, 5 + registry URL encoding + category selection)
- [ ] Implement; `pytest -q` passes

### Task 2: Bridge, LLM wrapper, evidence recorder
**Files:** `server/app/bridge.py`, `server/app/llm.py`, `server/app/evidence.py`, `server/app/templates/report.html`, `server/tests/test_bridge.py`
**Produces:** `Bridge.request(cmd: str, timeout: float, **args) -> dict` (raises `BridgeError`); `structured(ctx, agent, system, user, schema) -> T`; `web_search_text(ctx, agent, system, user) -> str`; `Recorder.event/screenshot/write_report`.
- [ ] Failing tests: resolve-by-id, timeout, disconnect (Review Focus 4)
- [ ] Implement; tests pass

### Task 3: Agents + graph + server
**Files:** `server/app/agents/*.py`, `server/app/graph.py`, `server/app/runner.py`, `server/app/main.py`
**Produces:** `build_graph()`; `run_shopping(ctx, request, answer_fn) -> dict`; FastAPI app with `/ws/ui`, `/ws/browser`, `/api/run-tests`, `/reports`.
- [ ] Implement; `python -c "import app.main"` imports cleanly; graph compiles

### Task 4: Chrome extension
**Files:** `extension/manifest.json`, `background.js`, `content/extract.js`, `sidepanel/index.html|js|css`, `icons/*`
- [ ] Implement; `node --check` passes on every JS file; manifest is valid JSON

### Task 5: Test cases, runner, README
**Files:** `testcases/cases.yaml`, `server/app/run_tests.py`, `README.md`
- [ ] 12 cases; runner writes `reports/summary.html`; README covers setup, demo, submission checklist
