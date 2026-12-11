import json
from pathlib import Path

import pytest

from toporesearch import agent_cli
from toporesearch.engine import fingerprints, strategy_source


def test_capabilities(capsys):
    assert agent_cli.main(["capabilities"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["schema_version"] == "1.0"
    assert "cantilever_3d" in data["cases"]
    assert "hybrid" in data["strategies"]
    assert data["scope"]["manufacturing_certification"] is False


def fake_episode(problem, seed, budget, source, folder, deadline, **kwargs):
    folder.mkdir()
    trace = [{"fem_calls": 1, "feasible": True}]
    (folder / "trace.json").write_text(json.dumps(trace))
    (folder / "best.json").write_text(json.dumps({"compliance": 0.1, "feasible": True}))
    (folder / "best.npz").write_bytes(b"fixture")
    return {"score": 0.1}, trace


def test_apply_strategy_file(tmp_path, monkeypatch, capsys):
    source = tmp_path / "accepted.py"
    source.write_text("def propose_design(request):\n    return {'mask': request['domain']}\n")
    out = tmp_path / "run"
    before = fingerprints()
    monkeypatch.setattr(agent_cli, "episode", fake_episode)
    assert agent_cli.main(["optimize", "--strategy-file", str(source),
                           "--trust-strategy", "--budget", "1",
                           "--out", str(out)]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["status"] == "complete"
    assert data["metrics"]["fem_calls"] == 1
    assert (out / "strategy.py").read_text() == source.read_text()
    assert json.loads((out / "summary.json").read_text()) == data
    assert Path(data["artifacts"]["best_geometry"]).is_file()
    assert fingerprints() == before


def test_custom_source_requires_trust_or_docker(tmp_path):
    source = tmp_path / "accepted.py"
    source.write_text("def propose_design(request):\n    return {}\n")
    out = tmp_path / "run"
    with pytest.raises(SystemExit) as exc:
        agent_cli.main(["optimize", "--strategy-file", str(source), "--out", str(out)])
    assert exc.value.code == 2
    assert not out.exists()


def test_unsafe_source_rejected(tmp_path):
    source = tmp_path / "bad.py"
    source.write_text("import subprocess\ndef propose_design(request):\n    return {}\n")
    out = tmp_path / "run"
    with pytest.raises(SystemExit) as exc:
        agent_cli.main(["optimize", "--strategy-file", str(source),
                        "--trust-strategy", "--out", str(out)])
    assert exc.value.code == 2
    assert not out.exists()


def test_existing_output_not_overwritten(tmp_path):
    out = tmp_path / "run"
    out.mkdir()
    (out / "sentinel").write_text("keep")
    with pytest.raises(SystemExit) as exc:
        agent_cli.main(["optimize", "--out", str(out)])
    assert exc.value.code == 2
    assert (out / "sentinel").read_text() == "keep"


def test_timeout_preserves_partial_result(tmp_path, monkeypatch, capsys):
    def timeout(*args, **kwargs):
        fake_episode(*args, **kwargs)
        raise TimeoutError("budget exhausted")

    monkeypatch.setattr(agent_cli, "episode", timeout)
    out = tmp_path / "run"
    assert agent_cli.main(["optimize", "--out", str(out)]) == 1
    data = json.loads(capsys.readouterr().out)
    assert data["status"] == "partial"
    assert data["metrics"]["fem_calls"] == 1
    assert data["error"]
    assert (out / "summary.json").is_file()


def test_builtin_wrapper_file(tmp_path, monkeypatch, capsys):
    source = tmp_path / "accepted.py"
    source.write_text(strategy_source("hybrid"))
    monkeypatch.setattr(agent_cli, "episode", fake_episode)
    assert agent_cli.main(["optimize", "--strategy-file", str(source),
                           "--budget", "1", "--out", str(tmp_path / "run")]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "complete"


def test_no_candidate_is_not_success(tmp_path, monkeypatch, capsys):
    def empty(problem, seed, budget, source, folder, deadline, **kwargs):
        folder.mkdir()
        (folder / "trace.json").write_text("[]")
        return None, []

    monkeypatch.setattr(agent_cli, "episode", empty)
    assert agent_cli.main(["optimize", "--out", str(tmp_path / "run")]) == 1
    data = json.loads(capsys.readouterr().out)
    assert data["status"] == "failed"
    assert data["metrics"]["compliance"] is None
    assert "best_geometry" not in data["artifacts"]


@pytest.mark.parametrize("flag", ["--budget", "--fem-budget", "--seconds"])
def test_nonpositive_budget_rejected(tmp_path, flag):
    with pytest.raises(SystemExit) as exc:
        agent_cli.main(["optimize", flag, "0", "--out", str(tmp_path / "run")])
    assert exc.value.code == 2


def test_docker_unavailable_fails_closed(tmp_path, monkeypatch):
    monkeypatch.setattr(agent_cli, "check_docker_available", lambda: (False, "test"))
    out = tmp_path / "run"
    with pytest.raises(SystemExit) as exc:
        agent_cli.main(["optimize", "--sandbox", "docker", "--out", str(out)])
    assert exc.value.code == 2
    assert not out.exists()


def test_real_builtin_episode_and_replay(tmp_path, capsys):
    import numpy as np
    from toporesearch.fem import evaluate
    from toporesearch.problems import CASES

    out = tmp_path / "run"
    assert agent_cli.main(["optimize", "--case", "cantilever_3d",
                           "--strategy", "procedural", "--budget", "3",
                           "--fem-budget", "1", "--out", str(out)]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["metrics"]["fem_calls"] == 1
    assert data["metrics"]["proposals"] == 1
    with np.load(data["artifacts"]["best_geometry"], allow_pickle=False) as archive:
        metrics, _ = evaluate(CASES["cantilever_3d"], archive["mask"], refinement=1)
    assert metrics["feasible"]
    assert metrics["compliance"] == pytest.approx(data["metrics"]["compliance"])


@pytest.mark.parametrize("command", sorted(agent_cli.DELEGATED_COMMANDS))
def test_unified_cli_forwards_legacy_commands(command, monkeypatch):
    calls = []

    def legacy_main(argv):
        calls.append(argv)
        return 17

    monkeypatch.setattr(agent_cli.legacy_cli, "main", legacy_main)
    args = [command, "--example", "value", "--agent-command", "topores", "codex-editor"]
    assert agent_cli.main(args) == 17
    assert calls == [args]


def test_unified_cli_discovery_and_help_match_legacy_parser(capsys):
    import argparse

    parser = agent_cli.legacy_cli.build_parser()
    subparsers = next(
        action for action in parser._actions
        if isinstance(action, argparse._SubParsersAction)
    )
    expected = (set(subparsers.choices) - {"optimize"}) | {"capabilities", "optimize"}
    capabilities = agent_cli.capabilities()
    assert capabilities["executable"] == "topores"
    assert capabilities["compatibility_executable"] == "toporesearch"
    assert set(capabilities["commands"]) == expected
    assert set(capabilities["output_contract"]["versioned_commands"]) == {
        "capabilities", "optimize"
    }

    with pytest.raises(SystemExit) as exc:
        agent_cli.main(["--help"])
    assert exc.value.code == 0
    help_text = capsys.readouterr().out
    for command in expected:
        assert command in help_text


def test_unified_cli_prepare_matches_legacy_output(capsys):
    assert agent_cli.legacy_cli.main(["prepare"]) == 0
    expected = json.loads(capsys.readouterr().out)
    assert agent_cli.main(["prepare"]) == 0
    assert json.loads(capsys.readouterr().out) == expected


@pytest.mark.parametrize("command", ["research", "compare", "replay", "codex-editor"])
def test_unified_cli_delegated_help(command, capsys):
    with pytest.raises(SystemExit) as exc:
        agent_cli.main([command, "--help"])
    assert exc.value.code == 0
    assert "usage:" in capsys.readouterr().out.lower()


def test_unified_cli_rejects_unknown_command(capsys):
    with pytest.raises(SystemExit) as exc:
        agent_cli.main(["not-a-command"])
    assert exc.value.code == 2
    assert "invalid choice" in capsys.readouterr().err
