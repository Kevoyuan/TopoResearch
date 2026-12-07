# Deviations from the pre-registration (audit/harness)

The pre-registration commit is 2e057e59e9f9e00209f91c77e383f519644dcc8e (2026-12-06T21:34:13Z).
The first replicate started at 2026-12-06T21:36:28Z, 2 minutes 15 seconds later. Session
directory names are UTC; the commit and the session timestamps were compared in UTC.

Every deviation below was decided before the affected measurement was taken, and none of
them changes the pre-registered tasks, probes, scoring or prune rule.

## D1 - condition labels were readable from git (blinding failure, fixed)

The B and C worktrees were detached at commits whose messages read
"ablation condition B: domain-only text" and "ablation condition C: no docs", and the
branches ablation/A, ablation/B and ablation/C existed in the shared repository. Any
replicate that ran "git log" could therefore read its own condition. One replicate did:
B-t1-r1 printed "9eed365 ablation condition B: domain-only text".

Fix, applied while 9 cells had not started yet:
* new commits with byte-identical trees and the neutral message "snapshot"
  (B da0451a5d677c909a08839bdb290a89746cb8ff8, C 80cd1fc34100bd0bad5cce0a6197e1c33a70b1c4);
* the 9 unstarted worktrees were repointed at them, their HEAD reflogs expired;
* the branches ablation/A, ablation/B and ablation/C were deleted and the harness branch
  was renamed from audit/harness to wip-4f2a9c.
B-t1-r1 is excluded and re-run once on a sanitised worktree, as the pre-registration
requires for a replicate that could infer its condition. Cells that never printed a
condition label are kept.

Residual exposure, equal in every condition: "git worktree list" inside a cell shows the
other cells and the harness path, and the task prompt names the isolation shim path. A
replicate can therefore learn that other checkouts exist, but not which condition it is in.

## D2 - judge patch ids encoded the condition

prepare_judge.py built the anonymous id as "P" + cell id, which produced Pat1r1 / Pbt1r1
and leaked the condition to the judge. No judge run had happened yet. Ids are now six
random hex characters from a seeded generator, the mapping lives beside the batches, and
the judge runs in an empty directory outside the repository. Blinded patches also have
every text-under-test file name replaced by <doc>.

## D3 - "opened" is a content-bearing read

The first leak auditor counted any mention of a path in any tool argument, so "ls docs" or
"wc -c README.md" counted as opening a file. The auditor now separates:
opened (read tool, grep on that file, or a shell command that prints or parses it),
scanned (a directory-wide grep that could have included it), mentioned (path in an
argument only), modified (write or edit) and quoted (a distinctive line of the injected
text appears in agent-authored output). It also gates on transcript identity, on condition
labels and on harness artifact names, and records unfinished background tasks.

## D4 - C-t1-r1 was run before the batch

C-t1-r1 was the pipeline test replicate and is one of the three C/T1 replicates. It was
graded before the batch started, so a .exit guard was written to stop the batch runner
from re-running it on an already modified worktree.

## D5 - transcripts are matched by their first user message

find_sessions.py originally matched any transcript mentioning a worktree name, and the
parent session mentions all 18. Transcripts are now accepted only when the first user
message contains the cell prompt verbatim, no run_code call appears, and the worktree is
mentioned.

## D6 - mcode exec ends with RUNTIME_SHUTDOWN_FAILED and does not notify background tasks

Every run exits 70 after the work is done, and an agent that starts a background test run
is not notified when it finishes, so some replicates end their turn while their own suite
is still running. This affects every condition equally. Grading is artifact-based (hidden
probes plus the full suite in the worktree), so it does not depend on the agent's own
verification; unfinished background tasks are recorded per cell.

## D7 - the ablated text is the pre-prune text

Cells inject the 57,274 B text set from the base commit. The repository now ships 49,584 B
after the R3 deletions. The ablation therefore measures the original text, not the pruned
text that ships.

## D8 - three cells ran before the labels were removed

D1 removed the condition labels while 9 cells had not started. The cells that had already
started kept the original commits: B-t1-r1 (9eed365, excluded and re-run once),
B-t1-r2 (9eed365) and C-t1-r1 (534c0fe). Their leak audits show that no condition label was
read, so they are kept.

run_cells.py now refuses to start a cell whose HEAD is not the sanitised condition commit
or whose HEAD commit message names a condition, and test_harness.py fails if any cell
outside that recorded set points at a self-describing commit.

## D9 - the judge session does not exit after writing its verdict

mcode exec does not return once the agent has finished: the first smoke run wrote
./verdict.json after one minute and was still running six minutes later. run_judge.py now
polls for that file and stops the session 15 seconds after the file stops changing, so a
batch takes about two minutes instead of hanging until the session timeout. Every batch
verdict records terminated_after_verdict and missing_ids, and a verdict that does not
cover every patch id in its batch is reported as incomplete.

## D10 - the two tasks drew the same anonymous patch ids

prepare_judge.py seeded one generator for both tasks, so t2 drew exactly the t1 ids and
overwrote blind/<anon>.patch and blind/map.json for t1. The t1 judge inputs and verdicts
were already on disk (judge/t1-batch*.txt, judge/t1-batch*.verdict.json), so no
measurement changed; only the per-patch provenance in blind/ was lost for t1. The seed now
includes the task, each task writes blind/<task>-map.json, and test_harness.py fails if
two tasks share an anonymous id.

## D11 - a self-test mistook a random hex id for a condition label

test_anonymous_patch_ids_are_opaque rejected any id containing a, b or c, which a random
hex id does by chance (P28abc7). The check was wrong, not the ids. The ids are now verified
to match P[0-9a-f]{6}, to be unique within and across tasks, and never to embed a cell id.
