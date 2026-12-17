import argparse
from pathlib import Path

from ..categories import DEFAULT_BANK
from . import group_events, write_replay

ap = argparse.ArgumentParser(prog="python -m puffer_bench.viewer",
                             description="Bake events.jsonl into a replay page you can open in a browser.")
ap.add_argument("events", help="events.jsonl from `runner --out DIR`")
ap.add_argument("-o", "--out", default=None, help="output HTML (default: replay.html next to the events)")
ap.add_argument("--games", type=int, default=50, help="max games to include (0 = all)")
ap.add_argument("--bank", default=str(DEFAULT_BANK), help="category bank, for prompt text")
a = ap.parse_args()
src = Path(a.events)
games = group_events(src.read_text().splitlines())
out = write_replay(games, a.out or src.with_name("replay.html"), a.bank, a.games or None)
print(f"wrote {out} ({min(len(games), a.games or len(games))} of {len(games)} games)")
