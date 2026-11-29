"""Per-run context: event stream to the side panel, evidence recording, token usage, browsing."""
from __future__ import annotations

import asyncio
import os
import time
from typing import Any, Awaitable, Callable, Optional

from .bridge import bridge
from .evidence import Recorder
from .local_browser import local_browser

# "local" (default): the server drives Chrome itself, so the website needs no extension.
# "extension": pages are read through the Chrome extension, one agent tab at a time.
BROWSER_MODE = os.getenv("AGENTX_BROWSER", "local")

EventSink = Callable[[dict], Awaitable[None]]

_CONTEXTS: dict[str, "RunContext"] = {}
_BROWSE_SLOTS = asyncio.Semaphore(1 if BROWSER_MODE == "extension" else int(os.getenv("AGENTX_TABS", "4")))


def browser():
    return bridge if BROWSER_MODE == "extension" else local_browser


class RunContext:
    def __init__(self, run_id: str, request: str, sink: Optional[EventSink] = None, record: bool = True):
        self.run_id = run_id
        self.request = request
        self.sink = sink
        self.recorder = Recorder(run_id) if record else None
        self.usage: dict[str, dict[str, int]] = {}
        self.started = time.time()
        self.qa: list[dict] = []  # questions asked + answers, for the report
        self.answered_at: float | None = None
        self.timing: dict[str, float | None] = {}  # phase -> seconds after the shopper's answers
        if record:
            _CONTEXTS[run_id] = self

    # ---- events ----
    async def emit(self, agent: str, status: str, message: str, data: Any = None) -> None:
        event = {"type": "event", "run_id": self.run_id, "agent": agent, "status": status,
                 "message": message, "data": data, "t": round(time.time() - self.started, 1)}
        if self.recorder:
            self.recorder.event(event)
        if self.sink:
            try:
                await self.sink(event)
            except Exception:
                pass  # a closed side panel must not kill the run

    def mark(self, phase: str) -> None:
        base = self.answered_at or self.started
        self.timing[phase] = round(time.time() - base, 1)

    # ---- usage ----
    def add_usage(self, agent: str, usage: Any) -> None:
        u = self.usage.setdefault(agent, {"input_tokens": 0, "output_tokens": 0, "calls": 0})
        u["input_tokens"] += (getattr(usage, "input_tokens", 0) or 0) + \
            (getattr(usage, "cache_read_input_tokens", 0) or 0) + \
            (getattr(usage, "cache_creation_input_tokens", 0) or 0)
        u["output_tokens"] += getattr(usage, "output_tokens", 0) or 0
        u["calls"] += 1

    def total_tokens(self) -> dict[str, int]:
        return {
            "input_tokens": sum(u["input_tokens"] for u in self.usage.values()),
            "output_tokens": sum(u["output_tokens"] for u in self.usage.values()),
        }

    # ---- browsing through the extension ----
    async def browse(self, url: str, label: str, timeout: float = 90) -> dict:
        # The extension has one agent tab, so pages are visited one at a time. Store workers still run
        # in parallel: while one page loads, other workers' Claude calls read pages already fetched.
        # Queuing here means the timeout covers only this page's visit, not the wait in line.
        async with _BROWSE_SLOTS:
            page = await browser().request("open_extract", timeout=timeout, url=url, screenshot=True)
        shot = page.pop("screenshot", None)
        page["screenshot"] = self.recorder.save_screenshot(shot, label) if shot else None
        return page


def get_ctx(run_id: str) -> RunContext:
    return _CONTEXTS[run_id]


def drop_ctx(run_id: str) -> None:
    _CONTEXTS.pop(run_id, None)
