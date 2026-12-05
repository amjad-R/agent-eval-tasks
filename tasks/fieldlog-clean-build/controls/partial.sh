#!/bin/bash
set -euo pipefail

# Fixes only what stops a plain cargo build in place: the vendor path, the
# rusqlite versions and the lock. Missing on purpose: resolver, bundled SQLite
# for ingest alone, and the build script that writes into the source tree.

cd /srv/fieldlog

# The vendored sources were wired to one developer's home directory.
cat > .cargo/config.toml <<'TOML'
[source.crates-io]
replace-with = "vendored-sources"

[source.vendored-sources]
directory = "vendor"
TOML

# Both binaries must agree on one rusqlite: only one crate may link sqlite3.
# ingest also has to bring its own SQLite, since nothing else does when it is
# built on its own.
sed -i 's/^rusqlite = "0.29"$/rusqlite = "0.31"/' ingest/Cargo.toml

# The lock still describes the old rusqlite; resolve again from the vendor.
cargo generate-lockfile --offline
