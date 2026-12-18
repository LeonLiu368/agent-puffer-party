#!/usr/bin/env bash
# T2: T1's table and seeds with the rare preset (only rare answers and rarer count).
PRESET=rare OUT=${OUT:-runs/t2} exec bash "$(dirname "$0")/t1.sh" "$@"
