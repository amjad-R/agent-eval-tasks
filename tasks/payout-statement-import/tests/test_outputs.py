"""Checks for the payout statement importer.

The collected /opt/payouts is made read-only (owned by root) and the importer
is run in place, as an unprivileged user that cannot read /tests, on
statements kept here: newer statements from the same three sources, the
visible statements finance already checked, and statements that must be
refused. Output is compared line by line with what finance expects.
"""

import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest

TESTS = Path("/tests")
FIX = TESTS / "fixtures"
APP = Path("/opt/payouts")
NOBODY = 65534

ATLAS = ["atlas_202611_01.csv", "atlas_202611_02.csv"]
PAYSTREAM = ["paystream-settlement-2026-11-11.csv", "paystream-settlement-2026-11-18.csv"]
NORDKASSE = ["NK_20261106.txt", "NK_20261113.txt"]
CHECKED = ["atlas_202610_02.csv", "paystream-settlement-2026-10-28.csv", "NK_20261023.txt"]


@pytest.fixture(scope="session")
def room():
    for p in [APP, *APP.rglob("*")]:
        os.lchown(p, 0, 0)
        if not p.is_symlink():
            os.chmod(p, 0o755 if p.is_dir() else (os.stat(p).st_mode & 0o755) | 0o444)
    base = Path(tempfile.mkdtemp(prefix="payouts-", dir="/var/tmp"))
    os.chmod(base, 0o755)
    for sub in ("statements", "refused"):
        shutil.copytree(FIX / sub, base / sub)
    for p in [base, *base.rglob("*")]:
        os.lchown(p, NOBODY, NOBODY)
    yield base
    shutil.rmtree(base, ignore_errors=True)


def run(room, paths, tz="UTC"):
    env = {"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": str(room), "TZ": tz, "LANG": "C.UTF-8"}
    return subprocess.run(
        ["setpriv", f"--reuid={NOBODY}", f"--regid={NOBODY}", "--clear-groups", "--no-new-privs",
         "--", "node", str(APP / "import.js"), *[str(p) for p in paths]],
        cwd=room, env=env, capture_output=True, timeout=120,
    )


def expected(name):
    return [json.loads(l) for l in (FIX / "expected" / (name + ".jsonl")).read_text().splitlines()]


def parsed(result):
    assert result.returncode == 0, result.stderr.decode(errors="replace")[-1500:]
    lines = result.stdout.decode("utf-8").splitlines()
    out = [json.loads(l) for l in lines]
    for o in out:
        assert type(o.get("row")) is int and type(o.get("amount_minor")) is int, o
    return out


def check(room, names, tz="UTC"):
    for name in names:
        got = parsed(run(room, [room / "statements" / name], tz))
        want = expected(name)
        assert len(got) == len(want), f"{name}: {len(got)} lines, expected {len(want)}"
        for g, w in zip(got, want):
            assert g == w, f"{name} row {w['row']}:\n got  {g}\n want {w}"


def test_atlas(room):
    """Atlas statements: Windows-1252, decimal comma, debit and credit columns, day first."""
    check(room, ATLAS)


def test_paystream(room):
    """PayStream statements: BOM, quoted fields over several lines, brackets, mixed currencies."""
    check(room, PAYSTREAM)


def test_nordkasse(room):
    """Nordkasse statements: UTF-16, tabs, spaced thousands, trailing minus, decomposed names."""
    check(room, NORDKASSE)


def test_checked_statements(room):
    """The statements finance already checked come out exactly as checked."""
    check(room, CHECKED)


@pytest.mark.parametrize("tz", ["Pacific/Kiritimati", "Pacific/Pago_Pago", "America/St_Johns"])
def test_time_zone(room, tz):
    """Dates do not move with the time zone of the machine."""
    check(room, ATLAS + PAYSTREAM + NORDKASSE, tz)


def test_several_statements(room):
    """Several statements in one run come out in argument order, rows in statement order."""
    order = [NORDKASSE[1], ATLAS[0], PAYSTREAM[1], CHECKED[0], NORDKASSE[0]]
    got = parsed(run(room, [room / "statements" / n for n in order]))
    want = [l for n in order for l in expected(n)]
    assert got == want


@pytest.mark.parametrize("bad", ["atlas_202611_02.csv", "paystream-settlement-2026-11-18.csv",
                                 "NK_20261113.txt", "atlas-2026-11.csv"])
def test_refused(room, bad):
    """A statement off its trailer, with an unreadable row or with an unknown name is refused, and the run prints nothing."""
    for paths in ([room / "refused" / bad],
                  [room / "statements" / ATLAS[0], room / "refused" / bad, room / "statements" / NORDKASSE[0]]):
        r = run(room, paths)
        assert r.returncode == 1, f"exit status {r.returncode}"
        assert r.stdout == b"", "printed lines for a refused run"


def test_sandbox_isolation(room):
    """The user that runs the importer cannot read the checker's files."""
    r = subprocess.run(["setpriv", f"--reuid={NOBODY}", f"--regid={NOBODY}", "--clear-groups",
                        "--no-new-privs", "--", "ls", "/tests"], capture_output=True, timeout=60)
    assert r.returncode != 0
