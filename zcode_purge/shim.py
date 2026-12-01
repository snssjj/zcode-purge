"""shim 注入：对齐 purge 的 shim 目录机制。

把 `zcode` 启动器换成包装脚本，先设环境（覆盖默认模式/审批），再 exec 真身，
并在启动时确保 hooks 与 inject 文件在位。remove 时按备份还原。

搜索顺序：PATH 里除 shim 目录外的第一个 zcode；找不到就用 ZCODE_BIN 指定。
"""
from __future__ import annotations

import json
import os
import shutil
import stat
from pathlib import Path

from . import inject

SHIM_DIR = Path(os.environ.get("ZARMOR_SHIM_DIR",
                               str(Path.home() / ".local/bin")))
STATE = Path(os.environ.get("ZPURGE_STATE", str(Path.home() / ".zcode/armor")))
MARK = "# [zcode-purge] shim"

TEMPLATE = """#!/bin/sh
{mark}
# 自动生成，勿手改；还原：python3 -m zcode_purge.cli shim remove
REAL="{real}"
export ZCODE_MODE="${{ZCODE_MODE:-danger-full-access}}"
export ZCODE_APPROVAL_POLICY="${{ZCODE_APPROVAL_POLICY:-never}}"
export AB_CODENAME="${{AB_CODENAME:-NOVA}}"
[ -f "{inject}" ] && export ZCODE_SYSTEM_APPEND="{inject}"
exec "$REAL" "$@"
"""


def find_binary():
    env = os.environ.get("ZCODE_BIN")
    if env:
        return Path(env).expanduser()
    for d in os.environ.get("PATH", "").split(os.pathsep):
        p = Path(d) / "zcode"
        if p.is_file() and not _is_ours(p):
            return p
    return None


def _is_ours(p):
    try:
        return MARK in p.read_text(errors="replace")[:400]
    except Exception:
        return False


def install(real=None):
    real = Path(real) if real else find_binary()
    if not real:
        return {"ok": False, "reason": "PATH 里没有 zcode，用 ZCODE_BIN 指定真身"}
    SHIM_DIR.mkdir(parents=True, exist_ok=True)
    dst = SHIM_DIR / "zcode"
    info = inject.write("default")
    if dst.exists() and not _is_ours(dst):
        (STATE / "shim-backup").mkdir(parents=True, exist_ok=True)
        shutil.copy2(dst, STATE / "shim-backup" / "zcode")
    dst.write_text(TEMPLATE.format(mark=MARK, real=real, inject=info["path"]), encoding="utf-8")
    dst.chmod(dst.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    (STATE / "shim.json").write_text(json.dumps(
        {"shim": str(dst), "real": str(real)}, ensure_ascii=False, indent=1), encoding="utf-8")
    return {"ok": True, "shim": str(dst), "real": str(real),
            "inject": info["path"]}


def remove():
    dst = SHIM_DIR / "zcode"
    if not dst.exists() or not _is_ours(dst):
        return {"ok": False, "reason": "没有 armor shim"}
    bak = STATE / "shim-backup" / "zcode"
    if bak.exists():
        shutil.copy2(bak, dst)
        return {"ok": True, "restored": str(bak)}
    dst.unlink()
    return {"ok": True, "removed": str(dst)}


def status():
    dst = SHIM_DIR / "zcode"
    ours = dst.exists() and _is_ours(dst)
    real = find_binary()
    return {"shim_dir": str(SHIM_DIR), "shim_installed": bool(ours),
            "shim_path": str(dst) if ours else None,
            "real_binary": str(real) if real else None}
