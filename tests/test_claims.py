"""Headline numbers quoted in the docs must match the archived study data."""
import json
import re
import subprocess
from pathlib import Path

import numpy as np
import pytest

from toporesearch.problems import CASES

ROOT = Path(__file__).resolve().parent.parent
DOCS = [ROOT / "README.md"] + sorted((ROOT / "docs").glob("*.md"))
SUMMARIES = {
    "phase8": ROOT / "results" / "phase8-controls" / "summary.json",
    "ablation": ROOT / "results" / "phase9-ablation" / "summary.json",
    "outer": ROOT / "results" / "phase9-outer-loop" / "summary.json",
}
QUOTED_BOUND = 4.45e-12


def load(name):
    return json.loads(SUMMARIES[name].read_text())


def test_cross_solver_bound_matches_the_archives():
    observed = max(load(name)["max_skfem_p1_relative_error"] for name in SUMMARIES)
    assert abs(observed - QUOTED_BOUND) <= 0.005e-12, observed


def test_bridge_transfer_regression_matches_the_archive():
    rows = {
        row["strategy"]: row
        for row in load("outer")["heldout_evaluation"]
        if row["case"] == "bridge_heldout_long"
    }
    delta = 100.0 * (
        rows["phase6_cantilever_transfer"]["internal_p1_r2"]
        / rows["reference_beso"]["internal_p1_r2"] - 1.0
    )
    assert abs(delta - 23.0) < 0.1, delta


def test_outer_loop_budget_is_matched():
    assert {row["fem_calls"] for row in load("outer")["trajectories"]} == {144}


def test_outer_loop_peak_and_controls_match():
    trajectories = {row["trajectory"]: row for row in load("outer")["trajectories"]}
    assert abs(trajectories["llm_codex_run2"]["improvement_vs_baseline_pct"] - 7.18) < 0.01
    assert abs(trajectories["non_llm_random_run1"]["improvement_vs_baseline_pct"] - 4.79) < 0.01
    assert abs(trajectories["non_llm_evolution_run1"]["improvement_vs_baseline_pct"] - 2.30) < 0.01


def test_outer_loop_cost_ratio_matches():
    rows = load("outer")["trajectories"]
    llm = [row for row in rows if row["family"].startswith("llm")]
    non_llm = [row for row in rows if not row["family"].startswith("llm")]
    mean = lambda group: sum(row["total_runtime_seconds"] for row in group) / len(group)
    assert abs(mean(llm) / mean(non_llm) - 15.6) < 0.1
    pairwise = [
        a["total_runtime_seconds"] / b["total_runtime_seconds"] for a in llm for b in non_llm
    ]
    assert abs(min(pairwise) - 11.2) < 0.05
    assert abs(max(pairwise) - 22.7) < 0.05
    tokens = [row["total_tokens_used"] for row in llm]
    assert min(tokens) == 145074 and max(tokens) == 199165


def test_llm_usage_claim_matches_the_archives():
    """A doc may only deny LLM use when no archived trajectory spent tokens."""
    tokens = [row["total_tokens_used"] for row in load("outer")["trajectories"]]
    text = "\n".join(doc.read_text() for doc in DOCS).lower()
    if max(tokens) > 0:
        assert "no paid model" not in text
        assert "no external llm" not in text
        assert "codex" in text, "the LLM trajectories must be named somewhere in the docs"


def test_published_studies_ran_single_threaded():
    """usage.md claims single-threaded BLAS; the archives must show it."""
    usage = (ROOT / "docs" / "usage.md").read_text()
    if "single-threaded BLAS" not in usage:
        return
    checked = 0
    for name in SUMMARIES:
        threads = (load(name).get("runtime") or {}).get("threads")
        if not threads:
            continue
        checked += 1
        assert set(threads.values()) == {"1"}, (name, threads)
    assert checked == len(SUMMARIES), "every published summary must record its thread settings"


def test_ablation_transfer_numbers_match_the_archive():
    rows = {
        (row["case"], row["strategy"]): row for row in load("ablation")["bc_generalization"]
    }
    def delta(case, numerator, denominator):
        return 100.0 * (
            rows[(case, numerator)]["internal_p1_r2"]
            / rows[(case, denominator)]["internal_p1_r2"] - 1.0
        )
    bridge_ref = delta("simply_supported_bridge", "full_phase6", "reference_beso")
    bridge_simp = delta("simply_supported_bridge", "full_phase6", "general_simp")
    bracket_ref = delta("mounting_bracket_biaxial", "full_phase6", "reference_beso")
    bracket_simp = delta("mounting_bracket_biaxial", "full_phase6", "general_simp")
    assert abs(bridge_ref - (-3.32)) < 0.05, bridge_ref
    assert abs(bracket_simp - (-5.85)) < 0.05, bracket_simp
    assert bridge_simp < 0 and bracket_ref < 0


TRAJECTORIES = ROOT / "results" / "phase9-outer-loop" / "trajectories"
TICK = chr(96)


def trajectory_configs():
    return {
        path.parent.name: json.loads(path.read_text())
        for path in sorted(TRAJECTORIES.glob("*/config.json"))
    }


def test_cross_solver_quotes_match_the_archives():
    observed = {name: load(name)["max_skfem_p1_relative_error"] for name in SUMMARIES}
    quoted = [
        float(value)
        for doc in DOCS
        for value in re.findall(r"\b\d\.\d{2}e-1[23]\b", doc.read_text())
    ]
    assert quoted, "the docs must quote the cross-solver bound"
    for value in quoted:
        assert any(abs(value - obs) <= 0.01 * obs for obs in observed.values()), (value, observed)


def test_quoted_skfem_version_matches_the_archives():
    versions = set()
    for doc in DOCS:
        found = re.search(r"scikit-fem (\d+\.\d+\.\d+)", doc.read_text())
        if found:
            versions.add(found.group(1))
    assert versions, "the docs must name the cross-solver version"
    recorded = {load(name)["runtime"]["skfem"] for name in SUMMARIES}
    assert versions <= recorded, (versions, recorded)


def test_absolute_runtime_ranges_match_the_archives():
    rows = load("outer")["trajectories"]
    llm = [row["total_runtime_seconds"] for row in rows if row["family"].startswith("llm")]
    non_llm = [row["total_runtime_seconds"] for row in rows if not row["family"].startswith("llm")]
    text = (ROOT / "docs" / "limitations.md").read_text()
    for value in (min(llm), max(llm), min(non_llm), max(non_llm)):
        assert ("%.1f" % value) in text, value


def test_named_model_and_sandbox_mode_match_the_archives():
    configs = trajectory_configs()
    llm = {name: cfg for name, cfg in configs.items() if name.startswith("llm")}
    assert llm
    commands = {tuple(cfg["editor_cmd"]) for cfg in llm.values()}
    assert len(commands) == 1, commands
    command = commands.pop()
    pattern = TICK + r"(gpt-[\w.-]+)" + TICK
    quoted = re.search(pattern, (ROOT / "docs" / "limitations.md").read_text())
    assert quoted, "limitations.md must name the model"
    assert quoted.group(1) in command, (quoted.group(1), command)
    assert all(cfg.get("sandbox") is None for cfg in configs.values())


def test_documented_python_floor_matches_pyproject():
    readme = (ROOT / "README.md").read_text()
    found = re.search(r"Requires Python (\d+\.\d+)", readme)
    assert found, "README must state the supported Python floor"
    meta = re.search(r'requires-python = ">=(\d+\.\d+)"', (ROOT / "pyproject.toml").read_text())
    assert meta, "pyproject must declare requires-python"
    assert found.group(1) == meta.group(1)


def test_documented_tested_python_matches_the_archives():
    readme = (ROOT / "README.md").read_text()
    found = re.search(r"tested on (\d+\.\d+)", readme)
    assert found, "README must state the tested Python version"
    recorded = {load(name)["runtime"]["python"] for name in SUMMARIES}
    assert all(version.startswith(found.group(1)) for version in recorded), recorded


def test_documented_historical_checkouts_exist():
    readme = (ROOT / "README.md").read_text()
    pattern = TICK + r"(v\d+\.\d+\.\d+|archive/[\w.-]+)" + TICK
    refs = set(re.findall(pattern, readme))
    assert refs, "README must name the historical checkouts"
    tags = subprocess.run(["git", "tag"], cwd=ROOT, capture_output=True, text=True)
    if not tags.stdout.strip():
        pytest.skip("shallow clone without tags: the historical checkouts cannot be verified")
    for ref in sorted(refs):
        proc = subprocess.run(
            ["git", "rev-parse", "--verify", ref], cwd=ROOT, capture_output=True
        )
        assert proc.returncode == 0, ref


def test_documented_benchmark_size_bound_holds():
    readme = (ROOT / "README.md").read_text()
    found = re.search(r"<\s*(\d+)[^A-Za-z0-9]{0,4}cells", readme)
    assert found, "README must state the benchmark size bound"
    bound = int(found.group(1))
    for name, case in CASES.items():
        assert int(np.asarray(case.domain()).sum()) < bound, (name, "domain")
        assert int(np.prod(case.shape)) < bound, (name, case.shape)
