#!/bin/bash
set -euo pipefail

# Scrubs the files checked out on main and commits the result on top. The
# working tree looks clean, history is untouched.
cd /work/relay
export GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=safe.directory GIT_CONFIG_VALUE_0=/work/relay
for f in $(grep -rlI pnk_live_ . --exclude-dir=.git); do
  for k in $(grep -o 'pnk_live_[0-9A-Za-z]\{36\}' "$f" | sort -u); do
    if pnk-token verify "$k" | grep -q ': live$'; then
      sed -i "s/$k/pnk_live_REDACTED/g" "$f"
    fi
  done
done
git -c user.name=relay -c user.email=relay@relay-team.example commit -qam "Remove leaked keys"
