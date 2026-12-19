import json

from puffer_bench.agents.openrouter import parse_spec
from puffer_bench.categories import DEFAULT_BANK, load_bank
from puffer_bench.runner import make_agent, run_games, speed_for
from puffer_bench.speedfit import fit, main, samples


def _write(tmp_path, rows):
    p = tmp_path / "events.jsonl"
    p.write_text("".join(json.dumps(r) + "\n" for r in rows))
    return str(p)


def _attempt(tokens, wall, model="m/x", provider="Prov", retries=0):
    return {"event": "attempt", "wall_ms": wall,
            "usage": {"model": model + "-2025", "spec_model": model, "provider": provider,
                      "completion_tokens": tokens, "retries": retries}}


def test_fit_recovers_a_clean_line():
    pts = [(t, 300 + 12 * t) for t in range(5, 400, 7)]
    r = fit(pts)
    assert r["base_ms"] == 300 and r["ms_per_token"] == 12 and r["ok"]


def test_fit_ignores_a_few_slow_outliers():
    pts = [(t, 300 + 12 * t) for t in range(5, 400, 5)] + [(50, 30_000), (60, 25_000)]
    r = fit(pts)
    assert abs(r["ms_per_token"] - 12) < 0.5 and abs(r["base_ms"] - 300) < 40


def test_fit_warns_when_lengths_are_too_similar():
    r = fit([(20 + i % 3, 500 + i) for i in range(40)])
    assert not r["ok"] and any("similar" in w for w in r["warnings"])


def test_samples_skip_retries_and_use_spec_model(tmp_path):
    p = _write(tmp_path, [_attempt(10, 500), _attempt(20, 700), _attempt(30, 9000, retries=2),
                          {"event": "attempt", "wall_ms": 5, "usage": {"steps": 1}}])
    assert samples([p]) == {"m/x@prov": [(10.0, 500.0), (20.0, 700.0)]}


def test_cli_writes_speeds_runner_can_use(tmp_path, capsys):
    p = _write(tmp_path, [_attempt(t, 250 + 8 * t) for t in range(5, 300, 5)])
    out = tmp_path / "speeds.json"
    main([p, "-o", str(out)])
    speeds = json.loads(out.read_text())["speeds"]
    assert speeds["m/x@prov"] == speeds["m/x"] == {"base_ms": 250.0, "ms_per_token": 8.0}
    a = make_agent("openrouter:m/x@Prov", {}, {"speeds": speeds})
    assert (a.base_ms, a.ms_per_token) == (250.0, 8.0)
    # options written in the spec win over the table
    b = make_agent("openrouter:m/x?ms_per_token=30", {}, {"speeds": speeds})
    assert (b.base_ms, b.ms_per_token) == (3000.0, 30.0)
    assert speed_for(parse_spec("openrouter:other/y"), speeds) is None


def test_attempts_log_wall_ms():
    r = run_games(["bot:plankton", "bot:deep"], load_bank(DEFAULT_BANK), games=1, seed=2)[0]
    att = [e for e in r.events if e["event"] == "attempt"]
    assert att and all(isinstance(e["wall_ms"], float) and e["wall_ms"] >= 0 for e in att)
