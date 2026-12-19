"""Build the answer bank from Krillion's official answer sheets only.

Source: the third-party dataset https://github.com/Microhx/krillion-answers
(publisher reveal data, up to 2026-11-30). Only rows with source == "official"
and mode == "daily" are used. Every category is one official daily-dive prompt,
shown to models word for word; every answer and every tier is the publisher's.
Krillion owns this content; its data notice is kept with the files
(data/krillion/DATA-NOTICE.md).

    git clone --depth 1 https://github.com/Microhx/krillion-answers
    python tools/krillion_import.py krillion-answers

Writes data/categories.json (the bank) and data/krillion/DATA-NOTICE.md.
No answers of our own are added. Krillion's alias list is not public, so an answer
matches: the official name, the name without a "(...)" note, the name with or without
the category's own noun ("Bowler" = "Bowler hat", "Fedora hat" = "Fedora"), and small
typos (validator.py).
"""
from __future__ import annotations

import argparse
import gzip
import json
import re
import shutil
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from puffer_bench.validator import normalize  # noqa: E402

OUT = ROOT / "data" / "krillion"
BANK = ROOT / "data" / "categories.json"

# category id -> official Krillion daily prompt (exact text)
PROMPTS: dict[str, str] = {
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
    "living_fish": "Name a living fish",
    "carnivorous_mammals": "Name a carnivorous mammal",
    "tree_species": "Name a species of tree",
    "euro_countries": "Name a European country",
    "big_languages": "Name a language with more than 10 million total speakers",
    "root_vegetables": "Name a root vegetable",
    "stick_sports": "Name a sport played with a stick, bat, or club",
    "ium_elements": 'Name a chemical element whose name ends in "-ium"',
}
# the category's own noun: "Bowler" means "Bowler hat" here. Only nouns that never change
# the meaning when dropped (not "fruit": "Passion fruit" is not "Passion").
HEAD: dict[str, str] = {
    "headwear": "hat", "dances": "dance", "cheeses": "cheese", "tree_species": "tree",
    "living_fish": "fish", "birds": "bird", "insects": "insect", "dog_breeds": "dog",
}
TIERS = {"plankton", "tooclever", "schooler", "rare", "deepcut", "krillion"}


def read_sheets(src: Path) -> dict[str, dict]:
    want = {p: c for c, p in PROMPTS.items()}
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
    return sheets


def build_category(cid: str, sheet: dict) -> dict:
    names = list(sheet["answers"])
    # "Bulldog (fish)" -> "Bulldog", unless two answers would share the short name
    short = {a: re.sub(r"\s*\(.*\)$", "", a).strip() or a for a in names}
    clash = Counter(normalize(s) for s in short.values())
    taken = {normalize(a) for a in names}
    answers = []
    for a in names:
        s = short[a]
        canon = s if s != a and clash[normalize(s)] == 1 and normalize(s) not in taken else a
        answers.append({"answer": canon, "aliases": [a] if canon != a else [], "tier": sheet["answers"][a]})
    head = HEAD.get(cid)
    if head:                    # with or without the category's noun, if no other answer has that name
        names_n = {normalize(x["answer"]) for x in answers} | taken
        made = Counter()
        cand = []
        for x in answers:
            n = normalize(x["answer"])
            v = n[: -len(head) - 1] if n.endswith(" " + head) else f"{n} {head}"
            if v.strip() and v not in names_n:
                cand.append((x, v))
                made[v] += 1
        for x, v in cand:
            if made[v] == 1:
                base = x["answer"]
                x["aliases"].append(base[: -len(head) - 1] if normalize(base).endswith(" " + head) else f"{base} {head}")
    krill = [x["answer"] for x in answers if x["tier"] == "krillion"]
    return {"id": cid, "prompt": sheet["prompt"], "kind": "closed", "source_date": sheet["date"],
            "answers": answers, "too_clever": [x["answer"] for x in answers if x["tier"] == "tooclever"],
            "krillion": krill[0] if krill else None}


def dump(bank: list[dict]) -> str:
    """JSON with one answer per line: small, and diffs stay readable."""
    j = lambda x: json.dumps(x, ensure_ascii=False)
    cats = []
    for c in bank:
        head = {k: v for k, v in c.items() if k != "answers"}
        rows = ",\n".join("  " + j(a) for a in c["answers"])
        cats.append(j(head)[:-1] + ', "answers": [\n' + rows + "\n]}")
    return "[\n" + ",\n".join(cats) + "\n]\n"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("repo", help="local clone of Microhx/krillion-answers")
    args = ap.parse_args()
    src = Path(args.repo)
    sheets = read_sheets(src)
    missing = set(PROMPTS) - set(sheets)
    if missing:
        sys.exit(f"no official sheet for: {sorted(missing)}")
    OUT.mkdir(parents=True, exist_ok=True)
    bank = []
    for cid in PROMPTS:
        s = sheets[cid]
        bank.append(build_category(cid, s))
        print(f"{cid:20} {len(s['answers']):6}  {s['date']}  {s['prompt']}", file=sys.stderr)
    shutil.copy(src / "DATA-NOTICE.md", OUT / "DATA-NOTICE.md")
    BANK.write_text(dump(bank))
    n = sum(len(c["answers"]) for c in bank)
    print(f"wrote {BANK}: {len(bank)} categories, {n} answers, all tiers official", file=sys.stderr)


if __name__ == "__main__":
    main()
