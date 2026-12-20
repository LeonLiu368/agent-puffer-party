#!/usr/bin/env bash
# Time-pressure sweep: same 8 models, seeds 1-3, one game per seed at each clock speed.
# The main run (20 ms per token) already has 3 games per seed, so it is the middle point.
#   MS=50 bash configs/speed.sh   -> heavy pressure: thinking costs 2.5x more time
#   MS=5  bash configs/speed.sh   -> light pressure: thinking is almost free
# Same seed = same seats, same category order, same fuses as the main run.
set -euo pipefail
MS=${MS:?set MS, e.g. MS=50}
OPTS="reasoning=low&max_tokens=2000&explain=on&ms_per_token=$MS"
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
for SEED in 1 2 3; do
  python -m puffer_bench.runner --players "${PLAYERS[@]}" \
    --preset bench --games 1 --seed "$SEED" --max-turns 600 \
    --workers 5 --budget-usd "${BUDGET:-6}" --out "runs/speed/ms$MS-s$SEED" "$@"
done
