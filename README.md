# AgentPufferParty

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

**Empty category (changed 2026-12-20).** When a valid answer uses the last answer
in a category, the category now changes at once, with no pop (`swap_on_empty`).
Before, the swap rule ran only after a pop, so the next holder had no answer left
and had to lose a heart. This forced 5 heart losses in the 15 games so far (all
played under the old rule; each log's `rules.swap_on_empty` says which rule it used,
and the resume tool reads it back).

## Layout

| Path | What it does |
| --- | --- |
| `tools/krillion_import.py` | builds the bank from 30 official Krillion daily-dive answer sheets → `data/categories.json` |
| `data/krillion/DATA-NOTICE.md` | the source dataset's notice (kept with the data) |
| `tools/synonyms.py`, `tools/wordnet.py` | adds WordNet synonyms of official answers (never new answers) |
| `tools/audit_rejects.py` | lists answers a run rejected, to check for missing spellings |
| `puffer_bench/validator.py` | normalize, alias lookup, 1–2 letter typo match (matcher v2, see below) |
| `puffer_bench/simulator.py` | the game loop; every game is replayable from its seed |
| `puffer_bench/agents/bots.py` | `plankton-bot` (common, fast) and `deep-bot` (rare, slower) |
| `puffer_bench/agents/openrouter.py` | OpenRouter adapter: provider pinning, token-based virtual time, cost, retries |
| `puffer_bench/resume.py` | finishes an aborted game: replays the log, then goes on live |
| `puffer_bench/runner.py` | runs matches (`--workers N` in parallel), writes `events.jsonl` + `summary.json`, prints metrics |
| `puffer_bench/cua/` | local computer-use track: game page, browser seats, vision + bot policies |
| `puffer_bench/speedfit.py` | measure each model's real speed from logged games, for `--speeds` |
| `puffer_bench/viewer/` | replay viewer: one HTML page per run, step through every answer |

## Virtual time

Each LLM call costs `base_ms + ms_per_token × completion tokens` (defaults **3 s + 20 ms/token**).
Reasoning tokens count; the reason line (`explain=on`) does not. Retries after API errors are
not charged. `--timing wall` uses real time.

**Why 3 s (human pace).** The official 8 s minimum turn only bites if one turn takes 8 s.
At API speed (0.4 s per answer) a model could miss 13 times in a row and still pass, so
games never end. A human needs roughly 2–6 s to think of an answer and ~2 s to type it, and
the bots already play at that pace. With a 3 s base a model can miss once per turn; a second
miss pops it. The game rules stay official.

| Clock | Misses allowed per turn (no thinking) | Median game, 8 simulated models (`bench`) |
| --- | --- | --- |
| 0.4 s + 20 ms/token (old) | ~12 | hits the cap (68% of games) |
| 2–2.6 s + 20 ms/token | 2 | ~1,250 turns, 45–50% capped |
| **3 s + 20 ms/token** | **1** | **~190 turns, 0% capped** |
| 4 s + 20 ms/token | 0 (every miss pops) | ~60 turns |

Thinking still costs time on top: 250 thinking tokens = 5 s. Models are told the clock in
numbers (prompt v5): "each answer costs 3 seconds, plus 0.02 seconds per token you write,
including any thinking. Example: thinking 250 tokens makes one answer take 3 + 5 = 8 seconds."
The numbers follow each player's own `base_ms` and `ms_per_token`. Under `official` (2 hearts,
the meter refills them) games never end at any clock, so runs use `bench`.

### What each turn's message lists (prompt v9)

| Line | Since |
| --- | --- |
| Category, used answers (all players), hearts, meter, time held | v1 |
| Clock cost in seconds | v5 |
| **Your answers in this category**: one line, each labelled `accepted, <tier>, <pts> pts` or `rejected, <reason>`, plus `this turn` (newest 20) | v9 (was 3 lines, v4–v7) |
| **Other players' answers in this category**: one line, same labels (newest 40) | v9 (v8 listed rejects only) |
| Reason line up to 40 words (was 12); still free on the clock | v9 |

Calls stay stateless: each turn is one fresh request, and the message carries the game state.

The 20 ms/token default is a rough guess, the same for every model. To charge each model
its own measured speed instead:

```bash
# 1. play as usual: every attempt logs wall_ms (real time of the call)
python -m puffer_bench.runner --players "openrouter:anthropic/claude-haiku-5.5@anthropic?reasoning=low" \
  bot:plankton bot:deep bot:plankton --games 20 --preset bench --out runs/haiku
# 2. fit wall_ms ≈ base_ms + ms_per_token × output tokens, per model and provider
python -m puffer_bench.speedfit runs/*/events.jsonl -o speeds.json
# 3. play with measured speeds
python -m puffer_bench.runner ... --speeds speeds.json
```

The fit is robust to a few slow calls (Theil-Sen line) and skips retried
calls. It warns when there are under 30 calls, or when output lengths are too
alike to tell the fixed cost from the per-token cost (common with reasoning off,
where answers are ~5–10 tokens; add some reasoning-on games to the data).
Pin the provider (`@provider`), since speed depends on it. Note: a `--speeds` table replaces
the 3 s human-pace base with the API's own latency (~0.3 s). Options in the spec
(`?base_ms=…&ms_per_token=…`) override the table.

First measurement (Dec 2026, 68 calls): Claude Haiku 5.5 ≈ 341 ms + 7.8 ms/token
(~128 tokens/s), so the default overcharges it per token about 2.5×.

Related work: [Real-Time Reasoning Gym](https://arxiv.org/abs/2511.04898) also
turns output tokens into time, and reports results at several time pressures.

## Answer bank

**Every prompt, answer and tier is Krillion's own** (official daily-dive answer sheets).
Nothing is written or rated by us.

| | Count |
| --- | --- |
| Categories | 30, each one official daily-dive prompt, shown to models word for word |
| Answers | 53,433 (the publisher's full accepted list for each prompt) |
| Tiers | 100% official |

Source: [Microhx/krillion-answers](https://github.com/Microhx/krillion-answers), rows with
`source = official` (publisher reveal data, up to 2026-11-30). Not official, not affiliated;
rights stay with Krillion's publisher. Its `DATA-NOTICE.md` is kept in `data/krillion/`.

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

Tiers (set by Krillion from its players' answers):

| Tier | Points | Answers |
| --- | --- | --- |
| plankton | 10 | most common |
| too clever | 15 | Krillion's own label, set per prompt (scores low) |
| schooler | 30 | common |
| rare | 60 | uncommon |
| deep cut | 85 | very rare |
| krillion | 100 | the single rarest, 1–2 per prompt |

### Matching

An answer not on the official list is rejected, as in Krillion. Krillion's own alias list
is not public, so an answer matches:

| Rule | Example |
| --- | --- |
| official name (case, accents, "the/a" ignored) | "the tempest" = The Tempest |
| name without a "(...)" note, if no other answer has it | "Bulldog" = Bulldog (fish) |
| with or without the category's own noun (hat, dance, cheese, tree, fish, bird, insect, dog) | "Bowler" = Bowler hat |
| WordNet synonym of an official answer, in the category's own branch of WordNet | "Carambola" = Star fruit, "Ladybird" = Ladybug |
| spaces, hyphens, a possessive 's and one plural s ignored | "Starfruit" = Star fruit, "Clove" = Cloves |
| letters like ł, ø, ı, đ read as l, o, i, d | "Złoty" = Zloty, "Dong" = Đồng |
| small typos, same first two letters: none under 6 letters, 1 edit for 6–9, 2 from 10 | "Salmonn" = Salmon |
| one vowel swapped for another is not a typo (1-edit words) | "Tambura" ≠ Tambora |

Matcher v2 (games logged with `"matcher": "v2"` in `game_start`). The v9 games used v1
(same first letter, 1 edit from 4 letters), which matched different real things:
Ugni → Ugli, Culantro → Cilantro, Crowberry → Cowberry, Tubax → Tuba. Re-checked on all
15 games' 3,923 answers, v2 changes 12 distinct answers: those wrong matches are gone, and
"Riyal", "Krone", "Mahlab" and "Sichuan pepper" (real variants that only v1's loose typo rule
caught) are now rejected unless the sheets list them.

WordNet synonyms (2,220) sit in each answer's `synonyms` field. They never add an answer:
a synonym that could mean two answers is dropped, and "Mercury" the planet never counts as
a programming language.

Rebuild:

```bash
git clone --depth 1 https://github.com/Microhx/krillion-answers
python tools/krillion_import.py krillion-answers
npm pack wordnet-db && tar xzf wordnet-db-*.tgz      # WordNet 3.0 files
python tools/synonyms.py package/dict
```

WordNet 3.0 © 2006 Princeton University, used under the
[WordNet license](https://wordnet.princeton.edu/license-and-commercial-use).

## Known limits

- Krillion's hidden aliases and grouping are not public. A fair answer can be rejected when
  the list only has a longer or grouped name: "Dulcimer" (list: Hammered dulcimer, ...),
  "Weta" (the insect list has 52 general types). Run `tools/audit_rejects.py` after a run and
  report the false-reject rate per model.
- Each prompt's tiers come from one daily game. Small sheets (40–90 answers) have coarse tiers.
- Under the official rules, a player who always answers in under 8 s only pops when out of
  answers, and the meter refills hearts. Games between fast players may never end.

## Presets (`--preset`)

| Preset | Settings | Median game, fast bots* |
| --- | --- | --- |
| `official` | real defaults | rarely ends (cap hit in 43 of 50 games) |
| `bench` | meter target 5000 (no heart refill), 1 life | 71 turns |
| `rare` | `bench` + only rare answers or rarer count, from the first turn (our own modifier) | see below |

`bench` changes only limits that appear in the game's own code (`MAX_METER_TARGET` 5000,
lives). `rare` adds one benchmark-only modifier, see `Settings` in `puffer_bench/rules.py`.
*2 `plankton-bot` + 2 `deep-bot`, 100 games (official: 50), 2026-12-19.

Only the `rare` preset turns this on; every other preset has no fixed floor. Models are told
what it means in plain words ("only uncommon answers count: ones few players would think of").
A common answer is rejected as "too common" and costs the attempt.

### Rare mode: what to measure

The interesting number is the **"too common" rejection rate**: does a model know which
answers are rare? Bots read the bank, so they never give a too-common answer; their games
only check that the mode works. Bot check (2 `plankton-bot` + 2 `deep-bot`, default speed,
100 games each, official bank, 2026-12-19):

| | `bench` | `rare` |
| --- | --- | --- |
| Median game | 71 turns | 40 turns |
| plankton-bot win rate | 34% | 20% |
| deep-bot win rate | 16% | 30% |

## Running a trial (T1, T2)

```
OPENROUTER_API_KEY=... bash configs/t1.sh     # 8 models, bench, 10 games
OPENROUTER_API_KEY=... bash configs/t2.sh     # same table and seeds, rare preset
python tools/audit_rejects.py runs/t1/events.jsonl
```

| Setting | Value | Why |
| --- | --- | --- |
| players | 8 models, `reasoning=low&max_tokens=2000&explain=on` | same options for all |
| providers | pinned, no fallbacks (Anthropic, OpenAI, Google AI Studio, xAI, Moonshot AI, DeepInfra) | same serving all run |
| `--seed 1` | T1 and T2 share it | same seat and category order |
| `--max-turns 600` | cost cap per game | then places go by hearts, then meter |
| `--budget-usd 40` | start no new game past this | stops a runaway run |
| `--max-game-usd 4` | abort one game past this, between turns; finish it with `python -m puffer_bench.resume` | stops one runaway game (a 600-turn game cost $9.12) |
| `--workers 5` | 5 games at once | about 5× faster |

- Each game is saved to `events.jsonl` the moment it ends. If a run stops, add `--resume`:
  saved games are kept, aborted or cut-off games are played again.
- The runner will not overwrite an existing `events.jsonl` without `--resume`.
- API errors are retried 6 times (1 to 32 s apart). A game that still fails is "aborted"
  and left out of the results.
- To finish an aborted game from where it stopped (not from turn 1), use `puffer_bench.resume`:

  | Step | What happens |
  | --- | --- |
  | replay | same seed; each player gives back its logged answers, time and usage |
  | check | the replay must rebuild the logged events exactly, or it stops (free) |
  | live | from the abort point on, the real models answer |
  | save | `game_end` gets `resumed: {from, turn, t_ms, first_error}` |

  ```bash
  python -m puffer_bench.resume runs/rep/s2-r3 --verify          # free check only
  python -m puffer_bench.resume runs/rep/s2-r3 --out runs/rep/s2-r3-resumed
  ```

  This is fair because players see only the current game state (no chat history):
  a fresh call at the abort point gets the same message the first run would have sent.
- `audit_rejects.py` lists answers the bank did not know. Some are real (open lists are
  partial): check them and report a false-reject rate per model.

## Computer-use track (`cua:` players)

Agents play through a real browser page (our own plain page, served
locally; it does not connect to krillion.io). Same game engine, same
scores: only the input changes from text to pixels and actions.

```
pip install -e ".[cua]"        # Playwright; then `playwright install chromium` if you have no Chromium
python -m puffer_bench.runner --preset bench --games 20 --workers 4 \
  --players cua:<vision-model> openrouter:<same-model> bot:deep bot:plankton \
  --traj runs/traj --out runs/cua1
```

| Spec | Player |
| --- | --- |
| `cua:<model>[@prov1,prov2]` | vision model sees a screenshot, replies with JSON actions (OpenRouter) |
| `cua-bot:<plankton\|deep>` | a text bot that types through the browser (pipeline test + baseline) |
| `--base-url http://host:8000/v1` | send `cua:` / `openrouter:` calls to your own vLLM / SGLang server instead |

How one attempt works:

```
render state on the seat's page ─► screenshot ─► model ─► {"actions":[click|type|key|wait]}
        ▲                                                         │
        └──── no answer sent yet (max 6 steps) ◄── apply in Chromium
```

- **Paused clock.** The game waits while the agent works. Time is charged as
  virtual time, so a slow API does not change the score.
- **Time cost** per attempt = per model call (1500 ms + 20 ms × output tokens)
  + per action (click 150 ms, key 60 ms, typing 70 ms per character).
  Change them in `cua/agent.py` (`ActionCosts`) and `cua/policies.py`.
- **Pixels only for models.** The DOM is read only for logs and for `cua-bot`.
- **One Chromium per worker process**, one isolated context per seat.
  `--workers N` gives the same results as 1 worker (same seeds).
- **Trajectories** (`--traj DIR`): one PNG per step + `steps.jsonl` with
  actions, model text, tokens and ground truth (category, page status).
- Chromium not found? Set `PUFFER_CHROMIUM=/path/to/chrome`.

Measured (`bench` + a rising rarity floor + 3 strikes, a preset since removed; 40 games, same bot with and without the browser):

| Player | Text win % | Browser win % |
| --- | --- | --- |
| deep-bot (long rare answers) | 52.5 | 2.5 |
| plankton-bot (short common answers) | 27.5 | 17.5 |

The browser costs time (click + typing), and long rare answers cost most.
Compare `cua:` models against each other, or against the same model's
`openrouter:` text seat to see its "computer-use tax".

### Player options

Add options after `?`, for `openrouter:` and `cua:` players:
`cua:anthropic/claude-haiku-5.5?reasoning=off&max_tokens=800&label=haiku-browser`

| Option | Values |
| --- | --- |
| `reasoning` | `off`, `on`, `minimal`, `low`, `medium`, `high` |
| `max_tokens` | output cap (defaults: text 256, cua 800) |
| `temperature`, `label` | sampling temperature; name in the table |
| `explain` | `on`: the model adds a reason (≤ 40 words) on a second line, after the answer. Logged as `usage.explain`, shown in the viewer. Its tokens are not charged on the game clock. Text players only |
| `base_ms`, `ms_per_token` | this player's virtual time cost (text players; overrides `--speeds`) |

Set `reasoning` on purpose. Some models think only sometimes; with a small
cap they run out of tokens before answering. The runner prints a warning
when this happens in more than 2% of attempts (`cut_off_rate` in summary.json).

Every LLM attempt logs `usage.reasoning_tokens` and, when the provider returns it,
`usage.reasoning_text` (up to 8,000 characters; spectators only, no player sees it). The
viewer shows it under "Thinking" in the step panel. Some providers return a summary, or
nothing.

`reasoning=low` is a ceiling, not a fixed amount: models with adaptive thinking decide
for themselves. Checked 2026-12-18: Claude Haiku 5.5 at `low` used **0 thinking tokens**
in 159 game answers; at `high` it thought (~145 tokens) on a "name a rare fish" prompt.
So compare models by the thinking tokens they actually used, not by the setting.

### First live run (Claude Haiku 5.5, 4 games, reasoning off; `bench` + rising floor + 3 strikes, a preset since removed)

| | Browser seat | Text seat |
| --- | --- | --- |
| valid answers | 95.7% | 76.1% |
| turn time p50 | 3.5 s | 0.5 s |
| cost per game | $0.0024 | $0.0009 |
| steps per attempt | 1 in 50 of 54 | — |

Rejected answers showed gaps in our lists (Lek, Afghani, Hornpipe, …);
those are now added. 4 games is a smoke test, not a result.

## Replay viewer

`runner --out DIR` also writes `DIR/replay.html` (first 50 games). Open it
in any browser: no server, no install. To bake an older run:

```
python -m puffer_bench.viewer runs/x/events.jsonl -o runs/x/replay.html
```

| Control | Keys |
| --- | --- |
| step back / forward | ← → |
| play / pause (0.5× to 8× speed) | space |
| previous / next pop | [ ] |
| start / end | Home / End |
| jump anywhere | drag the timeline, or click a row in "Play by play" |

Stepping forward plays each answer like live play: thinking dots, the
answer typed letter by letter, a ✓ pop or a red shake, "+points" floating
up, the puffer in the middle turning to face the next player, the fuse
ticking down (and the puffer swelling) while a player thinks and types, and a
burst and screen shake on a pop. Jumping or stepping back shows the end state at once. Motion is off
when the system asks for reduced motion.

The viewer also shows what players never see: the hidden fuse (the puffer
swells as it burns), each player's meter, tiers of used answers, and for
model players the time taken, tokens, cost, browser steps and raw model text.
Runs from before this version have no fuse data; the rest still works.
You can also drop any `events.jsonl` on the page.

Players sit evenly on a ring, seat 0 at the top and turns going clockwise, with
the prompt on a card above and the puffer floating in the middle. Each player
sits on a rock as a pixel critter in their colour (fish, krill, crab, jelly). A player whose name contains a critter name gets that critter;
the rest take turns through the list. To add or redraw one, edit `CRITTERS`
in `puffer_bench/viewer/replay.html`: each is a 16-wide character map where
`o` is the outline, `b` the player colour, `d`/`l` darker/lighter shades,
`w`/`k` the eye and `m` the mouth.

The stage scales down to fit the screen height, so the stage and the controls
fit on one screen on a laptop.

### Public replay site

https://leonliu368.github.io/agent-puffer-party/

A GitHub Action (`.github/workflows/pages.yml`) builds it on every push to
`main` that touches `site/` or the code.

| Page | Built by | Shows |
| --- | --- | --- |
| `index.html` | `site/home.py` + `site/home.html` | leaderboard (win rate with 95% CI, avg place, valid %, tier mix), game cards, method |
| `replays.html` | `python -m puffer_bench.viewer` | every run's games, step by step |

All home-page numbers come from the leaderboard run (`MAIN` in `site/build.sh`). Old
links `index.html#game-N` forward to `replays.html#game-N`.

To show a new run:

1. copy its `events.jsonl` to `site/data/<name>.jsonl`
2. add a `"Run title=site/data/<name>.jsonl"` line to `site/build.sh`
   (set `MAIN` to it to put it on the leaderboard)
3. push

Build it locally with `./site/build.sh` and open `_site/index.html`.
