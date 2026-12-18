"""Rate how obvious each answer is, with an LLM (Krillion's FAQ: some prompts
are scored with "LLM assistance and a manual pass", not word counts alone).

For each answer the rater estimates how many of 100 typical adults would think
of it when asked the prompt. It also flags answers a fair judge would reject
(not a member, or a generic class like "contact sport"). Results are cached in
data/ratings.json; build_tiers.py turns them into tiers.

Use a rater model that is NOT one of the benchmarked players.

    python tools/build_tiers.py                 # merge answers first
    OPENROUTER_API_KEY=... python tools/rate_familiarity.py
    python tools/build_tiers.py                 # tiers from ratings
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from puffer_bench.agents.openrouter import URL, auth_headers, post_chat  # noqa: E402

RATINGS = ROOT / "data" / "ratings.json"
BATCH = 100

PROMPT = """A word game asks: "{prompt}".
Picture 100 typical English-speaking adults, each given one minute to list answers.

For every answer below, give:
- "n": how many of the 100 would list it (0-100). Very obvious answers are high,
  answers only experts know are 0 or 1.
- "ok": false only if a fair judge would reject it for this prompt: not actually
  one of these, or a generic group word rather than a specific one
  (like "contact sport" for a sport). Otherwise true.

Answers:
{answers}

Reply with JSON only: {{"<answer>": {{"n": <int>, "ok": <bool>}}, ...}} with every answer, spelled as given."""


def rate_batch(model: str, prompt: str, answers: list[str]) -> tuple[dict, dict]:
    body = {"model": model, "temperature": 0, "max_tokens": 6000,
            "messages": [{"role": "user", "content": PROMPT.format(
                prompt=prompt, answers="\n".join(f"- {a}" for a in answers))}]}
    data, _ = post_chat(body, auth_headers(None), url=URL, label=model)
    text = data["choices"][0]["message"]["content"] or ""
    m = re.search(r"\{.*\}", text, re.S)
    got = json.loads(m.group(0)) if m else {}
    out = {}
    for a in answers:
        r = got.get(a)
        if isinstance(r, dict) and isinstance(r.get("n"), (int, float)):
            out[a] = {"n": max(0, min(100, int(r["n"]))), "ok": bool(r.get("ok", True))}
    return out, data.get("usage", {})


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="anthropic/claude-haiku-5.5")
    ap.add_argument("--bank", default=str(ROOT / "data" / "categories.json"))
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("ids", nargs="*")
    args = ap.parse_args()

    cache = json.loads(RATINGS.read_text()) if RATINGS.exists() else {}
    cats = [c for c in json.loads(Path(args.bank).read_text()) if not args.ids or c["id"] in args.ids]
    jobs = []
    for c in cats:
        done = cache.setdefault(c["id"], {"model": args.model, "answers": {}})["answers"]
        todo = [a["answer"] for a in c["answers"] if a["answer"] not in done]
        jobs += [(c["id"], c["prompt"], todo[i:i + BATCH]) for i in range(0, len(todo), BATCH)]
    print(f"{len(jobs)} calls", file=sys.stderr)

    cost = 0.0
    def run(job):
        cid, prompt, answers = job
        try:
            return cid, *rate_batch(args.model, prompt, answers)
        except Exception as e:  # noqa: BLE001
            print(f"{cid}: {e}", file=sys.stderr)
            return cid, {}, {}

    with ThreadPoolExecutor(args.workers) as ex:
        for k, (cid, got, usage) in enumerate(ex.map(run, jobs), 1):
            cache[cid]["answers"].update(got)
            cost += float(usage.get("cost") or 0)
            RATINGS.write_text(json.dumps(cache, indent=1, ensure_ascii=False, sort_keys=True) + "\n")
            print(f"  {k}/{len(jobs)} {cid}: {len(got)} rated  (${cost:.3f} so far)", file=sys.stderr)
    missing = sum(1 for c in cats for a in c["answers"] if a["answer"] not in cache[c["id"]]["answers"])
    print(f"done, ${cost:.3f}, unrated {missing} (run again to fill)", file=sys.stderr)


if __name__ == "__main__":
    main()
