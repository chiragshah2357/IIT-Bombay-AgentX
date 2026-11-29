"""Server side of ws/browser: send a browse command to the extension, await its reply."""
from __future__ import annotations

import asyncio
import itertools
import json
from typing import Any, Optional


class BridgeError(RuntimeError):
    pass


class Bridge:
    def __init__(self) -> None:
        self._socket: Optional[Any] = None
        self._pending: dict[str, asyncio.Future] = {}
        self._ids = itertools.count(1)
        self._send_lock = asyncio.Lock()

    @property
    def connected(self) -> bool:
        return self._socket is not None

    def attach(self, socket: Any) -> None:
        self._socket = socket

    def detach(self, socket: Any) -> None:
        if self._socket is not socket:
            return
        self._socket = None
        for fut in self._pending.values():
            if not fut.done():
                fut.set_exception(BridgeError("extension disconnected"))
        self._pending.clear()

    def handle_message(self, text: str) -> None:
        msg = json.loads(text)
        if msg.get("type") == "pong":
            return
        fut = self._pending.pop(str(msg.get("id")), None)
        if fut is None or fut.done():
            return
        if msg.get("ok"):
            fut.set_result(msg.get("data") or {})
        else:
            fut.set_exception(BridgeError(msg.get("error") or "browser command failed"))

    async def request(self, cmd: str, timeout: float = 60, **args: Any) -> dict:
        if self._socket is None:
            raise BridgeError("extension not connected — open Chrome with the Alpaca extension loaded")
        req_id = str(next(self._ids))
        fut: asyncio.Future = asyncio.get_running_loop().create_future()
        self._pending[req_id] = fut
        async with self._send_lock:
            await self._socket.send_text(json.dumps({"id": req_id, "cmd": cmd, **args}))
        try:
            return await asyncio.wait_for(fut, timeout)
        except asyncio.TimeoutError:
            raise BridgeError(f"browser command '{cmd}' timed out after {timeout:.0f}s") from None
        finally:
            self._pending.pop(req_id, None)


bridge = Bridge()
