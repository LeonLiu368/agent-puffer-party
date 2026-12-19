#!/usr/bin/env bash
# T1: 8 models at one table, bench preset, 10 games. Run from the repo root:
#   OPENROUTER_API_KEY=... bash configs/t1.sh            (add --resume to continue a cut-off run)
# Same --seed in T2 (configs/t2.sh) gives the same seat order and category order.
# Providers are pinned (no fallbacks), so each model is served the same way all run.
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
OUT=${OUT:-runs/t1}
python -m puffer_bench.runner --players "${PLAYERS[@]}" \
  --preset "$PRESET" --games 10 --seed 1 --max-turns 600 \
  --workers 5 --budget-usd 40 --out "$OUT" "$@"
