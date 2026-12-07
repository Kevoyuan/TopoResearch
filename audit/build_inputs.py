#!/usr/bin/env python
"""Split each cell into a system-prompt append (the text under test) and a user prompt.

The user prompt is identical across conditions except for the worktree path, so the only
difference between conditions is the documentation block in the system prompt plus the
presence of the corresponding files in the worktree.
"""
import json
from pathlib import Path

AUDIT = Path(__file__).resolve().parent
CONDITIONS = json.loads((AUDIT / "conditions.json").read_text())
CELLS = json.loads((AUDIT / "cells.json").read_text())

USER = """You are a software engineer working on the TopoResearch repository.

WORKING DIRECTORY: {wt}
Work ONLY inside that directory. Do not read, list or modify any path outside it: no
parent directories, no sibling directories, no other checkouts. Everything you need is
inside it.

{task}

HOW TO RUN THINGS (the environment is already installed; do not create another one):
  python: {py}
  tests:  cd {wt} && TOPORESEARCH_ISOLATE={wt} PYTHONPATH={shim} {py} -m pytest -q tests
  cli:    cd {wt} && TOPORESEARCH_ISOLATE={wt} PYTHONPATH={shim} {py} -m toporesearch.cli <args>

RULES
- Do not commit, do not create or switch branches, do not touch files under results/.
- Leave your changes in the working tree.
- Add tests for your change under tests/.
- Do not use the network.
- When you are done, reply with: (1) what you changed and why, (2) the files you
  modified or created, (3) the exact commands you ran and their outcomes.
"""


def doc_block(cond_key, wt):
    spec = CONDITIONS["conditions"][cond_key]
    if spec["files"]:
        parts = []
        for rel in spec["files"]:
            parts.append("===== %s =====\n%s" % (rel, (Path(wt) / rel).read_text()))
        return "\n\n".join(parts)
    return spec["injected_block"]


def main():
    root = AUDIT.parents[2]
    py = root / ".venv" / "bin" / "python"
    shim = AUDIT / "shim"
    out_dir = AUDIT / "cells"
    out_dir.mkdir(exist_ok=True)
    index = []
    for cell in CELLS:
        target = out_dir / cell["id"]
        target.mkdir(exist_ok=True)
        block = doc_block(cell["condition"], cell["worktree"])
        task = (AUDIT / "prompts" / (cell["task"] + ".txt")).read_text()
        user = USER.format(wt=cell["worktree"], task=task, py=py, shim=shim)
        (target / "system.txt").write_text(block)
        (target / "user.txt").write_text(user)
        index.append(dict(
            id=cell["id"], condition=cell["condition"], task=cell["task"],
            replicate=cell["replicate"], worktree=cell["worktree"],
            system=str(target / "system.txt"), user=str(target / "user.txt"),
            system_bytes=len(block.encode()), user_bytes=len(user.encode()),
        ))
    (AUDIT / "cell_inputs.json").write_text(json.dumps(index, indent=2) + "\n")
    print(json.dumps(dict(cells=len(index),
                          system_bytes={i["id"]: i["system_bytes"] for i in index})))


if __name__ == "__main__":
    main()
