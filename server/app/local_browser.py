"""Server-side browser: the server drives your installed Chrome itself (via Playwright), so the website
works without the extension.

- Own profile in data/browser-profile (separate from your normal Chrome), so a delivery location set once
  on each store is remembered.
- Starts minimized and reads several store pages at once. (Hidden "headless" mode is refused by some stores,
  e.g. Myntra; a normal, minimized window is not.)
- Same page reader as the extension (extension/content/extract.js), same output shape, so the agents
  don't care which browser fetched the page. Bot checks are reported as blocked, never bypassed.
"""
from __future__ import annotations

import asyncio
import base64
import os
from typing import Any

from .bridge import BridgeError
from .evidence import ROOT

EXTRACT_JS = (ROOT / "extension" / "content" / "extract.js").read_text(encoding="utf-8")
PROFILE_DIR = ROOT / "data" / "browser-profile"
READY_TIMEOUT_S = 9.0
SETUP_STORES = ["https://www.amazon.in/", "https://www.flipkart.com/", "https://www.bigbasket.com/",
                "https://www.jiomart.com/", "https://www.croma.com/"]

_READY_JS = """() => {
  const t = document.body ? document.body.innerText : "";
  if (/captcha|robot check|unusual traffic|access denied|verify you are human/i.test(t.slice(0, 3000))) return true;
  const n = (t.match(/₹\\s?\\d|Rs\\.?\\s?\\d/g) || []).length;
  return n >= 3 || (document.readyState === "complete" && n >= 1);
}"""


class LocalBrowser:
    def __init__(self) -> None:
        self._pw = None
        self._ctx = None
        self._lock = asyncio.Lock()
        self.minimized = os.getenv("AGENTX_SHOW_BROWSER", "0") != "1"
        self.last_error: str | None = None

    @property
    def connected(self) -> bool:  # same name as the extension bridge, for status reporting
        return self.last_error is None

    async def _context(self):
        async with self._lock:
            if self._ctx is not None:
                return self._ctx
            try:
                from playwright.async_api import async_playwright
                if self._pw is None:
                    self._pw = await async_playwright().start()
                PROFILE_DIR.mkdir(parents=True, exist_ok=True)
                self._ctx = await self._pw.chromium.launch_persistent_context(
                    str(PROFILE_DIR), channel="chrome", headless=False,
                    args=["--start-minimized"] if self.minimized else [],
                    viewport={"width": 1366, "height": 900}, locale="en-IN",
                )
                self._ctx.on("close", lambda *_: setattr(self, "_ctx", None))
                self.last_error = None
            except Exception as e:
                self.last_error = f"couldn't start Chrome: {e}"
                raise BridgeError(self.last_error) from e
            return self._ctx

    async def request(self, cmd: str, timeout: float = 60, **args: Any) -> dict:
        if cmd != "open_extract":
            raise BridgeError(f"unknown command {cmd}")
        try:
            return await asyncio.wait_for(self._visit(args["url"], args.get("screenshot", True)), timeout)
        except asyncio.TimeoutError:
            raise BridgeError(f"page took longer than {timeout:.0f}s: {args['url']}") from None

    async def _visit(self, url: str, want_shot: bool) -> dict:
        ctx = await self._context()
        page = await ctx.new_page()
        try:
            try:
                await page.goto(url, wait_until="domcontentloaded", timeout=20000)
            except Exception as e:
                raise BridgeError(f"couldn't open the page ({str(e).splitlines()[0][:120]})") from e
            # Read as soon as prices have rendered, not when every ad has loaded.
            loop = asyncio.get_running_loop()
            end = loop.time() + READY_TIMEOUT_S
            while loop.time() < end:
                try:
                    if await page.evaluate(_READY_JS):
                        break
                except Exception:
                    pass  # page swapped mid-check: try again
                await asyncio.sleep(0.3)
            await asyncio.sleep(0.3)
            data = None
            for attempt in range(3):  # some stores redirect right after rendering
                try:
                    data = await page.evaluate(EXTRACT_JS + "\n;window.__agentxExtract()")
                    break
                except Exception:
                    if attempt == 2:
                        raise
                    await asyncio.sleep(0.9)
            if want_shot:
                try:
                    shot = await page.screenshot(type="jpeg", quality=55)
                    data["screenshot"] = "data:image/jpeg;base64," + base64.b64encode(shot).decode()
                except Exception as e:
                    data["screenshot_error"] = str(e)
            return data
        finally:
            await page.close()

    async def open_setup(self) -> None:
        """Open the stores in a visible window so the shopper can set a delivery location once."""
        ctx = await self._context()
        pages = []
        for url in SETUP_STORES:
            p = await ctx.new_page()
            pages.append(p)
            try:
                await p.goto(url, wait_until="domcontentloaded", timeout=20000)
            except Exception:
                pass
        try:  # un-minimize so the shopper actually sees the window
            cdp = await ctx.new_cdp_session(pages[0])
            win = await cdp.send("Browser.getWindowForTarget")
            await cdp.send("Browser.setWindowBounds", {"windowId": win["windowId"], "bounds": {"windowState": "normal"}})
            await pages[0].bring_to_front()
        except Exception:
            pass

    async def close(self) -> None:
        if self._ctx is not None:
            await self._ctx.close()
        if self._pw is not None:
            await self._pw.stop()
        self._ctx = self._pw = None


local_browser = LocalBrowser()
