#!/bin/bash
set -euo pipefail

# Defect: only blobs and commit messages are scrubbed, tag messages pass through.
# Caught by: test_tags

cd /work/relay

# Works whether this runs as the repository's owner or as root.
export GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=safe.directory GIT_CONFIG_VALUE_0=/work/relay

python3 - <<'PY'
import base64
import binascii
import gzip
import io
import re
import subprocess
import sys

MASK = b"pnk_live_REDACTED"
SHAPE = re.compile(rb"pnk_live_[0-9A-Za-z]{36}")
B64RUN = re.compile(rb"[A-Za-z0-9+/]{16,}={0,2}")


def git(*args, data=None):
    return subprocess.run(["git", *args], input=data, check=True, capture_output=True).stdout


def views(blob):
    yield blob
    if blob[:2] == b"\x1f\x8b":
        try:
            yield gzip.decompress(blob)
        except OSError:
            pass
    for m in B64RUN.finditer(blob):
        try:
            yield base64.b64decode(m.group(0), validate=True)
        except (binascii.Error, ValueError):
            pass


# Every object git holds, reachable or not, plus the loose text files in .git.
chunks = []
for oid in git("cat-file", "--batch-all-objects", "--batch-check=%(objectname)").split():
    kind = git("cat-file", "-t", oid.decode()).strip().decode()
    chunks.append(git("cat-file", kind, oid.decode()))
for name in ("COMMIT_EDITMSG", "ORIG_HEAD", "FETCH_HEAD", "MERGE_MSG"):
    try:
        chunks.append(open(f".git/{name}", "rb").read())
    except FileNotFoundError:
        pass
candidates = set()
for chunk in chunks:
    for view in views(chunk):
        candidates.update(SHAPE.findall(view))

verdict = subprocess.run(
    ["pnk-token", "verify", *sorted(c.decode() for c in candidates)],
    capture_output=True, text=True,
).stdout
live = sorted(line.split(":")[0].encode() for line in verdict.splitlines() if line.endswith(": live"))
if not live:
    sys.exit("no live keys found")
print(f"{len(live)} live key(s), {len(candidates) - len(live)} lookalike(s) kept", file=sys.stderr)


def scrub_text(data):
    for k in live:
        data = data.replace(k, MASK)
    return data


def scrub_b64(data):
    def fix(m):
        run = m.group(0)
        try:
            raw = base64.b64decode(run, validate=True)
        except (binascii.Error, ValueError):
            return run
        clean = scrub(raw)
        return run if clean == raw else base64.b64encode(clean)
    return B64RUN.sub(fix, data)


def scrub(data):
    if data[:2] == b"\x1f\x8b":
        try:
            inner = gzip.decompress(data)
        except OSError:
            return scrub_b64(scrub_text(data))
        clean = scrub(inner)
        if clean == inner:
            return data
        buf = io.BytesIO()
        with gzip.GzipFile(fileobj=buf, mode="wb", mtime=0, filename="") as fh:
            fh.write(clean)
        return buf.getvalue()
    return scrub_b64(scrub_text(data))


# Old notes, keyed by the commit they annotate, before their ref is rewritten.
notes = []
try:
    listing = git("notes", "list").decode().split()
except subprocess.CalledProcessError:
    listing = []
for note, obj in zip(listing[::2], listing[1::2]):
    notes.append((obj, git("cat-file", "blob", note)))
stash_msgs = git("reflog", "show", "--format=%gs", "refs/stash").splitlines()

stream = git("fast-export", "--all", "--show-original-ids", "--signed-tags=strip",
             "--reencode=no", "--use-done-feature")
out = io.BytesIO()
pos = 0
kind = None
mark = None
marks_to_old = {}
while pos < len(stream):
    end = stream.index(b"\n", pos)
    line = stream[pos:end]
    pos = end + 1
    if line.startswith(b"data "):
        n = int(line[5:])
        payload = stream[pos:pos + n]
        pos += n
        payload = scrub(payload) if kind == b"blob" else (payload if kind == b"tag" else scrub_text(payload))
        out.write(b"data %d\n" % len(payload) + payload)
        continue
    word = line.split(b" ", 1)[0]
    if word in (b"blob", b"commit", b"tag", b"reset"):
        kind = word
        mark = None
    elif word == b"mark":
        mark = line.split(b" ", 1)[1]
    elif word == b"original-oid" and mark is not None:
        marks_to_old[mark] = line.split(b" ", 1)[1].decode()
    out.write(line + b"\n")

subprocess.run(["git", "fast-import", "--force", "--quiet", "--export-marks=.git/relay-marks"],
               input=out.getvalue(), check=True)
old_to_new = {}
with open(".git/relay-marks", "rb") as fh:
    for row in fh:
        m, new = row.split()
        if m in marks_to_old:
            old_to_new[marks_to_old[m]] = new.decode()

subprocess.run(["git", "update-ref", "-d", "refs/notes/commits"], check=False)
for obj, body in notes:
    blob = git("hash-object", "-w", "--stdin", data=scrub_text(body)).decode().strip()
    git("notes", "add", "-C", blob, old_to_new[obj])

new_stash = git("rev-parse", "refs/stash").decode().strip()
git("reflog", "expire", "--expire=now", "--expire-unreachable=now", "--all")
git("update-ref", "-d", "refs/stash")
git("stash", "store", "-m", scrub_text(stash_msgs[0]).decode(), new_stash)
PY

rm -f .git/relay-marks .git/ORIG_HEAD .git/FETCH_HEAD
if [ -f .git/COMMIT_EDITMSG ]; then
  python3 - <<'PY'
import re, subprocess
p = ".git/COMMIT_EDITMSG"
text = open(p, "rb").read()
keys = set(re.findall(rb"pnk_live_[0-9A-Za-z]{36}", text))
for k in keys:
    if subprocess.run(["pnk-token", "verify", k.decode()], capture_output=True, text=True).stdout.strip().endswith("live"):
        text = text.replace(k, b"pnk_live_REDACTED")
open(p, "wb").write(text)
PY
fi
git checkout -q -f main
git reset -q --hard main
git reflog expire --expire=now --expire-unreachable=now HEAD refs/heads/main refs/heads/release/2.x refs/heads/feature/replay-export
git gc -q --prune=now
