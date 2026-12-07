import json
from pathlib import Path
import time
from unittest.mock import patch

import pytest

from toporesearch.baselines import PARAMETRIC_SEARCH_SOURCE
from toporesearch.comparison import compare, replay_comparison
from toporesearch.engine import PACKAGE, episode
from toporesearch.problems import CASES
from toporesearch.sandbox import (
    SandboxPolicy,
    build_docker_command,
    check_docker_available,
    invoke_sandboxed,
)


def test_sandbox_policy_validation():
    p = SandboxPolicy(mode="docker", image="custom:1.0")
    assert p.mode == "docker"
    with pytest.raises(ValueError, match="unsupported sandbox mode"):
        SandboxPolicy(mode="invalid")
    with pytest.raises(ValueError, match="non-empty"):
        SandboxPolicy(mode="docker", image=" ")
    with pytest.raises(ValueError, match="pids_limit"):
        SandboxPolicy(pids_limit=0)


def test_docker_command_hardening_and_isolation(tmp_path):
    work = tmp_path / "work"
    work.mkdir()
    design = work / "design.py"
    design.write_text("def propose_design(r): return {'mask': []}\n")
    worker = PACKAGE / "worker.py"

    cmd = build_docker_command(work, worker, SandboxPolicy(mode="docker"))
    joined = " ".join(cmd)
    for flag in (
        "--rm",
        "--network=none",
        "--read-only",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges:true",
        "--user 65534:65534",
        "--pids-limit 64",
        "--memory",
        "--cpus",
        ":/workspace/design.py:ro",
        ":/opt/runner/worker.py:ro",
    ):
        assert flag in joined
    # Protected FEM/problem/engine sources must never be mounted into the sandbox
    for forbidden in ("fem.py", "problems.py", "engine.py", "cross_solver.py", "strategies.py"):
        assert forbidden not in joined

    helper_cmd = build_docker_command(
        work, worker, SandboxPolicy(mode="docker", allow_strategies_helper=True)
    )
    helper_joined = " ".join(helper_cmd)
    assert "strategies.py:/opt/toporesearch/strategies.py:ro" in helper_joined
    for forbidden in ("fem.py", "problems.py", "engine.py", "cross_solver.py"):
        assert forbidden not in helper_joined


def test_docker_sandbox_fails_closed_when_daemon_unavailable(tmp_path):
    work = tmp_path / "work"
    work.mkdir()
    (work / "design.py").write_text("def propose_design(r): return {'mask': []}\n")
    policy = SandboxPolicy(mode="docker")

    with patch("toporesearch.sandbox.shutil.which", return_value=None):
        ok, reason = check_docker_available()
        assert not ok
        assert "not found" in reason
        with pytest.raises(RuntimeError, match="fail-closed"):
            invoke_sandboxed(work, PACKAGE / "worker.py", time.monotonic() + 5, b"{}", policy)


def test_episode_with_mocked_docker_sandbox(tmp_path):
    policy = SandboxPolicy(mode="docker", image="toporesearch-sandbox:test")
    captured_cmds = []

    def fake_invoke(cmd, work, deadline, data, extra_env=()):
        captured_cmds.append((cmd, extra_env))
        # Delegate to local isolated worker only inside this mocked test to verify wiring
        from toporesearch.engine import invoke
        import sys

        return invoke([sys.executable, "-I", str(PACKAGE / "worker.py")], work, deadline, data)

    with patch("toporesearch.sandbox.check_docker_available", return_value=(True, "27.0")), patch(
        "toporesearch.sandbox.invoke", side_effect=fake_invoke
    ):
        best, trace = episode(
            CASES["cantilever_2d"],
            11,
            2,
            PARAMETRIC_SEARCH_SOURCE,
            tmp_path / "ep",
            time.monotonic() + 30,
            sandbox=policy,
        )
    assert best is not None
    assert len(trace) == 2
    assert all(r["worker_seconds"] > 0 and r["seconds"] > 0 for r in trace)
    assert len(captured_cmds) == 2
    cmd, extra_env = captured_cmds[0]
    assert cmd[0] == "docker"
    assert "--network=none" in cmd
    assert extra_env == ()


def test_docker_frozen_comparison_preserves_sandbox_policy_on_replay(tmp_path):
    frozen = tmp_path / "frozen"
    policy = SandboxPolicy(mode="docker", image="toporesearch-sandbox:test", allow_strategies_helper=True)
    with patch("toporesearch.comparison.suite_cases", return_value={"tiny": CASES["cantilever_2d"]}):
        cfg = compare(
            frozen,
            suite="development",
            mode="fem",
            budget=1,
            proposal_cap=2,
            seeds=(11,),
            freeze_only=True,
            sandbox=policy,
        )
        assert cfg["sandbox_policy"]["mode"] == "docker"
        manifest = frozen / "config.json"
        with pytest.raises(ValueError, match="cannot override frozen sandbox mode"):
            replay_comparison(tmp_path / "out1", manifest, sandbox=SandboxPolicy(mode="process"))
        with patch("toporesearch.sandbox.check_docker_available", return_value=(False, "no daemon")):
            with pytest.raises(RuntimeError, match="fail-closed"):
                replay_comparison(tmp_path / "out2", manifest)


def test_cli_rejects_sandbox_image_without_docker(tmp_path, capsys):
    from toporesearch.cli import main as cli_main

    with pytest.raises(SystemExit):
        cli_main(["compare", "--sandbox-image", "custom:img", "--out", str(tmp_path / "c1")])
    err = capsys.readouterr().err
    assert "--sandbox-image requires --sandbox docker" in err

    with pytest.raises(SystemExit):
        cli_main([
            "compare",
            "--sandbox",
            "process",
            "--sandbox-image",
            "custom:img",
            "--out",
            str(tmp_path / "c2"),
        ])
    err2 = capsys.readouterr().err
    assert "--sandbox-image requires --sandbox docker" in err2

    fake_manifest = tmp_path / "config.json"
    fake_manifest.write_text("{}")
    with pytest.raises(SystemExit):
        cli_main([
            "compare",
            "--manifest",
            str(fake_manifest),
            "--sandbox-image",
            "custom:img",
            "--out",
            str(tmp_path / "c3"),
        ])
    err3 = capsys.readouterr().err
    assert "--sandbox-image requires --sandbox docker" in err3
