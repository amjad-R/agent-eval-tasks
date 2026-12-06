# Results

One file per task, task version, agent and model:

```
results/<task>/<version>/<agent>__<model>.json
```

Written by `scripts/run_models.py`. Each attempt records the date, the version of the agent harness, the verdict per test, tokens and durations, and the failure group assigned by hand during analysis (see [docs/methodology.md](../docs/methodology.md), stage 6). Runs that died before the verifier gave a reward are listed under `errors` and are not attempts.

`cost_usd` is what the harness reports at list prices. Where the agent was logged in with a subscription (`"auth": "subscription"`), nothing was billed per token and the figure is only a measure of size.

The raw trajectories stay in `jobs/`, which is not committed.

## Version 0.1.0, first results

Five attempts per task and model, each model with the agent its vendor ships: Claude Code 2.1.332 for claude-haiku-5-5, Codex 0.172.0 for gpt-6-luna. No network during the run apart from the model endpoint. Run on 1 and 2 December 2026.

Published here are the two cases where a requirement separated a model from a clean pass. The runs for the other tasks and models are not published yet, their analysis is still in progress.

**relay-key-purge, gpt-6-luna: 1 of 5.** All four failures are the same single test, `test_notes`: after the history is rewritten, every git note has to sit on the rewritten commit and keep its text with the keys replaced. Everything else passed in those attempts, including files, commit messages, tags, the stash and the reflogs. Notes are the part of a repository that a history rewrite does not carry along by itself. The task has a control for this case (`controls/mutations/notes-left-on-old-commits.sh`), and it is rejected by the same test.

**boxoffice-booking-race, claude-haiku-5-5: 3 of 5.**

- One attempt failed `test_same_key_in_flight` and nothing else. A second call with the same idempotency key, made while the first is still waiting for its quote, did not come back with the first call's booking.
- One attempt failed 15 of the 16 tests, including the check that the package's API is unchanged.

### Limits

- Five attempts per model is a small sample.
- The failed attempts have been looked at through their test results. The trajectories still have to be read to say why the model went wrong.
