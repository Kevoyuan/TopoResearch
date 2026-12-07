"""Policy enforcement: static design checks, runtime import guard, strict episodes."""
import json
import time

import pytest

from toporesearch import api_editor
from toporesearch.engine import episode
from toporesearch.policy import ProposalImportGuard, check_design_source
from toporesearch.problems import CASES

PROBLEM = CASES["cantilever_2d"]

CLEAN = """
import numpy as np


def propose_design(request):
    domain = np.asarray(request["domain"], dtype=bool)
    mask = domain.copy()
    nx = mask.shape[0]
    mask[nx // 4: nx - nx // 4, 1:-1] = False
    return {"mask": mask.astype(int).tolist()}
"""

VIOLATING = """
import numpy as np
import socket


def propose_design(request):
    domain = np.asarray(request["domain"], dtype=bool)
    return {"mask": domain.astype(int).tolist()}
"""

BYPASS = """
import sys

import numpy as np


def propose_design(request):
    sys.modules["builtins"].__import__("toporesearch.fem")
    domain = np.asarray(request["domain"], dtype=bool)
    return {"mask": domain.astype(int).tolist()}
"""

STRATEGIES_HELPER = """
from toporesearch.strategies import next_candidate


def propose_design(request):
    return next_candidate(request, "random")
"""

TEMPLATE = """import os
import numpy as np
{snippet}

def propose_design(request):
    return {{'mask': []}}
"""

VIOLATIONS = [
    ("import toporesearch", "protected package"),
    ("import toporesearch.fem", "protected module"),
    ("from toporesearch import fem", "protected name"),
    ("import subprocess", "forbidden module"),
    ("import socket", "forbidden module"),
    ("""
def helper():
    open('x')
""", "forbidden builtin"),
    ("""
def helper():
    eval('1')
""", "forbidden builtin"),
    ("""
def helper():
    os.system('ls')
""", "os.system"),
    ("""
def helper():
    np.load('x.npy')
""", "np.load"),
]


@pytest.mark.parametrize("snippet,needle", VIOLATIONS)
def test_static_check_flags_violations(snippet, needle):
    violations = check_design_source(TEMPLATE.format(snippet=snippet))
    assert any(needle in violation for violation in violations), violations


def test_static_check_accepts_clean_source():
    assert check_design_source(CLEAN) == []


def test_static_check_requires_propose_design():
    violations = check_design_source("import numpy as np")
    assert any("propose_design" in violation for violation in violations)


def test_static_check_reports_syntax_error():
    violations = check_design_source("def propose_design(request:")
    assert violations and violations[0].startswith("syntax error")


def test_strategies_helper_needs_explicit_permission():
    assert check_design_source(STRATEGIES_HELPER)
    assert check_design_source(STRATEGIES_HELPER, allow_strategies_helper=True) == []


def test_import_guard_decisions():
    guard = ProposalImportGuard()
    with pytest.raises(ImportError):
        guard.find_spec("toporesearch")
    with pytest.raises(ImportError):
        guard.find_spec("toporesearch.fem")
    with pytest.raises(ImportError):
        guard.find_spec("subprocess")
    assert guard.find_spec("numpy") is None
    helper = ProposalImportGuard(allow_strategies_helper=True)
    assert helper.find_spec("toporesearch") is None
    assert helper.find_spec("toporesearch.strategies") is None
    with pytest.raises(ImportError):
        helper.find_spec("toporesearch.engine")


def test_strict_episode_never_executes_violating_source(tmp_path):
    best, trace = episode(
        PROBLEM, 11, 2, VIOLATING, tmp_path / "ep", time.monotonic() + 60, strict=True
    )
    assert best is None
    assert len(trace) == 2
    assert all(row["fem_calls"] == 0 for row in trace)
    assert all("policy violation" in row.get("error", "") for row in trace)


def test_strict_episode_runs_clean_source(tmp_path):
    best, trace = episode(
        PROBLEM, 11, 1, CLEAN, tmp_path / "ep", time.monotonic() + 60, strict=True
    )
    assert "error" not in trace[0], trace[0]
    assert trace[0]["fem_calls"] == 1


def test_runtime_guard_blocks_obfuscated_import(tmp_path):
    best, trace = episode(
        PROBLEM, 11, 1, BYPASS, tmp_path / "ep", time.monotonic() + 60, strict=True
    )
    assert best is None
    assert trace[0]["fem_calls"] == 0
    assert "toporesearch.fem" in trace[0].get("error", "")


def test_api_editor_rejects_policy_violation(tmp_path, monkeypatch):
    for name in ("program.md", "design.py", "history.json", "evidence.json"):
        (tmp_path / name).write_text("{}")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        api_editor,
        "call_chat_api",
        lambda *a, **kw: json.dumps(
            {"hypothesis": "Bad", "design_py": VIOLATING}
        ),
    )
    assert api_editor.main(["--base-url", "http://localhost:11434/v1", "--model", "m"]) == 2
    assert (tmp_path / "design.py").read_text() == "{}"
