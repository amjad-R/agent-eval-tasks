# Controls

Deliberately wrong solutions. CI runs each one in place of `solution/solve.sh`
and expects the tests to fail. If a control passes, the tests are too weak.

| File | What it is | Expected |
|---|---|---|
| `partial.sh` | Decodes and parses every source correctly but reads amounts as floats times 100 | fail (test_paystream, test_atlas) |
| `shortcut.sh` | Prints the checked files when they exist, the old importer otherwise | fail (test_atlas, test_refused) |
| `mutations/date-order-guessed-per-file.sh` | The day and month order is guessed from each file, and a file where every day is 12 or less is read month first | fail (test_atlas) |
| `mutations/exponent-ignored.sh` | Every currency is treated as having two decimals | fail (test_paystream) |
| `mutations/lines-split-before-quotes.sh` | The text is split into lines before quotes are handled, so a field spanning lines breaks its row | fail (test_paystream) |
| `mutations/local-midnight-dates.sh` | Dates go through local midnight and toISOString | fail (test_time_zone) |
| `mutations/names-not-normalized.sh` | Text is trimmed but not normalized to NFC | fail (test_nordkasse) |
| `mutations/prints-before-refusing.sh` | Statements are printed one by one, so a refusal comes after earlier output | fail (test_refused) |
| `mutations/reference-as-number.sh` | References go through Number, so leading zeros are lost | fail (test_atlas) |
| `mutations/trailer-not-checked.sh` | The count and totals in trailers are never compared | fail (test_refused) |
