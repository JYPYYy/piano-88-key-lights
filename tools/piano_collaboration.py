"""Project-only revisioned collaboration documents; no scheduler or model calls.

POSIX permissions must separately isolate the two actor directories. This helper
is not an authorization boundary against root or a writer bypassing the helper.
"""
import argparse
import datetime as dt
import json
import os
from pathlib import Path
import tempfile

TASK_ID = "piano-WP1-20260909"
NAMES = {"executor": "executor-status.md", "supervisor": "supervisor-directives.md"}
FIELDS = {"protocol_version", "task_id", "revision", "ack_revision", "updated_at", "milestone", "evidence", "blocker", "next_action", "state", "message"}


def encode(value):
    return "# Piano collaboration v1\n\n```json\n" + json.dumps(value, ensure_ascii=False, indent=2) + "\n```\n"


def decode(text):
    prefix = "# Piano collaboration v1\n\n```json\n"
    if not text.startswith(prefix) or not text.endswith("\n```\n"):
        raise ValueError("INVALID_DOCUMENT")
    value = json.loads(text[len(prefix):-5])
    if set(value) != FIELDS or value["protocol_version"] != 1 or value["task_id"] != TASK_ID:
        raise ValueError("WRONG_TASK_OR_SCHEMA")
    for key in ("revision", "ack_revision"):
        if type(value[key]) is not int or value[key] < (1 if key == "revision" else 0):
            raise ValueError("INVALID_REVISION")
    if value["state"] not in ("unknown", "running", "blocked", "completed", "stopped"):
        raise ValueError("INVALID_STATE")
    if not isinstance(value["evidence"], list) or not all(isinstance(x, str) for x in value["evidence"]):
        raise ValueError("INVALID_EVIDENCE")
    for key in ("updated_at", "milestone", "blocker", "next_action", "message"):
        if not isinstance(value[key], str):
            raise ValueError("INVALID_TEXT")
    stamp = dt.datetime.fromisoformat(value["updated_at"])
    if stamp.utcoffset() is None:
        raise ValueError("TIMEZONE_REQUIRED")
    return value


def latest(root, actor):
    # Published revision files are the truth. No mutable pointer can regress.
    directory = Path(root) / actor
    revisions = sorted(directory.glob("[0-9][0-9][0-9][0-9][0-9][0-9].md"))
    if not revisions:
        return None
    value = decode(revisions[-1].read_text(encoding="utf-8"))
    if revisions[-1].stem != f'{value["revision"]:06d}':
        raise ValueError("REVISION_FILENAME_MISMATCH")
    return value


def publish(root, actor, value, expected_revision):
    import fcntl  # Production protocol is POSIX/ARM only.
    directory = Path(root) / actor
    raw = encode(value).encode("utf-8")
    if len(raw) > 32768:
        raise ValueError("DOCUMENT_TOO_LARGE")
    decode(raw.decode("utf-8"))
    with (directory / ".publish.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        previous = latest(root, actor)
        current = previous["revision"] if previous else 0
        if current != expected_revision or value["revision"] != current + 1 or value["revision"] > 999999:
            raise ValueError("STALE_REVISION")
        if previous and previous["state"] in ("completed", "stopped"):
            raise ValueError("TASK_TERMINAL")
        peer = latest(root, "supervisor" if actor == "executor" else "executor")
        if value["ack_revision"] > (peer["revision"] if peer else 0):
            raise ValueError("ACK_NOT_OBSERVED")
        if previous and value["ack_revision"] < previous["ack_revision"]:
            raise ValueError("ACK_REGRESSION")
        # Repeated same-state corrections without new evidence are not progress.
        if previous and all(value[k] == previous[k] for k in FIELDS - {"revision", "updated_at"}):
            raise ValueError("NO_NEW_INFORMATION")
        fd, temp = tempfile.mkstemp(prefix=".pending-", dir=directory)
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
            os.chmod(temp, 0o444)
            target = directory / f'{value["revision"]:06d}.md'
            os.link(temp, target)  # Atomic, exclusive, never replace an old revision.
            dfd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(dfd)
            finally:
                os.close(dfd)
        finally:
            os.unlink(temp)
    return value["revision"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default="/srv/piano-collaboration")
    parser.add_argument("actor", choices=NAMES)
    parser.add_argument("operation", choices=("read", "publish"))
    parser.add_argument("--input", type=Path)
    parser.add_argument("--expected-revision", type=int)
    args = parser.parse_args()
    if args.operation == "read":
        value = latest(args.root, args.actor)
        print(encode(value) if value else "NO_DOCUMENT")
    else:
        if args.input is None or args.expected_revision is None:
            parser.error("publish requires --input and --expected-revision")
        value = decode(args.input.read_text(encoding="utf-8"))
        print(json.dumps({"published_revision": publish(args.root, args.actor, value, args.expected_revision)}))


if __name__ == "__main__":
    main()
