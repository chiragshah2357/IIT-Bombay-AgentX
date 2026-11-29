"""The agents' Chrome closes once nothing has been read for a while, but never during location setup."""
import asyncio

from app import local_browser as lb


class FakeCtx:
    def __init__(self):
        self.closed = False

    async def close(self):
        self.closed = True


async def test_closes_after_idle(monkeypatch):
    monkeypatch.setattr(lb, "IDLE_CLOSE_S", 0.05)
    b = lb.LocalBrowser()
    ctx = b._ctx = FakeCtx()
    b._began(); b._finished()
    await asyncio.sleep(0.1)
    assert ctx.closed and b._ctx is None


async def test_new_page_cancels_the_close(monkeypatch):
    monkeypatch.setattr(lb, "IDLE_CLOSE_S", 0.05)
    b = lb.LocalBrowser()
    ctx = b._ctx = FakeCtx()
    b._began(); b._finished()
    b._began()  # another store page starts before the idle time is up
    await asyncio.sleep(0.1)
    assert not ctx.closed
    b._finished()
    await asyncio.sleep(0.1)
    assert ctx.closed


async def test_never_closes_while_location_setup_is_open(monkeypatch):
    monkeypatch.setattr(lb, "IDLE_CLOSE_S", 0.05)
    b = lb.LocalBrowser()
    ctx = b._ctx = FakeCtx()
    b._setup_open = True
    b._began(); b._finished()
    await asyncio.sleep(0.1)
    assert not ctx.closed
