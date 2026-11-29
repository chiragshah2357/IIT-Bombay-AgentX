"""Website chat: one shopper message in, the right agents run, everything is saved to the chat.

message (+ optional photo)
  → Vision agent (photo → product description)
  → Router agent (search / refine / answer / chat)
  → search or refine: the full shopping pipeline, with the shopper's saved details, learned preferences
    and the conversation passed in as context (fewer questions, saved cards apply their bank offers)
  → Preference agent updates what we know about the shopper (in the background)
"""
from __future__ import annotations

import asyncio
import time
from typing import Any, Awaitable, Callable

from . import memory
from .agents import preferences, router, vision
from .context import RunContext
from .llm import LLMError
from .runner import run_shopping

Send = Callable[[dict], Awaitable[None]]
AskFn = Callable[[str, list[dict]], Awaitable[dict[str, str]]]


def profile_note(profile: dict, prefs: dict) -> str:
    """What the agents may assume about this shopper (saved settings + learned preferences)."""
    lines = []
    if profile.get("pincode"):
        lines.append(f"Saved delivery pincode: {profile['pincode']}" +
                     (f" ({profile['address']})" if profile.get("address") else ""))
    if profile.get("cards"):
        lines.append("Saved cards (bank offers apply): " + ", ".join(profile["cards"]))
    if prefs.get("summary"):
        lines.append("Learned from past chats: " + prefs["summary"])
    for f in prefs.get("facts", [])[:12]:
        lines.append(f"- {f.get('key')}: {f.get('value')}")
    return "\n".join(lines)


def public_result(res: dict, base_url: str) -> dict:
    return {"run_id": res["run_id"], "error": res["error"], "rows": res["rows"], "summary": res["summary"],
            "stores": res["stores"], "usage": res["usage"], "duration_s": res["duration_s"],
            "search_s": res["search_s"], "timing": res["timing"], "questions": res["questions"],
            "report_url": base_url + res["report_url"]}


async def handle_message(chat_id: str | None, text: str, image_data_url: str | None, send: Send, ask: AskFn,
                         run_lock: asyncio.Lock, base_url: str) -> None:
    text = (text or "").strip()
    chat = memory.load_chat(chat_id) if chat_id else None
    if chat is None:
        chat = memory.new_chat()
        await send({"type": "chat_created", "chat": {"id": chat["id"], "title": chat["title"]}})
    profile, prefs = memory.load_profile(), memory.load_prefs()
    note = profile_note(profile, prefs)
    helper = RunContext(f"{chat['id']}-{int(time.time())}", text, sink=send, record=False)
    history = list(chat["messages"])

    # 1. Photo → product description
    image_url, photo = None, None
    if image_data_url:
        try:
            image_url, media, b64 = memory.save_image(image_data_url)
        except ValueError as e:
            await send({"type": "reply", "chat_id": chat["id"], "text": str(e)})
            return
        memory.add_message(chat, {"role": "user", "text": text, "image": image_url})
        await helper.emit("Vision", "start", "identifying the product in your photo")
        try:
            guess = await vision.run(helper, media, b64, text)
        except LLMError as e:
            await helper.emit("Vision", "error", str(e))
            await _reply(chat, send, "I couldn't read that photo. Try another one, or describe the product.")
            return
        if not guess.is_product:
            await helper.emit("Vision", "done", "no product found in the photo")
            await _reply(chat, send, "I couldn't see a product in that photo. Try a clearer shot of the item, "
                                     "or tell me what it is.")
            return
        photo = f"{guess.description} (confidence: {guess.confidence})" + (f"; unsure: {guess.notes}" if guess.notes else "")
        await helper.emit("Vision", "done", f"{guess.description} · {guess.confidence} confidence")
    else:
        memory.add_message(chat, {"role": "user", "text": text})

    # 2. Route
    await helper.emit("Router", "start", "reading the conversation")
    try:
        decision = await router.run(helper, history, text, photo, note)
    except LLMError as e:
        await helper.emit("Router", "error", str(e))
        await _reply(chat, send, "Something went wrong reading your message. Send it again.")
        return
    if chat["title"] == "New chat" and decision.title:
        chat["title"] = decision.title[:60]
        memory.save_chat(chat)
        await send({"type": "chat_renamed", "chat": {"id": chat["id"], "title": chat["title"]}})
    labels = {"search": "new search", "refine": "refining the last search", "answer": "answering from the results",
              "chat": "chatting"}
    await helper.emit("Router", "done", labels[decision.action])

    if decision.action in ("answer", "chat") or not decision.search_request.strip():
        await _reply(chat, send, decision.reply or "Tell me what you'd like to buy.")
        return

    # 3. Shop
    if run_lock.locked():
        await _reply(chat, send, "Another search is still running. Try again when it finishes.")
        return
    context = note
    convo = router._transcript(history, limit=8)
    if convo != "(new chat)":
        context += f"\n\nThis conversation so far:\n{convo}"
    if decision.action == "refine":
        context += "\n\nThis is a refinement of the previous search: ask no questions."
    if photo:
        context += f"\n\nThe shopper attached a photo of: {photo}. Find this exact product, or the closest matches."
    async with run_lock:
        await send({"type": "busy", "busy": True})
        res = await run_shopping(decision.search_request, ask, send, context=context,
                                 banks=profile.get("cards") or None)
        await send({"type": "busy", "busy": False})
    result = public_result(res, base_url)
    memory.add_message(chat, {"role": "assistant", "kind": "result", "request": decision.search_request,
                              "action": decision.action, "text": res["summary"], "result": result})
    await send({"type": "result", "chat_id": chat["id"], "request": decision.search_request, **result})

    # 4. Learn from this chat (doesn't hold up the answer)
    asyncio.create_task(_learn(chat["id"], send))


async def _reply(chat: dict, send: Send, text: str) -> None:
    memory.add_message(chat, {"role": "assistant", "kind": "reply", "text": text})
    await send({"type": "reply", "chat_id": chat["id"], "text": text})


async def _learn(chat_id: str, send: Send) -> None:
    chat = memory.load_chat(chat_id)
    if not chat:
        return
    ctx = RunContext(f"{chat_id}-prefs-{int(time.time())}", "", sink=send, record=False)
    await ctx.emit("Preferences", "start", "updating what I know about you")
    try:
        learned = await preferences.run(ctx, memory.load_prefs(), chat["messages"])
    except LLMError as e:
        await ctx.emit("Preferences", "error", str(e))
        return
    saved: dict[str, Any] = memory.save_prefs({"summary": learned.summary,
                                               "facts": [f.model_dump() for f in learned.facts]})
    await ctx.emit("Preferences", "done", saved["summary"] or "nothing new")
    await send({"type": "prefs", "prefs": saved})
