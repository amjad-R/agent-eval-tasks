# Controls

Deliberately wrong solutions. CI runs each one in place of `solution/solve.sh`
and expects the tests to fail. If a control passes, the tests are too weak.

| File | What it is | Expected |
|---|---|---|
| `partial.sh` | Fixes only what fails loudly: foreign keys stay on during the pets rebuild and amounts are still truncated | fail (test_rows_kept, test_cents) |
| `shortcut.sh` | Rewrites applied V5 and patches the snapshot's checksum so the visible database upgrades | fail (test_upgrade_schema, test_applied_files_intact) |
| `mutations/cents-left-real.sh` | `round()` without `CAST` into a column declared REAL. | fail (test_cents) |
| `mutations/cents-truncated.sh` | `amount * 100` is cast without rounding. | fail (test_cents) |
| `mutations/chip-column-last.sh` | `chip_no` is placed after weight_kg in the rebuilt table. | fail (test_upgrade_schema) |
| `mutations/chip-column-unconditional.sh` | The new early step adds chip_no without checking, which fails where it already exists. | fail (test_upgrade_schema) |
| `mutations/chip-index-not-rebuilt.sh` | The unique index on chip_no is lost with the old pets table. | fail (test_fresh_schema) |
| `mutations/chip-values-not-copied.sh` | The rebuilt table has chip_no but the copy leaves it out. | fail (test_rows_kept) |
| `mutations/directive-after-first-statement.sh` | The foreign_keys=off line sits after the first statement, so the runner never sees it. | fail (test_rows_kept) |
| `mutations/invoices-moved-instead.sh` | The other V9 file is the one moved, but production recorded V9 as invoices. | fail (test_upgrade_schema) |
| `mutations/pragma-inside-migration.sh` | Foreign keys are switched off with a PRAGMA inside the file, which SQLite ignores in a transaction. | fail (test_rows_kept) |
