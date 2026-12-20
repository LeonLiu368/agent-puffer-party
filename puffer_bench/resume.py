"""Finish an aborted game from where it stopped.

The game is played again from turn 1 with the same seed. Each player first
gives back its logged answers, in order, with the logged time and usage, so
the game reaches the abort point in exactly the same state. From there the
real model answers. The players only see the Observation (no chat history),
so the continued game is the same as if it had never stopped.

    # free: check that the replay rebuilds the logged game exactly
    python -m puffer_bench.resume runs/rep/s2-r3 --verify
    # live: finish the game (costs API money)
    OPENROUTER_API_KEY=... python -m puffer_bench.resume runs/rep/s2-r3 --out runs/rep/s2-r3-resumed
"""
from __future__ import annotations

import argparse
import json
import random
import sys
from collections import defaultdict, deque
from pathlib import Path

from .agents.base import Action, Agent, Observation
from .agents.openrouter import AdapterError
from .categories import load_bank
from .rules import PRESETS, Settings
from .runner import game_cost, make_agent, strip_wall
from .simulator import Game, GameResult
from .swap import make_policy


class OfflineAgent(Agent):
    """Stands in for the live model in --verify: any call past the script stops the game."""

    def __init__(self, name: str):
        self._name = name

    @property
    def name(self) -> str:  # type: ignore[override]
        return self._name

    def act(self, obs: Observation) -> Action:
        raise AdapterError(f"{self._name}: end of script (offline)")


class ScriptedAgent(Agent):
    """Gives back logged attempts in order, then hands over to the live agent."""

    def __init__(self, live: Agent, script: list[dict]):
        self.live = live
        self.script = deque(script)
        self.scripted = 0           # attempts given from the log
        self.live_calls = 0
        self.simulated_time = live.simulated_time

    @property
    def name(self) -> str:  # type: ignore[override]
        return self.live.name

    def reset(self, seat: int, rng: random.Random) -> None:
        self.live.reset(seat, rng)  # same rng calls as the first run

    def act(self, obs: Observation) -> Action:
        if self.script:
            e = self.script.popleft()
            self.scripted += 1
            return Action(answer=e["text"], elapsed_ms=e["spent_ms"], usage=e.get("usage") or {})
        self.live_calls += 1
        return self.live.act(obs)

    def close(self) -> None:
        self.live.close()


def read_game(run: Path, seed: int | None = None) -> list[dict]:
    """The events of one game in run/events.jsonl (the aborted one if no seed is given)."""
    games: dict[int, list[dict]] = defaultdict(list)
    for line in (run / "events.jsonl").read_text().splitlines():
        if line.strip():
            e = json.loads(line)
            games[e["game_seed"]].append({k: v for k, v in e.items() if k != "game_seed"})
    if seed is None:
        aborted = [s for s, evs in games.items() if evs and evs[-1]["event"] == "game_end"
                   and evs[-1]["status"] == "aborted"]
        if len(aborted) != 1:
            sys.exit(f"{run}: found {len(aborted)} aborted games, pick one with --seed")
        seed = aborted[0]
    if sum(1 for e in games[seed] if e["event"] == "game_start") != 1:
        sys.exit(f"{run}: game {seed} has repeat games in one file, split them first")
    return games[seed]


def resume_game(events: list[dict], config: dict, *, offline: bool = False,
                live_agent=None) -> tuple[GameResult, list[ScriptedAgent]]:
    """Play the logged game again, then on with live (or offline) agents.
    live_agent(spec, bank) -> Agent: default runner.make_agent."""
    start, end = events[0], events[-1]
    seed = start["seed"]
    specs = list(config["players"])
    random.Random(seed).shuffle(specs)                # same seats as runner.play_one
    names = {int(k): v for k, v in start["players"].items()}
    cats = load_bank(config["bank"])
    bank = {c.id: c for c in cats}
    scripts: dict[int, list[dict]] = defaultdict(list)
    for e in events:
        if e["event"] == "attempt":
            scripts[e["seat"]].append(e)
    agents = []
    for seat, spec in enumerate(specs):
        if offline:
            live = OfflineAgent(names[seat])
        elif live_agent:
            live = live_agent(spec, bank)
        else:
            live = make_agent(spec, bank, {"base_url": config.get("base_url")})
        if live.name != names[seat]:
            sys.exit(f"seat {seat}: spec gives {live.name!r}, log says {names[seat]!r}")
        agents.append(ScriptedAgent(live, scripts[seat]))
    settings = Settings(timing=config["timing"], max_turns=config["max_turns"],
                        swap_on_empty=start["rules"].get("swap_on_empty", False),  # old logs: old rule
                        **PRESETS[config["preset"]])
    try:
        r = Game(agents, cats, seed, make_policy(config["swap"]), settings).play()
    finally:
        for a in agents:
            a.close()
    left = {a.name: len(a.script) for a in agents if a.script}
    if left:
        raise RuntimeError(f"replay went another way: logged attempts not used {left}")
    return r, agents


def same_prefix(old: list[dict], new: list[dict]) -> tuple[bool, int]:
    """Does the new log start with the old one (without its game_end)? -> (ok, first differing index)."""
    def norm(evs):    # as saved: JSON makes dict keys strings
        return json.loads(json.dumps(strip_wall(evs)))
    a, b = norm(old[:-1]), norm(new[:len(old) - 1])
    for i, (x, y) in enumerate(zip(a, b)):
        if x != y:
            return False, i
    return len(a) == len(b), min(len(a), len(b))


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("run", help="run folder with events.jsonl and summary.json")
    ap.add_argument("--seed", type=int, default=None, help="game seed (default: the one aborted game)")
    ap.add_argument("--verify", action="store_true", help="free: replay the log only, no API calls")
    ap.add_argument("--out", default=None, help="folder for the finished game (live mode)")
    args = ap.parse_args(argv)
    run = Path(args.run)
    config = json.loads((run / "summary.json").read_text())["config"]
    old = read_game(run, args.seed)
    if old[-1]["event"] != "game_end" or old[-1]["status"] != "aborted":
        sys.exit("that game was not aborted")
    turn = max(e["turn"] for e in old if e["event"] == "turn_start")

    # always check first: a replay that goes another way would waste money
    r, agents = resume_game(old, config, offline=True)
    ok, at = same_prefix(old, r.events)
    print(f"replay check: {'PASS' if ok else 'FAIL'}, {len(old) - 1} events, "
          f"{sum(a.scripted for a in agents)} logged attempts, stops at turn {turn}")
    if not ok:
        print(f"  first difference at event {at}:\n  old {old[at]}\n  new {r.events[at]}")
        sys.exit(1)
    if args.verify:
        return
    if not args.out:
        sys.exit("give --out for the finished game")

    r, agents = resume_game(old, config)
    ok, at = same_prefix(old, r.events)
    if not ok:
        sys.exit(f"live run differs from the log before the abort point (event {at})")
    new_cost = game_cost(r) - game_cost(GameResult(r.seed, "", {}, {}, old))
    r.events[-1]["resumed"] = {"from": str(run), "turn": turn, "t_ms": old[-1]["t_ms"],
                               "first_error": old[-1].get("error")}
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    with (out / "events.jsonl").open("w") as f:
        for e in r.events:
            f.write(json.dumps({"game_seed": r.seed, **e}) + "\n")
    (out / "summary.json").write_text(json.dumps({"config": config, "resumed_from": str(run)}, indent=2))
    places = sorted(r.places.items(), key=lambda kv: kv[1])
    print(f"game {r.seed}: {r.status} after resume at turn {turn}, "
          f"{sum(a.live_calls for a in agents)} live calls, ${new_cost:.2f} new cost")
    for seat, place in places:
        print(f"  {place}. {r.names[seat]}")
    from .viewer import write_replay
    write_replay([{"seed": r.seed, "events": [{"game_seed": r.seed, **e} for e in r.events]}],
                 out / "replay.html", config["bank"])
    print(f"wrote {out / 'events.jsonl'} and {out / 'replay.html'}")
    if r.status == "aborted":
        sys.exit(f"aborted again: {r.error}  (resume again from {out})")


if __name__ == "__main__":
    main()
