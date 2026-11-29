"""FastAPI server: ws/browser (extension), ws/ui (side panel), test-suite trigger, report files.

Run:  uvicorn app.main:app --port 8000   (from the server/ folder)
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
from pathlib import Path


def _load_dotenv() -> None:
    """Read server/.env, then the project-root .env (KEY=value lines), without overriding variables already set."""
    here = Path(__file__).resolve()
    for env in (here.parents[1] / ".env", here.parents[2] / ".env"):
        if not env.exists():
            continue
        for line in env.read_text(encoding="utf-8-sig").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                if v.strip():
                    os.environ.setdefault(k.strip(), v.strip().strip('"'))


_load_dotenv()

from fastapi import Body, FastAPI, HTTPException, WebSocket, WebSocketDisconnect  # noqa: E402
from fastapi.responses import FileResponse  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402

from .bridge import BridgeError, bridge  # noqa: E402
from .context import BROWSER_MODE, browser  # noqa: E402
from .local_browser import local_browser  # noqa: E402

if not (os.getenv("ANTHROPIC_API_KEY") or os.getenv("ANTHROPIC_AUTH_TOKEN")):
    logging.getLogger("uvicorn.error").warning(
        "ANTHROPIC_API_KEY is not set: put it in server/.env or your environment, or every run will fail.")
from . import memory  # noqa: E402
from .chat import handle_message  # noqa: E402
from .evidence import REPORTS_DIR, ROOT  # noqa: E402
from .runner import run_shopping  # noqa: E402

WEB_DIR = ROOT / "web"

BASE_URL = os.getenv("AGENTX_BASE_URL", "http://localhost:8000")

app = FastAPI(title="Alpaca")
REPORTS_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/reports", StaticFiles(directory=REPORTS_DIR, html=True), name="reports")
app.mount("/static", StaticFiles(directory=WEB_DIR), name="static")
app.mount("/images", StaticFiles(directory=memory._dir("images")), name="images")


# ---------- website ----------
@app.get("/")
async def landing():
    return FileResponse(WEB_DIR / "index.html")


@app.get("/app")
async def app_page():
    return FileResponse(WEB_DIR / "app.html")


@app.get("/api/profile")
async def get_profile():
    return memory.load_profile()


@app.put("/api/profile")
async def put_profile(data: dict = Body(...)):
    return memory.save_profile(data)


@app.get("/api/prefs")
async def get_prefs():
    return memory.load_prefs()


@app.delete("/api/prefs")
async def delete_prefs():
    return memory.clear_prefs()


@app.get("/api/chats")
async def get_chats():
    return memory.list_chats()


@app.get("/api/chats/{chat_id}")
async def get_chat(chat_id: str):
    chat = memory.load_chat(chat_id)
    if chat is None:
        raise HTTPException(404, "chat not found")
    return chat


@app.delete("/api/chats/{chat_id}")
async def delete_chat(chat_id: str):
    return {"deleted": memory.delete_chat(chat_id)}

ui_sockets: set[WebSocket] = set()
pending_answers: dict[str, asyncio.Future] = {}
run_lock = asyncio.Lock()


async def broadcast(msg: dict) -> None:
    text = json.dumps(msg, ensure_ascii=False, default=str)
    for ws in list(ui_sockets):
        try:
            await ws.send_text(text)
        except Exception:
            ui_sockets.discard(ws)


def status_msg() -> dict:
    # browser_ready: whatever reads the stores is available (server-side Chrome, or the extension)
    return {"type": "status", "extension_connected": bridge.connected, "browser": BROWSER_MODE,
            "browser_ready": browser().connected, "busy": run_lock.locked()}


async def status() -> None:
    await broadcast(status_msg())


async def ask_ui(run_id: str, questions: list[dict]) -> dict[str, str]:
    fut = asyncio.get_running_loop().create_future()
    pending_answers[run_id] = fut
    await broadcast({"type": "questions", "run_id": run_id, "questions": questions})
    try:
        return await fut
    finally:
        pending_answers.pop(run_id, None)


def public_result(res: dict) -> dict:
    return {"type": "result", "run_id": res["run_id"], "error": res["error"], "rows": res["rows"],
            "summary": res["summary"], "stores": res["stores"], "usage": res["usage"],
            "duration_s": res["duration_s"], "search_s": res["search_s"], "timing": res["timing"],
            "report_url": BASE_URL + res["report_url"]}


async def shop(request: str) -> None:
    if run_lock.locked():
        await broadcast({"type": "error", "message": "A run is already in progress — wait for it to finish."})
        return
    async with run_lock:
        await status()
        res = await run_shopping(request, ask_ui, broadcast)
        await broadcast(public_result(res))
    await status()


async def tests(only: list[str] | None = None) -> None:
    from .run_tests import run_suite  # local import: keeps test deps out of normal runs
    if run_lock.locked():
        await broadcast({"type": "error", "message": "A run is already in progress."})
        return
    async with run_lock:
        await status()
        summary = await run_suite(broadcast, only=only)
        await broadcast({"type": "suite_done", "summary_url": BASE_URL + summary["url"],
                         "passed": summary["passed"], "total": summary["total"]})
    await status()


@app.get("/api/health")
async def health():
    return {"ok": True, **{k: v for k, v in status_msg().items() if k != "type"}}


@app.post("/api/browser/setup")
async def browser_setup():
    """Open the stores in a visible Chrome window (the agents' own profile) to set a delivery location once."""
    if BROWSER_MODE == "extension":
        raise HTTPException(400, "Using the extension: set locations in your own Chrome instead.")
    try:
        await local_browser.open_setup()
    except BridgeError as e:
        raise HTTPException(400, str(e))
    except Exception as e:
        raise HTTPException(500, f"Couldn't open Chrome: {e}")
    return {"opened": True}


@app.on_event("shutdown")
async def _close_browser():
    await local_browser.close()


@app.post("/api/run-tests")
async def run_tests_endpoint(only: str | None = None):
    asyncio.create_task(tests(only.split(",") if only else None))
    return {"started": True}


@app.websocket("/ws/browser")
async def ws_browser(ws: WebSocket):
    await ws.accept()
    bridge.attach(ws)
    await status()
    try:
        while True:
            bridge.handle_message(await ws.receive_text())
    except WebSocketDisconnect:
        pass
    finally:
        bridge.detach(ws)
        await status()


@app.websocket("/ws/ui")
async def ws_ui(ws: WebSocket):
    await ws.accept()
    ui_sockets.add(ws)
    await ws.send_text(json.dumps(status_msg()))
    try:
        while True:
            msg = json.loads(await ws.receive_text())
            kind = msg.get("type")
            if kind == "start" and msg.get("request", "").strip():
                asyncio.create_task(shop(msg["request"].strip()))
            elif kind == "answers":
                fut = pending_answers.get(msg.get("run_id"))
                if fut and not fut.done():
                    fut.set_result({k: str(v) for k, v in (msg.get("answers") or {}).items()})
            elif kind == "run_tests":
                asyncio.create_task(tests(msg.get("only")))
            elif kind == "chat":
                asyncio.create_task(_website_chat(ws, msg))
            elif kind == "ping":
                await ws.send_text('{"type":"pong"}')
    except WebSocketDisconnect:
        pass
    finally:
        ui_sockets.discard(ws)


async def _website_chat(ws: WebSocket, msg: dict) -> None:
    """A website chat message. Everything goes back to this browser tab only."""
    async def send(payload: dict) -> None:
        try:
            await ws.send_text(json.dumps(payload, ensure_ascii=False, default=str))
        except Exception:
            pass

    async def ask(run_id: str, questions: list[dict]) -> dict[str, str]:
        fut = asyncio.get_running_loop().create_future()
        pending_answers[run_id] = fut
        await send({"type": "questions", "run_id": run_id, "questions": questions})
        try:
            return await fut
        finally:
            pending_answers.pop(run_id, None)

    try:
        # "" = report links relative to the site, so they work on any host
        await handle_message(msg.get("chat_id"), msg.get("text", ""), msg.get("image"), send, ask, run_lock, "")
    except Exception as e:  # never leave the page hanging
        logging.getLogger("uvicorn.error").exception("chat failed")
        await send({"type": "reply", "chat_id": msg.get("chat_id"), "text": f"Something went wrong: {e}"})
    await status()
