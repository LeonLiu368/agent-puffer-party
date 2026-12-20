import random

from puffer_bench.agents.base import Action, Agent
from puffer_bench.categories import Category, load_bank, DEFAULT_BANK
from puffer_bench.rules import Settings
from puffer_bench.runner import run_games, strip_wall, summarize
from puffer_bench.simulator import Game
from puffer_bench.swap import Always, Never, PoolThreshold, SwapState, make_policy


def small_cats(n=3):
    cats = []
    for i in range(n):
        answers = {f"Thing{i}x{j:03d}": [] for j in range(60)}
        cats.append(Category(f"c{i}", f"Name a thing {i}", "open", answers, {a: "plankton" for a in answers}))
    return cats


class Scripted(Agent):
    """Plays a fixed list of (answer, ms) moves, then repeats the last one."""
    simulated_time = True

    def __init__(self, name, moves):
        self.name, self.moves, self.i = name, moves, 0
        self.seen = []

    def act(self, obs):
        self.seen.append(obs)
        m = self.moves[min(self.i, len(self.moves) - 1)]
        self.i += 1
        return Action(*m)


class Counter(Agent):
    """Always gives the first unused answer after `ms`."""
    simulated_time = True

    def __init__(self, name, cat, ms):
        self.name, self.cat, self.ms = name, cat, ms

    def act(self, obs):
        for a in self.cat.answers:
            if a not in obs.used_answers:
                return Action(a, self.ms)
        return Action("", self.ms)


def test_slow_player_pops_fast_player_never_does():
    cats = small_cats(1)
    s = Settings(fuse_min_ms=10_000, fuse_max_ms=10_000)
    fast = Counter("fast", cats[0], 500)
    slow = Counter("slow", cats[0], 9_000)
    r = Game([fast, slow], cats * 1, seed=3, swap=Never(), settings=s).play()
    pops = [e for e in r.events if e["event"] == "pop"]
    assert pops and all(r.names[e["seat"]] == "slow" for e in pops)
    assert r.places[0] == 1 and r.places[1] == 2


def test_min_turn_reset_and_fuse_carries():
    cats = small_cats(1)
    s = Settings(fuse_min_ms=20_000, fuse_max_ms=20_000, min_turn_ms=8_000)
    a = Counter("a", cats[0], 7_000)
    b = Counter("b", cats[0], 7_000)
    r = Game([a, b], cats, seed=1, swap=Never(), settings=s).play()
    turns = [e for e in r.events if e["event"] == "turn_end"]
    # 20s fuse: two 7s passes leave 6s, reset to 8s -> third 7s answer still passes
    assert [t["outcome"] for t in turns[:3]] == ["pass", "pass", "pass"]


def test_wrong_answer_keeps_puffer_and_repeat_rejected():
    cats = small_cats(1)
    s = Settings(fuse_min_ms=30_000, fuse_max_ms=30_000)
    first = list(cats[0].answers)[0]
    a = Scripted("a", [("nonsense words", 1000), (first, 1000)] + [("nonsense", 1000)] * 100)
    b = Scripted("b", [(first, 1000)] + [("nonsense", 1000)] * 100)
    g = Game([a, b], cats, seed=0, swap=Never(), settings=s)
    g.rng = random.Random(0)
    r = g.play()
    attempts = [e for e in r.events if e["event"] == "attempt"]
    results = [(r.names[e["seat"]], e["result"]) for e in attempts]
    assert ("a", "invalid") in results
    assert ("b", "repeat") in results or ("a", "repeat") in results


def test_meter_gives_heart():
    cats = small_cats(1)
    cats[0].tiers = {x: "krillion" for x in cats[0].answers}   # 100 points each
    s = Settings(fuse_min_ms=30_000, fuse_max_ms=30_000)
    a = Counter("a", cats[0], 300)
    b = Counter("b", cats[0], 300)
    r = Game([a, b], cats, seed=2, swap=Never(), settings=s).play()
    gains = [e for e in r.events if e.get("heart_gained")]
    assert gains, "6 krillion answers should earn a heart"
    first = gains[0]
    assert first["hearts"] == 3 and first["meter"] == 0


def test_agent_never_sees_fuse():
    cats = small_cats(1)
    a = Scripted("a", [("x", 1000)])
    b = Scripted("b", [("x", 1000)])
    Game([a, b], cats * 2, seed=0, swap=Always()).play()
    d = a.seen[0].to_dict()
    assert not any("fuse" in k for k in d)


def test_swap_policies():
    rng = random.Random(0)
    assert PoolThreshold(0.3).decide(SwapState(1, 80, 100), rng)
    assert not PoolThreshold(0.3).decide(SwapState(1, 10, 100), rng)
    assert Never().decide(SwapState(5, 100, 100), rng)          # exhausted always swaps
    assert make_policy("pops:3").decide(SwapState(3, 0, 10), rng)


def test_bank_loads_and_has_30_categories():
    cats = load_bank(DEFAULT_BANK)
    assert len(cats) == 30
    for c in cats:
        assert c.krillion in c.answers
        assert "plankton" in c.tiers.values()
    # small closed lists may have no deep cuts (every US state is well known)
    assert sum("deepcut" in c.tiers.values() for c in cats) >= 28


def test_bot_games_replay_exactly():
    cats = load_bank(DEFAULT_BANK)
    specs = ["bot:plankton", "bot:deep", "bot:plankton", "bot:deep"]
    r1 = run_games(specs, cats, games=5, seed=11)
    r2 = run_games(specs, cats, games=5, seed=11)
    assert [strip_wall(g.events) for g in r1] == [strip_wall(g.events) for g in r2]
    assert all(g.status in ("done", "max_turns") for g in r1)
    assert all(sorted(g.places.values()) == [1, 2, 3, 4] for g in r1)
    s = summarize(r1)
    assert set(s) == {"plankton-bot", "deep-bot"}


def test_dive_rejects_common_answers():
    cats = small_cats(1)
    names = list(cats[0].answers)
    cats[0].tiers = {a: ("plankton" if i < 30 else "rare") for i, a in enumerate(names)}
    s = Settings(dive_every_turns=1, dive_max_step=2, fuse_min_ms=30_000, fuse_max_ms=30_000)
    a = Scripted("a", [(names[0], 500), (names[40], 500)] + [(names[41], 500)] * 5)
    b = Scripted("b", [(names[1], 500), (names[50], 500)] + [(names[51], 500)] * 5)
    r = Game([a, b], cats, seed=4, swap=Never(), settings=s).play()
    shallow = [e for e in r.events if e.get("result") == "shallow"]
    assert shallow, "plankton answers must be rejected once the floor rises"
    assert any(o.min_tier == "rare" for o in a.seen + b.seen)


def test_fixed_rarity_floor_from_the_first_turn():
    cats = small_cats(1)
    names = list(cats[0].answers)
    cats[0].tiers = {a: ("plankton" if i < 30 else "rare") for i, a in enumerate(names)}
    s = Settings(min_tier="rare", fuse_min_ms=30_000, fuse_max_ms=30_000)
    a = Scripted("a", [(names[0], 500), (names[40], 500)] + [(names[41], 500)] * 5)
    b = Scripted("b", [(names[1], 500), (names[50], 500)] + [(names[51], 500)] * 5)
    r = Game([a, b], cats, seed=4, swap=Never(), settings=s).play()
    first = next(e for e in r.events if e["event"] == "attempt")
    assert first["result"] == "shallow", "a plankton answer is rejected on turn 1"
    assert all(o.min_tier == "rare" for o in a.seen + b.seen)
    assert r.events[0]["rules"]["min_tier"] == "rare"
    assert not any(e["event"] == "dive" for e in r.events)


def test_strikes_pop_the_puffer():
    cats = small_cats(1)
    s = Settings(strikes_per_turn=3, fuse_min_ms=30_000, fuse_max_ms=30_000)
    a = Scripted("a", [("nope", 300)])
    b = Scripted("b", [("nope", 300)])
    r = Game([a, b], cats, seed=5, swap=Never(), settings=s).play()
    first = next(e for e in r.events if e["event"] == "turn_end")
    assert first["outcome"] == "pop" and first["attempts"] == 3
    assert a.seen[0].strikes_left == 3 or b.seen[0].strikes_left == 3


def test_presets_build():
    from puffer_bench.rules import PRESETS
    for p in PRESETS.values():
        Settings(**p)


def test_only_the_rare_preset_has_a_fixed_floor():
    from puffer_bench.rules import PRESETS
    assert Settings().min_tier is None
    assert {k for k, v in PRESETS.items() if Settings(**v).min_tier} == {"rare"}


def test_bank_is_official_only():
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
    from krillion_import import PROMPTS
    raw = __import__("json").loads(DEFAULT_BANK.read_text())
    assert [c["id"] for c in raw] == list(PROMPTS)
    for c in raw:
        assert c["prompt"] == PROMPTS[c["id"]] and c["source_date"] <= "2026-11-30"


def test_import_strips_notes_unless_names_clash():
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
    from krillion_import import build_category
    sheet = {"prompt": "p", "date": "2026-01-01", "answers": {
        "Bulldog (fish)": "deepcut", "Hybrid catfish (A)": "rare", "Hybrid catfish (B)": "rare",
        "Salmon": "plankton", "Salmon (Atlantic)": "schooler"}}
    names = {a["answer"]: a["aliases"] for a in build_category("x", sheet)["answers"]}
    assert names["Bulldog"] == ["Bulldog (fish)"]
    assert "Hybrid catfish (A)" in names and "Hybrid catfish (B)" in names
    assert "Salmon" in names and "Salmon (Atlantic)" in names


def test_category_noun_is_optional():
    c = {x.id: x for x in load_bank(DEFAULT_BANK)}
    hats = c["headwear"].validator
    assert hats.check("Bowler").canonical == "Bowler hat"
    assert hats.check("Fedora hat").canonical == "Fedora"
    assert c["fruits"].validator.check("Passion").canonical is None   # "fruit" is never dropped


class Knower(Agent):
    """Knows every category: gives the first unused answer of the current one."""
    simulated_time = True

    def __init__(self, name, cats, ms=500):
        self.name, self.ms = name, ms
        self.by_id = {c.id: c for c in cats}

    def act(self, obs):
        for a in self.by_id[obs.category_id].answers:
            if a not in obs.used_answers:
                return Action(a, self.ms)
        return Action("Pass", self.ms)


def tiny_cats(n=3, size=4):
    cats = []
    for i in range(n):
        answers = {f"Tiny{i}x{j}": [] for j in range(size)}
        cats.append(Category(f"t{i}", f"Name a tiny {i}", "open", answers, {a: "plankton" for a in answers}))
    return cats


def test_empty_category_changes_at_once_no_forced_pop():
    cats = tiny_cats()
    players = [Knower(f"k{i}", cats) for i in range(3)]
    s = Settings(max_turns=30)
    r = Game(players, cats, seed=5, swap=Never(), settings=s).play()
    ev = r.events
    assert ev[0]["rules"]["swap_on_empty"] is True
    assert not [e for e in ev if e["event"] == "pop"]          # nobody is ever stuck
    swaps = [i for i, e in enumerate(ev) if e["event"] == "category"]
    assert swaps and all(ev[i]["reason"] == "empty" for i in swaps)
    for i in swaps:   # the swap comes right after the last answer, before the next turn
        before = [e for e in ev[:i] if e["event"] != "bank_recycled"][-1]
        assert before["event"] == "attempt" and before["result"] == "valid"


def test_old_rule_forces_a_pop_on_an_empty_category():
    cats = tiny_cats()
    players = [Knower(f"k{i}", cats) for i in range(3)]
    s = Settings(max_turns=30, swap_on_empty=False)
    r = Game(players, cats, seed=5, swap=Never(), settings=s).play()
    first_pop = next(i for i, e in enumerate(r.events) if e["event"] == "pop")
    valid = [e for e in r.events[:first_pop] if e["event"] == "attempt" and e["result"] == "valid"]
    assert len(valid) == 4   # all 4 answers used, then the holder had to pop
