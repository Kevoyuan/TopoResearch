---
name: toporesearch
description: Use TopoResearch to run predefined structural topology optimization benchmarks, apply existing or locally discovered algorithms, compare strategies at matched budgets, or conduct controlled autonomous algorithm research. Not for industrial CAD design, arbitrary load cases, physical safety certification, or manufacturing validation.
---

# TopoResearch

Use the CLI as the source of truth for computation. The agent plans and interprets; the fixed FEM evaluator measures feasibility and compliance.

## Discover and prepare

- Check `toporesearch-agent capabilities` and `toporesearch prepare`.
- If missing, inspect the repository and install it in a Python virtual environment with `python -m pip install -e '.[visualization]'` from the repository root.
- Select an actual supported case; never silently approximate an unsupported geometry or boundary condition.
- Agree or state assumptions about the proposal budget, FEM budget, wall time, seed, and refinement. Use a new output directory for each experiment.
- For command syntax use `--help`. Do not guess options.

## Optimize or research?

For a request to optimize a supported case using an existing strategy, run the optimization directly. Do not start expensive LLM research unless the user asks to investigate or improve an algorithm.

```sh
toporesearch-agent optimize --case cantilever_3d --strategy hybrid \
  --budget 25 --fem-budget 25 --seconds 240 --refinement 2 --seed 11 \
  --out runs/agent-opt-001
```

If applying a standalone locally discovered strategy:

```sh
toporesearch-agent optimize --case cantilever_3d \
  --strategy-file runs/research/accepted.py --sandbox docker \
  --budget 25 --fem-budget 25 --seconds 240 --refinement 2 --seed 11 \
  --out runs/agent-opt-002
```

Docker mode needs the project's sandbox image built locally. See the repository's `docs/usage.md`. Only use `--trust-strategy` for explicitly trusted local Python sources; process mode is not a security sandbox. Never silently fall back from Docker to process mode. A source from another agent is not inherently trusted.

For algorithm discovery, read `docs/agent_interface.md` and `docs/usage.md` in the repository. Use `toporesearch research` for the outer algorithm loop, not repeated unconstrained optimization. Use `toporesearch compare` to freeze and compare candidates at matched budgets; consult its help for options. Use held-out evaluation only after freezing a development winner, never as feedback for modifying that winner. Historical runs must use their recorded evaluator revision.

## Verification and stop conditions

- Treat exit 0 as a completed run, exit 1 as partial or failed, and exit 2 as invalid input/preflight failure for the agent CLI.
- Parse stdout JSON on completed executions. Check `status`, `error`, `warnings`, actual `fem_calls`, `proposals`, and `budget_reached`. Invalid arguments may produce a diagnostic on stderr instead.
- Read the manifest, trace and best-metrics artifact paths returned by the tool. A missing best geometry or a failed run is not a usable design. A partial result is provisional, never a completed experiment.
- For a reproducible candidate, independently replay its saved geometry with `toporesearch replay CASE NPZ --refinement N` using the returned case and geometry path. Report the measured compliance, feasibility, actual budget and refinement; never invent metrics.
- For comparing algorithms, use the same case, seed set, refinement, and budget type. Report variance and runtime separately; equal FEM calls do not imply equal wall time.
- Do not change the protected FEM/evaluator, relax requirements after seeing results, edit archived evidence, overwrite a run, or claim a benchmark result certifies a real structure.
- Stop at the agreed budget or when the tool reports an error. Ask before increasing a budget or changing the scientific question. Report unsupported tasks rather than routing them into an arbitrary benchmark.

Return a concise result with the command, assumptions, status, metrics, artifact paths, and limitations. No successful execution claim without tool evidence.
