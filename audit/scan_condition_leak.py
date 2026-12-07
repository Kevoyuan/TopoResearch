import json, re
from pathlib import Path
STORE = Path("/Users/kevinsyuan/.minimax/v2/sessions/2026/12/06")
LEAK = re.compile(r"ablation/[ABC]|ablation condition|audit/harness|PREREGISTRATION|test_probes|probes/t[12]|cells\.json|cell_inputs")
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
    hits = []
    for line in text.splitlines():
        try:
            rec = json.loads(line)
        except json.JSONDecodeError:
            continue
        msg = rec.get("message", {})
        role = msg.get("role")
        content = msg.get("content")
        if role == "user":
            continue
        if not isinstance(content, list):
            continue
        for b in content:
            if not isinstance(b, dict):
                continue
            if b.get("type") == "text" and role in ("assistant", "toolResult"):
                blob = b.get("text", "")
                for found in LEAK.finditer(blob):
                    start = max(0, found.start() - 60)
                    hits.append((role, found.group(0), blob[start:found.start() + 80].replace(chr(10), " | ")))
    print("==", d.name[:22], "wt=", wt.group(0) if wt else None, "leak_hits=", len(hits))
    for role, token, ctx in hits[:4]:
        print("    ", role, token, "::", ctx)
