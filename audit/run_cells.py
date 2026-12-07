#!/usr/bin/env python
"""Run replicate cells with bounded parallelism.

Each cell is one fresh mcode exec session: the text under test is appended to the system
prompt, the user prompt is identical across conditions apart from the worktree path.
"""
import argparse
import json
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

AUDIT = Path(__file__).resolve().parent
CELLS = json.loads((AUDIT / "cell_inputs.json").read_text())
COMMITS = json.loads((AUDIT / "condition_commits.json").read_text())
RESULTS = AUDIT / "results"
LABEL = re.compile(r"ablation condition|condition [ABC]\b|ablation/[ABC]\b", re.I)


def git(worktree, *args):
    proc = subprocess.run(
        ["git", "-C", str(worktree), *args], capture_output=True, text=True
    )
    return proc.stdout


def head_message(worktree):
    return git(worktree, "log", "-1", "--format=%s%n%b", "HEAD")


def preflight(cell, commits=None):
    """Return the reasons this cell must not run.

    A replicate that can read its own condition from git metadata is not blinded, so the
    runner refuses to start on a worktree whose HEAD is not the sanitised condition commit.
    """
    commits = COMMITS if commits is None else commits
    expected = commits[cell["condition"]]["commit"]
    head = git(cell["worktree"], "rev-parse", "HEAD").strip()
    reasons = []
    if head != expected:
        reasons.append(
            "HEAD %s is not the %s condition commit %s"
            % (head or "?", cell["condition"], expected)
        )
    message = head_message(cell["worktree"])
    if LABEL.search(message):
        reasons.append(
            "HEAD commit message names a condition: %s"
            % message.strip().splitlines()[0][:80]
        )
    return reasons


def run_cell(cell):
    out = RESULTS / (cell["id"] + ".final.json")
    log = RESULTS / (cell["id"] + ".log")
    if out.is_file() or (RESULTS / (cell["id"] + ".exit")).is_file():
        return cell["id"], "skipped"
    reasons = preflight(cell)
    if reasons:
        (RESULTS / (cell["id"] + ".blocked")).write_text(
            json.dumps(reasons) + chr(10)
        )
        return cell["id"], "blocked: " + "; ".join(reasons)
    started = time.monotonic()
    with open(cell["user"]) as stdin, open(log, "w") as handle:
        proc = subprocess.run(
            [
                "mcode", "exec",
                "--cwd", cell["worktree"],
                "--prompt-mode", "coding",
                "--permission", "full",
                "--no-ptc",
                "--append-system-prompt-file", cell["system"],
                "--input", "-",
                "--timeout", "40m",
                "--output-format", "json",
                "-o", str(out),
            ],
            stdin=stdin, stdout=handle, stderr=subprocess.STDOUT,
            cwd=cell["worktree"],
        )
    (RESULTS / (cell["id"] + ".exit")).write_text(str(proc.returncode))
    return cell["id"], "exit=%d in %.0fs" % (proc.returncode, time.monotonic() - started)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--only", nargs="*", default=None)
    args = ap.parse_args()
    cells = [c for c in CELLS if not args.only or c["id"] in args.only]
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        for cell_id, status in pool.map(run_cell, cells):
            print(cell_id, status, flush=True)


if __name__ == "__main__":
    sys.exit(main())
