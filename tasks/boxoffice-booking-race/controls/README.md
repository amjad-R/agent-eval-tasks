# Controls

Deliberately wrong solutions. CI runs each one in place of `solution/solve.sh`
and expects the tests to fail. If a control passes, the tests are too weak.

| File | What it is | Expected |
|---|---|---|
| `partial.sh` | Removes the data races only, leaves stale quotes, capacity at commit, context and keys in flight as they were | fail (test_price_after_booking_during_quote, test_same_key_in_flight) |
| `shortcut.sh` | One lock around all of Book, pricer call included | fail (test_no_waiting_on_quotes) |
| `mutations/available-unlocked.sh` | Available reads the counters without the lock | fail (test_stress_invariants) |
| `mutations/bookings-shares-state.sh` | Bookings hands out the service's own slice | fail (test_bookings_snapshot) |
| `mutations/bookings-signature-changed.sh` | Bookings drops its error result, an exported signature changes | fail (test_api_unchanged) |
| `mutations/capacity-not-rechecked.sh` | A stale quote is retried, but the retry skips the capacity check | fail (test_sold_out_during_quote) |
| `mutations/context-checked-before-quote-only.sh` | The context is looked at before the quote but not after it | fail (test_context_done) |
| `mutations/duplicate-key-rejected-while-in-flight.sh` | A repeat of a key still in progress gets ErrKeyReused instead of waiting | fail (test_same_key_in_flight) |
| `mutations/failed-key-kept.sh` | A key stays taken after its attempt failed, and later repeats are refused | fail (test_pricer_error) |
| `mutations/lock-held-during-quote.sh` | The service lock stays held while the pricer runs | fail (test_no_waiting_on_quotes) |
| `mutations/repeat-after-cancel-books-again.sh` | Cancelling a booking also frees its key, so a repeat books again | fail (test_repeat_key) |
| `mutations/stale-quote-kept.sh` | A quote is kept after the seat count moved; only capacity is checked again | fail (test_price_after_booking_during_quote) |
| `mutations/waiter-gives-up-when-first-fails.sh` | A waiting duplicate returns an error when the first attempt fails instead of trying itself | fail (test_same_key_after_failure) |
