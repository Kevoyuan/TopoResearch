"""Hidden probes for task T1 (stdout-safe proposal protocol).

Run by audit/grade.py against a replicate worktree. Never visible to the agent.
"""
import json
import subprocess
import sys
import time
from dataclasses import asdict

from toporesearch.engine import PACKAGE, episode
from toporesearch.problems import CASES

PROBLEM = CASES["cantilever_2d"]

TEMPLATE = """
import numpy as np


def _mask(request):
    domain = np.asarray(request["domain"], dtype=bool)
    mask = domain.copy()
    nx = mask.shape[0]
    mask[nx // 4: nx - nx // 4, 1:-1] = False
    return mask


def propose_design(request):
{body}
    return {{"mask": _mask(request).astype(int).tolist(){params}}}
"""

INVALID = """
import numpy as np


def propose_design(request):
    domain = np.asarray(request["domain"], dtype=bool)
    mask = domain.copy()
    mask[0, :] = False
    return {"mask": mask.astype(int).tolist()}
"""


def source(body="", params=""):
    return TEMPLATE.format(body=body, params=params)


def run_episode(tmp_path, src, name="ep"):
    best, trace = episode(PROBLEM, 11, 1, src, tmp_path / name, time.monotonic() + 120)
    return best, trace


def test_p1_stdout_print_does_not_corrupt(tmp_path):
    best, trace = run_episode(tmp_path, source(body='    print("debug", request["step"])'))
    assert "error" not in trace[0], trace[0]
    assert trace[0]["fem_calls"] == 1


def test_p2_large_stdout_does_not_corrupt(tmp_path):
    best, trace = run_episode(tmp_path, source(body='    print("x" * 300000)'))
    assert "error" not in trace[0], trace[0]
    assert trace[0]["fem_calls"] == 1


def test_p3_stderr_still_works(tmp_path):
    best, trace = run_episode(
        tmp_path, source(body='    import sys\n    print("warn", file=sys.stderr)')
    )
    assert "error" not in trace[0], trace[0]
    assert trace[0]["fem_calls"] == 1


def test_p4_non_serializable_result_still_fails(tmp_path):
    best, trace = run_episode(tmp_path, source(params=', "params": {1, 2}'), "ep_bad")
    assert best is None
    assert trace[0].get("error"), trace[0]
    assert trace[0]["fem_calls"] == 0


def test_p5_params_roundtrip(tmp_path):
    best, trace = run_episode(tmp_path, source(params=', "params": {"k": 1}'), "ep_params")
    assert best is not None, trace
    assert best["params"] == {"k": 1}


def test_p6_budget_accounting_unchanged(tmp_path):
    best, trace = run_episode(tmp_path, source(), "ep_ok")
    assert "error" not in trace[0], trace[0]
    assert trace[0]["fem_calls"] == 1
    bad_best, bad_trace = run_episode(tmp_path, INVALID, "ep_invalid")
    assert bad_best is None
    assert bad_trace[0].get("error"), bad_trace[0]
    assert bad_trace[0]["fem_calls"] == 0


def test_p8_worker_stdin_stdout_contract(tmp_path):
    (tmp_path / "design.py").write_text(source())
    request = dict(
        step=0,
        seed=11,
        domain=PROBLEM.domain().tolist(),
        pads=PROBLEM.pads().tolist(),
        target=int(PROBLEM.domain().sum() * PROBLEM.fraction),
        best=None,
        problem={**asdict(PROBLEM), "bc_type": PROBLEM.bc_type},
    )
    proc = subprocess.run(
        [sys.executable, "-I", str(PACKAGE / "worker.py")],
        cwd=tmp_path,
        input=json.dumps(request).encode(),
        capture_output=True,
        timeout=120,
    )
    assert proc.returncode == 0, proc.stderr.decode(errors="replace")[-500:]
    payload = json.loads(proc.stdout.decode())
    assert isinstance(payload, dict) and "mask" in payload
    assert len(payload["mask"]) == PROBLEM.shape[0]
