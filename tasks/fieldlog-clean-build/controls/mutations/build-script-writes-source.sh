#!/bin/bash
set -euo pipefail

# Defect: the build script still rewrites report/src/queries.rs, which fails on a read-only checkout.
# Caught by: test_workspace_builds

cd /srv/fieldlog

# The vendored sources were wired to one developer's home directory.
cat > .cargo/config.toml <<'TOML'
[source.crates-io]
replace-with = "vendored-sources"

[source.vendored-sources]
directory = "vendor"
TOML

# A virtual workspace falls back to resolver 1, which turns on features of
# dev-dependencies in normal builds. report's tests enable serde_json's
# preserve_order, and that flips the key order of every report.
sed -i 's/^members = \["common", "ingest", "report"\]$/&\nresolver = "2"/' Cargo.toml
grep -q '^resolver = "2"$' Cargo.toml

# Both binaries must agree on one rusqlite: only one crate may link sqlite3.
# ingest also has to bring its own SQLite, since nothing else does when it is
# built on its own.
sed -i 's/^rusqlite = "0.29"$/rusqlite = { version = "0.31", features = ["bundled"] }/' ingest/Cargo.toml
grep -q 'version = "0.31", features = \["bundled"\]' ingest/Cargo.toml

# The lock still describes the old rusqlite; resolve again from the vendor.
cargo generate-lockfile --offline
