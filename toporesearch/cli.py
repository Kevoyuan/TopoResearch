"""Command-line interface for design and algorithm experiments."""

import argparse
from dataclasses import asdict
import hashlib
import importlib
import json
from pathlib import Path
import subprocess
import sys
import time

import numpy as np
from .engine import HYPOTHESES, episode, run, save, strategy_source
from .fem import evaluate
from .problems import CASES

DISPATCH = {
    "simp": ("toporesearch.simp", "CPU SIMP baseline and mesh-refinement check"),
    "api-editor": ("toporesearch.api_editor", "OpenAI-compatible LLM API / local Ollama editor adapter"),
    "codex-editor": ("toporesearch.codex_editor", "External Codex CLI editing adapter"),
    "exchange-editor": ("toporesearch.exchange_editor", "Model-agnostic file-exchange editor adapter"),
}


def evaluate_episode(problem, seed, budget, source, folder, deadline, *, refinement=1, sandbox=None):
    """Preserve partial trace and return an explicit outcome on timeout."""
    error = None
    try:
        kwargs = {"refinement": refinement} if refinement != 1 else {}
        if sandbox is not None:
            kwargs["sandbox"] = sandbox
        best, trace = episode(problem, seed, budget, source, folder, deadline, **kwargs)
    except (TimeoutError, subprocess.TimeoutExpired) as exc:
        error = f"{type(exc).__name__}: {exc}"
        path = folder / "trace.json"
        trace = json.loads(path.read_text()) if path.is_file() else []
        path = folder / "best.json"
        best = {"score": json.loads(path.read_text())["compliance"]} if path.is_file() else None
    status = ("partial" if best else "failed") if error else ("complete" if best else "failed")
    return dict(
        status=status,
        compliance=best["score"] if best else None,
        fem_calls=sum(r["fem_calls"] for r in trace),
        error=error,
    )


def _sandbox_policy_from_args(parser, args, *, allow_strategies_helper: bool, freeze_only: bool = False):
    if args.sandbox_image is not None and args.sandbox != "docker":
        parser.error("--sandbox-image requires --sandbox docker")
    if args.sandbox is None:
        return None
    from .sandbox import SandboxPolicy, check_docker_available

    policy = SandboxPolicy(
        mode=args.sandbox,
        image=args.sandbox_image or "toporesearch-sandbox:latest",
        allow_strategies_helper=(allow_strategies_helper and args.sandbox == "docker"),
    )
    if not freeze_only and policy.mode == "docker":
        ok, reason = check_docker_available()
        if not ok:
            parser.error(f"docker sandbox unavailable: {reason}")
    return policy


def build_parser():
    parser = argparse.ArgumentParser(prog="toporesearch")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("prepare")
    rep = commands.add_parser("replay", help="Independently replay a saved binary geometry (.npz)")
    rep.add_argument("case", choices=CASES)
    rep.add_argument("npz", type=Path)
    rep.add_argument("--refinement", type=int, choices=(1, 2, 3), default=1)
    for name in ("benchmark", "optimize", "generate", "research", "demo", "report", "validate"):
        sub = commands.add_parser(name)
        sub.add_argument(
            "--out",
            type=Path,
            default=Path("runs")
            / ("research" if name in ("report", "validate") else name),
        )
        if name in ("benchmark", "optimize", "generate"):
            sub.add_argument("--case", choices=CASES, default="cantilever_3d")
        if name in ("optimize", "generate"):
            sub.add_argument("--strategy", choices=HYPOTHESES, default="random")
            sub.add_argument("--budget", type=int, default=5)
            sub.add_argument("--seed", type=int, default=11)
            sub.add_argument("--refinement", type=int, choices=(1, 2, 3), default=1)
            sub.add_argument("--sandbox", choices=("process", "docker"), default=None)
            sub.add_argument("--sandbox-image", default=None)
        if name in ("research", "demo"):
            sub.add_argument(
                "--agent", choices=("heuristic", "coding"), default="heuristic"
            )
            sub.add_argument("--iterations", type=int, default=5)
            sub.add_argument("--budget", type=int, default=5)
            sub.add_argument("--fem-budget", type=int, default=150)
            sub.add_argument("--seconds", type=int, default=240)
            sub.add_argument("--experiment-seconds", type=int, default=90)
            sub.add_argument("--patience", type=int, default=5)
            sub.add_argument("--refinement", type=int, choices=(1, 2, 3), default=1)
            sub.add_argument("--design", type=Path)
            sub.add_argument("--sandbox", choices=("process", "docker"), default=None)
            sub.add_argument("--sandbox-image", default=None)
            sub.add_argument(
                "--agent-env", action="append", default=[], metavar="NAME",
                help="Forward an environment variable to the coding editor only; repeat as needed.",
            )
            sub.add_argument("--agent-command", nargs=argparse.REMAINDER)
    comp = commands.add_parser("compare", help="Compare frozen algorithms under common budgets")
    comp.add_argument("--out", type=Path, default=Path("runs/compare"))
    comp.add_argument("--suite", choices=("development", "heldout"))
    comp.add_argument("--mode", choices=("proposals", "fem", "both"))
    comp.add_argument("--budget", type=int)
    comp.add_argument("--max-proposals", type=int, dest="proposal_cap")
    comp.add_argument("--seeds", nargs="+", type=int)
    comp.add_argument("--episode-seconds", type=int, dest="seconds",
                      help="Wall-clock limit for each search and separately for each audit")
    comp.add_argument("--refinement", type=int, choices=(1, 2, 3), help="Search mesh refinement")
    comp.add_argument("--audit-refinement", type=int, choices=(1, 2, 3),
                      help="Re-solve each winning mask once on this mesh and score it")
    comp.add_argument("--sandbox", choices=("process", "docker"), default=None)
    comp.add_argument("--sandbox-image", default=None)
    candidate = comp.add_mutually_exclusive_group()
    candidate.add_argument("--research-run", type=Path)
    candidate.add_argument("--strategy-file", type=Path, help="Local trusted Python strategy to freeze")
    freeze = comp.add_mutually_exclusive_group()
    freeze.add_argument("--freeze-only", action="store_true", help="Save inputs without running any simulations")
    freeze.add_argument("--manifest", type=Path, help="Run a frozen config.json and its sibling sources directory")
    for name, (_, desc) in DISPATCH.items():
        commands.add_parser(name, help=desc, add_help=False)
    return parser


def main(argv=None) -> int:
    raw_args = list(sys.argv[1:] if argv is None else argv)
    if raw_args and raw_args[0] in DISPATCH:
        cmd = raw_args[0]
        module_name, _ = DISPATCH[cmd]
        prev_argv = sys.argv
        sys.argv = [f"toporesearch {cmd}", *raw_args[1:]]
        try:
            res = importlib.import_module(module_name).main()
            return 0 if res is None else int(res)
        finally:
            sys.argv = prev_argv
    parser = build_parser()
    args = parser.parse_args(raw_args)
    exit_code = 0
    if args.command == "compare":
        from .comparison import compare, replay_comparison, suite_status

        options = {
            key: value for key, value in vars(args).items()
            if key not in {"command", "out", "manifest", "freeze_only", "sandbox", "sandbox_image"} and value is not None
        }
        if args.manifest is not None and options:
            parser.error("--manifest takes its comparison settings from the frozen config")
        sandbox_policy = _sandbox_policy_from_args(
            parser, args, allow_strategies_helper=True, freeze_only=args.freeze_only
        )
        try:
            comp_kwargs = {"sandbox": sandbox_policy} if sandbox_policy is not None else {}
            result = (
                replay_comparison(args.out, args.manifest, **comp_kwargs)
                if args.manifest is not None
                else compare(args.out, freeze_only=args.freeze_only, **options, **comp_kwargs)
            )
        except (ValueError, OSError, KeyError, TypeError, RuntimeError) as exc:
            parser.error(str(exc))
        status = "frozen" if args.freeze_only else suite_status(result)
        save(args.out / "cli_status.json", dict(status=status))
        exit_code = int(status not in {"complete", "frozen"})
    elif args.command == "prepare":
        result = [asdict(p) for p in CASES.values()]
    elif args.command == "replay":
        with np.load(args.npz, allow_pickle=False) as data:
            result, _ = evaluate(CASES[args.case], data["mask"], refinement=args.refinement)
    elif args.command == "benchmark":
        p = CASES[args.case]
        result, fields = evaluate(p, p.domain())
        args.out.mkdir(parents=True, exist_ok=False)
        save(args.out / "metrics.json", result)
        np.savez_compressed(args.out / "solid.npz", **fields)
    elif args.command in ("optimize", "generate"):
        if args.budget < 1:
            parser.error("--budget must be positive")
        ep_kwargs = {"refinement": args.refinement}
        policy = _sandbox_policy_from_args(parser, args, allow_strategies_helper=True)
        if policy is not None:
            ep_kwargs["sandbox"] = policy
        args.out.parent.mkdir(parents=True, exist_ok=True)
        result = evaluate_episode(
            CASES[args.case], args.seed, args.budget, strategy_source(args.strategy),
            args.out, time.monotonic() + 240, **ep_kwargs,
        )
        save(args.out / "summary.json", result)
        exit_code = int(result["status"] != "complete")
    elif args.command == "report":
        from .report import render

        result = render(args.out)
    elif args.command == "validate":
        # Explicit final assessment only. Winner is frozen and development memory stays separate.
        config = json.loads((args.out / "config.json").read_text())
        source = (args.out / "accepted.py").read_text()
        from .engine import fingerprints

        summary = json.loads((args.out / "summary.json").read_text())
        if not summary.get("winner") or summary.get("status") != "complete":
            parser.error("research run has no complete accepted strategy")
        winner = json.loads((args.out / summary["winner"] / "metrics.json").read_text())
        if (
            hashlib.sha256(source.encode()).hexdigest() != winner["source_sha256"]
            or fingerprints() != config["protected_sha256"]
        ):
            parser.error(
                "accepted strategy or evaluation harness changed after development"
            )
        dest = args.out / "final"
        dest.mkdir()
        results = []
        for name in ("bracket_3d", "multi_load"):
            row = evaluate_episode(
                CASES[name], 47, config["candidates_per_case"],
                source, dest / name, time.monotonic() + 120,
                refinement=config.get("refinement", 1),
            )
            results.append(dict(case=name, seed=47, **row))
        save(dest / "summary.json", results)
        status = (
            "complete"
            if all(r["status"] == "complete" for r in results)
            else ("partial" if any(r["compliance"] is not None for r in results) else "failed")
        )
        save(dest / "cli_status.json", dict(status=status))
        exit_code = int(status != "complete")
        result = results
    else:
        if (args.agent == "coding") != bool(args.agent_command):
            parser.error("coding mode requires --agent-command")
        if args.agent_env and args.agent != "coding":
            parser.error("--agent-env requires coding mode")
        if any(not name.isidentifier() for name in args.agent_env):
            parser.error("--agent-env takes variable names, not values")
        default_design = Path("design.py")
        initial = args.design or (default_design if default_design.exists() else None)
        run_kwargs = dict(agent_env=args.agent_env, refinement=args.refinement)
        policy = _sandbox_policy_from_args(
            parser, args, allow_strategies_helper=(args.agent == "heuristic")
        )
        if policy is not None:
            run_kwargs["sandbox"] = policy
        result = run(
            args.out,
            args.iterations,
            args.budget,
            args.fem_budget,
            args.seconds,
            args.patience,
            args.agent_command,
            initial,
            args.experiment_seconds,
            **run_kwargs,
        )
        if args.command == "demo" and result["status"] == "complete":
            try:
                from .report import render

                render(args.out)
            except ModuleNotFoundError as exc:
                if exc.name != "matplotlib":
                    raise
        exit_code = int(result["status"] != "complete")
    print(json.dumps(result, indent=2))
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
