"""Replay viewer: bake a bot game and drive the page in Chromium."""
from __future__ import annotations

import pytest

from puffer_bench.categories import DEFAULT_BANK, load_bank
from puffer_bench.rules import PRESETS, Settings
from puffer_bench.runner import run_games
from puffer_bench.viewer import PLACEHOLDER, group_events, render


def _games():
    cats = load_bank(DEFAULT_BANK)
    res = run_games(["bot:deep", "bot:plankton", "bot:plankton"], cats, games=2, seed=4,
                    settings=Settings(**PRESETS["bench"], dive_every_turns=30, strikes_per_turn=3))
    return [{"seed": r.seed, "events": [{"game_seed": r.seed, **e} for e in r.events]} for r in res]


def test_group_and_render():
    games = _games()
    lines = [__import__("json").dumps(e) for g in games for e in g["events"]]
    assert [g["seed"] for g in group_events(lines)] == [g["seed"] for g in games]
    html = render(games)
    assert PLACEHOLDER not in html and "Name a" in html
    assert any(e["event"] == "turn_start" and "fuse_ms" in e for e in games[0]["events"])


def test_page_steps_through_a_game(tmp_path):
    pytest.importorskip("playwright.sync_api")
    from puffer_bench.cua.browser import shared_browser
    try:
        b = shared_browser()                 # one Playwright per process, shared with the cua tests
    except Exception:
        pytest.skip("Chromium not available")
    games = _games()
    page_file = tmp_path / "replay.html"
    page_file.write_text(render(games))
    errors = []
    pg = b.new_page(viewport={"width": 1100, "height": 800})
    try:
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.goto(page_file.as_uri())
        n = int(pg.get_attribute("#scrub", "max"))
        assert n > 5
        pg.keyboard.press("ArrowRight")
        assert pg.inner_text("#count").startswith("step 1 /")
        assert "\u201c" in pg.inner_text("#cap")
        pg.keyboard.press("End")
        assert "Game over" in pg.inner_text("#cap")
        pg.keyboard.press("[")                       # back to the last pop
        assert "Pop!" in pg.inner_text("#cap")
        pg.select_option("#game", "1")
        assert pg.inner_text("#count") == f"step 0 / {int(pg.get_attribute('#scrub', 'max'))}"
    finally:
        pg.close()
    assert errors == []


def test_repeat_games_on_one_seed_stay_apart():
    from puffer_bench.viewer import group_events
    ev = lambda seed, name: {"game_seed": seed, "event": name}
    lines = [ev(7, "game_start"), ev(7, "game_end"), ev(7, "game_start"), ev(7, "game_end"),
             ev(9, "game_start"), ev(9, "game_end")]
    g = group_events(lines)
    assert [(x["seed"], x.get("rep"), len(x["events"])) for x in g] == [(7, None, 2), (7, 2, 2), (9, None, 2)]
