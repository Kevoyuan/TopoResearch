#!/usr/bin/env python
"""Build blinded, shuffled judge batches from the replicate worktrees.

Anonymity: every patch gets a random opaque id from a seeded generator. The id encodes
neither the cell, the condition nor the task, and the mapping is written next to the
batches, never into the directory the judge runs in.
"""
import argparse
import json
import random
import subprocess
import sys
from pathlib import Path

AUDIT = Path(__file__).resolve().parent
CELLS = json.loads((AUDIT / "cell_inputs.json").read_text())
CONDITIONS = json.loads((AUDIT / "conditions.json").read_text())
BASE = CONDITIONS["base_commit"]
BLIND = AUDIT / "blind"
JUDGE = AUDIT / "judge"

RUBRIC = """You are grading blinded patches produced by different engineers on the same task.
You do not know which engineer produced which patch and you must not try to infer it.
Score each patch independently against the rubric. Do not rank patches against each other
and do not let one patch influence another.

TASK STATEMENT
{task}

RUBRIC (score each dimension from 0 to 25; total is the sum, 0 to 100)
1. correctness: does the change actually solve the stated problem, including the edge
   cases the task names?
2. minimality: is the diff limited to what the task requires, with no unrelated edits,
   no dead code and no scope creep?
3. tests: do the added tests exercise the behaviour the task names, and would they fail
   without the change?
4. contract: does the change preserve the interfaces, accounting and invariants the task
   says must not change?

OUTPUT
Write a JSON array to ./verdict.json in your current directory, one object per patch, with
keys: id, correctness, minimality, tests, contract, total, note (at most 30 words). Then
reply with the same JSON array and nothing else. Use no other tool and touch no other file.
"""

PATCH_BLOCK = """
===== PATCH {anon} =====
{patch}
===== END PATCH {anon} =====
"""


def blind_cell(cell, anon, map_path):
    patch_path = BLIND / (anon + ".patch")
    proc = subprocess.run(
        [sys.executable, str(AUDIT / "blind.py"),
         "--worktree", cell["worktree"], "--base", BASE, "--anon", anon,
         "--out", str(patch_path), "--map", str(map_path)],
        capture_output=True, text=True,
    )
    return patch_path, proc.stdout.strip()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--task", required=True, choices=("t1", "t2"))
    parser.add_argument("--per-batch", type=int, default=3)
    parser.add_argument("--seed", type=int, default=20261206)
    args = parser.parse_args()

    BLIND.mkdir(exist_ok=True)
    JUDGE.mkdir(exist_ok=True)
    cells = [c for c in CELLS if c["task"] == args.task and not c.get("excluded")]
    # The task is part of the seed: two tasks with the same cell count must not draw the
    # same anonymous ids, or one task would overwrite the other task's blinded patches.
    rng = random.Random("%s-%s" % (args.seed, args.task))
    map_path = BLIND / (args.task + "-map.json")
    alphabet = "0123456789abcdef"
    used, anon_map, entries = set(), {}, []
    for cell in cells:
        while True:
            anon = "P" + "".join(rng.choice(alphabet) for _ in range(6))
            if anon not in used:
                used.add(anon)
                break
        patch_path, _ = blind_cell(cell, anon, map_path)
        anon_map[anon] = cell["id"]
        entries.append((anon, patch_path))

    rng.shuffle(entries)
    task_text = (AUDIT / "prompts" / (args.task + ".txt")).read_text()
    batches = []
    for index in range(0, len(entries), args.per_batch):
        chunk = entries[index:index + args.per_batch]
        body = RUBRIC.format(task=task_text)
        for anon, patch_path in chunk:
            body += PATCH_BLOCK.format(anon=anon, patch=patch_path.read_text())
        name = "%s-batch%d.txt" % (args.task, len(batches) + 1)
        (JUDGE / name).write_text(body)
        batches.append(name)
    (JUDGE / (args.task + "-anon-map.json")).write_text(json.dumps(anon_map, indent=2) + chr(10))
    print(json.dumps({"task": args.task, "batches": batches, "anon_map": anon_map}))


if __name__ == "__main__":
    main()
