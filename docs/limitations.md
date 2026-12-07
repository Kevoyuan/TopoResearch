# Scope and limitations

## Physical and numerical limitations

- Small-strain static isotropic linear elasticity only. No yielding, contact, buckling, fatigue, dynamics, multiphysics, or verified manufacturing and strength constraints. Stress P95 is a mesh-dependent diagnostic, not a failure criterion.
- Face connectivity and complete end pads screen gross geometric failures, but do not certify manufacturability, wall thickness, CAD watertightness, or absence of artificial point contacts. Supports are idealized full-face clamps, not detailed fasteners.
- Fixed-geometry re-evaluation of archived selections across 1, 0.5 and 1/3 mm grids showed substantial compliance changes and ranking sensitivity. Mesh convergence is not established on coarse development grids.
- Conventional filtered SIMP is implemented and verified on small rectangular 3D domains (`toporesearch simp`). Short comparison budgets do not establish industrial optimizer superiority, and equal charged stiffness solves do not imply equal wall-clock cost.

## Generalization and study limits

- Development and held-out suites now span cantilever, holed-cantilever, simply-supported bridge (`SimplySupportedProblem`), and dual-ear mounting bracket (`MountingBracketProblem`) linear-elastic domains, cross-verified against `scikit-fem` P1 (`<= 4.45e-12` relative error) and Q1 hexahedra. Still, all benchmarks remain small coarse voxel grids (`< 500` cells) and do not constitute industrial structural validation against physical test data.
- Phase 9 ablation (`results/phase9-ablation/README.md`) shows that `phase6`'s rectangular advantage comes overwhelmingly (~98%) from its physics-informed initialization, while BESO refinements drive gains on non-rectangular/holed domains; high-budget stagnation stems from `staleness` saturation generating duplicate proposals.
- Phase 9 outer-loop controls (`results/phase9-outer-loop/README.md`) show that an LLM coding agent (`gpt-6.2-sol`) can synthesize transferable BC-generalizing algorithms (`llm_codex_run2`: `+7.18%` dev, 1st on both held-out bridges), yet single trajectories still exhibit seed variance on unseen dual-axis loading (`llm_codex_run1`) and incur `11.2×–22.7×` higher pairwise wall time (`603.1–643.6 s` vs. `28.4–54.0 s`; mean ratio `~15.6×`) and `145k–199k` token overhead than non-LLM genome search. Note also that the outer-loop study ran with local `--sandbox process` isolation rather than a container, and its biaxial held-out geometry is shared with Phase 9 ablation.

## Execution and security

- The default `--sandbox process` worker isolation (`python -I worker.py`) is a trusted-local boundary, not a hard security sandbox; it cannot block malicious code from accessing host resources readable by the OS user.
- Optional container isolation (`--sandbox docker`, `Dockerfile.sandbox`, `toporesearch/sandbox.py`) applies the hardening asserted in `tests/test_sandbox.py` and fails closed when Docker is unavailable. Live container execution needs a running daemon on the host: the tests verify the command and the fail-closed path, not a live daemon.
- POSIX process groups and timers are used; Windows is not a validated target.
