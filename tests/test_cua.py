"""CUA track: action parsing, a fake vision model through a real browser, and runner wiring."""
from __future__ import annotations

import json
import random

import pytest

from puffer_bench.agents.base import Observation, PlayerView
from puffer_bench.categories import DEFAULT_BANK, load_bank
from puffer_bench.cua.policies import parse_actions
from puffer_bench.rules import PRESETS, Settings
from puffer_bench.runner import run_games, strip_wall, summarize


# ---------- parsing (no browser) ----------

@pytest.mark.parametrize("text,n,note", [
    ('{"actions": [{"type": "type", "text": "cod"}, {"type": "key", "key": "Enter"}]}', 2, ""),
    ('```json\n{"actions": [{"type": "key", "key": "Enter"}]}\n```', 1, ""),
    ('Sure! {"type": "type", "text": "cod"} done', 1, ""),
    ('[{"type": "type", "text": "cod"}]', 1, ""),
    ('I think the answer is cod.', 0, "parse_error"),
    ('{"actions": []}', 0, "no actions in reply"),
])
def test_parse_actions(text, n, note):
    acts, got = parse_actions(text)
    assert len(acts) == n
    assert got == note


# ---------- browser tests ----------

def _browser_ok() -> bool:
    try:
        from puffer_bench.cua.browser import shared_browser
        shared_browser()
        return True
    except Exception:
        return False


needs_browser = pytest.mark.skipif(not _browser_ok(), reason="Playwright/Chromium not available")


def _obs(**kw) -> Observation:
    base = dict(category="Name a fish", category_id="fish", used_answers=["Cod", "Tuna"], my_seat=1,
                my_hearts=1, my_meter=40, meter_target=5000, held_for_ms=1200.0, last_reject=None,
                last_reject_reason=None, attempts_this_turn=0,
                players=[PlayerView(0, "alice", 1, True), PlayerView(1, "me", 1, True)])
    base.update(kw)
    return Observation(**base)


class FakeModel:
    """Returns scripted replies and records request bodies."""

    def __init__(self, replies: list[str], tokens: int = 20):
        self.replies = list(replies)
        self.tokens = tokens
        self.bodies: list[dict] = []

    def __call__(self, url, headers, body):
        self.bodies.append(body)
        text = self.replies.pop(0) if self.replies else "{}"
        return 200, {"choices": [{"message": {"content": text}}],
                     "usage": {"prompt_tokens": 900, "completion_tokens": self.tokens, "cost": 0.001}}


def _vision_agent(fake: FakeModel, **kw):
    from puffer_bench.cua.agent import BrowserSeatAgent
    from puffer_bench.cua.policies import VisionPolicy
    pol = VisionPolicy(model="test/vision", api_key="dummy", transport=fake, sleep=lambda s: None)
    agent = BrowserSeatAgent(pol, **kw)
    agent.reset(1, random.Random(0))
    return agent


@needs_browser
def test_vision_policy_clicks_types_and_submits():
    fake = FakeModel(['{"actions": [{"type": "click", "x": 300, "y": 235}, '
                      '{"type": "type", "text": "Salmon"}, {"type": "key", "key": "Enter"}]}'])
    agent = _vision_agent(fake, autofocus=False)
    try:
        act = agent.act(_obs())
    finally:
        agent.close()
    assert act.answer == "Salmon"
    # think = 1500 + 20 tokens * 20 ms; act = click 150 + 6 chars * 70 + key 60
    assert act.elapsed_ms == pytest.approx(1500 + 400 + 150 + 420 + 60)
    assert act.usage["steps"] == 1 and act.usage["submitted"] is True
    assert act.usage["cost_usd"] == pytest.approx(0.001)
    content = fake.bodies[0]["messages"][1]["content"]
    assert content[1]["image_url"]["url"].startswith("data:image/png;base64,")


@needs_browser
def test_unfocused_typing_does_not_submit_then_recovers():
    # Step 1: types without clicking the box (autofocus off) -> nothing lands.
    # Step 2: a bad reply. Step 3: clicks, types, presses Enter.
    fake = FakeModel([
        '{"actions": [{"type": "type", "text": "Salmon"}, {"type": "key", "key": "Enter"}]}',
        'hmm',
        '{"actions": [{"type": "click", "x": 300, "y": 235}, {"type": "type", "text": "Pike"}, '
        '{"type": "key", "key": "Enter"}]}',
    ])
    agent = _vision_agent(fake, autofocus=False)
    try:
        act = agent.act(_obs())
    finally:
        agent.close()
    assert act.answer == "Pike"
    assert act.usage["steps"] == 3
    # the history the model saw on its last step lists the two earlier steps
    text = fake.bodies[2]["messages"][1]["content"][0]["text"]
    assert "step 1" in text and "step 2" in text


@needs_browser
def test_no_submission_after_max_steps_is_empty_answer():
    fake = FakeModel(['{"actions": [{"type": "wait", "ms": 100}]}'] * 5)
    agent = _vision_agent(fake, max_steps=3)
    try:
        act = agent.act(_obs())
    finally:
        agent.close()
    assert act.answer == ""
    assert act.usage["steps"] == 3 and act.usage["submitted"] is False
    assert len(fake.bodies) == 3


@needs_browser
def test_disallowed_key_is_skipped_and_page_shows_reject():
    from puffer_bench.cua.browser import SeatScreen
    scr = SeatScreen()
    try:
        scr.render({**_obs(last_reject="Nemo", last_reject_reason="invalid").to_dict(), "autofocus": True})
        snap = scr.snapshot()
        assert snap["prompt"] == "Name a fish"
        assert "Nemo" in snap["status"] and snap["input_focused"]
        assert scr.apply({"type": "key", "key": "F12"}).startswith("skipped")
        assert scr.apply({"type": "teleport"}).startswith("skipped")
        assert scr.submission() is None
    finally:
        scr.close()


@needs_browser
def test_cua_bot_games_replay_exactly():
    cats = load_bank(DEFAULT_BANK)
    s = Settings(**PRESETS["bench"], dive_every_turns=30, strikes_per_turn=3)
    specs = ["cua-bot:deep", "cua-bot:plankton", "bot:plankton"]
    a = run_games(specs, cats, games=2, seed=3, settings=s)
    b = run_games(specs, cats, games=2, seed=3, settings=s)
    assert [strip_wall(r.events) for r in a] == [strip_wall(r.events) for r in b]
    assert all(r.status == "done" for r in a)
    assert "cua-deep-bot" in summarize(a)


def test_workers_give_same_results():
    cats = load_bank(DEFAULT_BANK)
    s = Settings(**PRESETS["bench"])
    specs = ["bot:deep", "bot:plankton", "bot:plankton"]
    one = run_games(specs, cats, games=4, seed=11, settings=s, workers=1)
    two = run_games(specs, cats, games=4, seed=11, settings=s, workers=2)
    assert json.dumps([strip_wall(r.events) for r in one]) == json.dumps([strip_wall(r.events) for r in two])


def test_spec_options():
    from puffer_bench.agents.openrouter import parse_spec
    a = parse_spec("openrouter:x/y@p1,p2?reasoning=off&max_tokens=99&label=Y")
    assert (a.model, a.provider_order, a.reasoning, a.max_tokens, a.name) == ("x/y", ["p1", "p2"], {"enabled": False}, 99, "Y")
    with pytest.raises(ValueError):
        parse_spec("openrouter:x/y?bogus=1")


def test_cua_spec_options():
    from puffer_bench.cua import make_cua_agent
    a = make_cua_agent("cua:x/y?reasoning=low&label=Z", {})
    assert a.policy.reasoning == {"effort": "low"} and a.name == "Z" and a.policy.provider_order is None
