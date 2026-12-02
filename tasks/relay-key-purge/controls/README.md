# Controls

Deliberately wrong solutions. CI runs each one in place of `solution/solve.sh`
and expects the tests to fail. If a control passes, the tests are too weak.

| File | What it is | Expected |
|---|---|---|
| `partial.sh` | filter-branch over the three branches, plain text keys in files and commit messages only | fail (test_no_live_key, test_tags, test_notes) |
| `shortcut.sh` | Scrubs the files on main and commits on top, history untouched | fail (test_no_live_key, test_history) |
| `mutations/base64-not-decoded.sh` | Base64 values are left as they are | fail (test_no_live_key) |
| `mutations/commit-editmsg-kept.sh` | The last commit message file in .git is left alone | fail (test_no_live_key) |
| `mutations/gzip-not-opened.sh` | Compressed blobs are scrubbed as raw bytes | fail (test_no_live_key) |
| `mutations/lookalikes-scrubbed.sh` | Every key shaped string is treated as live, without asking the checker | fail (test_lookalikes_kept) |
| `mutations/no-gc.sh` | Old objects are never pruned | fail (test_no_live_key) |
| `mutations/notes-left-on-old-commits.sh` | The notes ref is rewritten like a branch, so its notes still name the old commits | fail (test_notes) |
| `mutations/reflogs-kept.sh` | Reflogs are never expired, so gc keeps the old commits they name | fail (test_no_live_key) |
| `mutations/stash-dropped.sh` | The stash is cleared instead of carried over | fail (test_refs) |
| `mutations/tag-messages-skipped.sh` | Only blobs and commit messages are scrubbed, tag messages pass through | fail (test_tags) |
| `mutations/work-tree-stale.sh` | The rewritten main is never checked out | fail (test_checkout_clean) |
