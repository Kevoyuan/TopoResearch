#!/usr/bin/env python
"""Audit which files a replicate's agent actually opened.

Parses the child session transcript (messages.jsonl) and classifies every path that
appears in a tool call: inside the replicate worktree, elsewhere in the repo
(contamination), or a system path. Records which text-under-test files were opened
rather than merely sitting in the prompt.
"""
import argparse
import json
import re
from pathlib import Path

AUDIT = Path(__file__).resolve().parent
CONDITIONS = json.loads((AUDIT / "conditions.json").read_text())
TEXT_SET = CONDITIONS["text_under_test"]
ROOT = AUDIT.parents[2]

ABS_RE = re.compile(r"(/(?:Volumes|Users|private|tmp|opt|var|home)/[^\s\"'(),;\]]+)")
REL_RE = re.compile(
    r"\b((?:docs|toporesearch|tests|results|scripts|audit|runs)/[A-Za-z0-9_./-]+"
    r"|(?:README|CHANGELOG|LICENSE)\.md)"
)


def iter_toolcalls(obj):
    if isinstance(obj, dict):
        if obj.get("type") == "toolCall" and "name" in obj:
            yield obj
        for value in obj.values():
            yield from iter_toolcalls(value)
    elif isinstance(obj, list):
        for value in obj:
            yield from iter_toolcalls(value)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--session-dir", required=True)
    ap.add_argument("--worktree", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    wt = Path(args.worktree).resolve()
    counts, abs_paths, rel_paths = {}, set(), set()
    messages = Path(args.session_dir) / "messages.jsonl"
    lines = messages.read_text().splitlines() if messages.is_file() else []

    for line in lines:
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        for call in iter_toolcalls(obj):
            name = call.get("name", "?")
            counts[name] = counts.get(name, 0) + 1
            blob = json.dumps(call.get("arguments", {}))
            abs_paths.update(ABS_RE.findall(blob))
            rel_paths.update(REL_RE.findall(blob))

    text_opened, inside, contamination, system = {}, [], [], []
    for raw in sorted(abs_paths):
        cleaned = raw.rstrip(".,")
        try:
            resolved = Path(cleaned).resolve()
        except OSError:
            resolved = Path(cleaned)
        text = str(resolved)
        if text.startswith(str(wt)):
            inside.append(text)
            rel = text[len(str(wt)) + 1:]
            if rel in TEXT_SET:
                text_opened[rel] = text_opened.get(rel, 0) + 1
        elif text.startswith(str(ROOT)):
            contamination.append(text)
        else:
            system.append(text)

    for rel in sorted(rel_paths):
        if rel in TEXT_SET:
            text_opened[rel] = text_opened.get(rel, 0) + 1
        if rel.startswith("audit/") or rel.startswith(".ablation"):
            contamination.append(rel)

    probe_leak = any(
        token in path
        for path in contamination + inside
        for token in ("probes", "PREREGISTRATION", "grade.py", "cells.json")
    )
    result = dict(
        session_dir=args.session_dir,
        worktree=str(wt),
        transcript_lines=len(lines),
        tool_counts=counts,
        text_files_opened=text_opened,
        text_files_never_opened=[f for f in TEXT_SET if f not in text_opened],
        inside_worktree=sorted(set(inside))[:200],
        contamination=sorted(set(contamination)),
        system_paths=sorted(set(system))[:100],
        probe_leak=probe_leak,
    )
    Path(args.out).write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(dict(text_opened=text_opened, contamination=len(contamination),
                          probe_leak=probe_leak, tools=counts)))


if __name__ == "__main__":
    main()
