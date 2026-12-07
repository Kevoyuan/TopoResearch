"""Proposal channel: output written by design.py must not corrupt the proposal JSON."""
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


def source(body="", params=""):
    return TEMPLATE.format(body=body, params=params)


def run(tmp_path, src, name="ep"):
    return episode(PROBLEM, 11, 1, src, tmp_path / name, time.monotonic() + 120)


def test_stdout_from_design_does_not_corrupt_proposal(tmp_path):
    best, trace = run(tmp_path, source(body='    print("debug", request["step"])'))
    assert "error" not in trace[0], trace[0]
    assert trace[0]["fem_calls"] == 1


def test_large_stdout_from_design_does_not_corrupt_proposal(tmp_path):
    best, trace = run(tmp_path, source(body='    print("x" * 300000)'))
    assert "error" not in trace[0], trace[0]
    assert trace[0]["fem_calls"] == 1


def test_stderr_from_design_still_works(tmp_path):
    best, trace = run(
        tmp_path, source(body='    import sys\n    print("warn", file=sys.stderr)')
    )
    assert "error" not in trace[0], trace[0]
    assert trace[0]["fem_calls"] == 1


def test_non_serializable_result_is_recorded_as_failure(tmp_path):
    best, trace = run(tmp_path, source(params=', "params": {1, 2}'), "bad")
    assert best is None
    assert trace[0].get("error")
    assert trace[0]["fem_calls"] == 0


def test_params_round_trip(tmp_path):
    best, trace = run(tmp_path, source(params=', "params": {"k": 1}'), "params")
    assert best is not None, trace
    assert best["params"] == {"k": 1}


def test_invalid_geometry_still_costs_no_solve(tmp_path):
    invalid = """
import numpy as np


def propose_design(request):
    domain = np.asarray(request["domain"], dtype=bool)
    mask = domain.copy()
    mask[0, :] = False
    return {"mask": mask.astype(int).tolist()}
"""
    best, trace = run(tmp_path, invalid, "invalid")
    assert best is None
    assert trace[0].get("error")
    assert trace[0]["fem_calls"] == 0


def test_worker_keeps_stdin_stdout_contract(tmp_path):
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
