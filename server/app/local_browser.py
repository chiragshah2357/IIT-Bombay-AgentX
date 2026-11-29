"""Server-side browser: the server drives your installed Chrome itself (via Playwright), so the website
works without the extension.

- Own profile in data/browser-profile (separate from your normal Chrome), so a delivery location set once
  on each store is remembered.
- Opens its window off-screen, so nobody using the computer sees it, and reads several store pages at once.
  (Hidden "headless" mode is refused by some stores, e.g. Myntra; a normal window that is simply placed off-screen
  is not.) AGENTX_SHOW_BROWSER=1 shows the window instead, e.g. to watch it work.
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
# Chrome is kept between searches so follow-ups start fast, then closed once nothing has been read for this long,
# so no window or tab is left behind.
IDLE_CLOSE_S = float(os.getenv("AGENTX_BROWSER_IDLE_S", "30"))
OFFSCREEN_ARGS = ["--window-position=-32000,-32000", "--window-size=1366,900"]
# In a cloud container: Chrome runs on a virtual screen (Xvfb, see the Dockerfile) and needs these extra args.
CHROME_CHANNEL = os.getenv("AGENTX_CHROME_CHANNEL", "chrome")
EXTRA_ARGS = os.getenv("AGENTX_CHROME_ARGS", "").split()
SETUP_WINDOW = os.getenv("AGENTX_SETUP_WINDOW", "1") == "1"  # 0 on a server: nobody can see its screen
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
        self.offscreen = os.getenv("AGENTX_SHOW_BROWSER", "0") != "1"
        self.last_error: str | None = None
        self._active = 0           # pages being read right now
        self._idle_task: asyncio.Task | None = None
        self._setup_open = False   # the shopper is setting delivery locations: never auto-close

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
                    str(PROFILE_DIR), channel=CHROME_CHANNEL, headless=False,
                    args=(OFFSCREEN_ARGS if self.offscreen else []) + EXTRA_ARGS,
                    viewport={"width": 1366, "height": 900}, locale="en-IN",
                )
                self._ctx.on("close", lambda *_: self._on_closed())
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

    def _on_closed(self) -> None:
        self._ctx = None
        self._setup_open = False

    def _began(self) -> None:
        self._active += 1
        if self._idle_task:
            self._idle_task.cancel()
            self._idle_task = None

    def _finished(self) -> None:
        self._active = max(0, self._active - 1)
        if self._active == 0 and not self._setup_open:
            self._idle_task = asyncio.get_running_loop().create_task(self._close_when_idle())

    async def _close_when_idle(self) -> None:
        try:
            await asyncio.sleep(IDLE_CLOSE_S)
        except asyncio.CancelledError:
            return
        async with self._lock:
            if self._active or self._setup_open or self._ctx is None:
                return
            ctx, self._ctx = self._ctx, None
            try:
                await ctx.close()  # closes the Chrome window and its tabs
            except Exception:
                pass

    async def _visit(self, url: str, want_shot: bool) -> dict:
        self._began()
        try:
            return await self._read(url, want_shot)
        finally:
            self._finished()

    async def _read(self, url: str, want_shot: bool) -> dict:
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
            try:
                await page.close()
            except Exception:
                pass

    async def open_setup(self) -> None:
        """Open the stores in a visible window so the shopper can set a delivery location once.
        The window stays open until the shopper closes it."""
        if not SETUP_WINDOW:
            raise BridgeError("Store locations can only be set when Alpaca runs on your own computer: on a hosted "
                              "server its Chrome window isn't visible to you.")
        if self._idle_task:
            self._idle_task.cancel()
            self._idle_task = None
        ctx = await self._context()
        self._setup_open = True
        pages = []
        for url in SETUP_STORES:
            p = await ctx.new_page()
            pages.append(p)
            try:
                await p.goto(url, wait_until="domcontentloaded", timeout=20000)
            except Exception:
                pass
        try:  # bring the off-screen window onto the screen so the shopper can use it
            cdp = await ctx.new_cdp_session(pages[0])
            win = await cdp.send("Browser.getWindowForTarget")
            await cdp.send("Browser.setWindowBounds", {"windowId": win["windowId"], "bounds": {"windowState": "normal"}})
            await cdp.send("Browser.setWindowBounds", {"windowId": win["windowId"],
                                                       "bounds": {"left": 80, "top": 60, "width": 1280, "height": 860}})
            await pages[0].bring_to_front()
        except Exception:
            pass

    async def window_bounds(self) -> dict:
        """Where the agents' Chrome window is on screen (for checks)."""
        ctx = await self._context()
        page = ctx.pages[0] if ctx.pages else await ctx.new_page()
        cdp = await ctx.new_cdp_session(page)
        win = await cdp.send("Browser.getWindowForTarget")
        return (await cdp.send("Browser.getWindowBounds", {"windowId": win["windowId"]}))["bounds"]

    async def close(self) -> None:
        if self._ctx is not None:
            await self._ctx.close()
        if self._pw is not None:
            await self._pw.stop()
        self._ctx = self._pw = None


local_browser = LocalBrowser()
