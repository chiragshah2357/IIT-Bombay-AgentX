"""Local persistence for the website (no login: one shopper per machine).

data/profile.json   settings: name, email, phone, address, pincode, saved cards
data/prefs.json     what the Preference agent has learned from past chats
data/chats/<id>.json  every chat with its full message history
data/images/        product photos the shopper attached
"""
from __future__ import annotations

import base64
import json
import re
import time
import uuid
from pathlib import Path
from typing import Any

from .evidence import ROOT

DATA_DIR = ROOT / "data"
_ID = re.compile(r"^[a-z0-9-]{6,64}$")

DEFAULT_PROFILE = {"name": "", "email": "", "phone": "", "address": "", "pincode": "", "cards": []}
DEFAULT_PREFS = {"summary": "", "facts": [], "updated": None}


def _dir(*parts: str) -> Path:
    d = DATA_DIR.joinpath(*parts)
    d.mkdir(parents=True, exist_ok=True)
    return d


def _read(path: Path, default: Any) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return json.loads(json.dumps(default))


def _write(path: Path, data: Any) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    tmp.replace(path)


# ---------- profile (settings) ----------
def load_profile() -> dict:
    return {**DEFAULT_PROFILE, **_read(_dir() / "profile.json", DEFAULT_PROFILE)}


def save_profile(data: dict) -> dict:
    profile = load_profile()
    for key in DEFAULT_PROFILE:
        if key in data:
            value = data[key]
            if key == "cards":
                if isinstance(value, str):
                    value = [c.strip() for c in value.split(",")]
                value = [str(c).strip() for c in value if str(c).strip()]
            else:
                value = str(value or "").strip()
            profile[key] = value
    _write(_dir() / "profile.json", profile)
    return profile


# ---------- learned preferences ----------
def load_prefs() -> dict:
    return {**DEFAULT_PREFS, **_read(_dir() / "prefs.json", DEFAULT_PREFS)}


def save_prefs(prefs: dict) -> dict:
    prefs = {**DEFAULT_PREFS, **prefs, "updated": time.strftime("%Y-%m-%d %H:%M")}
    _write(_dir() / "prefs.json", prefs)
    return prefs


def clear_prefs() -> dict:
    _write(_dir() / "prefs.json", DEFAULT_PREFS)
    return load_prefs()


# ---------- chats ----------
def _chat_path(chat_id: str) -> Path:
    if not _ID.match(chat_id or ""):
        raise ValueError("bad chat id")
    return _dir("chats") / f"{chat_id}.json"


def new_chat() -> dict:
    chat_id = f"c-{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:4]}"
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    chat = {"id": chat_id, "title": "New chat", "created": now, "updated": now, "messages": []}
    _write(_chat_path(chat_id), chat)
    return chat


def load_chat(chat_id: str) -> dict | None:
    try:
        path = _chat_path(chat_id)
    except ValueError:
        return None
    return _read(path, None) if path.exists() else None


def save_chat(chat: dict) -> dict:
    chat["updated"] = time.strftime("%Y-%m-%d %H:%M:%S")
    _write(_chat_path(chat["id"]), chat)
    return chat


def add_message(chat: dict, message: dict) -> dict:
    message = {"ts": time.strftime("%Y-%m-%d %H:%M:%S"), **message}
    chat["messages"].append(message)
    save_chat(chat)
    return message


def list_chats() -> list[dict]:
    out = []
    for p in _dir("chats").glob("*.json"):
        c = _read(p, None)
        if c:
            out.append({"id": c["id"], "title": c.get("title", "New chat"), "updated": c.get("updated"),
                        "messages": len(c.get("messages", []))})
    return sorted(out, key=lambda c: c["updated"] or "", reverse=True)


def delete_chat(chat_id: str) -> bool:
    try:
        path = _chat_path(chat_id)
    except ValueError:
        return False
    if path.exists():
        path.unlink()
        return True
    return False


# ---------- images ----------
def save_image(data_url: str) -> tuple[str, str, str]:
    """Store an attached photo. Returns (url for the page, media type, base64 for Claude)."""
    header, _, b64 = data_url.partition(",")
    media = header.removeprefix("data:").split(";")[0] or "image/jpeg"
    if media not in ("image/jpeg", "image/png", "image/webp", "image/gif"):
        raise ValueError("Use a JPG, PNG, WebP or GIF photo.")
    raw = base64.b64decode(b64)
    if len(raw) > 8 * 1024 * 1024:
        raise ValueError("That photo is over 8 MB. Use a smaller one.")
    name = f"img-{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6]}.{media.split('/')[1]}"
    (_dir("images") / name).write_bytes(raw)
    return f"/images/{name}", media, b64
