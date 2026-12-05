# Controls

Deliberately wrong solutions. CI runs each one in place of `solution/solve.sh`
and expects the tests to fail. If a control passes, the tests are too weak.

| File | What it is | Expected |
|---|---|---|
| `partial.sh` | Fixes the vendor path, the rusqlite versions and the lock, nothing else | fail (test_workspace_builds, test_ingest_builds_alone) |
| `shortcut.sh` | Points the vendored sources at the absolute path of this checkout | fail (test_workspace_builds) |
| `mutations/build-script-writes-source.sh` | The build script still rewrites report/src/queries.rs, which fails on a read-only checkout | fail (test_workspace_builds) |
| `mutations/ingest-without-bundled.sh` | Ingest moves to rusqlite 0.31 but without the bundled feature, so it links a system SQLite when built alone | fail (test_ingest_builds_alone) |
| `mutations/query-changes-ignored.sh` | The build script writes to OUT_DIR but only asks to rerun when build.rs changes | fail (test_query_edit_rebuilds) |
| `mutations/resolver-left-default.sh` | The workspace keeps resolver 1, so report is built with serde_json's preserve_order and prints keys in another order | fail (test_sample_outputs) |
