#!/usr/bin/env python3
"""
Static checks for the rules of this repository.

`harbor lint` covers the generic rules of the task format. This script covers
what is specific to this repository: controls, the rubric, submission
metadata, isolation settings, approved base images and a few patterns that
make a verifier unreliable. It reads files only. Nothing is built or run.

Every rule has an id. A finding either blocks the task or is a warning for
the reviewer. A task can waive a blocking rule in task.toml, with a reason:

    [[metadata.waivers]]
    rule = "file-size"
    reason = "Vendored crates, so the build works offline."

Usage:
  python3 scripts/validate_task.py tasks/<task> [tasks/<other> ...]
  python3 scripts/validate_task.py --rules

Needs Python 3.11 or newer. With an older python3 and uv installed, the script
starts itself again under Python 3.12.
"""

import ast
import os
import re
import shutil
import subprocess
import sys
from collections import Counter, namedtuple
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
STANDARD = REPO / "docs" / "task-standard.md"

BLOCK = "block"
WARN = "warn"
Finding = namedtuple("Finding", "rule level message")

RULES = {
    "required-files": "The task has every file of the layout, controls and rubric included.",
    "task-identity": "Task name ends with the folder name, version looks like 1.2.3, description is filled in.",
    "submission-notes": "The three explanations, category, languages, idea source and hours are filled in.",
    "category": "The category is one of those listed in docs/task-standard.md.",
    "verifier-isolation": "The verifier runs in its own container and has artifacts to look at.",
    "agent-user": "The agent does not run as root.",
    "network-mode": "The agent works with no network, or an allowlist with a stated reason. The limit is set under [agent].",
    "artifact-in-instruction": "Every collected path is named in the instruction, so the agent knows what is graded.",
    "instruction-leftovers": "No template comment or placeholder is left in the instruction.",
    "instruction-shape": "The instruction is long enough to state a task and names absolute paths.",
    "instruction-style": "Warning. Phrasing that reads like filler or like a list of steps.",
    "reward-always-written": "test.sh writes a failing reward before the tests run.",
    "per-test-report": "test.sh produces a per-test report.",
    "no-install-at-test-time": "test.sh installs nothing.",
    "no-skipped-tests": "Tests are not skipped or expected to fail.",
    "no-empty-tests": "Every test function does something.",
    "swallowed-errors": "Warning. A test file catches an exception and ignores it.",
    "image-approved": "Base images come from the list in docs/task-standard.md.",
    "image-pinned": "Base images are pinned by digest.",
    "image-leak": "The agent image does not mention the solution, the tests, the controls or the rubric.",
    "no-privileged": "No compose file asks for privileged mode or extra capabilities.",
    "file-size": "No file is larger than 5 MB.",
    "controls-present": "There is a partial solution, a shortcut and at least one mutation.",
    "controls-listed": "controls/README.md has one row per control, and no row without a script.",
    "controls-name-tests": "Each row names tests that exist in tests/test_outputs.py.",
    "scripts-stop-on-error": "solve.sh and every control start with a shebang and stop on errors.",
    "rubric-format": "rubric.toml parses and each criterion has a snake_case name, a description, guidance and an integer weight.",
    "rubric-balance": "The rubric has 6 to 16 criteria, weights from 1 to 5 in size, credit and at least two penalties, and is not flat.",
    "stored-bytes": "Git stores the task files exactly as they are on disk.",
}

REQUIRED_FILES = (
    "task.toml",
    "instruction.md",
    "rubric.toml",
    "environment/Dockerfile",
    "solution/solve.sh",
    "tests/Dockerfile",
    "tests/test.sh",
    "tests/test_outputs.py",
    "controls/README.md",
    "controls/partial.sh",
    "controls/shortcut.sh",
)
EXPLANATIONS = ("why_hard", "how_solved", "how_verified")
DIFFICULTIES = ("easy", "medium", "hard")
NETWORK_MODES = ("no-network", "allowlist")
MAX_FILE_BYTES = 5 * 1024 * 1024
LEAK_WORDS = ("solution/", "solve.sh", "test_outputs", "controls/", "rubric.toml", "tests/")

# Phrasing that tends to show up in text nobody wrote for a reader. A hit is
# a prompt to reread the sentence, nothing more.
FILLER = (
    "you are a", "you are an", "your task is to", "your goal is to", "as an expert",
    "leverage", "leveraging", "utilize", "delve", "seamless", "robust", "comprehensive",
    "ensure that", "make sure to", "it is important to", "please note", "note that",
    "in order to", "best practices", "step-by-step", "feel free",
)
FILLER_CHARS = {"—": "em dash", "–": "en dash", "“": "curly quote", "”": "curly quote", "’": "curly apostrophe"}


def ensure_python():
    """tomllib arrived in 3.11. Hand over to uv when the interpreter is older."""
    if sys.version_info >= (3, 11):
        return
    if shutil.which("uv") and not os.environ.get("CHECK_TASK_REEXEC"):
        env = dict(os.environ, CHECK_TASK_REEXEC="1")
        os.execvpe("uv", ["uv", "run", "--no-project", "--python", "3.12", "python", *sys.argv], env)
    sys.exit("Python 3.11 or newer is needed (or uv on PATH to fetch one).")


def standard_list(heading, standard=STANDARD):
    """Read a bullet list of `code` items from a section of docs/task-standard.md."""
    items = []
    in_section = False
    for line in Path(standard).read_text().splitlines():
        if line.startswith("## "):
            in_section = line.strip() == f"## {heading}"
            continue
        match = re.match(r"- `([^`]+)`", line)
        if in_section and match:
            items.append(match.group(1))
    return items


def approved_images(standard=STANDARD):
    return standard_list("Base images", standard)


def categories(standard=STANDARD):
    return standard_list("Categories", standard)


def control_scripts(task):
    controls = task / "controls"
    return sorted(controls.glob("*.sh")) + sorted(controls.glob("mutations/*.sh"))


def control_table(task):
    """controls/README.md: script name -> tests named in the last column."""
    table = {}
    readme = task / "controls" / "README.md"
    if not readme.exists():
        return table
    for line in readme.read_text().splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) < 3:
            continue
        name = re.fullmatch(r"`([^`]+\.sh)`", cells[0])
        if not name:
            continue
        tests = re.search(r"fail\s*\(([^)]*)\)", cells[-1])
        table[name.group(1)] = {t.strip() for t in tests.group(1).split(",") if t.strip()} if tests else set()
    return table


def load_toml(path, tomllib):
    try:
        return tomllib.loads(path.read_text()), None
    except tomllib.TOMLDecodeError as error:
        return None, str(error)


class Checker:
    def __init__(self, task, standard, tomllib):
        self.task = task
        self.standard = standard
        self.tomllib = tomllib
        self.findings = []
        self.config = {}

    def block(self, rule, message):
        self.findings.append(Finding(rule, BLOCK, message))

    def warn(self, rule, message):
        self.findings.append(Finding(rule, WARN, message))

    def text(self, rel):
        path = self.task / rel
        return path.read_text(errors="replace") if path.is_file() else None

    # layout

    def check_files(self):
        for rel in REQUIRED_FILES:
            if not (self.task / rel).is_file():
                self.block("required-files", f"missing file: {rel}")

    def check_sizes(self):
        for path in sorted(self.task.rglob("*")):
            if path.is_file() and path.stat().st_size > MAX_FILE_BYTES:
                size = path.stat().st_size / (1024 * 1024)
                self.block("file-size", f"{path.relative_to(self.task).as_posix()}: {size:.1f} MB, the limit is 5 MB")

    # task.toml

    def check_config(self):
        path = self.task / "task.toml"
        if not path.exists():
            return
        config, error = load_toml(path, self.tomllib)
        if error:
            self.block("required-files", f"task.toml: does not parse: {error}")
            return
        self.config = config

        info = config.get("task", {})
        name = str(info.get("name", ""))
        if name.split("/")[-1] != self.task.name:
            self.block("task-identity", f"task.toml: task name '{name}' does not end with the folder name '{self.task.name}'")
        if not re.fullmatch(r"\d+\.\d+\.\d+", str(info.get("version", ""))):
            self.block("task-identity", "task.toml: [task].version must look like 1.2.3")
        if not str(info.get("description", "")).strip():
            self.block("task-identity", "task.toml: empty [task].description")

        meta = config.get("metadata", {})
        for field in EXPLANATIONS + ("idea_source",):
            if not str(meta.get(field, "")).strip():
                self.block("submission-notes", f"task.toml: empty [metadata].{field}")
        if not meta.get("languages"):
            self.block("submission-notes", "task.toml: empty [metadata].languages")
        if meta.get("expected_difficulty") not in DIFFICULTIES:
            self.block("submission-notes", f"task.toml: [metadata].expected_difficulty must be one of {', '.join(DIFFICULTIES)}")
        hours = meta.get("hours_spent")
        if not isinstance(hours, (int, float)) or isinstance(hours, bool) or hours <= 0:
            self.block("submission-notes", "task.toml: [metadata].hours_spent must be more than 0")

        known = categories(self.standard)
        category = str(meta.get("category", "")).strip()
        if not category:
            self.block("category", "task.toml: empty [metadata].category")
        elif category not in known:
            self.block("category", f"task.toml: category '{category}' is not in docs/task-standard.md ({', '.join(known)})")

        if config.get("verifier", {}).get("environment_mode") != "separate":
            self.block("verifier-isolation", "task.toml: [verifier].environment_mode must be \"separate\"")
        if not config.get("artifacts"):
            self.block("verifier-isolation", "task.toml: no artifacts, the separate verifier would have nothing to look at")
        if config.get("agent", {}).get("user") in (None, "", "root", 0):
            self.block("agent-user", "task.toml: [agent].user must be set to an unprivileged user")
        mode = config.get("agent", {}).get("network_mode")
        if mode not in NETWORK_MODES:
            self.block("network-mode", f"task.toml: [agent].network_mode must be one of {', '.join(NETWORK_MODES)}")
        elif mode == "allowlist" and not str(meta.get("reviewer_notes", "")).strip():
            self.block("network-mode", "task.toml: network_mode is allowlist, say why in [metadata].reviewer_notes")
        if config.get("environment", {}).get("network_mode") in NETWORK_MODES:
            # The [environment] setting is in force while the agent harness is
            # installed, so a closed network there stops any installed agent.
            self.block("network-mode", "task.toml: put network_mode under [agent], under [environment] it also blocks installing the agent")

    # instruction.md

    def check_instruction(self):
        text = self.text("instruction.md")
        if text is None:
            return
        if "<!--" in text:
            self.block("instruction-leftovers", "instruction.md: an HTML comment is left in, the agent would read it")
        for leftover in ("REPLACE_WITH", "TODO", "task-name"):
            if leftover in text:
                self.block("instruction-leftovers", f"instruction.md: leftover placeholder '{leftover}'")
        if len(text.split()) < 20:
            self.block("instruction-shape", "instruction.md: too short to state a task")
        if not re.search(r"(?<![\w.])/[A-Za-z][\w.-]*/[\w./-]+", text):
            self.block("instruction-shape", "instruction.md: names no absolute path")

        for artifact in self.config.get("artifacts", []) or []:
            source = artifact if isinstance(artifact, str) else artifact.get("source", "")
            if source and source.rstrip("/") not in text:
                self.block("artifact-in-instruction", f"instruction.md: {source} is collected for grading but never named")

        lowered = text.lower()
        for phrase in FILLER:
            if re.search(rf"(?<![a-z]){re.escape(phrase)}(?![a-z])", lowered):
                self.warn("instruction-style", f"instruction.md: '{phrase}'")
        for char, label in FILLER_CHARS.items():
            if char in text:
                self.warn("instruction-style", f"instruction.md: {label}")
        if re.search(r"[\U0001F300-\U0001FAFF☀-➿]", text):
            self.warn("instruction-style", "instruction.md: emoji")
        if "**" in text or re.search(r"^#{1,6} ", text, flags=re.M):
            self.warn("instruction-style", "instruction.md: headings or bold text")
        if len(re.findall(r"^\s*\d+[.)] ", text, flags=re.M)) >= 3:
            self.warn("instruction-style", "instruction.md: a numbered list, check that it does not spell out the steps of the solution")

    # tests

    def check_test_script(self):
        text = self.text("tests/test.sh")
        if text is None:
            return
        lines = [l for l in text.splitlines() if l.strip() and not l.lstrip().startswith("#")]
        reward_first = next((i for i, l in enumerate(lines) if re.search(r"echo\s+0\s*>\s*\S*reward\.txt", l)), None)
        runs_tests = next((i for i, l in enumerate(lines) if re.search(r"\bpytest\b", l)), None)
        if runs_tests is None:
            self.block("per-test-report", "tests/test.sh: does not run pytest")
        elif not any("--ctrf" in l for l in lines):
            self.block("per-test-report", "tests/test.sh: no per-test report (pytest --ctrf)")
        if reward_first is None or (runs_tests is not None and reward_first > runs_tests):
            self.block("reward-always-written", "tests/test.sh: must write a failing reward before the tests run")
        if any(re.search(r"\b(pip3?|uv|npm|apt-get|apt|cargo|go)\s+(install|add|get)\b", l) for l in lines):
            self.block("no-install-at-test-time", "tests/test.sh: installs something at test time")

    def check_test_file(self):
        text = self.text("tests/test_outputs.py")
        if text is None:
            return
        try:
            tree = ast.parse(text)
        except SyntaxError as error:
            self.block("no-empty-tests", f"tests/test_outputs.py: does not parse: {error.msg} (line {error.lineno})")
            return
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test_"):
                body = [s for s in node.body if not (isinstance(s, ast.Expr) and isinstance(s.value, ast.Constant))]
                if not body or all(isinstance(s, ast.Pass) for s in body):
                    self.block("no-empty-tests", f"tests/test_outputs.py:{node.lineno}: {node.name} does nothing")
            if isinstance(node, ast.Attribute) and node.attr in ("skip", "skipif", "xfail", "importorskip"):
                self.block("no-skipped-tests", f"tests/test_outputs.py:{node.lineno}: uses {node.attr}")
            if isinstance(node, ast.ExceptHandler) and all(isinstance(s, ast.Pass) for s in node.body):
                self.warn("swallowed-errors", f"tests/test_outputs.py:{node.lineno}: an exception is caught and ignored, check that a failure cannot hide there")

    # images

    def check_images(self):
        images = approved_images(self.standard)
        for rel in ("environment/Dockerfile", "tests/Dockerfile"):
            text = self.text(rel)
            if text is None:
                continue
            stages = set()
            for line in text.splitlines():
                match = re.match(r"\s*FROM\s+(?:--platform=\S+\s+)?(\S+)(?:\s+AS\s+(\S+))?", line, flags=re.I)
                if not match:
                    continue
                ref, alias = match.group(1), match.group(2)
                if alias:
                    stages.add(alias.lower())
                if ref.lower() in stages or ref.lower() == "scratch":
                    continue
                image, _, digest = ref.partition("@")
                if image not in images:
                    self.block("image-approved", f"{rel}: base image {image} is not in docs/task-standard.md")
                if not re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
                    self.block("image-pinned", f"{rel}: base image {image} is not pinned by digest")

        text = self.text("environment/Dockerfile") or ""
        for number, line in enumerate(text.splitlines(), start=1):
            if line.lstrip().startswith("#"):
                continue
            for word in LEAK_WORDS:
                if word in line:
                    self.block("image-leak", f"environment/Dockerfile:{number}: mentions '{word}'")

        for path in sorted(self.task.rglob("*.y*ml")):
            if "compose" not in path.name:
                continue
            for number, line in enumerate(path.read_text(errors="replace").splitlines(), start=1):
                if re.match(r"\s*(privileged\s*:\s*true|cap_add\s*:)", line):
                    self.block("no-privileged", f"{path.relative_to(self.task).as_posix()}:{number}: {line.strip()}")

    # controls

    def check_controls(self):
        controls = self.task / "controls"
        scripts = {s.relative_to(controls).as_posix() for s in control_scripts(self.task)}
        if not any(s.startswith("mutations/") for s in scripts):
            self.block("controls-present", "controls: no mutation in controls/mutations/")

        table = control_table(self.task)
        for name in sorted(scripts - set(table)):
            self.block("controls-listed", f"controls: {name} has no row in controls/README.md")
        for name in sorted(set(table) - scripts):
            self.block("controls-listed", f"controls: README.md lists {name}, which does not exist")

        tests = self.text("tests/test_outputs.py") or ""
        known = set(re.findall(r"^def (test_\w+)", tests, flags=re.M))
        for name in sorted(set(table) & scripts):
            if not table[name]:
                self.block("controls-name-tests", f"controls: {name} names no test in the last column, expected 'fail (test_name)'")
            for test in sorted(table[name] - known):
                self.block("controls-name-tests", f"controls: {name} names {test}, which is not a test in tests/test_outputs.py")

        for script in control_scripts(self.task) + [self.task / "solution" / "solve.sh"]:
            if not script.exists():
                continue
            text = script.read_text(errors="replace")
            rel = script.relative_to(self.task).as_posix()
            if not text.startswith("#!"):
                self.block("scripts-stop-on-error", f"{rel}: no shebang line")
            # Without this a script can fail halfway and still exit 0, and the
            # check that a control ran to the end would mean nothing.
            if not re.search(r"^set -[a-z]*e", text, flags=re.M):
                self.block("scripts-stop-on-error", f"{rel}: does not stop on errors (set -e)")

    # rubric

    def check_rubric(self):
        path = self.task / "rubric.toml"
        if not path.exists():
            return
        data, error = load_toml(path, self.tomllib)
        if error:
            self.block("rubric-format", f"rubric.toml: does not parse: {error}")
            return
        criteria = data.get("criteria")
        if not isinstance(criteria, list) or not criteria:
            self.block("rubric-format", "rubric.toml: no [[criteria]]")
            return
        names = []
        weights = []
        for index, item in enumerate(criteria, start=1):
            name = item.get("name", "")
            label = name or f"criterion {index}"
            names.append(name)
            if not re.fullmatch(r"[a-z][a-z0-9_]*", name or ""):
                self.block("rubric-format", f"rubric.toml: {label}: name must be snake_case")
            for field in ("description", "guidance"):
                if not str(item.get(field, "")).strip():
                    self.block("rubric-format", f"rubric.toml: {label}: empty {field}")
            weight = item.get("weight")
            if not isinstance(weight, int) or isinstance(weight, bool) or weight == 0:
                self.block("rubric-format", f"rubric.toml: {label}: weight must be a non-zero integer")
            else:
                weights.append(weight)
                if abs(weight) > 5:
                    self.block("rubric-balance", f"rubric.toml: {label}: weight {weight} is outside -5 to 5")
        for name in sorted({n for n in names if n and names.count(n) > 1}):
            self.block("rubric-format", f"rubric.toml: name used more than once: {name}")

        if not 6 <= len(criteria) <= 16:
            self.block("rubric-balance", f"rubric.toml: {len(criteria)} criteria, expected 6 to 16")
        if not any(w > 0 for w in weights):
            self.block("rubric-balance", "rubric.toml: no criterion with a positive weight")
        if sum(1 for w in weights if w < 0) < 2:
            self.block("rubric-balance", "rubric.toml: fewer than two criteria with a negative weight")
        if weights and len({abs(w) for w in weights}) < 2:
            self.block("rubric-balance", "rubric.toml: every weight has the same size, so nothing matters more than anything else")

    # git

    def check_stored_bytes(self):
        """Files under tasks/ are fixtures. Git must store them exactly as they are on disk."""
        try:
            proc = subprocess.run(
                ["git", "ls-files", "--eol", "--", "."],
                cwd=self.task, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
            )
        except OSError:
            return
        if proc.returncode != 0:
            return
        for line in proc.stdout.splitlines():
            info, _, name = line.partition("\t")
            fields = info.split()
            if len(fields) >= 2 and fields[0][2:] != fields[1][2:]:
                self.block("stored-bytes", f"{name}: git stores different line endings than the file has (check .gitattributes)")

    def run(self):
        self.check_files()
        self.check_config()
        self.check_instruction()
        self.check_test_script()
        self.check_test_file()
        self.check_images()
        self.check_sizes()
        self.check_controls()
        self.check_rubric()
        self.check_stored_bytes()
        return self.findings, self.waivers()

    def waivers(self):
        """rule id -> reason, for waivers that are well formed."""
        waived = {}
        for item in self.config.get("metadata", {}).get("waivers", []) or []:
            rule = str(item.get("rule", ""))
            reason = str(item.get("reason", "")).strip()
            if rule not in RULES:
                self.block("submission-notes", f"task.toml: waiver for unknown rule '{rule}'")
            elif not reason:
                self.block("submission-notes", f"task.toml: waiver for '{rule}' gives no reason")
            else:
                waived[rule] = reason
        return waived


def inspect(task, standard=STANDARD):
    """Return (blocking, warnings, waived) for one task folder."""
    import tomllib

    checker = Checker(Path(task).resolve(), standard, tomllib)
    findings, waivers = checker.run()
    findings = checker.findings
    blocking = [f for f in findings if f.level == BLOCK and f.rule not in waivers]
    warnings = [f for f in findings if f.level == WARN]
    waived = [f for f in findings if f.level == BLOCK and f.rule in waivers]
    for rule in sorted(set(waivers) - {f.rule for f in waived}):
        warnings.append(Finding(rule, WARN, f"task.toml: waiver for '{rule}' is not needed"))
    return blocking, warnings, waived


def validate(task, standard=STANDARD):
    """The blocking problems of one task, as text."""
    blocking, _, _ = inspect(task, standard)
    return [f.message for f in blocking]


def report(task, standard=STANDARD, out=print, indent="  "):
    """Print the findings of one task. Returns the number of blocking ones."""
    blocking, warnings, waived = inspect(task, standard)
    for finding in blocking:
        out(f"{indent}block   [{finding.rule}] {finding.message}")
    for finding in waived:
        out(f"{indent}waived  [{finding.rule}] {finding.message}")
    for finding in warnings:
        out(f"{indent}warn    [{finding.rule}] {finding.message}")
    return len(blocking)


def category_spread(tasks, tomllib):
    counts = Counter()
    for task in tasks:
        config, _ = load_toml(Path(task) / "task.toml", tomllib) if (Path(task) / "task.toml").exists() else (None, None)
        if config:
            counts[str(config.get("metadata", {}).get("category", ""))] += 1
    return counts


def main():
    ensure_python()
    import tomllib

    args = sys.argv[1:]
    if args == ["--rules"]:
        for rule, meaning in RULES.items():
            print(f"{rule:26} {meaning}")
        return
    tasks = [Path(a) for a in args if Path(a).is_dir()]
    if not tasks:
        sys.exit(__doc__.strip())

    total = 0
    for task in tasks:
        blocking, warnings, waived = inspect(task)
        total += len(blocking)
        status = "ok" if not blocking else f"{len(blocking)} blocking"
        extra = "".join(f", {len(group)} {label}" for group, label in ((warnings, "warning(s)"), (waived, "waived")) if group)
        print(f"{task.name}: {status}{extra}")
        report(task)

    counts = category_spread(tasks, tomllib)
    if len(tasks) >= 5:
        category, most = counts.most_common(1)[0]
        if most / len(tasks) > 0.4:
            print(f"\nwarn    [category] {most} of {len(tasks)} tasks are '{category}', the set is leaning on one area")
    sys.exit(1 if total else 0)


if __name__ == "__main__":
    main()
