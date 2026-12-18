"""BrowserSeatAgent: plays a seat through a real browser page.

For every attempt the simulator asks for:
  1. render the observation on this seat's page
  2. loop: screenshot -> policy.decide() -> apply its actions
  3. stop when the page has a submitted answer, or after max_steps

The game is paused while this runs ("paused clock"). Time is charged as
virtual time: the policy's think time plus a fixed cost per action.
In wall-clock mode the simulator measures real time instead.
"""
from __future__ import annotations

import json
import random
from dataclasses import dataclass, field
from pathlib import Path

from ..agents.base import Action, Agent, Observation
from .browser import SeatScreen, Viewport


@dataclass
class ActionCosts:
    """Virtual time for physical actions (ms). Roughly a quick human."""
    click_ms: float = 150.0
    key_ms: float = 60.0
    type_ms_per_char: float = 70.0
    screenshot_ms: float = 0.0       # set > 0 to charge for "looking"

    def cost(self, action: dict) -> float:
        kind = action.get("type")
        if kind == "click":
            return self.click_ms
        if kind == "key":
            return self.key_ms
        if kind == "type":
            return self.type_ms_per_char * len(str(action.get("text", "")))
        if kind == "wait":
            try:
                return max(0.0, min(float(action.get("ms", 0)), 5_000.0))
            except (TypeError, ValueError):
                return 0.0
        return 0.0


@dataclass
class Screen:
    """What a policy gets each step."""
    png: bytes | None        # screenshot (None if the policy does not want pixels)
    width: int
    height: int
    step: int                # step number in this attempt, from 0
    history: list[dict]      # earlier steps of this attempt: actions + notes
    dom: dict                # ground truth; pixel policies must not read it
    obs: Observation         # ground truth; pixel policies must not read it


@dataclass
class Decision:
    actions: list[dict]
    think_ms: float = 0.0
    usage: dict = field(default_factory=dict)
    note: str = ""           # e.g. parse errors, raw model text


class Policy:
    name: str = "policy"
    needs_screenshot: bool = True

    def reset(self, seat: int, rng: random.Random) -> None:
        pass

    def decide(self, screen: Screen) -> Decision:
        raise NotImplementedError


@dataclass
class BrowserSeatAgent(Agent):
    policy: Policy
    label: str | None = None
    costs: ActionCosts = field(default_factory=ActionCosts)
    viewport: Viewport = field(default_factory=Viewport)
    max_steps: int = 6               # model calls per attempt before giving up
    max_actions_per_step: int = 4
    autofocus: bool = True           # the answer box has focus when the turn starts
    trajectory_dir: str | None = None
    simulated_time: bool = False
    _screen: SeatScreen | None = field(default=None, repr=False)
    _seat: int = field(default=-1, repr=False)
    _attempt: int = field(default=0, repr=False)

    @property
    def name(self) -> str:  # type: ignore[override]
        return self.label or self.policy.name

    def reset(self, seat: int, rng: random.Random) -> None:
        self._seat = seat
        self._attempt = 0
        self.policy.reset(seat, rng)

    def _state(self, obs: Observation) -> dict:
        s = obs.to_dict()
        s["autofocus"] = self.autofocus
        return s

    def act(self, obs: Observation) -> Action:
        if self._screen is None:
            self._screen = SeatScreen(self.viewport)
        scr = self._screen
        scr.render(self._state(obs))
        self._attempt += 1

        history: list[dict] = []
        total_ms = 0.0
        usage_sum: dict = {"steps": 0, "actions": 0, "think_ms": 0.0, "act_ms": 0.0,
                           "prompt_tokens": 0, "completion_tokens": 0, "reasoning_tokens": 0,
                           "cost_usd": 0.0, "retries": 0, "cut_off_steps": 0}
        thoughts: list[str] = []
        submitted: str | None = None

        for step in range(self.max_steps):
            png = scr.screenshot() if (self.policy.needs_screenshot or self.trajectory_dir) else None
            dom = scr.snapshot()
            total_ms += self.costs.screenshot_ms
            dec = self.policy.decide(Screen(
                png=png if self.policy.needs_screenshot else None,
                width=self.viewport.width, height=self.viewport.height,
                step=step, history=list(history), dom=dom, obs=obs))
            total_ms += dec.think_ms
            usage_sum["think_ms"] += dec.think_ms
            usage_sum["steps"] += 1
            for k in ("prompt_tokens", "completion_tokens", "reasoning_tokens", "cost_usd", "retries"):
                usage_sum[k] += dec.usage.get(k) or 0
            usage_sum["cut_off_steps"] += 1 if dec.usage.get("cut_off") else 0
            if dec.usage.get("reasoning_text"):
                thoughts.append(f"[step {step + 1}] {dec.usage['reasoning_text']}")

            notes = []
            for a in dec.actions[: self.max_actions_per_step]:
                note = scr.apply(a)
                c = self.costs.cost(a) if note == "ok" else 0.0
                total_ms += c
                usage_sum["act_ms"] += c
                usage_sum["actions"] += 1
                notes.append(note)
                submitted = scr.submission()
                if submitted is not None:
                    break
            if len(dec.actions) > self.max_actions_per_step:
                notes.append(f"dropped {len(dec.actions) - self.max_actions_per_step} extra actions")

            record = {"step": step, "actions": dec.actions[: self.max_actions_per_step],
                      "notes": notes, "submitted": submitted is not None, "decision_note": dec.note}
            history.append(record)
            self._log_step(obs, record, dec, dom, png)
            if submitted is not None:
                break

        usage_sum["think_ms"] = round(usage_sum["think_ms"], 1)
        usage_sum["act_ms"] = round(usage_sum["act_ms"], 1)
        if not usage_sum["cost_usd"]:
            usage_sum.pop("cost_usd")
        usage_sum["submitted"] = submitted is not None
        from .policies import CUA_PROMPT_VERSION     # here: policies imports this module
        usage_sum["prompt_version"] = CUA_PROMPT_VERSION
        if thoughts:
            usage_sum["reasoning_text"] = "\n".join(thoughts)[:8_000]
        # No submission after max_steps counts as an empty (invalid) answer.
        return Action(answer=(submitted or "").strip(), elapsed_ms=total_ms, usage=usage_sum)

    def _log_step(self, obs: Observation, record: dict, dec: Decision, dom: dict, png: bytes | None) -> None:
        if not self.trajectory_dir:
            return
        d = Path(self.trajectory_dir) / f"seat{self._seat}"
        d.mkdir(parents=True, exist_ok=True)
        stem = f"a{self._attempt:04d}_s{record['step']}"
        if png:
            (d / f"{stem}.png").write_bytes(png)
        with (d / "steps.jsonl").open("a") as f:
            f.write(json.dumps({
                "attempt": self._attempt, **record, "screenshot": f"{stem}.png" if png else None,
                "think_ms": dec.think_ms, "usage": dec.usage,
                "truth": {"category": obs.category, "used": len(obs.used_answers),
                          "dom_prompt": dom.get("prompt"), "dom_status": dom.get("status")},
            }) + "\n")

    def close(self) -> None:
        if self._screen is not None:
            self._screen.close()
            self._screen = None
