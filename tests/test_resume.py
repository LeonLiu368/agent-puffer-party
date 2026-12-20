"""An aborted game, resumed, ends the same as the game that never stopped."""
import json
import random

import pytest

from puffer_bench.agents.base import Action, Agent
from puffer_bench.agents.openrouter import AdapterError
from puffer_bench.categories import DEFAULT_BANK, load_bank
from puffer_bench.resume import resume_game, same_prefix
from puffer_bench.rules import PRESETS, Settings
from puffer_bench.runner import strip_wall
from puffer_bench.simulator import Game
from puffer_bench.swap import make_policy

CATS = load_bank(DEFAULT_BANK)
BANK = {c.id: c for c in CATS}


class Picky(Agent):
    """Stateless, like the API players: the answer depends only on what it sees.
    Skill k: picks the k-th unused answer, so weak players miss sometimes."""

    def __init__(self, name, k, fail_after=None):
        self._name, self.k, self.fail_after, self.calls = name, k, fail_after, 0

    @property
    def name(self):
        return self._name

    def act(self, obs):
        self.calls += 1
        if self.fail_after is not None and self.calls > self.fail_after:
            raise AdapterError(f"{self._name}: http 429")
        cat = next(c for c in CATS if c.id == obs.category_id)
        free = [a for a in cat.answers if cat.validator.check(a).canonical not in obs.used_answers]
        n = len(obs.my_answers) + obs.attempts_this_turn
        text = free[self.k * 7 % len(free)] if free and (n + self.k) % 4 else "zzz not an answer"
        return Action(text, elapsed_ms=3000 + 400 * self.k + 50 * (n % 5), usage={"cost_usd": 0.001})


def config():
    return {"players": [f"p{i}" for i in range(4)], "bank": str(DEFAULT_BANK), "timing": "virtual",
            "max_turns": 300, "preset": "bench", "swap": "pool_or_pops"}


def seated(seed):
    # resume_game seats players like runner.play_one: shuffle the spec list by seed
    order = config()["players"]
    random.Random(seed).shuffle(order)
    return order


def test_resumed_game_matches_the_uninterrupted_one():
    seed = 7
    order = seated(seed)
    # play the game with that seat order, once whole and once cut off at call 20 of seat 1
    def game(fail_after=None):
        agents = [Picky(n, int(n[1:]), fail_after if i == 1 else None) for i, n in enumerate(order)]
        # old swap rule: these players are too good to lose otherwise, so the game would
        # not end. resume_game reads the rule back from the log.
        s = Settings(timing="virtual", max_turns=300, swap_on_empty=False, **PRESETS["bench"])
        return Game(agents, CATS, seed, make_policy("pool_or_pops"), s).play()

    whole, cut = game(), game(fail_after=20)
    assert whole.events[0]["rules"]["swap_on_empty"] is False
    assert whole.status == "done" and cut.status == "aborted"
    old = json.loads(json.dumps(cut.events))

    # offline replay stops at the same place, with the same log
    r, _ = resume_game(old, config(), offline=True)
    assert same_prefix(old, r.events)[0]

    # live: the rest is played by fresh agents
    r, agents = resume_game(old, config(), live_agent=lambda spec, bank: Picky(spec, int(spec[1:])))
    assert r.status == "done" and sum(a.live_calls for a in agents) > 0
    assert strip_wall(json.loads(json.dumps(r.events))) == strip_wall(json.loads(json.dumps(whole.events)))
    assert r.places == whole.places


def test_replay_that_goes_another_way_is_caught():
    seed = 7
    order = seated(seed)
    agents = [Picky(n, int(n[1:]), 20 if i == 1 else None) for i, n in enumerate(order)]
    s = Settings(timing="virtual", max_turns=300, **PRESETS["bench"])
    old = json.loads(json.dumps(Game(agents, CATS, seed, make_policy("pool_or_pops"), s).play().events))
    a = next(e for e in old if e["event"] == "attempt" and e["result"] == "valid")
    a["spent_ms"] += 60000          # longer than any fuse: it pops on this answer: the game goes another way
    with pytest.raises(RuntimeError, match="another way"):
        resume_game(old, config(), offline=True)


def test_cost_cap_aborts_between_turns_and_resume_finishes_it():
    seed = 7
    order = seated(seed)

    def game(cap=None):
        agents = [Picky(n, int(n[1:])) for n in order]
        s = Settings(timing="virtual", max_turns=300, swap_on_empty=False, max_game_usd=cap,
                     **PRESETS["bench"])
        return Game(agents, CATS, seed, make_policy("pool_or_pops"), s).play()

    whole, cut = game(), game(cap=0.03)       # Picky costs $0.001 per call
    assert whole.status == "done"
    assert cut.status == "aborted" and cut.error.startswith("cost cap")
    assert cut.events[-2]["event"] != "attempt"          # stopped between turns, not mid-turn
    spent = sum(e["usage"]["cost_usd"] for e in cut.events if e["event"] == "attempt")
    assert 0.03 <= spent < 0.04

    old = json.loads(json.dumps(cut.events))
    r, _ = resume_game(old, config(), offline=True)
    assert same_prefix(old, r.events)[0]
    r, agents = resume_game(old, config(), live_agent=lambda spec, bank: Picky(spec, int(spec[1:])))
    assert r.status == "done"
    assert strip_wall(json.loads(json.dumps(r.events))) == strip_wall(json.loads(json.dumps(whole.events)))
