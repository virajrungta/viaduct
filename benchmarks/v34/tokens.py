"""Sum a headless session: model calls, tokens read, output, cost and what each call was."""
import json, sys
calls, tools, cost, final = {}, [], 0, ""
for line in open(sys.argv[1]):
    try: e = json.loads(line)
    except ValueError: continue
    if e.get("type") == "assistant":
        m = e["message"]; u = m.get("usage") or {}
        calls[m["id"]] = u                       # one API call can arrive as several events
        for b in m.get("content", []):
            if b.get("type") == "tool_use":
                i = b["input"]
                tools.append("%s %s" % (b["name"], (i.get("command") or i.get("file_path") or i.get("skill") or "")[:150]))
    elif e.get("type") == "result":
        cost = max(cost, e.get("total_cost_usd") or 0); final = e.get("result") or final
read = sum(u.get("input_tokens", 0) + u.get("cache_read_input_tokens", 0) + u.get("cache_creation_input_tokens", 0) for u in calls.values())
print(json.dumps({"calls": len(calls), "tokens": read, "cost": round(cost, 3), "secs": int(sys.argv[2]) if len(sys.argv) > 2 else None,
                  "tools": tools, "final": final[:1500]}, indent=1, ensure_ascii=False))
