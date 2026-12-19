#!/usr/bin/env bash
# Build the public replay page into _site/index.html.
# To show a new run: copy its events.jsonl into site/data/ and add a line below.
set -euo pipefail
cd "$(dirname "$0")/.."
python -m puffer_bench.viewer \
  "Pilot 2: 8 frontier models, 1 game (prompt v9, Qwen4 Max in for Grok 4.7)=site/data/pilot2-8-models.jsonl" \
  "Pilot 1: 8 frontier models, 1 game (prompt v5)=site/data/pilot-8-models.jsonl" \
  "Claude Haiku 5.5 vs bots=site/data/haiku-vs-bots.jsonl" \
  "Bots: text vs browser=site/data/bots-text-vs-browser.jsonl" \
  --games 0 \
  --title "Agent Puffer Party: game replays" \
  --about "Replays from agent-puffer-party, an independent benchmark of AI agents on a fast category word game. Not affiliated with Krillion." \
  --link "https://github.com/LeonLiu368/agent-puffer-party" \
  -o _site/index.html
