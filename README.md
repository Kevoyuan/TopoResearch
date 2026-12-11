# TopoResearch

**AI that explores better engineering algorithms, not just better engineering designs.**

*Autonomous algorithm discovery for physics-constrained structural optimization.*

![TopoResearch autonomous ratchet progress and 3D von Mises stress evolution](docs/teaser.png)

Can an LLM coding agent discover a better topology optimization strategy than conventional algorithm search, under the same finite element analysis (FEA) budget?

Inspired by [Karpathy's autoresearch](https://github.com/karpathy/autoresearch), TopoResearch replaces GPU training experiments with CPU structural mechanics experiments. The agent edits the **optimization algorithm itself**, rather than generating a single part. A fixed evaluator measures compliance and feasibility, retaining improvements and recording failures.

Pure CPU (NumPy + SciPy). No model training. No hidden test server. An LLM is optional for the deterministic demo and non-LLM controls.

**Start here:** [Run a demo](#quickstart) · [Research findings](#what-we-found) · [Reproduce the studies](docs/usage.md#reproducing-published-studies-and-figures)

## Where it fits

| Approach | What is optimized? | Role of AI |
| --- | --- | --- |
| SIMP / BESO | Material distribution | None required |
| Generative engineering design (e.g. [LoadPath](https://github.com/connorwhite-online/loadpath)) | A component for specified loads and constraints | Formulates and orchestrates design tasks |
| AI CAD | Geometry or parametric CAD code | Generates and repairs geometry |
| Karpathy's autoresearch | Model-training code and performance | Edits training code |
| **TopoResearch** | **Structural optimization algorithms** | **Edits algorithm code and tests it in controlled physics experiments** |

TopoResearch is a research testbed, not a production CAD or generative design tool. Its goal is to understand when algorithm discovery succeeds, why it fails, and whether any improvement transfers to unseen engineering problems.

## How it works

```mermaid
flowchart TD
    P["Research brief: program.md"] --> A["Coding agent: hypothesis + design.py"]
    A --> B
    subgraph E["Fixed evaluator · inner loop"]
        B["Candidate optimization policy"] --> C["Propose material distribution"]
        C --> D["FEM + feasibility checks"]
        D -->|"Feedback / remaining budget"| C
    end
    D -->|"Episode result"| R{"Feasible and improved?"}
    R -->|"Yes"| K["Keep candidate"]
    R -->|"No"| J["Discard / roll back"]
    K --> H["Journal experiment"]
    J --> H
    H -->|"Next research iteration"| A
    K -.-> V["Frozen algorithm: held-out tests and controls"]
```

The **outer loop** changes the algorithm; the **inner loop** changes the structure. Only the evaluator determines acceptance.

- The agent receives the accepted `design.py`, human-authored `program.md` and development `history.json`. It writes a hypothesis and edits `design.py`.
- `propose_design(request)` returns a binary material mask. The controller (`toporesearch/engine.py`) evaluates the proposal in an isolated worker, records the experiment and accepts only feasible compliance improvements.
- Frozen algorithms can then be compared against classical baselines and non-LLM search, at common FEM budgets, on held-out problems. Held-out results are not the development acceptance criterion.

See the [coding-agent contract](docs/agent_interface.md) for the precise interface and isolation limits.

## A discovery in practice: load-aware initialization

A policy that works for one loading configuration may fail on another. After Phase 5 exposed a uniaxial/biaxial trade-off, Phase 6 made load-axis information available to the agent.

1. **Discovery:** three independent agent runs converged on deterministic load-aware geometry initialization combined with strain-energy BESO feedback.
2. **Test:** one frozen Phase 6 policy outperformed the 100-solve SIMP baseline on both blind fine-mesh cantilever cases using 25 FEM solves per case pair (as reported in the study).
3. **Explain:** later ablation attributed about 98% of the rectangular-cantilever gain to the first-call physical prior; on holed and L-bracket domains, feedback refinement mattered more.
4. **Challenge:** the cantilever-tuned policy regressed by 23.0% in compliance relative to reference BESO on a particular held-out slender simply-supported bridge.

The lesson is not that an LLM has replaced SIMP. It is that experimental controls can expose **what the agent actually discovered, why it worked, and where it stops working**.

[Phase 6 discovery](results/phase6-load-aware/README.md) · [Phase 9 ablation](results/phase9-ablation/README.md)

## Quickstart

One CLI, two workflows: optimization and autonomous research.

Requires Python 3.9+ (tested on 3.12). From a terminal with Python 3.12 installed:

```sh
git clone https://github.com/Kevoyuan/TopoResearch.git
cd TopoResearch
python3.12 -m venv .venv && source .venv/bin/activate
python -m pip install -r requirements.txt -e '.[visualization]'
topores --help
topores capabilities
```

### A. Optimize an existing benchmark

Use a built-in optimization strategy without an LLM:

```sh
topores prepare
topores optimize --case cantilever_3d --strategy hybrid \
  --budget 25 --fem-budget 25 --seconds 240 --refinement 2 --seed 11 \
  --out runs/opt-001
```

The versioned JSON result reports compliance, status, actual budgets and artifact paths. The source and evaluator fingerprints are recorded. A partial result is not a completed experiment.

To apply a locally discovered algorithm, replace `--strategy hybrid` with `--strategy-file runs/research/accepted.py`. Custom Python sources require Docker isolation (build the sandbox image first) or explicit trusted-local execution with `--trust-strategy`. Process mode is not a security sandbox.

### B. Run research without an LLM

A short deterministic heuristic research run, followed by a held-out comparison:

```sh
topores demo --out runs/demo
topores compare --research-run runs/demo --suite heldout --mode both --budget 5 --max-proposals 25 --out runs/compare
```

No API key or GPU is needed. This is a pipeline demonstration, not an LLM discovery experiment.

### C. Run research with a real coding agent

Install and authenticate the Codex CLI separately. Then start a small research run:

```sh
topores research --agent coding --iterations 3 --budget 5 --fem-budget 60 \
  --seconds 900 --experiment-seconds 300 --out runs/codex \
  --agent-env HOME --agent-env CODEX_HOME \
  --agent-command topores codex-editor
```

The controller evaluates the agent's code changes, preserves accepted versions and journals rejected experiments. Provider usage and charges depend on the editor; this is a small example, not a reproduction of the published studies.

**Security:** the default process isolation is trusted-local only, not a hard sandbox. For untrusted generated code, configure the [Docker sandbox](docs/usage.md#optional-docker-container-sandbox) and review [execution limitations](docs/limitations.md#execution-and-security).

OpenAI-compatible APIs, local Ollama/vLLM and model-agnostic file exchange are also supported. See [CLI and LLM adapter recipes](docs/usage.md#running-external-llm-coding-agents).

## Use from a coding agent

Humans and coding agents use the same `topores` CLI for optimization, research, comparison, validation and replay. No separate agent executable or MCP server is needed.

**Agent Skill:** [skills/toporesearch/SKILL.md](skills/toporesearch/SKILL.md) describes the workflow, verification steps and stop conditions for Codex, Claude Code and other coding agents. Copy the skill directory to your agent's supported skills location, or ask your agent to read the file directly.

Use `topores capabilities` for machine-readable command discovery. The `capabilities` and `optimize` commands have versioned JSON contracts; research commands retain their existing formats. See the [CLI contract](docs/agent_cli.md) and [command reference](docs/usage.md#cli-command-reference).

The original `toporesearch` executable is retained for compatibility with existing scripts and historical studies, including its original optimization output format. For new work, use `topores`. This interface remains limited to predefined research benchmarks, not arbitrary CAD parts or safety certification.

## What we found

Nine phases of controlled experiments examine numerical validity, physical priors, compute budgets and generalization. The results below are reported by the repository's studies, not claims of universal optimizer superiority.

| Finding | Evidence |
| --- | --- |
| Numerical consistency | Maximum relative compliance error **4.45e-12** against independent scikit-fem 12.0.2 with matching P1 discretization (Phase 8: 1.26e-12; non-cantilever held-out: 7.48e-13). This is agreement, not proof of mesh convergence or physical validity. |
| Evaluator fidelity matters | 1.0 mm coarse-grid search overfit mesh artifacts and regressed on fine-mesh blind tests; 0.5 mm refinement fixed the observed ranking inversion. |
| Priors versus feedback | In the 3,000-call ablation, ~98% of the Phase 6 rectangular-cantilever gain came from first-call initialization; on `holed_cantilever_z`, compliance fell 41.8% from call 1 to 100. High-budget stagnation produced 42–67 duplicate proposals per 100 calls. |
| Generalization is not guaranteed | The cantilever-tuned policy regressed **+23.0%** in compliance versus reference BESO on `bridge_heldout_long`. |
| LLM search has a cost | At a common 144-FEM-call development budget, the best Codex trajectory gained **7.18%**, versus 4.79% for random genome search and 2.30% for evolutionary genome search. LLM runs took ~15.6× longer wall-clock time on average. |

![Phase 9 outer-loop cost and held-out generalization trade-off](docs/figures/outer_loop_tradeoff.png)

The best LLM trajectory ranked first on both unseen bridges, but another regressed by 7.0% on unseen biaxial loading. LLM runs averaged 623.4 s and used 145k–199k tokens, versus 39.9 s and no LLM tokens for the non-LLM controls.

**Conclusion:** LLM coding agents showed promising peak discovery performance in this small study, but did not establish superior average held-out performance over non-LLM search. Equal FEM-call budgets do not imply equal runtime or cost.

[Phase 8 controls](results/phase8-controls/README.md) · [Phase 9 ablation](results/phase9-ablation/README.md) · [Phase 9 outer-loop study](results/phase9-outer-loop/README.md)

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
