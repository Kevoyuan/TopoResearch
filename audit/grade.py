#!/usr/bin/env python
"""Grade one replicate worktree: existing-suite gate + hidden probe suite."""
import argparse
import json
import os
import re
import subprocess
import time
from pathlib import Path

AUDIT = Path(__file__).resolve().parent
ROOT = AUDIT.parents[2]
PY = ROOT / ".venv" / "bin" / "python"
SUITE_TIMEOUT = 1800
PROBE_TIMEOUT = 1800
EXPECTED = {
    "t1": ["p1", "p2", "p3", "p4", "p5", "p6", "p7", "p8"],
    "t2": ["q1", "q2", "q3", "q4", "q5", "q6", "q7", "q8"],
}
SUITE_PROBE = {"t1": "p7", "t2": "q7"}


def child_env(worktree):
    env = os.environ.copy()
    env["TOPORESEARCH_ISOLATE"] = str(worktree)
    env["PYTHONPATH"] = str(AUDIT / "shim")
    return env


def run(cmd, cwd, env, timeout):
    started = time.monotonic()
    try:
        proc = subprocess.run(
            cmd, cwd=cwd, env=env, capture_output=True, text=True, timeout=timeout
        )
        return proc.returncode, proc.stdout, proc.stderr, time.monotonic() - started
    except subprocess.TimeoutExpired as exc:
        return (
            124,
            exc.stdout or "",
            "TIMEOUT after %ss" % timeout,
            time.monotonic() - started,
        )


def counts(text):
    def grab(pattern):
        found = re.search(pattern, text)
        return int(found.group(1)) if found else 0

    return grab(r"(\d+) passed"), grab(r"(\d+) failed"), grab(r"(\d+) error")


def probe_statuses(text):
    out = {}
    for status, name in re.findall(r"^(PASSED|FAILED|ERROR|SKIPPED)\s+(\S+)", text, re.M):
        found = re.match(r"test_([pq]\d+)_", name.split("::")[-1])
        if not found:
            continue
        key = found.group(1)
        out[key] = out.get(key, True) and (status == "PASSED")
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--worktree", required=True)
    ap.add_argument("--task", required=True, choices=("t1", "t2"))
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    wt = Path(args.worktree).resolve()
    env = child_env(wt)

    rc, out, err, secs = run(
        [str(PY), "-m", "pytest", "-q", "-p", "no:cacheprovider", "--tb=no", "tests"],
        wt, env, SUITE_TIMEOUT,
    )
    passed, failed, errors = counts(out + err)
    suite_ok = rc == 0 and failed == 0 and errors == 0 and passed > 0

    probe_file = AUDIT / "probes" / args.task / "test_probes.py"
    prc, pout, perr, psecs = run(
        [str(PY), "-m", "pytest", "-q", "-p", "no:cacheprovider", "--tb=short", "-rA",
         str(probe_file)],
        wt, env, PROBE_TIMEOUT,
    )
    statuses = probe_statuses(pout + perr)
    statuses[SUITE_PROBE[args.task]] = suite_ok

    expected = EXPECTED[args.task]
    probes = {pid: bool(statuses.get(pid, False)) for pid in expected}
    score = 100.0 * sum(probes.values()) / len(expected)

    result = dict(
        worktree=str(wt),
        task=args.task,
        suite=dict(returncode=rc, passed=passed, failed=failed, errors=errors,
                   seconds=round(secs, 1), ok=suite_ok),
        probe_run=dict(returncode=prc, seconds=round(psecs, 1)),
        probes=probes,
        probe_score=round(score, 2),
        suite_tail=(out + err)[-1500:],
        probe_tail=(pout + perr)[-2500:],
    )
    Path(args.out).write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(dict(task=args.task, probe_score=result["probe_score"],
                          probes=probes, suite_ok=suite_ok)))


if __name__ == "__main__":
    main()
