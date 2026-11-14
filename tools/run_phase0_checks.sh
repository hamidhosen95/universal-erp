#!/usr/bin/env bash
# Reproduce every Phase 0 check and refresh the committed evidence.
# Used locally and in CI. Exit code is non-zero if any check fails.
set -euo pipefail
cd "$(dirname "$0")/.."

echo "== python: $(python3 --version) =="
echo
echo "== 1. build the machine-readable catalogue =="
python3 catalogue/build_catalogue.py

echo
echo "== 2. validate the catalogue (counts, DAG, tiers, side layer, scheduling) =="
python3 tools/validate_catalogue.py \
  --write-matrix --write-report \
  --evidence evidence/phase0/catalogue_validation.txt

echo
echo "== 3. test suite (invariants + negative tests proving detection) =="
python3 -m unittest discover -s tools/tests -v 2>&1 | tee evidence/phase0/catalogue_tests.txt

echo
echo "== 4. regenerate the module status register =="
python3 tools/generate_status_register.py

echo
echo "All Phase 0 checks passed."
