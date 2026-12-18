"""Measure each model's real speed from logged games.

Every attempt in events.jsonl carries wall_ms (real time of the call) and, for
model players, usage.completion_tokens. Per model (and provider) this fits

    wall_ms ≈ base_ms + ms_per_token × output tokens

with a robust line (Theil-Sen: the median of pairwise slopes), so a few slow
calls don't drag it. The JSON it writes feeds `runner --speeds`, which then
charges each model its own measured speed in virtual time.

    python -m puffer_bench.speedfit runs/a/events.jsonl runs/b/events.jsonl -o speeds.json

Calls that were retried (rate limits, server errors) are left out: their wall
time includes back-off waits. Speeds depend on provider and load, so pin the
provider in the player spec (openrouter:model@provider) and measure over many calls.
"""
from __future__ import annotations

import argparse
import json
import random
import statistics
import sys
from collections import defaultdict
from pathlib import Path

MIN_CALLS = 30        # fewer than this: the fit is shown but marked unreliable
MIN_SPREAD = 4.0      # longest / shortest typical output; less and the slope is a guess


def samples(paths: list[str]) -> dict[str, list[tuple[float, float]]]:
    """-> {"model@provider": [(output tokens, wall ms), ...]} from attempt events."""
    out: dict[str, list[tuple[float, float]]] = defaultdict(list)
    for p in paths:
        with open(p) as f:
            for line in f:
                e = json.loads(line)
                u = e.get("usage") or {}
                if e.get("event") != "attempt" or "wall_ms" not in e or not u.get("model"):
                    continue
                if u.get("retries") or u.get("completion_tokens") is None:
                    continue
                prov = str(u.get("provider") or "").lower()
                key = (u.get("spec_model") or u["model"]) + (f"@{prov}" if prov else "")
                out[key].append((float(u["completion_tokens"]), float(e["wall_ms"])))
    return out


def theil_sen(pts: list[tuple[float, float]], max_pairs: int = 20000, seed: int = 0) -> tuple[float, float]:
    """Robust line through (x, y) points -> (intercept, slope)."""
    n = len(pts)
    pairs = [(i, j) for i in range(n) for j in range(i + 1, n)]
    if len(pairs) > max_pairs:
        pairs = random.Random(seed).sample(pairs, max_pairs)
    slopes = [(pts[j][1] - pts[i][1]) / (pts[j][0] - pts[i][0]) for i, j in pairs if pts[j][0] != pts[i][0]]
    slope = statistics.median(slopes) if slopes else 0.0
    intercept = statistics.median(y - slope * x for x, y in pts)
    return intercept, slope


def fit(pts: list[tuple[float, float]]) -> dict:
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    base, slope = theil_sen(pts) if len(pts) >= 2 else (ys[0] if ys else 0.0, 0.0)
    q = statistics.quantiles(xs, n=10) if len(xs) >= 10 else [min(xs), max(xs)]
    spread = (q[-1] / q[0]) if q[0] > 0 else float("inf")
    warn = []
    if len(pts) < MIN_CALLS:
        warn.append(f"only {len(pts)} calls")
    if spread < MIN_SPREAD:
        warn.append("output lengths too similar to split base from per-token time")
    if slope <= 0:
        warn.append("slope ≤ 0")
    return {
        "base_ms": round(max(0.0, base), 1),
        "ms_per_token": round(max(0.0, slope), 2),
        "calls": len(pts),
        "median_wall_ms": round(statistics.median(ys), 1),
        "median_tokens": statistics.median(xs),
        "tokens_per_s": round(1000 / slope, 1) if slope > 0 else None,
        "ok": not warn,
        "warnings": warn,
    }


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("events", nargs="+", help="events.jsonl files from runner --out")
    ap.add_argument("-o", "--out", default=None, help="write speeds JSON for runner --speeds")
    ap.add_argument("--all", action="store_true", help="also write fits that have warnings")
    args = ap.parse_args(argv)

    data = samples(args.events)
    if not data:
        sys.exit("no model calls with wall_ms found (logs from before wall_ms was added have none)")
    fits = {k: fit(v) for k, v in sorted(data.items())}

    print(f"{'model@provider':44} {'calls':>5} {'base ms':>8} {'ms/token':>8} {'tok/s':>6} {'median':>8}  notes")
    for k, r in fits.items():
        tps = f"{r['tokens_per_s']:.0f}" if r["tokens_per_s"] else "–"
        print(f"{k[:44]:44} {r['calls']:5} {r['base_ms']:8.0f} {r['ms_per_token']:8.1f} {tps:>6} "
              f"{r['median_wall_ms']:7.0f}ms  {'; '.join(r['warnings'])}")

    if args.out:
        speeds = {}
        for k, r in fits.items():
            if r["ok"] or args.all:
                entry = {"base_ms": r["base_ms"], "ms_per_token": r["ms_per_token"]}
                speeds[k] = entry
                speeds.setdefault(k.split("@")[0], entry)   # bare model id too, first provider wins
        Path(args.out).write_text(json.dumps({"speeds": speeds, "fits": fits, "sources": args.events}, indent=2))
        print(f"\nwrote {args.out} ({len(speeds)} entries)")


if __name__ == "__main__":
    main()
