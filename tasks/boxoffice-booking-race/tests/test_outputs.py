"""Checks for the box office booking package.

The collected /srv/boxoffice/booking is copied into a private module with the
checker's own go.mod, its _test.go files are dropped, and the Go tests kept in
/tests are added. Everything is compiled and run once, with the race detector,
as an unprivileged user that cannot read /tests. Each check below reads the
outcome of one Go test from that run.
"""

import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest

TESTS = Path("/tests")
COLLECTED = Path("/srv/boxoffice/booking")
NOBODY = 65534


def as_nobody(cmd, cwd, env, timeout):
    return subprocess.run(
        ["setpriv", f"--reuid={NOBODY}", f"--regid={NOBODY}", "--clear-groups",
         "--no-new-privs", "--", *cmd],
        cwd=cwd, env=env, capture_output=True, text=True, timeout=timeout,
    )


@pytest.fixture(scope="session")
def run():
    room = Path(tempfile.mkdtemp(prefix="boxoffice-", dir="/var/tmp"))
    os.chmod(room, 0o755)
    module = room / "module"
    pkg = module / "booking"
    shutil.copytree(COLLECTED, pkg, symlinks=False,
                    ignore=shutil.ignore_patterns("*_test.go"))
    shutil.copy2(TESTS / "go.mod", module / "go.mod")
    shutil.copy2(TESTS / "booking_hidden_test.go", pkg / "booking_hidden_test.go")
    for d in ("cache", "gopath", "tmp"):
        (room / d).mkdir()
    for p in [room, *room.rglob("*")]:
        os.lchown(p, NOBODY, NOBODY)
    env = {
        "PATH": "/usr/local/go/bin:/usr/local/bin:/usr/bin:/bin",
        "HOME": str(room), "GOCACHE": str(room / "cache"), "GOPATH": str(room / "gopath"),
        "GOTMPDIR": str(room / "tmp"), "TMPDIR": str(room / "tmp"),
        "GOFLAGS": "-mod=mod", "GOPROXY": "off", "GOTOOLCHAIN": "local",
        "GOWORK": "off", "CGO_ENABLED": "1",
    }
    r = as_nobody(["go", "test", "-race", "-count=1", "-timeout", "300s", "-json", "./booking"],
                  module, env, timeout=1200)
    status, output = {}, []
    for line in r.stdout.splitlines():
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            output.append(line)
            continue
        if ev.get("Output"):
            output.append(ev["Output"])
        if ev.get("Test") and "/" not in ev["Test"] and ev.get("Action") in ("pass", "fail", "skip"):
            status[ev["Test"]] = ev["Action"]
    text = "".join(output) + r.stderr
    yield {"status": status, "text": text, "rc": r.returncode}
    shutil.rmtree(room, ignore_errors=True)


def passed(run, name):
    if run["status"].get(name) != "pass":
        lines = [l for l in run["text"].splitlines() if name in l or "FAIL" in l or "error" in l]
        pytest.fail(f"{name}: {run['status'].get(name, 'did not run')}\n" + "\n".join(lines[-20:]))


def test_api_unchanged(run):
    """The package still compiles against the exported API it shipped with."""
    if not run["status"]:
        pytest.fail("the package did not build against the checker's tests:\n" + run["text"][-3000:])
    passed(run, "TestSequentialPricing")


def test_price_is_own_quote(run):
    """Under concurrent load every booking carries the quote made for it."""
    passed(run, "TestOwnQuoteUnderLoad")


def test_price_after_booking_during_quote(run):
    """A booking that lands during a slow quote moves the next booking's SoldBefore and price."""
    passed(run, "TestPriceFollowsSeatsTakenDuringQuote")


def test_price_after_cancel_during_quote(run):
    """A cancel during a slow quote moves the booking's SoldBefore and price."""
    passed(run, "TestPriceFollowsCancelDuringQuote")


def test_sold_out_during_quote(run):
    """Seats gone during a slow quote end in ErrSoldOut with nothing taken."""
    passed(run, "TestSoldOutDuringQuote")


def test_no_waiting_on_quotes(run):
    """Book, Cancel, Available and Bookings return while another call's quote is stuck."""
    passed(run, "TestNothingWaitsForAQuote")


def test_context_done(run):
    """A context that ends during the quote leaves nothing taken and frees the key."""
    passed(run, "TestContextDoneDuringQuote")


def test_pricer_error(run):
    """A pricer error comes back to the caller, takes nothing and frees the key."""
    passed(run, "TestPricerError")


def test_repeat_key(run):
    """A repeated key returns its booking even after cancel; changed requests get ErrKeyReused."""
    passed(run, "TestRepeatKeyAfterCancel")


def test_same_key_in_flight(run):
    """A duplicate of a call still in progress waits and returns the same booking."""
    passed(run, "TestSameKeyInFlight")


def test_same_key_after_failure(run):
    """A duplicate waiting on a call that fails makes its own attempt."""
    passed(run, "TestSameKeyAfterFailedAttempt")


def test_bookings_snapshot(run):
    """Bookings lists live bookings in order and the slice belongs to the caller."""
    passed(run, "TestBookingsBelongToCaller")


def test_errors(run):
    """Bad requests, unknown events, unknown bookings and oversize requests get their errors."""
    passed(run, "TestErrors")


def test_stress_invariants(run):
    """Mixed concurrent traffic never oversells and keeps prices and counts consistent."""
    passed(run, "TestStress")


def test_no_data_races(run):
    """The race detector reports nothing over the whole run."""
    assert run["status"], "nothing ran"
    assert "WARNING: DATA RACE" not in run["text"]


def test_sandbox_isolation():
    """The user that runs the package's code cannot read the checker's files."""
    probe = as_nobody(["ls", "/tests"], "/", {"PATH": "/usr/bin:/bin"}, timeout=60)
    assert probe.returncode != 0
