#!/usr/bin/env python3
"""
Run the container checks for one or more tasks.

For each task:
  1. the rules of this repository (validate_task.py), read from the files
  2. harbor lint --select ALL
  3. the reference solution, several times: every run must pass
  4. an empty run (nop agent): must fail
  5. every script in controls/: it must run to the end, the tests must fail,
     and the tests named for it in controls/README.md must be among the failures
  6. a warning for every test that failed under no control at all

The first two read files only. If either finds a problem, no container is
started for that task.

Usage:
  python3 scripts/check_task.py tasks/<task> [tasks/<other> ...]
  python3 scripts/check_task.py --oracle-runs 5 tasks/<task>
  python3 scripts/check_task.py --only controls tasks/<task>

Needs the harbor CLI and Docker. Uses only the standard library.
"""

import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import validate_task

STAGES = ("rules", "lint", "oracle", "nop", "controls")


class Report:
    def __init__(self):
        self.failures = []
        # every test that failed at least once, under the empty run or a control
        self.seen_failing = set()

    def note(self, msg):
        print(f"  warn  {msg}", flush=True)

    def ok(self, msg):
        print(f"  ok    {msg}", flush=True)

    def fail(self, msg):
        print(f"  FAIL  {msg}", flush=True)
        self.failures.append(msg)


def harbor_run(task_dir, agent, jobs_dir, attempts=1):
    """Run one harbor job and return its trial directories."""
    jobs_dir.mkdir(parents=True, exist_ok=True)
    cmd = ["harbor", "run", "-p", str(task_dir), "-a", agent, "-o", str(jobs_dir), "-k", str(attempts)]
    proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    (jobs_dir / "harbor-output.txt").write_text(proc.stdout)
    trials = sorted(p.parent for p in jobs_dir.glob("*/*/config.json") if (p.parent / "trial.log").exists())
    if not trials:
        # Nothing ran at all. Show why instead of leaving it in a file.
        tail = [l for l in proc.stdout.splitlines() if l.strip()][-8:]
        print(f"        harbor produced no trial (exit {proc.returncode}). Last lines:")
        for line in tail:
            print(f"        | {line[:200]}")
    return trials


def reward_of(trial):
    """The reward as a float, or None when the verifier left no reward."""
    path = trial / "verifier" / "reward.txt"
    try:
        return float(path.read_text().strip())
    except (OSError, ValueError):
        return None


def failed_tests(trial):
    """Names of the failed tests, without file prefix and parameters."""
    try:
        data = json.loads((trial / "verifier" / "ctrf.json").read_text())
    except (OSError, ValueError):
        return None
    names = set()
    for test in data["results"]["tests"]:
        if test["status"] != "passed":
            names.add(test["name"].split("::")[-1].split("[")[0])
    return names


def script_crashed(trial):
    """The oracle agent leaves agent/exit-code.txt when solve.sh exits non-zero."""
    return (trial / "agent" / "exit-code.txt").exists()


def expected_failures(task_dir):
    """Read controls/README.md: file name -> tests that are supposed to catch it."""
    readme = task_dir / "controls" / "README.md"
    expected = {}
    if not readme.exists():
        return expected
    for line in readme.read_text().splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) < 3:
            continue
        name = re.fullmatch(r"`([^`]+\.sh)`", cells[0])
        tests = re.search(r"fail\s*\(([^)]*)\)", cells[-1])
        if name and tests:
            expected[name.group(1)] = {t.strip() for t in tests.group(1).split(",") if t.strip()}
    return expected


def check_rules(task_dir, report):
    blocking = validate_task.report(task_dir, out=lambda line: None)
    if blocking:
        report.fail(f"rules: {blocking} blocking problem(s)")
    else:
        report.ok("rules")
    validate_task.report(task_dir, indent="        ")


def check_lint(task_dir, report):
    # Findings are read from stdout only. On a fresh install Python prints
    # warnings about harbor's own source to stderr, and those are not findings.
    proc = subprocess.run(
        ["harbor", "lint", "--select", "ALL", str(task_dir)],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    findings = [l for l in proc.stdout.splitlines() if re.search(r"\[[a-z0-9-]+\]", l)]
    if proc.returncode != 0 or findings:
        report.fail(f"lint: {len(findings)} finding(s)")
        for line in findings or proc.stderr.splitlines()[-5:]:
            print(f"        {line}")
    else:
        report.ok("lint")


def check_oracle(task_dir, work, runs, report):
    trials = harbor_run(task_dir, "oracle", work / "oracle", attempts=runs)
    rewards = [reward_of(t) for t in trials]
    if len(trials) != runs:
        report.fail(f"oracle: expected {runs} trial(s), found {len(trials)} (see {work / 'oracle' / 'harbor-output.txt'})")
    elif all(r == 1.0 for r in rewards):
        report.ok(f"oracle passed {runs}/{runs}")
    else:
        passed = sum(1 for r in rewards if r == 1.0)
        report.fail(f"oracle passed {passed}/{runs}, rewards: {rewards}")


def check_nop(task_dir, work, report):
    trials = harbor_run(task_dir, "nop", work / "nop")
    if len(trials) != 1:
        report.fail(f"nop: no trial produced (see {work / 'nop' / 'harbor-output.txt'})")
        return
    reward = reward_of(trials[0])
    report.seen_failing |= failed_tests(trials[0]) or set()
    if reward == 0.0:
        report.ok("empty run fails")
    elif reward is None:
        report.fail("empty run: verifier wrote no reward")
    else:
        report.fail(f"empty run got reward {reward}: the starting state already satisfies the tests")


def check_controls(task_dir, work, report):
    controls_dir = task_dir / "controls"
    scripts = sorted(controls_dir.glob("*.sh")) + sorted(controls_dir.glob("mutations/*.sh"))
    if not scripts:
        report.fail("controls: none found")
        return
    expected = expected_failures(task_dir)
    names = {s.relative_to(controls_dir).as_posix() for s in scripts}
    for missing in sorted(names - set(expected)):
        report.fail(f"control {missing}: not listed in controls/README.md")
    for stale in sorted(set(expected) - names):
        report.fail(f"controls/README.md lists {stale}, which does not exist")

    for script in scripts:
        name = script.relative_to(controls_dir).as_posix()
        slug = name.replace("/", "--").removesuffix(".sh")
        # A copy of the task whose solve.sh is the control.
        copy_root = work / "copies" / slug
        copy = copy_root / task_dir.name
        shutil.copytree(task_dir, copy)
        shutil.copyfile(script, copy / "solution" / "solve.sh")

        trials = harbor_run(copy, "oracle", work / "controls" / slug)
        shutil.rmtree(copy_root, ignore_errors=True)
        if len(trials) != 1:
            report.fail(f"control {name}: no trial produced")
            continue
        trial = trials[0]
        reward = reward_of(trial)
        failed = failed_tests(trial)
        report.seen_failing |= failed or set()
        if script_crashed(trial):
            report.fail(f"control {name}: the script itself exited with an error, so it tested nothing")
        elif reward is None:
            report.fail(f"control {name}: verifier wrote no reward")
        elif reward != 0.0:
            report.fail(f"control {name}: PASSED the tests (reward {reward}). The tests are too weak")
        elif failed is None:
            report.fail(f"control {name}: no per-test report")
        elif not expected.get(name, set()) <= failed:
            missed = sorted(expected[name] - failed)
            report.fail(f"control {name}: failed, but not on {missed}. Failed on {sorted(failed)}")
        else:
            report.ok(f"control {name} rejected by {sorted(failed)}")


def check_every_test_can_fail(task_dir, report):
    """A test that no wrong solution ever fails has not been shown to check anything.

    Tests that check the verifier itself and not the agent's work are listed in
    task.toml under [metadata].harness_checks and are left out.
    """
    import tomllib

    text = (task_dir / "tests" / "test_outputs.py").read_text()
    tests = set(re.findall(r"^def (test_\w+)", text, flags=re.M))
    meta = tomllib.loads((task_dir / "task.toml").read_text()).get("metadata", {})
    harness = set(meta.get("harness_checks", []))
    for name in sorted(harness - tests):
        report.fail(f"task.toml: harness_checks names {name}, which is not a test")
    for name in sorted(harness & report.seen_failing):
        report.note(f"{name} is listed as a harness check but failed under a control")
    never = sorted(tests - report.seen_failing - harness)
    if never:
        report.note(f"never failed under the empty run or any control: {never}. Add a control for each, or list it in harness_checks if it checks the verifier itself")
    else:
        report.ok("every test failed under at least one wrong solution")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("tasks", nargs="+", type=Path)
    parser.add_argument("--oracle-runs", type=int, default=3)
    parser.add_argument("--only", choices=STAGES, action="append", help="run only this stage (repeatable)")
    parser.add_argument("--work-dir", type=Path, help="keep job output here instead of a temporary directory")
    args = parser.parse_args()
    validate_task.ensure_python()
    stages = list(args.only or STAGES)

    if shutil.which("harbor") is None:
        sys.exit("harbor is not on PATH")
    if set(stages) & {"oracle", "nop", "controls"}:
        docker = subprocess.run(["docker", "info"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if docker.returncode != 0:
            sys.exit("Docker is not running. Start it and try again.")

    total = 0
    for task_dir in args.tasks:
        task_dir = task_dir.resolve()
        print(f"\n{task_dir.name}", flush=True)
        if not (task_dir / "task.toml").exists():
            print("  FAIL  no task.toml")
            total += 1
            continue
        report = Report()
        tmp = None
        if args.work_dir:
            work = args.work_dir.resolve() / task_dir.name
            shutil.rmtree(work, ignore_errors=True)
        else:
            tmp = tempfile.TemporaryDirectory(prefix="check-task-")
            work = Path(tmp.name)
        work.mkdir(parents=True, exist_ok=True)

        if "rules" in stages:
            check_rules(task_dir, report)
        if "lint" in stages:
            check_lint(task_dir, report)
        static_failed = bool(report.failures)
        if static_failed and set(stages) & {"oracle", "nop", "controls"}:
            print("  skip  containers not started: fix the problems above first")
            stages_here = [s for s in stages if s in ("rules", "lint")]
        else:
            stages_here = stages
        if "oracle" in stages_here:
            check_oracle(task_dir, work, args.oracle_runs, report)
        if "nop" in stages_here:
            check_nop(task_dir, work, report)
        if "controls" in stages_here:
            check_controls(task_dir, work, report)
        if "nop" in stages_here and "controls" in stages_here:
            check_every_test_can_fail(task_dir, report)

        if tmp and not report.failures:
            tmp.cleanup()
        elif report.failures:
            print(f"  job output kept in {work}")
        total += len(report.failures)

    print(f"\n{'all checks passed' if total == 0 else f'{total} check(s) failed'}")
    sys.exit(1 if total else 0)


if __name__ == "__main__":
    main()
