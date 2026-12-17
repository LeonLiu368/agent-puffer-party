"""When does the category change after a pop?

The real rule runs on Krillion's server and is not known. Each policy here
is one guess; pick one with --swap. All policies swap when no unused
answer is left.
"""
from __future__ import annotations

import random
from dataclasses import dataclass


@dataclass
class SwapState:
    pops_on_category: int   # pops since this category started (this pop included)
    used: int               # answers used in this category
    total: int              # answers in this category


class SwapPolicy:
    name = "base"

    def should_swap(self, s: SwapState, rng: random.Random) -> bool:
        raise NotImplementedError

    def decide(self, s: SwapState, rng: random.Random) -> bool:
        if s.used >= s.total:
            return True
        return self.should_swap(s, rng)


class Always(SwapPolicy):
    name = "always"

    def should_swap(self, s, rng):
        return True


class Never(SwapPolicy):
    name = "never"

    def should_swap(self, s, rng):
        return False


@dataclass
class PoolThreshold(SwapPolicy):
    """Swap when the share of unused answers drops below `frac`."""
    frac: float = 0.3
    name = "pool"

    def should_swap(self, s, rng):
        return (s.total - s.used) / s.total < self.frac


@dataclass
class AfterNPops(SwapPolicy):
    n: int = 2
    name = "pops"

    def should_swap(self, s, rng):
        return s.pops_on_category >= self.n


@dataclass
class RandomSwap(SwapPolicy):
    p: float = 0.5
    name = "random"

    def should_swap(self, s, rng):
        return rng.random() < self.p


@dataclass
class PoolOrPops(SwapPolicy):
    """Default guess: swap when the pool is low OR after n pops."""
    frac: float = 0.3
    n: int = 2
    name = "pool_or_pops"

    def should_swap(self, s, rng):
        return (s.total - s.used) / s.total < self.frac or s.pops_on_category >= self.n


def make_policy(spec: str) -> SwapPolicy:
    """'always', 'never', 'pool:0.3', 'pops:2', 'random:0.5', 'pool_or_pops:0.3:2'."""
    name, *args = spec.split(":")
    if name == "always":
        return Always()
    if name == "never":
        return Never()
    if name == "pool":
        return PoolThreshold(float(args[0]) if args else 0.3)
    if name == "pops":
        return AfterNPops(int(args[0]) if args else 2)
    if name == "random":
        return RandomSwap(float(args[0]) if args else 0.5)
    if name == "pool_or_pops":
        return PoolOrPops(float(args[0]) if args else 0.3, int(args[1]) if len(args) > 1 else 2)
    raise ValueError(f"unknown swap policy {spec!r}")
