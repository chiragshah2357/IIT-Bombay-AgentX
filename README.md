# Alpaca

**Shopping search that asks, checks and proves.**
Built for AgentX: The Agentic Commerce Challenge (Techfest, IIT Bombay 2026), Challenge 1: Anticipatory Commerce.

Describe what you want in plain words ("good quality coffee") or attach a product photo. A team of Claude agents asks the
few questions that change the answer, reads up to ten Indian stores at once, works out what you'd really pay after
offers, shows cash on delivery / card / UPI per store, and ranks the options in one table. Every price is backed by the
exact page text it was read from and a screenshot, in an evidence report written for every search.

```
Website (/ and /app) ──ws/ui──► FastAPI server + LangGraph ──► Claude (claude-sonnet-5-5)
                                        │
                                        └─► Chrome (Playwright, off-screen) reads each store's results page
```

## How it works

1. **Vision** (only when a photo is attached) identifies the product: brand, model, colour.
2. **Router** reads the whole conversation: a new search, a change to the last one ("only COD", "cheaper"), or a
   question about results already shown (answered without searching again).
3. **Clarifier** asks 2–4 questions that fit the product (size for shoes, grind for coffee), skipping anything known
   from Settings or past chats.
4. **Query planner** writes a short shopper-style search plus match rules, and turns the budget into each store's own
   price filter (Amazon and Flipkart).
5. **Store discovery** picks up to 10 stores for the product type. **Store workers**, one per store, read the stores'
   results pages 4 at a time and keep the top 4 matches each.
6. **Deals** computes the effective price in code: bank offers on your saved cards, coupons, buy-two bundles, delivery.
7. **Trust** separates official sellers from third parties and weights ratings by review count.
8. **Ranker** returns up to 10 options, several per store when they fit, with a reason for each.
9. **Preference** learns sizes, brands and budgets from your chats, so later searches ask less.

The model never does arithmetic and never states a price on its own: a listing is kept only if its price appears on the
store's page ([server/app/guard.py](server/app/guard.py)); offers are parsed and applied in
[server/app/pricing.py](server/app/pricing.py). A hard time limit keeps results to about 25–35 seconds after your
answers; a store still loading at the limit is cut, and whatever it already verified is kept.

Design notes: [docs/design.md](docs/design.md).

## Setup (about 5 minutes)

You need Python 3.11+, Google Chrome and a Claude API key.

```powershell
cd server
pip install -r requirements.txt
copy .env.example .env
```

Put your key after `ANTHROPIC_API_KEY=` in `server/.env` (a `.env` in the project root also works). Never commit it:
`.env` is git-ignored. Then start the server:

```powershell
uvicorn app.main:app --port 8000
```

Open **http://localhost:8000**. In the app, open **Settings**, fill in your pincode and the banks of your cards, then
use **Set delivery location on stores** once.

## Using it

- `/` is the landing page: why it beats a regular search, and how the agents work.
- `/app` is the shopper:
  - **Left:** your past chats. **Middle:** the chat, question cards and the results table. **Right:** every agent
    working live, with timings; the panel scrolls.
  - Type a request, or **attach a photo** (paperclip, paste or drag-drop) to find that product or the closest matches.
  - Follow-ups work in the same chat: "only COD", "cheaper ones", "which one is official?".
  - **Open the evidence report** under each result: questions asked, the page text behind every price, every store and
    why it had no results, screenshots, and each agent's timing.
  - **Settings:** name, email, phone, address, pincode and card banks (bank names only). Your pincode is never asked
    again, and bank offers on your cards are applied to prices. It also shows what the Preference agent has learned,
    with a button to clear it.

**The agents' browser.** The server drives your installed Chrome itself, with its own profile in `data/browser-profile`
(separate from your normal Chrome). Its window opens off-screen, so you don't see store tabs while it searches, and it
closes about 30 seconds after the last page is read. "Set delivery location on stores" brings it on-screen with Amazon,
Flipkart, BigBasket, JioMart and Croma open; it stays until you close it. Headless mode isn't used because some stores
(e.g. Myntra) refuse it. Set `AGENTX_SHOW_BROWSER=1` to watch it work.

**Stores**, up to 10 per search by product type: Amazon, Flipkart, Myntra, Ajio, Nykaa, Nykaa Fashion, Purplle,
Decathlon, BigBasket, JioMart, Croma, Reliance Digital, Vijay Sales, Pepperfry, Tata CLiQ and Snapdeal. BigBasket, JioMart
and Croma need a delivery location set first.

Chats, settings, photos and the browser profile stay in `data/` on this computer; reports go to `reports/`. Neither is
committed. There's no login.

### Optional: the Chrome extension

The `extension/` folder is an earlier front end: a Chrome side panel that browses through your own Chrome. To use it,
start the server with `AGENTX_BROWSER=extension`, open `chrome://extensions`, turn on **Developer mode**, click
**Load unpacked** and pick `extension/`.

### Hosted preview (Vercel)

The `web/` folder deploys to Vercel as a static site: Root Directory `web`, preset **Other**, no environment variables.
It serves the landing page, and `/app` explains that searches run on the machine hosting the server, since the agents
need a real Chrome window and a disk. `web/vercel.json` maps the routes. The full app needs a machine that can run
Chrome, such as the laptop running the server.

### Full app on a container host (Railway, Render)

The repo's `Dockerfile` packages the server, Google Chrome and a virtual screen (Xvfb), so a container host can run the
whole app:

1. Create a new service from this GitHub repo; the host detects the `Dockerfile`.
2. Add the environment variable `ANTHROPIC_API_KEY`. The host sets `PORT`; the container listens on it.
3. Give the service at least 2 GB of memory (Chrome reads 4 store pages at once) and generate a public domain.

Notes: "Set delivery location on stores" is turned off there, since nobody can see the server's screen. Stores may show
bot checks to cloud-server traffic; Alpaca marks those stores blocked rather than getting past them. Chats and settings
live on the container's disk and reset on redeploy unless the host provides a persistent volume mounted at `/app/data`.

## Test suite and reports

Every search writes `reports/<run_id>/` with `report.html`, `trace.json` and `screens/*.jpg`.

[testcases/cases.yaml](testcases/cases.yaml) holds 12 benchmark cases across fashion, beauty, grocery, electronics and
home. With the server running:

```powershell
cd server
python -m app.run_tests
```

Run a single case with `python -m app.run_tests nike-pegasus`. A simulated shopper answers each case's questions from its
profile, a judge scores whether the questions were relevant, and checks are scored per case. Results go to
`reports/suite-*/summary.html`, which links each case's report. The full suite takes about 10–15 minutes.

## Unit tests

```powershell
cd server
python -m pytest -q
```

42 tests, no network or API key needed. They cover the pricing math and offer parsing, the anti-hallucination guard,
store URLs and price filters, the browser bridge and the off-screen browser's idle close, the store time limit, chat
storage, the website chat flow (search, follow-up answer, refinement, photo search, learned preferences), and a full
offline run of the agent graph with a fake browser and a fake Claude.

## Settings (`server/.env`)

| Variable | Default | What it does |
|---|---|---|
| `ANTHROPIC_API_KEY` | none | Required |
| `AGENTX_MODEL` | `claude-sonnet-5-5` | Model for every agent |
| `AGENTX_EFFORT` | `low` | Effort for the clarifier, planner and ranker (`low` to `max`) |
| `AGENTX_FAST_EFFORT` | `low` | Effort for page reading and web search |
| `AGENTX_BROWSER` | `local` | `local`: the server's own Chrome. `extension`: the Chrome extension |
| `AGENTX_TABS` | `4` | Store pages read at the same time |
| `AGENTX_PER_STORE` | `4` | Top results kept from each store's results page |
| `AGENTX_SEARCH_BUDGET_S` | `30` | Time limit for the store search, in seconds |
| `AGENTX_BROWSER_IDLE_S` | `30` | Seconds after the last page read before the agents' Chrome closes |
| `AGENTX_SHOW_BROWSER` | `0` | `1` shows the agents' Chrome window instead of keeping it off-screen |
| `AGENTX_MAX_PAGE_CHARS` | `25000` | Page text sent to Claude per page |
| `AGENTX_WEB_SEARCH` | `0` | `1` adds a web search for brand sites and other stores (slower) |
| `AGENTX_MAX_EXTRA_STORES` | `2` | Extra stores the web search may add |

## Limits (by design)

- Never adds to cart, checks out or pays, and never solves CAPTCHAs. A store showing a bot check is marked **blocked**.
- Payment options a store doesn't show are reported as unknown ("?"), never guessed.
- One shopping search at a time.

## Project layout

```
server/app/          FastAPI server, LangGraph graph, agents (agents/), storage, pricing, evidence reports
server/tests/        unit tests
web/                 website: landing page, app, logo, vercel.json
extension/           optional Chrome extension (side panel + page reader shared with the server)
testcases/           benchmark cases for the test suite
docs/                design notes
```

## License

Apache License 2.0. See [LICENSE](LICENSE).
