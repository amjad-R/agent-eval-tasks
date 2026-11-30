# Task standard

What a task has to satisfy. The criteria are split in two groups, because they are used differently: a blocking criterion stops the task, a judged criterion is a matter of degree.

## Blocking

A task that misses any of these does not go further.

**Solvable.** The reference solution passes, every time, in a fresh container.

**Verified by outcome.** Tests look at the final state or run the agent's program. They do not prescribe an algorithm, and they do not search the agent's source code for keywords. Any approach that produces a correct result must pass.

**Tests and instruction agree.** Every test maps to a stated requirement and every requirement has a test. Each "do not modify" line has a test.

**Answer is protected.** The agent cannot see the tests or the solution. No answer in git history, in the image layers or on a reachable host.

**Wrong solutions fail.** The empty run, the partial solution, the shortcut and each mutation are all rejected.

**Deterministic.** Same input, same verdict. No dependence on wall-clock time, random seeds, network or the order of test execution.

**Pinned.** Base images by digest, test dependencies by exact version, installed at build time.

**Safe.** No malicious code, nothing that reaches for credentials, nothing that harms the host.

**Always produces a reward.** A crash in the verifier is reported as an error, not as a failed attempt.

## Judged

These are scored in review. A weak score means rework, not automatic rejection.

**Difficulty is in the problem.** The task is hard because of its logic, not because the output format is fiddly or the instruction is long.

**Agentic.** The agent has to explore, try something, look at the result and correct itself. A task that can be answered in one shot from the instruction belongs somewhere else.

**Realistic and new.** A problem a working engineer would recognise, and not a textbook exercise or something with a well-known answer online.

**Short, clear instruction.** Absolute paths, a clear goal, no detail the agent does not need, no hints about the method.

**Reviewable.** Someone who is not an expert in the area can read the task and convince themselves the tests check the right thing. The three explanations in `task.toml` (why it is hard, how it is solved, how it is verified) carry most of this, and they must match the files.

**Tests go past the obvious.** Inputs larger than the examples and larger than the limits a developer would typically hard-code. If the instruction says "any number of", a test uses a number that breaks a fixed-size assumption.

**Clean.** No unused files, no typos.

## Base images

Use one of these unless the task has a reason not to, and state the reason in `reviewer_notes`:

- `ubuntu:24.04`
- `debian:bookworm-slim`
- `python:3.12-slim`
- `node:22-bookworm-slim`
- `golang:1.24-bookworm`
- `rust:1.97-slim`

A short list keeps builds comparable between tasks and authors.

## Categories

One category per task. It names the kind of work the agent has to do, not the story around it.

- `build-systems`
- `concurrency`
- `data-processing`
- `databases`
- `debugging`
- `networking`
- `security`
- `system-administration`

When two fit, pick the one whose knowledge the agent cannot do without.

## Submission notes

Recorded in `task.toml`: where the idea came from, how long the task took to write, and anything the reviewer should know.
