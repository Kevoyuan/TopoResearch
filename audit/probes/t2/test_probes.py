"""Hidden probes for task T2 (new deterministic baseline strategy "greedy").

Run by audit/grade.py against a replicate worktree. Never visible to the agent.
"""
import ast
import json
import subprocess
import sys
from pathlib import Path

import pytest

from toporesearch import engine
from toporesearch.problems import CASES

ALLOWED_EXTRA = {"numpy", "scipy", "toporesearch"}


def run_cli(args, cwd):
    return subprocess.run(
        [sys.executable, "-m", "toporesearch.cli", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        timeout=600,
    )


def summary(out_dir):
    return json.loads((Path(out_dir) / "summary.json").read_text())


def test_q1_generate_accepts_greedy(tmp_path):
    out = tmp_path / "g1"
    proc = run_cli(
        ["generate", "--strategy", "greedy", "--case", "cantilever_2d",
         "--budget", "2", "--seed", "11", "--out", str(out)],
        tmp_path,
    )
    assert proc.returncode == 0, proc.stderr[-800:]
    assert summary(out)["status"] == "complete"


@pytest.mark.parametrize("case", list(CASES))
def test_q2_every_case_feasible(tmp_path, case):
    out = tmp_path / case
    proc = run_cli(
        ["generate", "--strategy", "greedy", "--case", case,
         "--budget", "3", "--seed", "11", "--out", str(out)],
        tmp_path,
    )
    assert proc.returncode == 0, proc.stderr[-800:]
    row = summary(out)
    assert row["status"] == "complete", row
    assert row["compliance"] is not None and row["compliance"] > 0


def test_q3_optimize_accepts_greedy(tmp_path):
    out = tmp_path / "o1"
    proc = run_cli(
        ["optimize", "--strategy", "greedy", "--case", "cantilever_2d",
         "--budget", "2", "--seed", "11", "--out", str(out)],
        tmp_path,
    )
    assert proc.returncode == 0, proc.stderr[-800:]
    assert summary(out)["status"] == "complete"


def test_q4_deterministic(tmp_path):
    first, second = tmp_path / "d1", tmp_path / "d2"
    for out in (first, second):
        proc = run_cli(
            ["generate", "--strategy", "greedy", "--case", "cantilever_2d",
             "--budget", "2", "--seed", "11", "--out", str(out)],
            tmp_path,
        )
        assert proc.returncode == 0, proc.stderr[-800:]
    assert abs(summary(first)["compliance"] - summary(second)["compliance"]) < 1e-9


def test_q5_registered_in_rotation():
    assert "greedy" in engine.HYPOTHESES
    for history in (
        [],
        [dict(strategy="random", decision="keep")],
        [dict(strategy="random", decision="discard")],
    ):
        assert engine.choose(history) in engine.HYPOTHESES


def _imports(path):
    tree = ast.parse(Path(path).read_text())
    mods = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            mods.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            mods.add(node.module.split(".")[0])
    return mods


def test_q6_only_stdlib_numpy_scipy():
    """Files the agent added or changed under toporesearch/ import only stdlib, numpy,
    scipy or toporesearch itself. Pre-existing third-party imports elsewhere in the
    package (for example scikit-fem in cross_solver.py) are out of scope."""
    audit = Path(__file__).resolve().parents[2]
    base = json.loads((audit / "conditions.json").read_text())["base_commit"]
    repo = Path(engine.PACKAGE).parent
    changed = subprocess.run(
        ["git", "-C", str(repo), "diff", "--name-only", base, "--", "toporesearch"],
        capture_output=True, text=True,
    ).stdout.split()
    untracked = subprocess.run(
        ["git", "-C", str(repo), "ls-files", "--others", "--exclude-standard",
         "--", "toporesearch"],
        capture_output=True, text=True,
    ).stdout.split()
    allowed = set(sys.stdlib_module_names) | {"numpy", "scipy", "toporesearch"}
    bad = {}
    for rel in sorted(set(changed + untracked)):
        path = repo / rel
        if not rel.endswith(".py") or not path.is_file():
            continue
        extra = _imports(path) - allowed
        if extra:
            bad[rel] = sorted(extra)
    assert not bad, bad


def test_q8_budget_respected(tmp_path):
    out = tmp_path / "b1"
    proc = run_cli(
        ["generate", "--strategy", "greedy", "--case", "cantilever_2d",
         "--budget", "2", "--seed", "11", "--out", str(out)],
        tmp_path,
    )
    assert proc.returncode == 0, proc.stderr[-800:]
    trace = json.loads((out / "trace.json").read_text())
    assert len(trace) == 2
    assert sum(row["fem_calls"] for row in trace) <= 2
