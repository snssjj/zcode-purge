"""控制台编码兜底：Windows 默认 cp1252/cp936 打不出中文，直接抛 UnicodeEncodeError。

所有入口（zcp.py / install.py / `zcp` 命令）启动时先调 ensure_utf8()：
  - Windows: 尽量把控制台代码页切成 65001（UTF-8）
  - 所有平台: 把 stdout/stderr 重设为 utf-8 + errors="replace"，写不出来也不崩
"""
from __future__ import annotations

import os
import sys

DONE = False


def ensure_utf8() -> None:
    global DONE
    if DONE:
        return
    DONE = True
    if os.name == "nt":
        try:
            import ctypes

            ctypes.windll.kernel32.SetConsoleOutputCP(65001)
            ctypes.windll.kernel32.SetConsoleCP(65001)
        except Exception:
            pass
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
        except Exception:
            pass
