import asyncio
import json

import pytest

from app.bridge import Bridge, BridgeError


class FakeSocket:
    def __init__(self):
        self.sent = []

    async def send_text(self, text):
        self.sent.append(json.loads(text))


@pytest.mark.asyncio
async def test_request_resolves_by_id():
    bridge = Bridge()
    sock = FakeSocket()
    bridge.attach(sock)

    async def reply_later():
        await asyncio.sleep(0.01)
        msg = sock.sent[-1]
        bridge.handle_message(json.dumps({"id": msg["id"], "ok": True, "data": {"title": "hi"}}))

    asyncio.create_task(reply_later())
    data = await bridge.request("open_extract", timeout=2, url="https://example.com")
    assert data == {"title": "hi"}
    assert sock.sent[-1]["cmd"] == "open_extract"
    assert sock.sent[-1]["url"] == "https://example.com"


@pytest.mark.asyncio
async def test_error_reply_raises():
    bridge = Bridge()
    sock = FakeSocket()
    bridge.attach(sock)

    async def reply_later():
        await asyncio.sleep(0.01)
        bridge.handle_message(json.dumps({"id": sock.sent[-1]["id"], "ok": False, "error": "tab crashed"}))

    asyncio.create_task(reply_later())
    with pytest.raises(BridgeError, match="tab crashed"):
        await bridge.request("open_extract", timeout=2, url="https://example.com")


@pytest.mark.asyncio
async def test_timeout_raises():
    bridge = Bridge()
    bridge.attach(FakeSocket())
    with pytest.raises(BridgeError, match="timed out"):
        await bridge.request("open_extract", timeout=0.05, url="https://example.com")


@pytest.mark.asyncio
async def test_not_connected_raises():
    with pytest.raises(BridgeError, match="not connected"):
        await Bridge().request("open_extract", timeout=1, url="https://example.com")


@pytest.mark.asyncio
async def test_disconnect_fails_pending():
    bridge = Bridge()
    sock = FakeSocket()
    bridge.attach(sock)
    task = asyncio.create_task(bridge.request("open_extract", timeout=5, url="https://example.com"))
    await asyncio.sleep(0.01)
    bridge.detach(sock)
    with pytest.raises(BridgeError, match="disconnected"):
        await task
