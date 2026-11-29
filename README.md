# Alpaca

**AgentX: The Agentic Commerce Challenge (Techfest, IIT Bombay) · Challenge 1: Anticipatory Commerce**

Type a vague request ("good quality coffee") into a Chrome side panel. A team of Claude agents asks the few questions that
matter for that product, checks every Indian store that sells it, works out what you'd really pay after offers, shows
COD / card / UPI / EMI per store, and ranks the options. Every price is backed by a screenshot and the exact page text it
was read from.

```
Side panel ──ws/ui──► FastAPI + LangGraph ──► Claude (claude-sonnet-5-5)
Background ◄─ws/browser─┘        │
  └─ agent window: ONE tab visits store pages in YOUR browser, reads them, screenshots them
```

Agents: **Clarifier → Query planner → Store discovery → Store workers ×N in parallel (one of them web-searches for brand sites) → Deals → Trust → Ranker**.
Speed target: results within ~35 s of answering the questions (the panel shows the real time each run).
Each store worker reads the top 3 results straight from the store's search page (no product pages), so a run stays quick;
results come back as one comparison table.
Prices and discounts are calculated in code ([server/app/pricing.py](server/app/pricing.py)), not by the model. A listing whose
price isn't literally on the page is dropped ([server/app/guard.py](server/app/guard.py)).

Design: [docs/design.md](docs/design.md).

## Setup (about 5 minutes)

1. **Server** (Python 3.11+, Google Chrome installed):
   ```powershell
   cd server
   pip install -r requirements.txt
   copy .env.example .env      # then put your Claude API key after ANTHROPIC_API_KEY=
   uvicorn app.main:app --port 8000
   ```
2. Open **http://localhost:8000**. The server reads the stores in its own off-screen Chrome window, so no extension is
   needed. In the app, open **Settings** and use **Set delivery location on stores** once.
3. **Optional, the Chrome extension** instead of the server's own Chrome: start the server with
   `AGENTX_BROWSER=extension`, open `chrome://extensions`, turn on **Developer mode**, click **Load unpacked** and pick
   the `extension/` folder.

### Hosted preview (Vercel)

The `web/` folder deploys to Vercel as a static site (Root Directory `web`, preset **Other**, no environment
variables). It shows the landing page and a preview of the app that explains searches run on the machine hosting the
server, since the agents need a real Chrome window and a disk. `web/vercel.json` maps the routes.

## Website

With the server running, open **http://localhost:8000**.

- `/` is the landing page: why it beats a regular search, and how the agents work.
- `/app` is the shopper: past chats on the left, the chat in the middle, and every agent working live on the right.
  - Type a request or **attach a product photo** (📎, paste or drag-drop). The Vision agent identifies the product
    and the stores are searched for it or its closest matches.
  - Follow-ups work in the same chat ("only COD", "cheaper ones", "which one is official?"). The Router agent decides
    whether to search again, refine, or answer from the results already shown.
  - **Settings** holds your name, email, phone, address, pincode and the banks of cards you have. The agents never
    ask your pincode again, and bank offers on your cards are applied to prices.
  - The Preference agent learns from past chats (sizes, brands, budgets). See and clear it in Settings.
- **No extension needed.** The server reads the stores itself in its own Chrome window (Playwright driving your
  installed Google Chrome), which opens off-screen (invisible) and reads 4 pages at a time. It uses its own profile in
  `data/browser-profile`, separate from your normal Chrome. Hidden "headless" mode isn't used because some stores
  (e.g. Myntra) refuse it.
- **Settings, then "Set delivery location on stores"** opens Amazon, Flipkart, BigBasket, JioMart and Croma in that
  window. Set your pincode on each once; it's remembered. (BigBasket, JioMart and Croma show nothing without it.)
- Up to 10 stores per search, chosen by product type: Amazon, Flipkart, Myntra, Ajio, Nykaa, Nykaa Fashion, Purplle,
  Decathlon, BigBasket, JioMart, Croma, Reliance Digital, Vijay Sales, Pepperfry, Tata CLiQ and Snapdeal. Each was
  checked to load with prices.
- To use the Chrome extension instead, start the server with `AGENTX_BROWSER=extension`.
- Chats, settings and photos are stored in `data/` on this computer. There's no login.

## Use the extension side panel

- **Shop tab:** type a request, answer the question cards, read the ranked results, then click **Open evidence report**.
- **Agents tab:** a live timeline of every agent's decision. Record this for the demo video.
- **Run test suite:** runs all 12 cases in [testcases/cases.yaml](testcases/cases.yaml). A simulated shopper answers the
  questions, and checks are scored. The summary goes to `reports/suite-*/summary.html`, which links each case's report.
  - From a terminal, with the server running: `python -m app.run_tests` (all cases) or `python -m app.run_tests nike-pegasus`.

Each run writes `reports/<run_id>/` with `report.html`, `trace.json` and `screens/*.jpg`. Those folders are your Round 1 proof.

## Tests

```powershell
cd server
python -m pytest -q
```

These cover the pricing math (bundle, bank and cart-value offers), the anti-hallucination guard, store URLs, the browser
bridge (timeouts, disconnects), and a full offline run of the graph with a fake browser and a fake Claude (questions,
parallel stores, a blocked store, a dropped invented price, the card follow-up question, and the report).

## Settings (`server/.env`)

| Variable | Default | What it does |
|---|---|---|
| `ANTHROPIC_API_KEY` | — | required |
| `AGENTX_MODEL` | `claude-sonnet-5-5` | model for every agent |
| `AGENTX_EFFORT` | `low` | clarifier, planner, ranker (`low` … `max`) |
| `AGENTX_FAST_EFFORT` | `low` | page reading, matching, web search |
| `AGENTX_PER_STORE` | `3` | top results read from each store's search page |
| `AGENTX_MAX_PAGE_CHARS` | `25000` | page text sent to Claude per page |
| `AGENTX_SEARCH_BUDGET_S` | `30` | hard time limit for the store search; slower stores are cut, verified results kept |
| `AGENTX_MAX_EXTRA_STORES` | `3` | extra stores found by web search |

## Limits (by design)

- Never adds to cart, checks out or pays, and never solves CAPTCHAs. A store showing a bot check is marked **blocked**.
- Payment options the product page doesn't show are reported as **unknown**, never guessed.
- One shopping run at a time.

## Round 1 submission checklist (due 30 Nov 2026, 11:59 PM IST)

- [ ] Abstract (≤500 words)
- [ ] 3-minute demo video: Shop tab plus Agents tab, then the evidence report
- [ ] Code repository link
- [ ] Test-case outputs: the `reports/suite-*/` folder plus each case's report folder
- [ ] Everything in one Google Drive folder; the **Team Leader** pastes the link in "Submission Link" on techfest.org

## License

Apache License 2.0. See [LICENSE](LICENSE).
