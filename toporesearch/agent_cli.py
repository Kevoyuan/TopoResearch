"""Unified public CLI; delegate historical commands without changing their implementation."""

import argparse
from dataclasses import asdict
import hashlib
from importlib.metadata import PackageNotFoundError, version
import json
from pathlib import Path
import subprocess
import sys
import time

from . import cli as legacy_cli
from .engine import HYPOTHESES, episode, fingerprints, save, strategy_source
from .policy import check_design_source
from .problems import CASES
from .sandbox import SandboxPolicy, check_docker_available

SCHEMA_VERSION = "1.0"

# Keep the original CLI (including its experiment fingerprints) untouched.
# These commands retain their existing flags, output and exit semantics.
DELEGATED_COMMANDS = {
    "prepare": "List predefined benchmark problems.",
    "benchmark": "Evaluate a solid design domain.",
    "generate": "Run a legacy baseline strategy episode.",
    "research": "Run autonomous algorithm discovery.",
    "demo": "Run a deterministic research demo.",
    "report": "Render figures from a research run.",
    "validate": "Evaluate a frozen winner on held-out cases.",
    "compare": "Compare frozen algorithms under common budgets.",
    "replay": "Independently replay a saved geometry.",
    **{name: description for name, (_, description) in legacy_cli.DISPATCH.items()},
}


def package_version():
    try:
        return version("toporesearch")
    except PackageNotFoundError:
        return None


def capabilities():
    return {
        "schema_version": SCHEMA_VERSION,
        "package_version": package_version(),
        "command": "capabilities",
        "status": "complete",
        "cases": sorted(CASES),
        "strategies": sorted(HYPOTHESES),
        "commands": {
            "capabilities": "Discover the agent interface and its limits.",
            "optimize": "Apply a built-in or local Python strategy to one predefined case.",
            **DELEGATED_COMMANDS,
        },
        "executable": "topores",
        "compatibility_executable": "toporesearch",
        "output_contract": {
            "versioned_commands": ["capabilities", "optimize"],
            "delegated_commands": "Retain their original flags, output formats and exit semantics.",
        },
        "optimize_options": {
            "case": sorted(CASES),
            "strategy": sorted(HYPOTHESES),
            "strategy_file": "Standalone propose_design(request) Python file; exclusive with strategy.",
            "budget": "Maximum proposals (positive integer).",
            "fem_budget": "Maximum charged FEM calls (positive integer; defaults to budget).",
            "seconds": "Episode wall-clock limit (positive integer).",
            "refinement": [1, 2, 3],
            "sandbox": ["process", "docker"],
            "out": "Required new output directory; never overwrite a run.",
        },
        "scope": {
            "predefined_cases_only": True,
            "linear_elastic_static": True,
            "manufacturing_certification": False,
            "structural_safety_certification": False,
        },
        "exit_codes": {"0": "complete", "1": "partial or failed run",
                       "2": "invalid arguments or preflight failure"},
    }


def build_parser():
    parser = argparse.ArgumentParser(prog="topores")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("capabilities", help="Discover supported commands and limits.")
    opt = commands.add_parser("optimize", help="Run bounded topology optimization.")
    opt.add_argument("--case", choices=CASES, default="cantilever_3d")
    source = opt.add_mutually_exclusive_group()
    source.add_argument("--strategy", choices=HYPOTHESES)
    source.add_argument("--strategy-file", type=Path)
    opt.add_argument("--budget", type=int, default=5)
    opt.add_argument("--fem-budget", type=int)
    opt.add_argument("--seconds", type=int, default=240)
    opt.add_argument("--seed", type=int, default=11)
    opt.add_argument("--refinement", type=int, choices=(1, 2, 3), default=1)
    opt.add_argument("--out", type=Path, required=True)
    opt.add_argument("--sandbox", choices=("process", "docker"), default="process")
    opt.add_argument("--sandbox-image")
    opt.add_argument("--trust-strategy", action="store_true",
                     help="Explicitly trust a local Python file in process mode.")
    for name, description in DELEGATED_COMMANDS.items():
        commands.add_parser(name, help=description, add_help=False)
    return parser


def _source(parser, args):
    if args.strategy_file is None:
        name = args.strategy or "random"
        return strategy_source(name), name, True
    try:
        source = args.strategy_file.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        parser.error(str(exc))
    # A heuristic research winner can be the exact trusted built-in wrapper.
    for name in HYPOTHESES:
        if source == strategy_source(name):
            return source, name, True
    if args.sandbox == "process" and not args.trust_strategy:
        parser.error("custom Python source requires --trust-strategy in process mode or --sandbox docker")
    violations = check_design_source(source)
    if violations:
        parser.error("strategy policy violation: " + "; ".join(violations))
    return source, "custom", False


def optimize(parser, args):
    fem_budget = args.budget if args.fem_budget is None else args.fem_budget
    if min(args.budget, fem_budget, args.seconds) < 1:
        parser.error("budgets and seconds must be positive")
    if args.sandbox_image is not None and args.sandbox != "docker":
        parser.error("--sandbox-image requires --sandbox docker")
    source, name, builtin = _source(parser, args)
    try:
        policy = SandboxPolicy(
            mode=args.sandbox,
            image=args.sandbox_image or "toporesearch-sandbox:latest",
            allow_strategies_helper=builtin and args.sandbox == "docker",
        )
    except ValueError as exc:
        parser.error(str(exc))
    if policy.mode == "docker":
        ok, reason = check_docker_available()
        if not ok:
            parser.error("docker sandbox unavailable: " + reason)

    out = args.out.resolve()
    try:
        out.mkdir(parents=True, exist_ok=False)
    except OSError as exc:
        parser.error(str(exc))

    protected = fingerprints()
    source_hash = hashlib.sha256(source.encode("utf-8")).hexdigest()
    (out / "strategy.py").write_text(source, encoding="utf-8")
    manifest = {
        "schema_version": SCHEMA_VERSION,
        "package_version": package_version(),
        "case": args.case,
        "problem": {**asdict(CASES[args.case]), "bc_type": CASES[args.case].bc_type},
        "strategy": name,
        "source_sha256": source_hash,
        "protected_sha256": protected,
        "seed": args.seed,
        "proposal_budget": args.budget,
        "fem_budget": fem_budget,
        "seconds": args.seconds,
        "refinement": args.refinement,
        "sandbox": asdict(policy),
    }
    save(out / "manifest.json", manifest)
    folder = out / "episode"
    start = time.monotonic()
    error = None
    trace = []
    try:
        # Use the established episode engine. Static source checks are not a
        # security boundary; custom code must be trusted or container-isolated.
        _, trace = episode(
            CASES[args.case], args.seed, args.budget, source, folder,
            start + args.seconds, fem_limit=fem_budget,
            refinement=args.refinement, sandbox=policy,
        )
    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as exc:
        error = f"{type(exc).__name__}: {exc}"
        trace_path = folder / "trace.json"
        if trace_path.is_file():
            trace = json.loads(trace_path.read_text())
    elapsed = time.monotonic() - start
    calls = sum(row["fem_calls"] for row in trace)
    best_path = folder / "best.json"
    geometry_path = folder / "best.npz"
    best = None
    if best_path.is_file() and geometry_path.is_file():
        candidate = json.loads(best_path.read_text())
        if candidate.get("feasible"):
            best = candidate
    reached = len(trace) == args.budget or calls == fem_budget
    if fingerprints() != protected:
        error = "protected evaluator changed during execution"
        best = None
    if not reached and error is None:
        error = "episode ended before a budget boundary"
    if best is None and error is None:
        error = "no feasible candidate"
    status = "complete" if best is not None and error is None else (
        "partial" if best is not None else "failed"
    )
    artifacts = {
        "manifest": str(out / "manifest.json"),
        "strategy": str(out / "strategy.py"),
        "summary": str(out / "summary.json"),
    }
    if (folder / "trace.json").is_file():
        artifacts["trace"] = str(folder / "trace.json")
    if best is not None:
        artifacts.update(best_metrics=str(best_path), best_geometry=str(geometry_path))
    warnings = ["Research benchmark only; not a structural safety or manufacturing certification."]
    if not builtin and policy.mode == "process":
        warnings.append("Trusted-local process execution is not a security sandbox.")
    failed_proposals = sum(bool(row.get("error")) for row in trace)
    if failed_proposals:
        warnings.append(f"{failed_proposals} proposals reported errors; inspect the trace.")
    result = {
        "schema_version": SCHEMA_VERSION,
        "command": "optimize",
        "status": status,
        "case": args.case,
        "strategy": name,
        "metrics": {
            "compliance": best["compliance"] if best is not None else None,
            "proposals": len(trace),
            "fem_calls": calls,
            "runtime_seconds": elapsed,
            "budget_reached": reached,
        },
        "artifacts": artifacts,
        "warnings": warnings,
        "error": error,
    }
    save(out / "summary.json", result)
    return result


def main(argv=None):
    raw_args = list(sys.argv[1:] if argv is None else argv)
    if raw_args and raw_args[0] in DELEGATED_COMMANDS:
        return legacy_cli.main(raw_args)
    parser = build_parser()
    args = parser.parse_args(raw_args)
    result = capabilities() if args.command == "capabilities" else optimize(parser, args)
    print(json.dumps(result, indent=2, allow_nan=False))
    return 0 if result["status"] == "complete" else 1


if __name__ == "__main__":
    sys.exit(main())
