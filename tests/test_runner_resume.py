import json

import pytest

from puffer_bench import runner
from puffer_bench.agents.openrouter import AdapterError, post_chat
from puffer_bench.categories import DEFAULT_BANK, load_bank


def test_resume_keeps_saved_games_and_plays_the_rest(tmp_path, capsys):
    out = tmp_path / "run"
    args = ["--players", "bot:plankton", "bot:deep", "bot:plankton", "--preset", "bench",
            "--seed", "3", "--out", str(out)]
    runner.main(args + ["--games", "2"])
    first = (out / "events.jsonl").read_text()
    with pytest.raises(SystemExit):          # won't overwrite a run by accident
        runner.main(args + ["--games", "4"])
    runner.main(args + ["--games", "4", "--resume"])
    text = (out / "events.jsonl").read_text()
    assert text.startswith(first)
    seeds = {json.loads(l)["game_seed"] for l in text.splitlines()}
    assert len(seeds) == 4
    assert json.loads((out / "summary.json").read_text())["games"] == 4
    # same 4 games as one fresh run
    fresh = tmp_path / "fresh"
    runner.main(args[:-1] + [str(fresh), "--games", "4"])
    key = lambda t: sorted(json.dumps({k: v for k, v in json.loads(l).items() if k != "wall_ms"})
                           for l in t.splitlines())
    assert key(text) == key((fresh / "events.jsonl").read_text())


def test_budget_stops_new_games(monkeypatch):
    cats = load_bank(DEFAULT_BANK)
    monkeypatch.setattr(runner, "game_cost", lambda r: 1.0)
    res = runner.run_games(["bot:plankton", "bot:deep"], cats, 5, 1, budget_usd=2.0)
    assert len(res) == 2


def test_empty_200_reply_is_retried():
    calls = []

    def send(url, headers, body):
        calls.append(1)
        return (200, {"error": {"message": "upstream"}}) if len(calls) < 3 else (200, {"choices": [{}]})

    data, retries = post_chat({}, {}, transport=send, sleep=lambda s: None)
    assert retries == 2 and data["choices"]
    with pytest.raises(AdapterError):
        post_chat({}, {}, transport=lambda *a: (200, None), sleep=lambda s: None, max_retries=2)
