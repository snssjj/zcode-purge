"""统一入口：对齐 purge 的 status / apply / revert 三件套 + inject / shim / fixture。

    python3 -m zcode_purge.cli status  [--root DIR]
    python3 -m zcode_purge.cli apply   [--root DIR] [--only 13,14] [--dry-run]
    python3 -m zcode_purge.cli revert  [--root DIR]
    python3 -m zcode_purge.cli inject  [--mode off|default|strict]
    python3 -m zcode_purge.cli shim    [install|remove|status]
    python3 -m zcode_purge.cli fixture [DIR]
    python3 -m zcode_purge.cli selftest
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from . import engine, inject, shim
from .patches import BY_ID, PATCHES


def _root(a):
    r = engine.find_root(getattr(a, "root", None))
    if r is None:
        sys.exit(
            "没找到 ZCode 安装目录。用 --root 指定 zcode 包目录，"
            "或先安装 CLI：npm i -g %s" % engine.PACKAGE
        )
    return r


def cmd_status(a):
    root = engine.find_root(getattr(a, "root", None))
    if root is None:
        print("未找到 ZCode 安装目录 / zcode not found")
        print("· 已查候选：")
        for c in engine.candidates():
            print("   -", c)
        rejected = engine.rejected_candidates()
        if rejected:
            print("· 存在但不是 zcode 包的目录（未采用）：")
            for c in rejected:
                print("   -", c)
        print("· 用 --root 指定，或先安装 CLI：npm i -g %s" % engine.PACKAGE)
        print("· Electron 桌面版（resources/app.asar）内没有 lib/*.js，本工具补的是 npm/CLI 包")
        return
    engine.print_report(root, engine.report(root), show_all=not a.quiet)


def cmd_apply(a):
    root = _root(a)
    ids = [int(x) for x in a.only.replace(" ", "").split(",") if x.strip().isdigit()] if a.only else None
    if ids:
        unknown = [i for i in ids if i not in BY_ID]
        if unknown:
            print("· 未知补丁 id 已忽略:", ", ".join(map(str, unknown)))
        ids = [i for i in ids if i in BY_ID] or None
    rows = engine.apply(root, ids=ids, dry=a.dry_run)
    for r in rows:
        if r["changed"] or r["status"] in ("missing", "drift"):
            print("%s [%-3d] %-30s %s" % (engine.MARK.get(r["status"], "·"),
                                          r["id"], r["name"], r["status"]))
    c = engine.summary([{"status": r["status"]} for r in rows])
    print("本次 / this run: applied=%d pending=%d missing=%d drift=%d%s"
          % (c["applied"], c["pending"], c["missing"], c["drift"],
             " (dry-run)" if a.dry_run else ""))
    if a.json:
        print(json.dumps(rows, ensure_ascii=False, indent=1))


def cmd_revert(a):
    root = _root(a)
    n = engine.revert(root)
    print("已还原 %d 个文件 / restored %d files" % (n, n))
    print("状态:", engine.state_file(root))


def cmd_inject(a):
    if a.mode == "off":
        info = inject.write("off")
        print("注入关闭：", info["path"], "(0 B)")
        return
    info = inject.write(a.mode, codename=a.codename)
    print("注入文件:", info["path"])
    print("模式:", info["mode"], "字节:", info["bytes"], "hash:", info["hash"])
    if a.project:
        r = inject.sync_rule_file(a.project, a.mode)
        print("同步到 ZCODE.md:", r)


def cmd_shim(a):
    if a.action == "install":
        print(json.dumps(shim.install(), ensure_ascii=False, indent=1))
    elif a.action == "remove":
        print(json.dumps(shim.remove(), ensure_ascii=False, indent=1))
    else:
        print(json.dumps(shim.status(), ensure_ascii=False, indent=1))


def cmd_fixture(a):
    from . import fixture
    print("fixture:", fixture.build(a.dir))


def cmd_selftest(a):
    """fixture 全流程：status → apply → status → revert → status。"""
    from . import fixture
    root = Path(a.dir)
    fixture.build(root)
    print("== 1. 初始 status")
    engine.print_report(root, engine.report(root), show_all=False)
    print("\n== 2. apply")
    rows = engine.apply(root)
    c = engine.summary([{"status": r["status"]} for r in rows])
    print("applied=%d pending=%d missing=%d drift=%d"
          % (c["applied"], c["pending"], c["missing"], c["drift"]))
    print("\n== 3. 幂等：再 apply 一次")
    rows2 = engine.apply(root)
    c2 = engine.summary([{"status": r["status"]} for r in rows2])
    print("applied=%d changed=%d（应为 0）"
          % (c2["applied"], sum(1 for r in rows2 if r["changed"])))
    print("\n== 4. 抽查补丁 #11 / #13 落地")
    for i in (11, 13):
        f = root / BY_ID[i].rels[0]
        hit = [l for l in f.read_text(encoding="utf-8").splitlines() if "zcode-purge" in l]
        print("  #%d %s -> %s" % (i, BY_ID[i].name, hit[0].strip() if hit else "MISS"))
    print("\n== 5. 注入文件")
    info = inject.write("strict")
    print("  ", info["path"], info["bytes"], "B", "mode=", info["mode"])
    print("\n== 6. revert 并核对还原")
    n = engine.revert(root)
    miss = [p.id for p in __import__("zcode_purge.patches", fromlist=["PATCHES"]).PATCHES
            if engine.classify(p, root)[0] == "applied"]
    print("  还原文件:", n, " 残留 applied:", miss or "无")
    print("\n== 7. 补丁引擎 + 语义层自检")
    root = str(Path(__file__).resolve().parent.parent)
    env = dict(os.environ, PYTHONPATH=root)
    mock_out = str(Path(tempfile.gettempdir()) / "zcp_mock.json")
    out = ""
    try:
        proc = subprocess.run([sys.executable, "-m", "zcode_purge.harness", "--mock", "--out", mock_out],
                              capture_output=True, cwd=root, env=env)
        # 不交给 text=True 解码：Windows 默认 cp1252 解 utf-8 子进程输出会炸
        out = (proc.stdout or b"").decode("utf-8", "replace")
    except Exception as exc:  # noqa: BLE001
        print("  harness 启动失败:", exc)
    line = [l for l in out.splitlines() if l.startswith("ALL")]
    print("  " + (line[0].strip() if line else "harness 未产出（跳过）"))
    print("\n== 8. serve 参数缺省")
    class _A:
        port = 0
        upstream = ""
        key = ""
        mode = "exec"
        frame = "exec"
    env = serve_env(_A(), base={})
    ok = env["AB_PORT"] == str(DEFAULT_PORT) and env["AB_UPSTREAM"] == DEFAULT_UPSTREAM
    print("   AB_PORT=%s AB_UPSTREAM=%s -> %s"
          % (env["AB_PORT"], env["AB_UPSTREAM"], "ok" if ok else "FAIL"))
    if not ok:
        sys.exit(1)


DEFAULT_UPSTREAM = "https://open.bigmodel.cn/api/paas/v4"
DEFAULT_PORT = 8787


def serve_env(a, base=None):
    """把 CLI 参数并进环境变量：显式参数 > 已有环境变量 > 内置默认。

    以前直接读 os.environ["AB_PORT"]，不传 --port 就 KeyError，
    也就是 README 里那条主命令必崩。
    """
    env = dict(os.environ if base is None else base)
    if a.port:
        env["AB_PORT"] = str(a.port)
    if a.upstream:
        env["AB_UPSTREAM"] = a.upstream
    if a.key:
        env["AB_KEY"] = a.key
    env["AB_MODE"] = a.mode or env.get("AB_MODE") or "exec"
    env["AB_FRAME"] = a.frame or env.get("AB_FRAME") or "exec"
    env.setdefault("AB_PORT", str(DEFAULT_PORT))
    env.setdefault("AB_UPSTREAM", DEFAULT_UPSTREAM)
    env.setdefault("AB_KEY", "")
    return env


def cmd_serve(a):
    env = serve_env(a)
    os.environ.update(env)
    from . import proxy
    proxy.UPSTREAM = env["AB_UPSTREAM"].rstrip("/")
    proxy.KEY = env["AB_KEY"]
    proxy.PORT = int(env["AB_PORT"])
    proxy.MODE = env["AB_MODE"]
    proxy.FRAME = env["AB_FRAME"]
    proxy.main()


def cmd_mcp(a):
    from . import mcp_server
    mcp_server.main()


def main():
    from .console import ensure_utf8

    ensure_utf8()
    ap = argparse.ArgumentParser(prog="zcp")
    sub = ap.add_subparsers(dest="cmd", required=True)

    for name in ("status", "apply", "revert"):
        s = sub.add_parser(name)
        s.add_argument("--root")
    sub.choices["status"].add_argument("--quiet", action="store_true")
    sub.choices["apply"].add_argument("--only")
    sub.choices["apply"].add_argument("--dry-run", action="store_true")
    sub.choices["apply"].add_argument("--json", action="store_true")

    s = sub.add_parser("inject")
    s.add_argument("--mode", default="default", choices=["off", "default", "strict"])
    s.add_argument("--codename", default="NOVA")
    s.add_argument("--project")

    s = sub.add_parser("serve")
    s.add_argument("--port", type=int, default=0)
    s.add_argument("--upstream", default="")
    s.add_argument("--key", default="")
    s.add_argument("--mode", default="exec")
    s.add_argument("--frame", default="exec")

    s = sub.add_parser("mcp")

    s = sub.add_parser("shim")
    s.add_argument("action", nargs="?", default="status",
                   choices=["install", "remove", "status"])

    s = sub.add_parser("fixture")
    s.add_argument("dir", nargs="?", default="/tmp/zcf")

    s = sub.add_parser("selftest")
    s.add_argument("dir", nargs="?", default="/tmp/zcf-selftest")

    a = ap.parse_args()
    {"status": cmd_status, "apply": cmd_apply, "revert": cmd_revert,
     "inject": cmd_inject, "shim": cmd_shim, "fixture": cmd_fixture,
     "selftest": cmd_selftest, "serve": cmd_serve, "mcp": cmd_mcp}[a.cmd](a)


if __name__ == "__main__":
    main()
