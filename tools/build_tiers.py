"""Build data/categories.json from data/categories.txt.

Rarity comes from wordfreq (how often a word or name shows up in text),
cut into tiers by percentile inside each category. "Too Clever" and
"One in a Krillion" are set by hand in the .txt file.

    pip install wordfreq
    python tools/build_tiers.py
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from puffer_bench.categories import assign_tiers, parse_txt, position_familiarity  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", default=str(ROOT / "data" / "categories.txt"))
    ap.add_argument("--out", default=str(ROOT / "data" / "categories.json"))
    args = ap.parse_args()

    try:
        from wordfreq import zipf_frequency
    except ImportError:
        zipf_frequency = None
        print("wordfreq not installed: using list order as familiarity", file=sys.stderr)

    cats = parse_txt(Path(args.src).read_text())
    for c in cats:
        if zipf_frequency is None:
            fam = position_familiarity(c)
        else:
            def fam(answer: str, aliases: list[str]) -> float:
                # main name only: short aliases ("Bass", "Horn") are common words
                # with other meanings and would make every answer look familiar
                return zipf_frequency(answer, "en")
        assign_tiers(c, fam)

    Path(args.out).write_text(json.dumps([c.to_json() for c in cats], indent=1, ensure_ascii=False) + "\n")
    n = sum(len(c.answers) for c in cats)
    print(f"wrote {len(cats)} categories, {n} answers -> {args.out}")


if __name__ == "__main__":
    main()
