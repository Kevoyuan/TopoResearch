#!/usr/bin/env python
"""Build the ablation scorecard: per-cell scores, per-condition medians, prune decisions.

Scores follow the pre-registration: total = 0.7 * probe_score + 0.3 * judge_score, and a
condition/task cell score is the median of its valid replicates. R1 and R2 are applied
exactly as pre-registered; R3 deletions are listed for the record.
"""
import argparse
import json
import statistics
from pathlib import Path

AUDIT = Path(__file__).resolve().parent
CONDITIONS = json.loads((AUDIT / "conditions.json").read_text())
TEXT_SET = CONDITIONS["text_under_test"]
RESULTS = AUDIT / "results"
JUDGE = AUDIT / "judge"
PRESENT = {name: set(entry["files"]) for name, entry in CONDITIONS["conditions"].items()}
TASKS = ("t1", "t2")


def load(path):
    path = Path(path)
    return json.loads(path.read_text()) if path.is_file() else None


def exec_result(cell_id):
    log = RESULTS / (cell_id + ".log")
    if not log.is_file():
        return None
    for line in reversed(log.read_text(errors="replace").splitlines()):
        if line.startswith('{"schemaVersion"'):
            try:
                return json.loads(line)
            except json.JSONDecodeError:
                return None
    return None


def judge_scores():
    scores = {}
    for map_path in sorted(JUDGE.glob("*-anon-map.json")):
        task = map_path.name.split("-")[0]
        anon_map = load(map_path) or {}
        for verdict_path in sorted(JUDGE.glob(task + "-batch*.verdict.json")):
            payload = load(verdict_path) or {}
            for entry in payload.get("verdict") or []:
                anon = entry.get("id")
                if anon in anon_map:
                    scores[anon_map[anon]] = entry
    return scores


def validity(leak):
    if leak is None:
        return ["no leak audit"]
    reasons = []
    if not leak["identity"]["accepted"]:
        reasons.append("transcript identity rejected")
    if leak["condition_leak"]:
        reasons.append("condition label leaked")
    if leak["harness_leak"]:
        reasons.append("harness artifact leaked")
    if leak["contamination"]:
        reasons.append("read outside the worktree")
    if not leak["completion"]["completed"]:
        reasons.append("turn did not end with a final message")
    return reasons


def mean(values):
    return round(statistics.fmean(values), 2) if values else None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default=str(AUDIT / "scorecard.json"))
    parser.add_argument("--markdown", default=str(AUDIT / "SCORECARD.md"))
    args = parser.parse_args()

    cells = json.loads((AUDIT / "cell_inputs.json").read_text())
    judge = judge_scores()
    rows = []
    for cell in cells:
        cid = cell["id"]
        grade = load(RESULTS / (cid + ".grade.json"))
        leak = load(RESULTS / (cid + ".leak.json"))
        verdict = judge.get(cid)
        reasons = validity(leak)
        if cell.get("excluded"):
            reasons.append("excluded: " + cell.get("exclusion_reason", "unspecified"))
        probe = grade["probe_score"] if grade else None
        judge_total = verdict["total"] if verdict else None
        total = None
        if probe is not None and judge_total is not None:
            total = round(0.7 * probe + 0.3 * judge_total, 2)
        rows.append({
            "id": cid,
            "condition": cell["condition"],
            "task": cell["task"],
            "replicate": cell["replicate"],
            "replaces": cell.get("replaces"),
            "system_bytes": cell["system_bytes"],
            "probe_score": probe,
            "probes": grade["probes"] if grade else None,
            "suite_ok": grade["suite"]["ok"] if grade else None,
            "judge_score": judge_total,
            "judge": verdict,
            "total": total,
            "valid": not reasons,
            "invalid_reasons": reasons,
            "opened": leak["text_files"]["opened"] if leak else {},
            "modified": leak["text_files"]["modified"] if leak else {},
            "scanned": leak["text_files"]["scanned"] if leak else {},
            "quoted": leak["text_files"]["quoted"] if leak else {},
            "unfinished_background_tasks": (
                leak["completion"]["unfinished_background_tasks"] if leak else []
            ),
            "exec": exec_result(cid),
            "leak": leak,
        })

    medians = {}
    for condition in ("A", "B", "C"):
        for task in TASKS:
            values = [
                row["total"] for row in rows
                if row["valid"] and row["condition"] == condition
                and row["task"] == task and row["total"] is not None
            ]
            medians[(condition, task)] = round(statistics.median(values), 2) if values else None
            probes = [
                row["probe_score"] for row in rows
                if row["valid"] and row["condition"] == condition
                and row["task"] == task and row["probe_score"] is not None
            ]
            medians[(condition, task, "probe")] = round(statistics.median(probes), 2) if probes else None
            judged = [
                row["judge_score"] for row in rows
                if row["valid"] and row["condition"] == condition
                and row["task"] == task and row["judge_score"] is not None
            ]
            medians[(condition, task, "judge")] = round(statistics.median(judged), 2) if judged else None

    r1 = []
    for larger, smaller in (("A", "B"), ("B", "C")):
        deltas = {}
        for task in TASKS:
            big, small = medians[(larger, task)], medians[(smaller, task)]
            deltas[task] = None if big is None or small is None else round(big - small, 2)
        values = [value for value in deltas.values() if value is not None]
        keep = bool(values) and max(values) >= 2.0 and min(values) >= 0.0
        r1.append({"larger": larger, "smaller": smaller, "deltas": deltas,
                   "keep_larger": keep})

    r2 = []
    for name in TEXT_SET:
        present_in = [c for c, files in PRESENT.items() if name in files]
        opened = {c: 0 for c in present_in}
        replicates = {c: 0 for c in present_in}
        for row in rows:
            if row["valid"] and row["condition"] in opened:
                replicates[row["condition"]] += 1
                if row["opened"].get(name):
                    opened[row["condition"]] += 1
        r2.append({
            "file": name,
            "present_in": present_in,
            "opened_replicates": opened,
            "replicates": replicates,
            "r2_delete": all(opened[c] == 0 for c in present_in),
        })

    cost = {}
    for row in rows:
        if not row["valid"]:
            continue
        payload = row["exec"] or {}
        usage = payload.get("usage") or {}
        bucket = cost.setdefault(row["condition"], {
            "cells": 0, "system_bytes": row["system_bytes"],
            "input": [], "output": [], "cache_read": [], "duration_ms": [],
        })
        bucket["cells"] += 1
        for key, name in (("inputTokens", "input"), ("outputTokens", "output"),
                          ("cacheReadTokens", "cache_read")):
            if key in usage:
                bucket[name].append(usage[key])
        if "durationMs" in payload:
            bucket["duration_ms"].append(payload["durationMs"])
    cost_summary = {
        condition: {
            "cells": bucket["cells"],
            "system_bytes": bucket["system_bytes"],
            "mean_input_tokens": mean(bucket["input"]),
            "mean_output_tokens": mean(bucket["output"]),
            "mean_cache_read_tokens": mean(bucket["cache_read"]),
            "mean_duration_ms": mean(bucket["duration_ms"]),
        }
        for condition, bucket in cost.items()
    }

    payload = {
        "rows": [{k: v for k, v in row.items() if k not in ("leak", "exec")} for row in rows],
        "medians": {"%s/%s" % key[:2]: value for key, value in medians.items()},
        "r1": r1,
        "r2": r2,
        "context_cost": cost_summary,
        "invalid": {row["id"]: row["invalid_reasons"] for row in rows if not row["valid"]},
    }
    Path(args.out).write_text(json.dumps(payload, indent=2) + chr(10))

    lines = ["# Ablation scorecard", "",
             "Total = 0.7 * probe + 0.3 * judge. Cell score = median of the valid replicates.", "",
             "## Cells", "",
             "| cell | cond | task | probe | judge | total | valid | notes |",
             "|---|---|---|---|---|---|---|---|"]
    for row in rows:
        notes = "; ".join(row["invalid_reasons"]) or ""
        if row["unfinished_background_tasks"]:
            notes = (notes + "; " if notes else "") + "ended with a background task running"
        lines.append("| %s | %s | %s | %s | %s | %s | %s | %s |" % (
            row["id"], row["condition"], row["task"], row["probe_score"], row["judge_score"],
            row["total"], "yes" if row["valid"] else "no", notes))
    lines += ["", "## Medians", "",
              "| condition | task | total | probe | judge |", "|---|---|---|---|---|"]
    for condition in ("A", "B", "C"):
        for task in TASKS:
            lines.append("| %s | %s | %s | %s | %s |" % (
                condition, task, medians[(condition, task)],
                medians[(condition, task, "probe")], medians[(condition, task, "judge")]))
    lines += ["", "## R1 (set level)", ""]
    for entry in r1:
        lines.append("- %s vs %s: deltas %s -> %s" % (
            entry["larger"], entry["smaller"], entry["deltas"],
            "keep the larger set" if entry["keep_larger"] else "drop the larger set"))
    lines += ["", "## R2 (file level: opened in 0 replicates everywhere it is present)", "",
              "| file | present in | opened | replicates | R2 delete |", "|---|---|---|---|---|"]
    for entry in r2:
        lines.append("| %s | %s | %s | %s | %s |" % (
            entry["file"], ",".join(entry["present_in"]), entry["opened_replicates"],
            entry["replicates"], "yes" if entry["r2_delete"] else "no"))
    lines += ["", "## Context cost", "",
              "| condition | cells | injected bytes | mean input tokens | mean output tokens | mean duration ms |",
              "|---|---|---|---|---|---|"]
    for condition, bucket in sorted(cost_summary.items()):
        lines.append("| %s | %s | %s | %s | %s | %s |" % (
            condition, bucket["cells"], bucket["system_bytes"], bucket["mean_input_tokens"],
            bucket["mean_output_tokens"], bucket["mean_duration_ms"]))
    Path(args.markdown).write_text(chr(10).join(lines) + chr(10))
    print(json.dumps({"rows": len(rows), "valid": sum(1 for row in rows if row["valid"]),
                      "medians": payload["medians"], "r1": r1,
                      "r2_hits": [e["file"] for e in r2 if e["r2_delete"]]}))


if __name__ == "__main__":
    main()
