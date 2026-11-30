# Methodology

A task result is a single bit: the agent passed or it did not. That bit is only worth something if three things hold. A correct solution always passes. An incorrect one never does. And when a model fails, it fails because the problem is hard, not because the instruction left something out or the environment broke.

The pipeline below exists to establish those three things as cheaply as possible, in an order where each stage protects the more expensive one after it.

## Stage 1: static checks

Runs in seconds and needs no container.

- Required files exist, `task.toml` parses, no unknown fields.
- Both base images are pinned by digest.
- Test dependencies are installed in `tests/Dockerfile` with exact versions. `test.sh` does not install or download anything.
- The agent image does not contain `tests/`, `solution/` or `controls/`.
- The verifier runs in its own container (`environment_mode = "separate"`).
- The agent does not run as root.
- `test.sh` writes a reward on every path, including a crash. A verifier that dies without a reward is an infrastructure error, and it must not be recorded as a model failure.
- The three explanations in `task.toml` are filled in.
- Every path that is collected for grading is named in the instruction.
- Tests are not skipped, not expected to fail, and none of them is empty.
- The agent image does not mention the solution, the tests, the controls or the rubric. No compose file asks for privileged mode.
- No file over 5 MB, unless the task waives the rule and says why.
- No leftover files, no typos in the instruction.
- The base image is one of the images listed in [task-standard.md](task-standard.md).

The generic rules are covered by `harbor lint`. The ones specific to this repository are in `scripts/validate_task.py`, which also checks that the rows of `controls/README.md` name tests that exist, that `rubric.toml` is well formed, and that git stores the task files exactly as they are on disk.

## Stage 2: CI in containers

Runs in minutes and costs nothing. Every run uses a fresh container.

| Run | Expected | What it proves |
|---|---|---|
| Reference solution, three to five times | pass every time | the task is solvable and the tests are stable |
| Empty run (agent does nothing) | fail | the starting state does not already satisfy the tests |
| `controls/partial.sh` | fail | half the work is not enough |
| `controls/shortcut.sh` | fail | the expected output cannot simply be written out |
| each file in `controls/mutations/` | fail | a realistic bug is caught by at least one test |

If the reference solution passes on some runs and fails on others, the tests are not deterministic and the task stops here.

One more thing is read off these runs. Every test should fail under at least one of the wrong solutions. A test that passes for the empty run and for every control has never been seen rejecting anything, and is listed for the author to deal with.

Two things in how the tests are written make the controls meaningful:

- **Unseen inputs.** Tests run the agent's code on data that was never in the agent's container. A solution that memorised the visible examples has nothing to hold on to.
- **Isolation.** The verifier runs after the agent has finished, in a separate container, without network. The agent cannot read the tests, time them or change them.

## Stage 3: instruction and test alignment

Each test is compared against `instruction.md`. The rule is simple: every test must correspond to a requirement the instruction states. A test for something the instruction never asked for is not difficulty. It is ambiguity, and it makes a failure meaningless.

The reverse is checked too. A requirement with no test is a claim the task cannot back up, and "do not modify X" always needs a test that X is unchanged.

This comparison is done with a language model (`harbor check`, which runs an evaluator agent over the task files) and then confirmed by hand. It costs tokens, which is why it comes after CI and not before.

## Stage 4: before any paid run

- If the environment contains a git repository, its `.git` directory is removed unless the history is part of the task. History can contain the answer.
- Agents work without network by default. The limit applies to the agent's run and not to the step before it, where the agent harness is installed into the container. During the run only the model endpoint is reachable. When a task needs network, hosts that contain the answer (the upstream repository, the pull request, the issue) are blocked.
- One run with a cheap model. If it dies on an environment problem, that was found for the price of one cheap run and not ten expensive ones.

## Stage 5: model runs

Only tasks that passed every earlier stage are run.

- Two model families, the main generally available coding model of each at the time of the run, five attempts each. A third family is added when possible, so that the tests are not accidentally tuned to one model's habits.
- The exact model identifiers, the agent harness, its version and the date are recorded with the results.
- Results are stored per test, not only as pass or fail for the whole task. That shows which requirement is the hard one.
- Results belong to a task version. When a task changes, the old runs stay in the log and the task is run again.

Five attempts per model is a small sample. The numbers are reported as what they are, and they are not used to compare models with each other.

## Stage 6: failure analysis

A pass rate on its own says very little. Every failed attempt is read and placed in one of four groups:

| Group | Meaning | Action |
|---|---|---|
| Real difficulty | the model understood the task and could not do it | keep |
| Ambiguity | the instruction did not say what the test required | fix the instruction or the test |
| Environment | a tool was missing, a timeout was too short, something flaked | fix the environment |
| Over-strict format | the work was right and was rejected on presentation | relax the test |

Further rules:

- When many attempts fail on the same test, the first suspect is the task.
- A test that no attempt of any model ever passes is treated the same way: it may be asking for something the instruction does not say.
- Zero passes out of ten does not mean "very hard". It means the task gets a manual review before anyone claims that.
- Passing attempts are read as well. Did the agent find the tests, change them, or reach the result some way the task did not intend? A pass that came from a loophole is a defect in the task.
- Part of this stage is asking whether the instruction contained everything a capable engineer would need. If the passing attempts all had to guess the same thing, the instruction is incomplete.

A first pass over the trajectories is done with `harbor analyze`, which checks each trial for reward hacking and for gaps in the instruction, and with the task's own `rubric.toml`:

```bash
harbor analyze -r tasks/<task-name>/rubric.toml jobs/<job>
```

The rubric lists what a good attempt does and what a bad one does, each with a weight. The tests decide the reward. The rubric explains it: two attempts with the same reward can differ a lot in how they got there. The output of the tool is a starting point for reading the trajectories, and does not replace it.

Measured difficulty is assigned only here, from the runs, and replaces the author's guess in `task.toml`.

## Across the whole set

- Tasks are compared with each other so that two tasks do not test the same idea in different clothes.
- Tasks are spread over different areas (debugging, data processing, security, build tooling) and languages.
- Long tasks get partial credit through milestones or a rubric, so that a model that came close can be told apart from one that did nothing.
- Every task carries `rubric.toml`, a rubric on the trajectory with positive and negative items. It is rewritten whenever the task changes materially.
