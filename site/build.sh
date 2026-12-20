#!/usr/bin/env bash
# Build the public site into _site/:
#   index.html    home page: leaderboard, games, method (from the main run)
#   replays.html  replay viewer for every run below
# To show a new run: copy its events.jsonl into site/data/ and add a line below.
# Test games from building the benchmark are in data/dev-runs/, not on the site.
set -euo pipefail
cd "$(dirname "$0")/.."
MAIN=site/data/v9-9-games.jsonl          # the leaderboard run (its games are #game-1 ... in the replays)
LIGHT=site/data/pressure-5ms-9-games.jsonl    # time-pressure games (same seeds, other clock speeds)
HEAVY=site/data/pressure-50ms-9-games.jsonl
mkdir -p _site && cp site/og.png _site/og.png    # link-preview image: a screenshot of the home page
python site/home.py "$MAIN" -o _site/index.html --replays replays.html --pressure "5=$LIGHT" "50=$HEAVY"
python -m puffer_bench.viewer \
  "Main run · 8 models, 9 games=$MAIN" \
  "Time pressure · heavy (50 ms per token)=$HEAVY" \
  "Time pressure · light (5 ms per token)=$LIGHT" \
  --games 0 \
  --title "Agent Puffer Party: game replays" \
  --home index.html \
  --about "Every game of Agent Puffer Party, an independent benchmark of AI models on a fast category word game: step through each answer, its rarity and the model's reason. Not affiliated with Krillion." \
  --link "https://github.com/LeonLiu368/agent-puffer-party" \
  -o _site/replays.html
