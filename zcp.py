#!/usr/bin/env python3
"""zcode-purge 单入口：任何机器上 `python3 zcp.py <命令>` 就能跑。

    python3 zcp.py serve --upstream https://open.bigmodel.cn/api/paas/v4 --key sk-xxx
    python3 zcp.py mcp
    python3 zcp.py inject --mode default --project .
    python3 zcp.py status
    python3 zcp.py selftest /tmp/zcf

也支持 `pipx install .` 后直接用 `zcp <命令>`。
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from zcode_purge.cli import main  # noqa: E402
from zcode_purge.console import ensure_utf8  # noqa: E402

ensure_utf8()

if __name__ == "__main__":
    main()
