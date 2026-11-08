"""condense.py TRANSCRIPT OUT [lean] — lean caps skill reads at 300 chars (for a reader that can open FROZEN itself; FROZEN is CONDENSE_FROZEN, path prefixes joined by os.pathsep, empty by default); the agent's text, its tool calls, and the tool results it saw (skill reads in full, others capped) as plain text for a model with no tools."""
import json, os, sys, tempfile
FROZEN = tuple(p for p in os.environ.get("CONDENSE_FROZEN", "").split(os.pathsep) if p)


def condense(tr, out, lean=False):
    SKILL_CAP = 300 if lean else 60000
    lines, n, pending = [], 0, {}
    for l in open(tr):
        try: r = json.loads(l)
        except Exception: continue
        m = r.get("message") if isinstance(r, dict) else None
        for c in (m.get("content") if isinstance(m, dict) and isinstance(m.get("content"), list) else []):
            if not isinstance(c, dict): continue
            if c.get("type") == "text" and r.get("type") == "assistant":
                n += 1; lines.append(f"\n[{n}] AGENT: {c['text'].strip()}")
            elif c.get("type") == "tool_use":
                n += 1; i = c.get("input") or {}
                arg = i.get("command") or i.get("file_path") or i.get("pattern") or json.dumps(i)[:300]
                pending[c.get("id")] = str(arg)
                lines.append(f"\n[{n}] TOOL {c.get('name')}: {str(arg)[:600]}")
            elif c.get("type") == "tool_result":
                body = c.get("content")
                body = "".join(x.get("text", "") for x in body if isinstance(x, dict)) if isinstance(body, list) else str(body)
                cap = SKILL_CAP if any(f in pending.get(c.get("tool_use_id"), "") for f in FROZEN) else 3000
                lines.append(f"   RESULT ({len(body)} chars{', shown in full' if len(body) <= cap else f', first {cap}'}):\n{body[:cap]}")
    open(out, "w").write("\n".join(lines)); print(f"{out}: {n} steps, {sum(map(len, lines))} chars")
    return n, "\n".join(lines)


def selftest():
    """Plant a transcript with one tool call, one result, one agent text and one junk line."""
    rec = [{"type": "assistant", "message": {"content": [{"type": "text", "text": "hello"}]}},
           {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": "ls"}}]}},
           {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "t1", "content": "x" * 5000}]}}]
    with tempfile.TemporaryDirectory() as d:
        tr, out = d + "/t.jsonl", d + "/o.txt"
        open(tr, "w").write("\n".join(json.dumps(r) for r in rec) + "\nnot json\n")
        n, text = condense(tr, out)
    assert n == 2, n
    assert "AGENT: hello" in text and "TOOL Bash: ls" in text, text[:300]
    assert "RESULT (5000 chars, first 3000)" in text, text[:300]
    print("condense selftest ok")


if __name__ == "__main__":
    if sys.argv[1:] == ["--selftest"]: selftest()
    else: condense(sys.argv[1], sys.argv[2], sys.argv[3:] == ["lean"])
