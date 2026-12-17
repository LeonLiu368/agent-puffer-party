"""Fixed-strategy bots: a stable baseline to compare agents against.

A bot "knows" a random part of each answer list (more of the common
answers, less of the rare ones), takes longer to recall rarer answers,
and sometimes slips (a repeat or a typo).
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field

from ..categories import Category
from .base import Action, Agent, Observation


@dataclass
class BotProfile:
    name: str
    know: dict[str, float]          # tier -> chance the bot knows an answer of that tier
    recall_ms: dict[str, float]     # tier -> mean time to come up with it
    prefer_rare: float              # chance to pick the rarest known answer (else the most common)
    slip: float                     # chance an attempt is a repeat or a typo
    blank_ms: float = 2_500         # time spent when it knows nothing left


PLANKTON = BotProfile(
    name="plankton-bot",
    know={"plankton": 0.95, "tooclever": 0.6, "schooler": 0.7, "rare": 0.25, "deepcut": 0.08, "krillion": 0.03},
    recall_ms={"plankton": 1_800, "tooclever": 2_500, "schooler": 2_600, "rare": 4_000, "deepcut": 6_000, "krillion": 7_000},
    prefer_rare=0.0,
    slip=0.08,
)

DEEP = BotProfile(
    name="deep-bot",
    know={"plankton": 0.9, "tooclever": 0.8, "schooler": 0.8, "rare": 0.6, "deepcut": 0.4, "krillion": 0.3},
    # rare picks can run past the 8 s minimum turn (mean x 1.4): the risk of going deep
    recall_ms={"plankton": 2_000, "tooclever": 2_800, "schooler": 3_000, "rare": 4_000, "deepcut": 5_800, "krillion": 6_500},
    prefer_rare=0.7,
    slip=0.12,
)

PROFILES = {"plankton": PLANKTON, "deep": DEEP}

_RARITY = {"plankton": 0, "tooclever": 1, "schooler": 2, "rare": 3, "deepcut": 4, "krillion": 5}


def _typo(word: str, rng: random.Random) -> str:
    """A heavy typo the validator will not accept."""
    letters = "zqxjkv"
    return "".join(rng.choice(letters) for _ in range(max(4, len(word)))) + "x"


@dataclass
class Bot(Agent):
    profile: BotProfile
    bank: dict[str, Category]
    simulated_time: bool = True
    _rng: random.Random = field(default_factory=random.Random, repr=False)
    _known: dict[str, list[str]] = field(default_factory=dict, repr=False)

    @property
    def name(self) -> str:  # type: ignore[override]
        return self.profile.name

    def reset(self, seat: int, rng: random.Random) -> None:
        self._rng = random.Random(rng.random())
        self._known = {}

    def _knowledge(self, cat: Category) -> list[str]:
        if cat.id not in self._known:
            self._known[cat.id] = [a for a in cat.answers
                                   if self._rng.random() < self.profile.know[cat.tier(a)]]
        return self._known[cat.id]

    def _recall(self, tier: str) -> float:
        return self.profile.recall_ms[tier] * self._rng.uniform(0.7, 1.4)

    def act(self, obs: Observation) -> Action:
        cat = self.bank[obs.category_id]
        used = set(obs.used_answers)
        options = [a for a in self._knowledge(cat) if a not in used
                   and (obs.min_tier is None or _RARITY[cat.tier(a)] >= _RARITY[obs.min_tier])]
        if not options:
            return Action("", self.profile.blank_ms * self._rng.uniform(0.8, 1.2))
        if self._rng.random() < self.profile.slip:
            if obs.used_answers and self._rng.random() < 0.5:
                return Action(self._rng.choice(obs.used_answers), self._recall("plankton"))
            return Action(_typo(options[0], self._rng), self._recall("plankton"))
        options.sort(key=lambda a: _RARITY[cat.tier(a)])
        pick = options[-1] if self._rng.random() < self.profile.prefer_rare else options[0]
        return Action(pick, self._recall(cat.tier(pick)))


def make_bot(kind: str, bank: dict[str, Category]) -> Bot:
    if kind not in PROFILES:
        raise ValueError(f"unknown bot {kind!r}; choose from {sorted(PROFILES)}")
    return Bot(PROFILES[kind], bank)
