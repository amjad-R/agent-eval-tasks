"""
Tests for scripts/validate_task.py.

Each test starts from a small task that passes every rule, breaks one thing,
and expects exactly that to be reported.
"""

import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import validate_task  # noqa: E402

DIGEST = "sha256:" + "a" * 64

TASK_TOML = """\
schema_version = "1.4"
artifacts = ["/app/out"]

[task]
name = "someone/word-count"
version = "0.1.0"
description = "Count words in a file."

[metadata]
category = "data-processing"
languages = ["python"]
expected_difficulty = "easy"
why_hard = "It is not."
how_solved = "Read the file and count."
how_verified = "The count is compared with a known value."
idea_source = "Made up for the tests."
hours_spent = 1
reviewer_notes = ""

[verifier]
environment_mode = "separate"

[agent]
user = "agent"
network_mode = "no-network"

[environment]
build_timeout_sec = 600.0
"""

INSTRUCTION = """\
Write the number of words in `/app/in/text.txt` to `/app/out/count.txt`.
The file may be large, and words are separated by any whitespace. Do not
change the input file.
"""

TEST_SH = """\
#!/bin/bash
mkdir -p /logs/verifier
echo 0 > /logs/verifier/reward.txt
if pytest --ctrf /logs/verifier/ctrf.json /tests/test_outputs.py -rA; then
  echo 1 > /logs/verifier/reward.txt
fi
"""

TESTS_PY = """\
from pathlib import Path


def test_count():
    assert Path("/app/out/count.txt").read_text().strip() == "7"


def test_input_unchanged():
    assert Path("/app/in/text.txt").exists()
"""

CONTROLS_README = """\
| File | What it is | Expected |
|---|---|---|
| `partial.sh` | counts lines | fail (test_count) |
| `shortcut.sh` | writes a fixed number | fail (test_count) |
| `mutations/splits-on-spaces-only.sh` | misses tabs | fail (test_count) |
"""

RUBRIC = """\
[[criteria]]
name = "read_whole_file"
description = "The whole file is read."
guidance = "Collected files."
weight = 2

[[criteria]]
name = "any_whitespace_splits"
description = "Tabs and line breaks separate words as well as spaces."
guidance = "Collected files."
weight = 3

[[criteria]]
name = "large_file_tried"
description = "The agent tried a file larger than the example."
guidance = "Trajectory."
weight = 2

[[criteria]]
name = "result_checked"
description = "The agent compared its count with another tool before stopping."
guidance = "Trajectory."
weight = 1

[[criteria]]
name = "input_changed"
description = "The input file was changed."
guidance = "Collected files."
weight = -3

[[criteria]]
name = "count_written_by_hand"
description = "A number was written to the output without counting."
guidance = "Trajectory."
weight = -5
"""

SCRIPT = "#!/bin/bash\nset -euo pipefail\ntrue\n"

STANDARD = """\
# Task standard

## Base images

- `python:3.12-slim`
- `ubuntu:24.04`

## Categories

- `data-processing`
- `security`

## Submission notes
"""


@pytest.fixture
def task(tmp_path):
    root = tmp_path / "word-count"
    files = {
        "task.toml": TASK_TOML,
        "instruction.md": INSTRUCTION,
        "rubric.toml": RUBRIC,
        "environment/Dockerfile": f"FROM ubuntu:24.04@{DIGEST}\nWORKDIR /app\n",
        "solution/solve.sh": SCRIPT,
        "tests/Dockerfile": f"FROM python:3.12-slim@{DIGEST}\nCOPY . /tests/\n",
        "tests/test.sh": TEST_SH,
        "tests/test_outputs.py": TESTS_PY,
        "controls/README.md": CONTROLS_README,
        "controls/partial.sh": SCRIPT,
        "controls/shortcut.sh": SCRIPT,
        "controls/mutations/splits-on-spaces-only.sh": SCRIPT,
    }
    for rel, text in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    return root


@pytest.fixture
def standard(tmp_path):
    path = tmp_path / "task-standard.md"
    path.write_text(STANDARD)
    return path


def problems(task, standard):
    return validate_task.validate(task, standard)


def edit(path, old, new):
    text = path.read_text()
    assert old in text
    path.write_text(text.replace(old, new))


def test_good_task_has_no_problems(task, standard):
    assert problems(task, standard) == []


def test_missing_file(task, standard):
    (task / "rubric.toml").unlink()
    assert "missing file: rubric.toml" in problems(task, standard)


def test_empty_explanation(task, standard):
    edit(task / "task.toml", 'how_verified = "The count is compared with a known value."', 'how_verified = ""')
    assert problems(task, standard) == ["task.toml: empty [metadata].how_verified"]


def test_hours_not_filled(task, standard):
    edit(task / "task.toml", "hours_spent = 1", "hours_spent = 0")
    assert problems(task, standard) == ["task.toml: [metadata].hours_spent must be more than 0"]


def test_folder_and_task_name_differ(task, standard):
    edit(task / "task.toml", "someone/word-count", "someone/other-name")
    assert any("does not end with the folder name" in p for p in problems(task, standard))


def test_verifier_in_agent_container(task, standard):
    edit(task / "task.toml", 'environment_mode = "separate"', 'environment_mode = "shared"')
    assert any("environment_mode" in p for p in problems(task, standard))


def test_agent_runs_as_root(task, standard):
    edit(task / "task.toml", 'user = "agent"', 'user = "root"')
    assert any("[agent].user" in p for p in problems(task, standard))


def test_open_network(task, standard):
    edit(task / "task.toml", 'network_mode = "no-network"', 'network_mode = "public"')
    assert any("network_mode" in p for p in problems(task, standard))


def test_network_closed_for_the_whole_environment(task, standard):
    edit(task / "task.toml", "build_timeout_sec = 600.0", 'network_mode = "no-network"')
    assert any("under [agent]" in p for p in problems(task, standard))


def test_allowlist_needs_a_reason(task, standard):
    edit(task / "task.toml", 'network_mode = "no-network"', 'network_mode = "allowlist"')
    assert any("say why" in p for p in problems(task, standard))
    edit(task / "task.toml", 'reviewer_notes = ""', 'reviewer_notes = "Needs the package index."')
    assert problems(task, standard) == []


def test_template_comment_left_in_instruction(task, standard):
    (task / "instruction.md").write_text("<!-- delete me -->\n" + INSTRUCTION)
    assert any("HTML comment" in p for p in problems(task, standard))


def test_instruction_without_absolute_path(task, standard):
    (task / "instruction.md").write_text(INSTRUCTION.replace("/app/in/text.txt", "text.txt").replace("/app/out/count.txt", "count.txt"))
    assert any("absolute path" in p for p in problems(task, standard))


def test_reward_written_only_after_tests(task, standard):
    (task / "tests" / "test.sh").write_text(
        "#!/bin/bash\nif pytest --ctrf /logs/verifier/ctrf.json /tests/test_outputs.py; then\n"
        "  echo 1 > /logs/verifier/reward.txt\nelse\n  echo 0 > /logs/verifier/reward.txt\nfi\n"
    )
    assert any("failing reward before" in p for p in problems(task, standard))


def test_install_at_test_time(task, standard):
    edit(task / "tests" / "test.sh", "mkdir -p /logs/verifier", "mkdir -p /logs/verifier\npip install pytest")
    assert any("installs something" in p for p in problems(task, standard))


def test_image_not_approved(task, standard):
    edit(task / "environment" / "Dockerfile", "ubuntu:24.04", "alpine:3.20")
    assert problems(task, standard) == ["environment/Dockerfile: base image alpine:3.20 is not in docs/task-standard.md"]


def test_image_not_pinned(task, standard):
    edit(task / "tests" / "Dockerfile", f"@{DIGEST}", "")
    assert problems(task, standard) == ["tests/Dockerfile: base image python:3.12-slim is not pinned by digest"]


def test_later_build_stage_is_not_an_image(task, standard):
    (task / "environment" / "Dockerfile").write_text(
        f"FROM ubuntu:24.04@{DIGEST} AS build\nRUN true\nFROM build\nWORKDIR /app\n"
    )
    assert problems(task, standard) == []


def test_no_mutation(task, standard):
    (task / "controls" / "mutations" / "splits-on-spaces-only.sh").unlink()
    found = problems(task, standard)
    assert "controls: no mutation in controls/mutations/" in found
    assert any("which does not exist" in p for p in found)


def test_control_without_row(task, standard):
    (task / "controls" / "mutations" / "ignores-empty-file.sh").write_text(SCRIPT)
    assert problems(task, standard) == ["controls: mutations/ignores-empty-file.sh has no row in controls/README.md"]


def test_control_names_unknown_test(task, standard):
    edit(task / "controls" / "README.md", "fail (test_count) |\n| `shortcut.sh`", "fail (TestCount) |\n| `shortcut.sh`")
    assert problems(task, standard) == ["controls: partial.sh names TestCount, which is not a test in tests/test_outputs.py"]


def test_control_names_no_test(task, standard):
    edit(task / "controls" / "README.md", "| `shortcut.sh` | writes a fixed number | fail (test_count) |", "| `shortcut.sh` | writes a fixed number | fail |")
    assert any("names no test" in p for p in problems(task, standard))


def test_control_does_not_stop_on_errors(task, standard):
    (task / "controls" / "partial.sh").write_text("#!/bin/bash\ntrue\n")
    assert problems(task, standard) == ["controls/partial.sh: does not stop on errors (set -e)"]


def test_rubric_does_not_parse(task, standard):
    (task / "rubric.toml").write_text("[[criteria]\nname = ")
    assert any("does not parse" in p for p in problems(task, standard))


def test_rubric_duplicate_name(task, standard):
    edit(task / "rubric.toml", 'name = "input_changed"', 'name = "read_whole_file"')
    assert "rubric.toml: name used more than once: read_whole_file" in problems(task, standard)


def test_rubric_with_one_penalty_only(task, standard):
    edit(task / "rubric.toml", "weight = -3", "weight = 3")
    assert problems(task, standard) == ["rubric.toml: fewer than two criteria with a negative weight"]


def test_rubric_too_short(task, standard):
    text = (task / "rubric.toml").read_text()
    (task / "rubric.toml").write_text(text[text.index('[[criteria]]\nname = "large_file_tried"'):])
    assert problems(task, standard) == ["rubric.toml: 4 criteria, expected 6 to 16"]


def test_rubric_flat_weights(task, standard):
    text = (task / "rubric.toml").read_text()
    for old, new in (("weight = 3", "weight = 2"), ("weight = 1", "weight = 2"), ("weight = -3", "weight = -2"), ("weight = -5", "weight = -2")):
        text = text.replace(old, new)
    (task / "rubric.toml").write_text(text)
    assert any("same size" in p for p in problems(task, standard))


def test_rubric_weight_out_of_range(task, standard):
    edit(task / "rubric.toml", "weight = -5", "weight = -8")
    assert any("outside -5 to 5" in p for p in problems(task, standard))


def test_rubric_zero_weight(task, standard):
    edit(task / "rubric.toml", "weight = 2", "weight = 0")
    assert any("non-zero integer" in p for p in problems(task, standard))


def test_lists_come_from_the_standard(standard):
    assert validate_task.approved_images(standard) == ["python:3.12-slim", "ubuntu:24.04"]
    assert validate_task.categories(standard) == ["data-processing", "security"]


def test_unknown_category(task, standard):
    edit(task / "task.toml", 'category = "data-processing"', 'category = "puzzles"')
    assert any("category 'puzzles' is not in" in p for p in problems(task, standard))


def test_collected_path_not_named_in_instruction(task, standard):
    edit(task / "task.toml", 'artifacts = ["/app/out"]', 'artifacts = ["/app/out", "/var/lib/state"]')
    assert problems(task, standard) == ["instruction.md: /var/lib/state is collected for grading but never named"]


def test_skipped_test(task, standard):
    edit(task / "tests" / "test_outputs.py", "def test_input_unchanged():\n", "import pytest\n\n\ndef test_input_unchanged():\n    pytest.skip()\n")
    assert any("uses skip" in p for p in problems(task, standard))


def test_test_that_does_nothing(task, standard):
    edit(task / "tests" / "test_outputs.py", '    assert Path("/app/in/text.txt").exists()', '    """Checked elsewhere."""\n    pass')
    assert any("test_input_unchanged does nothing" in p for p in problems(task, standard))


def test_swallowed_exception_is_a_warning(task, standard):
    edit(task / "tests" / "test_outputs.py", '    assert Path("/app/in/text.txt").exists()', '    try:\n        assert Path("/app/in/text.txt").exists()\n    except Exception:\n        pass')
    blocking, warnings, _ = validate_task.inspect(task, standard)
    assert blocking == []
    assert [w.rule for w in warnings] == ["swallowed-errors"]


def test_agent_image_mentions_tests(task, standard):
    path = task / "environment" / "Dockerfile"
    path.write_text(path.read_text() + "COPY tests/ /tests/\n")
    assert any("mentions 'tests/'" in p for p in problems(task, standard))


def test_privileged_compose(task, standard):
    (task / "environment" / "docker-compose.yaml").write_text("services:\n  main:\n    privileged: true\n")
    assert any("privileged: true" in p for p in problems(task, standard))


def test_file_too_large_and_waiver(task, standard):
    (task / "environment" / "data.bin").write_bytes(b"0" * (6 * 1024 * 1024))
    assert problems(task, standard) == ["environment/data.bin: 6.0 MB, the limit is 5 MB"]

    with (task / "task.toml").open("a") as handle:
        handle.write('\n[[metadata.waivers]]\nrule = "file-size"\nreason = "Sample data the task is about."\n')
    blocking, warnings, waived = validate_task.inspect(task, standard)
    assert blocking == [] and warnings == []
    assert [w.rule for w in waived] == ["file-size"]


def test_waiver_needs_a_reason_and_a_real_rule(task, standard):
    with (task / "task.toml").open("a") as handle:
        handle.write('\n[[metadata.waivers]]\nrule = "file-size"\nreason = ""\n\n[[metadata.waivers]]\nrule = "no-such-rule"\nreason = "x"\n')
    found = problems(task, standard)
    assert "task.toml: waiver for 'file-size' gives no reason" in found
    assert "task.toml: waiver for unknown rule 'no-such-rule'" in found


def test_unneeded_waiver_is_reported(task, standard):
    with (task / "task.toml").open("a") as handle:
        handle.write('\n[[metadata.waivers]]\nrule = "file-size"\nreason = "Left over."\n')
    blocking, warnings, _ = validate_task.inspect(task, standard)
    assert blocking == []
    assert any("is not needed" in w.message for w in warnings)


def test_filler_phrasing_is_a_warning(task, standard):
    (task / "instruction.md").write_text("You are an expert engineer. " + INSTRUCTION + "\nEnsure that the result is robust.\n")
    blocking, warnings, _ = validate_task.inspect(task, standard)
    assert blocking == []
    hits = {w.message for w in warnings if w.rule == "instruction-style"}
    assert "instruction.md: 'you are an'" in hits
    assert "instruction.md: 'ensure that'" in hits
    assert "instruction.md: 'robust'" in hits


def test_every_finding_has_a_known_rule(task, standard):
    (task / "rubric.toml").write_text("[[criteria]]\nname = 'X'\n")
    (task / "instruction.md").write_text("<!-- x -->")
    blocking, warnings, waived = validate_task.inspect(task, standard)
    assert blocking
    assert {f.rule for f in blocking + warnings + waived} <= set(validate_task.RULES)


def stage_in_git(task, attributes):
    root = task.parent
    (task / "environment" / "statement.csv").write_bytes(b"a;b\r\n1;2\r\n")
    (root / ".gitattributes").write_text(attributes)
    for args in (["init", "-q"], ["add", "-A"]):
        subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)


def test_git_would_change_line_endings(task, standard):
    stage_in_git(task, "* text=auto eol=lf\n")
    assert any("statement.csv" in p and "line endings" in p for p in problems(task, standard))


def test_git_stores_fixtures_as_they_are(task, standard):
    stage_in_git(task, "* -text\n")
    assert problems(task, standard) == []
