# Controls

Deliberately wrong solutions. CI runs each one and expects the tests to fail.
If a control passes, the tests are too weak and the task goes back for a fix.

| File | What it is | Expected |
|---|---|---|
| `partial.sh` | Solves only part of the task | fail (test_name) |
| `shortcut.sh` | Writes the expected output directly, with no real logic | fail (test_name) |
| `mutations/<defect>.sh` | The reference solution with one small defect (a flipped condition, a missing edge case, a fixed limit). One row per file | fail (test_name) |

The last column names the tests that are supposed to catch the control. CI
checks that those tests are among the failures, and that the script itself ran
to the end.

Name each mutation after the defect, for example `mutations/ignores-empty-input.sh`,
and say in a comment at the top which test is supposed to catch it.

Write mutations the way a normal developer would get it wrong. A defect nobody
would plausibly write tells you nothing about the tests.
