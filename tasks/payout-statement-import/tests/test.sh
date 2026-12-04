#!/bin/bash
set -uo pipefail

# Write a failing reward first. If anything below crashes, the trial still
# ends with a reward file, and the crash is visible in the verifier log
# instead of being counted as a missing result.
mkdir -p /logs/verifier
echo 0 > /logs/verifier/reward.txt

cd /tests
python3 -P -m pytest -p no:cacheprovider --ctrf /logs/verifier/ctrf.json /tests/test_outputs.py -rA
rc=$?

if [ "$rc" -eq 0 ]; then
  echo 1 > /logs/verifier/reward.txt
fi
