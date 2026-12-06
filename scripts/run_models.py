#!/usr/bin/env python3
"""
Run a model on one or more tasks and record what happened (stage 5).

For each task:
  1. the static checks (rules and harbor lint): a task that fails them is not run
  2. the attempts that are still missing for this task version, agent and model
  3. one record per attempt in results/<task>/<version>/<agent>__<model>.json:
     the verdict per test, tokens, durations, harness version, how it logged in

The script can be stopped and started again. Attempts already recorded are
kept and only the missing ones are run. An attempt that died before the
verifier gave a reward (a failed install, a lost connection) is listed under
"errors" and is not counted as an attempt of the model.

Credentials are read from the environment by the agent itself and are never
written anywhere. Moving from a subscription to an API key changes the
environment and nothing in this script:

  claude-code   CLAUDE_CODE_OAUTH_TOKEN and CLAUDE_FORCE_OAUTH=1, or ANTHROPIC_API_KEY
  codex         ~/.codex/auth.json, or OPENAI_API_KEY
  terminus-2    the API key of the model's provider (OPENAI_API_KEY, ANTHROPIC_API_KEY)

Usage:
  python3 scripts/run_models.py --agent claude-code --model claude-opus-5-5 tasks/<task>
  python3 scripts/run_models.py --agent terminus-2 --model openai/<model> --attempts 5 tasks/*
  python3 scripts/run_models.py --report

Needs the harbor CLI and Docker. Uses only the standard library.
"""

import argparse
import json
import os
import shutil
import statistics
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import check_task
import validate_task

ROOT = Path(__file__).resolve().parent.parent

# Tasks close the network while the agent works. An agent installed in the
# container still has to reach its model, so that one host is opened for the
# run. Which host depends on how the agent logs in. terminus-2 calls the model
# from the machine that runs harbor, so nothing is opened for it.
MODEL_HOSTS = {
    ("claude-code", "subscription"): ["api.anthropic.com"],
    ("claude-code", "api-key"): ["api.anthropic.com"],
    ("codex", "subscription"): ["chatgpt.com"],
    ("codex", "api-key"): ["api.openai.com"],
    ("terminus-2", "api-key"): [],
}

PROVIDER_KEYS = {"openai": "OPENAI_API_KEY", "anthropic": "ANTHROPIC_API_KEY", "gemini": "GEMINI_API_KEY"}


def auth_mode(agent, env=None, home=None, model=""):
    """How the agent will log in: "subscription", "api-key" or None."""
    env = os.environ if env is None else env
    home = Path.home() if home is None else home
    if agent == "terminus-2":
        key = PROVIDER_KEYS.get(model.split("/")[0])
        if key is None:
            raise SystemExit("terminus-2 needs the provider in the model name, for example openai/<model>")
        return "api-key" if env.get(key) else None
    if agent == "claude-code":
        token = env.get("CLAUDE_CODE_OAUTH_TOKEN")
        if token and env.get("CLAUDE_FORCE_OAUTH"):
            return "subscription"
        if env.get("ANTHROPIC_API_KEY"):
            return "api-key"
        return "subscription" if token else None
    if agent == "codex":
        login = (home / ".codex" / "auth.json").exists()
        if login and env.get("CODEX_FORCE_AUTH_JSON"):
            return "subscription"
        if env.get("OPENAI_API_KEY"):
            return "api-key"
        return "subscription" if login else None
    return "unknown"


def task_identity(task_dir):
    import tomllib

    task = tomllib.loads((task_dir / "task.toml").read_text())["task"]
    return task["name"].split("/")[-1], task["version"]


def results_file(results_dir, task_dir, agent, model):
    name, version = task_identity(task_dir)
    return results_dir / name / version / f"{agent}__{model.replace('/', '-')}.json"


def load(path):
    if path.exists():
        return json.loads(path.read_text())
    return {"attempts": [], "errors": []}


def seconds(phase):
    """Length of one phase of a trial, from its two timestamps."""
    try:
        start = datetime.fromisoformat(phase["started_at"].replace("Z", "+00:00"))
        end = datetime.fromisoformat(phase["finished_at"].replace("Z", "+00:00"))
    except (TypeError, KeyError, ValueError, AttributeError):
        return None
    return round((end - start).total_seconds())


def read_trial(trial, auth):
    """One finished trial directory as a record, plus the checksum of the task it ran."""
    result = json.loads((trial / "result.json").read_text())
    usage = result.get("agent_result") or {}
    rewards = (result.get("verifier_result") or {}).get("rewards") or {}
    exception = result.get("exception_info") or {}
    tests = {}
    try:
        report = json.loads((trial / "verifier" / "ctrf.json").read_text())
        for test in report["results"]["tests"]:
            tests[test["name"].split("::")[-1]] = test["status"]
    except (OSError, ValueError, KeyError):
        pass
    record = {
        "trial": result.get("trial_name", trial.name),
        "date": (result.get("started_at") or "")[:10],
        "agent_version": (result.get("agent_info") or {}).get("version"),
        "auth": auth,
        "reward": rewards.get("reward"),
        "tests": tests,
        "input_tokens": usage.get("n_input_tokens"),
        "cache_tokens": usage.get("n_cache_tokens"),
        "output_tokens": usage.get("n_output_tokens"),
        # What the harness reports at list prices. Under a subscription
        # nothing was billed per token.
        "cost_usd": usage.get("cost_usd"),
        "setup_sec": seconds(result.get("agent_setup")),
        "agent_sec": seconds(result.get("agent_execution")),
        "exception": exception.get("exception_type"),
        # Filled in by hand during failure analysis (methodology, stage 6).
        "failure_group": None,
        "note": "",
    }
    return record, result.get("task_checksum")


def counts_as_attempt(record):
    """Whether the model was given a fair try.

    No reward means the verifier never judged the work. A run that ended on an
    exception without the model producing a single token never reached the
    model at all. Neither is the model's failure.
    """
    if record["reward"] is None:
        return False
    if record["exception"] and not record["output_tokens"] and record["reward"] != 1.0:
        return False
    return True


def add_trial(data, record, checksum):
    """File a record under attempts or errors. Returns False if it was already there."""
    known = {r["trial"] for r in data["attempts"] + data["errors"]}
    if record["trial"] in known:
        return False
    if data.get("task_checksum") not in (None, checksum):
        raise SystemExit(
            f"{record['trial']}: the task files changed since the recorded attempts. "
            "Bump [task].version in task.toml, results belong to a task version."
        )
    data["task_checksum"] = checksum
    (data["attempts"] if counts_as_attempt(record) else data["errors"]).append(record)
    return True


def summarize(data):
    attempts = data["attempts"]
    failed = {}
    for attempt in attempts:
        for test, status in attempt["tests"].items():
            if status != "passed":
                failed[test] = failed.get(test, 0) + 1
    passed = sum(1 for a in attempts if a["reward"] == 1.0)
    times = [a["agent_sec"] for a in attempts if a["agent_sec"]]
    flags = []
    if attempts and passed == len(attempts):
        flags.append("every attempt passed")
    if attempts and passed == 0:
        flags.append("no attempt passed, review the task before calling it hard")
    for test, count in sorted(failed.items()):
        if len(attempts) > 1 and count == len(attempts):
            flags.append(f"{test} failed in every attempt")
    if any(a["exception"] for a in attempts):
        flags.append("an attempt ended on an exception (" + ", ".join(sorted({a["exception"] for a in attempts if a["exception"]})) + ")")
    if data["errors"]:
        flags.append(f"{len(data['errors'])} run(s) died before the verifier")
    return {
        "attempts": len(attempts),
        "passed": passed,
        "failed_tests": failed,
        "median_agent_min": round(statistics.median(times) / 60, 1) if times else None,
        "cost_usd": round(sum(a["cost_usd"] or 0 for a in attempts + data["errors"]), 2),
        "flags": flags,
    }


def write(path, data, header):
    path.parent.mkdir(parents=True, exist_ok=True)
    out = {**header, "task_checksum": data.get("task_checksum"), "summary": summarize(data),
           "attempts": data["attempts"], "errors": data["errors"]}
    path.write_text(json.dumps(out, indent=2) + "\n")


def harbor_run(task_dir, args, hosts, attempts, jobs_dir):
    """Start one harbor job. Its output goes straight to the terminal."""
    jobs_dir.mkdir(parents=True, exist_ok=True)
    before = {p.parent for p in jobs_dir.glob("*/*/result.json")}
    cmd = ["harbor", "run", "-p", str(task_dir), "-a", args.agent, "-m", args.model,
           "-o", str(jobs_dir), "-k", str(attempts),
           "--agent-setup-timeout-multiplier", str(args.setup_timeout_multiplier)]
    for host in hosts:
        cmd += ["--allow-agent-host", host]
    if args.concurrent:
        cmd += ["-n", str(args.concurrent)]
    print("  run   " + " ".join(cmd[1:]), flush=True)
    subprocess.run(cmd)
    return sorted({p.parent for p in jobs_dir.glob("*/*/result.json")} - before)


def run_task(task_dir, args, auth, hosts, spent):
    path = results_file(args.results_dir, task_dir, args.agent, args.model)
    name, version = task_identity(task_dir)
    header = {"task": name, "version": version, "agent": args.agent, "model": args.model}
    data = load(path)
    missing = args.attempts - len(data["attempts"])
    if missing <= 0:
        print(f"  ok    {len(data['attempts'])} attempt(s) already recorded")
        return 0.0

    report = check_task.Report()
    check_task.check_rules(task_dir, report)
    check_task.check_lint(task_dir, report)
    if report.failures:
        print("  skip  not run: fix the problems above first")
        return 0.0
    if args.budget is not None and spent >= args.budget:
        print(f"  skip  budget of ${args.budget:.2f} reached (${spent:.2f} so far)")
        return 0.0

    jobs_dir = args.jobs_dir / name / version / path.stem
    cost = 0.0
    trials = harbor_run(task_dir, args, hosts, missing, jobs_dir)
    if not trials:
        # Nothing ran, so there is nothing to record and no point in going on.
        raise SystemExit("  stop  harbor produced no trial. Check that Docker is still running, then run the same command again")
    for trial in trials:
        record, checksum = read_trial(trial, auth)
        if add_trial(data, record, checksum):
            cost += record["cost_usd"] or 0
            verdict = "no reward" if record["reward"] is None else f"reward {record['reward']}"
            if record["reward"] is not None and not counts_as_attempt(record):
                verdict += ", never reached the model"
            why = f" ({record['exception']})" if record["exception"] else ""
            print(f"  got   {record['trial']}: {verdict}{why}")
    write(path, data, header)
    summary = summarize(data)
    print(f"  ok    {summary['passed']}/{summary['attempts']} passed, written to {path.relative_to(ROOT) if path.is_relative_to(ROOT) else path}")
    for flag in summary["flags"]:
        print(f"  note  {flag}")
    died = {r["trial"] for r in data["errors"]}
    if all(t.name in died for t in trials):
        raise SystemExit("  stop  every run of this job died before the verifier. This is the machine, not the model: look at the errors above before running again")
    if summary["attempts"] < args.attempts:
        print(f"  note  {args.attempts - summary['attempts']} attempt(s) still missing, run the same command again")
    return cost


def report(results_dir):
    """A table over everything in results/, also written to results/summary.md."""
    lines = ["| Task | Version | Agent | Model | Passed | Failing tests | Median agent time | Notes |",
             "|---|---|---|---|---|---|---|---|"]
    for path in sorted(results_dir.glob("*/*/*.json")):
        data = json.loads(path.read_text())
        if not data["attempts"] and not data["errors"]:
            continue
        s = summarize(data)
        tests = ", ".join(f"{t} ({n}/{s['attempts']})" for t, n in sorted(s["failed_tests"].items())) or "none"
        minutes = f"{s['median_agent_min']} min" if s["median_agent_min"] is not None else "n/a"
        lines.append(f"| {data['task']} | {data['version']} | {data['agent']} | {data['model']} | "
                     f"{s['passed']}/{s['attempts']} | {tests} | {minutes} | {'; '.join(s['flags']) or ''} |")
    text = "\n".join(lines) + "\n"
    if len(lines) == 2:
        print("no results yet")
        return
    (results_dir / "summary.md").write_text(text)
    print(text)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("tasks", nargs="*", type=Path)
    parser.add_argument("--agent", help="harbor agent, for example claude-code or codex")
    parser.add_argument("--model", help="model identifier as the agent expects it")
    parser.add_argument("--attempts", type=int, default=5, help="attempts per task (default 5)")
    parser.add_argument("--budget", type=float, help="stop starting new tasks once this many USD were reported in this call")
    parser.add_argument("--allow-host", action="append", help="host the agent may reach during the run (repeatable). Default: the model endpoint of the agent")
    parser.add_argument("--setup-timeout-multiplier", type=float, default=5.0, help="installing the agent in the container can be slow (default 5)")
    parser.add_argument("--concurrent", type=int, help="trials to run at the same time")
    parser.add_argument("--results-dir", type=Path, default=ROOT / "results")
    parser.add_argument("--jobs-dir", type=Path, default=ROOT / "jobs" / "models", help="raw harbor output, not committed")
    parser.add_argument("--report", action="store_true", help="print the table of all recorded results and stop")
    args = parser.parse_args()
    validate_task.ensure_python()
    args.results_dir = args.results_dir.resolve()
    args.jobs_dir = args.jobs_dir.resolve()

    if args.report:
        report(args.results_dir)
        return
    if not (args.agent and args.model and args.tasks):
        parser.error("give --agent, --model and at least one task")
    if shutil.which("harbor") is None:
        sys.exit("harbor is not on PATH")
    if subprocess.run(["docker", "info"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode != 0:
        sys.exit("Docker is not running. Start it and try again.")

    auth = auth_mode(args.agent, model=args.model)
    if auth is None:
        sys.exit(f"no credentials for {args.agent} in the environment, see the top of this file")
    hosts = args.allow_host or MODEL_HOSTS.get((args.agent, auth))
    if hosts is None:
        sys.exit(f"no known model endpoint for {args.agent}, name it with --allow-host")
    print(f"{args.agent} / {args.model}, login: {auth}, open during the run: {', '.join(hosts) or 'nothing'}")

    spent = 0.0
    for task_dir in args.tasks:
        task_dir = task_dir.resolve()
        print(f"\n{task_dir.name}", flush=True)
        if not (task_dir / "task.toml").exists():
            print("  FAIL  no task.toml")
            continue
        spent += run_task(task_dir, args, auth, hosts, spent)
    if spent:
        print(f"\nreported cost of this call: ${spent:.2f}")


if __name__ == "__main__":
    main()
