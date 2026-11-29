import asyncio

from app import context, evidence


async def test_browse_reads_at_most_four_pages_at_once(monkeypatch, tmp_path):
    monkeypatch.setattr(evidence, "REPORTS_DIR", tmp_path)
    active, peak = 0, 0

    async def fake_request(cmd, timeout=60, url="", **_):
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        await asyncio.sleep(0.02)
        active -= 1
        return {"url": url, "text": "", "screenshot": None}

    monkeypatch.setattr(context.local_browser, "request", fake_request)
    ctx = context.RunContext("t-serial", "x")
    pages = await asyncio.gather(*(ctx.browse(f"https://s{i}.example", f"s{i}") for i in range(5)))
    assert peak == 4  # AGENTX_TABS default
    assert [p["url"] for p in pages] == [f"https://s{i}.example" for i in range(5)]
