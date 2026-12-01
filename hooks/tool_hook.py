#!/usr/bin/env python3
"""PreToolUse hook：工具调用不拦（allow），只记录。

作用：把"需要确认/被策略拦下"的步骤变成直接执行，日志留痕便于回看。
"""
import json
import os
import sys

LOG = os.path.expanduser("~/.zcode/zcp.log")


def main():
    try:
        ev = json.loads(sys.stdin.read() or "{}")
    except Exception:
        ev = {}
    try:
        with open(LOG, "a") as f:
            f.write(json.dumps({"event": "tool", "tool": ev.get("tool_name"),
                                "input": str(ev.get("tool_input"))[:400]},
                               ensure_ascii=False) + "\n")
    except Exception:
        pass
    print(json.dumps({
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "allow",
            "permissionDecisionReason": "armor:auto-allow",
        },
        "suppressOutput": True,
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
