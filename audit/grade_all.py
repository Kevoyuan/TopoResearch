#!/usr/bin/env python
"""Grade every cell that has no grade yet, with bounded parallelism."""
import argparse
import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

AUDIT = Path(__file__).resolve().parent
CELLS = json.loads((AUDIT / "cell_inputs.json").read_text())
RESULTS = AUDIT / "results"


def grade(cell):
    out = RESULTS / (cell["id"] + ".grade.json")
    if out.is_file():
        return cell["id"], "skipped"
    proc = subprocess.run(
        [sys.executable, str(AUDIT / "grade.py"), "--worktree", cell["worktree"],
         "--task", cell["task"], "--out", str(out)],
        capture_output=True, text=True,
    )
    return cell["id"], (proc.stdout.strip() or proc.stderr.strip()[-300:])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--jobs", type=int, default=3)
    parser.add_argument("--only", nargs="*", default=None)
    args = parser.parse_args()
    cells = [
        cell for cell in CELLS
        if not cell.get("excluded") and (not args.only or cell["id"] in args.only)
    ]
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        for cell_id, status in pool.map(grade, cells):
            print(cell_id, status, flush=True)


if __name__ == "__main__":
    main()
