// Injected into store pages by background.js. Read-only: collects what the agents need, changes nothing.
window.__agentxExtract = async function () {
  // One quick scroll so lazy-loaded result cards render (the top 3 are usually already on screen).
  window.scrollBy(0, window.innerHeight * 2);
  await new Promise((r) => setTimeout(r, 250));
  window.scrollTo(0, 0);
  await new Promise((r) => setTimeout(r, 100));

  const text = (document.body ? document.body.innerText : "").replace(/\n{3,}/g, "\n\n").slice(0, 150000);

  const jsonld = [];
  document.querySelectorAll('script[type="application/ld+json"]').forEach((s) => {
    try { jsonld.push(JSON.parse(s.textContent)); } catch (_) {}
  });

  const meta = {};
  document.querySelectorAll("meta[property], meta[name], meta[itemprop]").forEach((m) => {
    const k = m.getAttribute("property") || m.getAttribute("name") || m.getAttribute("itemprop");
    if (k && /price|currency|availability|brand|product|og:title|og:url/i.test(k)) meta[k] = m.content;
  });
  document.querySelectorAll("[itemprop=price]").forEach((el, i) => {
    meta[`itemprop:price:${i}`] = el.getAttribute("content") || el.textContent.trim();
  });

  const seen = new Set();
  const links = [];
  for (const a of document.querySelectorAll("a[href]")) {
    const href = a.href;
    if (!/^https?:/.test(href) || seen.has(href)) continue;
    const img = a.querySelector("img[alt]");
    const label = (a.innerText || a.getAttribute("aria-label") || a.title || (img && img.alt) || "")
      .replace(/\s+/g, " ").trim();
    if (!label) continue;
    seen.add(href);
    links.push({ text: label.slice(0, 200), href });
    if (links.length >= 600) break;
  }

  const probe = (document.title + "\n" + text.slice(0, 4000)).toLowerCase();
  const m = probe.match(/captcha|robot check|are you a human|unusual traffic|access denied|verify you are human|enter the characters you see/);

  // Location walls: the page wants a pincode / location before it shows products and prices.
  const prices = (text.match(/₹\s?\d|Rs\.?\s?\d/g) || []).length;
  const loc = probe.match(/select (your )?(delivery )?location|enter (your )?(delivery )?pincode|detect my location|choose (your )?location|set (your )?delivery location|change location to see/);

  return { url: location.href, title: document.title, text, jsonld: jsonld.slice(0, 10), meta, links,
           blocked: m ? m[0] : null, needs_location: loc && prices < 3 ? loc[0] : null };
};
