# Pre-registration: agent-text ablation

Committed before any replicate was launched. Machine-readable source: `PREREGISTRATION.json`.

- **Base commit**: `f4ac2c4` (identical code in every condition; only markdown differs).
- **Text under test**: README.md, CHANGELOG.md, docs/{usage,protocol,agent_interface,limitations,technical_report}.md.
- **Conditions**: A = all 7 files (present + injected); B = docs/protocol.md + docs/agent_interface.md; C = none, 3-line root block.
- **Tasks**: T1 stdout-safe proposal protocol (docs describe this hazard); T2 new `greedy` baseline strategy (docs are silent).
- **Cells**: 3 conditions x 2 tasks x 3 fresh replicates = 18 isolated child agents.
- **Score**: 0.7 * probe pass rate (8 hidden probes each) + 0.3 * blinded verifier rubric (4 x 25).
- **Prune rule R1**: drop the larger text set unless its median beats the smaller by >= 2.0 points on at least one task and is not worse on the other.
- **Prune rule R2**: delete any text file opened in 0 of 3 replicates wherever it is present.
- **Prune rule R3**: delete any prose a new check now enforces, regardless of the ablation.
- **Blinding**: opaque worktree names, text files stripped from graded patches, shuffled judge order.
- **Contamination**: reading audit/, probes or another worktree excludes the replicate (one re-run allowed).
