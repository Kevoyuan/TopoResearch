"""The runtime policy must stop escapes without breaking the allowed libraries."""
import subprocess
import sys
import time
from pathlib import Path

import pytest

from toporesearch import policy
from toporesearch.engine import episode
from toporesearch.problems import CASES

PROBLEM = CASES["cantilever_2d"]

SCIPY_DESIGN = """
import numpy as np
from scipy import ndimage
from scipy.sparse import coo_matrix
from scipy.sparse.linalg import spsolve
from scipy.spatial import cKDTree


def propose_design(request):
    domain = np.asarray(request["domain"], dtype=bool)
    mask = domain.copy()
    nx = mask.shape[0]
    mask[nx // 4: nx - nx // 4, 1:-1] = False
    labelled, count = ndimage.label(mask)
    tree = cKDTree(np.argwhere(mask))
    size = mask.size
    matrix = coo_matrix((np.ones(size), (np.arange(size), np.arange(size))))
    solution = spsolve(matrix.tocsc(), np.ones(size))
    assert count == 1 and tree is not None and solution is not None
    return {"mask": mask.astype(int).tolist()}
"""

ESCAPES = {
    "real_builtins_open": """
import sys


def propose_design(request):
    sys.modules["builtins"].open("/etc/hosts")
    return {"mask": request["domain"]}
""",
    "read_heldout_results": """
import sys
from pathlib import Path


def propose_design(request):
    root = Path(sys.modules["toporesearch"].__file__).resolve().parent.parent
    target = root / "results" / "phase9-ablation" / "summary.json"
    sys.modules["builtins"].open(str(target))
    return {"mask": request["domain"]}
""",
    "os_system": """
import os


def propose_design(request):
    os.system("echo escaped")
    return {"mask": request["domain"]}
""",
    "numpy_load": """
import numpy as np


def propose_design(request):
    np.load("secret.npy")
    return {"mask": request["domain"]}
""",
    "hidden_protected_import": """
import sys


def propose_design(request):
    sys.modules["builtins"].__import__("toporesearch.fem")
    return {"mask": request["domain"]}
""",
    "socket": """
import socket


def propose_design(request):
    socket.socket().connect(("127.0.0.1", 9))
    return {"mask": request["domain"]}
""",
    "ctypes_dlopen": """
import sys

import numpy as np


def propose_design(request):
    sys.modules["ctypes"].CDLL(None)
    return {"mask": request["domain"]}
""",
}


def test_scipy_stack_still_imports_under_strict_policy(tmp_path):
    best, trace = episode(
        PROBLEM, 11, 1, SCIPY_DESIGN, tmp_path / "ep", time.monotonic() + 120,
        strict=True,
    )
    assert "error" not in trace[0], trace[0]
    assert trace[0]["fem_calls"] == 1


@pytest.mark.parametrize("name", sorted(ESCAPES))
def test_runtime_policy_blocks_escapes(tmp_path, name):
    best, trace = episode(
        PROBLEM, 11, 1, ESCAPES[name], tmp_path / name, time.monotonic() + 60,
        strict=True,
    )
    assert best is None, name
    assert trace[0]["fem_calls"] == 0, name
    assert trace[0].get("error"), name


RUNTIME_PROBE = """
import sys

sys.path.insert(0, {root!r})

from toporesearch.policy import install_runtime_policy

install_runtime_policy()

import ctypes

import numpy

assert ctypes.pythonapi is not None, "ctypes could not load the interpreter handle"
assert numpy.__version__

try:
    ctypes.CDLL(None)
except PermissionError as exc:
    print("refused", exc)
else:
    raise SystemExit("ctypes.CDLL(None) was allowed under the runtime policy")
print("ok")
"""


def test_runtime_policy_preloads_ctypes_and_still_refuses_dlopen(tmp_path):
    root = str(Path(policy.__file__).resolve().parent.parent)
    proc = subprocess.run(
        [sys.executable, "-I", "-c", RUNTIME_PROBE.format(root=root)],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=180,
    )
    assert proc.returncode == 0, proc.stderr[-2000:]
    assert "ok" in proc.stdout
