#!/usr/bin/env python
"""Run one blinded judge batch in an empty directory outside the repository.

The judge receives only the batch file (task statement plus blinded patches) on stdin.
Its verdict is read from ./verdict.json in that directory, with the last-message file as
a fallback.

mcode exec does not exit on its own once the agent has finished (DEVIATIONS D6), so the
runner polls for the verdict file and stops the session as soon as that file is stable,
instead of waiting for the session timeout. A verdict that does not cover every patch id
in the batch is reported as incomplete.
"""
import argparse
import json
import re
import subprocess
import tempfile
import time
from pathlib import Path

AUDIT = Path(__file__).resolve().parent
JUDGE = AUDIT / "judge"
ARRAY = re.compile(r"\[.*\]", re.S)
PATCH_ID = re.compile(r"^===== PATCH (\S+) =====$", re.M)


def extract(text):
    found = ARRAY.search(text or "")
    if not found:
        return None
    try:
        return json.loads(found.group(0))
    except json.JSONDecodeError:
        return None


def seconds(text):
    match = re.fullmatch(r"(\d+)([smh]?)", text.strip())
    if not match:
        raise ValueError("timeout must look like 20m, 900s or 1h: %r" % text)
    scale = {"": 1, "s": 1, "m": 60, "h": 3600}[match.group(2)]
    return int(match.group(1)) * scale


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--batch", required=True)
    parser.add_argument("--timeout", default="20m")
    parser.add_argument("--grace", type=float, default=15.0)
    args = parser.parse_args()
    batch = Path(args.batch)
    expected = PATCH_ID.findall(batch.read_text())
    name = batch.stem
    workdir = Path(tempfile.mkdtemp(prefix="topo-judge-" + name + "-"))
    last_message = workdir / "last.txt"
    verdict_path = workdir / "verdict.json"
    log = JUDGE / (name + ".log")
    deadline = time.monotonic() + seconds(args.timeout)
    terminated, size, stable_since = False, None, None
    with batch.open() as stdin, log.open("w") as handle:
        proc = subprocess.Popen(
            ["mcode", "exec", "--cwd", str(workdir), "--permission", "full", "--no-ptc",
             "--input", "-", "--timeout", args.timeout, "--output-format", "json",
             "-o", str(last_message)],
            stdin=stdin, stdout=handle, stderr=subprocess.STDOUT, cwd=str(workdir),
        )
        while proc.poll() is None:
            if verdict_path.is_file():
                current = verdict_path.stat().st_size
                if current != size:
                    size, stable_since = current, time.monotonic()
                elif time.monotonic() - stable_since >= args.grace:
                    terminated = True
                    break
            if time.monotonic() > deadline:
                terminated = True
                break
            time.sleep(1.0)
        if terminated:
            proc.terminate()
            try:
                proc.wait(timeout=20)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=20)
    verdict, source = None, None
    if verdict_path.is_file():
        verdict, source = extract(verdict_path.read_text()), "verdict.json"
    if verdict is None and last_message.is_file():
        verdict, source = extract(last_message.read_text()), "last.txt"
    scored = {
        entry.get("id") for entry in (verdict or []) if isinstance(entry, dict)
    }
    missing = [anon for anon in expected if anon not in scored]
    (JUDGE / (name + ".verdict.json")).write_text(json.dumps({
        "batch": name,
        "workdir": str(workdir),
        "exit_code": proc.returncode,
        "terminated_after_verdict": terminated,
        "source": source,
        "expected_ids": expected,
        "missing_ids": missing,
        "complete": bool(verdict) and not missing,
        "verdict": verdict,
    }, indent=2) + chr(10))
    print(json.dumps({"batch": name, "exit": proc.returncode, "terminated": terminated,
                      "verdict": bool(verdict), "source": source, "missing": missing}))


if __name__ == "__main__":
    main()
