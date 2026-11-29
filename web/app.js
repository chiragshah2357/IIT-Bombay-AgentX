// Alpaca — website app. Talks to the local server: REST for chats/settings, ws/ui for live runs.
"use strict";

const $ = (s) => document.querySelector(s);
const thread = $("#thread");
const input = $("#input");
const sendBtn = $("#send");

let ws = null;
let chatId = null;
let waiting = false;      // waiting for this tab's reply/result
let runStart = null;
let clockTimer = null;
let pendingImage = null;  // data URL of the attached photo
let progressEl = null;

// ---------- tiny DOM helper: text only, page data never becomes HTML ----------
function el(tag, attrs = {}, ...kids) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "class") n.className = v;
    else if (k.startsWith("on")) n.addEventListener(k.slice(2), v);
    else n.setAttribute(k, v === true ? "" : v);
  }
  for (const c of kids.flat()) {
    if (c === null || c === undefined || c === false) continue;
    n.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return n;
}
const inr = (v) => (v === null || v === undefined ? "—" : "₹" + Math.round(v).toLocaleString("en-IN"));
const scrollDown = () => { thread.scrollTop = thread.scrollHeight; };
function toast(text) {
  const t = $("#toast");
  t.textContent = text; t.hidden = false;
  clearTimeout(toast.timer); toast.timer = setTimeout(() => { t.hidden = true; }, 2600);
}
async function api(path, opts = {}) {
  const r = await fetch(path, { headers: { "Content-Type": "application/json" }, ...opts });
  if (!r.ok) throw new Error(`${r.status} ${r.statusText}`);
  return r.json();
}

// ---------- connection ----------
function connect() {
  ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws/ui`);
  ws.onopen = () => setConn("#conn-server", true);
  ws.onclose = () => { setConn("#conn-server", false); setConn("#conn-browser", false); setTimeout(connect, 2000); };
  ws.onmessage = (ev) => onMessage(JSON.parse(ev.data));
}
function setConn(id, on) {
  const n = $(id);
  n.classList.toggle("on", on); n.classList.toggle("off", !on);
  if (id === "#conn-browser") $("#browser-hint") && ($("#browser-hint").hidden = on);
}
function wsSend(msg) { if (ws && ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify(msg)); }
setInterval(() => wsSend({ type: "ping" }), 20000);

function onMessage(m) {
  switch (m.type) {
    case "status": setConn("#conn-browser", m.browser_ready ?? !!m.extension_connected); break;
    case "chat_created": chatId = m.chat.id; history.replaceState(null, "", `/app?chat=${chatId}`); loadChats(); break;
    case "chat_renamed": loadChats(); break;
    case "event": onEvent(m); break;
    case "questions": clearProgress(); showQuestions(m.run_id, m.questions); break;
    case "result": if (!m.chat_id || m.chat_id === chatId) { clearProgress(); renderResult(m, m.request, true); } finish(); break;
    case "reply": if (!m.chat_id || m.chat_id === chatId) { clearProgress(); addAssistant(m.text); } finish(); break;
    case "prefs": renderPrefs(m.prefs); break;
    case "error": clearProgress(); addAssistant(m.message, true); finish(); break;
  }
}

// ---------- chats sidebar ----------
function when(ts) {
  if (!ts) return "";
  const d = new Date(ts.replace(" ", "T"));
  const today = new Date().toDateString() === d.toDateString();
  return today ? d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })
    : d.toLocaleDateString([], { day: "numeric", month: "short" });
}
async function loadChats() {
  let chats = [];
  try { chats = await api("/api/chats"); } catch (_) { return; }
  const list = $("#chat-list");
  list.replaceChildren(...chats.map((c) => el("li", { class: c.id === chatId ? "active" : "" },
    el("a", { href: `/app?chat=${c.id}`, onclick: (e) => { e.preventDefault(); openChat(c.id); } },
      el("span", { class: "t" }, c.title), el("span", { class: "d" }, when(c.updated))),
    el("button", { class: "icon-btn", type: "button", "aria-label": `Delete chat ${c.title}`,
      onclick: () => removeChat(c.id) }, svgX()))));
  $("#chats-empty").hidden = chats.length > 0;
}
function svgX() {
  const s = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  s.setAttribute("viewBox", "0 0 24 24"); s.setAttribute("aria-hidden", "true");
  const p = document.createElementNS("http://www.w3.org/2000/svg", "path");
  p.setAttribute("d", "M6 6l12 12M18 6L6 18"); s.append(p);
  return s;
}
async function removeChat(id) {
  if (!confirm("Delete this chat? This can't be undone.")) return;
  await api(`/api/chats/${id}`, { method: "DELETE" });
  if (id === chatId) newChat();
  loadChats();
}
function newChat() {
  chatId = null;
  history.replaceState(null, "", "/app");
  thread.replaceChildren(emptyState);
  resetAgents();
  loadChats();
  $("#chats").classList.remove("open");
  input.focus();
}
async function openChat(id) {
  let chat;
  try { chat = await api(`/api/chats/${id}`); } catch (_) { toast("That chat no longer exists."); return newChat(); }
  chatId = chat.id;
  history.replaceState(null, "", `/app?chat=${chatId}`);
  thread.replaceChildren();
  for (const m of chat.messages) {
    if (m.role === "user") addUser(m.text, m.image);
    else if (m.kind === "result") renderResult(m.result, m.request, false);
    else addAssistant(m.text);
  }
  if (!chat.messages.length) thread.replaceChildren(emptyState);
  resetAgents();
  loadChats();
  $("#chats").classList.remove("open");
  scrollDown();
}

// ---------- thread ----------
const emptyState = $("#empty");
function addUser(text, image) {
  if (emptyState.isConnected) emptyState.remove();
  thread.append(el("div", { class: "msg user" },
    image ? el("img", { src: image, alt: "Product photo you attached" }) : null,
    text ? el("div", { class: "bubble" }, text) : null));
  scrollDown();
}
function addAssistant(text, isError = false) {
  thread.append(el("div", { class: "msg assistant" + (isError ? " error" : "") }, el("div", { class: "text" }, text)));
  scrollDown();
}
function setProgress(text) {
  if (!progressEl) { progressEl = el("div", { class: "progress" }, el("span", { class: "pulse" }), el("span", {})); thread.append(progressEl); }
  progressEl.lastChild.textContent = text;
  scrollDown();
}
function clearProgress() { if (progressEl) { progressEl.remove(); progressEl = null; } }

function showQuestions(runId, questions) {
  const answers = {};
  const card = el("div", { class: "qcard" }, el("h4", {}, "A few quick questions so the search fits you"));
  for (const q of questions) {
    const free = el("input", { type: "text", placeholder: (q.options || []).length ? "Or type your own" : "Type here",
      "aria-label": q.text });
    const chips = el("div", { class: "chips" });
    (q.options || []).forEach((opt) => chips.append(el("button", { type: "button", class: "chip", onclick: (e) => {
      answers[q.id] = opt; free.value = "";
      chips.querySelectorAll(".chip").forEach((c) => c.classList.toggle("picked", c === e.currentTarget));
    } }, opt)));
    free.addEventListener("input", () => { answers[q.id] = free.value; chips.querySelectorAll(".chip").forEach((c) => c.classList.remove("picked")); });
    card.append(el("div", { class: "q" }, el("label", {}, q.text), (q.options || []).length ? chips : null,
      q.allow_free_text !== false || !(q.options || []).length ? free : null));
  }
  const go = el("button", { class: "btn", type: "button", onclick: () => {
    card.classList.add("done");
    card.querySelectorAll("button, input").forEach((x) => { x.disabled = true; });
    wsSend({ type: "answers", run_id: runId, answers });
    setProgress("Checking the stores…");
  } }, "Continue");
  card.append(go);
  thread.append(card);
  scrollDown();
}

function payTag(label, v) {
  return el("span", { class: "tag " + (v === true ? "yes" : v === false ? "no" : "") },
    label + (v === null || v === undefined ? " ?" : ""));
}
function renderResult(r, request, live) {
  if (emptyState.isConnected) emptyState.remove();
  const box = el("div", { class: "msg assistant result" });
  if (r.error) box.append(el("p", { class: "summary" }, "The search hit a problem: " + r.error));
  if (r.summary) box.append(el("p", { class: "summary" }, r.summary));
  box.append(el("div", { class: "store-pills" }, (r.stores || []).map((s) => el("span", {
    class: "pill " + s.status, title: s.note || "" },
  `${s.store} · ${s.status === "ok" ? s.count + " found" : s.status.replace("_", " ")}`))));
  const rows = r.rows || [];
  if (rows.length) {
    const head = el("tr", {}, ["", "Store", "Product", "You pay", "Payment", "Delivery"].map((h) => el("th", {}, h)));
    const body = rows.map((row, i) => {
      const cheaper = row.effective !== null && row.effective !== undefined && row.effective < row.price;
      return el("tr", { class: i === 0 ? "top" : "" },
        el("td", { class: "c-rank" }, row.rank),
        el("td", { class: "c-store" }, row.store, row.official ? el("span", { class: "off" }, "Official seller") : null),
        el("td", { class: "c-title" },
          el("a", { href: row.url, target: "_blank", rel: "noopener", title: row.title }, row.title, row.variant ? ` · ${row.variant}` : ""),
          (row.reasons || []).length ? el("div", { class: "why" }, row.reasons.join(". ")) : null,
          (row.caveats || []).length ? el("div", { class: "caveat" }, row.caveats.join(". ")) : null,
          row.rating ? el("div", { class: "caveat" }, `${row.rating}★` + (row.review_count ? ` from ${row.review_count.toLocaleString("en-IN")} ratings` : "")) : null),
        el("td", { class: "c-price" }, el("b", {}, inr(cheaper ? row.effective : row.price)),
          cheaper ? el("s", {}, inr(row.price)) : null,
          (row.applied || []).length && cheaper ? el("div", { class: "deal" }, row.applied.join("; ")) : null,
          row.unlock_hint ? el("div", { class: "deal" }, row.unlock_hint) : null,
          (row.possible || []).length ? el("div", { class: "deal" }, "With the right card: " + row.possible.join("; ")) : null),
        el("td", {}, el("div", { class: "pay" }, payTag("COD", row.payment.cod), payTag("Card", row.payment.card), payTag("UPI", row.payment.upi))),
        el("td", { class: "c-del" }, row.delivery || "Not shown"));
    });
    box.append(el("div", { class: "table-wrap" }, el("table", { class: "cmp" }, el("thead", {}, head), el("tbody", {}, body))));
  } else if (!r.error) {
    box.append(el("p", { class: "summary" }, "No store returned a matching product with a price on the page. The store labels above say why."));
  }
  const qa = (r.questions || []).filter((q) => q.answer);
  if (qa.length) box.append(el("div", { class: "answered" }, "Your answers: " + qa.map((q) => q.answer).join(", ")));
  const n = (r.stores || []).length;
  box.append(el("div", { class: "result-foot" },
    el("a", { href: r.report_url, target: "_blank", rel: "noopener" }, "Open the evidence report"),
    el("span", { class: "speed" }, r.search_s != null ? `${n} store${n === 1 ? "" : "s"} compared in ${Math.round(r.search_s)} s` : "")));
  thread.append(box);
  if (live) markRunDone(r);
  scrollDown();
}

// ---------- sending ----------
function finish() {
  waiting = false;
  sendBtn.disabled = false;
  stopClock();
}
function send(text) {
  text = (text ?? input.value).trim();
  if ((!text && !pendingImage) || waiting) return;
  const hadPhoto = !!pendingImage;
  addUser(text, pendingImage);
  wsSend({ type: "chat", chat_id: chatId, text, image: pendingImage });
  input.value = ""; autosize();
  clearAttachment();
  waiting = true; sendBtn.disabled = true;
  resetAgents(); startClock();
  setProgress(hadPhoto ? "Looking at your photo…" : "Reading your message…");
}
$("#composer").addEventListener("submit", (e) => { e.preventDefault(); send(); });
input.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); } });
function autosize() { input.style.height = "auto"; input.style.height = Math.min(input.scrollHeight, 160) + "px"; }
input.addEventListener("input", autosize);
document.querySelectorAll(".example").forEach((b) => b.addEventListener("click", () => send(b.textContent)));
$("#new-chat").addEventListener("click", newChat);

// ---------- photo attach (button, paste or drop) ----------
async function attachFile(file) {
  if (!file || !file.type.startsWith("image/")) { toast("Attach a JPG, PNG or WebP photo."); return; }
  const url = URL.createObjectURL(file);
  const img = new Image();
  img.src = url;
  await img.decode();
  const scale = Math.min(1, 1280 / Math.max(img.width, img.height));  // keep uploads small and fast
  const c = document.createElement("canvas");
  c.width = Math.round(img.width * scale); c.height = Math.round(img.height * scale);
  c.getContext("2d").drawImage(img, 0, 0, c.width, c.height);
  URL.revokeObjectURL(url);
  pendingImage = c.toDataURL("image/jpeg", 0.85);
  $("#attach-img").src = pendingImage;
  $("#attach-name").textContent = file.name || "Photo";
  $("#attach-preview").hidden = false;
  input.placeholder = "Add a note, or just press Search";
  input.focus();
}
function clearAttachment() {
  pendingImage = null; $("#attach-preview").hidden = true; $("#attach").value = "";
  input.placeholder = "Describe what you want, or attach a photo";
}
$("#attach").addEventListener("change", (e) => attachFile(e.target.files[0]));
$("#attach-remove").addEventListener("click", clearAttachment);
input.addEventListener("paste", (e) => {
  const f = [...(e.clipboardData?.files || [])].find((x) => x.type.startsWith("image/"));
  if (f) { e.preventDefault(); attachFile(f); }
});
const composer = $("#composer");
composer.addEventListener("dragover", (e) => { e.preventDefault(); composer.classList.add("dragging"); });
composer.addEventListener("dragleave", () => composer.classList.remove("dragging"));
composer.addEventListener("drop", (e) => { e.preventDefault(); composer.classList.remove("dragging"); attachFile(e.dataTransfer.files[0]); });

// ---------- agents panel ----------
const AGENTS = [
  ["Vision", "Identifies the product in a photo"],
  ["Router", "Reads your message and the chat"],
  ["Clarifier", "Asks only what changes the answer"],
  ["Query planner", "Writes the search and store filters"],
  ["Store discovery", "Picks the stores to check"],
  ["Store workers", "Read each store, in parallel"],
  ["Deals", "Works out what you'd really pay"],
  ["Trust", "Checks sellers and ratings"],
  ["Ranker", "Ranks and explains"],
  ["Preferences", "Remembers what you like"],
];
const nodes = {};
function resetAgents() {
  const list = $("#agent-list");
  list.replaceChildren();
  for (const [name, role] of AGENTS) {
    const n = el("li", { class: "agent idle" }, el("span", { class: "dot" }), el("span", { class: "name" }, name),
      el("span", { class: "time" }), el("span", { class: "last" }, role));
    if (name === "Store workers") n.append(el("ul", { class: "substores" }));
    nodes[name] = { el: n, start: null, stores: {} };
    list.append(n);
  }
  $("#log").replaceChildren(el("li", { class: "log-empty" }, "Agent steps show here while a search runs."));
}
function setNode(name, state, text) {
  const node = nodes[name]; if (!node) return;
  const now = performance.now();
  if (state === "running" && !node.start) node.start = now;
  node.el.className = "agent " + state;
  if (text) node.el.querySelector(".last").textContent = text;
  if ((state === "done" || state === "warn" || state === "error") && node.start) {
    node.el.querySelector(".time").textContent = ((now - node.start) / 1000).toFixed(1) + " s";
  }
}
function onEvent(e) {
  const elapsed = runStart ? ((performance.now() - runStart) / 1000).toFixed(1) : "";
  const log = $("#log");
  log.querySelector(".log-empty")?.remove();
  log.append(el("li", {}, el("span", {}, elapsed ? elapsed + "s" : ""), el("span", {}, el("b", {}, e.agent), " ", e.message)));
  const panel = $("#agents");  // follow the newest step unless the user scrolled up to read
  if (panel.scrollHeight - panel.scrollTop - panel.clientHeight < 160) panel.scrollTop = panel.scrollHeight;

  const st = { start: "running", waiting: "running", info: null, done: "done", ok: "done", warn: "warn", blocked: "warn", error: "error" }[e.status];
  if (e.agent.startsWith("Store worker · ")) {
    const store = e.agent.slice("Store worker · ".length);
    const w = nodes["Store workers"];
    setNode("Store workers", "running", "Reading stores…");
    let row = w.stores[store];
    if (!row) { row = el("li", {}, el("span", {}, store), el("span", {}, "reading")); w.stores[store] = row; w.el.querySelector(".substores").append(row); }
    if (e.status === "done") { row.className = "ok"; row.lastChild.textContent = e.message.replace(" verified listing(s)", " found"); }
    else if (["warn", "blocked", "error"].includes(e.status)) { row.className = e.status === "error" ? "error" : "warn"; row.lastChild.textContent = shortNote(e.message); }
    if (busyStores()) setProgress(`Reading ${store}…`);
    return;
  }
  if (e.agent === "Orchestrator") {
    if (e.message.includes("verified listings")) setNode("Store workers", "done", e.message);
    if (e.status === "error") setProgress("Something went wrong: " + e.message);
    return;
  }
  if (e.agent === "Test suite") return;
  if (st) setNode(e.agent, st, e.message);
  else if (nodes[e.agent]) nodes[e.agent].el.querySelector(".last").textContent = e.message;
  if (st === "running" && waiting) setProgress(`${e.agent}: ${e.message}`);
}
function busyStores() { return Object.values(nodes["Store workers"].stores).some((r) => !r.className); }
function shortNote(m) {
  if (/time budget/.test(m)) return "too slow, skipped";
  if (/location/.test(m)) return "needs location";
  if (/bot check|block/.test(m)) return "blocked";
  return m.length > 28 ? m.slice(0, 28) + "…" : m;
}
function markRunDone(r) {
  const t = r.timing || {};
  const clock = $("#run-clock");
  clock.classList.remove("live");
  clock.textContent = r.search_s != null ? `Results ${Math.round(r.search_s)} s after your answers` : "Done";
  if (t.planned !== undefined) nodes["Query planner"].el.querySelector(".time").textContent ||= `${t.planned} s`;
}
function startClock() {
  runStart = performance.now();
  const clock = $("#run-clock");
  clock.classList.add("live");
  clearInterval(clockTimer);
  clockTimer = setInterval(() => { clock.textContent = ((performance.now() - runStart) / 1000).toFixed(0) + " s"; }, 250);
}
function stopClock() {
  clearInterval(clockTimer);
  const clock = $("#run-clock");
  if (clock.classList.contains("live")) { clock.classList.remove("live"); clock.textContent = "Done"; }
}
$("#toggle-agents").addEventListener("click", () => $("#agents").classList.toggle("open"));
$("#toggle-chats").addEventListener("click", () => $("#chats").classList.toggle("open"));

// ---------- settings ----------
const dlg = $("#settings");
const form = $("#settings-form");
function renderPrefs(p) {
  $("#prefs-summary").textContent = p.summary || "Nothing yet. This fills in as you shop.";
  $("#prefs-facts").replaceChildren(...(p.facts || []).map((f) => el("li", {}, `${f.key}: ${f.value}`)));
}
$("#open-settings").addEventListener("click", async () => {
  try {
    const [profile, prefs] = await Promise.all([api("/api/profile"), api("/api/prefs")]);
    for (const k of ["name", "email", "phone", "pincode", "address"]) form.elements[k].value = profile[k] || "";
    form.elements.cards.value = (profile.cards || []).join(", ");
    renderPrefs(prefs);
  } catch (_) { toast("Couldn't load settings. Is the server running?"); return; }
  dlg.showModal();
});
$("#settings-save").addEventListener("click", async (e) => {
  e.preventDefault();
  if (!form.reportValidity()) return;
  const data = Object.fromEntries(["name", "email", "phone", "pincode", "address", "cards"].map((k) => [k, form.elements[k].value]));
  try { await api("/api/profile", { method: "PUT", body: JSON.stringify(data) }); }
  catch (_) { toast("Settings weren't saved. Check the server is running."); return; }
  dlg.close();
  toast("Settings saved");
});
$("#setup-locations").addEventListener("click", async (e) => {
  const b = e.currentTarget;
  b.disabled = true; b.textContent = "Opening Chrome…";
  try {
    const r = await fetch("/api/browser/setup", { method: "POST" });
    const body = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(body.detail || "Couldn't open Chrome.");
    toast("A Chrome window opened with the stores. Set your delivery pincode on each, then close it.");
  } catch (err) { toast(err.message || "Couldn't open Chrome."); }
  b.disabled = false; b.textContent = "Set delivery location on stores";
});
$("#prefs-clear").addEventListener("click", async () => {
  if (!confirm("Forget everything learned from your past chats? Your chats stay.")) return;
  renderPrefs(await api("/api/prefs", { method: "DELETE" }));
  toast("Learned preferences cleared");
});

// ---------- hosted preview (Vercel etc.): no agents server behind this page ----------
// A static host (e.g. Vercel) has no agents server behind it: /api/health won't answer there.
async function isHostedPreview() {
  if (new URLSearchParams(location.search).has("hosted")) return true;
  try {
    const r = await fetch("/api/health", { cache: "no-store" });
    return !(r.ok && (await r.json()).ok);
  } catch (_) { return true; }
}
function showHostedPreview() {
  $("#hosted-note").hidden = false;
  $("#browser-hint").remove();
  document.querySelector(".examples").hidden = true;
  input.disabled = true; sendBtn.disabled = true;
  input.placeholder = "Searches run on the team's laptop. See the note above.";
  $("#attach").disabled = true;
  $("#open-settings").hidden = true;
  $(".bar-right .conn#conn-server").hidden = true;
  $(".bar-right .conn#conn-browser").hidden = true;
  $("#chats-empty").textContent = "Chats are saved on the laptop running Alpaca.";
}

// ---------- start ----------
// Keep the frame pinned even if something tries to scroll it (focus jumps at high zoom).
for (const n of [document.documentElement, document.body, $(".layout"), $(".thread-wrap")]) {
  n.addEventListener("scroll", () => { n.scrollTop = 0; n.scrollLeft = 0; });
}
resetAgents();
autosize();
isHostedPreview().then((hosted) => {
  if (hosted) { showHostedPreview(); return; }
  connect();
  loadChats();
  const startChat = new URLSearchParams(location.search).get("chat");
  if (startChat) openChat(startChat);
});
