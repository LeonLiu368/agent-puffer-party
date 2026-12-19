"""Category bank: official Krillion prompts, answers and tiers (built by tools/krillion_import.py)."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from .rules import TIERS
from .validator import Validator


@dataclass
class Category:
    id: str
    prompt: str
    kind: str                                  # "closed" or "open"
    answers: dict[str, list[str]]              # canonical -> aliases
    tiers: dict[str, str] = field(default_factory=dict)
    too_clever: list[str] = field(default_factory=list)
    krillion: str | None = None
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
        # aliases: Krillion's name variants; synonyms: WordNet names of the same thing (tools/synonyms.py)
        answers = {x["answer"]: [*x.get("aliases", []), *x.get("synonyms", [])] for x in d["answers"]}
        tiers = {x["answer"]: x["tier"] for x in d["answers"] if x.get("tier")}
        for t in tiers.values():
            if t not in TIERS:
                raise ValueError(f"{d['id']}: unknown tier {t!r}")
        return cls(d["id"], d["prompt"], d.get("kind", "open"), answers, tiers,
                   list(d.get("too_clever", [])), d.get("krillion"))


def load_bank(path: str | Path) -> list[Category]:
    return [Category.from_json(d) for d in json.loads(Path(path).read_text())]


DEFAULT_BANK = Path(__file__).resolve().parent.parent / "data" / "categories.json"
