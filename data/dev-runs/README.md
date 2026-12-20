# Dev runs

Test games from building the benchmark. They are not part of the published results
and are not on the site. Open any of them with the replay viewer:

    python -m puffer_bench.viewer "Pilot=data/dev-runs/pilot-8-models.jsonl" -o /tmp/replay.html

| File | What it is |
| --- | --- |
| `pilot-8-models.jsonl` | first test game with the 8 models (older prompt) |
| `haiku-vs-bots.jsonl` | Claude Haiku 5.5 against scripted bots |
| `bots-text-vs-browser.jsonl` | the same bots through the text API and through the browser |
