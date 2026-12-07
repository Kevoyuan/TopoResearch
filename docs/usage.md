# CLI Reference, LLM Adapters & Container Sandbox

This document collects the command reference, external LLM editor recipes and optional
Docker container isolation moved out of the root [README.md](../README.md). For the
coding-agent workspace contract, see [agent_interface.md](agent_interface.md).

## Installation

Use Python 3.9-3.12 (verified on Python 3.12.13) in a fresh virtual environment:

```sh
python3.12 -m venv .venv && source .venv/bin/activate
python -m pip install -r requirements.txt -e '.[dev,visualization]'
```

Optional extras are declared in `pyproject.toml`.

## CLI command reference

| Command | Role |
| --- | --- |
| `toporesearch prepare` | Print the case definitions |
| `toporesearch benchmark` | Evaluate the solid design domain for one case |
| `toporesearch optimize` | Run one strategy episode and write a summary |
| `toporesearch generate` | Run one baseline strategy episode |
| `toporesearch research` | Run the outer keep/discard algorithm discovery loop |
| `toporesearch demo` | Short deterministic heuristic research loop and static report |
| `toporesearch report` | Render static figures from an existing research run |
| `toporesearch validate` | Re-evaluate a frozen winner on the held-out bracket and multi-load cases |
| `toporesearch compare` | Compare frozen algorithms under common budgets |
| `toporesearch replay` | Independently replay a saved binary geometry in FEM |
| `toporesearch simp` | CPU SIMP baseline and mesh-refinement check |
| `toporesearch api-editor` | OpenAI-compatible LLM API or local Ollama editor adapter |
| `toporesearch codex-editor` | Codex CLI workspace-write editor adapter |
| `toporesearch exchange-editor` | Model-agnostic file-exchange editor adapter |

## Running external LLM coding agents

```sh
export LLM_API_KEY="sk-..."
toporesearch research --agent coding --iterations 10 --budget 5 --fem-budget 240 \
  --refinement 2 --out runs/api --agent-env LLM_API_KEY \
  --agent-command toporesearch api-editor \
  --base-url https://api.openai.com/v1 --model gpt-4.1-mini
```

Local Ollama or vLLM needs no API key:

```sh
toporesearch research --agent coding --iterations 10 --budget 5 --fem-budget 240 \
  --refinement 2 --out runs/ollama \
  --agent-command toporesearch api-editor --base-url http://localhost:11434/v1 --model qwen2.5-coder:14b
```

Codex CLI (install and authenticate it separately, then forward the environment it needs):

```sh
toporesearch research --agent coding --iterations 20 --budget 5 --fem-budget 420 \
  --seconds 21600 --experiment-seconds 900 --patience 20 --out runs/codex \
  --agent-env HOME --agent-env CODEX_HOME \
  --agent-command toporesearch codex-editor
```

Use `toporesearch exchange-editor` to delegate edits to any external agent, subagent or
human-in-the-loop workflow without binding to a provider SDK.

## Optional Docker container sandbox

```sh
docker build -f Dockerfile.sandbox -t toporesearch-sandbox:latest .

toporesearch research --sandbox docker --sandbox-image toporesearch-sandbox:latest \
  --agent coding --iterations 10 --budget 5 --fem-budget 240 \
  --refinement 2 --out runs/docker-study \
  --agent-command toporesearch api-editor --base-url https://api.openai.com/v1 --model gpt-4.1-mini
```

The same flags are supported by `toporesearch compare` and preserved inside frozen
comparison manifests for replay. Container mode fails closed when Docker is unavailable.

## Reproducing published studies and figures

All published studies use single-threaded BLAS for deterministic CPU benchmarking and
append-only run directories:

```sh
pytest -q

OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1 \
  python results/phase8-controls/run_study.py --publish

OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1 \
  python results/phase9-ablation/run_ablation.py --publish

OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1 \
  python results/phase9-outer-loop/run_outer_study.py --publish

python scripts/generate_readme_figures.py
```
