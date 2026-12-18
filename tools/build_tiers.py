"""Build data/categories.json from data/categories.txt + data/extra/*.json.

Answers: the hand-written seed list, plus extra answers from WordNet
(tools/wordnet_answers.py) for open categories. Closed categories (countries,
states, ...) keep their seed list.

Rarity, best source first:
  0. data/krillion/<category>.json (tools/krillion_import.py): Krillion's own
     tiers, for the 22 categories that match one of its daily prompts. Its
     answers are added too (open categories).
  1. data/ratings.json (tools/rate_familiarity.py): an LLM's estimate of how
     many of 100 adults would name each answer, cut at fixed points
     (categories.RATING_CUTS). Fetched answers it flags as not fair are dropped.
  2. wordfreq (how often a word shows up in text), cut by share of total
     frequency (categories.MASS_CUTS). Weak on names made of common words.
"Too Clever", "One in a Krillion" and tiers=... overrides are set by hand in
the .txt file.

    pip install wordfreq
    python tools/build_tiers.py
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from puffer_bench.categories import (  # noqa: E402
    Category, assign_tiers, assign_tiers_by_mass, assign_tiers_by_rating, parse_txt,
    position_familiarity)
from puffer_bench.validator import normalize  # noqa: E402

EXTRA = ROOT / "data" / "extra"
KRILLION = ROOT / "data" / "krillion"
RATINGS = ROOT / "data" / "ratings.json"


def ambiguous(alias: str, main: str, zipf) -> bool:
    """A one-word alias far more common than the answer's own name likely means
    something else: "dolphin" for dolphinfish, "crab" for crab louse."""
    if zipf is None or " " in alias.strip():
        return False
    za = zipf(alias, "en")
    if za >= 3.0 and normalize(main).startswith(normalize(alias) + " "):
        return True                     # "American" for "American English"
    return za >= 3.0 and za > zipf(main, "en") + 0.5


def merge_extra(cat: Category, extra: dict, zipf=None, grow_closed: bool = False) -> int:
    """Add fetched answers and new aliases to cat. Closed lists only grow from an
    authoritative sheet (grow_closed). Returns answers added."""
    taken = {normalize(n): a for a, al in cat.answers.items() for n in [a, *al]}
    main = {normalize(a): a for a in cat.answers}        # main names, any source
    seed = dict(main)                                     # main names in the hand-written list
    if grow_closed:                                       # an official sheet may use a seed alias
        seed.update({normalize(n): a for a, al in cat.answers.items() for n in al})
    added = 0
    for r in extra.get("items", []):
        names = [r["answer"], *r.get("aliases", [])]
        # Same thing if its main name is a main name here, or one of its names is a
        # seed answer. Never via shared aliases: "honey bear" is both a kinkajou and
        # a sun bear, and merging on it would lose one of them.
        hit = main.get(normalize(r["answer"])) or next(
            (seed[normalize(n)] for n in names if normalize(n) in seed), None)
        if hit is None:
            if cat.kind == "closed" and not grow_closed:
                continue
            hit = r["answer"]
            owner = taken.get(normalize(hit))
            if owner is not None:                # a main name beats another answer's alias
                cat.answers[owner] = [x for x in cat.answers[owner] if normalize(x) != normalize(hit)]
            cat.answers[hit] = []
            taken[normalize(hit)] = main[normalize(hit)] = hit
            added += 1
        for n in names:                         # new aliases only if no other answer owns them
            k = normalize(n)
            if k and k not in taken and not (n != r["answer"] and ambiguous(n, r["answer"], zipf)):
                cat.answers[hit].append(n)
                taken[k] = hit
    return added


# "Katsura tree" should also match "Katsura": short alias without the category word.
HEAD_WORDS = re.compile(r"\s+(tree|cheese|dance|dancing|bone|hat|cap|language|pasta)$", re.I)


def short_aliases(cat: Category, zipf=None) -> None:
    """Only when the short word is itself rare: "Katsura" yes, "Tulip" (tulip tree) no."""
    taken = {normalize(n) for a, al in cat.answers.items() for n in [a, *al]}
    for a, al in cat.answers.items():
        for n in [a, *al]:
            short = HEAD_WORDS.sub("", n)
            if (short != n and len(short) >= 4 and normalize(short) not in taken
                    and (zipf is None or zipf(short, "en") < 3.0)):
                al.append(short)
                taken.add(normalize(short))


def krillion_tiers(cat: Category, sheet: dict) -> dict[str, str]:
    """Krillion's tier for each of our answers that its sheet names."""
    owner: dict[str, str] = {}
    for a in cat.answers:                       # main names first, then aliases
        owner.setdefault(normalize(a), a)
    for a, al in cat.answers.items():
        for n in al:
            owner.setdefault(normalize(n), a)
    out: dict[str, str] = {}
    for r in sheet.get("items", []):
        a = next((owner[normalize(n)] for n in [r["answer"], *r.get("aliases", [])]
                  if normalize(n) in owner), None)
        if a is not None:
            out.setdefault(a, r["tier"])
    return out


def use_krillion_tiers(cat: Category, kt: dict[str, str]) -> None:
    """Krillion's tier beats our rating; our hand-set tiers beat both."""
    hand = set(cat.too_clever) | {cat.krillion} | set(cat.overrides)
    cat.tiers.update({a: t for a, t in kt.items() if a in cat.answers and a not in hand})


def frequency(cat: Category, zipf) -> dict[str, float]:
    """Occurrences per billion words, best of the answer and its aliases.
    Aliases count at a tenth: short ones ("Bass", "Horn") are common words."""
    out = {}
    for a, al in cat.answers.items():
        f = 10 ** zipf(a, "en")
        for x in al:
            f = max(f, 0.1 * 10 ** zipf(x, "en"))
        out[a] = f if f > 1 else 0.0          # zipf 0 = not seen
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", default=str(ROOT / "data" / "categories.txt"))
    ap.add_argument("--out", default=str(ROOT / "data" / "categories.json"))
    ap.add_argument("--no-extra", action="store_true", help="seed list only")
    args = ap.parse_args()

    try:
        from wordfreq import zipf_frequency
    except ImportError:
        zipf_frequency = None
        print("wordfreq not installed: using list order as familiarity", file=sys.stderr)

    ratings = {} if args.no_extra or not RATINGS.exists() else json.loads(RATINGS.read_text())
    cats = parse_txt(Path(args.src).read_text())
    for c in cats:
        f = EXTRA / f"{c.id}.json"
        seed = set(c.answers)
        n0 = len(seed)
        kf = KRILLION / f"{c.id}.json"
        sheet = json.loads(kf.read_text()) if kf.exists() and not args.no_extra else {}
        if sheet:                               # Krillion's own list first: its spellings win
            merge_extra(c, sheet, zipf_frequency, grow_closed=True)
        if not args.no_extra and f.exists():
            merge_extra(c, json.loads(f.read_text()), zipf_frequency)
        short_aliases(c, zipf_frequency)
        kt = krillion_tiers(c, sheet) if sheet else {}
        rated = (ratings.get(c.id) or {}).get("answers", {})
        if all(a in rated or a in kt for a in c.answers) and (rated or kt):
            for a in [a for a in c.answers if a not in seed and a not in kt and not rated[a]["ok"]]:
                del c.answers[a]                # grown, Krillion lacks it, and the rater says it is not fair
            assign_tiers_by_rating(c, {a: rated[a]["n"] for a in c.answers if a in rated})
            use_krillion_tiers(c, kt)
        elif zipf_frequency is None:
            assign_tiers(c, position_familiarity(c))
        else:
            assign_tiers_by_mass(c, frequency(c, zipf_frequency))
        counts = [sum(1 for x in c.tiers.values() if x == t) for t in ("plankton", "schooler", "rare", "deepcut")]
        print(f"{c.id:16} {n0:4} -> {len(c.answers):5}   plankton/schooler/rare/deep {counts}", file=sys.stderr)

    Path(args.out).write_text(json.dumps([c.to_json() for c in cats], indent=1, ensure_ascii=False) + "\n")
    n = sum(len(c.answers) for c in cats)
    print(f"wrote {len(cats)} categories, {n} answers -> {args.out}")


if __name__ == "__main__":
    main()
