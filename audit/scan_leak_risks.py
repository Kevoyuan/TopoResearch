import json, re
from pathlib import Path
STORE = Path("/Users/kevinsyuan/.minimax/v2/sessions/2026/12/06")
GITREVEAL = re.compile(r"git\s+(?:log|show|branch|reflog|describe|cat-file|rev-list|shortlog)|git\s+-C[^|;&]*\s+(?:log|show|branch)")
HARNESS = re.compile(r"harness|probes/|PREREGISTRATION|cells\.json|cell_inputs|grade\.py|blind\.py|prepare_judge|run_cells|setup_cells|build_inputs|leak_audit|find_sessions|inventory\.json|prompts/t[12]")
def blocks(obj, kind, out):
    if isinstance(obj, dict):
        if obj.get("type") == kind:
            out.append(obj)
        for v in obj.values():
            blocks(v, kind, out)
    elif isinstance(obj, list):
        for v in obj:
            blocks(v, kind, out)
for d in sorted(STORE.iterdir()):
    m = d / "messages.jsonl"
    if not m.is_file():
        continue
    text = m.read_text(errors="replace")
    if '"run_code"' in text:
        continue
    wt = re.search(r"w-[0-9a-f]{8}", text)
    first = ""
    reveal_args, harness_args, cond_results, shim_args = [], [], [], []
    for line in text.splitlines():
        try:
            rec = json.loads(line)
        except json.JSONDecodeError:
            continue
        msg = rec.get("message", {})
        role = msg.get("role")
        content = msg.get("content")
        if role == "user" and not first and isinstance(content, list):
            first = " ".join(b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text")
        if role == "toolResult" and isinstance(content, list):
            blob = " ".join(b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text")
            if "ablation condition" in blob:
                cond_results.append(blob[:120].replace(chr(10), " | "))
        tcalls = []
        blocks(content, "toolCall", tcalls)
        for call in tcalls:
            blob = json.dumps(call.get("arguments", {}))
            if GITREVEAL.search(blob):
                reveal_args.append(blob[:150].replace(chr(10), " | "))
            if HARNESS.search(blob):
                harness_args.append(blob[:150].replace(chr(10), " | "))
            if "shim" in blob or "ISOLATE" in blob:
                shim_args.append(blob[:120].replace(chr(10), " | "))
    print("==", d.name[:22], "wt=", wt.group(0) if wt else None)
    print("   first_msg_has_shim_or_isolate=", bool(re.search(r"shim|ISOLATE", first)), "first_len=", len(first))
    print("   git_reveal_calls=", len(reveal_args), reveal_args[:2])
    print("   condition_in_results=", len(cond_results), cond_results[:1])
    print("   harness_arg_calls=", len(harness_args), harness_args[:2])
    print("   shim_arg_calls=", len(shim_args))
