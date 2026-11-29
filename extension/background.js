// Alpaca — background service worker.
// Holds the ws/browser connection to the local server and executes browse commands
// in a separate, unfocused "agent window" so the user's own tabs are never touched.

const SERVER = "ws://localhost:8000/ws/browser";
const READY_TIMEOUT_MS = 9000;   // give up waiting and read whatever has rendered
const READY_POLL_MS = 300;
const SETTLE_MS = 400;           // after prices appear, let the rest of the cards paint

let ws = null;
let agentWindowId = null;

chrome.sidePanel.setPanelBehavior({ openPanelOnActionClick: true }).catch(() => {});

// ---------- connection ----------
function connect() {
  if (ws && (ws.readyState === WebSocket.OPEN || ws.readyState === WebSocket.CONNECTING)) return;
  ws = new WebSocket(SERVER);
  ws.onmessage = (ev) => handle(JSON.parse(ev.data));
  ws.onclose = () => { ws = null; setTimeout(connect, 3000); };
  ws.onerror = () => { try { ws.close(); } catch (_) {} };
}

function send(msg) {
  if (ws && ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify(msg));
}

// MV3 workers sleep when idle; traffic every 20 s keeps the socket (and the worker) alive.
setInterval(() => send({ type: "ping" }), 20000);
chrome.runtime.onStartup.addListener(connect);
chrome.runtime.onInstalled.addListener(connect);
chrome.runtime.onMessage.addListener((msg, _sender, reply) => {
  if (msg && msg.type === "wake") { connect(); reply({ connected: !!ws && ws.readyState === WebSocket.OPEN }); }
});
connect();

// ---------- commands ----------
async function handle(msg) {
  if (!msg || !msg.cmd) return;
  try {
    if (msg.cmd === "open_extract") {
      const data = await openExtract(msg.url, msg.screenshot !== false);
      send({ id: msg.id, ok: true, data });
    } else {
      send({ id: msg.id, ok: false, error: `unknown command ${msg.cmd}` });
    }
  } catch (e) {
    send({ id: msg.id, ok: false, error: String(e && e.message ? e.message : e) });
  }
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// One agent window with ONE reused tab. Pages are visited one at a time (queued),
// so the user only ever sees a single tab moving from store to store.
let agentTabId = null;
let browseQueue = Promise.resolve();

async function ensureAgentTab() {
  if (agentWindowId !== null && agentTabId !== null) {
    try { await chrome.tabs.get(agentTabId); return { windowId: agentWindowId, tabId: agentTabId }; } catch (_) {}
  }
  if (agentWindowId !== null) {
    try {
      await chrome.windows.get(agentWindowId);
      const tab = await chrome.tabs.create({ windowId: agentWindowId, url: "about:blank", active: true });
      agentTabId = tab.id;
      return { windowId: agentWindowId, tabId: agentTabId };
    } catch (_) { agentWindowId = null; }
  }
  const win = await chrome.windows.create({
    url: "about:blank", focused: false, type: "normal", width: 1280, height: 900, left: 40, top: 40,
  });
  agentWindowId = win.id;
  agentTabId = win.tabs[0].id;
  return { windowId: agentWindowId, tabId: agentTabId };
}

// Pages are read as soon as they show prices, not when every ad and tracker has finished loading.
// Navigation starts, then we poll the page: ready = at least 3 "₹"/"Rs." on screen (results or a
// product price have rendered), or the load finished, or a block page appeared, or 9 s passed.
async function navigateAndWaitForPrices(tabId, url) {
  await chrome.tabs.update(tabId, { url, active: true });
  const started = Date.now();
  await sleep(500); // let the old page unload so we don't read it by mistake
  while (Date.now() - started < READY_TIMEOUT_MS) {
    try {
      const [{ result }] = await chrome.scripting.executeScript({
        target: { tabId },
        func: () => {
          if (location.href === "about:blank" || document.readyState === "loading" && !document.body) return "wait";
          const t = (document.body ? document.body.innerText : "");
          if (/captcha|robot check|unusual traffic|access denied|verify you are human/i.test(t.slice(0, 3000))) return "ready";
          const prices = (t.match(/₹|Rs\.?\s?\d/g) || []).length;
          return prices >= 3 || document.readyState === "complete" && prices >= 1 ? "ready" : "wait";
        },
      });
      if (result === "ready") break;
    } catch (_) { /* page mid-navigation: try again */ }
    await sleep(READY_POLL_MS);
  }
  await sleep(SETTLE_MS);
}

async function visit(url, wantScreenshot) {
  const { windowId, tabId } = await ensureAgentTab();
  await navigateAndWaitForPrices(tabId, url);
  // Some stores (e.g. Flipkart) redirect or swap the page right after it renders, which kills the
  // injected script ("Frame with ID 0 was removed"). Wait for the new page and read again, up to 3 tries.
  let result = null;
  for (let attempt = 1; attempt <= 3 && !result; attempt++) {
    try {
      await chrome.scripting.executeScript({ target: { tabId }, files: ["content/extract.js"] });
      [{ result }] = await chrome.scripting.executeScript({ target: { tabId }, func: () => window.__agentxExtract() });
    } catch (e) {
      if (attempt === 3) throw e;
      await sleep(900);
    }
  }
  let screenshot = null;
  if (wantScreenshot) {
    try {
      screenshot = await chrome.tabs.captureVisibleTab(windowId, { format: "jpeg", quality: 55 });
    } catch (e) { result.screenshot_error = String(e); }
  }
  return { ...result, screenshot };
}

function openExtract(url, wantScreenshot) {
  const job = browseQueue.then(() => visit(url, wantScreenshot));
  browseQueue = job.catch(() => {});
  return job;
}
