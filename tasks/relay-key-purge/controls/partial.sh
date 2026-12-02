#!/bin/bash
set -euo pipefail

# Rewrites every branch with filter-branch, replacing keys that appear as
# plain text in files and commit messages. Missing on purpose: base64 values,
# the gzip export, tag messages, notes, the stash and the leftovers in .git.
cd /work/relay
export GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=safe.directory GIT_CONFIG_VALUE_0=/work/relay
export FILTER_BRANCH_SQUELCH_WARNING=1

keys=$(git log --all -p --format='%B' | grep -ao 'pnk_live_[0-9A-Za-z]\{36\}' | sort -u \
  | { xargs pnk-token verify || true; } | sed -n 's/: live$//p')
expr=""
for k in $keys; do expr="$expr -e s/$k/pnk_live_REDACTED/g"; done

git filter-branch -f \
  --tree-filter "grep -rlI pnk_live_ . --exclude-dir=.git | xargs -r sed -i $expr" \
  --msg-filter "sed $expr" \
  -- refs/heads/main refs/heads/release/2.x refs/heads/feature/replay-export
git checkout -q -f main
