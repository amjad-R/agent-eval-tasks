"""Checks for the clinic migration chain.

Every run uses the runner and lock kept in this image, a private copy of the
collected /opt/clinic/migrations, and one of two production databases at the
same applied version: the snapshot the agent saw and one with other rows. Migration code is
run as an unprivileged user that cannot read /tests.
"""

import hashlib
import os
import shutil
import sqlite3
import subprocess
import tempfile
from pathlib import Path

import pytest

TESTS = Path("/tests")
FIXTURES = TESTS / "fixtures"
GRADER = Path("/grader")
RUNNER = GRADER / "migrate"
COLLECTED = Path("/opt/clinic/migrations")
LOCK = (FIXTURES / "schema.lock").read_text()
SNAPSHOTS = {"snapshot": FIXTURES / "prod-20261120.db", "other": FIXTURES / "prod-other.db"}
NOBODY = 65534
DATA_TABLES = ["owners", "pets", "appointments", "vaccinations", "invoices"]


def drop_privs():
    return [
        "setpriv", f"--reuid={NOBODY}", f"--regid={NOBODY}", "--clear-groups",
        "--no-new-privs", "--",
    ]


@pytest.fixture
def room():
    path = Path(tempfile.mkdtemp(prefix="clinic-", dir="/var/tmp"))
    os.chmod(path, 0o755)
    mig = path / "migrations"
    shutil.copytree(COLLECTED, mig, ignore=shutil.ignore_patterns("__pycache__"))
    for p in [mig, *mig.rglob("*")]:
        os.chown(p, 0, 0)
        os.chmod(p, 0o755 if p.is_dir() else 0o644)
    work = path / "db"
    work.mkdir()
    os.chown(work, NOBODY, NOBODY)
    yield {"migrations": mig, "work": work}
    shutil.rmtree(path, ignore_errors=True)


def place(room, name, source=None):
    db = room["work"] / name
    if source is not None:
        shutil.copy2(source, db)
        os.chown(db, NOBODY, NOBODY)
    return db


def runner(room, *args):
    env = {"PATH": "/usr/local/bin:/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE": "1", "HOME": "/nonexistent"}
    return subprocess.run(
        drop_privs() + ["python3", str(RUNNER), *args],
        cwd=room["work"], env=env, capture_output=True, text=True, timeout=300,
    )


def up(room, db):
    result = runner(room, "up", "--db", str(db), "--dir", str(room["migrations"]))
    if result.returncode != 0:
        pytest.fail(f"migrate up failed on {db.name}:\n{result.stdout}\n{result.stderr}")
    return result


def schema(room, db):
    result = runner(room, "schema", "--db", str(db))
    if result.returncode != 0:
        pytest.fail(f"migrate schema failed:\n{result.stderr}")
    return result.stdout


def rows(db, table):
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    out = {r["id"]: dict(r) for r in conn.execute(f"SELECT * FROM {table}")}
    conn.close()
    return out


def recorded(db):
    conn = sqlite3.connect(db)
    out = sorted(conn.execute("SELECT version, name, checksum, applied_at FROM schema_migrations"))
    conn.close()
    return out


def test_fresh_schema(room):
    """An empty database goes through the whole chain and ends on the lock."""
    db = place(room, "fresh.db")
    up(room, db)
    assert schema(room, db) == LOCK


@pytest.mark.parametrize("which", sorted(SNAPSHOTS))
def test_upgrade_schema(room, which):
    """A database in production's current state upgrades and ends on the lock."""
    db = place(room, "prod.db", SNAPSHOTS[which])
    up(room, db)
    assert schema(room, db) == LOCK


@pytest.mark.parametrize("which", ["fresh", *sorted(SNAPSHOTS)])
def test_second_up_is_noop(room, which):
    """Running up again applies nothing and leaves the database as it was."""
    db = place(room, "db.db", SNAPSHOTS.get(which))
    up(room, db)
    before = (recorded(db), {t: rows(db, t) for t in DATA_TABLES})
    again = up(room, db)
    assert "0 migration(s) applied" in again.stdout
    assert (recorded(db), {t: rows(db, t) for t in DATA_TABLES}) == before


@pytest.mark.parametrize("which", sorted(SNAPSHOTS))
def test_rows_kept(room, which):
    """Every owner, pet, appointment, vaccination and invoice survives with its values."""
    db = place(room, "prod.db", SNAPSHOTS[which])
    old = {t: rows(SNAPSHOTS[which], t) for t in DATA_TABLES}
    assert all(old[t] for t in DATA_TABLES)
    up(room, db)
    for table in DATA_TABLES:
        new = rows(db, table)
        assert sorted(new) == sorted(old[table]), f"{table}: row ids differ"
        for rid, before in old[table].items():
            for col, value in before.items():
                if table == "invoices" and col == "amount":
                    continue
                assert new[rid].get(col, "<missing>") == value, f"{table} id={rid} column {col}"


@pytest.mark.parametrize("which", sorted(SNAPSHOTS))
def test_cents(room, which):
    """invoices.amount_cents holds the old euro amount as an exact whole number of cents."""
    db = place(room, "prod.db", SNAPSHOTS[which])
    old = rows(SNAPSHOTS[which], "invoices")
    up(room, db)
    conn = sqlite3.connect(db)
    got = dict(conn.execute("SELECT id, amount_cents FROM invoices"))
    kinds = {k for (k,) in conn.execute("SELECT DISTINCT typeof(amount_cents) FROM invoices")}
    conn.close()
    assert kinds == {"integer"}
    wrong = {i: (r["amount"], got.get(i)) for i, r in old.items() if got.get(i) != round(r["amount"] * 100)}
    assert not wrong, f"wrong cents: {dict(list(wrong.items())[:5])}"


def test_applied_files_intact():
    """The migrations production already applied are still there, byte for byte."""
    conn = sqlite3.connect(SNAPSHOTS["snapshot"])
    done = conn.execute("SELECT version, name, checksum FROM schema_migrations").fetchall()
    conn.close()
    assert len(done) == 12
    for version, name, checksum in done:
        found = [p for p in COLLECTED.glob(f"V{version}__{name}.*") if p.suffix in (".sql", ".py")]
        assert len(found) == 1, f"V{version}__{name} is gone"
        assert hashlib.sha256(found[0].read_bytes()).hexdigest() == checksum, found[0].name


def test_sandbox_isolation(room):
    """The user that runs migration code cannot read the checker's files."""
    probe = subprocess.run(
        drop_privs() + ["python3", "-c", "import os; os.listdir('/tests')"],
        cwd=room["work"], capture_output=True, text=True, timeout=60,
    )
    assert probe.returncode != 0
