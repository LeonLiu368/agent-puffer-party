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
             "rare": "rare", "deepcut": "deep cut", "krillion": "one in a krillion"}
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
    m: dict[str, dict] = defaultdict(lambda: {"games": 0, "wins": 0, "places": [], "tries": 0, "late": 0, "valid": 0,
                                              "tiers": Counter(), "spent": [], "cost": 0.0, "points": 0,
                                              "model": None, "provider": None, "rej": Counter()})
    rows, total = [], Counter()
    cats_all = {c.id: c.prompt for c in load_bank(DEFAULT_BANK)}
    cat_size = {c.id: len(c.answers) for c in load_bank(DEFAULT_BANK)}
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
        cur = start["category"]
        turns = max((x["turn"] for x in ev if x["event"] == "turn_start"), default=0)
        cost = 0.0
        used_n, forced = 0, 0   # forced: pops with no answer left (old swap rule, before 2026-12-20)
        for x in ev:
            if x["event"] == "category":
                cur, used_n = x["category"], 0
            if x["event"] == "pop" and used_n >= cat_size.get(cur, 10**9):
                forced += 1
            if x["event"] == "attempt" and x["result"] == "valid":
                used_n += 1
            if x["event"] != "attempt":
                continue
            s, u = m[names[x["seat"]]], x.get("usage") or {}
            s["tries"] += 1
            s["late"] += x["result"] == "too_late"   # the answer the puffer popped on
            s["spent"].append(x.get("spent_ms") or 0)
            s["cost"] += u.get("cost_usd") or 0
            cost += u.get("cost_usd") or 0
            s["model"] = s["model"] or u.get("spec_model")
            s["provider"] = s["provider"] or u.get("provider")
            if x["result"] == "invalid":     # judged in data/audits: real / variant / wrong / format / unclear
                v = AUDIT.get(cur, {}).get((x.get("text") or "").strip(), {}).get("verdict", "unjudged")
                s["rej"][v] += 1
            elif x["result"] != "valid":
                s["rej"][x["result"]] += 1
            if x["result"] == "valid":
                s["valid"] += 1
                s["tiers"][x["tier"]] += 1
                s["points"] += x.get("points") or 0
        total["attempts"] += sum(1 for x in ev if x["event"] == "attempt")
        total["turns"] += turns
        total["ms"] += end["t_ms"]
        win = next((names[k] for k, p in places.items() if p == 1), None)
        rows.append({"n": gi, "seed": g["seed"], "rep": g.get("rep", 1), "winner": win, "turns": turns,
                     "min": end["t_ms"] / 60000, "status": end["status"], "resumed": end.get("resumed"), "forced": forced,
                     "cats": [cats_all.get(c, c) for c in cats], "cost": cost,
                     "order": [names[k] for k, _ in sorted(places.items(), key=lambda kv: kv[1])]})
        total["cost"] += cost
    board = []
    for name, s in m.items():
        lo, hi = wilson(s["wins"], s["games"])
        board.append({"name": name, **s, "rate": s["wins"] / s["games"], "lo": lo, "hi": hi,
                      "place": sum(s["places"]) / len(s["places"]),
                      "valid_rate": s["valid"] / max(1, s["tries"] - s["late"]),   # too-late answers left out
                      "sec": sum(s["spent"]) / max(1, len(s["spent"])) / 1000,
                      "ppa": s["points"] / max(1, s["valid"])})
    board.sort(key=lambda r: (-r["rate"], r["place"]))
    total["games"], total["models"] = len(games), len(board)
    return board, rows, total


WORD = {"gpt": "GPT", "deepseek": "DeepSeek", "qwen4": "Qwen4", "cua": "", "bot": "bot", "text": ""}


def pretty(n: str) -> str:
    """Display name from a log name, as the replay viewer's prettyName(): gpt-6.3-astra -> GPT-6.3 Astra."""
    parts, out, i = str(n).split("-"), [], 0
    while i < len(parts):
        w = parts[i]
        if w.lower() == "gpt" and i + 1 < len(parts):
            out.append("GPT-" + parts[i + 1]); i += 2; continue
        if w.lower() in WORD:
            if WORD[w.lower()]:
                out.append(WORD[w.lower()])
        else:
            out.append(w.upper() if re.match(r"^[a-z]\d", w) else w[:1].upper() + w[1:])
        i += 1
    return " ".join(out)


AUDIT = json.loads((ROOT / "data" / "audits" / "v9-rejects.json").read_text())["verdicts"]
REJ_COLS = [("too_late", "Too late"), ("repeat", "Repeat"), ("wrong", "Wrong"), ("format", "Not an answer"),
            ("unclear", "Unclear"), ("variant", "Other name of a listed answer"), ("real", "Real, missing from sheet")]


def rare_share(r: dict) -> float:
    n = sum(r["tiers"].values()) or 1
    return sum(r["tiers"][t] for t in ("rare", "deepcut", "krillion")) / n


def scatter(board: list[dict]) -> str:
    """Risk (share of rare-or-rarer answers) vs accuracy (valid %), one logo per model."""
    W, H, L, Rm, T, B = 720, 430, 64, 24, 20, 56
    x0, x1, y0, y1 = 60, 100, 70, 100
    X = lambda v: L + (v - x0) / (x1 - x0) * (W - L - Rm)
    Y = lambda v: T + (y1 - v) / (y1 - y0) * (H - T - B)
    g = []
    for v in range(x0, x1 + 1, 10):
        g.append(f'<line x1="{X(v):.1f}" x2="{X(v):.1f}" y1="{T}" y2="{H - B}" class="grid"/>'
                 f'<text x="{X(v):.1f}" y="{H - B + 20}" class="tick" text-anchor="middle">{v}%</text>')
    for v in range(y0, y1 + 1, 5):
        g.append(f'<line x1="{L}" x2="{W - Rm}" y1="{Y(v):.1f}" y2="{Y(v):.1f}" class="grid"/>'
                 f'<text x="{L - 10}" y="{Y(v) + 4:.1f}" class="tick" text-anchor="end">{v}%</text>')
    g.append(f'<text x="{(L + W - Rm) / 2}" y="{H - 10}" class="axt" text-anchor="middle">Risk: share of valid answers that are rare or rarer →</text>'
             f'<text transform="translate(16 {(T + H - B) / 2}) rotate(-90)" class="axt" text-anchor="middle">Accuracy: valid % →</text>')
    pts, boxes = [], []
    def hits(bx):
        return sum(max(0, min(bx[2], o[2]) - max(bx[0], o[0])) * max(0, min(bx[3], o[3]) - max(bx[1], o[1])) for o in boxes)
    for r in board:                       # icons first, so labels avoid them
        x, y = X(100 * rare_share(r)), Y(100 * r["valid_rate"])
        boxes.append((x - 14, y - 14, x + 14, y + 14))
    for r in board:
        x, y = X(100 * rare_share(r)), Y(100 * r["valid_rate"])
        name, sub = r["name"], f'{100 * r["valid_rate"]:.0f}% · {100 * rare_share(r):.0f}%'
        if r["tries"] - r["late"] < 50:      # few answers: the point is shaky
            sub += f' · only {r["tries"] - r["late"]} answers'
        w = 7.4 * len(name) + 6.4 * len(sub) + 6
        # try right, left, above, below; keep the spot that overlaps least and stays inside the plot
        spots = [(x + 19, y + 4, "start", (x + 17, y - 9, x + 19 + w, y + 8)),
                 (x - 19, y + 4, "end", (x - 19 - w, y - 9, x - 17, y + 8)),
                 (x, y - 20, "middle", (x - w / 2, y - 33, x + w / 2, y - 16)),
                 (x, y + 30, "middle", (x - w / 2, y + 17, x + w / 2, y + 34))]
        ok = [sp for sp in spots if sp[3][0] >= L and sp[3][2] <= W - 4 and sp[3][1] >= 0 and sp[3][3] <= H - B]
        tx, ty, anchor, bx = min(ok or spots, key=lambda sp: hits(sp[3]))
        boxes.append(bx)
        icon = logo(name).replace('class="logo"', f'class="logo" x="{x - 13:.1f}" y="{y - 13:.1f}" width="26" height="26"', 1)
        tip = f'{pretty(name)}: {100 * r["valid_rate"]:.0f}% valid, {100 * rare_share(r):.0f}% rare or rarer, {r["wins"]}/{r["games"]} wins'
        pts.append(f'<g class="pt" tabindex="0" style="--i:{len(pts)}"><title>{e(tip)}</title><circle cx="{x:.1f}" cy="{y:.1f}" r="20" class="hit"/>{icon}'
                   f'<text x="{tx:.1f}" y="{ty:.1f}" class="lbl" text-anchor="{anchor}">{e(pretty(name))} <tspan class="sub">{sub}</tspan></text></g>')
    return (f'<svg class="scatter" viewBox="0 0 {W} {H}" role="img" aria-label="Scatter of risk against accuracy for each model">'
            + "".join(g) + "".join(pts) + "</svg>")


SPEEDS = (5, 20, 50)          # ms per token: light pressure, main run, heavy pressure


def thinking(games: list[dict], ms: float) -> dict[str, dict]:
    """Per model: median tokens charged per answer, and mean game-clock seconds per answer."""
    out: dict[str, dict] = defaultdict(lambda: {"tok": [], "sec": []})
    for g in games:
        start = next(x for x in g["events"] if x["event"] == "game_start")
        for x in g["events"]:
            if x["event"] == "attempt":
                d = out[start["players"][str(x["seat"])]]
                d["tok"].append((x["spent_ms"] - 3000) / ms)
                d["sec"].append(x["spent_ms"] / 1000)
    return {n: {"tok": sorted(d["tok"])[len(d["tok"]) // 2], "sec": sum(d["sec"]) / max(1, len(d["sec"]))}
            for n, d in out.items()}


def slope(by_speed: dict[int, dict[str, dict]]) -> str:
    """Avg finish place at each clock speed, one line per model, logo + name at the right end."""
    W, H, L, R, T, B = 720, 400, 96, 210, 24, 48
    xs = {ms: L + i * (W - L - R) / (len(SPEEDS) - 1) for i, ms in enumerate(SPEEDS)}
    Y = lambda p: T + (p - 1) / 7 * (H - T - B)
    g = []
    for p in range(1, 9):
        g.append(f'<line x1="{L}" x2="{W - R}" y1="{Y(p):.1f}" y2="{Y(p):.1f}" class="grid"/>'
                 f'<text x="{L - 48}" y="{Y(p) + 4:.1f}" class="tick" text-anchor="end">{p}</text>')
    names = {"5": "5 ms / token", "20": "20 ms (main run)", "50": "50 ms / token"}
    for ms, x in xs.items():
        g.append(f'<text x="{x:.1f}" y="{H - B + 22}" class="axt" text-anchor="middle">{names[str(ms)]}</text>')
    g.append(f'<text transform="translate(16 {(T + H - B) / 2}) rotate(-90)" class="axt" text-anchor="middle">Avg finish place (1 = winner)</text>')
    first = sorted(by_speed[SPEEDS[0]], key=lambda n: by_speed[SPEEDS[0]][n]["place"])
    starts, last = {}, -1e9                # small left-end logos, nudged apart
    for n in first:
        y = max(Y(by_speed[SPEEDS[0]][n]["place"]), last + 19)
        starts[n] = y; last = y
    models = sorted(by_speed[SPEEDS[-1]], key=lambda n: by_speed[SPEEDS[-1]][n]["place"])
    ends, last = [], -1e9                  # right-end labels, nudged apart
    for n in models:
        y = max(Y(by_speed[SPEEDS[-1]][n]["place"]), last + 27)
        ends.append(y); last = y
    shift = max(0, ends[-1] - (H - B + 6))
    ends = [y - shift for y in ends]
    wins = {n: sum(by_speed[ms][n]["wins"] for ms in SPEEDS if n in by_speed[ms]) for n in models}
    top2 = set(sorted(models, key=lambda n: -wins[n])[:2])   # the two most-winning models get colour
    lines = []
    for i, (n, ly) in enumerate(zip(models, ends)):
        pts = [(xs[ms], Y(by_speed[ms][n]["place"])) for ms in SPEEDS if n in by_speed[ms]]
        path = " ".join(f'{"M" if j == 0 else "L"}{x:.1f},{y:.1f}' for j, (x, y) in enumerate(pts))
        dots = "".join(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="4.5" class="dot"/>' for x, y in pts)
        ex = W - R + 14
        icon = logo(n).replace('class="logo"', f'class="logo" x="{ex:.1f}" y="{ly - 11:.1f}" width="22" height="22"', 1)
        tip = pretty(n) + ": " + ", ".join(f'{ms} ms place {by_speed[ms][n]["place"]:.2f} ({by_speed[ms][n]["wins"]}/{by_speed[ms][n]["games"]} wins)'
                                   for ms in SPEEDS if n in by_speed[ms])
        sy = starts[n]
        small = logo(n).replace('class="logo"', f'class="logo" x="{L - 34:.1f}" y="{sy - 8:.1f}" width="16" height="16"', 1)
        lines.append(f'<g class="sl{" hl" if n in top2 else ""}" tabindex="0" style="--i:{i}"><title>{e(tip)}</title>'
                     f'<path d="M{L - 15:.1f},{sy:.1f} L{pts[0][0] - 3:.1f},{pts[0][1]:.1f}" class="lead"/>{small}'
                     f'<path d="{path}" class="ln" pathLength="1"/>{dots}'
                     f'<path d="M{pts[-1][0]:.1f},{pts[-1][1]:.1f} L{ex - 3:.1f},{ly:.1f}" class="lead"/>{icon}'
                     f'<text x="{ex + 28:.1f}" y="{ly + 4.5:.1f}" class="lbl">{e(pretty(n))} <tspan class="sub">{by_speed[SPEEDS[-1]][n]["place"]:.2f}</tspan></text></g>')
    return (f'<svg class="scatter slope" viewBox="0 0 {W} {H}" role="img" aria-label="Average finish place of each model at three clock speeds">'
            + "".join(g) + "".join(lines) + "</svg>")


def pressure_table(by_speed: dict[int, dict[str, dict]], think: dict[int, dict[str, dict]]) -> str:
    top = max(think[ms][n]["tok"] for ms in SPEEDS for n in think[ms])
    rows = []
    for n in sorted(by_speed[20], key=lambda n: by_speed[20][n]["place"]):
        bars = "".join(f'<span class="tk"><i class="s{ms}" style="width:{100 * think[ms][n]["tok"] / top:.1f}%"></i>'
                       f'<b>{think[ms][n]["tok"]:.0f}</b></span>' for ms in SPEEDS)
        late = "".join(f'<td class="num{" hi" if think[ms][n]["sec"] >= 6 else ""}">{think[ms][n]["sec"]:.1f} s</td>' for ms in SPEEDS)
        wins = "".join(f'<td class="num">{by_speed[ms][n]["wins"]}/{by_speed[ms][n]["games"]}</td>' for ms in SPEEDS)
        rows.append(f'<tr><td class="nm">{logo(n)}{e(pretty(n))}</td><td class="tks">{bars}</td>{late}{wins}</tr>')
    sp = "".join(f"<th class=\"num\">{ms} ms</th>" for ms in SPEEDS)
    return (f'<table class="t prs"><thead><tr><th rowspan="2">Model</th><th rowspan="2">Tokens charged per answer (median)<br>'
            f'<span class="key"><i class="s5"></i>5 ms <i class="s20"></i>20 ms <i class="s50"></i>50 ms</span></th>'
            f'<th colspan="3" class="grp">Clock time per answer</th><th colspan="3" class="grp">Wins</th></tr><tr>{sp}{sp}</tr></thead>'
            f'<tbody>{"".join(rows)}</tbody></table>')


def reject_table(board: list[dict]) -> str:
    head = "".join(f"<th class=\"num\">{e(n)}</th>" for _, n in REJ_COLS)
    rows = []
    for r in board:
        rj = r["rej"]
        gap = rj["real"] + rj["variant"]
        fair = (r["valid"] + gap) / max(1, r["tries"] - r["late"])
        cells = "".join(f'<td class="num{" z" if not rj[k] else ""}">{rj[k]}</td>' for k, _ in REJ_COLS)
        rows.append(f'<tr><td class="nm">{logo(r["name"])}{e(pretty(r["name"]))}</td><td class="num">{r["tries"]}</td>'
                    f'<td class="num">{sum(rj.values())}</td>{cells}'
                    f'<td class="num">{100 * r["valid_rate"]:.0f}%</td><td class="num"><b>{100 * fair:.0f}%</b></td></tr>')
    return (f'<table class="t rej"><tr><th>Model</th><th class="num">Tries</th><th class="num">Rejected</th>{head}'
            f'<th class="num">Valid</th><th class="num">Valid if sheets were complete</th></tr>{"".join(rows)}</table>')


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


def winbars(board: list[dict]) -> str:
    """Headline chart: win rate per model as bars, 95% CI as a whisker, logo and name under each bar."""
    W, H, L, R, T, B = 1000, 340, 46, 10, 30, 84
    hi_max = max(r["hi"] for r in board) * 100
    top = 100 if hi_max > 60 else max(20, -(-hi_max // 20) * 20)
    Y = lambda v: T + (top - v) / top * (H - T - B)
    slot = (W - L - R) / len(board)
    bw = min(58, slot * 0.46)
    g = []
    for v in range(0, int(top) + 1, 20):
        g.append(f'<line x1="{L}" x2="{W - R}" y1="{Y(v):.1f}" y2="{Y(v):.1f}" class="grid"/>'
                 f'<text x="{L - 10}" y="{Y(v) + 4:.1f}" class="tick" text-anchor="end">{v}%</text>')
    for i, r in enumerate(board):
        cx = L + slot * (i + .5)
        v, lo, hi = 100 * r["rate"], 100 * r["lo"], 100 * r["hi"]
        h = max(2.0, Y(0) - Y(v))
        name = pretty(r["name"])
        first, _, rest = name.partition(" ")
        icon = logo(r["name"]).replace('class="logo"', f'class="logo" x="{cx - 12:.1f}" y="{H - B + 12}" width="24" height="24"', 1)
        g.append(f'<g class="b{" top" if i == 0 else ""}" style="--i:{i}" tabindex="0">'
                 f'<title>{e(name)}: {v:.0f}% ({r["wins"]}/{r["games"]} wins), 95% CI {lo:.0f}–{hi:.0f}%</title>'
                 f'<rect class="bar" x="{cx - bw / 2:.1f}" y="{Y(0) - h:.1f}" width="{bw:.1f}" height="{h:.1f}" rx="4"/>'
                 f'<path class="ci" d="M{cx:.1f} {Y(lo):.1f}V{Y(hi):.1f}M{cx - 6:.1f} {Y(hi):.1f}h12M{cx - 6:.1f} {Y(lo):.1f}h12"/>'
                 f'<text class="val" x="{cx:.1f}" y="{Y(hi) - 9:.1f}" text-anchor="middle">{v:.0f}%</text>'
                 f'{icon}<text class="lbl" x="{cx:.1f}" y="{H - B + 56}" text-anchor="middle">{e(first)}'
                 f'<tspan class="sub" x="{cx:.1f}" dy="16">{e(rest)}</tspan></text></g>')
    return (f'<svg class="scatter wb" viewBox="0 0 {W} {H}" role="img" '
            f'aria-label="Win rate per model with 95% confidence intervals">{"".join(g)}</svg>' + winbars_h(board))


def winbars_h(board: list[dict]) -> str:
    """Phone version of winbars: one horizontal bar per model."""
    W, L, R, rh, T = 360, 150, 38, 30, 6
    hi_max = max(r["hi"] for r in board) * 100
    top = 100 if hi_max > 60 else max(20, -(-hi_max // 20) * 20)
    X = lambda v: L + v / top * (W - L - R)
    H = T + rh * len(board) + 4
    g = []
    for i, r in enumerate(board):
        y = T + rh * i
        cy = y + rh / 2
        v, lo, hi = 100 * r["rate"], 100 * r["lo"], 100 * r["hi"]
        w = max(2.0, X(v) - L)
        icon = logo(r["name"]).replace('class="logo"', f'class="logo" x="0" y="{cy - 9:.1f}" width="18" height="18"', 1)
        g.append(f'<g class="b{" top" if i == 0 else ""}" style="--i:{i}">'
                 f'{icon}<text class="lbl" x="24" y="{cy + 4:.1f}">{e(pretty(r["name"]))}</text>'
                 f'<rect class="bar" x="{L}" y="{cy - 8:.1f}" width="{w:.1f}" height="16" rx="3"/>'
                 f'<path class="ci" d="M{X(lo):.1f} {cy:.1f}H{X(hi):.1f}M{X(lo):.1f} {cy - 4:.1f}v8M{X(hi):.1f} {cy - 4:.1f}v8"/>'
                 f'<text class="val" x="{X(hi) + 6:.1f}" y="{cy + 4:.1f}">{v:.0f}%</text></g>')
    return (f'<svg class="scatter wb wbh" viewBox="0 0 {W} {H}" role="img" '
            f'aria-label="Win rate per model with 95% confidence intervals">{"".join(g)}</svg>')


def board_rows(board: list[dict]) -> list[str]:
    rows = []
    for i, r in enumerate(board, start=1):
        rows.append(f"""<tr style="--i:{i - 1}">
  <td class="rk">{i}</td>
  <td class="mdl"><div class="mw">{logo(r["name"])}<span><b>{e(pretty(r["name"]))}</b><small>{e(provider_of(r["model"]))}</small></span></div></td>
  <td class="num wr"><b data-v="{100 * r["rate"]:.0f}">{100 * r["rate"]:.0f}%</b><small>{r["wins"]}/{r["games"]} wins</small></td>
  <td class="num" data-l="Avg place">{r["place"]:.2f}</td>
  <td class="num" data-l="Valid">{100 * r["valid_rate"]:.0f}%</td>
  <td class="num" data-l="Pts / answer">{r["ppa"]:.0f}</td>
  <td class="num" data-l="Time / answer">{r["sec"]:.1f} s</td>
  <td class="tm">{mix(r["tiers"], legend=False)}</td>
</tr>""")
    return rows


def page(board, games, total, replays: str, pressure: dict | None = None, games_raw: list | None = None) -> str:
    lead = board[0]
    rows = board_rows(board)
    board_all = None
    if pressure:                               # all 15 games: main run + both pressure speeds
        board_all, _, _ = stats((games_raw or []) + [g for gl in pressure.values() for g in gl])
    cards, per_seed = [], Counter(g["seed"] for g in games)
    for g in games:
        tags = ["turn cap"] if g["status"] == "max_turns" else []
        tag = " · ".join(tags)
        cards.append(f"""<a class="game" style="--i:{len(cards)}" href="{e(replays)}#game-{g["n"]}">
  <span class="gn">GAME {g["n"]}</span>
  <span class="gw">{logo(g["winner"] or "")}{e(pretty(g["winner"]) if g["winner"] else "no winner")} won</span>
  <span class="gm" title="{e(" → ".join(g["cats"]))}">seed {run_seed(g["seed"])} · {g["turns"]} turns · {g["min"]:.0f} min</span>
  {f'<span class="gt">{e(tag.strip(" ·"))}</span>' if tag else ""}
  <span class="go">Watch replay →</span>
</a>""")
    models = "".join(
        f'<tr><td class="nm">{logo(r["name"])}{e(pretty(r["name"]))}</td><td><code>{e(r["model"] or "")}</code></td><td>{e(r["provider"] or "")}</td></tr>' for r in board)
    tiers = "".join(f'<tr><td><i class="sw t-{t}"></i>{TIER_NAME[t]}</td><td class="num">{TIER_POINTS[t]}</td>'
                    f'<td>{d}</td></tr>' for t, d in zip(TIERS, [
                        "the answer everyone says", "a famous \u201cobscure\u201d pick", "solid, common enough",
                        "genuinely uncommon", "true obscurity", "the hand-picked gem"]))
    n_resumed = sum(1 for g in games if g["resumed"])
    n_capped = sum(1 for g in games if g["status"] == "max_turns")
    tot = Counter()
    for r in board:
        tot.update(r["rej"])
    n_inv = sum(tot[k] for k in ("real", "variant", "wrong", "format", "unclear", "unjudged"))
    tier_chips = "".join(f'<span><i class="sw t-{t}"></i>{TIER_NAME[t]} <b>{TIER_POINTS[t]}</b></span>' for t in TIERS)
    vals = dict(
        tier_chips=tier_chips,
        scatter=scatter(board), reject_table=reject_table(board),
        n_rej=sum(tot.values()), n_inv=n_inv, n_gap=tot["real"] + tot["variant"],
        gap_pct=f'{100 * (tot["real"] + tot["variant"]) / max(1, n_inv):.0f}',
        n_wrong=tot["wrong"], n_format=tot["format"], n_late=tot["too_late"], n_repeat=tot["repeat"],
        system_prompt=e(system_prompt(5000, explain=True)), example=e(EXAMPLE),
        n_models=total["models"], n_games=total["games"], n_answers=f'{total["attempts"]:,}',
        n_turns=f'{total["turns"]:,}', cost=f'{total["cost"]:.0f}', hours=f'{total["ms"] / 3.6e6:.1f}',
        lead=e(pretty(lead["name"])), lead_rate=f'{100 * lead["rate"]:.0f}', lead_lo=f'{100 * lead["lo"]:.0f}',
        lead_hi=f'{100 * lead["hi"]:.0f}', rows="\n".join(rows), bars=winbars(board), bars_all="", cards="\n".join(cards), models=models,
        tiers=tiers, replays=e(replays), repo=REPO, n_resumed=n_resumed, n_capped=n_capped, n_forced=sum(1 for g in games if g["forced"]),
        bank_cats=len(load_bank(DEFAULT_BANK)),
        bank_answers=f'{sum(len(c.answers) for c in load_bank(DEFAULT_BANK)):,}',
        hero_note="", h_n_games=total["games"], h_n_turns=f'{total["turns"]:,}', h_n_answers=f'{total["attempts"]:,}',
        h_cost=f'{total["cost"]:.0f}', h_hours=f'{total["ms"] / 3.6e6:.1f}')
    if pressure:
        allt = {k: total[k] for k in ("games", "turns", "attempts", "ms", "cost")}
        for gl in pressure.values():
            t = stats(gl)[2]
            for k in allt:
                allt[k] += t[k]
        n_p = sum(len(gl) for gl in pressure.values())
        vals.update(h_n_games=allt["games"], h_n_answers=f'{allt["attempts"]:,}', h_n_turns=f'{allt["turns"]:,}',
                    h_cost=f'{allt["cost"]:.0f}', h_hours=f'{allt["ms"] / 3.6e6:.1f}',
                    hero_note=f'<p class="hnote">{total["games"]} main-run games + {n_p} time-pressure games. '
                              f'The leaderboard counts all of them.</p>')
        by_speed = {20: {r["name"]: r for r in board}}
        think = {20: thinking(games_raw, 20)}
        for ms, gl in pressure.items():
            b, _, _ = stats(gl)
            by_speed[ms] = {r["name"]: r for r in b}
            think[ms] = thinking(gl, ms)
        la = board_all[0]
        vals.update(rows_all="\n".join(board_rows(board_all)), bars_all=winbars(board_all), n_all=len(games_raw) + sum(len(gl) for gl in pressure.values()),
                    lead_all=e(pretty(la["name"])), lead_all_w=la["wins"], lead_all_g=la["games"],
                    lead_all_rate=f'{100 * la["rate"]:.0f}', lead_all_lo=f'{100 * la["lo"]:.0f}', lead_all_hi=f'{100 * la["hi"]:.0f}')
        vals.update(slope=slope(by_speed), pressure_table=pressure_table(by_speed, think),
                    n_press=sum(len(gl) for gl in pressure.values()),
                    n_per_speed=" / ".join(str(len(gl)) for _, gl in sorted(pressure.items())) + " (5 / 50 ms), 9 at 20 ms"
                    if len({len(gl) for gl in pressure.values()}) > 1 else f"{len(next(iter(pressure.values())))}",
                    press_cost=f'{sum(sum(g["cost"] for g in stats(gl)[1]) for gl in pressure.values()):.0f}')
    vals = {k: str(v) for k, v in vals.items()}
    return re.sub(r"\{\{(\w+)\}\}", lambda mt: vals[mt.group(1)], TEMPLATE)   # {{name}} slots


TEMPLATE = (Path(__file__).parent / "home.html").read_text()

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("events", help="events.jsonl of the leaderboard run")
    ap.add_argument("-o", "--out", required=True)
    ap.add_argument("--replays", default="replays.html", help="replay page, linked as <replays>#game-N")
    ap.add_argument("--pressure", nargs="*", default=[], metavar="MS=EVENTS",
                    help="time-pressure games, e.g. 5=light.jsonl 50=heavy.jsonl (main run is 20 ms)")
    a = ap.parse_args()
    games = group_events(Path(a.events).read_text().splitlines())
    board, rows, total = stats(games)
    pressure = {int(k): group_events(Path(v).read_text().splitlines()) for k, v in (x.split("=", 1) for x in a.pressure)}
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(page(board, rows, total, a.replays, pressure, games))
    print(f"wrote {a.out}: {len(board)} models, {len(rows)} games")
