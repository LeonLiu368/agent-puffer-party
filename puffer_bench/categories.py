"""Category bank: prompts, answers, aliases and rarity tiers."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .rules import TIERS
from .validator import Validator

# Share of answers in each tier, most familiar first. Manual tiers
# (tooclever, krillion) are set by hand and taken out before the cut.
TIER_CUTS: list[tuple[str, float]] = [
    ("plankton", 0.20),
    ("schooler", 0.35),
    ("rare", 0.25),
    ("deepcut", 0.20),
]


@dataclass
class Category:
    id: str
    prompt: str
    kind: str                                  # "closed" or "open"
    answers: dict[str, list[str]]              # canonical -> aliases
    tiers: dict[str, str] = field(default_factory=dict)
    too_clever: list[str] = field(default_factory=list)
    krillion: str | None = None
    overrides: dict[str, str] = field(default_factory=dict)   # hand-set tiers (word-frequency mistakes)
    _validator: Validator | None = field(default=None, repr=False, compare=False)

    @property
    def validator(self) -> Validator:
        if self._validator is None:
            self._validator = Validator(self.answers)
        return self._validator

    def tier(self, canonical: str) -> str:
        return self.tiers.get(canonical, "schooler")

    def to_json(self) -> dict:
        return {
            "id": self.id, "prompt": self.prompt, "kind": self.kind,
            "answers": [{"answer": a, "aliases": al, "tier": self.tier(a)}
                        for a, al in self.answers.items()],
            "too_clever": self.too_clever, "krillion": self.krillion,
        }

    @classmethod
    def from_json(cls, d: dict) -> "Category":
        answers = {x["answer"]: list(x.get("aliases", [])) for x in d["answers"]}
        tiers = {x["answer"]: x["tier"] for x in d["answers"] if x.get("tier")}
        for t in tiers.values():
            if t not in TIERS:
                raise ValueError(f"{d['id']}: unknown tier {t!r}")
        return cls(d["id"], d["prompt"], d.get("kind", "open"), answers, tiers,
                   list(d.get("too_clever", [])), d.get("krillion"))


def parse_txt(text: str) -> list[Category]:
    """Parse data/categories.txt (see the format notes at its top)."""
    cats: list[Category] = []
    cur: Category | None = None
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("@"):
            parts = [p.strip() for p in line[1:].split("|")]
            cid, prompt, kind = parts[0], parts[1], parts[2]
            cur = Category(cid, prompt, kind, {})
            for opt in parts[3:]:
                k, _, v = opt.partition("=")
                if k == "too_clever":
                    cur.too_clever = [x.strip() for x in v.split(";") if x.strip()]
                elif k == "krillion":
                    cur.krillion = v.strip()
                elif k == "tiers":              # tiers=Georgia:schooler;Chad:rare
                    for pair in v.split(";"):
                        name, _, t = pair.rpartition(":")
                        if t.strip() not in TIERS:
                            raise ValueError(f"{cur.id}: unknown tier {t!r}")
                        cur.overrides[name.strip()] = t.strip()
            cats.append(cur)
            continue
        if cur is None:
            raise ValueError(f"answer line before any @category: {line!r}")
        for item in line.split(","):
            item = item.strip()
            if not item:
                continue
            names = [n.strip() for n in item.split("|") if n.strip()]
            if names[0] in cur.answers:
                raise ValueError(f"{cur.id}: duplicate answer {names[0]!r}")
            cur.answers[names[0]] = names[1:]
    for c in cats:
        for name in [*c.too_clever, *([c.krillion] if c.krillion else []), *c.overrides]:
            if name not in c.answers:
                raise ValueError(f"{c.id}: manual tier answer {name!r} is not in the list")
    return cats


def assign_tiers(cat: Category, familiarity: Callable[[str, list[str]], float]) -> None:
    """Rank answers by familiarity and cut them into tiers by percentile."""
    manual = {a: "tooclever" for a in cat.too_clever}
    if cat.krillion:
        manual[cat.krillion] = "krillion"
    rest = [a for a in cat.answers if a not in manual]
    order = {a: i for i, a in enumerate(cat.answers)}
    # most familiar first; list order breaks ties (lists are written common -> rare)
    rest.sort(key=lambda a: (-familiarity(a, cat.answers[a]), order[a]))
    tiers: dict[str, str] = dict(manual)
    n = len(rest)
    start = 0.0
    for name, share in TIER_CUTS:
        lo, hi = round(start * n), round((start + share) * n)
        for a in rest[lo:hi]:
            tiers[a] = name
        start += share
    for a in rest:              # rounding leftovers go to the rarest tier
        tiers.setdefault(a, "deepcut")
    cat.tiers = {**tiers, **cat.overrides}


# Tiers by share of total familiarity (word frequency), most familiar first. A long
# tail of obscure answers barely moves the famous ones, unlike count cuts.
MASS_CUTS: list[tuple[str, float]] = [
    ("plankton", 0.50),
    ("schooler", 0.80),
    ("rare", 0.95),
    ("deepcut", 1.00),
]
MASS_POWER = 0.5    # < 1 flattens the head so plankton is not just 3 answers


def assign_tiers_by_mass(cat: Category, views: dict[str, float],
                         cuts: list[tuple[str, float]] = MASS_CUTS, power: float = MASS_POWER) -> None:
    """Sort by views; an answer's tier is set by the share of all views above it."""
    manual = {a: "tooclever" for a in cat.too_clever}
    if cat.krillion:
        manual[cat.krillion] = "krillion"
    order = {a: i for i, a in enumerate(cat.answers)}
    rest = sorted((a for a in cat.answers if a not in manual),
                  key=lambda a: (-views.get(a, 0.0), order[a]))
    w = {a: max(views.get(a, 0.0), 0.0) ** power for a in rest}
    total = sum(w.values()) or 1.0
    tiers: dict[str, str] = dict(manual)
    seen = 0.0
    for a in rest:
        share = seen / total                    # attention held by answers more familiar than a
        tiers[a] = next((name for name, hi in cuts if share < hi), cuts[-1][0])
        seen += w[a]
    cat.tiers = {**tiers, **cat.overrides}


# Tiers from an LLM rating: how many of 100 adults would name the answer.
# Fixed cut points, so list length does not matter. Fitted to Krillion's own
# daily-dive tiers on 22 matching prompts (README: "Compared with Krillion").
RATING_CUTS: list[tuple[str, int]] = [("plankton", 80), ("schooler", 20), ("rare", 3), ("deepcut", 0)]


def assign_tiers_by_rating(cat: Category, n: dict[str, int],
                           cuts: list[tuple[str, int]] = RATING_CUTS) -> None:
    tiers = {a: next(t for t, lo in cuts if n.get(a, 0) >= lo) for a in cat.answers}
    tiers.update({a: "tooclever" for a in cat.too_clever})
    if cat.krillion:
        tiers[cat.krillion] = "krillion"
    cat.tiers = {**tiers, **cat.overrides}


def position_familiarity(cat: Category) -> Callable[[str, list[str]], float]:
    """Fallback when wordfreq is not installed: earlier in the list = more familiar."""
    order = {a: i for i, a in enumerate(cat.answers)}
    return lambda a, _al: -order[a]


def load_bank(path: str | Path) -> list[Category]:
    path = Path(path)
    if path.suffix == ".json":
        return [Category.from_json(d) for d in json.loads(path.read_text())]
    cats = parse_txt(path.read_text())
    for c in cats:
        assign_tiers(c, position_familiarity(c))
    return cats


DEFAULT_BANK = Path(__file__).resolve().parent.parent / "data" / "categories.json"
