# TopoResearch

*Autonomous algorithm discovery for physics-constrained structural optimization.*

![TopoResearch autonomous ratchet progress and 3D von Mises stress evolution](docs/teaser.png)

Inspired by [Karpathy's autoresearch](https://github.com/karpathy/autoresearch), TopoResearch replaces GPU model training with CPU finite element analysis (FEA). Instead of asking an AI agent to generate a single structure, we give it a small, self-contained topology optimization codebase and let it iteratively modify the *optimization algorithm* itself under fixed computational budgets—pure CPU (`numpy` + `scipy`), zero model training, and no hidden test server.

Rather than claiming universal superiority over classical optimizers, this project investigates where autonomous algorithm discovery works, where it fails, and how physical priors, numerical accuracy, compute budgets, and boundary-condition transfer govern the outcome.

## How it works

An agent edits one file, `design.py`, which implements `propose_design(request)` and
returns a binary mask. `toporesearch/engine.py` evaluates each edit in an isolated worker
and keeps a revision only when it is feasible and lowers compliance; everything else is
rolled back and journalled. `toporesearch/assets/program.md` is the brief handed to the
agent. Read [docs/agent_interface.md](docs/agent_interface.md) for the editor contract.

## What we found

Across 9 phases of controlled experiments (independent `scikit-fem 12.0.2`
cross-verification, classical baselines, 3,000-call ablation, and matched-budget
outer-loop controls):

- **Numerical agreement is machine-precision**: internal P1 FEM matches independent `scikit-fem` P1 to within `4.45e-12` max relative compliance error (`1.26e-12` in Phase 8; `7.48e-13` on non-cantilever held-out tests).
- **Evaluator accuracy beats search cleverness**: on 1.0 mm coarse grids, agents reliably overfit mesh artifacts and regressed on fine-mesh blind tests; switching to 0.5 mm (`--refinement 2`) fixed ranking inversion.
- **Initialization vs. feedback split**: 3,000-call component ablation shows ~98% of the discovered `phase6` algorithm's gain on rectangular cantilevers comes from its Call-1 load-aware prior, whereas on L-brackets and holed domains subsequent strain-energy BESO feedback drives the real gains (`-41.8%` from Call 1 to Call 100 on `holed_cantilever_z`). High-budget plateaus come from `staleness` saturation (`42–67` duplicate proposals per 100 calls).
- **Priors can fail sharply across boundary conditions**: transferring the cantilever-tuned `phase6` algorithm to a slender simply-supported bridge (`bridge_heldout_long`) caused a **`+23.0%`** compliance regression relative to `reference_beso`.
- **LLM outer-loop discovery has higher peak potential, but high cost and variance**: under a matched 144-FEM-call development budget on non-cantilever domains from a common `reference_beso` start, the best LLM trajectory (`llm_codex_run2`) gained **`+7.18%`** on dev (vs. `+4.79%` random genome, `+2.30%` evolutionary genome) and ranked 1st on both unseen bridges—but LLM runs took **`~15.6×`** longer wall-clock time (`623.4 s` and `145k–199k` tokens vs. `39.9 s` and `0` tokens), exhibited single-run regression on unseen biaxial loading (`llm_codex_run1`: `+7.0%`), and did **not** establish superior average held-out performance over non-LLM search in this small sample.

![Phase 9 outer-loop cost and held-out generalization trade-off](docs/figures/outer_loop_tradeoff.png)

## Quickstart

Requires Python 3.9+ (tested on 3.12):

```sh
python3.12 -m venv .venv && source .venv/bin/activate
python -m pip install -r requirements.txt -e '.[visualization]'

toporesearch demo --out runs/demo
toporesearch compare --research-run runs/demo --suite heldout --mode both --budget 5 --max-proposals 25 --out runs/compare
```

For external LLM agents (OpenAI-compatible API, Ollama/vLLM, Codex CLI, `exchange-editor`), the full CLI reference, Docker container sandbox (`--sandbox docker`), and study reproduction scripts, see **[docs/usage.md](docs/usage.md)**.

## Experiment log (Phases 1–9)

| Phase | Question | Key result | Report |
| :---: | --- | --- | --- |
| 1–2 | Can a coding agent improve an optimizer autonomously? | Dev dropped `6.89%`, but trailed initial heuristic on fine-mesh transfer | [study](results/autonomous-study/README.md) |
| 3 | Are gains reproducible? | 3 runs gained `8.1%–10.4%` on coarse dev; confirmed coarse-grid overfitting | [phase 3](results/phase3-replication/README.md) |
| 4 | Does evaluator resolution fix ranking? | 0.5 mm (`--refinement 2`) fixed ranking inversion and Case A regression | [phase 4](results/phase4-fine-mesh/README.md) |
| 5 | Does multi-load dev close the gap with SIMP? | Beat 480-solve random control; matched `simp-100` on Case B, exposed uniaxial/biaxial trade-off | [phase 5](results/phase5-multiload-dev/README.md) |
| 6 | Does exposing `load_axes` resolve the trade-off? | Model-agnostic `exchange-editor` discovered load-aware prior + BESO, beating `simp-100` on both cases in 25 calls | [phase 6](results/phase6-load-aware/README.md) |
| 7 | Does the frozen strategy transfer to new sizes? | Cleared preregistered 3-pt margin at 0.5 mm and 0.333 mm in 3 of 4 configs | [phase 7](results/phase7-transfer/README.md) |
| 8 | Does it hold against strong non-LLM controls & Q1? | `scikit-fem` P1 verified (`1.26e-12`); led 4/5 cases on P1 & Q1 (`rectangle_yz` Q1 slightly favored `general_simp`) | [phase 8](results/phase8-controls/README.md) |
| 9 | What drives gains & what does the LLM add? | Prior vs. BESO regime split (`4.45e-12`), `+23.0%` BC overfit, `+7.18%` peak vs. `15.6×` cost & mean variance | [ablation](results/phase9-ablation/README.md) · [outer-loop](results/phase9-outer-loop/README.md) |

Deeper documentation: [Technical Report (ZH)](docs/technical_report.md) · [Coding-Agent Contract](docs/agent_interface.md) · [CLI & Docker Usage](docs/usage.md) · [Limitations](docs/limitations.md). Historical evaluator checkouts: `v2.1.0` (Phases 8–9), `v2.0.0` (Phase 6), `archive/v1-multibackend` (Phases 1–3 & archived multi-backend prototypes).

## Scope & license

TopoResearch is exploratory research software for small linear-elastic voxel benchmarks (`< 500` cells) and does not certify structural safety or manufacturability. Default `--sandbox process` is for trusted-local runs; use `--sandbox docker` ([Dockerfile.sandbox](Dockerfile.sandbox)) for untrusted generated code. MIT-licensed ([LICENSE](LICENSE)).
