#!/usr/bin/env bash
# Build the public site into _site/:
#   index.html    home page: leaderboard, games, method (from the main run)
#   replays.html  replay viewer for every run below
# To show a new run: copy its events.jsonl into site/data/ and add a line below.
set -euo pipefail
cd "$(dirname "$0")/.."
MAIN=site/data/v9-9-games.jsonl          # the leaderboard run (its games are #game-1 ... in the replays)
LIGHT=site/data/pressure-5ms-3-games.jsonl    # time-pressure games (same seeds, other clock speeds)
HEAVY=site/data/pressure-50ms-3-games.jsonl
python site/home.py "$MAIN" -o _site/index.html --replays replays.html --pressure "5=$LIGHT" "50=$HEAVY"
python -m puffer_bench.viewer \
  "8 frontier models, 9 games: seeds 1-3, 3 games each (prompt v9)=$MAIN" \
  "Time pressure: heavy, 50 ms per token, seeds 1-3 (prompt v9+pressure)=$HEAVY" \
  "Time pressure: light, 5 ms per token, seeds 1-3 (prompt v9+pressure)=$LIGHT" \
  "Pilot 1: 8 frontier models, 1 game (prompt v5)=site/data/pilot-8-models.jsonl" \
  "Claude Haiku 5.5 vs bots=site/data/haiku-vs-bots.jsonl" \
  "Bots: text vs browser=site/data/bots-text-vs-browser.jsonl" \
  --games 0 \
  --title "Agent Puffer Party: game replays" \
  --home index.html \
  --about "Replays from agent-puffer-party, an independent benchmark of AI agents on a fast category word game. Not affiliated with Krillion." \
  --link "https://github.com/LeonLiu368/agent-puffer-party" \
  -o _site/replays.html
