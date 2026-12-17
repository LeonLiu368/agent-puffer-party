"""Replay viewer: bake events.jsonl into one self-contained HTML page.

    python -m puffer_bench.viewer runs/x/events.jsonl -o runs/x/replay.html

Open the HTML in any browser. It has no server and needs no install.
"""
from __future__ import annotations

import json
from pathlib import Path

from ..categories import DEFAULT_BANK, load_bank

TEMPLATE = Path(__file__).parent / "replay.html"
PLACEHOLDER = "/*__REPLAY_DATA__*/"


def group_events(lines) -> list[dict]:
    """events.jsonl lines (or dicts) -> [{"seed": ..., "events": [...]}], in file order."""
    games: dict = {}
    for line in lines:
        e = json.loads(line) if isinstance(line, str) else line
        if not e:
            continue
        key = e.get("game_seed", e.get("seed", 0))
        games.setdefault(key, []).append(e)
    return [{"seed": k, "events": v} for k, v in games.items()]


def render(games: list[dict], bank_path: str | Path = DEFAULT_BANK, *, title: str | None = None,
           about: str | None = None, link: str | None = None, link_text: str | None = None) -> str:
    """games: [{"seed", "events", optional "run"}]. Title/about/link show in the header and footer."""
    try:
        prompts = {c.id: c.prompt for c in load_bank(bank_path)}
    except Exception:
        prompts = {}
    meta = {k: v for k, v in {"title": title, "about": about, "link": link, "link_text": link_text}.items() if v}
    data = json.dumps({"prompts": prompts, "games": games, **meta}, separators=(",", ":"))
    data = data.replace("</", "<\\/")          # keep "</script>" inside strings harmless
    return TEMPLATE.read_text().replace(PLACEHOLDER, data)


def write_replay(games: list[dict], out: str | Path, bank_path: str | Path = DEFAULT_BANK,
                 max_games: int | None = 50, **meta) -> Path:
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render(games[:max_games] if max_games else games, bank_path, **meta))
    return out
