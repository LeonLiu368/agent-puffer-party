"""Browser layer: one Chromium per process, one isolated context per seat.

Uses the Playwright sync API. Set PUFFER_CHROMIUM to a Chromium binary if
Playwright cannot find its own (for example /opt/pw-browsers/chromium).
"""
from __future__ import annotations

import atexit
import os
from dataclasses import dataclass
from pathlib import Path

PAGE_HTML = (Path(__file__).parent / "page.html").read_text()

# Keys an agent may press. Anything else is ignored (and logged).
ALLOWED_KEYS = {
    "Enter", "Tab", "Backspace", "Delete", "Escape", "ArrowLeft", "ArrowRight",
    "Home", "End", "Control+A", "Meta+A",
}
MAX_TYPE_CHARS = 80

_pw = None
_browser = None


def shared_browser():
    """Start Chromium once per process and reuse it for every seat."""
    global _pw, _browser
    if _browser is None:
        from playwright.sync_api import sync_playwright  # imported late: optional dependency
        _pw = sync_playwright().start()
        exe = os.environ.get("PUFFER_CHROMIUM") or None
        _browser = _pw.chromium.launch(executable_path=exe)
        atexit.register(shutdown)
    return _browser


def shutdown() -> None:
    global _pw, _browser
    try:
        if _browser is not None:
            _browser.close()
        if _pw is not None:
            _pw.stop()
    except Exception:
        pass
    _pw = _browser = None


@dataclass
class Viewport:
    width: int = 1024
    height: int = 640


class SeatScreen:
    """The screen of one seat: render game state, take screenshots, apply actions."""

    def __init__(self, viewport: Viewport | None = None, browser=None):
        self.viewport = viewport or Viewport()
        browser = browser or shared_browser()
        self.ctx = browser.new_context(
            viewport={"width": self.viewport.width, "height": self.viewport.height},
            device_scale_factor=1,
        )
        self.page = self.ctx.new_page()
        self.page.set_content(PAGE_HTML)

    def render(self, state: dict) -> None:
        self.page.evaluate("s => window.render(s)", state)

    def screenshot(self) -> bytes:
        return self.page.screenshot(type="png")

    def snapshot(self) -> dict:
        return self.page.evaluate("() => window.snapshot()")

    def submission(self) -> str | None:
        return self.page.evaluate("() => window.takeSubmission()")

    def apply(self, action: dict) -> str:
        """Run one action. Returns a short note for the log ('ok' or why it was skipped)."""
        kind = action.get("type")
        if kind == "click":
            try:
                x, y = float(action["x"]), float(action["y"])
            except (KeyError, TypeError, ValueError):
                return "skipped: click needs numeric x and y"
            x = min(max(x, 0), self.viewport.width - 1)
            y = min(max(y, 0), self.viewport.height - 1)
            self.page.mouse.click(x, y)
            return "ok"
        if kind == "type":
            text = str(action.get("text", ""))[:MAX_TYPE_CHARS]
            self.page.keyboard.type(text)
            return "ok"
        if kind == "key":
            key = str(action.get("key", ""))
            if key not in ALLOWED_KEYS:
                return f"skipped: key {key!r} not allowed"
            self.page.keyboard.press(key)
            return "ok"
        if kind == "wait":
            return "ok"                      # costs virtual time only; the page has no clock
        return f"skipped: unknown action type {kind!r}"

    def close(self) -> None:
        try:
            self.ctx.close()
        except Exception:
            pass
