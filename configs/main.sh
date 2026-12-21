#!/usr/bin/env bash
# Main run: 8 models at one table, bench preset, 20 ms per token. Run from the repo root.
# The published run is 3 games on each of seeds 1-3, one folder per game:
#   for s in 1 2 3; do for r in 1 2 3; do
#     OUT=runs/main/s$s-r$r bash configs/main.sh --games 1 --seed $s --budget-usd 3
#   done; done
# Same seed = same seats, hidden timers and category order. Providers are pinned
# (no fallbacks), so each model is served the same way in every game.
# Add --resume to continue a cut-off run.
set -euo pipefail
OPTS="reasoning=low&max_tokens=2000&explain=on"
PLAYERS=(
  "openrouter:anthropic/claude-fable-5.2@anthropic?$OPTS&label=claude-fable-5.2"
  "openrouter:openai/gpt-6.3-astra@openai?$OPTS&label=gpt-6.3-astra"
  "openrouter:google/gemini-4-carbon@google-ai-studio?$OPTS&label=gemini-4-carbon"
  "openrouter:anthropic/claude-opus-5.5@anthropic?$OPTS&label=claude-opus-5.5"
  "openrouter:openai/gpt-6.2-sol@openai?$OPTS&label=gpt-6.2-sol"
  "openrouter:qwen/qwen4-max@alibaba?$OPTS&label=qwen4-max"
  "openrouter:moonshotai/kimi-k3.1-pro@moonshotai?$OPTS&label=kimi-k3.1-pro"
  "openrouter:deepseek/deepseek-v4.1-flash@deepinfra?$OPTS&label=deepseek-v4.1-flash"
)
PRESET=${PRESET:-bench}
OUT=${OUT:-runs/main}
python -m puffer_bench.runner --players "${PLAYERS[@]}" \
  --preset "$PRESET" --games 10 --seed 1 --max-turns 600 \
  --workers 5 --budget-usd 40 --out "$OUT" "$@"
