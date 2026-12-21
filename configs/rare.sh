#!/usr/bin/env bash
# Rare mode: the main run's table and seeds, but only rare answers or rarer count.
# Not part of the published results.
PRESET=rare OUT=${OUT:-runs/rare} exec bash "$(dirname "$0")/main.sh" "$@"
