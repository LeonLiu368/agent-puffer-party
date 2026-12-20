"""Build the site's home page: leaderboard, games and method.

    python site/home.py site/data/v9-9-games.jsonl -o _site/index.html --replays replays.html

All numbers come from the events file, so the page always matches the replays.
"""
from __future__ import annotations

import argparse
import html
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from puffer_bench.agents.openrouter import system_prompt  # noqa: E402
from puffer_bench.categories import DEFAULT_BANK, load_bank  # noqa: E402
from puffer_bench.rules import TIER_POINTS, TIERS  # noqa: E402
from puffer_bench.runner import wilson  # noqa: E402
from puffer_bench.viewer import group_events  # noqa: E402

TIER_NAME = {"plankton": "plankton", "tooclever": "too clever", "schooler": "schooler",
             "rare": "rare", "deepcut": "deep cut", "krillion": "krillion"}
PROVIDER = {"anthropic": "Anthropic", "openai": "OpenAI", "google": "Google", "qwen": "Alibaba",
            "moonshotai": "Moonshot AI", "deepseek": "DeepSeek", "x-ai": "xAI", "mistralai": "Mistral"}
REPO = "https://github.com/LeonLiu368/agent-puffer-party"
e = html.escape
# one real turn's message (prompt v9), from a pilot game
EXAMPLE = """Category: Name a gemstone
Already used (not allowed): Ruby, Sapphire, Kunzite, Spinel
Your hearts: 1. Your meter: 95/5000.
You have held the puffer for 3.1 s.
Your answers in this category: Sapphire (accepted, plankton, 10 pts), Serendibite (rejected, not accepted), Kunzite (accepted, deep cut, 85 pts), Jeremejevite (rejected, not accepted, this turn).
Other players' answers in this category: Ruby (accepted, plankton, 10 pts), Mercury (rejected, not accepted), Spinel (accepted, rare, 60 pts).
Players still in: 8."""


def stats(games: list[dict]) -> tuple[list[dict], list[dict], dict]:
    m: dict[str, dict] = defaultdict(lambda: {"games": 0, "wins": 0, "places": [], "tries": 0, "valid": 0,
                                              "tiers": Counter(), "spent": [], "cost": 0.0, "points": 0,
                                              "model": None, "provider": None})
    rows, total = [], Counter()
    cats_all = {c.id: c.prompt for c in load_bank(DEFAULT_BANK)}
    for gi, g in enumerate(games, start=1):
        ev = g["events"]
        start = next(x for x in ev if x["event"] == "game_start")
        end = next(x for x in ev if x["event"] == "game_end")
        names = {int(k): v for k, v in start["players"].items()}
        places = {int(k): v for k, v in end["places"].items()}
        for seat, name in names.items():
            s = m[name]
            s["games"] += 1
            s["places"].append(places[seat])
            if places[seat] == 1 and end["status"] != "aborted":
                s["wins"] += 1
        cats = [start["category"]] + [x["category"] for x in ev if x["event"] == "category"]
        turns = max((x["turn"] for x in ev if x["event"] == "turn_start"), default=0)
        cost = 0.0
        for x in ev:
            if x["event"] != "attempt":
                continue
            s, u = m[names[x["seat"]]], x.get("usage") or {}
            s["tries"] += 1
            s["spent"].append(x.get("spent_ms") or 0)
            s["cost"] += u.get("cost_usd") or 0
            cost += u.get("cost_usd") or 0
            s["model"] = s["model"] or u.get("spec_model")
            s["provider"] = s["provider"] or u.get("provider")
            if x["result"] == "valid":
                s["valid"] += 1
                s["tiers"][x["tier"]] += 1
                s["points"] += x.get("points") or 0
        total["attempts"] += sum(1 for x in ev if x["event"] == "attempt")
        total["turns"] += turns
        total["ms"] += end["t_ms"]
        win = next((names[k] for k, p in places.items() if p == 1), None)
        rows.append({"n": gi, "seed": g["seed"], "rep": g.get("rep", 1), "winner": win, "turns": turns,
                     "min": end["t_ms"] / 60000, "status": end["status"], "resumed": end.get("resumed"),
                     "cats": [cats_all.get(c, c) for c in cats], "cost": cost,
                     "order": [names[k] for k, _ in sorted(places.items(), key=lambda kv: kv[1])]})
        total["cost"] += cost
    board = []
    for name, s in m.items():
        lo, hi = wilson(s["wins"], s["games"])
        board.append({"name": name, **s, "rate": s["wins"] / s["games"], "lo": lo, "hi": hi,
                      "place": sum(s["places"]) / len(s["places"]),
                      "valid_rate": s["valid"] / max(1, s["tries"]),
                      "sec": sum(s["spent"]) / max(1, len(s["spent"])) / 1000,
                      "ppa": s["points"] / max(1, s["valid"])})
    board.sort(key=lambda r: (-r["rate"], r["place"]))
    total["games"], total["models"] = len(games), len(board)
    return board, rows, total


def mix(tiers: Counter, legend: bool = True) -> str:
    n = sum(tiers.values()) or 1
    parts = [(t, 100 * tiers[t] / n) for t in TIERS if tiers[t]]
    label = ", ".join(f"{TIER_NAME[t]} {p:.0f}%" for t, p in parts)
    bar = "".join(f'<i class="t-{t}" style="width:{p:.2f}%" title="{TIER_NAME[t]}: {p:.1f}% ({tiers[t]})"></i>'
                  for t, p in parts)
    nums = "".join(f'<span><i class="t-{t}"></i>{TIER_NAME[t]} {"<1" if p < 1 else f"{p:.0f}"}%</span>'
                   for t, p in parts if p >= 0.5) if legend else ""
    return f'<div class="mix" role="img" aria-label="{e(label)}">{bar}</div><div class="mixn">{nums}</div>'


def run_seed(game_seed: int) -> str:
    """The runner's --seed behind a game seed (seed 1 -> its first game's seed)."""
    import random
    for s in range(1, 1000):
        if random.Random(s).randrange(2**31) == game_seed:
            return str(s)
    return str(game_seed)


def money(x: float) -> str:
    return "<$0.01" if x < 0.005 else f"${x:.2f}"


VIEWER = (ROOT / "puffer_bench" / "viewer" / "replay.html").read_text()


def _js_object(name: str) -> dict:
    """A JSON-literal const from the replay viewer (ICONS, ICON_PAL), so both pages share one set of icons."""
    start = VIEWER.index(f"const {name} = ") + len(f"const {name} = ")
    obj, _ = json.JSONDecoder().raw_decode(VIEWER[start:])
    return obj


ICONS, ICON_PAL = _js_object("ICONS"), _js_object("ICON_PAL")
VECTOR = dict(re.findall(r"^  (\w+): `(<svg.*?</svg>)`", VIEWER, re.S | re.M))
LOGO_OF = [("claude", r"claude|anthropic"), ("openai", r"gpt|openai"), ("gemini", r"gemini|google"),
           ("grok", r"grok|x-ai"), ("kimi", r"kimi|moonshot"), ("qwen", r"qwen|alibaba"), ("deepseek", r"deepseek")]


def logo(name: str) -> str:
    """The seat icon the replays use for this model, as inline SVG."""
    pv = next((k for k, rx in LOGO_OF if re.search(rx, name.lower())), None)
    if pv in VECTOR:
        return VECTOR[pv].replace("<svg ", '<svg class="logo" ', 1)
    if pv not in ICONS:
        return '<span class="logo"></span>'
    rows, pal = ICONS[pv], ICON_PAL[pv]
    rects = []
    for y, row in enumerate(rows):
        x = 0
        while x < len(row):
            c = row[x]
            if c not in pal:
                x += 1
                continue
            x2 = x
            while x2 < len(row) and row[x2] == c:
                x2 += 1
            rects.append(f'<rect x="{x}" y="{y}" width="{x2 - x}" height="1.02" fill="{pal[c]}"/>')
            x = x2
    w = max(len(r) for r in rows)
    return (f'<svg class="logo" viewBox="0 0 {w} {len(rows)}" shape-rendering="crispEdges" '
            f'aria-hidden="true">{"".join(rects)}</svg>')


def provider_of(model: str | None) -> str:
    return PROVIDER.get((model or "").split("/")[0], (model or "").split("/")[0])


def page(board, games, total, replays: str) -> str:
    lead = board[0]
    rows = []
    for i, r in enumerate(board, start=1):
        rows.append(f"""<tr>
  <td class="rk">{i}</td>
  <td class="mdl"><div class="mw">{logo(r["name"])}<span><b>{e(r["name"])}</b><small>{e(provider_of(r["model"]))}</small></span></div></td>
  <td class="num"><b>{100 * r["rate"]:.0f}%</b><small>{r["wins"]}/{r["games"]} · CI {100 * r["lo"]:.0f}–{100 * r["hi"]:.0f}%</small></td>
  <td class="num" data-l="Avg place">{r["place"]:.2f}</td>
  <td class="num" data-l="Valid">{100 * r["valid_rate"]:.0f}%</td>
  <td class="num" data-l="Pts / answer">{r["ppa"]:.0f}</td>
  <td class="num" data-l="Time / answer">{r["sec"]:.1f} s</td>
  <td class="tm">{mix(r["tiers"])}</td>
</tr>""")
    cards, per_seed = [], Counter(g["seed"] for g in games)
    for g in games:
        tag = ("turn cap · " if g["status"] == "max_turns" else "") + ("resumed" if g["resumed"] else "")
        cards.append(f"""<a class="game" href="{e(replays)}#game-{g["n"]}">
  <span class="gn">GAME {g["n"]}</span>
  <span class="gw">{logo(g["winner"] or "")}{e(g["winner"] or "no winner")} won</span>
  <span class="gm">seed {run_seed(g["seed"])}, game {g["rep"]} of {per_seed[g["seed"]]} · {g["turns"]} turns · {g["min"]:.0f} min</span>
  <span class="gc" title="{e(" → ".join(g["cats"]))}">{len(g["cats"])} categories: {e(" → ".join(c.removeprefix("Name ").removeprefix("a ").removeprefix("an ") for c in g["cats"]))}</span>
  {f'<span class="gt">{e(tag.strip(" ·"))}</span>' if tag else ""}
  <span class="go">Watch replay →</span>
</a>""")
    models = "".join(
        f'<tr><td class="nm">{logo(r["name"])}{e(r["name"])}</td><td><code>{e(r["model"] or "")}</code></td><td>{e(r["provider"] or "")}</td>'
        f'<td class="num">{money(r["cost"] / r["games"])}</td></tr>' for r in board)
    tiers = "".join(f'<tr><td><i class="sw t-{t}"></i>{TIER_NAME[t]}</td><td class="num">{TIER_POINTS[t]}</td>'
                    f'<td>{d}</td></tr>' for t, d in zip(TIERS, [
                        "the answer everyone says", "a famous \u201cobscure\u201d pick", "solid, common enough",
                        "genuinely uncommon", "true obscurity", "the hand-picked gem"]))
    n_resumed = sum(1 for g in games if g["resumed"])
    n_capped = sum(1 for g in games if g["status"] == "max_turns")
    vals = dict(
        system_prompt=e(system_prompt(5000, explain=True)), example=e(EXAMPLE),
        n_models=total["models"], n_games=total["games"], n_answers=f'{total["attempts"]:,}',
        n_turns=f'{total["turns"]:,}', cost=f'{total["cost"]:.0f}', hours=f'{total["ms"] / 3.6e6:.1f}',
        lead=e(lead["name"]), lead_rate=f'{100 * lead["rate"]:.0f}', lead_lo=f'{100 * lead["lo"]:.0f}',
        lead_hi=f'{100 * lead["hi"]:.0f}', rows="\n".join(rows), cards="\n".join(cards), models=models,
        tiers=tiers, replays=e(replays), repo=REPO, n_resumed=n_resumed, n_capped=n_capped,
        bank_cats=len(load_bank(DEFAULT_BANK)),
        bank_answers=f'{sum(len(c.answers) for c in load_bank(DEFAULT_BANK)):,}')
    vals = {k: str(v) for k, v in vals.items()}
    return re.sub(r"\{\{(\w+)\}\}", lambda mt: vals[mt.group(1)], TEMPLATE)   # {{name}} slots


TEMPLATE = (Path(__file__).parent / "home.html").read_text()

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("events", help="events.jsonl of the leaderboard run")
    ap.add_argument("-o", "--out", required=True)
    ap.add_argument("--replays", default="replays.html", help="replay page, linked as <replays>#game-N")
    a = ap.parse_args()
    games = group_events(Path(a.events).read_text().splitlines())
    board, rows, total = stats(games)
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(page(board, rows, total, a.replays))
    print(f"wrote {a.out}: {len(board)} models, {len(rows)} games")
