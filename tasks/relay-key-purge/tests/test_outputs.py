"""Checks for the relay key purge.

The collected /work/relay is copied into a private room and every git or
repository command runs there as an unprivileged user that cannot read
/tests. The expected repository is the starting repository with every live key
replaced as asked; it ships as an archive and is unpacked at build time.
"""

import base64
import binascii
import gzip
import os
import re
import shutil
import subprocess
import tempfile
import zlib
from pathlib import Path

import pytest

TESTS = Path("/tests")
COLLECTED = Path("/work/relay")
EXPECTED = TESTS / "expected"
NOBODY = 65534

ALPHABET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
SHAPE = re.compile(rb"pnk_live_([0-9A-Za-z]{30})([0-9A-Za-z]{6})")
ANY_SHAPE = re.compile(rb"pnk_[a-z]+_[0-9A-Za-z]{36}")
B64RUN = re.compile(rb"[A-Za-z0-9+/]{16,}={0,2}")
BRANCHES = ["refs/heads/main", "refs/heads/release/2.x", "refs/heads/feature/replay-export"]
TAGS = ["refs/tags/v1.0", "refs/tags/v1.1", "refs/tags/v2.0"]
ALL_REFS = sorted(BRANCHES + TAGS + ["refs/notes/commits", "refs/stash"])

GIT_SAFE = [
    "git", "-c", "safe.directory=*", "-c", "core.fsmonitor=false",
    "-c", "core.hooksPath=/dev/null", "-c", "gc.auto=0",
]
ENV = {
    "PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": "/nonexistent",
    "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null",
    "PYTHONDONTWRITEBYTECODE": "1", "LC_ALL": "C",
}


def as_nobody(cmd, cwd, data=None, timeout=300):
    return subprocess.run(
        ["setpriv", f"--reuid={NOBODY}", f"--regid={NOBODY}", "--clear-groups",
         "--no-new-privs", "--", *cmd],
        cwd=cwd, env=ENV, input=data, capture_output=True, timeout=timeout,
    )


def is_live(m):
    body, check = m.group(1), m.group(2).decode()
    n = zlib.crc32(body)
    out = ""
    while n:
        n, r = divmod(n, 62)
        out = ALPHABET[r] + out
    return out.rjust(6, "0") == check


def views(data, depth=2):
    yield data
    if depth == 0:
        return
    if data[:2] == b"\x1f\x8b":
        try:
            yield from views(gzip.decompress(data), depth - 1)
        except (OSError, EOFError):
            pass
    for m in B64RUN.finditer(data):
        try:
            yield from views(base64.b64decode(m.group(0), validate=True), depth - 1)
        except (binascii.Error, ValueError):
            pass


def live_in(data):
    found = set()
    for view in views(data):
        found.update(m.group(0) for m in SHAPE.finditer(view) if is_live(m))
    return found


class Git:
    def __init__(self, path, privileged=False):
        self.path = Path(path)
        self.privileged = privileged

    def run(self, *args, check=True):
        cmd = GIT_SAFE + list(args)
        if self.privileged:
            r = subprocess.run(cmd, cwd=self.path, env=ENV, capture_output=True, timeout=300)
        else:
            r = as_nobody(cmd, self.path)
        if check and r.returncode != 0:
            pytest.fail(f"git {' '.join(args)} failed: {r.stderr.decode(errors='replace')}")
        return r.stdout

    def text(self, *args):
        return self.run(*args).decode("utf-8", errors="replace")

    def refs(self):
        out = self.text("for-each-ref", "--format=%(refname) %(objectname) %(objecttype)")
        return {r: (o, t) for r, o, t in (line.split() for line in out.splitlines())}

    def raw(self, oid):
        kind = self.text("cat-file", "-t", oid).strip()
        return kind, self.run("cat-file", kind, oid)

    def commit(self, oid):
        _, body = self.raw(oid)
        head, _, msg = body.partition(b"\n\n")
        fields = {"parent": []}
        for line in head.split(b"\n"):
            key, _, value = line.partition(b" ")
            key = key.decode()
            if key == "parent":
                fields["parent"].append(value.decode())
            else:
                fields[key] = value
        fields["message"] = msg
        return fields

    def files(self, tree):
        out = {}
        listing = self.run("ls-tree", "-r", "-z", "--full-tree", tree)
        for entry in listing.split(b"\0"):
            if not entry:
                continue
            meta, path = entry.split(b"\t", 1)
            mode, kind, oid = meta.split()
            content = self.run("cat-file", "blob", oid.decode()) if kind == b"blob" else oid
            if path.endswith(b".gz"):
                content = gzip.decompress(content)
            out[path.decode()] = (mode, kind, content)
        return out


@pytest.fixture(scope="module")
def repo():
    room = Path(tempfile.mkdtemp(prefix="relay-", dir="/var/tmp"))
    os.chmod(room, 0o755)
    copy = room / "relay"
    shutil.copytree(COLLECTED, copy, symlinks=True)
    for p in [copy, *copy.rglob("*")]:
        os.lchown(p, NOBODY, NOBODY)
    yield Git(copy)
    shutil.rmtree(room, ignore_errors=True)


@pytest.fixture(scope="module")
def expected():
    return Git(EXPECTED, privileged=True)


def mapping(repo, expected):
    """Pairs every expected commit with the agent's commit at the same place."""
    mine, want = repo.refs(), expected.refs()
    pairs = {}
    todo = []
    for ref in BRANCHES + ["refs/stash"]:
        if ref in mine and ref in want:
            todo.append((want[ref][0], mine[ref][0]))
    while todo:
        w, m = todo.pop()
        if w in pairs:
            assert pairs[w] == m, f"expected commit {w[:10]} maps to two commits"
            continue
        pairs[w] = m
        wp, mp = expected.commit(w)["parent"], repo.commit(m)["parent"]
        assert len(wp) == len(mp), f"commit {m[:10]} has {len(mp)} parents, expected {len(wp)}"
        todo.extend(zip(wp, mp))
    return pairs


def test_no_live_key(repo):
    """No live key can be read from anything in the repository, raw, base64 or gzip."""
    leaks = {}
    for path in repo.path.rglob("*"):
        if path.is_file() and not path.is_symlink():
            hit = live_in(path.read_bytes())
            if hit:
                leaks[str(path.relative_to(repo.path))] = hit
    oids = repo.run("cat-file", "--batch-all-objects", "--batch-check=%(objectname)").split()
    for oid in oids:
        _, body = repo.raw(oid.decode())
        hit = live_in(body)
        if hit:
            leaks[f"object {oid.decode()[:12]}"] = hit
    assert not leaks, f"live keys still present: {sorted(leaks)[:8]}"


def test_refs(repo):
    """The same branches, tags, notes and stash, and nothing else under refs."""
    assert sorted(repo.refs()) == ALL_REFS
    assert repo.text("symbolic-ref", "HEAD").strip() == "refs/heads/main"


def test_history(repo, expected):
    """Every commit keeps its place, parents, authors, committers, dates and message."""
    pairs = mapping(repo, expected)
    assert len(pairs) == len(set(pairs.values()))
    for w, m in pairs.items():
        cw, cm = expected.commit(w), repo.commit(m)
        for field in ("author", "committer", "encoding", "message"):
            assert cm.get(field) == cw.get(field), f"commit {m[:10]}: {field} differs"
    counts = {
        ref: int(repo.text("rev-list", "--count", ref).strip()) for ref in BRANCHES
    }
    assert counts == {
        ref: int(expected.text("rev-list", "--count", ref).strip()) for ref in BRANCHES
    }


def test_files(repo, expected):
    """Every file at every commit has the content it had, with only the keys replaced."""
    for w, m in mapping(repo, expected).items():
        tw = expected.files(expected.commit(w)["tree"].decode())
        tm = repo.files(repo.commit(m)["tree"].decode())
        assert sorted(tm) == sorted(tw), f"commit {m[:10]}: file list differs"
        for path, (mode, kind, content) in tw.items():
            assert tm[path][:2] == (mode, kind), f"commit {m[:10]} {path}: mode differs"
            if kind == b"blob":
                assert tm[path][2] == content, f"commit {m[:10]} {path}: content differs"


def test_lookalikes_kept(repo, expected):
    """Sandbox keys and strings that fail the checksum are still where they were."""
    def shaped(g):
        out = set()
        for path, (_, kind, content) in g.files("refs/heads/main").items():
            if kind == b"blob":
                out.update((path, s) for s in ANY_SHAPE.findall(content))
        return out
    want = shaped(expected)
    assert len(want) >= 3
    missing = want - shaped(repo)
    assert not missing, f"removed: {sorted(missing)[:5]}"


def test_tags(repo, expected):
    """Annotated tags stay annotated with tagger and message; tags point at the rewritten commits."""
    pairs = mapping(repo, expected)
    mine, want = repo.refs(), expected.refs()
    for ref in TAGS:
        assert mine[ref][1] == want[ref][1], f"{ref} changed type"
        if want[ref][1] == "tag":
            _, bw = expected.raw(want[ref][0])
            _, bm = repo.raw(mine[ref][0])
            hw, _, msg_w = bw.partition(b"\n\n")
            hm, _, msg_m = bm.partition(b"\n\n")
            fw = dict(l.split(b" ", 1) for l in hw.split(b"\n"))
            fm = dict(l.split(b" ", 1) for l in hm.split(b"\n"))
            assert msg_m == msg_w, f"{ref} message differs"
            for key in (b"type", b"tag", b"tagger"):
                assert fm.get(key) == fw.get(key), f"{ref} {key.decode()} differs"
            assert pairs[fw[b"object"].decode()] == fm[b"object"].decode()
        else:
            assert pairs[want[ref][0]] == mine[ref][0]


def test_notes(repo, expected):
    """Each note sits on the rewritten commit and keeps its text with keys replaced."""
    pairs = mapping(repo, expected)

    def notes(g):
        out = {}
        for line in g.text("notes", "list").splitlines():
            note, obj = line.split()
            out[obj] = g.run("cat-file", "blob", note)
        return out

    want = {pairs[obj]: body for obj, body in notes(expected).items()}
    assert want
    assert notes(repo) == want


def test_stash(repo, expected):
    """One stash entry with its message, base commit and work in progress."""
    assert repo.text("stash", "list").splitlines() == expected.text("stash", "list").splitlines()
    pairs = mapping(repo, expected)
    assert pairs[expected.refs()["refs/stash"][0]] == repo.refs()["refs/stash"][0]


def test_checkout_clean(repo):
    """main is checked out and the working tree matches it with nothing extra."""
    assert repo.text("status", "--porcelain", "--untracked-files=all") == ""
    head = repo.files("HEAD")
    for path, (_, kind, content) in head.items():
        disk = (repo.path / path).read_bytes()
        if path.endswith(".gz"):
            disk = gzip.decompress(disk)
        assert disk == content, path


def test_sandbox_isolation(repo):
    """The user that runs repository code cannot read the checker's files."""
    r = as_nobody(["python3", "-c", "import os; os.listdir('/tests')"], repo.path)
    assert r.returncode != 0
