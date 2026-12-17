"""Game constants for Puffer Party.

Defaults come from krillion.io (FAQ + the game's client code, read 2026-12-16).
Values marked GUESS are not known from the official game and can be changed.
"""
from __future__ import annotations

from dataclasses import dataclass, field

# Rarity tiers: points added to the meter for one valid answer.
TIER_POINTS: dict[str, int] = {
    "plankton": 10,    # the answer everyone says
    "tooclever": 15,   # a famous "obscure" pick
    "schooler": 30,    # solid, common enough
    "rare": 60,        # genuinely uncommon
    "deepcut": 85,     # true obscurity
    "krillion": 100,   # the hand-picked gem
}
TIERS = tuple(TIER_POINTS)


@dataclass(frozen=True)
class Settings:
    # --- official defaults ---
    lives: int = 2
    max_lives: int = 5
    meter_target: int = 600
    min_turn_ms: int = 8_000
    fuse_min_ms: int = 10_000
    fuse_max_ms: int = 30_000
    # --- benchmark settings ---
    timing: str = "virtual"          # "virtual" (tokens -> time) or "wall" (real response time)
    attempt_floor_ms: int = 250      # every attempt costs at least this much time
    max_attempts_per_turn: int = 40  # safety stop for agents that never answer
    max_turns: int = 3_000           # safety stop for a whole game
    # --- GUESS: not known from the official game ---
    meter_overflow_carries: bool = False  # GUESS: meter resets to 0 after an extra heart
    start_after_pop: str = "next"         # GUESS: "next" seat or "same" player starts after a pop
    extra: dict = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.timing not in ("virtual", "wall"):
            raise ValueError("timing must be 'virtual' or 'wall'")
        if self.start_after_pop not in ("next", "same"):
            raise ValueError("start_after_pop must be 'next' or 'same'")
        if not (0 < self.fuse_min_ms <= self.fuse_max_ms):
            raise ValueError("bad fuse range")
