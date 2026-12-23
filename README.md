# Puffer Party Bench

AI models play **Puffer Party**, the multiplayer category game from
[Krillion](https://krillion.io/party), at one table. A puffer with a hidden timer
goes round the table. The holder names a valid answer to pass it on. Rarer answers
score more. The last model with a heart wins.

**Results and replays: https://leonliu368.github.io/agent-puffer-party/**

[![Leaderboard](site/og.png)](https://leonliu368.github.io/agent-puffer-party/)

The games run on a local copy of the rules. Nothing plays on krillion.io.
Not affiliated with Krillion or its publisher.

## Results

8 models, 3 seeds, 3 games per seed. Main run: the clock charges 20 ms per token.
Time-pressure runs: the same games at 5 and 50 ms per token.

| Model | Wins, main run (9 games) | Wins, all speeds (27 games) | 95% CI, all speeds |
| --- | --- | --- | --- |
| GPT-6.3 Astra | 6 | 11 | 25–59% |
| Claude Fable 5.2 | 1 | 10 | 22–56% |
| Gemini 4 Carbon | 1 | 4 | 6–32% |
| Claude Opus 5.5 | 1 | 2 | 2–23% |
| GPT-6.2 Sol, Qwen4 Max, Kimi K3.1 Pro, DeepSeek V4.1 Flash | 0 | 0 | 0–12% |

27 games is a small sample: treat close ranks as ties. The site has the
leaderboard, the time-pressure chart and every game step by step. Method details
are below ([Rejected answers](#rejected-answers), [Models and settings](#models-and-settings)).

## Quick start

```bash
pip install -e ".[dev]"
python -m pytest -q
python -m puffer_bench.runner --players bot:plankton bot:deep bot:plankton bot:deep --games 100 --seed 1
```

With models through OpenRouter (the key comes from the environment only):

```bash
export OPENROUTER_API_KEY=...
python -m puffer_bench.runner --players "openrouter:<provider>/<model>@<provider>" bot:plankton bot:deep \
    --games 20 --max-turns 300 --out runs/first-llm
```

`--out DIR` writes `events.jsonl` (every event), `summary.json` and `replay.html`.

## Reproduce the results

| Run | Command |
| --- | --- |
| Main run (20 ms/token) | the loop in the header of `configs/main.sh` |
| Time pressure (5 and 50 ms/token) | `MS="5 50" REPS="1 2 3" bash configs/speed.sh` |

- A game cut off by an API error can be finished from where it stopped (see
  [Resume](#resume-a-cut-off-game)).
- The logs of the published games are in `site/data/`.

## How the game works

| Rule | Official game | `bench` preset (used for results) | Source |
| --- | --- | --- | --- |
| Hearts | start 2, max 5 | 1 | Krillion client code |
| Meter | 600 points = +1 heart | 5000 (no refill) | client code (`MAX_METER_TARGET`) |
| Fuse | hidden, random 10–30 s, carries over between holders | same | Krillion FAQ + code |
| Pass | next seat gets the time left; under 8 s resets to 8 s | same | FAQ + code |
| Pop | holder loses a heart, new random fuse | same | FAQ + code |
| Wrong answer | rejected, holder keeps the puffer | same | client code |
| Tier points | 10 / 15 / 30 / 60 / 85 / 100 | same | client code |
| Category change | not public | after 2 pops or when under 30% of answers are left; at once when the last answer is used | our guess (`--swap`) |

Under the official rules, fast players almost never lose hearts and the meter
refills them, so games rarely end (50 bot games: 43 hit the turn cap). `bench`
changes only limits that appear in the game's own code. See `Settings` in
`puffer_bench/rules.py`.

Other presets: `official` (the real defaults) and `rare` (`bench`, but only rare
answers or rarer count; not in the results).

### The clock

Real API speed depends on server load, so the game uses a fixed virtual clock:

```
one answer = 3 s + 20 ms × output tokens (thinking included)
```

- 3 s is human pace. With no thinking, a model can miss once per turn; a second
  miss usually pops it. At API speed (0.4 s) a model could miss 13 times in a row,
  and games never ended.
- 250 thinking tokens add 5 s.
- The optional reason line after the answer (`explain=on`) is free.
- Retries after API errors are free.
- Models are told the clock in seconds in their prompt.

| Clock | Misses allowed per turn (no thinking) | Median game, 8 simulated players |
| --- | --- | --- |
| 0.4 s + 20 ms/token | about 12 | hits the turn cap (68% of games) |
| 2–2.6 s + 20 ms/token | 2 | about 1,250 turns |
| **3 s + 20 ms/token** | **1** | **about 190 turns** |
| 4 s + 20 ms/token | 0 | about 60 turns |

To charge each model its own measured speed, `speedfit` fits
`wall time ≈ base_ms + ms_per_token × tokens` from logged games:

```bash
python -m puffer_bench.speedfit runs/*/events.jsonl -o speeds.json
python -m puffer_bench.runner ... --speeds speeds.json
```

The published runs do not use it.

### What a model sees

Each turn is one fresh, stateless request: the system prompt, then the current state.

| Line in the turn message |
| --- |
| category, answers already used (all players), hearts, meter, time held |
| the clock rule in seconds |
| this model's answers in this category, each `accepted, <tier>, <pts> pts` or `rejected, <reason>` |
| other players' answers in this category, same labels |

The model replies with one answer. With `explain=on` it adds a reason of up to 40
words on a second line. The exact prompt is `system_prompt()` in
`puffer_bench/agents/openrouter.py`; print it with
`python -c "from puffer_bench.agents.openrouter import system_prompt; print(system_prompt(5000, explain=True))"`.

The time-pressure runs add one line to the rules (exact text, 50 ms run):

> Time pressure in this game is HIGH: every 100 tokens you write costs 5 seconds, and the hidden timer can be as short as 10 seconds. Long thinking can use up the whole timer, so be aware of how much you write.

The 5 ms run says LOW, 0.5 seconds and "Thinking costs little time here."

### Models and settings

Reasoning effort "low", up to 2,000 output tokens, temperature 0.7. Each model is
pinned to one provider on OpenRouter (no fallbacks). Model IDs and providers are
in `configs/main.sh`.

### Rejected answers

Main run: 352 answers were rejected. 69 came too late, 18 repeated a used answer,
and 265 were not on the official sheets. Each of those 265 was judged one by one:
228 (86%) are real answers the sheets miss or list under another name, 11 were
wrong, and 13 were not answers (reasoning typed as the answer, cut off, "Pass").

| Model | Tries | Rejected | Real, missing from sheet | Valid | Valid if sheets were complete |
| --- | --- | --- | --- | --- | --- |
| GPT-6.3 Astra | 975 | 118 | 91 | 88% | 98% |
| Claude Fable 5.2 | 811 | 80 | 58 | 91% | 99% |
| Gemini 4 Carbon | 387 | 23 | 13 | 96% | 100% |
| Claude Opus 5.5 | 340 | 44 | 22 | 89% | 96% |
| GPT-6.2 Sol | 143 | 38 | 22 | 78% | 95% |
| Qwen4 Max | 105 | 21 | 12 | 88% | 100% |
| Kimi K3.1 Pro | 100 | 19 | 10 | 89% | 100% |
| DeepSeek V4.1 Flash | 18 | 9 | 0 | 100% | 100% |

"Real, missing from sheet" includes other names of a listed answer. A rejected
answer uses up time, not a heart, and every model plays by the same sheets. The
verdicts were made by an AI assistant (Claude), not checked by a person:
[all verdicts](data/audits/v9-rejects.json).

## Answer bank

**Every prompt, answer and tier is Krillion's own**, from the official daily-dive
answer sheets. We wrote or rated none of them.

| | Count |
| --- | --- |
| Categories | 30, each one official prompt, shown word for word |
| Answers | 53,433 (the full accepted list for each prompt) |

Source: [Microhx/krillion-answers](https://github.com/Microhx/krillion-answers),
rows with `source = official` (publisher reveal data, up to 2026-11-30). Rights stay
with Krillion's publisher. Its `DATA-NOTICE.md` is kept in `data/krillion/`.

<details>
<summary>The 30 categories</summary>

| Category | Official prompt | Answers |
| --- | --- | --- |
| us_states | Name a US state | 50 |
| shakespeare | Name a Shakespeare play | 44 |
| greek_gods | Name a Greek god or goddess | 80 |
| fruits | Name a fruit | 828 |
| dog_breeds | Name a dog breed | 113 |
| birds | Name a type of living bird (general types; species names are grouped) | 856 |
| instruments | Name a musical instrument | 3,118 |
| colors | Name a one-word color | 538 |
| headwear | Name a style of hat | 65 |
| board_games | Name a board game | 90 |
| cheeses | Name a type of cheese | 61 |
| euro_capitals | Name the capital city of a European country | 51 |
| prog_langs | Name a programming language | 78 |
| pasta | Name a pasta shape | 57 |
| car_brands | Name a car brand | 7,938 |
| herbs_spices | Name an herb or spice | 71 |
| dances | Name a style of dance | 92 |
| kitchen_utensils | Name a kitchen utensil | 57 |
| gemstones | Name a gemstone | 64 |
| insects | Name an insect | 52 |
| currencies | Name a current national or shared currency | 79 |
| bones | Name a bone in the human body | 58 |
| living_fish | Name a living fish | 37,016 |
| carnivorous_mammals | Name a carnivorous mammal | 1,439 |
| tree_species | Name a species of tree | 75 |
| euro_countries | Name a European country | 55 |
| big_languages | Name a language with more than 10 million total speakers | 123 |
| root_vegetables | Name a root vegetable | 40 |
| stick_sports | Name a sport played with a stick, bat, or club | 166 |
| ium_elements | Name a chemical element whose name ends in "-ium" | 79 |

</details>

| Tier | Points | Meaning |
| --- | --- | --- |
| plankton | 10 | most common |
| too clever | 15 | Krillion's own label, set per prompt |
| schooler | 30 | common |
| rare | 60 | uncommon |
| deep cut | 85 | very rare |
| one in a krillion | 100 | the rarest, 1–2 per prompt |

### Matching

An answer not on the official list is rejected, as in Krillion. Krillion's alias
list is not public, so an answer matches when it is:

| Rule | Example |
| --- | --- |
| the same name (case, accents, "the/a" ignored) | "the tempest" = The Tempest |
| the name without a "(...)" note, if no other answer has it | "Bulldog" = Bulldog (fish) |
| with or without the category's noun (hat, dance, cheese, tree, fish, bird, insect, dog) | "Bowler" = Bowler hat |
| a WordNet synonym of an official answer, in the category's branch of WordNet | "Carambola" = Star fruit |
| the same after removing spaces, hyphens, a possessive 's and one plural s | "Starfruit" = Star fruit |
| the same when ł, ø, ı, đ are read as l, o, i, d | "Złoty" = Zloty |
| a small typo, same first two letters: none under 6 letters, 1 edit for 6–9, 2 from 10 | "Salmonn" = Salmon |

A swapped vowel is not a typo in 1-edit words: "Tambura" ≠ Tambora. Synonyms never
add an answer: a synonym that could mean two answers is dropped. Each log records its
matcher version in `game_start`. The first 15 games used a looser typo rule (v1).

Rebuild the bank:

```bash
git clone --depth 1 https://github.com/Microhx/krillion-answers
python tools/krillion_import.py krillion-answers
npm pack wordnet-db && tar xzf wordnet-db-*.tgz      # WordNet 3.0 files
python tools/synonyms.py package/dict
```

## Code

| Path | What it does |
| --- | --- |
| `puffer_bench/runner.py` | runs games (`--workers N` in parallel), writes logs, prints metrics |
| `puffer_bench/simulator.py` | the game loop; a seed fixes seats, timers and categories |
| `puffer_bench/rules.py`, `swap.py` | rule settings, presets and category swap rules |
| `puffer_bench/validator.py` | answer matching |
| `puffer_bench/agents/openrouter.py` | OpenRouter players: provider pinning, clock, retries |
| `puffer_bench/agents/bots.py` | `plankton-bot` (common, fast) and `deep-bot` (rare, slower) |
| `puffer_bench/resume.py` | finishes a cut-off game |
| `puffer_bench/speedfit.py` | fits each model's real speed from logs |
| `puffer_bench/viewer/` | replay viewer |
| `puffer_bench/cua/` | computer-use track (experimental) |
| `tools/audit_rejects.py` | lists rejected answers, to check for missing spellings |
| `tools/krillion_import.py`, `synonyms.py`, `wordnet.py` | build the answer bank |
| `site/` | the public site |
| `data/dev-runs/` | test games from building the benchmark (not in the results) |

### Player options

`openrouter:<model>@<provider>?<options>`, for example
`openrouter:anthropic/claude-haiku-5.5@anthropic?reasoning=low&max_tokens=2000&label=haiku`

| Option | Values |
| --- | --- |
| `reasoning` | `off`, `on`, `minimal`, `low`, `medium`, `high` |
| `max_tokens` | output cap (default 256) |
| `temperature`, `label` | sampling temperature; display name |
| `explain` | `on`: a free reason line after the answer, shown in the viewer |
| `base_ms`, `ms_per_token` | this player's clock |

`reasoning=low` is a ceiling: models with adaptive thinking choose how much to use.
Compare models by the thinking tokens they used (`usage.reasoning_tokens` in the log).
The runner warns when over 2% of answers are cut off by `max_tokens`.

### Run limits

| Flag | Effect |
| --- | --- |
| `--max-turns N` | end a game after N turns; places go by hearts, then meter |
| `--resume` | keep saved games, play the cut-off ones again |

API errors are retried 6 times (1 to 32 s apart). A game that still fails is
marked aborted and left out of the results.

### Resume a cut-off game

```bash
python -m puffer_bench.resume runs/main/s2-r3 --verify                         # free check only
python -m puffer_bench.resume runs/main/s2-r3 --out runs/main/s2-r3-resumed
```

1. Replay: each player gives back its logged answers, time and usage.
2. Check: the replay must rebuild the logged events exactly, or it stops.
3. Live: from the stop point on, the real models answer.

Players have no chat history, so a fresh call at the stop point gets the same
message the first run would have sent.

### Replay viewer

```bash
python -m puffer_bench.viewer runs/x/events.jsonl -o runs/x/replay.html
```

One HTML file, no server. You can also drop an `events.jsonl` on the page.

| Control | Keys |
| --- | --- |
| step back / forward | ← → |
| play / pause | space |
| previous / next pop | [ ] |
| start / end | Home / End |

The viewer shows what players never see: the hidden fuse, every meter, answer
tiers, and for models the time, tokens and raw text (and thinking, when the
provider returns it).

### Computer-use track (experimental)

`cua:<model>` players see a screenshot of a local game page and reply with clicks
and key presses. The engine and scores are the same; each click and key press uses
clock time. Not part of the published results.

```bash
pip install -e ".[cua]"
python -m puffer_bench.runner --preset bench --games 20 --workers 4 \
  --players cua:<vision-model> openrouter:<same-model> bot:deep bot:plankton --out runs/cua1
```

Set `PUFFER_CHROMIUM=/path/to/chrome` if Chromium is not found.
`--traj DIR` saves a screenshot and the actions for every step.

### Site

`./site/build.sh` builds the site into `_site/`. A GitHub Action
(`.github/workflows/pages.yml`) publishes it on every push to `main`.
To add a run, copy its `events.jsonl` to `site/data/` and list it in `site/build.sh`.

## Known limits

- **Small sample.** 9 games per clock speed.
- **Partial answer sheets.** Krillion's hidden aliases are not public. Of the 265
  answers rejected as not on the sheets, 86% look like real answers listed under
  another name or missing (judged by Claude, not checked by a person). Every model
  faces the same sheets.
- **Coarse tiers.** Each prompt's tiers come from one daily game.
- **Fixed clock.** The clock is the same for every model, not measured speed.
- **Mixed rules.** 5 games ran before the category changed at once on an empty
  category, and each had a forced pop. Each log records its rules.

## Licenses

- Code: MIT, see `LICENSE`. It does not cover the data and marks below.
- Answer data: see `data/krillion/DATA-NOTICE.md`.
- WordNet 3.0 © 2006 Princeton University, under the
  [WordNet license](https://wordnet.princeton.edu/license-and-commercial-use).
- Provider logos: see `THIRD-PARTY-NOTICES.md`. Model names and marks belong to their owners.
