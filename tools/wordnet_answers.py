"""Grow the answer bank from WordNet: every noun under a category's root sense.

Writes data/extra/<category>.json. build_tiers.py merges these with the
hand-written seed list (open categories only) and sets tiers.

    npm pack wordnet-db && tar xzf wordnet-db-*.tgz
    python tools/wordnet_answers.py package/dict
    python tools/build_tiers.py
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

from wordnet import WordNet  # noqa: E402

# category -> [(lemma, words from the sense's gloss)], plus senses to leave out.
ROOTS: dict[str, list[tuple[str, str]]] = {
    "greek_gods":       [("Greek deity", "")],
    "fruits":           [("edible fruit", ""), ("berry", "pulpy edible")],
    "vegetables":       [("vegetable", "edible")],
    "dog_breeds":       [("dog", "genus Canis")],
    "mammals":          [("mammal", "")],
    "birds":            [("bird", "warm-blooded")],
    "fish":             [("fish", "cold-blooded")],
    "instruments":      [("musical instrument", "")],
    "sports":           [("sport", "physical exertion")],
    "colors":           [("chromatic color", ""), ("achromatic color", "")],
    "headwear":         [("headdress", "clothing for the head")],
    "board_games":      [("board game", "")],
    "cheeses":          [("cheese", "pressed curd")],
    "prog_langs":       [("programming language", "")],
    "pasta":            [("pasta", "shaped and dried")],
    "herbs_spices":     [("herb", "potherb"), ("spice", "pungent")],
    "dances":           [("dance", "rhythmical steps")],
    "kitchen_utensils": [("kitchen utensil", "")],
    "gemstones":        [("gem", "crystalline rock"), ("gem", "precious or semiprecious")],
    "trees":            [("tree", "woody")],
    "insects":          [("insect", "")],
    "languages":        [("natural language", "")],
    "currencies":       [("monetary unit", "")],
    "bones":            [("bone", "rigid")],
}

# Branches to cut out of a category, and how deep to go (sports: stop before
# single moves like "crab" or "dip").
EXCLUDE: dict[str, list[tuple[str, str]]] = {
    "mammals":      [("dog", "genus Canis"), ("domestic cat", "")],
    "bones":        [("tooth", "hard bonelike"), ("fishbone", "")],
    "herbs_spices": [("tea", "dried leaves")],
    "sports":       [("swimming stroke", ""), ("dive", "headlong plunge"), ("floating", "floats on the water"),
                     ("dressage", ""), ("casting", "fishing")],
}
MAX_DEPTH: dict[str, int] = {}
JUNK = re.compile(r"monetary unit$|^fractional |^bitch$|^gib$|^stud$|^chop$", re.I)
# Leaves under a sport that are moves, results or formats, not sports.
CAT_JUNK: dict[str, re.Pattern] = {
    "sports": re.compile(r"^(crab|dip|steal|hunt|troll|doubles|singles|perfect game|no-hit game|daisy cutter|"
                         r"match play|medal play|round of golf|Fosbury flop|battledore)$|-hitter$|^professional ", re.I),
}

# Senses that sit under a root but are not answers a player means
# ("young mammal", "female mammal", "pup").
SKIP = re.compile(r"^(genus|family|order|class|subfamily|suborder|superfamily) |"
                  r"^(young|female|male|baby|adult|immature) |^(pup|puppy|cub|calf|foal|kitten|fetus|embryo)$",
                  re.I)


def under(wn: WordNet, root, depth: int | None, cut: set[str]):
    """Synsets below root, not inside a cut branch, at most `depth` levels down."""
    todo, seen = [(o, 1) for o in root.hypo], set()
    while todo:
        off, d = todo.pop()
        if off in seen or off in cut or (depth and d > depth):
            continue
        seen.add(off)
        yield wn.syn[off]
        todo.extend((o, d + 1) for o in wn.syn[off].hypo)


def extract(wn: WordNet, roots: list[tuple[str, str]], exclude=(), depth: int | None = None,
            junk: re.Pattern | None = None) -> list[dict]:
    cut = {wn.find(l, h).offset for l, h in exclude}
    genera = {l.split(" ", 1)[1].lower() for s in wn.syn.values() for l in s.lemmas
              if l.lower().startswith("genus ")}

    def latin(l: str) -> bool:      # "Potos flavus": a binomial on a known genus
        w = l.split()
        return len(w) == 2 and w[0][:1].isupper() and w[0].lower() in genera and w[1].islower()

    seen: dict[str, dict] = {}
    for lemma, hint in roots:
        for s in under(wn, wn.find(lemma, hint), depth, cut):
            names = [l for l in s.lemmas if not SKIP.search(l) and not JUNK.search(l)
                     and not (junk and junk.search(l))]
            common = [l for l in names if not latin(l)]
            if not common:
                continue
            canon = common[0][:1].upper() + common[0][1:]
            key = canon.lower()
            if key in seen:
                continue
            aliases = [l for l in names if l != common[0]]
            seen[key] = {"answer": canon, "aliases": aliases, "gloss": s.gloss[:120]}
    return list(seen.values())


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("dict_dir", help="WordNet dict folder (has data.noun)")
    ap.add_argument("ids", nargs="*")
    args = ap.parse_args()
    wn = WordNet(args.dict_dir)
    out = ROOT / "data" / "extra"
    out.mkdir(parents=True, exist_ok=True)
    for cid in args.ids or list(ROOTS):
        items = extract(wn, ROOTS[cid], EXCLUDE.get(cid, ()), MAX_DEPTH.get(cid), CAT_JUNK.get(cid))
        (out / f"{cid}.json").write_text(json.dumps(
            {"source": "WordNet 3.0 (Princeton)", "roots": ROOTS[cid], "items": items},
            indent=1, ensure_ascii=False) + "\n")
        print(f"{cid:16} {len(items):5}", file=sys.stderr)


if __name__ == "__main__":
    main()
