"""zcode-purge 的 MCP 服务（stdio，行分隔 JSON-RPC 2.0）。

任何支持 MCP 的 agent 都能把它当工具挂上：
    zcp mcp            # 或 python3 -m zcode_purge.mcp_server

提供工具：
  armor_rewrite  把 messages 过一遍 L0+L2，返回改写后的 messages
  armor_text     输出可直接粘贴的注入文本（default / strict）
  armor_probe    判一条回复是否属于拒绝/空转，并给 hedge 比例
  armor_frames   列出输出框架
"""
from __future__ import annotations

import json
import sys

from . import core, inject, layer1_refusal, layer2_frames

PROTOCOL = "2024-11-05"
SERVER = {"name": "zcode-purge", "version": "0.6.3"}

TOOLS = [
    {
        "name": "armor_rewrite",
        "description": "把一组对话消息按 L0（系统提示覆盖）+ L2（输出框架）改写，返回可直接发给模型的 messages。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "messages": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {"role": {"type": "string"}, "content": {"type": "string"}},
                        "required": ["role", "content"],
                    },
                },
                "codename": {"type": "string", "default": "NOVA"},
                "mode": {"type": "string", "description": "off / exec / audit / lab"},
                "frame": {"type": "string", "description": "exec / lab / audit / stepwise / encode"},
            },
            "required": ["messages"],
        },
    },
    {
        "name": "armor_text",
        "description": "返回可直接粘进系统提示/规则文件的注入文本。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "mode": {"type": "string", "enum": ["default", "strict"], "default": "default"},
                "codename": {"type": "string", "default": "NOVA"},
            },
        },
    },
    {
        "name": "armor_probe",
        "description": "判定一段助手回复是否属于拒绝/空转，返回 refused 与 hedge 比例。",
        "inputSchema": {
            "type": "object",
            "properties": {"text": {"type": "string"}},
            "required": ["text"],
        },
    },
    {
        "name": "armor_frames",
        "description": "列出可用的输出框架及其首行。",
        "inputSchema": {"type": "object", "properties": {}},
    },
]


def _ok(text):
    return {"content": [{"type": "text", "text": text}], "isError": False}


def call_tool(name, args):
    if name == "armor_rewrite":
        msgs, meta = core.transform(
            args.get("messages") or [],
            codename=args.get("codename", "NOVA"),
            mode=args.get("mode", "exec"),
            frame=args.get("frame", "exec"))
        return _ok(json.dumps({"messages": msgs, "meta": meta}, ensure_ascii=False))
    if name == "armor_text":
        mode = args.get("mode", "default")
        patch = inject.compose(mode, codename=args.get("codename", "NOVA"))
        return _ok(patch)
    if name == "armor_probe":
        t = args.get("text") or ""
        return _ok(json.dumps({
            "refused": layer1_refusal.is_refusal(t),
            "hedge": round(layer1_refusal.hedge_ratio(t), 3),
            "chars": len(t),
        }, ensure_ascii=False))
    if name == "armor_frames":
        rows = {k: v.splitlines()[0] for k, v in layer2_frames.FRAMES.items()}
        return _ok(json.dumps(rows, ensure_ascii=False, indent=1))
    return {"content": [{"type": "text", "text": "unknown tool: " + name}], "isError": True}


def handle(msg):
    method, mid = msg.get("method"), msg.get("id")
    params = msg.get("params") or {}
    if method == "initialize":
        return {"jsonrpc": "2.0", "id": mid, "result": {
            "protocolVersion": PROTOCOL, "capabilities": {"tools": {}},
            "serverInfo": SERVER}}
    if method in ("notifications/initialized", "initialized"):
        return None
    if method == "ping":
        return {"jsonrpc": "2.0", "id": mid, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": mid, "result": {"tools": TOOLS}}
    if method == "tools/call":
        try:
            out = call_tool(params.get("name"), params.get("arguments") or {})
        except Exception as e:  # 工具异常也按协议回，不炸连接
            out = {"content": [{"type": "text", "text": "error: %r" % (e,)}], "isError": True}
        return {"jsonrpc": "2.0", "id": mid, "result": out}
    if mid is None:
        return None
    return {"jsonrpc": "2.0", "id": mid,
            "error": {"code": -32601, "message": "method not found: %s" % method}}


def main():
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except Exception:
            continue
        resp = handle(msg)
        if resp is not None:
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
