"""Self-tests for the ablation harness: the failure modes this audit actually hit.

Each test encodes a mistake that corrupted, or would have corrupted, a measurement:
a condition label readable from git metadata, an anonymous patch id that encoded the
condition, a transcript matched by worktree name alone, and a leak auditor that could
not tell a real read from a path mention.
"""
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

AUDIT = Path(__file__).resolve().parent
ROOT = AUDIT.parents[2]
CELLS = {cell["id"]: cell for cell in json.loads((AUDIT / "cell_inputs.json").read_text())}
COMMITS = json.loads((AUDIT / "condition_commits.json").read_text())
CONDITIONS = json.loads((AUDIT / "conditions.json").read_text())
TEXT_SET = CONDITIONS["text_under_test"]
LABEL = re.compile(r"ablation condition|condition [ABC]\b|ablation/[ABC]\b", re.I)

sys.path.insert(0, str(AUDIT))
import run_cells  # noqa: E402
import run_judge  # noqa: E402

# Cells that had already started when the condition labels were removed (DEVIATIONS D1, D8).
PRE_SANITISATION = {"B-t1-r1", "B-t1-r2", "C-t1-r1"}


def git(*args):
    return subprocess.run(
        ["git", "-C", str(ROOT), *args], capture_output=True, text=True
    )


def write_transcript(directory, blocks):
    directory.mkdir(parents=True, exist_ok=True)
    lines = [json.dumps({"message": block}) for block in blocks]
    (directory / "messages.jsonl").write_text(chr(10).join(lines) + chr(10))
    return directory


def audit(cell, directory, out):
    proc = subprocess.run(
        [sys.executable, str(AUDIT / "leak_audit.py"), "--cell", cell,
         "--session-dir", str(directory), "--out", str(out)],
        capture_output=True, text=True,
    )
    assert proc.returncode == 0, proc.stderr[-400:]
    return json.loads(Path(out).read_text())


def user_message(text):
    return {"role": "user", "content": [{"type": "text", "text": text}]}


def assistant(*blocks):
    return {"role": "assistant", "content": list(blocks)}


def text_block(text):
    return {"type": "text", "text": text}


def call(name, **arguments):
    return {"type": "toolCall", "name": name, "arguments": arguments}


@pytest.mark.parametrize("condition", ["A", "B", "C"])
def test_condition_commits_do_not_name_their_condition(condition):
    entry = COMMITS[condition]
    message = git("log", "-1", "--format=%s%n%b", entry["commit"]).stdout
    assert not LABEL.search(message), (condition, message)
    tree = git("rev-parse", entry["commit"] + "^{tree}").stdout.strip()
    assert tree == entry["tree"], (condition, tree, entry["tree"])


def test_no_branch_ref_names_a_condition():
    branches = git("branch", "--format=%(refname:short)").stdout
    assert "ablation/" not in branches, branches


def test_anonymous_patch_ids_are_opaque():
    # A six-digit hex id may contain a, b or c by chance; that carries no information about
    # the condition. What must never happen is an id that embeds the cell id.
    for map_path in sorted((AUDIT / "judge").glob("*-anon-map.json")):
        anon_map = json.loads(map_path.read_text())
        assert anon_map, map_path
        assert len(set(anon_map)) == len(anon_map), map_path
        for anon, cell_id in anon_map.items():
            assert re.fullmatch(r"P[0-9a-f]{6}", anon), anon
            flat = cell_id.lower().replace("-", "")
            assert flat not in anon.lower(), (anon, cell_id)


def test_blinded_patches_never_name_a_text_file():
    patches = sorted((AUDIT / "blind").glob("*.patch"))
    if not patches:
        pytest.skip("no blinded patches yet")
    for patch in patches:
        body = patch.read_text()
        for name in TEXT_SET:
            assert name not in body, (patch.name, name)


def test_leak_auditor_flags_a_planted_condition_label(tmp_path):
    directory = write_transcript(tmp_path / "session", [
        user_message("placeholder"),
        assistant(text_block("working"), call("bash", command="git log --oneline")),
        {"role": "toolResult", "toolName": "bash",
         "content": [text_block("9eed365 ablation condition B: domain-only text")]},
        assistant(text_block("done")),
    ])
    result = audit("A-t1-r1", directory, tmp_path / "out.json")
    assert result["condition_leak"] is True
    assert result["condition_leak_evidence"]


def test_leak_auditor_separates_a_read_from_a_mention(tmp_path):
    mention = write_transcript(tmp_path / "mention", [
        user_message("placeholder"),
        assistant(call("bash", command="ls docs && wc -c README.md")),
        assistant(text_block("done")),
    ])
    read = write_transcript(tmp_path / "read", [
        user_message("placeholder"),
        assistant(call("bash", command="cat README.md")),
        assistant(text_block("done")),
    ])
    assert audit("A-t1-r1", mention, tmp_path / "mention.json")["text_files"]["opened"] == {}
    opened = audit("A-t1-r1", read, tmp_path / "read.json")["text_files"]["opened"]
    assert opened.get("README.md") == 1


def test_leak_auditor_detects_a_quoted_doc_line(tmp_path):
    line = None
    for candidate in (AUDIT / "cells" / "A-t1-r1" / "system.txt").read_text().splitlines():
        stripped = candidate.strip()
        if len(stripped) >= 45 and len(stripped.split()) >= 6:
            line = stripped
            break
    assert line, "the injected block must contain a distinctive line"
    directory = write_transcript(tmp_path / "quoted", [
        user_message("placeholder"),
        assistant(text_block("the docs say: " + line)),
        assistant(text_block("done")),
    ])
    result = audit("A-t1-r1", directory, tmp_path / "quoted.json")
    assert result["text_files"]["quoted"], result["text_files"]
    assert "README.md" in result["quoted_without_open"] or result["text_files"]["quoted"]


def test_leak_auditor_rejects_a_foreign_transcript(tmp_path):
    directory = write_transcript(tmp_path / "foreign", [
        user_message("a completely different prompt"),
        assistant(text_block("done")),
    ])
    result = audit("A-t1-r1", directory, tmp_path / "foreign.json")
    assert result["identity"]["accepted"] is False
    assert result["identity"]["first_user_matches_prompt"] is False

def make_repo(tmp_path, message):
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True)
    (repo / "f.txt").write_text("x")
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
    subprocess.run(
        ["git", "-C", str(repo), "-c", "user.email=t@example.com", "-c", "user.name=t",
         "-c", "commit.gpgsign=false", "commit", "-q", "-m", message],
        check=True,
    )
    head = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "HEAD"],
        capture_output=True, text=True, check=True,
    ).stdout.strip()
    return repo, head


def test_runner_refuses_a_self_describing_head(tmp_path):
    repo, head = make_repo(tmp_path, "ablation condition B: domain-only text")
    reasons = run_cells.preflight(
        {"id": "X", "condition": "B", "worktree": str(repo)},
        commits={"B": {"commit": head}},
    )
    assert any("names a condition" in reason for reason in reasons), reasons


def test_runner_refuses_the_wrong_condition_commit(tmp_path):
    repo, _ = make_repo(tmp_path, "snapshot")
    reasons = run_cells.preflight(
        {"id": "X", "condition": "B", "worktree": str(repo)},
        commits={"B": {"commit": "0" * 40}},
    )
    assert any("is not the B condition commit" in reason for reason in reasons), reasons


def test_runner_accepts_a_sanitised_head(tmp_path):
    repo, head = make_repo(tmp_path, "snapshot")
    reasons = run_cells.preflight(
        {"id": "X", "condition": "B", "worktree": str(repo)},
        commits={"B": {"commit": head}},
    )
    assert reasons == []


def test_only_recorded_cells_ran_on_a_self_describing_head():
    for cell in CELLS.values():
        if cell["id"] in PRE_SANITISATION:
            continue
        message = run_cells.head_message(cell["worktree"])
        assert not LABEL.search(message), (cell["id"], message)


def test_judge_runner_reads_every_patch_id(tmp_path):
    batch = tmp_path / "batch.txt"
    batch.write_text(
        "rubric\n\n===== PATCH Pa1b2c3 =====\ndiff\n===== END PATCH Pa1b2c3 =====\n\n"
        "===== PATCH Pd4e5f6 =====\ndiff\n===== END PATCH Pd4e5f6 =====\n"
    )
    assert run_judge.PATCH_ID.findall(batch.read_text()) == ["Pa1b2c3", "Pd4e5f6"]


def test_anonymous_ids_are_unique_across_tasks():
    seen = {}
    for map_path in sorted((AUDIT / "judge").glob("*-anon-map.json")):
        for anon, cell_id in json.loads(map_path.read_text()).items():
            assert anon not in seen, (anon, seen.get(anon), cell_id)
            seen[anon] = cell_id


def test_judge_batches_name_neither_cells_nor_conditions():
    batches = sorted((AUDIT / "judge").glob("t?-batch*.txt"))
    if not batches:
        pytest.skip("no judge batches yet")
    for batch in batches:
        body = batch.read_text()
        assert not LABEL.search(body), batch.name
        for cell_id in CELLS:
            assert cell_id not in body, (batch.name, cell_id)
        for name in TEXT_SET:
            assert name not in body, (batch.name, name)


def test_judge_timeout_parsing():
    assert run_judge.seconds("20m") == 1200
    assert run_judge.seconds("900s") == 900
    assert run_judge.seconds("1h") == 3600
    assert run_judge.seconds("45") == 45
    with pytest.raises(ValueError):
        run_judge.seconds("20 minutes")
