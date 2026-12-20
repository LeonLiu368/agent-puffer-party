import argparse
from pathlib import Path

from ..categories import DEFAULT_BANK
from . import group_events, write_replay

ap = argparse.ArgumentParser(
    prog="python -m puffer_bench.viewer",
    description="Bake one or more events.jsonl files into a replay page you can open in a browser.")
ap.add_argument("events", nargs="+",
                help="events.jsonl files from `runner --out DIR`. Name a run with NAME=PATH "
                     "(default name: the file's folder, or the file name for site/data/*.jsonl)")
ap.add_argument("-o", "--out", default=None, help="output HTML (default: replay.html next to the first file)")
ap.add_argument("--games", type=int, default=50, help="max games per run (0 = all)")
ap.add_argument("--bank", default=str(DEFAULT_BANK), help="category bank, for prompt text")
ap.add_argument("--title", default=None, help="page title")
ap.add_argument("--about", default=None, help="footer text")
ap.add_argument("--link", default=None, help="footer link, e.g. the repository URL")
ap.add_argument("--home", default=None, help="link back to a home page, shown above the title")
a = ap.parse_args()

games, many = [], len(a.events) > 1
for spec in a.events:
    name, _, path = spec.rpartition("=") if "=" in spec else ("", "", spec)
    src = Path(path)
    if not name and many:
        name = src.parent.name if src.name == "events.jsonl" else src.stem
    run = group_events(src.read_text().splitlines())
    run = run[: a.games] if a.games else run
    for g in run:
        if name:
            g["run"] = name
    games += run
    print(f"{name or src}: {len(run)} games")
out = write_replay(games, a.out or Path(a.events[0].rpartition("=")[2]).with_name("replay.html"),
                   a.bank, None, title=a.title, about=a.about, link=a.link, home=a.home)
print(f"wrote {out} ({len(games)} games)")
