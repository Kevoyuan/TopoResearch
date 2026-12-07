"""The runtime policy must stop escapes without breaking the allowed libraries."""
import time

import pytest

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
