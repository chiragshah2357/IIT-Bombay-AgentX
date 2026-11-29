// Alpaca — side panel. Talks to the local server over ws/ui.
const SERVER = "ws://localhost:8000/ws/ui";
const $ = (sel) => document.querySelector(sel);
const feed = $("#feed");
const timeline = $("#timeline");
let ws = null;
let progressEl = null;
let busy = false;
let eventCount = 0;

// Make sure the background worker is awake and connected to the server.
chrome.runtime.sendMessage({ type: "wake" }).catch(() => {});

// ---------- tiny DOM helper (textContent only: page data is never injected as HTML) ----------
function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "class") node.className = v;
    else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else node.setAttribute(k, v);
  }
  for (const c of children.flat()) {
    if (c === null || c === undefined || c === false) continue;
    node.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return node;
}
const inr = (v) => (v === null || v === undefined ? "—" : "₹" + Math.round(v).toLocaleString("en-IN"));
const scrollFeed = () => { feed.scrollTop = feed.scrollHeight; };

// ---------- connection ----------
function connect() {
  ws = new WebSocket(SERVER);
  ws.onopen = () => $("#dot-server").classList.add("on");
  ws.onclose = () => {
    $("#dot-server").classList.remove("on");
    $("#dot-ext").classList.remove("on");
    setTimeout(connect, 2000);
  };
  ws.onmessage = (ev) => onMessage(JSON.parse(ev.data));
}
function send(msg) { if (ws && ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify(msg)); }
setInterval(() => send({ type: "ping" }), 20000);
connect();

function onMessage(msg) {
  switch (msg.type) {
    case "status":
      $("#dot-ext").classList.toggle("on", !!msg.extension_connected);
      setBusy(!!msg.busy);
      break;
    case "event": addEvent(msg); break;
    case "questions": showQuestions(msg.run_id, msg.questions); break;
    case "result": showResult(msg); break;
    case "suite_done":
      addBubble("agent", `Test suite finished: ${msg.passed}/${msg.total} cases passed.`,
        el("div", { class: "links" }, el("a", { class: "link", href: msg.summary_url, target: "_blank" }, "Open summary")));
      break;
    case "error": addBubble("agent error", msg.message); break;
  }
}

// ---------- tabs ----------
document.querySelectorAll(".tab").forEach((t) => t.addEventListener("click", () => {
  document.querySelectorAll(".tab").forEach((x) => x.classList.toggle("active", x === t));
  document.querySelectorAll(".view").forEach((v) => v.classList.toggle("active", v.id === "view-" + t.dataset.view));
}));

// ---------- composer ----------
function setBusy(b) {
  busy = b;
  $("#send").disabled = b;
  $("#run-tests").disabled = b;
}
function start(request) {
  if (!request.trim() || busy) return;
  const hint = feed.querySelector(".hint");
  if (hint) hint.remove();
  addBubble("user", request);
  timeline.innerHTML = "";
  eventCount = 0;
  $("#agent-count").textContent = "";
  setProgress("Reading your request…");
  setBusy(true);
  send({ type: "start", request });
  $("#request").value = "";
}
$("#ask").addEventListener("submit", (e) => { e.preventDefault(); start($("#request").value); });
$("#request").addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); start($("#request").value); }
});
document.querySelectorAll(".example").forEach((b) => b.addEventListener("click", () => start(b.textContent)));
$("#run-tests").addEventListener("click", () => {
  if (busy) return;
  timeline.innerHTML = "";
  setBusy(true);
  send({ type: "run_tests" });
});

// ---------- feed ----------
function addBubble(kind, text, ...extra) {
  clearProgress();
  feed.append(el("div", { class: "bubble " + kind }, text, ...extra));
  scrollFeed();
}
function setProgress(text) {
  if (!progressEl) {
    progressEl = el("div", { class: "progress" }, el("span", { class: "spinner" }), el("span", {}));
    feed.append(progressEl);
  }
  progressEl.lastChild.textContent = text;
  scrollFeed();
}
function clearProgress() { if (progressEl) { progressEl.remove(); progressEl = null; } }

function showQuestions(runId, questions) {
  clearProgress();
  const answers = {};
  const submit = el("button", { class: "primary", type: "button" }, "Continue");
  const card = el("div", { class: "qcard" });
  for (const q of questions) {
    const input = el("input", { type: "text", placeholder: q.options && q.options.length ? "or type your own" : "type here" });
    input.addEventListener("input", () => {
      answers[q.id] = input.value;
      chips.querySelectorAll(".chip").forEach((c) => c.classList.remove("picked"));
    });
    const chips = el("div", { class: "chips" }, (q.options || []).map((opt) =>
      el("button", {
        class: "chip", type: "button",
        onclick: (e) => {
          answers[q.id] = opt;
          input.value = "";
          chips.querySelectorAll(".chip").forEach((c) => c.classList.toggle("picked", c === e.currentTarget));
        },
      }, opt)));
    card.append(el("div", { class: "q" }, el("label", {}, q.text), chips, q.allow_free_text !== false ? input : null));
  }
  submit.addEventListener("click", () => {
    submit.disabled = true;
    card.querySelectorAll("button, input").forEach((x) => { x.disabled = true; });
    send({ type: "answers", run_id: runId, answers });
    setProgress("Checking stores…");
  });
  card.append(submit);
  feed.append(card);
  scrollFeed();
}

function payBadge(label, v) {
  return el("span", { class: "badge " + (v === true ? "yes" : v === false ? "no" : "") },
    `${label}${v === null || v === undefined ? " ?" : ""}`);
}

function showResult(msg) {
  clearProgress();
  if (msg.error) addBubble("agent error", "Something went wrong: " + msg.error);
  if (msg.summary) addBubble("agent", msg.summary);
  feed.append(el("div", { class: "stores" }, (msg.stores || []).map((s) =>
    el("span", { class: "store-pill " + s.status, title: s.note || "" },
      `${s.store} · ${s.status === "ok" ? s.count : s.status.replace("_", " ")}`))));
  // One comparison table for every ranked result.
  if ((msg.rows || []).length) {
    const head = el("tr", {}, ["#", "Store · product", "Price", "Delivery", "Payment", "Rating"].map((h) => el("th", {}, h)));
    const body = (msg.rows || []).map((r, i) => {
      const cheaper = r.effective !== null && r.effective !== undefined && r.effective < r.price;
      return el("tr", { class: i === 0 ? "top" : "" },
        el("td", { class: "c-rank" }, r.rank),
        el("td", {},
          el("div", { class: "r-store" }, r.store, r.official ? " ✓" : ""),
          el("a", { class: "r-title", href: r.url, target: "_blank", title: r.title }, r.title, r.variant ? ` · ${r.variant}` : ""),
          el("div", { class: "r-why" }, (r.reasons || []).join(" · ")),
          (r.caveats || []).length ? el("div", { class: "r-caveat" }, r.caveats.join(" · ")) : null),
        el("td", { class: "c-price" },
          el("b", {}, inr(cheaper ? r.effective : r.price)), cheaper ? el("s", {}, inr(r.price)) : null,
          r.unlock_hint ? el("div", { class: "r-deal" }, r.unlock_hint) : null,
          (r.possible || []).length ? el("div", { class: "r-deal" }, "with card: " + r.possible.join("; ")) : null),
        el("td", {}, r.delivery || "—"),
        el("td", { class: "c-pay" }, payBadge("COD", r.payment.cod), payBadge("Card", r.payment.card),
          payBadge("UPI", r.payment.upi)),
        el("td", {}, r.rating ? `${r.rating}★` : "—",
          r.review_count ? el("div", { class: "r-caveat" }, r.review_count.toLocaleString("en-IN")) : null));
    });
    feed.append(el("div", { class: "table-wrap" }, el("table", { class: "cmp" }, el("thead", {}, head), el("tbody", {}, body))));
  }
  if (!(msg.rows || []).length && !msg.error) addBubble("agent", "No verified listing matched. The store pills above say why.");
  const fast = msg.search_s !== null && msg.search_s !== undefined;
  const checked = (msg.stores || []).length;
  feed.append(el("div", { class: "links" },
    el("a", { class: "link", href: msg.report_url, target: "_blank" }, "Open evidence report"),
    el("span", { class: "speed" }, fast ? `⚡ ${checked} stores compared in ${Math.round(msg.search_s)}s` : `${msg.duration_s}s`)));
  const u = msg.usage || {};
  const t = msg.timing || {};
  $("#tokens").textContent = `Last run: ${fast ? Math.round(msg.search_s) + "s after answers" : msg.duration_s + "s"}` +
    (t.stores_done !== undefined ? ` (plan ${t.planned}s · stores ${t.stores_done}s · ranked ${t.ranked}s)` : "") +
    ` · ${((u.input_tokens || 0) + (u.output_tokens || 0)).toLocaleString("en-IN")} tokens`;
  scrollFeed();
}

// ---------- agents timeline ----------
function addEvent(e) {
  eventCount += 1;
  $("#agent-count").textContent = eventCount;
  timeline.append(el("li", { class: "ev " + e.status },
    el("span", { class: "t" }, `${e.t}s`), el("div", { class: "who" }, e.agent), el("div", { class: "msg" }, e.message)));
  timeline.scrollTop = timeline.scrollHeight;
  if (busy && e.status !== "info") setProgress(`${e.agent}: ${e.message}`);
}

// ---------- one-time store location setup ----------
// Stores like BigBasket and Croma (and delivery dates on Amazon/Flipkart) depend on a saved delivery location.
// The agent window uses this same Chrome profile, so setting the pincode once here carries over to every run.
const LOCATION_STORES = ["https://www.amazon.in/", "https://www.flipkart.com/", "https://www.bigbasket.com/",
  "https://www.croma.com/"];
function openLocationSetup() {
  LOCATION_STORES.forEach((url, i) => chrome.tabs.create({ url, active: i === 0 }));
  addBubble("agent", "Opened Amazon, Flipkart, BigBasket and Croma. On each, set your delivery location / pincode " +
    "(top of the page), then come back and search. You only need to do this once.");
}
["#setup-locations", "#setup-locations-2"].forEach((id) => {
  const b = $(id);
  if (b) b.addEventListener("click", openLocationSetup);
});
