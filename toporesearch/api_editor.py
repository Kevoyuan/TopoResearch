"""Minimal OpenAI-compatible LLM API editor adapter (stdlib only).

Works with OpenAI, DeepSeek, OpenRouter, or local Ollama/vLLM endpoints.
Reads program.md, design.py, history.json and evidence.json from the
controller workspace and writes updated design.py and hypothesis.md.
"""

import argparse
import json
import os
from pathlib import Path
import re
import sys
from typing import Optional
from urllib import error, parse, request

WORKSPACE_FILES = ("program.md", "design.py", "history.json", "evidence.json")
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}
MAX_EVIDENCE_CHARS = 60_000

SYSTEM_PROMPT = """You are one TopoResearch autonomous research iteration.
Propose a specific, testable algorithmic improvement to propose_design(request) in design.py.
Do not merely pick a different predefined method. Keep propose_design(request) JSON-compatible.
Request fields: step, seed, domain (binary designable cells), pads (mandatory cells),
target (maximum occupied-cell count), problem (name, shape, spacing, load_axes, material
and load properties), best (null or score, mask, energy, params).
Return a dictionary with mask (same shape, 0/1) and optional JSON-compatible params.
The mask must be face-connected, include all pads, and stay inside domain.
Do not run private FEM calls or alter evaluation logic.

Respond with a single JSON object with exactly two string keys:
{"hypothesis": "<concise rationale grounded in history/evidence>", "design_py": "<full updated design.py source>"}
"""


def _endpoint(base_url: str) -> str:
    parsed = parse.urlparse(base_url.strip())
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError(f"Invalid --base-url (must be http/https): {base_url!r}")
    url = base_url.strip().rstrip("/")
    return url if url.endswith("/chat/completions") else f"{url}/chat/completions"


def _is_local(base_url: str) -> bool:
    return (parse.urlparse(base_url).hostname or "").lower() in LOCAL_HOSTS


def _build_user_prompt(workspace: Path) -> str:
    parts = []
    for name in WORKSPACE_FILES:
        text = (workspace / name).read_text(encoding="utf-8")
        if name == "evidence.json" and len(text) > MAX_EVIDENCE_CHARS:
            text = text[:MAX_EVIDENCE_CHARS] + "\n... [truncated]\n"
        parts.append(f"=== {name} ===\n{text}")
    return "\n\n".join(parts)


def parse_response(content: str) -> tuple[str, str]:
    """Extract (hypothesis, design_py) from JSON or markdown-fenced LLM output."""
    text = content.strip()
    candidates = [text]
    fenced_json = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)
    if fenced_json:
        candidates.insert(0, fenced_json.group(1))
    brace = re.search(r"\{.*\}", text, re.S)
    if brace:
        candidates.append(brace.group(0))
    for candidate in candidates:
        try:
            obj = json.loads(candidate)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict) and isinstance(obj.get("design_py"), str):
            hyp = str(obj.get("hypothesis") or "").strip()
            code = obj["design_py"].strip()
            if hyp and code:
                return hyp, code + "\n"

    py_block = re.search(r"```(?:python|py)?\s*\n(.*?)```", text, re.S)
    if py_block:
        code = py_block.group(1).strip()
        hyp = (text[: py_block.start()] + "\n" + text[py_block.end() :]).strip()
        if hyp and code:
            return hyp, code + "\n"
    raise ValueError("LLM response did not contain both hypothesis and design_py.")


def _validate_design(code: str) -> None:
    from .policy import check_design_source

    violations = check_design_source(code)
    if violations:
        raise ValueError("design.py policy violation: " + "; ".join(violations))


def call_chat_api(
    endpoint: str,
    model: str,
    api_key: str,
    messages: list[dict],
    *,
    timeout: float = 180.0,
    temperature: Optional[float] = None,
    max_tokens: Optional[int] = None,
) -> str:
    payload: dict = {"model": model, "messages": messages}
    if temperature is not None:
        payload["temperature"] = temperature
    if max_tokens is not None:
        payload["max_tokens"] = max_tokens
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    req = request.Request(
        endpoint,
        data=json.dumps(payload).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    try:
        with request.urlopen(req, timeout=timeout) as resp:
            body = json.loads(resp.read().decode("utf-8"))
    except error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")[:400]
        raise RuntimeError(f"LLM API HTTP {exc.code}: {detail}") from exc
    except error.URLError as exc:
        raise RuntimeError(f"LLM API connection failed: {exc.reason}") from exc

    choices = body.get("choices") or []
    if not choices or not isinstance(choices[0], dict):
        raise RuntimeError("LLM API response missing choices.")
    content = (choices[0].get("message") or {}).get("content")
    if isinstance(content, list):
        content = "".join(
            part.get("text", "") for part in content if isinstance(part, dict)
        )
    if not isinstance(content, str) or not content.strip():
        raise RuntimeError("LLM API returned empty message content.")
    return content


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="toporesearch api-editor")
    parser.add_argument(
        "--base-url",
        default=os.environ.get("LLM_BASE_URL")
        or os.environ.get("OPENAI_BASE_URL")
        or "https://api.openai.com/v1",
        help="OpenAI-compatible API base URL (env: LLM_BASE_URL / OPENAI_BASE_URL).",
    )
    parser.add_argument(
        "--model",
        default=os.environ.get("LLM_MODEL")
        or os.environ.get("OPENAI_MODEL")
        or "gpt-4.1-mini",
        help="Model name (env: LLM_MODEL / OPENAI_MODEL).",
    )
    parser.add_argument(
        "--api-key-env",
        default="",
        help="Optional env var name holding the API key (default: LLM_API_KEY or OPENAI_API_KEY).",
    )
    parser.add_argument("--timeout", type=float, default=180.0)
    parser.add_argument("--temperature", type=float, default=None)
    parser.add_argument("--max-tokens", type=int, default=None)
    args = parser.parse_args(argv)

    workspace = Path.cwd()
    if not all((workspace / name).is_file() for name in WORKSPACE_FILES):
        print(
            "Run this adapter through toporesearch research --agent coding.",
            file=sys.stderr,
        )
        return 2

    if args.api_key_env:
        api_key = os.environ.get(args.api_key_env, "").strip()
    else:
        api_key = (
            os.environ.get("LLM_API_KEY") or os.environ.get("OPENAI_API_KEY") or ""
        ).strip()

    try:
        endpoint = _endpoint(args.base_url)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2

    if not api_key and not _is_local(args.base_url):
        key_name = args.api_key_env or "LLM_API_KEY"
        print(
            f"Missing API key: set {key_name} and forward it with --agent-env {key_name}.",
            file=sys.stderr,
        )
        return 2

    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": _build_user_prompt(workspace)},
    ]
    try:
        content = call_chat_api(
            endpoint,
            args.model,
            api_key,
            messages,
            timeout=args.timeout,
            temperature=args.temperature,
            max_tokens=args.max_tokens,
        )
        hypothesis, design_py = parse_response(content)
        _validate_design(design_py)
    except (RuntimeError, ValueError, SyntaxError) as exc:
        print(f"api-editor failed: {exc}", file=sys.stderr)
        return 2

    (workspace / "hypothesis.md").write_text(hypothesis + "\n", encoding="utf-8")
    (workspace / "design.py").write_text(design_py, encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
