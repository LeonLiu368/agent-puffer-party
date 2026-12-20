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
# Same ranks as Krillion's client: "too clever" counts as common (plankton).
TIER_RANK = {"plankton": 0, "tooclever": 0, "schooler": 1, "rare": 2, "deepcut": 3, "krillion": 4}

# "Dive" modifier: each step raises the lowest tier still accepted.
DIVE_LADDER: tuple[str | None, ...] = (None, "schooler", "rare", "deepcut")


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
    max_game_usd: float | None = None  # stop (abort) a game once its API cost reaches this; resume it later
    swap_on_empty: bool = True       # change category as soon as its last answer is used (games before 2026-12-20: False)
    # --- GUESS: not known from the official game ---
    meter_overflow_carries: bool = False  # GUESS: meter resets to 0 after an extra heart
    start_after_pop: str = "next"         # GUESS: "next" seat or "same" player starts after a pop
    # --- MODIFIERS: benchmark-only, not in the real game. All off by default. ---
    min_tier: str | None = None      # fixed rarity floor for the whole game, e.g. "rare" = rare answers and rarer only
    dive_every_turns: int = 0        # every N turns the rarity floor rises one step (DIVE_LADDER)
    dive_max_step: int = 2           # highest step: 1 = schooler+, 2 = rare+, 3 = deepcut+
    strikes_per_turn: int = 0        # this many rejected answers in one turn pops the puffer
    min_turn_decay_ms: int = 0       # minimum turn shrinks by this much every turn...
    min_turn_floor_ms: int = 2_000   # ...down to this
    extra: dict = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.timing not in ("virtual", "wall"):
            raise ValueError("timing must be 'virtual' or 'wall'")
        if self.start_after_pop not in ("next", "same"):
            raise ValueError("start_after_pop must be 'next' or 'same'")
        if self.min_tier is not None and self.min_tier not in TIER_RANK:
            raise ValueError(f"unknown min_tier {self.min_tier!r}")
        if not (0 <= self.dive_max_step < len(DIVE_LADDER)):
            raise ValueError("dive_max_step out of range")
        if not (0 < self.fuse_min_ms <= self.fuse_max_ms):
            raise ValueError("bad fuse range")


# Presets. "bench" uses only room settings the real game appears to allow
# (MAX_METER_TARGET 5000 and lives in its client code); "rare" adds one modifier.
PRESETS: dict[str, dict] = {
    "official": {},
    "bench": {"meter_target": 5_000, "lives": 1},
    "rare": {"meter_target": 5_000, "lives": 1, "min_tier": "rare"},   # bench, rare answers and rarer only
}
