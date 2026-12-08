# agent-eval-tasks

[![task checks](https://github.com/amjad-R/agent-eval-tasks/actions/workflows/ci.yml/badge.svg)](https://github.com/amjad-R/agent-eval-tasks/actions/workflows/ci.yml)

A small set of evaluation tasks for coding agents, together with the process I use to decide whether a task is good enough to run on a model.

Each task puts an agent in a container with a problem to solve from the terminal. When the agent stops, a separate set of tests looks at what it left behind and gives a pass or fail. A task is only useful if that verdict can be trusted, so most of this repository is about the checks a task goes through before any model sees it.

Tasks use the open [Harbor](https://www.harborframework.com/docs/tasks) task format, so they run with the standard `harbor` CLI and any agent it supports. The format is Harbor's. The tasks, the controls and the review process are mine.

## Status

| Part | State |
|---|---|
| Task layout and template | done |
| Methodology and review docs | done |
| Tasks | 5 |
| Validator for the repository's own rules | done |
| CI (rules, lint, reference solution, empty run, controls) | done |
| Model runs | first results published, the rest in progress |
| Failure analysis | in progress |

## Tasks

| Task | Area | What the agent has to do |
|---|---|---|
| [clinic-migration-chain](tasks/clinic-migration-chain) | databases, debugging | Repair a migration chain so that a new install and an upgrade of the production database end with the same schema and no lost rows |
| [relay-key-purge](tasks/relay-key-purge) | security, git | Remove leaked API keys from every corner of a git repository, history included, while leaving look-alike strings untouched |
| [boxoffice-booking-race](tasks/boxoffice-booking-race) | concurrency, Go | Make a seat booking package keep its pricing, capacity and idempotency rules when many goroutines call it at once |
| [payout-statement-import](tasks/payout-statement-import) | data processing, JavaScript | Fix an importer that silently corrupts amounts, dates and names from three providers' statements |
| [fieldlog-clean-build](tasks/fieldlog-clean-build) | build tooling, Rust | Get a vendored workspace building offline from a read-only checkout, whole and per binary, with unchanged output |

## Results so far

First model runs, five attempts per task and model, each model with its vendor's agent. Two requirements have separated models so far:

| Task | Requirement that failed | Model | Passed |
|---|---|---|---|
| [relay-key-purge](tasks/relay-key-purge) | git notes must follow the rewritten commits | gpt-6-luna | 1 of 5 |
| [boxoffice-booking-race](tasks/boxoffice-booking-race) | a duplicate call made while the first is in flight returns the same booking | claude-haiku-5-5 | 3 of 5 |

Details are in [results/](results/README.md). The runs for the other tasks and models are not published yet, their analysis is still in progress.

## Layout

```
template/task-name/      copy this to start a task
tasks/<task-name>/
  task.toml              config, metadata, the three explanations
  instruction.md         what the agent is asked to do
  environment/Dockerfile the agent's container
  solution/solve.sh      reference solution
  tests/                 verifier: own Dockerfile, test.sh, pytest file
  controls/              wrong solutions that the tests must reject
  rubric.toml            what to look for in an agent's trajectory
scripts/
  validate_task.py       the rules of this repository, read from the files
  check_task.py          everything CI runs, usable locally
  run_models.py          model runs, recorded per attempt and per test
  tests/                 tests for the scripts
docs/
  methodology.md         the pipeline, stage by stage
  task-standard.md       what a task has to satisfy
  review.md              how a task is reviewed and sent back
results/                 model runs, per task version
```

`controls/` is the one addition to the standard layout. It holds a partial solution, a shortcut that writes the expected output without doing the work, and a few copies of the reference solution with one realistic defect each. All of them have to fail.

## Pipeline

Cheap checks run first. Nothing reaches a paid model run until everything before it is green.

```
1. static checks        seconds, free     files, config, pinned images, no test leakage
2. CI in containers     minutes, free     reference solution passes every time,
                                          empty run fails, every control fails
3. instruction/test     cheap             every test maps to a stated requirement
   alignment
4. smoke run            one cheap run     catches environment problems
5. model runs           paid              two model families, five attempts each
6. failure analysis     by hand           why it failed, and whether passes were honest
```

A failure at any stage sends the task back to its author. After a fix, the task starts again from stage 1 and its version is bumped.

Details are in [docs/methodology.md](docs/methodology.md).

## Running the checks

```bash
uv tool install harbor --python 3.12

# everything CI does for one task
python3 scripts/check_task.py tasks/<task-name>

# the static part only, no Docker needed
python3 scripts/validate_task.py tasks/<task-name>
harbor lint --select ALL tasks/<task-name>

# by hand
harbor run -p tasks/<task-name> -a oracle    # reference solution, should pass
harbor run -p tasks/<task-name> -a nop       # empty run, should fail
```

`check_task.py` goes through five steps, cheapest first:

| Step | What it does | Needs |
|---|---|---|
| rules | `validate_task.py`: 29 rules on controls, rubric, submission notes, isolation, images, test files and how git stores the fixtures | files only |
| lint | `harbor lint --select ALL` | files only |
| oracle | reference solution three times, every run must pass | Docker |
| nop | an agent that does nothing, must fail | Docker |
| controls | every script in `controls/` in place of the solution | Docker |

If either of the first two steps finds a problem, no container is started.

Each rule has an id (`python3 scripts/validate_task.py --rules` lists them). A finding either blocks the task or is a warning for the reviewer. A task can waive a blocking rule in `task.toml`, as long as it says why:

```toml
[[metadata.waivers]]
rule = "file-size"
reason = "The workspace ships its crates vendored, so that it builds with no network."
```

After the controls have run, `check_task.py` also lists every test that failed under no wrong solution at all. Such a test has not been shown to check anything, so it gets a control. The exception is a test that checks the verifier itself, such as one that confirms the agent's code cannot read the expected results. Those are named in `task.toml` under `[metadata].harness_checks`.

A control counts as rejected only if the script ran to the end, the reward is 0, and the tests named for it in `controls/README.md` are among the failures. A control that crashes halfway would also end with a failing reward, and would prove nothing.

Most of the rules in `validate_task.py` come from mistakes made while writing these five tasks. They have their own tests in `scripts/tests`.

## Running a model

```bash
python3 scripts/run_models.py --agent claude-code --model <model> --attempts 5 tasks/<task-name>
python3 scripts/run_models.py --report
```

`run_models.py` starts a task only if the static checks pass, runs the attempts that are still missing for this task version, and writes one record per attempt to `results/`: the verdict of every test, tokens, durations and the version of the agent harness. It can be stopped and started again. A run that died before the verifier gave a reward is kept apart and is not counted against the model.

The agent reads its credentials from the environment, and the script stores none of them. The network is closed while the agent works, apart from the model endpoint.

## Writing a task

1. Copy `template/task-name` to `tasks/<your-task>`.
2. Read [docs/task-standard.md](docs/task-standard.md).
3. Fill in the files, pin both base images by digest, write the controls.
4. Run `python3 scripts/check_task.py tasks/<your-task>`.

The template carries `REPLACE_WITH_DIGEST` placeholders for both base images. Replace them before the first build.

## Scope

This is a small suite, not a benchmark. A handful of tasks cannot rank models. What it is meant to show is the full path from an idea to a task whose result means something: the task itself, the evidence that its tests are sound, and an honest record of how current models did on it.
