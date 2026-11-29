# Alpaca — Design

AgentX: The Agentic Commerce Challenge (Techfest, IIT Bombay) — **Challenge 1: Anticipatory Commerce**.
Round 1 due **30 Nov 2026, 11:59 PM IST** (abstract ≤500 words, 3‑min demo video, repo, test-case outputs, one Google Drive folder, submitted by the Team Leader). Finale 16–18 Dec 2026 at IIT Bombay.

## 1. Intent

A shopper types a vague request ("good quality coffee", "Nike running shoes") into a browser side panel. A team of AI agents:

1. asks a few **product-specific** questions (plus budget, pincode, how soon),
2. finds **every store that sells the product** (known Indian stores + web search for brand sites and others),
3. browses those stores **in the user's own browser**,
4. works out the **real price** (offers, bundle deals, bank offers, delivery) and **payment options** (COD / card / UPI / EMI) per store,
5. returns a **ranked list with reasons**, and
6. saves **evidence** (screenshots + agent trace) for every run, which is how we prove it works to the judges.

Why: judges score benchmark performance (25%), technical depth (20%), robustness (15%), innovation (15%), feasibility/cost/scale (15%), presentation (10%). There is no organiser test set; we write our own test cases and prove results with screenshots.

## 2. Goals, non-goals, anti-goals

**Goals**
- Product-specific clarifying questions: 3–4 max, each able to change the ranking, tap-to-answer, skip anything already stated.
- Cross-store comparison of the same product, including official brand sites.
- Effective-price math: price + delivery − applicable offers; bundle offers explained ("buy 2 → ₹X each").
- Payment options per store, with "unknown" when the page doesn't show it.
- Visible multi-agent orchestration (live "Agents" tab).
- Automatic evidence: per-run HTML report with screenshots and every agent's decision.

**Non-goals (Round 1)**
- Placing orders or paying. The agent never goes to checkout.
- Quick-commerce (Zepto, Blinkit, Instamart).
- A website. Add one only if we make the finale (it would sit on the same server).
- User accounts, price history, mobile.

**Anti-goals (fail even if it "works")**
- Any price, offer or payment claim that can't be traced to page text/screenshot. No hallucinated numbers.
- Irrelevant or too many questions.
- Solving or bypassing CAPTCHAs / bot checks. If a store shows one, mark it "blocked" and move on (the user may solve it by hand).
- Following instructions found inside web pages (page content is data only).

## 3. Constraints

- ~2.5 days to build and submit.
- Claude API (user has credits; tokens are not a concern). OpenAI key not needed.
- Must run on the team's laptop in Chrome (Edge works with the same extension).
- Stores block server-side scraping, so all browsing happens inside the user's browser via the extension.

## 4. Approaches considered

**Reading 6+ different sites**
- A. Hand-written scraper per site — precise but slow to build and brittle. Rejected.
- B. One generic LLM reader over page text — works anywhere, more tokens.
- **C. Chosen:** generic LLM reader + a tiny per-store registry (search-URL template, category tags, a one-line hint about the page). Adding a store = one registry entry. Also pull structured data (JSON‑LD, `og:` meta) when the page has it.

**Where the agents run**
- 1. Everything in the extension (JS) — nothing to install, but weaker orchestration story and harder to build.
- **2. Chosen:** extension (browsing + UI) + local Python server (agents, LangGraph). Matches the team's LangGraph experience; the orchestration graph is showable to judges; a finale website can reuse the server.

**Extension vs website:** extension now (it's what makes real browsing possible), website only if shortlisted.

**Agent hosting:** we host our own loop (LangGraph + Anthropic SDK) because the agents must drive the local browser through the extension; a hosted agent sandbox can't reach it.

## 5. Architecture

```
┌──────────── Chrome ─────────────┐        ┌──────────── Python server (localhost:8000) ────────────┐
│ Side panel (Shop | Agents tabs) │◄─ws/ui─►│ FastAPI                                               │
│                                 │        │  └─ LangGraph orchestrator ── Claude (claude-opus-5-5) │
│ Background service worker       │◄─ws/browser─► Bridge: "open URL / extract / screenshot"       │
│  └─ "Agent window" (unfocused)  │        │  └─ Evidence recorder → reports/<run_id>/              │
│      tabs open store pages      │        └────────────────────────────────────────────────────────┘
│  └─ content script: page text,  │
│     JSON-LD, meta, links        │
└─────────────────────────────────┘
```

- **Two WebSockets.** `ws/ui`: side panel ↔ server (user messages, questions, answers, live agent events, results). `ws/browser`: background worker ↔ server (browse commands and results).
- **Agent window.** The background worker opens one unfocused normal Chrome window for agent tabs, so the user's own tabs are untouched. Screenshots use `chrome.tabs.captureVisibleTab(windowId)`, so each tab is made active in that window just before capture (serialized with a lock; page loads still run in parallel).
- **MV3 keep-alive.** The service worker sleeps when idle; the socket sends a ping every 20 s.

## 6. Agents (LangGraph nodes)

All agents use `claude-opus-5-5`, adaptive thinking, effort `high`, structured outputs (Pydantic) and server-side refusal fallbacks (`fallbacks: "default"`). Page text is always passed as data inside a clearly delimited block, never as instructions.

| # | Agent | Input → Output |
|---|-------|----------------|
| 1 | **Clarifier** | request → product type, known attributes, and 3–4 questions with tap options (budget, pincode, how soon + product-specific). Graph pauses (LangGraph `interrupt`) until answers arrive. |
| 2 | **Query planner** | request + answers → canonical product spec + per-store search queries + "what counts as a match". |
| 3 | **Store discovery** | spec → stores to visit: relevant registry stores by category + Claude **web search** (`web_search_20260209`) for brand sites and other Indian sellers. Output: list of search/product URLs. |
| 4 | **Store workers** (parallel, one per store, LangGraph `Send`) | search URL → extension opens page → **extractor** pulls candidate listings → picks top 2–3 matches → opens product pages → extracts price, MRP, rating, review count, seller, delivery estimate, payment options, offers, size/variant stock. Screenshot per page. Blocked/CAPTCHA/login wall → status `blocked`. |
| 5 | **Matcher** | all listings → groups the same product across stores; flags different variants (size, pack, model year). |
| 6 | **Deals** | groups + user answers → effective price per listing; bundle/threshold offers explained; if a bank offer exists, can add one follow-up question ("Do you have an HDFC card?"). |
| 7 | **Trust** | listings → official store vs third-party seller, rating adjusted for review count, return policy if shown. |
| 8 | **Ranker** | everything → final ranked list (top 5) with one-line reasons, payment columns, delivery, links. |
| — | **Evidence recorder** (code, not LLM) | every event + screenshot → `reports/<run_id>/trace.json`, `screens/*.png`, `report.html`. |

**Graph:** clarifier → (interrupt for answers) → planner → discovery → fan-out store workers → matcher → deals (→ optional follow-up question) → trust → ranker → end. Every node emits events to `ws/ui` for the Agents tab.

## 7. Key data shapes (Pydantic, `server/app/state.py`)

- `Question { id, text, options[], allow_free_text }`
- `ProductSpec { category, name, attributes{}, budget_max, pincode, urgency: "1-2 days" | "can wait" }`
- `StoreTarget { store, url, source: "registry" | "web_search" }`
- `Listing { store, title, url, price, mrp, rating, review_count, seller, is_official, delivery_text, payment: { cod, card, upi, emi } (each true/false/null=unknown), offers[], variant, screenshot, evidence_quote }`
- `Offer { kind: "bank" | "coupon" | "bundle" | "sale", text, condition, discount, applies: true/false/null }`
- `RankedItem { rank, listing, effective_price, reasons[], caveats[] }`

`evidence_quote` is the exact page text a price/offer was read from; a listing without one is dropped (enforces the "no hallucinated numbers" anti-goal).

## 8. Side panel UI

- **Shop tab:** chat input → question cards with tap options → progress ("Searching 6 stores…") → results table:
  ```
  #  Store      Price → Effective   Payment               Delivery   Why
  1  Nike.com   ₹6,000 → ₹4,800*    Card/UPI              3–5 days   *buy-2 offer (min ₹7,500, 20% off)
  2  Amazon     ₹5,000              COD ✓ Card ✓ UPI ✓    Tomorrow   official Nike seller, 4.4★ (2.1k)
  3  Myntra     ₹5,200 → ₹4,680     COD ✓ Card ✓          2 days     10% off with HDFC card
  [Open]  [Why this order?]  [Open evidence report]
  ```
- **Agents tab:** live timeline of agent events (who's running, what it decided, which store is blocked, tokens used), shown as a simple vertical list of agent cards. This is what we record for the demo video.

## 9. Store registry (`server/app/stores.py`)

Amazon.in, Flipkart, Myntra, Ajio, Nykaa, BigBasket, Croma, Tata CLiQ. Each entry: `name`, `search_url` template, `categories` (e.g., fashion, beauty, grocery, electronics, general), `hint` (one line for the extractor). Brand sites are found by web search, not the registry.

## 10. Test cases and evidence (our "benchmark")

- `testcases/cases.yaml`: 12–15 cases across categories, each with the request, scripted answers to likely questions, and pass checks. Examples: good coffee for a French press; Nike running shoes UK 9 under ₹6k; wireless earbuds under ₹3k; matte lipstick on Nykaa; men's kurta for a wedding; whey protein 1 kg; 14" laptop for college.
- **Pass checks per case:** questions relevant (manual or LLM-judge), ≥3 stores checked, every listed price matches its screenshot, top pick within budget, payment options shown or "unknown", no blocked store silently dropped.
- **Test runner:** a "Run test suite" command (side panel button or `python -m app.run_tests`) drives the same pipeline with scripted answers through the connected extension; writes one report per case plus `reports/summary.html` (pass rate, stores covered, average time, tokens per run).
- **Comparison slide:** the same cases answered by a single plain Claude prompt with no browsing vs our system — shows the plain model inventing prices and offers.

## 11. Scaffold

```
agentx-shopper/
├─ README.md                    # setup: load unpacked extension, run server, .env
├─ docs/design.md               # this document
├─ extension/                   # Chrome MV3, plain JS, no build step
│  ├─ manifest.json             # side_panel, background, permissions: tabs, scripting, sidePanel, storage; host: <all_urls>
│  ├─ background.js             # ws/browser client, keep-alive, agent window, open/extract/screenshot commands
│  ├─ content/extract.js        # page text (trimmed), JSON-LD, og/meta price, visible offer/payment snippets, links
│  ├─ sidepanel/
│  │  ├─ index.html
│  │  ├─ sidepanel.js           # ws/ui client, Shop + Agents tabs, question cards, results table
│  │  └─ sidepanel.css
│  └─ icons/
├─ server/
│  ├─ requirements.txt          # fastapi, uvicorn, websockets, anthropic, langgraph, pydantic, pyyaml, jinja2
│  ├─ .env.example              # ANTHROPIC_API_KEY=
│  └─ app/
│     ├─ main.py                # FastAPI app, /ws/ui, /ws/browser, run lifecycle
│     ├─ bridge.py              # send command to extension, await result by request id, timeouts
│     ├─ llm.py                 # Anthropic client, model/effort config, structured-output helper, fallbacks
│     ├─ state.py               # Pydantic models (section 7) + LangGraph state
│     ├─ graph.py               # LangGraph wiring (section 6)
│     ├─ stores.py              # store registry (section 9)
│     ├─ evidence.py            # trace.json, screenshots, report.html (Jinja2)
│     ├─ run_tests.py           # test-suite runner
│     ├─ agents/
│     │  ├─ clarifier.py  planner.py  discovery.py  store_worker.py
│     │  ├─ extractor.py  matcher.py  deals.py  trust.py  ranker.py
│     └─ templates/report.html
│  └─ tests/                    # unit tests: deals math, offer conditions, registry URLs, bridge timeouts
├─ testcases/cases.yaml
└─ reports/                     # generated, one folder per run
```

## 12. Schedule

- **28 Nov (today):** scaffold; extension ↔ server bridge; open/extract/screenshot on Amazon + Flipkart; clarifier with interrupt.
- **29 Nov:** remaining stores + web-search discovery; matcher, deals, trust, ranker; side panel Shop + Agents tabs; evidence reports.
- **30 Nov:** write and run test cases, fix failures; record 3‑min video; write abstract; organise repo + Drive folder; **submit by evening**, not at 11:59 PM.

## 13. Risks

| Risk | Mitigation |
|------|-----------|
| Store shows CAPTCHA / login wall | Mark `blocked`, continue; user can solve manually; never bypassed. |
| COD/payment only visible at checkout | Show "unknown"; never guess. |
| Delivery/stock depends on pincode not set in the site | Use whatever the page shows; note "delivery for your pincode not confirmed". Setting pincode on Amazon/Flipkart pages is a stretch goal. |
| Slow runs (many pages × strong model) | Parallel store workers; trim page text; video can be sped up; target < 3 min per request. |
| MV3 service worker sleeps | 20 s socket keep-alive; reconnect logic. |
| Screenshots of background tabs | Dedicated agent window, activate-then-capture under a lock. Verify on day 1. |
| Prompt injection from pages | Page text passed as delimited data; structured outputs only; agents can't take actions beyond browse commands. |

## 14. Calls made by the designer (check these)

- Python + FastAPI + LangGraph server; plain-JS extension with no build step.
- `claude-opus-5-5` for every agent at effort `high` (Claude Fable 5.2 is available if you want the most capable model, at about 2× the price).
- Store list in section 9; brand sites via web search.
- "How soon" options: "1–2 days" / "can wait for a deal" (quick-commerce dropped).
- Top 2–3 listings opened per store; top 5 in the final ranking.
- Add-to-cart is a stretch goal; Round 1 ends at "Open product page".
- One shopping run at a time (no concurrent runs); the test runner needs the extension connected.
- The side panel opens from the extension's toolbar icon on any page.

## 15. Left to the builder

Prompt wording per agent, exact page-text trimming, UI styling, report template look, retry/timeouts, test-case details.
