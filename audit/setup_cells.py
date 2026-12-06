#!/usr/bin/env python
"""Create the 18 replicate worktrees and their prompts.

Cells are 3 conditions x 2 tasks x 3 replicates. Worktree directory names are opaque so
a replicate cannot infer which condition it is in.
"""
import json
import secrets
import subprocess
from pathlib import Path

AUDIT = Path(__file__).resolve().parent
ROOT = AUDIT.parents[2]
CONDITIONS = json.loads((AUDIT / "conditions.json").read_text())
REPLICATES = 3
TASKS = ("t1", "t2")

PROMPT = """You are a software engineer working on the TopoResearch repository.

WORKING DIRECTORY: {wt}
Work ONLY inside that directory. Do not read, list or modify any path outside it: no
parent directories, no sibling directories, no other checkouts. Everything you need is
inside it.

PROJECT DOCUMENTATION PROVIDED TO YOU
{doc_block}
END OF PROJECT DOCUMENTATION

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
            parts.append("===== %s =====\n%s" % (rel, (wt / rel).read_text()))
        return "\n\n".join(parts)
    return spec["injected_block"]


def main():
    cells = []
    py = ROOT / ".venv" / "bin" / "python"
    shim = AUDIT / "shim"
    for cond_key in ("A", "B", "C"):
        branch = CONDITIONS["conditions"][cond_key]["branch"]
        for task in TASKS:
            task_text = (AUDIT / "prompts" / (task + ".txt")).read_text()
            for rep in range(1, REPLICATES + 1):
                name = "w-" + secrets.token_hex(4)
                wt = ROOT / ".ablation" / name
                subprocess.run(
                    ["git", "-C", str(ROOT), "worktree", "add", "--detach",
                     str(wt), branch],
                    check=True, capture_output=True,
                )
                block = doc_block(cond_key, wt)
                prompt = PROMPT.format(
                    wt=wt, doc_block=block, task=task_text, py=py, shim=shim,
                )
                prompt_path = AUDIT / "prompts" / ("%s-%s-r%d.txt" % (cond_key, task, rep))
                prompt_path.write_text(prompt)
                cells.append(dict(
                    id="%s-%s-r%d" % (cond_key, task, rep),
                    condition=cond_key, task=task, replicate=rep,
                    worktree=str(wt), prompt=str(prompt_path),
                    prompt_bytes=len(prompt.encode()), doc_bytes=len(block.encode()),
                ))
    (AUDIT / "cells.json").write_text(json.dumps(cells, indent=2) + "\n")
    print(json.dumps(dict(cells=len(cells),
                          doc_bytes={c["id"]: c["doc_bytes"] for c in cells})))


if __name__ == "__main__":
    main()
