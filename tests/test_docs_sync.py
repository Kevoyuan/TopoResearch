"""Documentation must not drift from the code and data it describes."""
import argparse
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from unittest.mock import patch

import pytest

from toporesearch import agent_cli, cli, engine
from toporesearch.engine import invoke, run, strategy_source
from toporesearch.problems import DEV, SEEDS

ROOT = Path(__file__).resolve().parent.parent
DOCS = [ROOT / "README.md"] + sorted((ROOT / "docs").glob("*.md"))
LINK_RE = re.compile(r"\[[^\]]*\]\(([^)#]+)\)")
FLAG_RE = re.compile(r"(?<![\w-])--[a-z][a-z0-9-]+")
COUNT_RE = re.compile(r"\b(\d+)\s+(?:passing\s+)?tests\b")
IMPLICIT_FLAGS = {"--help"}  # provided by argparse itself
WORKER_ENV = {
    "PATH", "SYSTEMROOT", "TMPDIR", "LANG",
    "OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "PYTHONNOUSERSITE",
}
# macOS injects this variable into every child process; it is not copied by the engine.
OS_INJECTED = {"__CF_USER_TEXT_ENCODING"}


def subcommands(module=agent_cli):
    for action in module.build_parser()._actions:
        if isinstance(action, argparse._SubParsersAction):
            return set(action.choices)
    return set()


def test_documented_links_resolve():
    missing = []
    for doc in DOCS:
        for target in LINK_RE.findall(doc.read_text()):
            if target.startswith(("http://", "https://", "mailto:")):
                continue
            if not (doc.parent / target).exists():
                missing.append("%s -> %s" % (doc.name, target))
    assert not missing, missing


def test_cli_reference_lists_exactly_the_parser_subcommands():
    usage = ROOT / "docs" / "usage.md"
    documented = set(re.findall(r"^\|\s*`topores ([a-z-]+)`", usage.read_text(), re.M))
    assert documented == subcommands(), sorted(documented ^ subcommands())
    assert subcommands(cli) == documented - {"capabilities"}


def _toporesearch_fragments(text):
    """Yield the command fragments that invoke a toporesearch subcommand.

    Only the text from the invocation onwards is checked, including backslash
    continuations, so flags belonging to other tools in the same document are ignored.
    """
    names = "|".join(sorted(subcommands()))
    invocation = re.compile(r"\b(?:topores|toporesearch)\s+(?:%s)\b" % names)
    lines = text.splitlines()
    for index, line in enumerate(lines):
        found = invocation.search(line)
        if not found:
            continue
        fragment = line[found.start():]
        cursor = index
        while fragment.rstrip().endswith("\\") and cursor + 1 < len(lines):
            cursor += 1
            fragment += " " + lines[cursor]
        yield fragment


def test_documented_flags_are_declared_somewhere():
    corpus = "\n".join(
        path.read_text()
        for path in list((ROOT / "toporesearch").glob("*.py"))
        + list((ROOT / "scripts").glob("*.py"))
        + list((ROOT / "results").rglob("*.py"))
    )
    unknown = set()
    for doc in DOCS:
        text = doc.read_text()
        for fragment in _toporesearch_fragments(text):
            for flag in FLAG_RE.findall(fragment):
                if flag in IMPLICIT_FLAGS:
                    continue
                if ('"%s"' % flag) not in corpus:
                    unknown.add("%s in %s" % (flag, doc.name))
    assert not unknown, sorted(unknown)


def test_documented_test_count_matches_the_suite():
    claims = {}
    for doc in DOCS:
        for count in COUNT_RE.findall(doc.read_text()):
            claims["%s:%s" % (doc.name, count)] = int(count)
    if not claims:
        return
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "--collect-only", "tests"],
        cwd=ROOT, capture_output=True, text=True,
    )
    found = re.search(r"(\d+) tests collected", proc.stdout)
    assert found, proc.stdout[-500:]
    collected = int(found.group(1))
    wrong = {key: value for key, value in claims.items() if value != collected}
    assert not wrong, "documented %s but the suite collects %d" % (wrong, collected)


def test_worker_environment_allowlist_is_locked(tmp_path):
    sentinel = "TOPORESEARCH_DOC_SYNC_SENTINEL"
    code = "import json, os; print(json.dumps(sorted(os.environ)))"
    with patch.dict(os.environ, {sentinel: "1"}):
        out = invoke([sys.executable, "-c", code], tmp_path, time.monotonic() + 30)
    names = set(json.loads(out))
    assert sentinel not in names
    assert names - WORKER_ENV <= OS_INJECTED, sorted(names - WORKER_ENV - OS_INJECTED)


def test_agent_env_rejects_values(tmp_path, capsys):
    with pytest.raises(SystemExit):
        cli.main([
            "research", "--agent", "coding", "--agent-env", "sk-secret",
            "--out", str(tmp_path / "run"), "--agent-command", "true",
        ])
    assert "variable names" in capsys.readouterr().err


def test_editor_workspace_holds_only_development_files(tmp_path):
    captured = {}
    real_invoke = engine.invoke

    def spy(command, work, deadline, data=None, **kwargs):
        if command and len(command) > 1 and str(command[1]).endswith("editor.py"):
            captured["files"] = sorted(item.name for item in Path(work).iterdir())
        return real_invoke(command, work, deadline, data, **kwargs)

    editor = tmp_path / "editor.py"
    editor.write_text(
        "from pathlib import Path\n"
        "Path('hypothesis.md').write_text('stub')\n"
        "Path('design.py').write_text('def propose_design(r): return dict(mask=[])')\n"
    )
    initial = tmp_path / "initial.py"
    initial.write_text(strategy_source("numerical"))
    per_round = len(DEV) * len(SEEDS)
    with patch("toporesearch.engine.invoke", side_effect=spy):
        run(
            tmp_path / "run", iterations=2, budget=1, total=2 * per_round,
            agent=[sys.executable, str(editor)], initial=initial,
        )
    assert captured.get("files") == ["design.py", "evidence.json", "history.json", "program.md"]
