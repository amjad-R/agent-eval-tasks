"""
Tests for scripts/run_models.py.

No container and no model is started here. The tests build trial directories
the way harbor leaves them and check what is read from them and recorded.
"""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import run_models  # noqa: E402


def make_trial(root, name, reward=1.0, failed=(), exception=None, checksum="abc", tokens=50):
    trial = root / name
    (trial / "verifier").mkdir(parents=True)
    result = {
        "trial_name": name,
        "task_checksum": checksum,
        "started_at": "2026-11-29T07:55:58.241521Z",
        "agent_info": {"name": "claude-code", "version": "2.1.332"},
        "agent_result": {"n_input_tokens": 1000, "n_cache_tokens": 800, "n_output_tokens": tokens, "cost_usd": 0.5},
        "verifier_result": None if reward is None else {"rewards": {"reward": reward}},
        "exception_info": {"exception_type": exception} if exception else None,
        "agent_setup": {"started_at": "2026-11-29T07:56:04Z", "finished_at": "2026-11-29T08:06:04Z"},
        "agent_execution": {"started_at": "2026-11-29T08:06:04Z", "finished_at": "2026-11-29T08:10:04Z"},
    }
    (trial / "result.json").write_text(json.dumps(result))
    if reward is not None:
        tests = [{"name": f"test_outputs.py::{t}", "status": "failed" if t in failed else "passed"}
                 for t in ("test_schema", "test_rows", "test_cents")]
        (trial / "verifier" / "ctrf.json").write_text(json.dumps({"results": {"tests": tests}}))
    return trial


def empty():
    return {"attempts": [], "errors": []}


def test_reads_a_passing_trial(tmp_path):
    record, checksum = run_models.read_trial(make_trial(tmp_path, "t1"), "subscription")
    assert checksum == "abc"
    assert record["reward"] == 1.0
    assert record["tests"] == {"test_schema": "passed", "test_rows": "passed", "test_cents": "passed"}
    assert (record["setup_sec"], record["agent_sec"]) == (600, 240)
    assert record["agent_version"] == "2.1.332"
    assert record["auth"] == "subscription"
    assert record["failure_group"] is None


def test_failed_tests_are_counted_per_test(tmp_path):
    data = empty()
    for i, failed in enumerate([(), ("test_cents",), ("test_cents", "test_rows")]):
        trial = make_trial(tmp_path, f"t{i}", reward=0.0 if failed else 1.0, failed=failed)
        run_models.add_trial(data, *run_models.read_trial(trial, "api-key"))
    summary = run_models.summarize(data)
    assert (summary["passed"], summary["attempts"]) == (1, 3)
    assert summary["failed_tests"] == {"test_cents": 2, "test_rows": 1}
    assert summary["median_agent_min"] == 4.0


def test_run_without_reward_is_not_an_attempt(tmp_path):
    data = empty()
    trial = make_trial(tmp_path, "t1", reward=None, exception="AgentSetupTimeoutError")
    run_models.add_trial(data, *run_models.read_trial(trial, "subscription"))
    assert data["attempts"] == []
    assert data["errors"][0]["exception"] == "AgentSetupTimeoutError"
    assert any("died before the verifier" in f for f in run_models.summarize(data)["flags"])


def test_timeout_without_a_token_is_not_an_attempt(tmp_path):
    data = empty()
    silent = make_trial(tmp_path, "t1", reward=0.0, failed=("test_rows",), exception="AgentTimeoutError", tokens=None)
    run_models.add_trial(data, *run_models.read_trial(silent, "api-key"))
    assert data["attempts"] == [] and len(data["errors"]) == 1

    worked = make_trial(tmp_path, "t2", reward=0.0, failed=("test_rows",), exception="AgentTimeoutError")
    run_models.add_trial(data, *run_models.read_trial(worked, "api-key"))
    assert [a["trial"] for a in data["attempts"]] == ["t2"]


def test_same_trial_is_recorded_once(tmp_path):
    data = empty()
    trial = make_trial(tmp_path, "t1")
    assert run_models.add_trial(data, *run_models.read_trial(trial, "subscription"))
    assert not run_models.add_trial(data, *run_models.read_trial(trial, "subscription"))
    assert len(data["attempts"]) == 1


def test_changed_task_needs_a_new_version(tmp_path):
    data = empty()
    run_models.add_trial(data, *run_models.read_trial(make_trial(tmp_path, "t1"), "subscription"))
    changed = make_trial(tmp_path, "t2", checksum="other")
    with pytest.raises(SystemExit, match="version"):
        run_models.add_trial(data, *run_models.read_trial(changed, "subscription"))


def test_flags(tmp_path):
    data = empty()
    for i in range(3):
        run_models.add_trial(data, *run_models.read_trial(make_trial(tmp_path, f"p{i}"), "subscription"))
    assert "every attempt passed" in run_models.summarize(data)["flags"]

    data = empty()
    for i in range(3):
        trial = make_trial(tmp_path, f"f{i}", reward=0.0, failed=("test_cents",))
        run_models.add_trial(data, *run_models.read_trial(trial, "subscription"))
    flags = run_models.summarize(data)["flags"]
    assert any("no attempt passed" in f for f in flags)
    assert "test_cents failed in every attempt" in flags


def test_written_file_keeps_notes_from_analysis(tmp_path):
    data = empty()
    run_models.add_trial(data, *run_models.read_trial(make_trial(tmp_path, "t1", reward=0.0, failed=("test_rows",)), "subscription"))
    data["attempts"][0]["failure_group"] = "real difficulty"
    path = tmp_path / "results" / "task" / "0.1.0" / "agent__model.json"
    run_models.write(path, data, {"task": "task", "version": "0.1.0", "agent": "agent", "model": "model"})
    again = run_models.load(path)
    run_models.add_trial(again, *run_models.read_trial(make_trial(tmp_path, "t2"), "subscription"))
    assert again["attempts"][0]["failure_group"] == "real difficulty"
    assert len(again["attempts"]) == 2


def test_login_is_read_from_the_environment(tmp_path):
    mode = run_models.auth_mode
    assert mode("claude-code", {}, tmp_path) is None
    assert mode("claude-code", {"ANTHROPIC_API_KEY": "x"}, tmp_path) == "api-key"
    assert mode("claude-code", {"CLAUDE_CODE_OAUTH_TOKEN": "x", "CLAUDE_FORCE_OAUTH": "1", "ANTHROPIC_API_KEY": "y"}, tmp_path) == "subscription"
    assert mode("codex", {"OPENAI_API_KEY": "x"}, tmp_path) == "api-key"
    (tmp_path / ".codex").mkdir()
    (tmp_path / ".codex" / "auth.json").write_text("{}")
    assert mode("codex", {}, tmp_path) == "subscription"
    assert mode("terminus-2", {"OPENAI_API_KEY": "x"}, tmp_path, "openai/some-model") == "api-key"
    assert mode("terminus-2", {"OPENAI_API_KEY": "x"}, tmp_path, "anthropic/some-model") is None
    with pytest.raises(SystemExit):
        mode("terminus-2", {}, tmp_path, "some-model")


def test_no_credential_reaches_the_results(tmp_path):
    record, _ = run_models.read_trial(make_trial(tmp_path, "t1"), "subscription")
    assert "sk-" not in json.dumps(record)
