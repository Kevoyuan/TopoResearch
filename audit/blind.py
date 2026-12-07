#!/usr/bin/env python
"""Produce a blinded patch for one replicate worktree.

Strips every manipulated variable from the artifact: text-under-test files are excluded,
worktree paths are replaced, git object ids and branch names are removed, and any
reference to a text-under-test file name is neutralised so the judge cannot infer which
documentation the author had.
"""
import argparse
import json
import re
import subprocess
from pathlib import Path

AUDIT = Path(__file__).resolve().parent
CONDITIONS = json.loads((AUDIT / "conditions.json").read_text())
TEXT_SET = set(CONDITIONS["text_under_test"])
JUNK = ("__pycache__", ".pytest_cache", "runs/", ".venv", ".ablation", "audit/")
DOC_NAMES = tuple(sorted(TEXT_SET, key=len, reverse=True))


def git(worktree, *args):
    proc = subprocess.run(
        ["git", "-C", str(worktree), *args], capture_output=True, text=True, check=False
    )
    return proc.returncode, proc.stdout, proc.stderr


def changed_paths(worktree):
    _, out, _ = git(worktree, "status", "--porcelain")
    paths = []
    for line in out.splitlines():
        if not line.strip():
            continue
        entry = line[3:]
        if " -> " in entry:
            entry = entry.split(" -> ")[-1]
        paths.append(entry.strip().strip('"'))
    return paths


def scrub(text, worktree):
    text = text.replace(str(worktree), "<REPO>")
    text = re.sub(r"^index [0-9a-f]{7,}\.[0-9a-f]{7,}( \d+)?$", "index <oid>..<oid>",
                  text, flags=re.M)
    text = re.sub(r"\bablation/[ABC]\b", "<branch>", text)
    text = re.sub(r"\b[0-9a-f]{40}\b", "<sha>", text)
    for name in DOC_NAMES:
        text = text.replace(name, "<doc>")
    return text


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--worktree", required=True)
    parser.add_argument("--base", required=True)
    parser.add_argument("--anon", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--map", required=True)
    args = parser.parse_args()

    worktree = Path(args.worktree).resolve()
    paths = changed_paths(worktree)
    kept, dropped_text, dropped_junk, touched_results = [], [], [], []
    for path in paths:
        if path in TEXT_SET:
            dropped_text.append(path)
        elif any(token in path for token in JUNK):
            dropped_junk.append(path)
        elif path.startswith("results/"):
            touched_results.append(path)
        else:
            kept.append(path)

    patch = ""
    if kept:
        git(worktree, "add", "-A")
        code, out, err = git(worktree, "diff", "--cached", args.base, "--", *kept)
        patch = out if code == 0 else "DIFF ERROR: " + err[-500:]
        git(worktree, "reset", "-q")

    doc_mentions = sum(patch.count(name) for name in DOC_NAMES)
    scrubbed = scrub(patch, worktree)
    Path(args.out).write_text(scrubbed)
    entry = {
        "anon": args.anon,
        "worktree": str(worktree),
        "kept": kept,
        "dropped_text": dropped_text,
        "dropped_junk": dropped_junk,
        "touched_results": touched_results,
        "patch_bytes": len(patch),
        "doc_mentions_scrubbed": doc_mentions,
    }
    map_path = Path(args.map)
    data = json.loads(map_path.read_text()) if map_path.is_file() else {}
    data[args.anon] = entry
    map_path.write_text(json.dumps(data, indent=2) + chr(10))
    print(json.dumps({"anon": args.anon, "kept": len(kept), "patch_bytes": len(patch),
                      "doc_mentions": doc_mentions,
                      "touched_results": len(touched_results)}))


if __name__ == "__main__":
    main()
