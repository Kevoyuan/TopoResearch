import json, re
from pathlib import Path
STORE = Path("/Users/kevinsyuan/.minimax/v2/sessions/2026/12/06")
REM = re.compile(r"<system-reminder>.*?</system-reminder>", re.S)
def toolnames(obj, acc):
    if isinstance(obj, dict):
        if obj.get("type") == "toolCall" and "name" in obj:
            acc[obj["name"]] = acc.get(obj["name"], 0) + 1
        for v in obj.values():
            toolnames(v, acc)
    elif isinstance(obj, list):
        for v in obj:
            toolnames(v, acc)
for d in sorted(STORE.iterdir()):
    m = d / "messages.jsonl"
    if not m.is_file():
        print(d.name, "NO messages.jsonl"); continue
    text = m.read_text(errors="replace")
    first = ""; roles = []; acc = {}
    for line in text.splitlines():
        try:
            rec = json.loads(line)
        except json.JSONDecodeError:
            continue
        msg = rec.get("message", {})
        role = msg.get("role")
        roles.append(role)
        toolnames(msg.get("content"), acc)
        if role == "user" and not first:
            content = msg.get("content")
            parts = []
            if isinstance(content, str):
                parts.append(content)
            elif isinstance(content, list):
                for b in content:
                    if isinstance(b, dict) and b.get("type") == "text":
                        parts.append(b.get("text", ""))
            first = REM.sub("", " ".join(parts)).strip()
    sids = sorted(set(re.findall(r"mvs_[0-9a-f]{32}", text)))
    wts = sorted(set(re.findall(r"w-[0-9a-f]{8}", text)))
    print("==", d.name)
    print("   lines", len(text.splitlines()), "roles", roles[:8], "tools", acc)
    print("   sids", sids[:4], "worktrees", wts[:6])
    print("   first:", first[:200].replace(chr(10), " | "))
