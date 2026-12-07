"""Controlled outer-loop algorithm discovery runner and held-out evaluator."""

import csv
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import time
import uuid

import numpy as np

from .baselines import REFERENCE_BESO_SOURCE, optimize_general_simp
from .cross_solver import solve_skfem_p1, solve_skfem_q1
from .engine import episode, invoke, save, time_limit
from .fem import evaluate
from .manifest import runtime_environment, sha256_bytes, sha256_text, study_fingerprints
from .problems import serialize_problem

OUTER_PROGRAM = """# TopoResearch Outer-Loop Generalization Brief

Goal: Discover a self-contained topology optimization algorithm `propose_design(request)`
that achieves lower mean compliance across multiple structural boundary conditions
(`cantilever`, `simply_supported`, `mounting_bracket`) within a tight FEM budget.

Scoring:
- Each development `(case, seed)` runs an isolated episode of fixed FEM budget.
- 100% of `(case, seed)` episodes must be feasible and complete.
- Score is the mean of `best_compliance / baseline_compliance[(case, seed)]`, where
  `baseline_compliance` is the common `exp_000` starting score (`1.000000` at start; lower is better).
- A revision is kept (`keep`) only if 100% feasible and strictly lower than the incumbent (`delta < -1e-9`).

Contract:
- Edit only `design.py` and `hypothesis.md`.
- `design.py` must be standalone (`stdlib`, `numpy`, `scipy` only; do not import `toporesearch`).
- Returned masks must be face-connected, stay inside `domain`, include all `pads`, and have `mask.sum() <= target`.
"""


def run_outer_loop(
    out: Path,
    *,
    dev_cases: dict,
    dev_seeds: tuple,
    iterations: int,
    episode_budget: int,
    initial_source: str,
    editor_cmd,
    editor_env: tuple = (),
    refinement: int = 1,
    experiment_seconds: int = 300,
    total_seconds: int = 3600,
    sandbox=None,
):
    """Run an outer-loop keep/discard algorithm discovery trajectory with matched FEM budget."""
    out = Path(out)
    out.mkdir(parents=True, exist_ok=False)
    (out / "program.md").write_text(OUTER_PROGRAM)
    protected = study_fingerprints()

    config = dict(
        run_id=uuid.uuid4().hex,
        iterations=iterations,
        episode_budget=episode_budget,
        refinement=refinement,
        dev_seeds=list(dev_seeds),
        dev_cases={k: serialize_problem(v) for k, v in dev_cases.items()},
        protected_sha256=protected,
        editor_cmd=list(editor_cmd) if editor_cmd is not None else None,
        editor_env=list(editor_env),
        runtime=runtime_environment(),
    )
    save(out / "config.json", config)

    history = []
    accepted = None
    used_fem = 0
    baseline_scores = {}
    start = time.monotonic()
    total_tokens_used = 0
    total_editor_seconds = 0.0
    reason = "iteration limit"
    fatal = False

    for i in range(iterations):
        if time.monotonic() - start >= total_seconds:
            reason = "wall-clock limit"
            break
        exp = out / f"exp_{i:03d}"
        exp.mkdir()
        parent = accepted["id"] if accepted else None
        source = initial_source if i == 0 else (out / accepted["id"] / "design.py").read_text()
        hypothesis = "Initial common Reference BESO baseline across development boundary conditions."
        before = time.monotonic()
        deadline = min(start + total_seconds, before + experiment_seconds)
        error = None
        editor_seconds = 0.0
        tokens_used = None
        case_rows = []
        raw_scores = {}

        try:
            if i > 0 and editor_cmd is not None:
                with tempfile.TemporaryDirectory() as tmp:
                    work = Path(tmp)
                    (work / "design.py").write_text((out / accepted["id"] / "design.py").read_text())
                    (work / "program.md").write_text(OUTER_PROGRAM)
                    save(work / "history.json", history)
                    evidence = []
                    for prev in history:
                        prev_dir = out / prev["id"]
                        traces = {
                            p.parent.name: json.loads(p.read_text())
                            for p in sorted(prev_dir.glob("*/trace.json"))
                        }
                        evidence.append(
                            {
                                "experiment": prev["id"],
                                "decision": prev["decision"],
                                "score": prev["score"],
                                "cases": prev["cases"],
                                "traces": traces,
                            }
                        )
                    save(work / "evidence.json", evidence)
                    hypothesis = "External editor failed before declaring a hypothesis."
                    t_ed = time.monotonic()
                    try:
                        invoke(editor_cmd, work, deadline, extra_env=editor_env, redact_failure=True)
                    finally:
                        editor_seconds = time.monotonic() - t_ed
                        total_editor_seconds += editor_seconds
                        if (work / "design.py").is_file():
                            source = (work / "design.py").read_text()
                        if (work / "hypothesis.md").is_file():
                            hypothesis = (work / "hypothesis.md").read_text().strip() or hypothesis
                        tok_file = work / ".codex_tokens.txt"
                        if tok_file.is_file():
                            try:
                                tokens_used = int(tok_file.read_text().strip())
                                total_tokens_used += tokens_used
                            except ValueError:
                                pass
                    if not (work / "design.py").is_file():
                        raise ValueError("editor removed design.py")
                    hypothesis = (work / "hypothesis.md").read_text().strip()
                    if not hypothesis:
                        raise ValueError("empty hypothesis")

            (exp / "design.py").write_text(source)
            for case_name, problem in dev_cases.items():
                for seed in dev_seeds:
                    folder = exp / f"{case_name}_{seed}"
                    ep_kwargs = dict(fem_limit=episode_budget, refinement=refinement)
                    if sandbox is not None:
                        ep_kwargs["sandbox"] = sandbox
                    if editor_cmd is not None and i > 0:
                        ep_kwargs["strict"] = True
                    best, trace = episode(
                        problem,
                        seed,
                        2 * episode_budget,
                        source,
                        folder,
                        deadline,
                        **ep_kwargs,
                    )
                    calls = sum(r["fem_calls"] for r in trace)
                    feasible_count = sum(1 for r in trace if r.get("feasible"))
                    best_score = float(best["score"]) if best is not None else None
                    ep_complete = (calls == episode_budget and best_score is not None)
                    key = f"{case_name}_{seed}"
                    if i == 0:
                        if not ep_complete:
                            raise ValueError(f"initial baseline incomplete on {key} ({calls}/{episode_budget} calls)")
                        baseline_scores[key] = best_score
                    raw_scores[key] = best_score
                    case_rows.append(
                        dict(
                            case=case_name,
                            seed=seed,
                            fem_calls=calls,
                            complete=ep_complete,
                            best=best_score,
                            relative_to_baseline=(
                                best_score / baseline_scores[key]
                                if best_score is not None and key in baseline_scores
                                else None
                            ),
                            feasible_rate=feasible_count / max(1, len(trace)),
                        )
                    )
        except (OSError, ValueError, TimeoutError, subprocess.TimeoutExpired, KeyboardInterrupt) as exc:
            error = f"{type(exc).__name__}: {exc}"
            fatal = isinstance(exc, (TimeoutError, subprocess.TimeoutExpired, KeyboardInterrupt))

        if study_fingerprints() != protected:
            error = "protected evaluator changed"
            fatal = True

        cost = sum(
            sum(r["fem_calls"] for r in json.loads(p.read_text()))
            for p in exp.glob("*/trace.json")
        )
        used_fem += cost
        expected_n = len(dev_cases) * len(dev_seeds)
        all_complete = len(case_rows) == expected_n and all(c.get("complete") for c in case_rows)
        valid_rel = [c["relative_to_baseline"] for c in case_rows if c["relative_to_baseline"] is not None]
        if not error and not all_complete:
            error = f"incomplete or under-budget development episodes (expected {episode_budget} calls each)"
        score = (
            float(np.mean(valid_rel))
            if (not error and all_complete and len(valid_rel) == expected_n)
            else None
        )
        kept = (
            not error
            and all_complete
            and score is not None
            and (accepted is None or score < accepted["score"] - 1e-9)
        )

        record = dict(
            id=exp.name,
            parent=parent,
            hypothesis=hypothesis,
            score=score,
            decision="keep" if kept else "discard",
            cases=case_rows,
            fem_calls=cost,
            cumulative_fem=used_fem,
            runtime_seconds=time.monotonic() - before,
            editor_seconds=editor_seconds,
            tokens_used=tokens_used,
            error=error,
            timestamp=datetime.now(timezone.utc).isoformat(),
            source_sha256=sha256_text(source),
        )
        (exp / "design.py").write_text(source)
        (exp / "hypothesis.md").write_text(hypothesis + "\n")
        save(exp / "metrics.json", record)
        history.append(record)
        save(out / "history.json", history)

        with (out / "results.tsv").open("a") as handle:
            cols = (
                "id", "parent", "decision", "score", "fem_calls",
                "runtime_seconds", "editor_seconds", "tokens_used", "error",
            )
            writer = csv.DictWriter(handle, cols, delimiter="\t", extrasaction="ignore")
            if i == 0:
                writer.writeheader()
            writer.writerow(record)

        if kept:
            accepted = record
            (out / "accepted.py").write_text(source)
        if not accepted or fatal:
            reason = error or "no feasible baseline"
            break

    summary = dict(
        winner=accepted["id"] if accepted else None,
        winner_score=accepted["score"] if accepted else None,
        baseline_score=history[0]["score"] if history else None,
        improvement_vs_baseline_pct=(
            100.0 * (history[0]["score"] - accepted["score"]) / history[0]["score"]
            if accepted and history and history[0]["score"]
            else 0.0
        ),
        fem_calls=used_fem,
        total_runtime_seconds=time.monotonic() - start,
        total_editor_seconds=total_editor_seconds,
        total_tokens_used=total_tokens_used,
        kept_revisions=sum(1 for r in history if r["decision"] == "keep"),
        total_revisions=len(history),
        stop=reason,
        status=("partial" if accepted else "failed") if fatal else ("complete" if accepted else "failed"),
        accepted_source_sha256=sha256_text((out / "accepted.py").read_text()) if accepted else None,
    )
    save(out / "summary.json", summary)
    return summary


def evaluate_outer_winners(
    strategies: dict,
    heldout_cases: dict,
    eval_dir: Path,
    *,
    fem_budget: int = 24,
    seed: int = 53,
    include_general_simp: bool = True,
) -> list:
    """Evaluate frozen outer-loop winner sources on held-out cases with P1/Q1 skfem audit."""
    eval_dir = Path(eval_dir)
    eval_dir.mkdir(parents=True, exist_ok=False)
    rows = []
    for case_name, problem in heldout_cases.items():
        for strat_name, src in strategies.items():
            ep_dir = eval_dir / f"{case_name}_{strat_name}"
            t0 = time.monotonic()
            best, trace = episode(
                problem, seed, 4 * fem_budget, src, ep_dir, t0 + 240,
                fem_limit=fem_budget, refinement=1,
            )
            elapsed = time.monotonic() - t0
            calls = sum(r["fem_calls"] for r in trace)
            if best is None or not (ep_dir / "best.npz").is_file():
                rows.append(
                    dict(
                        case=case_name,
                        bc_type=problem.bc_type,
                        strategy=strat_name,
                        fem_calls=calls,
                        budget_reached=(calls == fem_budget),
                        complete=False,
                        search_compliance_r1=None,
                        internal_p1_r2=None,
                        skfem_p1_r2=None,
                        skfem_p1_rel_err=None,
                        skfem_q1_r2=None,
                        winner_mask_sha256=None,
                        runtime_seconds=elapsed,
                    )
                )
                continue
            with np.load(ep_dir / "best.npz", allow_pickle=False) as arc:
                mask = arc["mask"]
            internal_r2, _ = evaluate(problem, mask, refinement=2)
            skfem_p1_r2 = solve_skfem_p1(problem, mask, refinement=2)
            skfem_q1_r2 = solve_skfem_q1(problem, mask, refinement=2)
            rel_err = abs(skfem_p1_r2["compliance"] - internal_r2["compliance"]) / internal_r2["compliance"]
            rows.append(
                dict(
                    case=case_name,
                    bc_type=problem.bc_type,
                    strategy=strat_name,
                    fem_calls=calls,
                    budget_reached=(calls == fem_budget),
                    complete=(calls == fem_budget),
                    search_compliance_r1=float(best["score"]),
                    internal_p1_r2=float(internal_r2["compliance"]),
                    skfem_p1_r2=float(skfem_p1_r2["compliance"]),
                    skfem_p1_rel_err=float(rel_err),
                    skfem_q1_r2=float(skfem_q1_r2["compliance"]),
                    winner_mask_sha256=sha256_bytes(np.asarray(mask, dtype=bool).tobytes()),
                    runtime_seconds=elapsed,
                )
            )
        if include_general_simp:
            ep_dir = eval_dir / f"{case_name}_general_simp"
            t0 = time.monotonic()
            sres = optimize_general_simp(problem, ep_dir, fem_budget // 2)
            elapsed = time.monotonic() - t0
            with np.load(ep_dir / "best.npz", allow_pickle=False) as arc:
                mask = arc["mask"]
            internal_r2, _ = evaluate(problem, mask, refinement=2)
            skfem_p1_r2 = solve_skfem_p1(problem, mask, refinement=2)
            skfem_q1_r2 = solve_skfem_q1(problem, mask, refinement=2)
            rel_err = abs(skfem_p1_r2["compliance"] - internal_r2["compliance"]) / internal_r2["compliance"]
            rows.append(
                dict(
                    case=case_name,
                    bc_type=problem.bc_type,
                    strategy="general_simp",
                    fem_calls=int(sres["total_fem_calls"]),
                    budget_reached=(int(sres["total_fem_calls"]) == fem_budget),
                    complete=(int(sres["total_fem_calls"]) == fem_budget),
                    search_compliance_r1=float(sres["best"]["compliance"]),
                    internal_p1_r2=float(internal_r2["compliance"]),
                    skfem_p1_r2=float(skfem_p1_r2["compliance"]),
                    skfem_p1_rel_err=float(rel_err),
                    skfem_q1_r2=float(skfem_q1_r2["compliance"]),
                    winner_mask_sha256=sha256_bytes(np.asarray(mask, dtype=bool).tobytes()),
                    runtime_seconds=elapsed,
                )
            )
    return rows
