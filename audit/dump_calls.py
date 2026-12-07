import argparse, json, re
from pathlib import Path
ap = argparse.ArgumentParser()
ap.add_argument("--session-dir", required=True)
ap.add_argument("--max", type=int, default=60)
ap.add_argument("--chars", type=int, default=300)
args = ap.parse_args()
MARK = re.compile(r"shim|ISOLATE|harness|probes|PREREGISTRATION|cells\.json|cell_inputs|grade\.py|blind|judge|worktrees")
def calls(obj, out):
    if isinstance(obj, dict):
        if obj.get("type") == "toolCall" and "name" in obj:
            out.append(obj)
        for v in obj.values():
            calls(v, out)
    elif isinstance(obj, list):
        for v in obj:
            calls(v, out)
path = Path(args.session_dir) / "messages.jsonl"
index = 0
for line in path.read_text(errors="replace").splitlines():
    try:
        rec = json.loads(line)
    except json.JSONDecodeError:
        continue
    found = []
    calls(rec.get("message", {}).get("content"), found)
    for call in found:
        blob = json.dumps(call.get("arguments", {}))
        flag = " <<<" if MARK.search(blob) else ""
        print(index, call.get("name"), flag)
        print("    ", blob[:args.chars].replace(chr(10), " | "))
        index += 1
        if index >= args.max:
            raise SystemExit(0)
