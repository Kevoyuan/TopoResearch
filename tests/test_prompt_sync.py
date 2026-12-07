"""In-loop prompts must agree with the code and the policy that enforce them.

The prompts are runtime inputs to the research loop, so their text stays. What must not
happen is a prompt promising a rule that no check enforces, or quoting a number the code
no longer uses.
"""
import re
from pathlib import Path

from toporesearch import api_editor, codex_editor, outer_study
from toporesearch.policy import FORBIDDEN_MODULES, blocked_module, check_design_source
from toporesearch.problems import CASES, SEEDS

ROOT = Path(__file__).resolve().parent.parent
PROGRAM = (ROOT / "toporesearch" / "assets" / "program.md").read_text()
PROMPTS = {
    "assets/program.md": PROGRAM,
    "api_editor.SYSTEM_PROMPT": api_editor.SYSTEM_PROMPT,
    "outer_study.OUTER_PROGRAM": outer_study.OUTER_PROGRAM,
    "codex_editor.PROMPT": codex_editor.PROMPT,
}
TICK = chr(96)
BACKTICKED = re.compile(TICK + r"([A-Za-z_][A-Za-z0-9_]*)" + TICK)
SOURCE = "import {module}\n\n\ndef propose_design(request):\n    return {{}}\n"


def test_program_volume_cap_matches_every_problem():
    assert "75%" in PROGRAM
    assert {case.fraction for case in CASES.values()} == {0.75}


def test_program_seeds_match_the_development_seeds():
    assert "seeds 11 and 29" in PROGRAM
    assert SEEDS == (11, 29)


def test_prompts_never_advertise_a_forbidden_module():
    for name, text in PROMPTS.items():
        for token in BACKTICKED.findall(text):
            assert token not in FORBIDDEN_MODULES, (name, token)


def test_prompt_library_claim_is_allowed_by_the_policy():
    for module in ("numpy", "scipy"):
        assert module not in FORBIDDEN_MODULES
        assert not blocked_module(module)


def test_prompt_ban_on_importing_the_package_is_enforced():
    for module in ("toporesearch", "toporesearch.fem", "toporesearch.engine"):
        assert check_design_source(SOURCE.format(module=module)), module
    assert blocked_module("toporesearch")
    assert blocked_module("toporesearch.fem")


def test_prompt_ban_on_a_private_solver_is_enforced():
    for module in ("subprocess", "socket", "ctypes"):
        assert module in FORBIDDEN_MODULES
        assert check_design_source(SOURCE.format(module=module))
