#!/usr/bin/env python
"""Summarise which text-under-test files the replicates actually opened.

Reads the per-cell leak audits and reports, for every file of the text set, how many
replicates in each condition opened, scanned, mentioned, modified or quoted it.
"""
import json
from pathlib import Path

AUDIT = Path(__file__).resolve().parent
CONDITIONS = json.loads((AUDIT / "conditions.json").read_text())
CELLS = json.loads((AUDIT / "cell_inputs.json").read_text())
RESULTS = AUDIT / "results"
TEXT_SET = CONDITIONS["text_under_test"]
KINDS = ("opened", "scanned", "mentioned", "modified", "quoted")


def main():
    files = {
        name: {
            "present_replicates": {"A": 0, "B": 0, "C": 0},
            "opened_by": [],
            **{kind: {"A": 0, "B": 0, "C": 0} for kind in KINDS},
        }
        for name in TEXT_SET
    }
    audited, missing = [], []
    for cell in CELLS:
        if cell.get("excluded"):
            continue
        path = RESULTS / (cell["id"] + ".leak.json")
        if not path.is_file():
            missing.append(cell["id"])
            continue
        audited.append(cell["id"])
        leak = json.loads(path.read_text())
        condition = cell["condition"]
        for name in CONDITIONS["conditions"][condition]["files"]:
            entry = files[name]
            entry["present_replicates"][condition] += 1
            for kind in KINDS:
                count = leak["text_files"].get(kind, {}).get(name, 0)
                if count:
                    entry[kind][condition] += 1
                    if kind == "opened":
                        entry["opened_by"].append(cell["id"])
    rows = []
    for name in TEXT_SET:
        entry = files[name]
        present = entry["present_replicates"]
        opened = entry["opened"]
        rows.append({
            "file": name,
            **{key: entry[key] for key in ("present_replicates", "opened", "scanned",
                                        "mentioned", "modified", "quoted", "opened_by")},
            "never_opened": all(opened[c] == 0 for c in "ABC" if present[c]),
        })
    payload = {"audited_cells": audited, "missing_leak_audit": missing, "files": rows}
    (AUDIT / "opened_summary.json").write_text(json.dumps(payload, indent=2) + chr(10))
    print("audited %d cells, missing %d" % (len(audited), len(missing)))
    for row in rows:
        print("%-26s present=%s opened=%s scanned=%s never_opened=%s" % (
            row["file"], row["present_replicates"], row["opened"], row["scanned"],
            row["never_opened"],
        ))
    for row in rows:
        if row["opened_by"]:
            print("opened by %s: %s" % (row["file"], ", ".join(row["opened_by"])))


if __name__ == "__main__":
    main()
