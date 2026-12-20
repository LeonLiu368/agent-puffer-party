#!/usr/bin/env bash
# Time-pressure sweep: same 8 models, seeds 1-3, at each clock speed.
# The main run (20 ms per token) has 3 games per seed, so it is the middle point.
#   MS=50 bash configs/speed.sh            -> heavy pressure: thinking costs 2.5x more time
#   MS=5  bash configs/speed.sh            -> light pressure: thinking is almost free
#   MS="5 50" REPS="2 3" LIMIT_USD=25 bash configs/speed.sh
#                                          -> games 2 and 3 per seed at both speeds, $25 at most
# Same seed = same seats and category order as the main run.
#
# Folders: game 1 of a seed is runs/speed/ms$MS-s$SEED (as first played),
# game N > 1 is runs/speed/ms$MS-s$SEED-rN. A folder that already holds a
# finished game is skipped, so the script can be run again after a stop.
#
# Money limits:
#   MAX_GAME   abort one game once it costs this much (default $4). Finish it
#              later with: python -m puffer_bench.resume <folder> --out <new folder>
#   LIMIT_USD  most this script may spend: a game starts only if the spend so
#              far (read from the OpenRouter key before each game) plus MAX_GAME
#              fits under it (default: none)
set -euo pipefail
MS=${MS:?set MS, e.g. MS=50 or MS="5 50"}
REPS=${REPS:-1}
MAX_GAME=${MAX_GAME:-4}
LIMIT_USD=${LIMIT_USD:-}

key_usage() {   # dollars spent on this OpenRouter key so far
  curl -sf https://openrouter.ai/api/v1/key -H "Authorization: Bearer ${OPENROUTER_API_KEY:?}" |
    python -c "import json,sys; print(json.load(sys.stdin)['data']['usage'])"
}
START_USAGE=$(key_usage)
echo "key usage at start: \$$START_USAGE"

players() {
  local opts="reasoning=low&max_tokens=2000&explain=on&ms_per_token=$1"
  PLAYERS=(
    "openrouter:anthropic/claude-fable-5.2@anthropic?$opts&label=claude-fable-5.2"
    "openrouter:openai/gpt-6.3-astra@openai?$opts&label=gpt-6.3-astra"
    "openrouter:google/gemini-4-carbon@google-ai-studio?$opts&label=gemini-4-carbon"
    "openrouter:anthropic/claude-opus-5.5@anthropic?$opts&label=claude-opus-5.5"
    "openrouter:openai/gpt-6.2-sol@openai?$opts&label=gpt-6.2-sol"
    "openrouter:qwen/qwen4-max@alibaba?$opts&label=qwen4-max"
    "openrouter:moonshotai/kimi-k3.1-pro@moonshotai?$opts&label=kimi-k3.1-pro"
    "openrouter:deepseek/deepseek-v4.1-flash@deepinfra?$opts&label=deepseek-v4.1-flash"
  )
}

# rep -> seed -> speed: if the money limit stops the run, every speed has
# the same number of games
for REP in $REPS; do
  for SEED in 1 2 3; do
    for M in $MS; do
      OUT="runs/speed/ms$M-s$SEED"
      if [ "$REP" != 1 ]; then OUT="$OUT-r$REP"; fi
      if [ -s "$OUT/events.jsonl" ] && grep -q '"status": "done"' "$OUT/events.jsonl"; then
        echo "skip $OUT: finished game already there"; continue
      fi
      if [ -n "$LIMIT_USD" ]; then
        SPENT=$(python -c "print(round($(key_usage) - $START_USAGE, 2))")
        # start a game only if it fits even at its own cap, so LIMIT_USD is never passed
        if python -c "import sys; sys.exit(0 if $SPENT + $MAX_GAME > $LIMIT_USD else 1)"; then
          echo "money limit: \$$SPENT spent + \$$MAX_GAME game cap > \$$LIMIT_USD, starting no new game"; exit 0
        fi
        echo "spent so far: \$$SPENT of \$$LIMIT_USD"
      fi
      players "$M"
      echo "== ms$M seed $SEED game $REP -> $OUT"
      python -m puffer_bench.runner --players "${PLAYERS[@]}" \
        --preset bench --games 1 --seed "$SEED" --max-turns 600 \
        --workers 5 --budget-usd "${BUDGET:-6}" --max-game-usd "$MAX_GAME" \
        --out "$OUT" "$@" || echo "!! $OUT exited with an error, going on"
    done
  done
done
echo "key usage at end: \$$(key_usage) (started at \$$START_USAGE)"
