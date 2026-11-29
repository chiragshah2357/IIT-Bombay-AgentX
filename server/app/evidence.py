"""Evidence recorder: trace.json, screenshots and an HTML report per run."""
from __future__ import annotations

import base64
import json
import re
import time
from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, select_autoescape

ROOT = Path(__file__).resolve().parents[2]
REPORTS_DIR = ROOT / "reports"
_env = Environment(
    loader=FileSystemLoader(Path(__file__).parent / "templates"),
    autoescape=select_autoescape(["html"]),
)
_env.filters["inr"] = lambda v: "—" if v is None else f"₹{v:,.0f}"
_env.filters["tri"] = lambda v: "✓" if v is True else ("✗" if v is False else "unknown")


def _data_uri(name: str) -> str:
    """Logo embedded in the report, so it still shows when the report is opened from a Drive folder."""
    path = ROOT / "web" / name
    return "data:image/png;base64," + base64.b64encode(path.read_bytes()).decode() if path.exists() else ""


LOGO = {"mark": _data_uri("alpaca-mark.png"), "word": _data_uri("alpaca-wordmark.png")}


class Recorder:
    def __init__(self, run_id: str, root: Path | None = None):
        self.dir = (root or REPORTS_DIR) / run_id
        (self.dir / "screens").mkdir(parents=True, exist_ok=True)
        self.events: list[dict] = []
        self._n = 0

    def event(self, event: dict) -> None:
        self.events.append(event)

    def save_screenshot(self, data_url: str, label: str) -> str:
        self._n += 1
        header, _, b64 = data_url.partition(",")
        ext = "png" if "png" in header else "jpg"
        safe = re.sub(r"[^a-z0-9]+", "-", label.lower()).strip("-")[:40]
        rel = f"screens/{self._n:03d}-{safe}.{ext}"
        (self.dir / rel).write_bytes(base64.b64decode(b64))
        return rel

    def write(self, state: dict[str, Any], ctx: Any) -> Path:
        trace = {
            "run_id": ctx.run_id,
            "request": ctx.request,
            "written_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "duration_s": round(time.time() - ctx.started, 1),
            "questions_and_answers": ctx.qa,
            "timing": getattr(ctx, "timing", {}),
            "usage": ctx.usage,
            "usage_total": ctx.total_tokens(),
            "state": state,
            "events": self.events,
        }
        (self.dir / "trace.json").write_text(json.dumps(trace, indent=2, ensure_ascii=False, default=str),
                                             encoding="utf-8")
        listings = {l["id"]: l for l in state.get("listings", [])}
        html = _env.get_template("report.html").render(
            t=trace, s=state, listings=listings, logo=LOGO,
            effective=state.get("effective", {}), trust=state.get("trust", {}),
        )
        out = self.dir / "report.html"
        out.write_text(html, encoding="utf-8")
        return out
