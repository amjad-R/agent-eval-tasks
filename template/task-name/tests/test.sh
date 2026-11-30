#!/bin/bash

# Write a failing reward first. If anything below crashes, the trial still
# ends with a reward file, and the crash is visible in the verifier log
# instead of being counted as a missing result.
mkdir -p /logs/verifier
echo 0 > /logs/verifier/reward.txt

# One CTRF entry per test, so results can be read test by test.
if pytest --ctrf /logs/verifier/ctrf.json /tests/test_outputs.py -rA; then
  echo 1 > /logs/verifier/reward.txt
fi
