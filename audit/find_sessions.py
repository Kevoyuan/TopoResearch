#!/usr/bin/env python
"""Map each replicate cell to the child transcript that ran it.

A transcript belongs to a cell only when its first user message contains that cell's
user prompt verbatim, it holds no run_code call (children run with --no-ptc) and it
mentions the cell worktree. Matching on the worktree name alone is not enough: the
parent session mentions every worktree.
"""
import argparse
import json
import re
from pathlib import Path

AUDIT = Path(__file__).resolve().parent
STORE = Path("/Users/kevinsyuan/.minimax/v2/sessions")
REMINDER = re.compile(r"<system-reminder>.*?</system-reminder>", re.S)


def first_user_text(path):
    for line in path.read_text(errors="replace").splitlines():
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        message = record.get("message", {})
        if message.get("role") != "user":
            continue
        content = message.get("content")
        texts = []
        if isinstance(content, str):
            texts.append(content)
        elif isinstance(content, list):
            texts.extend(
                block.get("text", "")
                for block in content
                if isinstance(block, dict) and block.get("type") == "text"
            )
        return REMINDER.sub("", " ".join(texts)).strip()
    return ""


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--cells", default=str(AUDIT / "cell_inputs.json"))
    args = parser.parse_args()

    cells = json.loads(Path(args.cells).read_text())
    index = []
    for transcript in sorted(STORE.rglob("messages.jsonl")):
        raw = transcript.read_text(errors="replace")
        if '"run_code"' in raw:
            continue
        index.append((transcript.parent, raw, first_user_text(transcript)))

    mapping = {}
    for cell in cells:
        prompt = Path(cell["user"]).read_text().strip()
        marker = Path(cell["worktree"]).name
        mapping[cell["id"]] = [
            str(directory)
            for directory, raw, first in index
            if prompt in first and marker in raw
        ]
    print(json.dumps({
        "cells": len(mapping),
        "missing": [key for key, value in mapping.items() if not value],
        "ambiguous": [key for key, value in mapping.items() if len(value) > 1],
        "mapping": mapping,
    }))


if __name__ == "__main__":
    main()
