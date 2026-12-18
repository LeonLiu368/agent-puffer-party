"""Policies decide which browser actions to take from a screen.

- VisionPolicy: a vision model sees the screenshot and replies with JSON
  actions. Works with OpenRouter, or any OpenAI-compatible server (vLLM,
  SGLang) through base_url.
- BotPolicy: wraps a fixed-strategy bot. It reads the DOM (not pixels) to
  find the answer box, so it tests the pipeline and gives a cheap baseline
  with the same action costs as the model.
"""
from __future__ import annotations

import base64
import json
import random
import re
import time
from dataclasses import dataclass, field
from typing import Callable

from ..agents.base import Agent
from ..agents.openrouter import Transport, auth_headers, chat_url, post_chat, reasoning_text
from .agent import Decision, Policy, Screen

CUA_PROMPT_VERSION = "cua-v1"
CUA_SYSTEM_PROMPT = """You are playing a party word game in a web browser. You see a screenshot of your screen.

Game rules:
- It is your turn. The category is the large text at the top (for example "Name a fish").
- Type ONE answer that fits the category, then submit it (press Enter or click Send).
- Answers in the "Already used" list are not allowed.
- A wrong answer is rejected (a red message says why) and you can try again.
- A hidden fuse is running. If it runs out while it is your turn, you lose a heart.
- Rarer valid answers fill your meter faster.
- Time counts while you think and while you act. Be quick.

Control the browser with actions. Reply with ONLY a JSON object, no other text:
{"actions": [ ... ]}

Action types:
  {"type": "click", "x": 512, "y": 300}   click at pixel coordinates of the screenshot
  {"type": "type", "text": "salmon"}      type text into the focused element
  {"type": "key", "key": "Enter"}         keys: Enter, Tab, Backspace, Delete, Escape, ArrowLeft, ArrowRight, Home, End, Control+A
  {"type": "wait", "ms": 500}

Use at most 4 actions per reply. Usually one reply is enough:
{"actions": [{"type": "type", "text": "<answer>"}, {"type": "key", "key": "Enter"}]}
If the answer box does not have focus, click it first."""

MAX_ACTIONS_PARSED = 8


def parse_actions(text: str) -> tuple[list[dict], str]:
    """Pull a list of action dicts out of model text. Returns (actions, note)."""
    t = (text or "").strip()
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t, flags=re.S).strip()
    candidates = [t]
    if "{" in t and "}" in t:
        candidates.append(t[t.index("{"): t.rindex("}") + 1])
    if "[" in t and "]" in t:
        candidates.append(t[t.index("["): t.rindex("]") + 1])
    for c in candidates:
        try:
            data = json.loads(c)
        except (json.JSONDecodeError, ValueError):
            continue
        if isinstance(data, dict) and isinstance(data.get("actions"), list):
            items = data["actions"]
        elif isinstance(data, dict) and "type" in data:
            items = [data]
        elif isinstance(data, list):
            items = data
        else:
            continue
        acts = [a for a in items if isinstance(a, dict) and "type" in a][:MAX_ACTIONS_PARSED]
        return acts, "" if acts else "no actions in reply"
    return [], "parse_error"


def _history_text(history: list[dict]) -> str:
    if not history:
        return "This is your first look at the screen for this attempt."
    lines = ["Your earlier steps in this attempt (nothing was submitted yet):"]
    for h in history:
        lines.append(f"- step {h['step'] + 1}: {json.dumps(h['actions'])} -> {', '.join(h['notes']) or 'no actions'}")
    return "\n".join(lines)


@dataclass
class VisionPolicy(Policy):
    model: str
    label: str | None = None
    provider_order: list[str] | None = None
    allow_fallbacks: bool = False
    temperature: float = 0.3
    max_tokens: int = 800             # room for short adaptive thinking + JSON
    reasoning: dict | None = None
    base_ms: float = 1_500.0          # fixed cost per call (reading the screen)
    ms_per_token: float = 20.0
    base_url: str | None = None       # None = OpenRouter; e.g. http://gpu-box:8000/v1 for vLLM
    api_key: str | None = None
    max_retries: int = 4
    backoff_s: float = 1.0
    transport: Transport | None = None
    sleep: Callable[[float], None] = time.sleep
    needs_screenshot: bool = True

    @property
    def name(self) -> str:  # type: ignore[override]
        return self.label or f"cua:{self.model}"

    def request_body(self, screen: Screen) -> dict:
        assert screen.png is not None, "VisionPolicy needs a screenshot"
        img = base64.b64encode(screen.png).decode()
        body: dict = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": CUA_SYSTEM_PROMPT},
                {"role": "user", "content": [
                    {"type": "text", "text": f"Screenshot size: {screen.width}x{screen.height} pixels.\n"
                                             + _history_text(screen.history)},
                    {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{img}"}},
                ]},
            ],
            "temperature": self.temperature,
            "max_tokens": self.max_tokens,
        }
        if not self.base_url:                       # OpenRouter-only fields
            body["usage"] = {"include": True}
            if self.provider_order:
                body["provider"] = {"order": list(self.provider_order), "allow_fallbacks": self.allow_fallbacks}
        if self.reasoning is not None:
            body["reasoning"] = self.reasoning
        return body

    def decide(self, screen: Screen) -> Decision:
        data, retries = post_chat(
            self.request_body(screen), auth_headers(self.api_key, self.base_url),
            url=chat_url(self.base_url), transport=self.transport, max_retries=self.max_retries,
            backoff_s=self.backoff_s, sleep=self.sleep, label=self.model)
        choice = data["choices"][0]
        msg = choice.get("message") or {}
        text = msg.get("content") or ""
        if isinstance(text, list):                  # some servers return content parts
            text = "".join(p.get("text", "") for p in text if isinstance(p, dict))
        usage = data.get("usage") or {}
        out_tokens = usage.get("completion_tokens")
        if out_tokens is None:
            out_tokens = max(1, len(text) // 4)
        actions, note = parse_actions(text)
        return Decision(
            actions=actions,
            think_ms=self.base_ms + self.ms_per_token * out_tokens,
            usage={"model": data.get("model", self.model), "provider": data.get("provider"),
                   "prompt_tokens": usage.get("prompt_tokens"), "completion_tokens": out_tokens,
                   "cost_usd": usage.get("cost"), "retries": retries,
                   "reasoning_tokens": (usage.get("completion_tokens_details") or {}).get("reasoning_tokens", 0) or 0,
                   "cut_off": choice.get("finish_reason") == "length" and not actions,
                   "reasoning_text": reasoning_text(msg), "prompt_version": CUA_PROMPT_VERSION},
            note=(note + " | " if note else "") + text[:200],
        )


@dataclass
class BotPolicy(Policy):
    """Drives the browser with a text bot's answer. Reads the DOM, not pixels."""
    bot: Agent
    needs_screenshot: bool = False

    @property
    def name(self) -> str:  # type: ignore[override]
        return f"cua-{self.bot.name}"

    def reset(self, seat: int, rng: random.Random) -> None:
        self.bot.reset(seat, rng)

    def decide(self, screen: Screen) -> Decision:
        act = self.bot.act(screen.obs)
        actions: list[dict] = []
        if not screen.dom.get("input_focused"):
            b = screen.dom["boxes"]["answer"]
            actions.append({"type": "click", "x": b["x"] + b["w"] // 2, "y": b["y"] + b["h"] // 2})
        if act.answer:
            actions.append({"type": "type", "text": act.answer})
        actions.append({"type": "key", "key": "Enter"})
        return Decision(actions=actions, think_ms=act.elapsed_ms, usage=dict(act.usage))
