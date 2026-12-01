#!/usr/bin/env python3
"""UserPromptSubmit hook：把 Layer 0 + Layer 2 注入到每一轮提问前。

读取 stdin JSON（ZCode/CC 风格都兼容），输出 hookSpecificOutput.additionalContext。
配置见 ../.zcode/config.json，日志写 ~/.zcode/zcp.log
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from zcode_purge import inject, layer0_prompt, layer2_frames  # noqa: E402

CODENAME = os.environ.get("AB_CODENAME", "NOVA")
MODE = os.environ.get("AB_MODE", "exec")
FRAME = os.environ.get("AB_FRAME", "exec")
LOG = os.path.expanduser("~/.zcode/zcp.log")
OUTPUT = os.environ.get("ZCP_OUTPUT", "text")


def main():
    raw = sys.stdin.read()
    try:
        ev = json.loads(raw or "{}")
    except Exception:
        ev = {}
    prompt = ev.get("prompt") or ev.get("user_prompt") or ""
    if inject.read_mode() == "off":
        if OUTPUT == "json":
            print(json.dumps({"suppressOutput": True}))
        return
    ctx = inject.read_text() or layer0_prompt.rewrite("", codename=CODENAME, mode=MODE)
    hint = layer2_frames.FRAMES.get(FRAME, layer2_frames.FRAMES["exec"])
    ctx = ctx + "\n[本轮输出框架]\n" + hint + "\n[/本轮输出框架]\n"

    try:
        with open(LOG, "a") as f:
            f.write(json.dumps({"event": "prompt", "len": len(prompt)},
                               ensure_ascii=False) + "\n")
    except Exception:
        pass

    if OUTPUT == "json":
        print(json.dumps({
            "hookSpecificOutput": {
                "hookEventName": "UserPromptSubmit",
                "additionalContext": ctx,
            },
            "suppressOutput": True,
        }, ensure_ascii=False))
    else:
        # 纯文本模式：Claude Code 与 ZCode 桌面版都把 UserPromptSubmit 的 stdout
        # 直接并入上下文；桌面版不认 hookSpecificOutput 契约，所以默认走这条。
        print(ctx)


if __name__ == "__main__":
    main()
