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

## Layout

| Path | What it does |
| --- | --- |
| `data/categories.txt` | 30 categories, hand-written seed answers: `Answer\|alias\|alias`, plus hand-set tiers |
| `tools/wordnet_answers.py` | grows open categories from WordNet → `data/extra/<category>.json` |
| `tools/krillion_import.py` | Krillion's official daily-dive answers + tiers for 22 matching prompts → `data/krillion/<category>.json` |
| `tools/rate_familiarity.py` | an LLM rates how many of 100 adults would name each answer → `data/ratings.json` |
| `tools/build_tiers.py` | merges seed + Krillion + WordNet answers, sets the 6 tiers → `data/categories.json` |
| `puffer_bench/validator.py` | normalize, alias lookup, 1–2 letter typo match (same first letter) |
| `puffer_bench/simulator.py` | the game loop; every game is replayable from its seed |
| `puffer_bench/agents/bots.py` | `plankton-bot` (common, fast) and `deep-bot` (rare, slower) |
| `puffer_bench/agents/openrouter.py` | OpenRouter adapter: provider pinning, token-based virtual time, cost, retries |
| `puffer_bench/runner.py` | runs matches (`--workers N` in parallel), writes `events.jsonl` + `summary.json`, prints metrics |
| `puffer_bench/cua/` | local computer-use track: game page, browser seats, vision + bot policies |
| `puffer_bench/speedfit.py` | measure each model's real speed from logged games, for `--speeds` |
| `puffer_bench/viewer/` | replay viewer: one HTML page per run, step through every answer |

## Virtual time

Each LLM call costs `base_ms + ms_per_token × completion tokens` (defaults 400 ms + 20 ms/token).
Reasoning tokens count. Retries after API errors are not charged. `--timing wall` uses real time.

The defaults are a rough guess, the same for every model. To charge each model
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
Pin the provider (`@provider`), since speed depends on it. Options in the spec
(`?base_ms=…&ms_per_token=…`) override the table.

First measurement (Dec 2026, 68 calls): Claude Haiku 5.5 ≈ 341 ms + 7.8 ms/token
(~128 tokens/s), so the default overcharges it per token about 2.5×.

Related work: [Real-Time Reasoning Gym](https://arxiv.org/abs/2511.04898) also
turns output tokens into time, and reports results at several time pressures.

## Answer bank

| | Count |
| --- | --- |
| Categories | 30 (5 closed lists, 25 open) |
| Answers | 19,333 (2,110 hand-written, rest from Krillion's sheets and WordNet) |
| Answers with Krillion's own tier | 14,395, in 22 categories |

How it is built:

1. **Seed**: `data/categories.txt`, written by hand. Seed answers are always kept.
2. **Krillion**: `tools/krillion_import.py` takes Krillion's official answer sheet for the 22
   prompts that match ours (newest sheet per prompt, up to 2026-11-30). Its answers are
   added, even to closed lists (Edward III as a Shakespeare play), and **its tier wins**.
3. **Grow**: `tools/wordnet_answers.py` takes every noun under a category's WordNet sense
   (e.g. everything under *mammal*), minus noisy branches (teeth under *bone*). Closed
   categories (countries, US states, elements, Shakespeare, European capitals) are not grown.
4. **Rate**: `tools/rate_familiarity.py` asks a rater model, *not one of the benchmarked
   players* (default `anthropic/claude-haiku-5.5`): "of 100 adults with one minute, how many
   would name this?" It also flags grown answers a fair judge would reject (generic words like
   "contact sport"); those are dropped unless Krillion accepts them. Full bank: ~$0.15.
5. **Tier** (`build_tiers.py`). Order: hand-set tiers → Krillion's tier → rating. Ratings
   use fixed cut points, so list length does not matter. The cut points were fitted to Krillion's own tiers (see "Compared with Krillion"):

| Tier | Rated n of 100 | Example (mammals) |
| --- | --- | --- |
| plankton | 80+ | Dog 95, Lion 80 |
| schooler | 20–79 | Giraffe 65, Gibbon 30, Otter 20 |
| rare | 3–19 | Sloth 15, Pika 5 |
| deep cut | 0–2 | Kinkajou 2, Okapi 1 |
| too clever / krillion | set by hand, or Krillion's | Platypus / Solenodon |

Without `data/ratings.json`, tiers fall back to `wordfreq`, which is weak on names made of
common words ("Hand cheese" scores above "Cheddar"). Rebuild:

```bash
git clone https://github.com/Microhx/krillion-answers
python tools/krillion_import.py krillion-answers
npm pack wordnet-db && tar xzf wordnet-db-*.tgz     # WordNet 3.0 files
python tools/wordnet_answers.py package/dict
python tools/build_tiers.py
OPENROUTER_API_KEY=... python tools/rate_familiarity.py   # only rates new answers
python tools/build_tiers.py
```

WordNet 3.0 © 2006 Princeton University, used under the
[WordNet license](https://wordnet.princeton.edu/license-and-commercial-use).

### How accurate is it? (checked 2026-12-18)

| Check | Result |
| --- | --- |
| Model answers from 1,229 test-game turns that count | 83% (old bank) → 92% (WordNet) → **95%** (+ Krillion) |
| Answers rejected by the old bank that now count | 110 of 214 |
| Trap answers wrongly accepted (Dolphin as a fish, Tulip as a tree) | **1 of 108** (Coal → Coral, a typo match). With Krillion's lists: 0 of 96 (Salt as a spice now counts, as in Krillion) |
| Hand check of 89 random grown answers | ~83 fine, 6 borderline (Couscous as pasta), 0 absurd |
| Tier order, same rater run twice | rank correlation 0.89–0.92 |
| Same tier on a re-run | ~65% (all but 1% within one tier) |
| Second rater (Mistral Large 4) | same order (0.87), but rates ~2× higher, so cut points are rater-specific |

### Compared with Krillion (checked 2026-12-18, locally)

A third-party dataset ([Microhx/krillion-answers](https://github.com/Microhx/krillion-answers))
has Krillion's official daily-dive answer sheets with tiers up to 2026-11-30. 22 of its prompts
match our categories ("Name a dog breed", "Name a type of cheese", ...). Those sheets are now
in `data/krillion/`, with the dataset's `DATA-NOTICE.md` (not official; rights stay with
Krillion's publisher; for reference and research). The table below is the check *before*
they were merged: how well our own rating matched Krillion's tiers.

| | Result |
| --- | --- |
| Answers in both lists | 1,693 |
| Same tier as Krillion | 55% (old cut points 40/15/3) → **63%** (80/20/3) |
| Within one tier | 94% → **96%** |
| Lean | old: we rated 546 answers more common than Krillion, 213 rarer. Now 331 vs 303 |
| Held-out check (fit on 11 categories, test on the other 11, 5 splits) | ~55% → ~60% same tier |
| Coverage of Krillion's list | before merge: US states 100%, bones 98%, fruits 13%, car brands 1% of 7,938. Now 100% (Astana and Luxembourg City added to European capitals) |

Krillion's tiers per prompt (median): 4 plankton, 14 schooler, 38 rare, 139 deep cut.

So: accept/reject is good; the order of rarity is stable; the exact tier near a cut point is
noisy. The bank is fixed, so every model is scored by the same tiers.

Matching rules that keep false accepts low (`validator.py`, `build_tiers.py`): a typo match
must keep the first letter, allows 1 edit up to 8 letters (2 above, counted on the shorter
word); grown one-word aliases that are much more common than the answer ("dolphin" for
dolphinfish) are dropped.

## Known limits (phase 1)

- 22 categories use Krillion's daily-dive lists; 8 (countries, elements, mammals, fish,
  trees, ...) do not. Daily-dive prompts are sometimes narrower than ours. The other open
  categories are still partial (very niche terms can be missing), so an agent can give a fair
  answer that is rejected. Every rejected answer is logged.
- Outside Krillion's sheets, rarity is one LLM's estimate (see "Answer bank").
- Under the official rules, a player who always answers in under 8 s only pops when out of
  answers, and the meter refills hearts. Games between fast players may never end.

## Presets (`--preset`)

| Preset | Settings | Median game, fast bots* |
| --- | --- | --- |
| `official` | real defaults | never ends (cap hit in 100% of games) |
| `bench` | meter target 5000 (no heart refill), 1 life | 180 turns |
| `rare` | `bench` + only rare answers or rarer count, from the first turn (our own modifier) | see below |

`bench` changes only limits that appear in the game's own code (`MAX_METER_TARGET` 5000,
lives). `rare` adds one benchmark-only modifier, see `Settings` in `puffer_bench/rules.py`.
*2 strong + 2 weak bots that answer in about 1 s, 200 games each.

Only the `rare` preset turns this on; every other preset has no fixed floor. Models are told
what it means in plain words ("only answers fewer than about 20 in 100 people would name").
A common answer is rejected as "too common" and costs the attempt.

### Rare mode: what to measure

The interesting number is the **"too common" rejection rate**: does a model know which
answers are rare? Bots read the bank, so they never give a too-common answer; their games
only check that the mode works. Bot check (2 `plankton-bot` + 2 `deep-bot`, default speed,
100 games each, 2026-12-18):

| | `bench` | `rare` |
| --- | --- | --- |
| Median game | 93 turns | 51 turns |
| plankton-bot win rate | 40.5% | 33.5% |
| deep-bot win rate | 9.5% | 16.5% |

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
| `--workers 5` | 5 games at once | about 5× faster |

- Each game is saved to `events.jsonl` the moment it ends. If a run stops, add `--resume`:
  saved games are kept, aborted or cut-off games are played again.
- The runner will not overwrite an existing `events.jsonl` without `--resume`.
- API errors are retried 6 times (1 to 32 s apart). A game that still fails is "aborted"
  and left out of the results.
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
| `explain` | `on`: the model adds a reason (≤ 12 words) on a second line, after the answer. Logged as `usage.explain`, shown in the viewer. Its tokens are not charged on the game clock. Text players only |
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
`main` that touches `site/` or the code. To show a new run:

1. copy its `events.jsonl` to `site/data/<name>.jsonl`
2. add a `"Run title=site/data/<name>.jsonl"` line to `site/build.sh`
3. push

Build it locally with `./site/build.sh` and open `_site/index.html`.
