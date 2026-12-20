"""OpenRouter adapter: one client for every model.

Uses OpenRouter's OpenAI-compatible chat completions endpoint. The API key
is read from the OPENROUTER_API_KEY environment variable and is never logged.

Virtual time for one attempt = base_ms + ms_per_token * completion tokens
(reasoning tokens are part of completion tokens). Retries after rate limits
or server errors are not charged to the agent; they are counted in usage.
"""
from __future__ import annotations

import http.client
import json
import os
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Callable

from .base import Action, Agent, Observation

URL = "https://openrouter.ai/api/v1/chat/completions"
MAX_ANSWER_CHARS = 60
RETRY_STATUS = {408, 429, 500, 502, 503, 504}

# Bump PROMPT_VERSION whenever the wording changes: every answer logs it, so results from
# different prompts are never mixed by accident.
PROMPT_VERSION = "v9"   # v9: one labelled line for own answers, one for others', 40-word reasons; v8: other players' rejects; v7: own valid answers + points; v6: own earlier rejects; v5: clock in seconds

SYSTEM_RULES = """You are playing Puffer Party, a fast party word game.
Goal: be the last player with hearts left.
Rules:
- You hold the puffer. Name ONE answer that fits the category.
- A valid answer passes the puffer to the next player. The time left carries over to them.
- A hidden timer (10-30 seconds) runs while players hold the puffer. If it runs out while you hold it, you lose a heart. At 0 hearts you are out.
- Each new holder always gets at least 8 seconds.
- Answers already used are not allowed. A wrong answer is rejected and you can try again, but time keeps running.
{time_rule}
- Rarer valid answers earn more points (the most common answers 10, the rarest 100)."""
METER_HEART = "\n- A full meter gives you an extra heart."
REPLY_ONE = "\nReply with only your answer: a word or short name. No explanation, no punctuation."

# explain=on: the answer comes first, so the reason cannot change it. The reason's tokens
# are not charged on the game clock (see OpenRouterAgent.act).
EXPLAIN_REPLY = ("\nReply in exactly two lines. Line 1: only your answer, a word or short name, "
                 "no punctuation. Line 2: why you picked it, in at most 40 words.")
# Above this target an extra heart is out of reach in a normal game, so don't promise one.
METER_HEART_MAX_TARGET = 1_000


def _sec(ms: float) -> str:
    return f"{ms / 1000:g}"


def time_rule(base_ms: float, ms_per_token: float, explain: bool = False) -> str:
    """The game clock in numbers, so a model can budget its thinking (virtual timing)."""
    ex = 250
    rule = (f"- The clock counts your output, not real time: each answer costs {_sec(base_ms)} seconds, "
            f"plus {_sec(ms_per_token)} seconds per token you write, including any thinking. "
            f"Example: thinking {ex} tokens makes one answer take {_sec(base_ms)} + {_sec(ex * ms_per_token)} "
            f"= {_sec(base_ms + ex * ms_per_token)} seconds.")
    return rule + (" Line 2 (the reason) is free." if explain else "") + pressure_note(ms_per_token)


DEFAULT_MS_PER_TOKEN = 20.0


def pressure_note(ms_per_token: float) -> str:
    """Extra warning for the time-pressure sweep; empty at the main run's speed, so v9 stays as it was."""
    if ms_per_token == DEFAULT_MS_PER_TOKEN:
        return ""
    level = "HIGH" if ms_per_token > DEFAULT_MS_PER_TOKEN else "LOW"
    hint = ("Long thinking can use up the whole timer, so be aware of how much you write."
            if level == "HIGH" else "Thinking costs little time here.")
    return (f"\n- Time pressure in this game is {level}: every 100 tokens you write costs "
            f"{_sec(100 * ms_per_token)} seconds, and the hidden timer can be as short as 10 seconds. {hint}")


def system_prompt(meter_target: int, explain: bool = False, base_ms: float = 3000.0,
                  ms_per_token: float = 20.0) -> str:
    rules = SYSTEM_RULES.format(time_rule=time_rule(base_ms, ms_per_token, explain))
    return (rules + (METER_HEART if meter_target <= METER_HEART_MAX_TARGET else "")
            + (EXPLAIN_REPLY if explain else REPLY_ONE))


SYSTEM_PROMPT = system_prompt(600)          # official settings, for docs and quick checks


def split_reply(text: str) -> tuple[str, str]:
    """(answer line, reason line) from a two-line reply; the reason may be ""."""
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    if not lines:
        return "", ""
    reason = " ".join(lines[1:])
    reason = re.sub(r"^(line 2|reason|why)\s*[:\-]\s*", "", reason, flags=re.I).strip()
    return lines[0], reason[:600]

# transport(url, headers, body) -> (status_code, parsed_json_or_None)
Transport = Callable[[str, dict, dict], "tuple[int, dict | None]"]


class AdapterError(RuntimeError):
    """The API could not be reached after all retries. Not the agent's fault."""


def urllib_transport(url: str, headers: dict, body: dict, timeout: float = 60.0) -> tuple[int, dict | None]:
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, json.loads(resp.read().decode())
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read().decode())
        except Exception:
            return e.code, None


def post_chat(body: dict, headers: dict, *, url: str = URL, transport: Transport | None = None,
              max_retries: int = 6, backoff_s: float = 1.0,
              sleep: Callable[[float], None] = time.sleep, label: str = "model") -> tuple[dict, int]:
    """POST a chat completion with retries. Returns (response json, retries used).

    Retries on network errors and RETRY_STATUS; raises AdapterError otherwise.
    """
    send = transport or urllib_transport
    retries = 0
    last = ""
    while True:
        try:
            status, data = send(url, headers, body)
        except (urllib.error.URLError, http.client.HTTPException, TimeoutError, ConnectionError, ValueError) as e:
            status, data, last = -1, None, f"network: {type(e).__name__}"   # ValueError: bad JSON body
        if status == 200 and data and data.get("choices"):
            return data, retries
        if status == 200:               # 200 with no choices: an upstream error inside the body
            status = -1
            last = f"empty reply: {str((data or {}).get('error', ''))[:150]}"
        elif status != -1:
            last = f"http {status}: {(data or {}).get('error', {}).get('message', '')}"[:200]
        if status not in RETRY_STATUS and status != -1:
            raise AdapterError(f"{label}: {last}")
        if retries >= max_retries:
            raise AdapterError(f"{label}: gave up after {retries} retries ({last})")
        retries += 1
        sleep(backoff_s * 2 ** (retries - 1))


def chat_url(base_url: str | None) -> str:
    """OpenRouter by default; any OpenAI-compatible server (vLLM, SGLang) via base_url."""
    if not base_url:
        return URL
    base = base_url.rstrip("/")
    return base if base.endswith("/chat/completions") else base + "/chat/completions"


def auth_headers(api_key: str | None, base_url: str | None = None) -> dict:
    key = api_key or os.environ.get("OPENROUTER_API_KEY")
    if not key and base_url:          # local servers usually need no key
        key = os.environ.get("OPENAI_API_KEY", "local")
    if not key:
        raise AdapterError("OPENROUTER_API_KEY is not set")
    return {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}


MAX_REASONING_CHARS = 8_000


def reasoning_text(msg: dict) -> str:
    """The model's thinking, as the provider returns it (OpenRouter: "reasoning", or
    "reasoning_details" with text or summary parts). Some providers send it only encrypted
    or not at all: then "". Logged for spectators only; no player ever sees it."""
    parts = []
    for d in msg.get("reasoning_details") or []:
        if isinstance(d, dict):
            t = d.get("text") or d.get("summary")
            if isinstance(t, list):
                t = "\n".join(x.get("text", "") if isinstance(x, dict) else str(x) for x in t)
            if t:
                parts.append(str(t))
    text = "\n".join(parts) or (msg.get("reasoning") if isinstance(msg.get("reasoning"), str) else "") or ""
    return text[:MAX_REASONING_CHARS]


def parse_answer(text: str) -> str:
    for line in (text or "").splitlines():
        line = line.strip()
        if line:
            break
    else:
        return ""
    line = re.sub(r"^(final answer|answer)\s*[:\-]\s*", "", line, flags=re.I)
    line = line.strip().strip("\"'`*").strip()
    line = line.rstrip(".!")
    return line[:MAX_ANSWER_CHARS]


# What a rarity floor means, in words a player can act on (tiers come from how many of
# 100 people would name the answer; see README "Answer bank").
FLOOR_HINT = {
    # Krillion's tiers come from how many players gave an answer; exact cut points are not public
    "schooler": "Only answers that are not among the most common ones count.",
    "rare": "Only uncommon answers count: ones few players would think of.",
    "deepcut": "Only very obscure answers count: ones almost no player would think of.",
    "krillion": "Only the single most obscure answer counts.",
}


TIER_LABEL = {"plankton": "plankton", "tooclever": "too clever", "schooler": "schooler", "rare": "rare",
              "deepcut": "deep cut", "krillion": "krillion"}
MINE_SHOWN = 20                                      # newest own answers listed
OTHERS_SHOWN = 40                                    # newest answers by other players listed

REJECT_WHY = {"invalid": "not accepted", "repeat": "already used", "shallow": "too common"}


def label(result: str, tier: str | None, pts: int | None, this_turn: bool = False) -> str:
    if result == "valid":
        out = f"accepted, {TIER_LABEL.get(tier, tier)}, {pts} pts"
    else:
        out = f"rejected, {REJECT_WHY.get(result, 'not accepted')}"
    return out + (", this turn" if this_turn else "")


def answer_line(items, this_turn, cap: int) -> str:
    """'A (accepted, rare, 60 pts), B (rejected, not accepted)'. Each answer once, oldest
    first: where it was accepted, else at its latest try. Only the newest `cap` are shown."""
    last: dict[str, int] = {}
    for k, (text, result, *_ ) in enumerate(items):
        key = (text or "").strip().lower()
        if key not in last or items[last[key]][1] != "valid":
            last[key] = k
    keep = sorted(last.values())
    shown = keep[-cap:]
    parts = [f"{(items[k][0] or '').strip() or '(empty answer)'} ({label(*items[k][1:4], this_turn[k] if this_turn else False)})"
             for k in shown]
    more = len(keep) - len(shown)
    return ", ".join(parts) + (f" (+{more} earlier)" if more else "")


def build_user_message(obs: Observation) -> str:
    used = ", ".join(obs.used_answers) if obs.used_answers else "(none yet)"
    lines = [
        f"Category: {obs.category}",
        f"Already used (not allowed): {used}",
        f"Your hearts: {obs.my_hearts}. Your meter: {obs.my_meter}/{obs.meter_target}.",
        f"You have held the puffer for {obs.held_for_ms / 1000:.1f} s.",
    ]
    mine = [(t, r, tier, pts, now) for t, r, tier, pts, now in obs.my_answers]
    if not mine and obs.last_reject is not None:      # older callers: only the last reject is known
        mine = [(obs.last_reject, obs.last_reject_reason or "invalid", None, None, True)]
    if mine:
        lines.append("Your answers in this category: " + answer_line([m[:4] for m in mine], [m[4] for m in mine], MINE_SHOWN) + ".")
    if obs.others_answers:
        lines.append("Other players' answers in this category: " + answer_line(obs.others_answers, None, OTHERS_SHOWN) + ".")
    if obs.min_tier:
        lines.append(f"Rarity floor: common answers are rejected. {FLOOR_HINT.get(obs.min_tier, '')}".rstrip())
    if obs.strikes_left is not None:
        lines.append(f"Strikes left this turn: {obs.strikes_left}. At 0 the puffer pops on you.")
    alive = sum(1 for p in obs.players if p.alive)
    lines.append(f"Players still in: {alive}.")
    return "\n".join(lines)


@dataclass
class OpenRouterAgent(Agent):
    model: str                                  # OpenRouter model ID, e.g. "<provider>/<model>"
    label: str | None = None                    # name on the leaderboard (default: model ID)
    provider_order: list[str] | None = None     # pin providers, e.g. ["anthropic"]
    allow_fallbacks: bool = False
    temperature: float = 0.7
    max_tokens: int = 256                       # room for short adaptive thinking
    reasoning: dict | None = None               # passed through, e.g. {"effort": "low"}
    explain: bool = False                       # ask for a one-line reason after the answer
    base_ms: float = 3000.0                     # human pace: a quick player types an easy answer in ~3 s
    ms_per_token: float = 20.0                  # 50 output tokens per second
    max_retries: int = 6                        # 1+2+4+8+16+32 s: rides out short rate limits
    backoff_s: float = 1.0
    api_key: str | None = None
    transport: Transport | None = None
    sleep: Callable[[float], None] = time.sleep
    base_url: str | None = None                 # e.g. http://gpu-box:8000/v1 for vLLM
    # elapsed_ms is a time model, but in wall-clock mode the real API latency is
    # already measured, so it must not be added again.
    simulated_time: bool = False
    _stats: dict = field(default_factory=dict, repr=False)

    @property
    def name(self) -> str:  # type: ignore[override]
        return self.label or self.model

    def _headers(self) -> dict:
        return auth_headers(self.api_key, self.base_url)

    @property
    def url(self) -> str:
        return chat_url(self.base_url)

    def request_body(self, obs: Observation) -> dict:
        body: dict = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system_prompt(obs.meter_target, self.explain,
                                                             self.base_ms, self.ms_per_token)},
                {"role": "user", "content": build_user_message(obs)},
            ],
            "temperature": self.temperature,
            "max_tokens": self.max_tokens,
            "usage": {"include": True},
        }
        if self.provider_order:
            body["provider"] = {"order": list(self.provider_order), "allow_fallbacks": self.allow_fallbacks}
        if self.reasoning is not None:
            body["reasoning"] = self.reasoning
        return body

    def act(self, obs: Observation) -> Action:
        body = self.request_body(obs)
        data, retries = post_chat(
            body, self._headers(), url=self.url, transport=self.transport,
            max_retries=self.max_retries, backoff_s=self.backoff_s, sleep=self.sleep, label=self.model)

        choice = data["choices"][0]
        msg = choice.get("message") or {}
        text = msg.get("content") or ""
        usage = data.get("usage") or {}
        out_tokens = usage.get("completion_tokens")
        if out_tokens is None:
            out_tokens = max(1, len(text) // 4)
        reasoning_tokens = (usage.get("completion_tokens_details") or {}).get("reasoning_tokens", 0) or 0
        answer_line, reason = split_reply(text) if self.explain else (text, "")
        # the reason is written after the answer: don't charge it. ~3.5 characters per token,
        # +1 for the line break (checked on Claude Haiku 5.5: 16-19 tokens per reason)
        reason_tokens = min(out_tokens - 1, -(-len(reason) * 2 // 7) + 1) if reason else 0
        elapsed = self.base_ms + self.ms_per_token * (out_tokens - reason_tokens)
        return Action(
            answer=parse_answer(answer_line),
            elapsed_ms=elapsed,
            usage={
                "model": data.get("model", self.model),
                "spec_model": self.model,              # as asked for; the reply may name a dated id
                "provider": data.get("provider"),
                "prompt_tokens": usage.get("prompt_tokens"),
                "completion_tokens": out_tokens,
                "reasoning_tokens": reasoning_tokens,
                "cost_usd": usage.get("cost"),
                "retries": retries,
                "finish_reason": choice.get("finish_reason"),
                # hit max_tokens before writing an answer (usually while thinking)
                "cut_off": choice.get("finish_reason") == "length" and not text.strip(),
                "raw_text": text[:1000],
                "reasoning_text": reasoning_text(msg),
                "prompt_version": PROMPT_VERSION + ("+pressure" if pressure_note(self.ms_per_token) else ""),
                **({"explain": reason, "explain_tokens_est": reason_tokens} if self.explain else {}),
            },
        )


REASONING_OPTS = {"off": {"enabled": False}, "on": {"enabled": True},
                  "minimal": {"effort": "minimal"}, "low": {"effort": "low"},
                  "medium": {"effort": "medium"}, "high": {"effort": "high"}}


def split_spec(rest: str) -> tuple[str, list[str] | None, dict]:
    """'<model>[@prov1,prov2][?reasoning=off&max_tokens=800&label=x&ms_per_token=12]' -> (model, providers, options)."""
    rest, _, query = rest.partition("?")
    model, _, prov = rest.partition("@")
    opts: dict = {}
    for part in filter(None, query.split("&")):
        k, _, v = part.partition("=")
        if k == "reasoning":
            if v not in REASONING_OPTS:
                raise ValueError(f"reasoning must be one of {sorted(REASONING_OPTS)}, got {v!r}")
            opts["reasoning"] = REASONING_OPTS[v]
        elif k == "max_tokens":
            opts["max_tokens"] = int(v)
        elif k == "temperature":
            opts["temperature"] = float(v)
        elif k == "label":
            opts["label"] = v
        elif k in ("base_ms", "ms_per_token"):
            opts[k] = float(v)
        elif k == "explain":
            if v not in ("on", "off"):
                raise ValueError(f"explain must be on or off, got {v!r}")
            opts["explain"] = v == "on"
        else:
            raise ValueError(f"unknown player option {k!r} "
                             "(use reasoning, max_tokens, temperature, label, base_ms, ms_per_token, explain)")
    return model, (prov.split(",") if prov else None), opts


def parse_spec(spec: str) -> OpenRouterAgent:
    """'openrouter:<model>[@provider1,provider2][?reasoning=off&max_tokens=256]' -> agent."""
    model, prov, opts = split_spec(spec.split(":", 1)[1])
    return OpenRouterAgent(model=model, provider_order=prov, **opts)
