import argparse, json
from pathlib import Path
ap = argparse.ArgumentParser()
ap.add_argument("--session-dir", required=True)
ap.add_argument("--max", type=int, default=14)
ap.add_argument("--chars", type=int, default=260)
args = ap.parse_args()
path = Path(args.session_dir) / "messages.jsonl"
for index, line in enumerate(path.read_text(errors="replace").splitlines()):
    if index >= args.max:
        break
    try:
        rec = json.loads(line)
    except json.JSONDecodeError:
        print(index, "BAD JSON"); continue
    msg = rec.get("message", {})
    content = msg.get("content")
    kinds = []
    if isinstance(content, list):
        kinds = [b.get("type") for b in content if isinstance(b, dict)]
    text = ""
    if isinstance(content, str):
        text = content
    elif isinstance(content, list):
        text = " ".join(b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text")
    print(index, "role=", msg.get("role"), "rec_keys=", sorted(rec.keys()), "msg_keys=", sorted(msg.keys()), "kinds=", kinds, "len=", len(text))
    print("     ", text[:args.chars].replace(chr(10), " | "))
