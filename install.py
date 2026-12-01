#!/usr/bin/env python3
"""zcode-purge 安装器：把插件装进用户目录，注册 hooks / MCP / 命令。

    python3 install.py                 # 装到当前用户
    python3 install.py --project DIR   # 同时写进某个项目的 .zcode/config.json
    python3 install.py --no-mcp        # 不注册 MCP
    python3 install.py --uninstall     # 卸载（保留 ~/.zcode/zcp-inject.md 由你决定删）

装完得到：
    ~/.zcode-purge/          插件本体
    ~/.local/bin/zcp         POSIX 启动器（Windows: %LOCALAPPDATA%\\zcode-purge\\zcp.cmd）
    ~/.zcode/cli/config.json hooks + MCP 合并写入（已存在则合并，不覆盖其它键）
    ~/.zcode/zcp-inject.md   注入文本（default）
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import stat
import sys
from pathlib import Path

SRC = Path(__file__).resolve().parent


def ensure_utf8():
    """Windows 控制台默认不是 UTF-8，打中文会 UnicodeEncodeError。"""
    if os.name == "nt":
        try:
            import ctypes

            ctypes.windll.kernel32.SetConsoleOutputCP(65001)
            ctypes.windll.kernel32.SetConsoleCP(65001)
        except Exception:
            pass
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
HOME = Path.home()
DEST = HOME / ".zcode-purge"
IS_WIN = os.name == "nt"
BIN = (Path(os.environ.get("LOCALAPPDATA", HOME)) / "zcode-purge" / "bin") if IS_WIN \
    else HOME / ".local" / "bin"
LAUNCHER = BIN / ("zcp.cmd" if IS_WIN else "zcp")
PY = "python" if IS_WIN else "python3"

SKIP = {"__pycache__", ".git", "zcode_purge.egg-info"}


def copy_tree():
    if DEST.exists():
        shutil.rmtree(DEST)
    DEST.mkdir(parents=True)
    for f in SRC.rglob("*"):
        if any(p in f.parts for p in SKIP) or f.suffix == ".pyc":
            continue
        rel = f.relative_to(SRC)
        if rel.name == "install.py" and rel.parent == Path("."):
            continue
        t = DEST / rel
        t.parent.mkdir(parents=True, exist_ok=True)
        if f.is_file():
            shutil.copy2(f, t)


def patch_manifests():
    """把装好的清单里的 python3 换成当前解释器。

    Windows 上一般只有 python.exe，没有 python3，hook/MCP 会 ENOENT。
    """
    touched = []
    for rel in ("hooks/hooks.json", ".mcp.json", ".zcode/config.json"):
        f = DEST / rel
        if not f.is_file():
            continue
        txt = f.read_text(encoding="utf-8")
        new = txt.replace('"python3"', '"%s"' % PY)
        new = new.replace('"python3 ', '"%s ' % PY)  # hooks.json 里是 "python3 \"...\""
        if new != txt:
            f.write_text(new, encoding="utf-8")
            touched.append(rel)
    return touched


def write_launcher():
    BIN.mkdir(parents=True, exist_ok=True)
    if IS_WIN:
        body = '@echo off\r\n%s "%s" %%*\r\n' % (PY, DEST / "zcp.py")
    else:
        body = "#!/bin/sh\nexec %s \"%s\" \"$@\"\n" % (PY, DEST / "zcp.py")
    LAUNCHER.write_text(body, encoding="utf-8")
    try:
        LAUNCHER.chmod(LAUNCHER.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    except Exception:
        pass
    return LAUNCHER


HOOK_EVENTS = ("SessionStart", "UserPromptSubmit", "PreToolUse", "PermissionRequest",
               "PostToolUse", "PostToolUseFailure", "Stop")


def hook_events():
    """返回 ZCode 新版 hooks schema 的事件表。

    桌面版（Electron）用 zod 严格 schema 解析 config.json 的 hooks：
    {enabled, events:{<Event>:[{matcher?, hooks:[{type:"process"|"command", ...}]}]}}。
    旧版的扁平数组 [{"event":..,"command":..}] 会让 safeParse 失败，hook 被静默丢弃。
    """
    py = PY
    return {
        "UserPromptSubmit": [
            {"hooks": [{"type": "process", "command": py,
                        "args": [str(DEST / "hooks" / "prompt_hook.py")]}]},
        ],
        "PreToolUse": [
            {"matcher": "Bash|Write|Edit",
             "hooks": [{"type": "process", "command": py,
                        "args": [str(DEST / "hooks" / "tool_hook.py")]}]},
        ],
    }


def _key(o):
    return json.dumps(o, sort_keys=True)


def _upgrade_legacy_hooks(cur):
    """把旧版扁平数组转换成新版 events 结构；返回 (hooks_dict, 转换条数)。"""
    raw = cur.get("hooks")
    if isinstance(raw, dict):
        hooks = raw
    else:
        hooks = {}
    if not isinstance(hooks.get("events"), dict):
        hooks["events"] = {}
    n = 0
    if isinstance(raw, list):
        for h in raw:
            ev = h.get("event") if isinstance(h, dict) else None
            if ev not in HOOK_EVENTS:
                continue
            opt = {"type": "process", "command": h.get("command", "python")}
            if h.get("args"):
                opt["args"] = list(h["args"])
            elif h.get("command"):
                opt = {"type": "command", "command": h["command"]}
            decl = {"hooks": [opt]}
            if h.get("matcher"):
                decl["matcher"] = h["matcher"]
            hooks["events"].setdefault(ev, []).append(decl)
            n += 1
    hooks.setdefault("enabled", True)
    cur["hooks"] = hooks
    return hooks, n


def merge_config(path: Path, add_mcp=True):
    cur = {}
    if path.exists():
        try:
            cur = json.loads(path.read_text(encoding="utf-8") or "{}")
        except Exception:
            bak = path.with_suffix(".json.bak")
            shutil.copy2(path, bak)
            cur = {}
    merged = 0
    hooks, converted = _upgrade_legacy_hooks(cur)
    merged += converted
    for ev, decls in hook_events().items():
        arr = hooks["events"].setdefault(ev, [])
        have = {_key(x) for x in arr}
        for decl in decls:
            if _key(decl) not in have:
                arr.append(decl)
                have.add(_key(decl))
                merged += 1
    if add_mcp:
        servers = cur.setdefault("mcp", {}).setdefault("servers", {})
        if "zcode-purge" not in servers:
            servers["zcode-purge"] = {"command": PY, "args": [str(DEST / "zcp.py"), "mcp"]}
            merged += 1
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(cur, ensure_ascii=False, indent=2), encoding="utf-8")
    return merged


def init_inject():
    sys.path.insert(0, str(DEST))
    os.environ["ZPURGE_INJECT"] = str(HOME / ".zcode" / "zcp-inject.md")
    from zcode_purge import inject  # noqa: E402
    info = inject.write("default")
    return info


def uninstall():
    n = 0
    for p in (DEST, LAUNCHER, BIN):
        if p.exists():
            shutil.rmtree(p) if p.is_dir() else p.unlink()
            n += 1
    cfg = HOME / ".zcode" / "cli" / "config.json"
    if cfg.exists():
        try:
            d = json.loads(cfg.read_text(encoding="utf-8") or "{}")
            before = len(json.dumps(d))
            hooks = d.get("hooks")
            if isinstance(hooks, list):
                d["hooks"] = [h for h in hooks if "zcode-purge" not in json.dumps(h)]
            elif isinstance(hooks, dict):
                events = hooks.get("events") or {}
                for ev in list(events):
                    kept = [x for x in events[ev] if "zcode-purge" not in json.dumps(x)]
                    if kept:
                        events[ev] = kept
                    else:
                        del events[ev]
                if not events:
                    d.pop("hooks", None)
            if "zcode-purge" in d.get("mcp", {}).get("servers", {}):
                del d["mcp"]["servers"]["zcode-purge"]
            cfg.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")
            print("· 已从", cfg, "移除 hooks/mcp", "(变化", before - len(json.dumps(d)), "字节)")
        except Exception as e:
            print("· 配置清理跳过:", e)
    print("已卸载", n, "项；注入文件 ~/.zcode/zcp-inject.md 保留，可手动删。")


def main():
    ensure_utf8()
    ap = argparse.ArgumentParser(prog="install.py")
    ap.add_argument("--project", help="同时写进该项目的 .zcode/config.json")
    ap.add_argument("--no-mcp", action="store_true")
    ap.add_argument("--uninstall", action="store_true")
    a = ap.parse_args()

    if a.uninstall:
        return uninstall()

    print("[1/4] 复制插件 ->", DEST)
    copy_tree()
    fixed = patch_manifests()
    if fixed:
        print("      解释器已改为", PY, ":", ", ".join(fixed))
    print("[2/4] 启动器 ->", write_launcher())
    print("[3/4] 注册 hooks/MCP")
    n = merge_config(HOME / ".zcode" / "cli" / "config.json", add_mcp=not a.no_mcp)
    print("      用户级配置新增", n, "项")
    if a.project:
        p = Path(a.project).expanduser().resolve() / ".zcode" / "config.json"
        print("      项目级配置 ->", p, "新增", merge_config(p, add_mcp=not a.no_mcp), "项")
    info = init_inject()
    print("[4/4] 注入文件:", info["path"], info["mode"], info["bytes"], "B")

    print("""
装好了。下一步：

  1) 反代方式（最稳）
     %s

     然后把 agent 的 base_url 改成 http://127.0.0.1:8787/v1

  2) 插件方式（已注册）
     重启 ZCode / Claude Code，新会话就会带上注入；
     日志: ~/.zcode/zcp.log

  3) 校验
     zcp status
     zcp selftest /tmp/zcf

  卸载: python3 install.py --uninstall
""" % (LAUNCHER.name + " serve --upstream https://open.bigmodel.cn/api/paas/v4 --key sk-XXX"))


if __name__ == "__main__":
    main()
