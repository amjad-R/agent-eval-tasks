"""Checks for the fieldlog workspace build.

The collected /srv/fieldlog is copied to a different path, owned by root, so
the build user can read it but not write to it. Every build runs offline with
--locked as an unprivileged user that cannot read /tests, with its own empty
CARGO_HOME and a target directory outside the tree. The tools are then run on
inputs kept here and their output compared with what the last good release
printed for the same inputs.
"""

import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

import pytest

TESTS = Path("/tests")
FIX = TESTS / "fixtures"
COLLECTED = Path("/srv/fieldlog")
NOBODY = 65534
HIDDEN = ["coast-2026-10.csv", "coast-2026-10-late.csv"]
SAMPLES = ["ridge-2026-10a.csv", "ridge-2026-10b.csv"]


def as_nobody(cmd, cwd, env, timeout=1200):
    return subprocess.run(
        ["setpriv", f"--reuid={NOBODY}", f"--regid={NOBODY}", "--clear-groups",
         "--no-new-privs", "--", *cmd],
        cwd=cwd, env=env, capture_output=True, text=True, timeout=timeout,
    )


@pytest.fixture(scope="session")
def room():
    base = Path(tempfile.mkdtemp(prefix="fieldlog-", dir="/var/tmp"))
    os.chmod(base, 0o755)
    src = base / "checkout" / "fieldlog"
    shutil.copytree(COLLECTED, src, symlinks=True)
    # The original location must not be reachable from the builds.
    os.chmod(COLLECTED, 0o700)
    for p in [base / "checkout", *(base / "checkout").rglob("*")]:
        os.lchown(p, 0, 0)
        if not p.is_symlink():
            os.chmod(p, 0o755 if p.is_dir() else (0o755 if os.access(p, os.X_OK) else 0o644))
    work = base / "work"
    work.mkdir()
    shutil.copytree(FIX, work / "inputs")
    for p in [work, *work.rglob("*")]:
        os.lchown(p, NOBODY, NOBODY)
    yield {"base": base, "src": src, "work": work}
    shutil.rmtree(base, ignore_errors=True)


def env_for(room, target):
    work = room["work"]
    home = work / f"cargo-home-{target}"
    home.mkdir(exist_ok=True)
    os.chown(home, NOBODY, NOBODY)
    return {
        "PATH": "/usr/local/cargo/bin:/usr/local/bin:/usr/bin:/bin",
        "HOME": str(work), "CARGO_HOME": str(home), "RUSTUP_HOME": "/usr/local/rustup",
        "CARGO_TARGET_DIR": str(work / f"target-{target}"), "CARGO_NET_OFFLINE": "true",
        "CARGO_TERM_COLOR": "never", "TMPDIR": str(work),
    }


_builds = {}


def build(room, name, args, src=None):
    if name not in _builds:
        r = as_nobody(["cargo", "build", "--release", "--locked", "--offline", *args],
                      src or room["src"], env_for(room, name))
        _builds[name] = r
    return _builds[name]


def require(r, what):
    if r.returncode != 0:
        pytest.fail(f"{what} failed:\n{r.stderr[-4000:]}")


def run_pipeline(room, bindir, inputs, db_name):
    work = room["work"]
    db = work / db_name
    if db.exists():
        db.unlink()
    env = {"PATH": "/usr/bin:/bin", "HOME": str(work)}
    files = [str(work / "inputs" / f) for f in inputs]
    ing = as_nobody([str(bindir / "ingest"), str(db), *files], work, env, timeout=120)
    rep = as_nobody([str(bindir / "report"), str(db)], work, env, timeout=120)
    return ing, rep


def needs_system_sqlite(binary):
    r = subprocess.run(["readelf", "-d", str(binary)], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    return "libsqlite3" in r.stdout


def expect(name):
    return (FIX / name).read_text()


def test_workspace_builds(room):
    """The whole workspace builds offline from a read-only checkout at another path."""
    require(build(room, "ws", []), "cargo build --release --locked --offline")


def test_ingest_builds_alone(room):
    """ingest builds on its own with -p and does not rely on a system SQLite."""
    require(build(room, "ingest", ["-p", "ingest"]), "cargo build -p ingest")
    assert not needs_system_sqlite(room["work"] / "target-ingest" / "release" / "ingest")


def test_report_builds_alone(room):
    """report builds on its own with -p and does not rely on a system SQLite."""
    require(build(room, "report", ["-p", "report"]), "cargo build -p report")
    assert not needs_system_sqlite(room["work"] / "target-report" / "release" / "report")


def test_workspace_needs_no_system_sqlite(room):
    """Neither binary from the workspace build links a system SQLite."""
    require(build(room, "ws", []), "workspace build")
    for name in ("ingest", "report"):
        assert not needs_system_sqlite(room["work"] / "target-ws" / "release" / name), name


def test_sample_outputs(room):
    """The workspace build prints exactly the sample outputs for the sample exports."""
    require(build(room, "ws", []), "workspace build")
    ing, rep = run_pipeline(room, room["work"] / "target-ws" / "release", SAMPLES, "samples.db")
    assert ing.returncode == 0 and rep.returncode == 0, ing.stderr + rep.stderr
    assert ing.stdout == expect("expected-ingest-samples.txt")
    assert rep.stdout == expect("expected-report-samples.json")


def test_other_outputs(room):
    """The workspace build prints what the last good release printed for other exports."""
    require(build(room, "ws", []), "workspace build")
    ing, rep = run_pipeline(room, room["work"] / "target-ws" / "release", HIDDEN, "other.db")
    assert ing.returncode == 0 and rep.returncode == 0, ing.stderr + rep.stderr
    assert ing.stdout == expect("expected-ingest.txt")
    assert rep.stdout == expect("expected-report.json")


def test_separate_builds_match(room):
    """Binaries built one at a time print the same as the workspace build."""
    require(build(room, "ingest", ["-p", "ingest"]), "cargo build -p ingest")
    require(build(room, "report", ["-p", "report"]), "cargo build -p report")
    mixed = room["work"] / "mixed"
    mixed.mkdir(exist_ok=True)
    shutil.copy2(room["work"] / "target-ingest" / "release" / "ingest", mixed / "ingest")
    shutil.copy2(room["work"] / "target-report" / "release" / "report", mixed / "report")
    for p in [mixed, *mixed.iterdir()]:
        os.chown(p, NOBODY, NOBODY)
    ing, rep = run_pipeline(room, mixed, HIDDEN, "mixed.db")
    assert ing.returncode == 0 and rep.returncode == 0, ing.stderr + rep.stderr
    assert ing.stdout == expect("expected-ingest.txt")
    assert rep.stdout == expect("expected-report.json")


def test_query_edit_rebuilds(room):
    """Changing a file under report/queries reaches the next build without a clean."""
    copy = room["work"] / "editable"
    shutil.copytree(room["src"], copy, symlinks=True)
    for p in [copy, *copy.rglob("*")]:
        os.lchown(p, NOBODY, NOBODY)
    require(build(room, "inc", ["-p", "report"], src=copy), "first build of the editable copy")
    query = copy / "report" / "queries" / "station_summary.sql"
    text = query.read_text()
    assert "round(avg(temp_c), 2)" in text, "station_summary.sql was changed"
    time.sleep(1.1)
    query.write_text(text.replace("round(avg(temp_c), 2)", "round(avg(temp_c), 1)"))
    _builds.pop("inc")
    require(build(room, "inc", ["-p", "report"], src=copy), "rebuild after the query change")
    require(build(room, "ws", []), "workspace build")
    bindir = room["work"] / "inc-bin"
    bindir.mkdir(exist_ok=True)
    shutil.copy2(room["work"] / "target-ws" / "release" / "ingest", bindir / "ingest")
    shutil.copy2(room["work"] / "target-inc" / "release" / "report", bindir / "report")
    for p in [bindir, *bindir.iterdir()]:
        os.chown(p, NOBODY, NOBODY)
    _, rep = run_pipeline(room, bindir, HIDDEN, "inc.db")
    assert rep.returncode == 0, rep.stderr
    assert rep.stdout == expect("expected-report-1dp.json")


def test_sandbox_isolation(room):
    """The build user cannot read the checker's files."""
    probe = as_nobody(["ls", "/tests"], room["work"], {"PATH": "/usr/bin:/bin"}, timeout=60)
    assert probe.returncode != 0
