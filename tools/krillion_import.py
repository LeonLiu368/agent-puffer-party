"""Import Krillion's official answer sheets for prompts that match our categories.

Source: the third-party dataset https://github.com/Microhx/krillion-answers
(official reveal data, up to 2026-11-30). Only rows with source == "official"
are used. Krillion owns this content; its data notice is kept next to the
files (data/krillion/DATA-NOTICE.md).

    git clone --depth 1 https://github.com/Microhx/krillion-answers
    python tools/krillion_import.py krillion-answers
    python tools/build_tiers.py
"""
from __future__ import annotations

import argparse
import gzip
import json
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "krillion"

# our category -> Krillion daily prompt with the same meaning (ours stay broader)
MATCH: dict[str, str] = {
    "us_states": "Name a US state",
    "shakespeare": "Name a Shakespeare play",
    "greek_gods": "Name a Greek god or goddess",
    "fruits": "Name a fruit",
    "dog_breeds": "Name a dog breed",
    "birds": "Name a type of living bird (general types; species names are grouped)",
    "instruments": "Name a musical instrument",
    "colors": "Name a one-word color",
    "headwear": "Name a style of hat",
    "board_games": "Name a board game",
    "cheeses": "Name a type of cheese",
    "euro_capitals": "Name the capital city of a European country",
    "prog_langs": "Name a programming language",
    "pasta": "Name a pasta shape",
    "car_brands": "Name a car brand",
    "herbs_spices": "Name an herb or spice",
    "dances": "Name a style of dance",
    "kitchen_utensils": "Name a kitchen utensil",
    "gemstones": "Name a gemstone",
    "insects": "Name an insect",
    "currencies": "Name a current national or shared currency",
    "bones": "Name a bone in the human body",
}
TIERS = {"plankton", "tooclever", "schooler", "rare", "deepcut", "krillion"}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("repo", help="local clone of Microhx/krillion-answers")
    args = ap.parse_args()
    src = Path(args.repo)
    want = {p: c for c, p in MATCH.items()}
    sheets: dict[str, dict] = {}
    with gzip.open(src / "data" / "krillion-answers.jsonl.gz", "rt", encoding="utf-8") as f:
        for line in f:
            r = json.loads(line)
            cid = want.get(r.get("prompt"))
            if not cid or r.get("source") != "official" or r.get("mode") != "daily" or r.get("tier") not in TIERS:
                continue
            s = sheets.setdefault(cid, {"prompt": r["prompt"], "date": r["game_id"], "answers": {}})
            if r["game_id"] > s["date"]:                 # newest sheet wins if a prompt repeats
                s.update(date=r["game_id"], answers={})
            if r["game_id"] == s["date"]:
                s["answers"].setdefault(r["answer"].strip(), r["tier"])
    OUT.mkdir(parents=True, exist_ok=True)
    for cid, s in sorted(sheets.items()):
        items = []
        for a, t in s["answers"].items():
            short = re.sub(r"\s*\(.*\)$", "", a).strip()    # "Rapid (Zürich)" -> "Rapid"
            items.append({"answer": short or a, "aliases": [a] if short and short != a else [], "tier": t})
        (OUT / f"{cid}.json").write_text(json.dumps(
            {"source": "Krillion daily dive, official reveal data, via github.com/Microhx/krillion-answers",
             "prompt": s["prompt"], "date": s["date"], "items": items},
            indent=1, ensure_ascii=False) + "\n")
        print(f"{cid:16} {len(items):5}  {s['date']}  {s['prompt']}", file=sys.stderr)
    shutil.copy(src / "DATA-NOTICE.md", OUT / "DATA-NOTICE.md")
    missing = set(MATCH) - set(sheets)
    if missing:
        print(f"no official sheet for: {sorted(missing)}", file=sys.stderr)


if __name__ == "__main__":
    main()
