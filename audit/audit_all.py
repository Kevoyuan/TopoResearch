#!/usr/bin/env python
"""Run the leak audit for every cell whose transcript is known.

Reads the cell -> session mapping exactly as printed by find_sessions.py on stdin and
runs leak_audit.py once per cell, so no session path is ever typed by hand.
"""
import json
import subprocess
import sys
from pathlib import Path

AUDIT = Path(__file__).resolve().parent


def main():
    payload = json.loads(sys.stdin.read())
    mapping = payload.get("mapping", payload)
    only = None
    if "--only" in sys.argv:
        only = set(sys.argv[sys.argv.index("--only") + 1:])
    results = {}
    for cell_id, directories in sorted(mapping.items()):
        if only and cell_id not in only:
            continue
        if len(directories) != 1:
            results[cell_id] = {"skipped": "no unique transcript", "dirs": directories}
            continue
        out = AUDIT / "results" / (cell_id + ".leak.json")
        proc = subprocess.run(
            [sys.executable, str(AUDIT / "leak_audit.py"), "--cell", cell_id,
             "--session-dir", directories[0], "--out", str(out)],
            capture_output=True, text=True,
        )
        results[cell_id] = proc.stdout.strip() or proc.stderr.strip()[-300:]
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
