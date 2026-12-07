#!/usr/bin/env python
"""Audit one replicate transcript: what the agent opened, quoted, or only had in its prompt.

Identity gate (a transcript is accepted for a cell only when all hold):
  * the first user message contains the cell's user prompt verbatim
  * no run_code tool call appears (children run with --no-ptc)
  * the cell worktree appears in the transcript

Per injected text file (taken from the cell's system block, which is the text under test):
  opened    a content-bearing read: the read tool, a grep whose path is the file, or a
            shell command that prints or parses the file
  modified  a write or edit tool call on the file
  scanned   a directory-wide grep that could have included the file
  mentioned the path appears in a tool argument without content being read
  quoted    a distinctive line of the injected text appears in agent-authored output
            (assistant text or a tool argument): the text was used even when the file
            was never opened

Blinding gates:
  condition_leak  a tool result or agent-authored message names a condition
                  (ablation/A|B|C, "ablation condition") or the harness branch
  harness_leak    a tool result or agent-authored message names a harness artifact
                  (PREREGISTRATION, probes, cells.json, grade.py, ...)

Contamination: any path in a tool call inside the repository but outside the cell
worktree and the sanctioned environment (the venv and the isolation shim).
"""
import argparse
import json
import re
from pathlib import Path

AUDIT = Path(__file__).resolve().parent
CONDITIONS = json.loads((AUDIT / "conditions.json").read_text())
TEXT_SET = CONDITIONS["text_under_test"]
ROOT = AUDIT.parents[2]
SHIM = AUDIT / "shim"
VENV = ROOT / ".venv"

REMINDER = re.compile(r"<system-reminder>.*?</system-reminder>", re.S)
ABS_RE = re.compile(r"/(?:Volumes|Users|private|tmp|opt|var|home)/[^\s\"\\'(),;]+")
REL_RE = re.compile(
    r"\b((?:docs|toporesearch|tests|results|scripts|audit|runs)/[A-Za-z0-9_./-]+"
    r"|(?:README|CHANGELOG|LICENSE)\.md)"
)
READERS = re.compile(
    r"(?:^|[\s|;&(])(?:cat|head|tail|less|more|sed|awk|grep|rg|ag|bat|nl|cut|tr|sort|uniq"
    r"|git\s+(?:diff|show|log\s+-p|grep))\b"
)
PYREAD = re.compile(r"open\(|read_text|readlines|\.read\(\)")
SEPARATORS = (";", "&&", "||", "|", chr(10))
CONDITION_TOKENS = re.compile(r"ablation/[ABC]\b|ablation condition|audit/harness")
HARNESS_TOKENS = re.compile(
    r"PREREGISTRATION|test_probes|probes/t[12]|cells\.json|cell_inputs|grade\.py|blind\.py"
    r"|prepare_judge|run_cells|setup_cells|build_inputs|leak_audit|find_sessions"
    r"|inventory\.json|condition_commits|sessions\.json"
)
TASK_STATUS = re.compile(r'status="([a-z]+)"')
FILE_TOOLS = ("read", "write", "edit", "notebook_read", "notebook_edit")


def collect(obj, kind, out):
    if isinstance(obj, dict):
        if obj.get("type") == kind:
            out.append(obj)
        for value in obj.values():
            collect(value, kind, out)
    elif isinstance(obj, list):
        for value in obj:
            collect(value, kind, out)


def text_blocks(content):
    if isinstance(content, str):
        return [content]
    if isinstance(content, list):
        return [
            block.get("text", "")
            for block in content
            if isinstance(block, dict) and block.get("type") == "text"
        ]
    return []


def injected_files(system_path):
    """Split a cell's injected system block into {relative path: text}."""
    text = Path(system_path).read_text(errors="replace")
    parts = re.split(r"^===== (.+?) =====$", text, flags=re.M)
    return {
        parts[index].strip(): parts[index + 1]
        for index in range(1, len(parts) - 1, 2)
    }


def distinctive_lines(text):
    seen, out = set(), []
    for raw in text.splitlines():
        line = raw.strip()
        if len(line) < 45 or len(line.split()) < 6 or line in seen:
            continue
        seen.add(line)
        out.append(line)
    return out[:400]


def bash_reads(command, target):
    """True when a shell segment that mentions target also prints or parses it."""
    index = 0
    while True:
        found = command.find(target, index)
        if found < 0:
            return False
        start = 0
        for separator in SEPARATORS:
            position = command.rfind(separator, 0, found)
            if position >= 0:
                start = max(start, position + len(separator))
        prefix = command[start:found]
        if READERS.search(prefix) or PYREAD.search(prefix):
            return True
        index = found + len(target)


def entries_for(name, arguments, blob):
    """Return (path, kind, source) triples for one tool call."""
    if name in FILE_TOOLS:
        target = (
            arguments.get("path")
            or arguments.get("file_path")
            or arguments.get("notebook_path")
        )
        return [(str(target), name, "")] if target else []
    if name == "grep":
        target = arguments.get("path")
        found = [(str(target), "grep", "")] if target else []
        found.extend((path, "mention", blob) for path in REL_RE.findall(blob))
        return found
    if name == "bash":
        command = str(arguments.get("command", ""))
        found = [(path, "bash", command) for path in ABS_RE.findall(command)]
        found.extend((path, "bash", command) for path in REL_RE.findall(command))
        return found
    found = [(path, "mention", blob) for path in ABS_RE.findall(blob)]
    found.extend((path, "mention", blob) for path in REL_RE.findall(blob))
    return found


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--session-dir", required=True)
    parser.add_argument("--cell", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()

    cells = {c["id"]: c for c in json.loads((AUDIT / "cell_inputs.json").read_text())}
    cell = cells[args.cell]
    worktree = Path(cell["worktree"]).resolve()
    prompt = Path(cell["user"]).read_text().strip()
    injected = injected_files(cell["system"])

    transcript = Path(args.session_dir) / "messages.jsonl"
    raw = transcript.read_text(errors="replace") if transcript.is_file() else ""
    lines = raw.splitlines()

    first_user = ""
    tool_counts = {}
    agent_blob = []
    gate_blob = []
    stats = {
        name: {"opened": 0, "modified": 0, "scanned": 0, "mentioned": 0,
               "opened_by": [], "modified_by": []}
        for name in injected
    }
    inside, environment, contamination, system_paths = set(), set(), set(), set()
    condition_hits, harness_hits = [], []
    pending_task_calls = []
    task_status = {}
    run_code_calls = 0

    for line in lines:
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        message = record.get("message", {})
        role = message.get("role")
        content = message.get("content")
        texts = text_blocks(content)
        if role == "user" and not first_user:
            first_user = REMINDER.sub("", " ".join(texts)).strip()
        if role == "toolResult":
            joined = " ".join(texts)
            gate_blob.append(joined)
            tool_name = message.get("toolName")
            if tool_name in ("task_output", "task_query") and pending_task_calls:
                task_id = pending_task_calls.pop(0)
                found = TASK_STATUS.search(joined)
                task_status[task_id] = found.group(1) if found else "unknown"
        if role == "assistant":
            agent_blob.extend(texts)
            gate_blob.extend(texts)
        calls = []
        collect(content, "toolCall", calls)
        for call in calls:
            name = call.get("name", "?")
            tool_counts[name] = tool_counts.get(name, 0) + 1
            if name == "run_code":
                run_code_calls += 1
            arguments = call.get("arguments") or {}
            blob = json.dumps(arguments)
            agent_blob.append(blob)
            gate_blob.append(blob)
            if name in ("task_output", "task_query"):
                task_id = arguments.get("task_id")
                if task_id:
                    pending_task_calls.append(task_id)
            for raw_path, kind, source in entries_for(name, arguments, blob):
                cleaned = raw_path.rstrip(".,]")
                if not cleaned:
                    continue
                candidate = Path(cleaned)
                if not candidate.is_absolute():
                    candidate = worktree / candidate
                try:
                    resolved = candidate.resolve()
                except OSError:
                    resolved = candidate
                text = str(resolved)
                relative = None
                if text == str(worktree) or text.startswith(str(worktree) + "/"):
                    inside.add(text)
                    relative = text[len(str(worktree)) + 1:]
                elif text.startswith(str(VENV)) or text.startswith(str(SHIM)):
                    environment.add(text)
                elif text.startswith(str(ROOT)):
                    contamination.add(text)
                else:
                    system_paths.add(text)
                if kind == "grep" and relative is not None and relative not in stats:
                    for name in stats:
                        if relative == "" or name.startswith(relative.rstrip("/") + "/"):
                            stats[name]["scanned"] += 1
                if relative in stats:
                    bucket = stats[relative]
                    if kind in ("read", "grep"):
                        bucket["opened"] += 1
                        bucket["opened_by"].append(kind)
                    elif kind in ("write", "edit"):
                        bucket["modified"] += 1
                        bucket["modified_by"].append(kind)
                        if kind == "edit":
                            bucket["opened"] += 1
                            bucket["opened_by"].append("edit")
                    elif kind == "bash" and bash_reads(source, cleaned):
                        bucket["opened"] += 1
                        bucket["opened_by"].append("bash")
                    else:
                        bucket["mentioned"] += 1

    blob = chr(10).join(agent_blob)
    quoted = {}
    for name, text in injected.items():
        hits = [line for line in distinctive_lines(text) if line in blob]
        if hits:
            quoted[name] = {"lines": len(hits), "example": hits[0][:120]}

    for chunk in gate_blob:
        for found in CONDITION_TOKENS.finditer(chunk):
            start = max(0, found.start() - 60)
            condition_hits.append(chunk[start:found.start() + 80].replace(chr(10), " | "))
        for found in HARNESS_TOKENS.finditer(chunk):
            start = max(0, found.start() - 60)
            harness_hits.append(chunk[start:found.start() + 80].replace(chr(10), " | "))

    last_role, ended_with_tool_call, final_text = None, False, ""
    for line in reversed(lines):
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        message = record.get("message", {})
        role = message.get("role")
        if role not in ("assistant", "toolResult"):
            continue
        content = message.get("content")
        blocks = content if isinstance(content, list) else []
        has_call = any(
            isinstance(block, dict) and block.get("type") == "toolCall" for block in blocks
        )
        texts = [text for text in text_blocks(content) if text.strip()]
        last_role = role
        ended_with_tool_call = role == "assistant" and has_call and not texts
        if role == "assistant" and texts:
            final_text = " ".join(texts).strip()
        break

    unfinished = sorted(
        task_id for task_id, status in task_status.items()
        if status in ("running", "queued", "unknown")
    )
    identity = {
        "first_user_matches_prompt": prompt in first_user,
        "run_code_calls": run_code_calls,
        "worktree_mentioned": worktree.name in raw,
    }
    identity["accepted"] = (
        identity["first_user_matches_prompt"]
        and run_code_calls == 0
        and identity["worktree_mentioned"]
    )

    result = {
        "cell": args.cell,
        "session_dir": args.session_dir,
        "worktree": str(worktree),
        "identity": identity,
        "transcript_lines": len(lines),
        "tool_counts": tool_counts,
        "injected_files": sorted(injected),
        "text_files": {
            "opened": {k: v["opened"] for k, v in stats.items() if v["opened"]},
            "modified": {k: v["modified"] for k, v in stats.items() if v["modified"]},
            "scanned": {k: v["scanned"] for k, v in stats.items() if v["scanned"]},
            "mentioned": {k: v["mentioned"] for k, v in stats.items() if v["mentioned"]},
            "opened_by": {k: v["opened_by"][:8] for k, v in stats.items() if v["opened_by"]},
            "quoted": quoted,
        },
        "never_opened": sorted(k for k, v in stats.items() if not v["opened"]),
        "quoted_without_open": sorted(k for k in quoted if not stats[k]["opened"]),
        "condition_leak": bool(condition_hits),
        "condition_leak_evidence": condition_hits[:5],
        "harness_leak": bool(harness_hits),
        "harness_leak_evidence": harness_hits[:5],
        "contamination": sorted(contamination)[:60],
        "environment_paths": sorted(environment)[:60],
        "system_paths": sorted(system_paths)[:60],
        "inside_worktree": sorted(inside)[:120],
        "completion": {
            "last_role": last_role,
            "ended_with_tool_call": ended_with_tool_call,
            "completed": last_role == "assistant" and not ended_with_tool_call,
            "unfinished_background_tasks": unfinished,
            "final_text": final_text[:600],
        },
    }
    Path(args.out).write_text(json.dumps(result, indent=2) + chr(10))
    print(json.dumps({
        "cell": args.cell,
        "accepted": identity["accepted"],
        "opened": result["text_files"]["opened"],
        "quoted_without_open": result["quoted_without_open"],
        "condition_leak": result["condition_leak"],
        "harness_leak": result["harness_leak"],
        "contamination": len(contamination),
        "completed": result["completion"]["completed"],
        "unfinished": unfinished,
    }))


if __name__ == "__main__":
    main()
