"""The Puffer Party game loop.

One shared hidden fuse. The holder answers; a valid new answer passes the
puffer to the next seat, who inherits the time left (at least min_turn_ms).
A wrong answer only costs time. If the fuse runs out, the holder loses a
heart, a new random fuse starts, and the swap policy may change the category.
Last player with hearts wins. Every game is set by its seed.
"""
from __future__ import annotations

import random
import time
from dataclasses import dataclass, field

from .agents.base import Action, Agent, Observation, PlayerView
from .agents.openrouter import AdapterError
from .categories import Category
from .rules import DIVE_LADDER, TIER_POINTS, TIER_RANK, Settings
from .swap import SwapPolicy, SwapState
from .validator import MATCHER_VERSION


@dataclass
class Player:
    seat: int
    agent: Agent
    hearts: int
    meter: int = 0
    place: int | None = None

    @property
    def alive(self) -> bool:
        return self.hearts > 0


@dataclass
class GameResult:
    seed: int
    status: str                      # "done", "aborted" (API failure) or "max_turns"
    places: dict[int, int]           # seat -> finish place (1 = winner)
    names: dict[int, str]
    events: list[dict] = field(default_factory=list)
    error: str | None = None


class Game:
    def __init__(self, agents: list[Agent], categories: list[Category], seed: int,
                 swap: SwapPolicy, settings: Settings | None = None):
        if len(agents) < 2:
            raise ValueError("need at least 2 players")
        self.s = settings or Settings()
        self.rng = random.Random(seed)
        self.seed = seed
        self.swap = swap
        self.players = [Player(i, a, self.s.lives) for i, a in enumerate(agents)]
        self.all_categories = list(categories)
        self.queue = list(categories)
        self.rng.shuffle(self.queue)
        self.events: list[dict] = []
        self.clock_ms = 0.0
        self.cost_usd = 0.0              # API cost so far (from each action's usage)
        for p in self.players:
            p.agent.reset(p.seat, random.Random(self.rng.random()))

    # ---- helpers -------------------------------------------------------
    def _log(self, kind: str, **kw) -> None:
        self.events.append({"t_ms": round(self.clock_ms, 1), "event": kind, **kw})

    def _new_fuse(self) -> float:
        return self.rng.uniform(self.s.fuse_min_ms, self.s.fuse_max_ms)

    def _next_alive(self, seat: int) -> int:
        n = len(self.players)
        for k in range(1, n + 1):
            p = self.players[(seat + k) % n]
            if p.alive:
                return p.seat
        return seat

    def _alive(self) -> list[Player]:
        return [p for p in self.players if p.alive]

    def _next_category(self, current: Category | None = None) -> Category:
        if not self.queue:   # every category used once this game: start over
            self.queue = ([c for c in self.all_categories if c is not current]
                          or list(self.all_categories))
            self.rng.shuffle(self.queue)
            self._log("bank_recycled")
        return self.queue.pop()

    def _floor(self, turns: int) -> str | None:
        """Lowest tier still accepted: the fixed min_tier, or the rising dive floor, whichever is higher."""
        fixed = self.s.min_tier
        if not self.s.dive_every_turns:
            return fixed
        dive = DIVE_LADDER[min(self.s.dive_max_step, (turns - 1) // self.s.dive_every_turns)]
        if fixed is None or (dive is not None and TIER_RANK[dive] > TIER_RANK[fixed]):
            return dive
        return fixed

    def _min_turn(self, turns: int) -> float:
        return max(self.s.min_turn_floor_ms if self.s.min_turn_decay_ms else 0,
                   self.s.min_turn_ms - self.s.min_turn_decay_ms * (turns - 1))

    def _view(self, p: Player, cat: Category, used: list[str], held: float,
              reject: tuple[str, str] | None, attempts: int,
              floor: str | None = None, strikes_left: int | None = None,
              rejected: list[tuple[str, str]] | None = None,
              log: list[tuple] | None = None, turn: int | None = None) -> Observation:
        # log: this category's landed attempts by everyone, in order: (seat, text, result, tier, points, turn)
        log = log or []
        return Observation(
            category=cat.prompt, category_id=cat.id, used_answers=list(used),
            my_seat=p.seat, my_hearts=p.hearts, my_meter=p.meter,
            meter_target=self.s.meter_target, held_for_ms=held,
            last_reject=reject[0] if reject else None,
            last_reject_reason=reject[1] if reject else None,
            attempts_this_turn=attempts,
            players=[PlayerView(q.seat, q.agent.name, q.hearts, q.alive) for q in self.players],
            min_tier=floor, strikes_left=strikes_left, rejected_this_turn=list(rejected or []),
            my_answers=[(t, r, tier, pts, n == turn) for q, t, r, tier, pts, n in log if q == p.seat],
            others_answers=[(t, r, tier, pts) for q, t, r, tier, pts, _ in log if q != p.seat],
        )

    def _timed_act(self, agent: Agent, obs: Observation) -> tuple[Action, float, float]:
        """-> (action, game time it costs, real time the call took). Real time is
        logged as wall_ms in both timing modes, so speeds can be measured later."""
        t0 = time.perf_counter()
        act = agent.act(obs)
        wall = (time.perf_counter() - t0) * 1000
        self.cost_usd += (act.usage or {}).get("cost_usd") or 0.0
        if self.s.timing == "virtual":
            spent = act.elapsed_ms
        else:  # wall clock: real time, plus the bot's own time model if it has one
            spent = wall + (act.elapsed_ms if agent.simulated_time else 0.0)
        return act, max(self.s.attempt_floor_ms, spent), wall

    # ---- main loop -----------------------------------------------------
    def play(self) -> GameResult:
        names = {p.seat: p.agent.name for p in self.players}
        cat = self._next_category()
        used: list[str] = []
        pops_on_cat = 0
        # every landed attempt in this category, in order: (seat, text, result, tier, points, turn)
        cat_log: list[tuple] = []
        fuse = self._new_fuse()
        holder = self.rng.choice(self.players).seat
        self._log("game_start", seed=self.seed, players=names, category=cat.id,
                  rules={"lives": self.s.lives, "max_lives": self.s.max_lives,
                         "meter_target": self.s.meter_target, "strikes_per_turn": self.s.strikes_per_turn,
                         "dive_every_turns": self.s.dive_every_turns, "min_tier": self.s.min_tier,
                         "matcher": MATCHER_VERSION, "swap_on_empty": self.s.swap_on_empty})
        turns = 0
        status, error = "done", None

        while len(self._alive()) > 1:
            turns += 1
            if turns > self.s.max_turns:
                status = "max_turns"
                break
            if self.s.max_game_usd is not None and self.cost_usd >= self.s.max_game_usd:
                # checked between turns, so the log ends cleanly and resume.py can finish the game
                status, error = "aborted", f"cost cap: ${self.cost_usd:.2f} >= ${self.s.max_game_usd:.2f}"
                break
            p = self.players[holder]
            min_turn = self._min_turn(turns)
            if fuse < min_turn:
                fuse = float(min_turn)
            floor = self._floor(turns)
            if turns > 1 and floor != self._floor(turns - 1):
                self._log("dive", min_tier=floor)
            # spectator-only: agents never see events, so logging the hidden fuse is safe
            self._log("turn_start", seat=p.seat, turn=turns, fuse_ms=round(fuse, 1))
            held, attempts, reject, rejects = 0.0, 0, None, 0
            rejected: list[tuple[str, str]] = []
            passed = struck = False
            while attempts < self.s.max_attempts_per_turn:
                strikes_left = (self.s.strikes_per_turn - rejects) if self.s.strikes_per_turn else None
                obs = self._view(p, cat, used, held, reject, attempts, floor, strikes_left, rejected,
                                 cat_log, turns)
                try:
                    act, spent, wall = self._timed_act(p.agent, obs)
                except AdapterError as e:
                    status, error = "aborted", str(e)
                    break
                attempts += 1
                if spent >= fuse:          # the puffer pops before the answer lands
                    self.clock_ms += fuse
                    held += fuse
                    fuse = 0.0
                    self._log("attempt", seat=p.seat, text=act.answer, result="too_late",
                              spent_ms=round(spent, 1), wall_ms=round(wall, 1), usage=act.usage)
                    break
                fuse -= spent
                held += spent
                self.clock_ms += spent
                m = cat.validator.check(act.answer) if act.answer else None
                why = None
                if m is None or m.canonical is None:
                    why = "invalid"
                elif m.canonical in used:
                    why = "repeat"
                elif floor and TIER_RANK[cat.tier(m.canonical)] < TIER_RANK[floor]:
                    why = "shallow"
                if why:
                    reject = (act.answer, why)
                    rejected.append(reject)
                    cat_log.append((p.seat, act.answer, why, None, None, turns))
                    rejects += 1
                    self._log("attempt", seat=p.seat, text=act.answer, result=why,
                              canonical=m.canonical if m else None,
                              tier=cat.tier(m.canonical) if m and m.canonical else None,
                              spent_ms=round(spent, 1), wall_ms=round(wall, 1), usage=act.usage)
                    if self.s.strikes_per_turn and rejects >= self.s.strikes_per_turn:
                        struck = True
                        break
                    continue
                # valid new answer
                tier = cat.tier(m.canonical)
                pts = TIER_POINTS[tier]
                used.append(m.canonical)
                cat_log.append((p.seat, m.canonical, "valid", tier, pts, turns))
                p.meter += pts
                gained = False
                if p.meter >= self.s.meter_target:
                    if p.hearts < self.s.max_lives:
                        p.hearts += 1
                        gained = True
                    p.meter = p.meter - self.s.meter_target if self.s.meter_overflow_carries else 0
                self._log("attempt", seat=p.seat, text=act.answer, result="valid",
                          canonical=m.canonical, match=m.kind, tier=tier, points=pts,
                          meter=p.meter, heart_gained=gained, hearts=p.hearts,
                          spent_ms=round(spent, 1), wall_ms=round(wall, 1), usage=act.usage)
                passed = True
                if self.s.swap_on_empty and len(used) >= len(cat.answers):
                    # no answer left: change category now, not after a forced pop
                    cat = self._next_category(cat)
                    used, pops_on_cat = [], 0
                    cat_log = []
                    self._log("category", category=cat.id, reason="empty")
                break
            if status == "aborted":
                break
            self._log("turn_end", seat=p.seat, outcome="pass" if passed else "pop",
                      held_ms=round(held, 1), attempts=attempts)
            if passed:
                holder = self._next_alive(p.seat)
                continue
            if (struck or attempts >= self.s.max_attempts_per_turn) and fuse > 0:
                self.clock_ms += fuse   # struck out or stuck: the fuse runs out now
                fuse = 0.0
            # pop
            p.hearts -= 1
            pops_on_cat += 1
            self._log("pop", seat=p.seat, hearts=p.hearts, category=cat.id)
            if not p.alive:
                p.place = len(self._alive()) + 1
                self._log("out", seat=p.seat, place=p.place)
            if len(self._alive()) <= 1:
                break
            swap_state = SwapState(pops_on_cat, len(used), len(cat.answers))
            if self.swap.decide(swap_state, self.rng):
                cat = self._next_category(cat)
                used, pops_on_cat = [], 0
                cat_log = []
                self._log("category", category=cat.id)
            fuse = self._new_fuse()
            holder = p.seat if (self.s.start_after_pop == "same" and p.alive) else self._next_alive(p.seat)

        alive = self._alive()
        if status == "done" and len(alive) == 1:
            alive[0].place = 1
        else:  # unfinished: rank the rest by hearts, then meter
            rest = sorted((q for q in self.players if q.place is None),
                          key=lambda q: (-q.hearts, -q.meter))
            for i, q in enumerate(rest, start=1):
                q.place = i
        places = {q.seat: q.place for q in self.players}
        self._log("game_end", status=status, places=places, error=error)
        return GameResult(self.seed, status, places, names, self.events, error)
