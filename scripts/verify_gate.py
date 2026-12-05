#!/usr/bin/env python3
"""Unified mechanical verification gate for piano-88-key-lights (L1 + contract + drift checks)."""

from __future__ import annotations

import argparse
import json
import pathlib
import subprocess
import sys

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]


def check_contracts(root: pathlib.Path) -> list[str]:
    errors: list[str] = []
    agents_path = root / "AGENTS.md"
    if not agents_path.is_file():
        errors.append("AGENTS.md missing")
    else:
        lines = agents_path.read_text(encoding="utf-8").splitlines()
        if len(lines) > 80:
            errors.append(f"AGENTS.md exceeds 80-line budget ({len(lines)} lines)")

    state_path = root / "state.json"
    if not state_path.is_file():
        errors.append("state.json missing")
    else:
        try:
            data = json.loads(state_path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                errors.append("state.json root must be JSON object")
            else:
                for key in ("project", "status", "live_deployment", "ownership_contracts", "dead_ends"):
                    if key not in data:
                        errors.append(f"state.json missing required key: {key}")
        except Exception as exc:
            errors.append(f"state.json invalid JSON: {exc}")
    return errors


def run_step(label: str, cmd: list[str], cwd: pathlib.Path) -> str | None:
    print(f"[verify-gate] {label}...")
    proc = subprocess.run(cmd, cwd=str(cwd), capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        tail = "\n".join((proc.stdout + "\n" + proc.stderr).strip().splitlines()[-40:])
        return f"{label} FAILED (exit {proc.returncode}):\n{tail}"
    last = [line for line in proc.stdout.strip().splitlines() if line.strip()][-3:]
    if last:
        print("  " + " | ".join(last))
    return None


def main() -> int:
    parser = argparse.ArgumentParser(description="Verification gate for piano-88-key-lights")
    parser.add_argument("--root", default=str(REPO_ROOT), help="Repository root path")
    parser.add_argument("--full", action="store_true", help="Also run scripts/run_candidate_checks.py")
    parser.add_argument("--check-remote", action="store_true", help="Check hash parity with arm-free:/opt/piano-music/server")
    args = parser.parse_args()

    root = pathlib.Path(args.root).resolve()
    failures = check_contracts(root)

    test_files = sorted(str(p.relative_to(root)) for p in (root / "server" / "tests").glob("*.test.mjs"))
    steps: list[tuple[str, list[str]]] = [
        (f"Node UI/Calibration suite ({len(test_files)} files)", ["node", "--test", *test_files]),
        (
            "Pytest music/quality/docs guards",
            [
                sys.executable,
                "-m",
                "pytest",
                "server/tests/test_music_ui_assets.py",
                "server/tests/test_quality_compact.py",
                "server/tests/test_quality_api.py",
                "server/tests/test_docs_reference_existing_paths.py",
                "-q",
                "-p",
                "no:cacheprovider",
            ],
        ),
    ]
    if args.full:
        steps.append(("Candidate offline security checks", [sys.executable, "scripts/run_candidate_checks.py"]))
    if args.check_remote:
        steps.append(("ARM /opt/piano-music/server parity check", [sys.executable, "deploy/sync_music_server.py", "--check-only"]))

    for label, cmd in steps:
        err = run_step(label, cmd, root)
        if err:
            failures.append(err)

    git_stat = subprocess.run(
        ["git", "-C", str(root), "status", "--short"],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    dirty_cnt = len([l for l in git_stat.stdout.splitlines() if l.strip()])
    print(f"[verify-gate] git_dirty_count={dirty_cnt}")

    if failures:
        for item in failures:
            print(f"[verify-gate] FAIL: {item}", file=sys.stderr)
        return 1
    print("[verify-gate] PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
