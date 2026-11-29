"""Website chat flow with fake agents: routing, saved history, context passed to the search, image path."""
import asyncio
import base64

import pytest

from app import chat, memory
from app.agents.router import RouteDecision
from app.agents.vision import ProductGuess


@pytest.fixture
def env(monkeypatch, tmp_path):
    monkeypatch.setattr(memory, "DATA_DIR", tmp_path)
    memory.save_profile({"pincode": "400057", "address": "Vile Parle East", "cards": ["HDFC"]})
    memory.save_prefs({"summary": "Prefers Nike, shoe size UK 8.", "facts": [{"key": "shoe size", "value": "UK 8"}]})
    calls = {"route": [], "shop": [], "learned": 0}

    async def fake_route(ctx, messages, text, photo, note):
        calls["route"].append({"history": len(messages), "text": text, "photo": photo, "note": note})
        if "which" in text:
            return RouteDecision(action="answer", search_request="", reply="#1 has COD.", title="")
        if "cheaper" in text:
            return RouteDecision(action="refine", search_request="Nike running shoes under ₹3,000", reply="",
                                 title="")
        return RouteDecision(action="search", search_request=text or "find this", reply="", title="Nike running shoes")

    async def fake_shop(request, ask, sink, run_id=None, context="", banks=None):
        calls["shop"].append({"request": request, "context": context, "banks": banks})
        return {"run_id": "r1", "error": None, "rows": [{"rank": 1, "store": "Amazon", "title": "Pegasus", "price": 3426}],
                "summary": "Amazon is cheapest.", "stores": [], "usage": {}, "duration_s": 30, "search_s": 28,
                "timing": {}, "questions": [], "report_url": "/reports/r1/report.html"}

    async def fake_learn(ctx, previous, messages):
        calls["learned"] += 1
        from app.agents.preferences import LearnedPrefs
        return LearnedPrefs(facts=[], summary="Likes Nike.")

    async def fake_vision(ctx, media, b64, text):
        return ProductGuess(is_product=True, description="Nike Pegasus 41, white", brand="Nike",
                            product_type="running shoes", confidence="high", notes="")

    monkeypatch.setattr(chat.router, "run", fake_route)
    monkeypatch.setattr(chat, "run_shopping", fake_shop)
    monkeypatch.setattr(chat.preferences, "run", fake_learn)
    monkeypatch.setattr(chat.vision, "run", fake_vision)
    return calls


async def _send_collect(sent):
    async def send(msg):
        sent.append(msg)
    return send


async def no_ask(run_id, questions):
    return {}


async def test_search_then_follow_ups_share_one_chat(env):
    sent = []
    send = await _send_collect(sent)
    lock = asyncio.Lock()
    await chat.handle_message(None, "Nike running shoes", None, send, no_ask, lock, "http://x")
    chat_id = next(m for m in sent if m["type"] == "chat_created")["chat"]["id"]
    assert any(m["type"] == "chat_renamed" and m["chat"]["title"] == "Nike running shoes" for m in sent)

    first = env["shop"][0]
    assert "400057" in first["context"] and "Prefers Nike" in first["context"]  # saved details + learned prefs
    assert first["banks"] == ["HDFC"]  # saved cards apply bank offers

    await chat.handle_message(chat_id, "which one has COD?", None, send, no_ask, lock, "http://x")
    assert sent[-1] == {"type": "reply", "chat_id": chat_id, "text": "#1 has COD."}
    assert len(env["shop"]) == 1  # answering doesn't search again

    await chat.handle_message(chat_id, "show me cheaper ones", None, send, no_ask, lock, "http://x")
    refine = env["shop"][1]
    assert refine["request"] == "Nike running shoes under ₹3,000"
    assert "ask no questions" in refine["context"] and "Pegasus" in refine["context"]  # remembers the chat
    assert env["route"][-1]["history"] == 4  # router saw the whole conversation

    saved = memory.load_chat(chat_id)
    assert [m["role"] for m in saved["messages"]] == ["user", "assistant", "user", "assistant", "user", "assistant"]
    await asyncio.sleep(0)  # let the background preference update run
    await asyncio.sleep(0.05)
    assert env["learned"] >= 1 and memory.load_prefs()["summary"] == "Likes Nike."


async def test_photo_is_identified_and_searched(env):
    sent = []
    send = await _send_collect(sent)
    img = "data:image/png;base64," + base64.b64encode(b"\x89PNG fake").decode()
    await chat.handle_message(None, "find this", img, send, no_ask, asyncio.Lock(), "http://x")
    assert env["route"][0]["photo"].startswith("Nike Pegasus 41")
    assert "attached a photo of: Nike Pegasus 41" in env["shop"][0]["context"]
    chat_id = next(m for m in sent if m["type"] == "chat_created")["chat"]["id"]
    assert memory.load_chat(chat_id)["messages"][0]["image"].startswith("/images/")


async def test_busy_search_is_refused_politely(env):
    sent = []
    send = await _send_collect(sent)
    lock = asyncio.Lock()
    await lock.acquire()
    await chat.handle_message(None, "Nike running shoes", None, send, no_ask, lock, "http://x")
    assert sent[-1]["type"] == "reply" and "still running" in sent[-1]["text"]
    assert env["shop"] == []
