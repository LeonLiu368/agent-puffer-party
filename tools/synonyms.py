"""Add WordNet synonyms of official answers as aliases ("Carambola" = Star fruit).

Never adds an answer: a synonym is kept only if it names the same WordNet sense as an
official answer, inside the category's own branch of WordNet (so "Mercury" the planet
never becomes a programming language), and is not the name of another answer.
Run after tools/krillion_import.py. It (re)writes each answer's "synonyms" field in
data/categories.json; running it twice gives the same file.

    npm pack wordnet-db && tar xzf wordnet-db-*.tgz     # WordNet 3.0 -> package/dict
    python tools/synonyms.py package/dict

WordNet 3.0 (c) 2006 Princeton University, WordNet license.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
from krillion_import import BANK, dump  # noqa: E402
from puffer_bench.validator import normalize  # noqa: E402
from wordnet import WordNet  # noqa: E402

# category -> WordNet senses (lemma, words in its gloss) whose branch holds its answers
ROOTS: dict[str, list[tuple[str, str]]] = {
    "us_states": [("American state", "")],
    "greek_gods": [("Greek deity", "")],
    "fruits": [("edible fruit", ""), ("berry", "pulpy edible"), ("fruit tree", ""), ("shrub", "woody plant")],
    "dog_breeds": [("dog", "genus Canis")],
    "birds": [("bird", "warm-blooded")],
    "instruments": [("musical instrument", "")],
    "colors": [("chromatic color", ""), ("achromatic color", "")],
    "headwear": [("headdress", "clothing for the head")],
    "board_games": [("board game", "")],
    "cheeses": [("cheese", "pressed curd")],
    "euro_capitals": [("national capital", "")],
    "prog_langs": [("programming language", "")],
    "pasta": [("pasta", "shaped and dried")],
    "herbs_spices": [("herb", "potherb"), ("spice", "pungent"), ("herb", "aromatic")],
    "dances": [("dance", "rhythmical steps")],
    "kitchen_utensils": [("kitchen utensil", "")],
    "gemstones": [("gem", "crystalline rock"), ("gem", "precious or semiprecious")],
    "insects": [("insect", "")],
    "currencies": [("monetary unit", "")],
    "bones": [("bone", "rigid")],
    "living_fish": [("fish", "cold-blooded")],
    "carnivorous_mammals": [("mammal", "")],
    "tree_species": [("tree", "woody")],
    "euro_countries": [("European country", "")],
    "big_languages": [("natural language", "")],
    "root_vegetables": [("root vegetable", ""), ("vegetable", "edible")],
    "stick_sports": [("sport", "physical exertion")],
    "ium_elements": [("chemical element", "")],
}
SKIP = re.compile(r"^(genus|family|order|class) ", re.I)
# WordNet synonyms that are too loose for a game ("ball" for baseball, "jowl" for the jawbone)
DROP = {("stick_sports", "ball"), ("bones", "jowl")}


def synonyms(wn: WordNet, cat: dict) -> dict[str, list[str]]:
    senses = {}
    for lemma, hint in ROOTS.get(cat["id"], []):
        try:
            root = wn.find(lemma, hint)
        except KeyError:
            print(f"{cat['id']}: no WordNet sense {lemma!r}", file=sys.stderr)
            continue
        for s in wn.below(root):
            senses[s.offset] = s
    names = {}                                   # normalized name or alias -> answer (not synonyms)
    for a in cat["answers"]:
        for n in [a["answer"], *a["aliases"]]:
            names.setdefault(normalize(n), a["answer"])
    found: dict[str, set[str]] = defaultdict(set)    # synonym -> answers it could mean
    for s in senses.values():
        lemmas = [l for l in s.lemmas if not SKIP.search(l)]
        owners = {names[normalize(l)] for l in lemmas if normalize(l) in names}
        if len(owners) != 1:
            continue                              # no answer here, or two answers share a sense
        owner = owners.pop()
        for l in lemmas:
            if normalize(l) not in names and (cat["id"], normalize(l)) not in DROP:
                found[l].add(owner)
    out: dict[str, list[str]] = defaultdict(list)
    for syn, owners in found.items():
        if len(owners) == 1:                      # a synonym of two answers is ambiguous: skip
            out[owners.pop()].append(syn)
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("dict_dir", help="WordNet dict folder (has data.noun)")
    args = ap.parse_args()
    wn = WordNet(args.dict_dir)
    bank = json.loads(BANK.read_text())
    total = 0
    for cat in bank:
        syn = synonyms(wn, cat)
        for a in cat["answers"]:
            a.pop("synonyms", None)
            if syn.get(a["answer"]):
                a["synonyms"] = sorted(syn[a["answer"]])
                total += len(a["synonyms"])
        print(f"{cat['id']:20} +{sum(len(v) for v in syn.values())}", file=sys.stderr)
    BANK.write_text(dump(bank))
    print(f"{total} synonyms in {BANK}", file=sys.stderr)


if __name__ == "__main__":
    main()
