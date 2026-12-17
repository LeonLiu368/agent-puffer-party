# puffer-party-bench

A benchmark for AI agents playing **Puffer Party**, the multiplayer category game from
[Krillion](https://krillion.io/party). It runs a local copy of the game rules. It does not
play on the live site.

## Quick start

```bash
pip install -e ".[dev]"
python -m pytest -q
python -m puffer_bench.runner --players bot:plankton bot:deep bot:plankton bot:deep --games 100 --seed 1
```

With an LLM through OpenRouter (key from the environment, never from config):

```bash
export OPENROUTER_API_KEY=...
python -m puffer_bench.runner --players "openrouter:<provider>/<model>@<provider>" bot:plankton bot:deep \
    --games 20 --max-turns 300 --out runs/first-llm
```

## Rules used (defaults)

| Rule | Value | Source |
| --- | --- | --- |
| Start hearts | 2 (max 5) | Krillion client code |
| Fuse | hidden, random 10–30 s, shared by the room | Krillion FAQ + code |
| Pass | next seat gets the time left | FAQ |
| Minimum turn | under 8 s left resets to 8 s | FAQ + code |
| Pop | holder loses a heart, new random fuse | FAQ + code |
| Wrong answer | rejected, holder keeps the puffer | client code |
| Meter | 600 points = +1 heart. Tier points 10 / 15 / 30 / 60 / 85 / 100 | client code |
| Turn order | next seat | game owner |

Guesses (changeable): the category swap rule (`--swap`), meter reset after a heart,
who starts after a pop. See `puffer_bench/rules.py` and `puffer_bench/swap.py`.

## Layout

| Path | What it does |
| --- | --- |
| `data/categories.txt` | 30 starter categories, hand-written: `Answer\|alias\|alias` |
| `tools/build_tiers.py` | ranks answers with `wordfreq`, cuts them into the 6 tiers → `data/categories.json` |
| `puffer_bench/validator.py` | normalize, alias lookup, 1–2 letter fuzzy match |
| `puffer_bench/simulator.py` | the game loop; every game is replayable from its seed |
| `puffer_bench/agents/bots.py` | `plankton-bot` (common, fast) and `deep-bot` (rare, slower) |
| `puffer_bench/agents/openrouter.py` | OpenRouter adapter: provider pinning, token-based virtual time, cost, retries |
| `puffer_bench/runner.py` | runs matches, writes `events.jsonl` + `summary.json`, prints metrics |

## Virtual time

Each LLM call costs `base_ms + ms_per_token × completion tokens` (defaults 400 ms + 20 ms/token).
Reasoning tokens count. Retries after API errors are not charged. `--timing wall` uses real time.

## Known limits (phase 1)

- Answer lists are hand-written seed data, not Krillion's lists. Open categories are partial,
  so an agent can give a fair answer that is rejected. Every rejected answer is logged.
- Rarity uses word frequency of the main name. This is rough for words with other meanings.
- Under the official rules, a player who always answers in under 8 s only pops when out of
  answers, and the meter refills hearts. Games between fast players may never end.

## Presets (`--preset`)

| Preset | Settings | Median game, fast bots* |
| --- | --- | --- |
| `official` | real defaults | never ends (cap hit in 100% of games) |
| `bench` | meter target 5000 (no heart refill), 1 life | 180 turns |
| `hard` | `bench` + dive (rarity floor rises every 30 turns) + 3 strikes per turn | about 140 turns |

`bench` changes only limits that appear in the game's own code (`MAX_METER_TARGET` 5000,
lives). `hard` adds benchmark-only modifiers, see `Settings` in `puffer_bench/rules.py`.
*2 strong + 2 weak bots that answer in about 1 s, 200 games each.
