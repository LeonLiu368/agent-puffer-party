"""List answers a run rejected as "invalid" (not in the bank), per model.

Open categories are partial lists, so some of these are real answers the bank lacks
("false rejects"). Check them by hand or with a judge model, then report the
false-reject rate next to valid% (a false reject costs the model time, not a heart).

    python tools/audit_rejects.py runs/t1/events.jsonl [--json runs/t1/rejects.json]
"""
from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("events")
    ap.add_argument("--json", default=None, help="write {category: [answers]} for checking")
    args = ap.parse_args()

    names: dict[tuple[int, int], str] = {}
    cat: dict[int, str] = {}
    rejects: dict[str, Counter] = defaultdict(Counter)       # model -> (category, text)
    attempts: Counter = Counter()
    with open(args.events) as f:
        for line in f:
            e = json.loads(line)
            g = e["game_seed"]
            if e["event"] == "game_start":
                cat[g] = e["category"]
                for seat, n in e["players"].items():
                    names[(g, int(seat))] = n
            elif e["event"] == "category":
                cat[g] = e["category"]
            elif e["event"] == "attempt":
                who = names[(g, e["seat"])]
                attempts[who] += 1
                if e["result"] == "invalid" and (e.get("text") or "").strip():
                    rejects[who][(cat[g], e["text"].strip())] += 1

    print(f"{'model':24} {'attempts':>8} {'invalid':>8} {'%':>6}")
    for who in sorted(attempts):
        n = sum(rejects[who].values())
        print(f"{who:24} {attempts[who]:>8} {n:>8} {100 * n / attempts[who]:>5.1f}%")
    by_cat: dict[str, set] = defaultdict(set)
    for who, c in rejects.items():
        for (cid, text), _ in c.items():
            by_cat[cid].add(text)
    print()
    for cid in sorted(by_cat):
        print(f"{cid}: {', '.join(sorted(by_cat[cid], key=str.lower))}")
    if args.json:
        with open(args.json, "w") as f:
            json.dump({k: sorted(v, key=str.lower) for k, v in sorted(by_cat.items())}, f, indent=1)


if __name__ == "__main__":
    main()
