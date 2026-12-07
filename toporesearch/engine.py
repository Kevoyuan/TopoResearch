"""Controlled design episodes and evidence-driven algorithm selection."""

from contextlib import contextmanager
import csv
from dataclasses import asdict
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import uuid

import numpy as np
from .fem import evaluate
from .policy import check_design_source
from .problems import CASES, DEV, SEEDS

PACKAGE = Path(__file__).resolve().parent
from importlib.resources import files

ASSETS = files("toporesearch").joinpath("assets")
HYPOTHESES = {
    "random": "Uniformly sampling flange, web and taper weights can find a feasible low-compliance layout.",
    "numerical": "Polling coordinate directions around the best feasible parameters reduces compliance.",
    "hybrid": "Moving low-energy voxels toward highly loaded neighborhoods improves seeded geometries.",
    "procedural": "A fixed flange-and-web design can match an adaptive search with this budget.",
}


def save(path: Path, obj) -> None:
    # Serialize first so invalid evidence cannot replace the last valid record.
    data = json.dumps(obj, indent=2, allow_nan=False) + "\n"
    path = Path(path)
    temp = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8",
                                         dir=path.parent, prefix="." + path.name + ".",
                                         suffix=".tmp", delete=False) as handle:
            temp = Path(handle.name)
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, path)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


def strategy_source(method: str) -> str:
    return (
        "from toporesearch.strategies import next_candidate\n\n"
        f'def propose_design(request):\n    return next_candidate(request, "{method}")\n'
    )


def fingerprints() -> dict:
    names = (
        "problems.py",
        "fem.py",
        "engine.py",
        "strategies.py",
        "cli.py",
        "worker.py",
        "comparison.py",
    )
    return {
        name: hashlib.sha256((PACKAGE / name).read_bytes()).hexdigest()
        for name in names
    }


def invoke(command, work, deadline, data=None, *, extra_env=(), redact_failure=False,
           set_env=None):
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError("wall-clock budget exhausted")
    env = {
        k: os.environ[k]
        for k in ("PATH", "SYSTEMROOT", "TMPDIR", "LANG")
        if k in os.environ
    }
    # Only the explicitly selected editor receives additional environment values.
    # Proposal workers never receive this allowlist.
    for name in extra_env:
        if name in os.environ:
            env[name] = os.environ[name]
    env.update(OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1", PYTHONNOUSERSITE="1")
    if set_env:
        env.update(set_env)
    with subprocess.Popen(
        command,
        cwd=work,
        env=env,
        start_new_session=True,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    ) as p:
        try:
            stdout, stderr = p.communicate(data, timeout=remaining)
        finally:
            try:
                os.killpg(p.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        if p.returncode:
            if redact_failure:
                raise ValueError(f"external editor exited with status {p.returncode}")
            raise ValueError(
                stderr.decode(errors="replace")[-1500:] or f"worker exit {p.returncode}"
            )
        return stdout


@contextmanager
def time_limit(deadline):
    """Main-thread POSIX timer for the trusted solver."""

    def expired(signum, frame):
        raise TimeoutError("FEM wall-clock budget exhausted")

    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError("wall-clock budget exhausted")
    previous = signal.signal(signal.SIGALRM, expired)
    signal.setitimer(signal.ITIMER_REAL, remaining)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)


def episode(
    problem,
    seed,
    budget,
    source,
    folder,
    deadline,
    *,
    fem_limit=None,
    refinement=1,
    sandbox=None,
    strict=False,
):
    """Run at most budget proposals, optionally stopping at a charged FEM-call cap.

    With strict=True the proposal source must satisfy toporesearch.policy: a violating
    revision consumes its proposals and is never executed, so it cannot reach the solver.
    """
    if budget < 1 or (fem_limit is not None and fem_limit < 1):
        raise ValueError("episode budgets must be positive")
    folder.mkdir()
    trace, best, charged = [], None, 0
    violations = check_design_source(source) if strict else []
    worker_env = {"TOPORESEARCH_STRICT": "1"} if strict else None
    problem_payload = {**asdict(problem), "bc_type": problem.bc_type}
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        (work / "design.py").write_text(source)
        for step in range(budget):
            if fem_limit is not None and charged >= fem_limit:
                break
            step_start = time.monotonic()
            row = {
                "step": step,
                "fem_calls": 0,
                "feasible": False,
                "worker_seconds": 0.0,
                "fem_seconds": 0.0,
                "seconds": 0.0,
            }
            trace.append(row)
            request = dict(
                step=step,
                seed=seed,
                domain=problem.domain().tolist(),
                pads=problem.pads().tolist(),
                target=int(problem.domain().sum() * problem.fraction),
                best=best,
                problem=problem_payload,
            )
            if violations:
                row["error"] = "policy violation: " + "; ".join(violations)
                row["seconds"] = time.monotonic() - step_start
                save(folder / "trace.json", trace)
                continue
            try:
                t_worker = time.monotonic()
                try:
                    payload = json.dumps(request).encode()
                    if sandbox is None:
                        packet = invoke(
                            [sys.executable, "-I", str(PACKAGE / "worker.py")],
                            work,
                            deadline,
                            payload,
                            set_env=worker_env,
                        )
                    else:
                        from .sandbox import invoke_sandboxed

                        packet = invoke_sandboxed(
                            work, PACKAGE / "worker.py", deadline, payload, sandbox,
                            set_env=worker_env,
                        )
                finally:
                    row["worker_seconds"] = time.monotonic() - t_worker
                proposal = json.loads(packet)
                from .problems import validate

                mask = validate(problem, proposal["mask"])
                t_fem = time.monotonic()
                try:
                    with time_limit(deadline):
                        # Invalid geometry does not consume a solve. A solver attempt,
                        # including a numerical failure, consumes one charged call.
                        charged += 1
                        row["fem_calls"] = 1
                        metrics, fields = evaluate(problem, mask, refinement=refinement)
                finally:
                    row["fem_seconds"] = time.monotonic() - t_fem
                row.update(metrics)
                if metrics["feasible"] and (
                    best is None or metrics["compliance"] < best["score"] - 1e-12
                ):
                    best = dict(
                        score=metrics["compliance"],
                        mask=mask.tolist(),
                        energy=fields["cell_energy"].tolist(),
                        params=proposal.get("params", []),
                    )
                    np.savez_compressed(folder / "best.npz", **fields)
                    save(folder / "best.json", metrics)
            except (TimeoutError, subprocess.TimeoutExpired) as exc:
                row["error"] = f"{type(exc).__name__}: {exc}"
                raise
            except (
                ValueError,
                TypeError,
                KeyError,
                ArithmeticError,
                RuntimeError,
            ) as exc:
                row["error"] = str(exc)
            finally:
                row["seconds"] = time.monotonic() - step_start
                save(folder / "trace.json", trace)
    return best, trace


def choose(history: list) -> str:
    tried = {r["strategy"] for r in history}
    if not history:
        return "random"
    order = (
        ("numerical", "hybrid", "procedural")
        if history[-1]["decision"] == "keep"
        else ("hybrid", "procedural", "numerical")
    )
    return next((s for s in order if s not in tried), "random")


def run(
    out,
    iterations=5,
    budget=5,
    total=150,
    seconds=240,
    patience=5,
    agent=None,
    initial=None,
    experiment_seconds=90,
    agent_env=(),
    refinement=1,
    sandbox=None,
):
    if min(iterations, budget, total, seconds, patience, experiment_seconds) < 1:
        raise ValueError("budgets must be positive")
    out.mkdir(parents=True, exist_ok=False)
    history, accepted, used, stale = [], None, 0, 0
    protected = fingerprints()
    program_path = Path("program.md")
    program = (
        program_path.read_text()
        if program_path.exists()
        else ASSETS.joinpath("program.md").read_text()
    )
    (out / "program.md").write_text(program)
    start = time.monotonic()
    config = dict(
        run_id=uuid.uuid4().hex,
        iterations=iterations,
        candidates_per_case=budget,
        total_fem_budget=total,
        seconds=seconds,
        experiment_seconds=experiment_seconds,
        patience=patience,
        refinement=refinement,
        seeds=SEEDS,
        cases=[asdict(CASES[c]) for c in DEV],
        protected_sha256=protected,
        agent=agent,
        agent_env=list(agent_env),
        python=sys.version,
        numpy=np.__version__,
    )
    import scipy

    config["scipy"] = scipy.__version__
    save(out / "config.json", config)
    reason = "experiment limit"
    fatal = False
    for i in range(iterations):
        if total - used < budget * len(DEV) * len(SEEDS):
            reason = "insufficient budget for a comparable full suite"
            break
        if time.monotonic() - start >= seconds:
            reason = "wall-clock limit"
            break
        method = choose(history)
        exp = out / f"exp_{i:03d}"
        exp.mkdir()
        parent = accepted["id"] if accepted else None
        source = initial.read_text() if i == 0 and initial else strategy_source(method)
        hypothesis = HYPOTHESES[method]
        if i == 0 and initial:
            method, hypothesis = (
                "initial",
                "Evaluate the supplied starting algorithm under the fixed suite.",
            )
        cases, scores = [], []
        before = time.monotonic()
        deadline = min(start + seconds, before + experiment_seconds)
        error = None
        try:
            if agent and i:
                method = "external"
                with tempfile.TemporaryDirectory() as tmp:
                    work = Path(tmp)
                    (work / "design.py").write_text(
                        (out / accepted["id"] / "design.py").read_text()
                    )
                    (work / "program.md").write_text(program)
                    save(work / "history.json", history)
                    # Provide observed per-proposal metrics and failure reasons, not
                    # just the aggregate score. Never copy final/held-out artifacts.
                    evidence = []
                    for previous in history:
                        previous_dir = out / previous["id"]
                        traces = {
                            p.parent.name: json.loads(p.read_text())
                            for p in sorted(previous_dir.glob("*/trace.json"))
                        }
                        evidence.append(
                            {
                                "experiment": previous["id"],
                                "decision": previous["decision"],
                                "score": previous["score"],
                                "refinement": refinement,
                                "cases": previous["cases"],
                                "traces": traces,
                            }
                        )
                    save(work / "evidence.json", evidence)
                    hypothesis = (
                        "External proposal failed before declaring a hypothesis."
                    )
                    try:
                        invoke(
                            agent, work, deadline, extra_env=agent_env,
                            redact_failure=True,
                        )
                    finally:
                        edited = work / "design.py"
                        if edited.is_file():
                            source = edited.read_text()
                        rationale = work / "hypothesis.md"
                        if rationale.is_file():
                            hypothesis = rationale.read_text().strip() or hypothesis
                    if not (work / "design.py").is_file():
                        raise ValueError("editor removed design.py")
                    hypothesis = (work / "hypothesis.md").read_text().strip()
                    if not hypothesis:
                        raise ValueError("empty hypothesis")
            (exp / "design.py").write_text(source)
            for name in DEV:
                for seed in SEEDS:
                    folder = exp / f"{name}_{seed}"
                    kwargs = {"refinement": refinement} if refinement != 1 else {}
                    if sandbox is not None:
                        kwargs["sandbox"] = sandbox
                    if agent and i > 0:
                        # Externally edited revisions must satisfy the proposal policy.
                        kwargs["strict"] = True
                    best, trace = episode(
                        CASES[name], seed, budget, source, folder, deadline,
                        **kwargs,
                    )
                    cases.append(
                        dict(
                            case=name,
                            seed=seed,
                            best=best["score"] if best else None,
                            feasible_rate=sum(r["feasible"] for r in trace) / budget,
                        )
                    )
                    if best:
                        scores.append(normalize(CASES[name], best["score"]))
        except (
            OSError,
            ValueError,
            subprocess.TimeoutExpired,
            KeyboardInterrupt,
        ) as exc:
            error = type(exc).__name__ + " " + str(exc)
            fatal = isinstance(exc, (TimeoutError, subprocess.TimeoutExpired, KeyboardInterrupt))
        if fingerprints() != protected:
            error = "protected evaluator changed"
            fatal = True
        cost = sum(
            sum(r["fem_calls"] for r in json.loads(p.read_text()))
            for p in exp.glob("*/trace.json")
        )
        used += cost
        score = (
            float(np.mean(scores))
            if not error and len(scores) == len(DEV) * len(SEEDS)
            else None
        )
        kept = score is not None and (
            accepted is None or score < accepted["score"] - 1e-9
        )
        record = dict(
            id=exp.name,
            parent=parent,
            strategy=method,
            hypothesis=hypothesis,
            score=score,
            decision="keep" if kept else "discard",
            cases=cases,
            fem_calls=cost,
            cumulative_fem=used,
            runtime_seconds=time.monotonic() - before,
            error=error,
            timestamp=datetime.now(timezone.utc).isoformat(),
            source_sha256=hashlib.sha256(source.encode()).hexdigest(),
        )
        (exp / "design.py").write_text(source)
        (exp / "hypothesis.md").write_text(hypothesis + "\n")
        save(exp / "metrics.json", record)
        history.append(record)
        save(out / "history.json", history)
        with (out / "journal.md").open("a") as handle:
            handle.write(
                f"## {exp.name} · {record['decision']}\n\n{hypothesis}\n\n"
                f"Score {score}. FEM calls {cost}. {error or ''}\n\n"
            )
        with (out / "results.tsv").open("a") as handle:
            cols = (
                "id",
                "parent",
                "strategy",
                "decision",
                "score",
                "fem_calls",
                "runtime_seconds",
                "hypothesis",
                "error",
            )
            writer = csv.DictWriter(handle, cols, delimiter="\t", extrasaction="ignore")
            if i == 0:
                writer.writeheader()
            writer.writerow(record)
        if kept:
            accepted = record
            (out / "accepted.py").write_text(source)
            stale = 0
        else:
            stale += 1
        if not accepted or fatal:
            reason = error or "no feasible baseline"
            break
        if stale >= patience:
            reason = "no improvement"
            break
    summary = dict(
        winner=accepted["id"] if accepted else None, fem_calls=used, stop=reason,
        status=("partial" if accepted else "failed") if fatal else
               ("complete" if accepted else "failed"),
    )
    save(out / "summary.json", summary)
    return summary


def normalize(p, compliance):
    length, height, *depth = np.asarray(p.shape) * p.spacing
    inertia = (depth[0] if depth else 1) * height**3 / 12
    return compliance / (p.force**2 * length**3 / (3 * p.young * inertia))
