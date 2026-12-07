# Terminal coding-agent contract

Use an executable wrapper for a trusted local editor. The command is passed as an
argument vector:

```sh
toporesearch research --agent coding --budget 5 --iterations 3 --fem-budget 60 \
  --out runs/editor --agent-command /absolute/path/to/editor-wrapper
```

After the baseline the wrapper receives a temporary working directory holding the
accepted `design.py`, the human `program.md` and the development `history.json`; it
writes `hypothesis.md` and edits `design.py`. The controller runs the trials, journals
the decisions and supplies the accepted source to the next agent.

The default CPU workflow needs no LLM. The outer-loop study reports two Codex
trajectories beside the non-LLM controls, with their token counts in
`results/phase9-outer-loop/summary.json`. For a live provider the wrapper must capture
its own usage and billing records.

## Security boundary

The default `--sandbox process` worker is a trusted-local boundary, not a hard sandbox:
outside the proposal workspace, code still has the operating-system user's filesystem and
network permissions. Untrusted editors need an externally isolated runner with read-only
inputs, restricted networking, no credentials and memory/disk limits
(`--sandbox docker`, see [usage.md](usage.md)).

`toporesearch/policy.py` refuses the imports, file access and process creation a
proposal would need to run a private solver or read held-out artifacts. It is a guard
against accidents and casual bypasses, not a proof of containment: an in-process FEM call
made by a determined adversary cannot be accounted for by this protocol.

## Built-in adapters

`toporesearch api-editor`, `toporesearch codex-editor` and
`toporesearch exchange-editor` implement the contract above; run
`toporesearch <adapter> --help` for their options. Only the editor receives explicitly
forwarded environment values (`--agent-env NAME`); the proposal worker never does.

```sh
export LLM_API_KEY="sk-..."
toporesearch research --agent coding --iterations 10 --budget 5 --fem-budget 240 \
  --refinement 2 --agent-env LLM_API_KEY \
  --agent-command toporesearch api-editor --base-url https://api.openai.com/v1 --model gpt-4.1-mini
```

```sh
toporesearch research --agent coding --iterations 3 --budget 5 --fem-budget 60 \
  --seconds 900 --experiment-seconds 300 \
  --agent-env HOME --agent-env CODEX_HOME \
  --agent-command toporesearch codex-editor
```
