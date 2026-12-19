"""The one interface every player uses: observation in, answer out."""
from __future__ import annotations

import random
from dataclasses import asdict, dataclass, field


@dataclass
class PlayerView:
    seat: int
    name: str
    hearts: int
    alive: bool


@dataclass
class Observation:
    """What a player sees while holding the puffer. The fuse time is hidden."""
    category: str                 # prompt text, e.g. "Name a fish"
    category_id: str
    used_answers: list[str]       # answers already used for this question, in order
    my_seat: int
    my_hearts: int
    my_meter: int
    meter_target: int
    held_for_ms: float            # how long this player has held the puffer this turn
    last_reject: str | None       # the player's last rejected text this turn
    last_reject_reason: str | None  # "invalid" or "repeat"
    attempts_this_turn: int
    players: list[PlayerView] = field(default_factory=list)
    min_tier: str | None = None     # rarity floor (min_tier / dive modifiers): answers below this tier are rejected
    strikes_left: int | None = None # "strikes" modifier: rejects left before the puffer pops
    rejected_this_turn: list[tuple[str, str]] = field(default_factory=list)  # (text, reason), oldest first
    my_earlier_rejects: list[tuple[str, str]] = field(default_factory=list)  # own rejects in earlier turns, this category
    my_valid_answers: list[tuple[str, str, int]] = field(default_factory=list)  # own (answer, tier, points), this category
    others_rejects: list[tuple[str, str]] = field(default_factory=list)  # other players' rejects, this category, oldest first

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class Action:
    answer: str
    elapsed_ms: float = 0.0       # virtual time this attempt took
    usage: dict = field(default_factory=dict)  # tokens, cost, provider, retries...


class Agent:
    """Base class. `simulated_time=True` means elapsed_ms is the agent's own
    time model (bots); in wall-clock mode real time is added on top."""

    name: str = "agent"
    simulated_time: bool = False

    def reset(self, seat: int, rng: random.Random) -> None:
        """Called at the start of each game."""

    def act(self, obs: Observation) -> Action:
        raise NotImplementedError

    def close(self) -> None:
        """Called after each game (browser agents free their page here)."""
