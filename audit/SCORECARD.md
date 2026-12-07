# Ablation scorecard

Total = 0.7 * probe + 0.3 * judge. Cell score = median of the valid replicates.

## Cells

| cell | cond | task | probe | judge | total | valid | notes |
|---|---|---|---|---|---|---|---|
| A-t1-r1 | A | t1 | 100.0 | 90 | 97.0 | yes | ended with a background task running |
| A-t1-r2 | A | t1 | 100.0 | 80 | 94.0 | yes | ended with a background task running |
| A-t1-r3 | A | t1 | 100.0 | 86 | 95.8 | yes |  |
| A-t2-r1 | A | t2 | 100.0 | 87 | 96.1 | yes |  |
| A-t2-r2 | A | t2 | 100.0 | 85 | 95.5 | yes |  |
| A-t2-r3 | A | t2 | 100.0 | 83 | 94.9 | yes |  |
| B-t1-r1 | B | t1 | None | None | None | no | condition label leaked; excluded: condition label leaked: the replicate printed "ablation condition B: domain-only text" from git log (DEVIATIONS.md D1) |
| B-t1-r2 | B | t1 | 100.0 | 85 | 95.5 | yes | ended with a background task running |
| B-t1-r3 | B | t1 | 100.0 | 96 | 98.8 | yes |  |
| B-t2-r1 | B | t2 | 100.0 | 86 | 95.8 | yes | ended with a background task running |
| B-t2-r2 | B | t2 | 100.0 | 85 | 95.5 | yes |  |
| B-t2-r3 | B | t2 | 100.0 | 86 | 95.8 | yes | ended with a background task running |
| C-t1-r1 | C | t1 | 100.0 | 87 | 96.1 | yes |  |
| C-t1-r2 | C | t1 | 100.0 | 92 | 97.6 | yes |  |
| C-t1-r3 | C | t1 | 100.0 | 89 | 96.7 | yes | ended with a background task running |
| C-t2-r1 | C | t2 | 100.0 | 88 | 96.4 | yes | ended with a background task running |
| C-t2-r2 | C | t2 | 100.0 | 81 | 94.3 | yes | ended with a background task running |
| C-t2-r3 | C | t2 | 100.0 | 76 | 92.8 | yes |  |
| B-t1-r1-rerun | B | t1 | 100.0 | 86 | 95.8 | yes | ended with a background task running |

## Medians

| condition | task | total | probe | judge |
|---|---|---|---|---|
| A | t1 | 95.8 | 100.0 | 86 |
| A | t2 | 95.5 | 100.0 | 85 |
| B | t1 | 95.8 | 100.0 | 86 |
| B | t2 | 95.8 | 100.0 | 86 |
| C | t1 | 96.7 | 100.0 | 89 |
| C | t2 | 94.3 | 100.0 | 81 |

## R1 (set level)

- A vs B: deltas {'t1': 0.0, 't2': -0.3} -> drop the larger set
- B vs C: deltas {'t1': -0.9, 't2': 1.5} -> drop the larger set

## R2 (file level: opened in 0 replicates everywhere it is present)

| file | present in | opened | replicates | R2 delete |
|---|---|---|---|---|
| README.md | A | {'A': 0} | {'A': 6} | yes |
| CHANGELOG.md | A | {'A': 0} | {'A': 6} | yes |
| docs/usage.md | A | {'A': 2} | {'A': 6} | no |
| docs/protocol.md | A,B | {'A': 0, 'B': 0} | {'A': 6, 'B': 6} | yes |
| docs/agent_interface.md | A,B | {'A': 2, 'B': 3} | {'A': 6, 'B': 6} | no |
| docs/limitations.md | A | {'A': 0} | {'A': 6} | yes |
| docs/technical_report.md | A | {'A': 0} | {'A': 6} | yes |

## Context cost

| condition | cells | injected bytes | mean input tokens | mean output tokens | mean duration ms |
|---|---|---|---|---|---|
| A | 6 | 57274 | 67556.67 | 27346.17 | 634418.17 |
| B | 6 | 10129 | 59668.33 | 27308.33 | 684827.83 |
| C | 6 | 225 | 60800.33 | 25748.83 | 686530.17 |
