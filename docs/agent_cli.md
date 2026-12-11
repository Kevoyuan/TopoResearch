# Unified CLI

`topores` is the public CLI for both optimization and autonomous research.
It implements `capabilities` and `optimize` with versioned JSON contracts,
and delegates all other commands to the original research CLI without changing
its protected evaluator files. Humans and coding agents use the same commands.

## Install

From the repository root in an activated Python virtual environment:

```sh
python -m pip install -e '.[visualization]'
topores capabilities
```

The [portable Agent Skill](../skills/toporesearch/SKILL.md) contains routing rules
and verification steps for coding agents. It has no additional runtime dependency.
Use the skill directory as a local Agent Skill, or instruct an agent to read the
file. This project does not install an MCP server.

## Discover and choose a workflow

```sh
topores --help
topores capabilities
topores prepare
topores research --help
topores compare --help
```

Use `optimize` or `simp` to apply existing methods, and `research` to
discover an algorithm. See the [full command reference](usage.md#cli-command-reference)
for research, comparison, validation, replay, reporting and editor adapters.
Delegated commands retain their existing flags, output formats and exit semantics;
their help and diagnostics may still show the historical executable name.

## Apply a strategy

```sh
topores optimize --case cantilever_3d --strategy hybrid \
  --budget 25 --fem-budget 25 --seconds 240 --seed 11 --refinement 2 \
  --out runs/agent-opt-001
```

Use `capabilities` or `optimize --help` to discover available cases and strategies.
The proposal budget and the charged FEM-call budget are separate upper bounds;
infeasible or invalid proposals do not necessarily consume a FEM call.
The wall-clock bound applies to the optimization episode, not installation,
container preflight or artifact finalization. A complete run reaches at least
one budget boundary and produces a feasible candidate; it does not imply
global optimality, convergence, or full evaluation of every possible design.

To apply a standalone Python strategy from a local research run:

```sh
docker build -f Dockerfile.sandbox -t toporesearch-sandbox:latest .
topores optimize --case cantilever_3d \
  --strategy-file runs/research/accepted.py --sandbox docker \
  --budget 25 --fem-budget 25 --seconds 240 --seed 11 --refinement 2 \
  --out runs/agent-opt-002
```

The `--strategy-file` interface accepts standalone `propose_design(request)`
code and exact built-in wrappers. It is an application run, not a verification
that a file was the accepted winner of a historical research experiment.
For historical provenance and validation, use the existing research/compare
workflow at the original evaluator revision.

Custom files pass a static policy check before execution. Static checking is
not a security boundary. Default process isolation is trusted-local only:
custom files require an explicit `--trust-strategy` opt-in or Docker.
Docker requires a working daemon and an available sandbox image; there is no
host fallback. Do not execute code from an agent or a third party as trusted
unless you have explicitly assessed it. See [limitations](limitations.md)
and [Docker usage](usage.md#optional-docker-container-sandbox).

## Machine-readable results (schema 1.0)

`capabilities` returns the available commands, options and benchmark scope.
`optimize` returns a JSON object with:

| Field | Meaning |
| --- | --- |
| `schema_version` | Output contract version |
| `command`, `case`, `strategy` | Requested operation and selected strategy |
| `status` | `complete`, `partial`, or `failed` |
| `metrics` | Compliance (nullable), actual proposals, FEM calls, episode runtime and budget boundary flag |
| `artifacts` | Absolute paths to manifest, source, summary, trace and available best-result files |
| `warnings` | Research scope, process trust and proposal errors |
| `error` | Failure/partial-result explanation or null |

For the versioned optimization command, exit codes: 0 complete; 1 partial or failed; 2 invalid arguments or preflight
failure. Invalid arguments may emit an argparse diagnostic on stderr rather
than JSON. Unexpected filesystem or interpreter failures may terminate without
a summary. Check the exit code and JSON status together.

Each application uses a new output directory; an existing directory is never
overwritten. The manifest records the case, problem definition, source hash,
evaluator fingerprints, budgets, seed, refinement and sandbox configuration.
The source is snapshotted as `strategy.py`. The episode directory retains the
trace and the best geometry/metrics when available. `summary.json` mirrors the
stdout result.

## Verify results

A successful run means the existing evaluator found a feasible benchmark
candidate within the specified limits. Replay a geometry independently using
the same case and refinement:

```sh
topores replay cantilever_3d runs/agent-opt-001/episode/best.npz --refinement 2
```

Use `topores compare` and `topores research` for controlled
algorithm comparison and discovery. Keep development and held-out evidence
separate. Do not interpret compliance improvement as a manufacturing or
structural safety certification.

## Compatibility

The original `toporesearch` executable remains available for compatibility.
In particular, `toporesearch optimize` retains its original output layout and
flags; `topores optimize` requires a new `--out` directory and returns schema 1.0.
Do not treat the two optimization output layouts as interchangeable.
Historical checkouts and archived reproduction commands keep their original names.
Existing research records, replay rules, and protected evaluator fingerprints
are not rewritten. Adding the interface does not expand the physical problem
scope or imply that earlier research results have been revalidated.
