"""Run matches and report metrics.

    python -m puffer_bench.runner --players bot:plankton bot:deep bot:plankton \
        --games 100 --seed 1 --out runs/demo

Player specs:
    bot:plankton | bot:deep
    openrouter:<model id>[@provider1,provider2]   (needs OPENROUTER_API_KEY)
"""
from __future__ import annotations

import argparse
import json
import math
import random
import statistics
import sys
from collections import defaultdict
from pathlib import Path
from typing import Callable

from .agents.base import Agent
from .agents.bots import make_bot
from .agents.openrouter import parse_spec
from .categories import DEFAULT_BANK, Category, load_bank
from .rules import PRESETS, Settings
from .simulator import Game, GameResult
from .swap import make_policy


def strip_wall(events: list[dict]) -> list[dict]:
    """Events without wall_ms: real call time differs run to run, everything else must not."""
    return [{k: v for k, v in e.items() if k != "wall_ms"} for e in events]


def speed_for(agent, speeds: dict | None, explicit: bool = False) -> dict | None:
    """Measured speed for an OpenRouter player from a --speeds table (see speedfit).
    Keys tried: label, model@providers, model. Options written in the spec win."""
    if not speeds or explicit:
        return None
    keys = [agent.label] if agent.label else []
    if agent.provider_order:
        keys.append(f"{agent.model}@{','.join(agent.provider_order).lower()}")
    keys.append(agent.model)
    return next((speeds[k] for k in keys if k in speeds), None)


def make_agent(spec: str, bank: dict[str, Category], opts: dict | None = None) -> Agent:
    opts = opts or {}
    if spec.startswith("bot:"):
        return make_bot(spec[4:], bank)
    if spec.startswith("openrouter:"):
        agent = parse_spec(spec)
        agent.base_url = opts.get("base_url")
        sp = speed_for(agent, opts.get("speeds"), explicit="ms_per_token=" in spec or "base_ms=" in spec)
        if sp:
            agent.base_ms, agent.ms_per_token = sp["base_ms"], sp["ms_per_token"]
        return agent
    if spec.startswith(("cua:", "cua-bot:")):
        from .cua import make_cua_agent
        return make_cua_agent(spec, bank, base_url=opts.get("base_url"),
                              max_steps=opts.get("cua_max_steps", 6))
    raise ValueError(f"unknown player spec {spec!r}")


def play_one(specs: list[str], categories: list[Category], game_seed: int, swap: str,
             settings: Settings | None, opts: dict | None = None) -> GameResult:
    """One game with fresh agents. Seats are shuffled by the game seed."""
    opts = opts or {}
    bank = {c.id: c for c in categories}
    order = list(specs)
    random.Random(game_seed).shuffle(order)          # fair seats
    agents = [make_agent(s, bank, opts) for s in order]
    if opts.get("traj_dir"):
        for a in agents:
            if hasattr(a, "trajectory_dir"):
                a.trajectory_dir = str(Path(opts["traj_dir"]) / f"game_{game_seed}")
    try:
        return Game(agents, categories, game_seed, make_policy(swap), settings).play()
    finally:
        for a in agents:
            a.close()


# Worker processes keep the category bank so it is sent once, not per game.
_W: dict = {}


def _init_worker(categories, swap, settings, opts) -> None:
    _W.update(categories=categories, swap=swap, settings=settings, opts=opts)


def _work(args) -> GameResult:
    specs, game_seed = args
    return play_one(specs, _W["categories"], game_seed, _W["swap"], _W["settings"], _W["opts"])


def game_cost(r: GameResult) -> float:
    return sum((e.get("usage") or {}).get("cost_usd") or 0.0 for e in r.events if e["event"] == "attempt")


def run_games(specs: list[str], categories: list[Category], games: int, seed: int,
              swap: str = "pool_or_pops", settings: Settings | None = None,
              workers: int = 1, opts: dict | None = None, *, skip: set[int] | frozenset = frozenset(),
              on_result: Callable[[GameResult], None] | None = None,
              budget_usd: float | None = None) -> list[GameResult]:
    """Play `games` games. Results are the same for any number of workers.
    skip: game seeds already played (resume). on_result: called as each game ends (save it now).
    budget_usd: start no new game once this run's API cost reaches it."""
    master = random.Random(seed)
    seeds = [master.randrange(2**31) for _ in range(games)]
    todo = [s for s in seeds if s not in skip]
    results: dict[int, GameResult] = {}
    spent = 0.0

    def done(r: GameResult) -> bool:
        nonlocal spent
        results[r.seed] = r
        spent += game_cost(r)
        if on_result:
            on_result(r)
        over = budget_usd is not None and spent >= budget_usd
        if over:
            print(f"budget reached: ${spent:.2f} >= ${budget_usd:.2f}, starting no new games", file=sys.stderr)
        return over

    if workers <= 1:
        for s in todo:
            if done(play_one(specs, categories, s, swap, settings, opts)):
                break
    else:
        import multiprocessing as mp
        from concurrent.futures import ProcessPoolExecutor, as_completed
        ctx = mp.get_context("spawn")   # a fresh process per worker: safe with Playwright
        with ProcessPoolExecutor(workers, mp_context=ctx, initializer=_init_worker,
                                 initargs=(categories, swap, settings, opts)) as ex:
            futs = [ex.submit(_work, (specs, s)) for s in todo]
            stopped = False
            for f in as_completed(futs):
                if f.cancelled():
                    continue
                if done(f.result()) and not stopped:
                    stopped = True
                    for g in futs:
                        g.cancel()      # games already running still finish and are kept
    return [results[s] for s in seeds if s in results]


def load_games(path: Path) -> list[GameResult]:
    """Games saved in an events.jsonl, as GameResults (for --resume)."""
    by_seed: dict[int, list[dict]] = defaultdict(list)
    with path.open() as f:
        for line in f:
            if line.strip():
                e = json.loads(line)
                by_seed[e["game_seed"]].append(e)
    out = []
    for gs, evs in by_seed.items():
        end = next((e for e in evs if e["event"] == "game_end"), None)
        start = next((e for e in evs if e["event"] == "game_start"), None)
        if not end or not start:
            continue                    # cut off mid-game: play it again
        events = [{k: v for k, v in e.items() if k != "game_seed"} for e in evs]
        out.append(GameResult(gs, end["status"], {int(k): v for k, v in end["places"].items()},
                              {int(k): v for k, v in start["players"].items()}, events, end.get("error")))
    return out


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return (0.0, 0.0)
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (max(0.0, c - h), min(1.0, c + h))


def pct(xs: list[float], q: float) -> float:
    if not xs:
        return float("nan")
    xs = sorted(xs)
    i = min(len(xs) - 1, max(0, math.ceil(q * len(xs)) - 1))
    return xs[i]


def summarize(results: list[GameResult]) -> dict[str, dict]:
    acc: dict[str, dict] = defaultdict(lambda: defaultdict(float))
    turn_ms: dict[str, list[float]] = defaultdict(list)
    for r in results:
        if r.status == "aborted":
            continue
        n = len(r.places)
        for seat, name in r.names.items():
            a = acc[name]
            a["seats"] += 1
            a["wins"] += 1 if r.places[seat] == 1 else 0
            a["place_norm"] += (r.places[seat] - 1) / (n - 1)
        for e in r.events:
            if "seat" not in e:
                continue
            a = acc[r.names[e["seat"]]]
            if e["event"] == "attempt":
                a["attempts"] += 1
                a[e["result"]] += 1
                if e["result"] == "valid":
                    a["points"] += e["points"]
                    a["hearts_gained"] += 1 if e["heart_gained"] else 0
                u = e.get("usage") or {}
                a["cut_off"] += 1 if (u.get("cut_off") or u.get("cut_off_steps")) else 0
                a["think_tokens"] += u.get("reasoning_tokens") or 0
                a["out_tokens"] += u.get("completion_tokens") or 0
                cost = u.get("cost_usd")
                if cost:
                    a["cost_usd"] += cost
            elif e["event"] == "turn_end":
                a["turns"] += 1
                a["pops"] += 1 if e["outcome"] == "pop" else 0
                turn_ms[r.names[e["seat"]]].append(e["held_ms"])
    out = {}
    for name, a in acc.items():
        seats, turns, valid = a["seats"], max(1, a["turns"]), a["valid"]
        lo, hi = wilson(int(a["wins"]), int(seats))
        answered = a["valid"] + a["invalid"] + a["repeat"] + a["shallow"]
        out[name] = {
            "games": int(seats),
            "win_rate": a["wins"] / seats if seats else 0.0,
            "win_rate_ci95": [round(lo, 3), round(hi, 3)],
            "avg_place_norm": a["place_norm"] / seats if seats else 0.0,
            "valid_rate": valid / answered if answered else 0.0,
            "repeats_per_100_turns": 100 * a["repeat"] / turns,
            # rare preset: share of answers rejected as below the rarity floor
            "too_common_rate": a["shallow"] / answered if answered else 0.0,
            "out_tokens_per_attempt": a["out_tokens"] / a["attempts"] if a["attempts"] else 0.0,
            "think_tokens_per_attempt": a["think_tokens"] / a["attempts"] if a["attempts"] else 0.0,
            "pops_per_100_turns": 100 * a["pops"] / turns,
            "meter_rate": a["points"] / valid if valid else 0.0,
            "hearts_earned_per_game": a["hearts_gained"] / seats if seats else 0.0,
            "turn_ms_p50": pct(turn_ms[name], 0.5),
            "turn_ms_p95": pct(turn_ms[name], 0.95),
            "cost_usd_per_game": a["cost_usd"] / seats if seats else 0.0,
            # attempts where the model hit max_tokens before answering: raise max_tokens or set reasoning
            "cut_off_rate": a["cut_off"] / a["attempts"] if a["attempts"] else 0.0,
        }
    return out


def print_table(summary: dict[str, dict], results: list[GameResult]) -> None:
    done = sum(r.status == "done" for r in results)
    print(f"\n{len(results)} games ({done} done, "
          f"{sum(r.status == 'aborted' for r in results)} aborted, "
          f"{sum(r.status == 'max_turns' for r in results)} hit max turns)\n")
    cols = [("agent", 22), ("games", 6), ("win%", 6), ("win 95% CI", 12), ("place", 6), ("valid%", 7),
            ("rep/100", 8), ("pop/100", 8), ("meter", 6), ("hearts+", 8), ("turn p50", 9), ("$/game", 7)]
    print(" ".join(h.ljust(w) for h, w in cols))
    for name, m in sorted(summary.items(), key=lambda kv: kv[1]["avg_place_norm"]):   # rank by place: steadier than wins in few games
        row = [name[:21], m["games"], f"{100 * m['win_rate']:.1f}",
               f"{100 * m['win_rate_ci95'][0]:.0f}-{100 * m['win_rate_ci95'][1]:.0f}",
               f"{m['avg_place_norm']:.2f}", f"{100 * m['valid_rate']:.1f}",
               f"{m['repeats_per_100_turns']:.1f}", f"{m['pops_per_100_turns']:.1f}",
               f"{m['meter_rate']:.0f}", f"{m['hearts_earned_per_game']:.2f}",
               f"{m['turn_ms_p50'] / 1000:.1f}s", f"{m['cost_usd_per_game']:.4f}"]
        print(" ".join(str(v).ljust(w) for v, (_, w) in zip(row, cols)))
    print("\nplace: 0 = always first, 1 = always last. meter: points per valid answer.")
    for name, m in summary.items():
        if m["cut_off_rate"] > 0.02:
            print(f"warning: {name} hit max_tokens before answering in {100 * m['cut_off_rate']:.0f}% "
                  f"of attempts. Add ?max_tokens=... or ?reasoning=off to its spec.")


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--players", nargs="+", required=True)
    ap.add_argument("--games", type=int, default=100)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--swap", default="pool_or_pops", help="always | never | pool:F | pops:N | random:P | pool_or_pops:F:N")
    ap.add_argument("--preset", default="official", choices=sorted(PRESETS),
                    help="official = real defaults; bench = no heart refill + 1 life; rare = bench + rare answers and rarer only")
    ap.add_argument("--timing", default="virtual", choices=["virtual", "wall"])
    ap.add_argument("--max-turns", type=int, default=Settings.max_turns,
                    help="end a game after this many turns; places then go by hearts, then meter")
    ap.add_argument("--bank", default=str(DEFAULT_BANK))
    ap.add_argument("--out", default=None, help="folder for events.jsonl + summary.json")
    ap.add_argument("--check-replay", action="store_true", help="play every game twice and compare logs")
    ap.add_argument("--workers", type=int, default=1, help="parallel game processes (each has its own browser)")
    ap.add_argument("--base-url", default=None,
                    help="OpenAI-compatible server for openrouter:/cua: players, e.g. http://gpu-box:8000/v1 (vLLM)")
    ap.add_argument("--cua-max-steps", type=int, default=6, help="model calls per attempt for cua: players")
    ap.add_argument("--traj", default=None, help="folder for cua screenshots + steps.jsonl")
    ap.add_argument("--speeds", default=None,
                    help="JSON from `python -m puffer_bench.speedfit`: measured base_ms and ms_per_token per model")
    ap.add_argument("--resume", action="store_true",
                    help="continue a run in --out: keep its finished games, replay aborted or cut-off ones")
    ap.add_argument("--budget-usd", type=float, default=None,
                    help="start no new game once this run's API cost reaches this many dollars")
    ap.add_argument("--max-game-usd", type=float, default=None,
                    help="abort a game once its own API cost reaches this; finish it later with resume.py")
    args = ap.parse_args(argv)
    opts = {"base_url": args.base_url, "cua_max_steps": args.cua_max_steps, "traj_dir": args.traj}
    if args.speeds:
        opts["speeds"] = json.loads(Path(args.speeds).read_text())["speeds"]

    cats = load_bank(args.bank)
    settings = Settings(timing=args.timing, max_turns=args.max_turns, max_game_usd=args.max_game_usd,
                        **PRESETS[args.preset])

    out = Path(args.out) if args.out else None
    prior: list[GameResult] = []
    write_game = None
    if out:
        out.mkdir(parents=True, exist_ok=True)
        ev_path = out / "events.jsonl"
        if args.resume and ev_path.exists():
            prior = [r for r in load_games(ev_path) if r.status != "aborted"]   # aborted: play again
            print(f"resume: {len(prior)} games already saved in {ev_path}")
        elif ev_path.exists() and ev_path.stat().st_size:
            sys.exit(f"{ev_path} exists. Use --resume to continue it, or pick a new --out.")
        with ev_path.open("w") as f:            # keep only whole, non-aborted games
            for r in prior:
                for e in r.events:
                    f.write(json.dumps({"game_seed": r.seed, **e}) + "\n")

        def write_game(r: GameResult) -> None:  # save each game the moment it ends
            with ev_path.open("a") as f:
                for e in r.events:
                    f.write(json.dumps({"game_seed": r.seed, **e}) + "\n")
            print(f"game {r.seed}: {r.status}, ${game_cost(r):.3f}", file=sys.stderr)

    new = run_games(args.players, cats, args.games, args.seed, args.swap, settings, args.workers, opts,
                    skip={r.seed for r in prior}, on_result=write_game, budget_usd=args.budget_usd)
    master = random.Random(args.seed)
    order = {master.randrange(2**31): i for i in range(args.games)}
    results = sorted(prior + new, key=lambda r: order.get(r.seed, len(order)))
    summary = summarize(results)
    print_table(summary, results)
    total = sum(game_cost(r) for r in new)
    print(f"\nAPI cost this run: ${total:.2f}")

    if args.check_replay:
        again = run_games(args.players, cats, args.games, args.seed, args.swap, settings, args.workers,
                          {**opts, "traj_dir": None})
        same = all(strip_wall(a.events) == strip_wall(b.events) for a, b in zip(results, again))
        print(f"\nreplay check: {'PASS, all games identical' if same else 'FAIL, logs differ'}")
        if not same:
            sys.exit(1)

    if out:
        (out / "summary.json").write_text(json.dumps({
            "config": vars(args), "games": len(results), "agents": summary}, indent=2))
        from .viewer import write_replay
        write_replay([{"seed": r.seed, "events": [{"game_seed": r.seed, **e} for e in r.events]} for r in results],
                     out / "replay.html", args.bank)
        print(f"\nwrote {out / 'events.jsonl'}, {out / 'summary.json'} and {out / 'replay.html'}")


if __name__ == "__main__":
    main()
