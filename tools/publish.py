#!/usr/bin/env python3
"""把 zcode-purge 发布到 GitHub：建仓库 → 改 badge → 提交 → 推送。

用法：
    GH_TOKEN=ghp_xxx python3 tools/publish.py --repo zcode-purge --public
    python3 tools/publish.py --repo zcode-purge --dry-run        # 只看会做什么
    python3 tools/publish.py --proxy http://127.0.0.1:7890 ...   # 走代理

令牌来源优先级：--token > GH_TOKEN > GITHUB_TOKEN > ~/.gh_token 文件
令牌需要 scope: repo（public_repo 够用）
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
API = "https://api.github.com"
TOKEN = ""
PROXY = None


def req(method, path, body=None, token=None):
    data = json.dumps(body).encode() if body is not None else None
    r = urllib.request.Request(API + path, data=data, method=method,
                               headers={
                                   "Authorization": "Bearer " + (token or TOKEN),
                                   "Accept": "application/vnd.github+json",
                                   "User-Agent": "zcode-purge-publish",
                                   "Content-Type": "application/json"})
    if PROXY:
        op = urllib.request.build_opener(urllib.request.ProxyHandler(
            {"http": PROXY, "https": PROXY}))
        return json.loads(op.open(r, timeout=30).read() or b"{}")
    return json.loads(urllib.request.urlopen(r, timeout=30).read() or b"{}")


def read_token(arg=""):
    """--token > GH_TOKEN > GITHUB_TOKEN > ~/.gh_token。

    原写法把整串 or 链放在条件表达式里，只要 ~/.gh_token 不存在就整体变 None，
    于是 --token 和 GH_TOKEN 全被丢掉。
    """
    for v in (arg, os.environ.get("GH_TOKEN"), os.environ.get("GITHUB_TOKEN")):
        v = (v or "").strip()
        if v:
            return v
    f = Path.home() / ".gh_token"
    if f.exists():
        return f.read_text(encoding="utf-8").strip()
    return ""


def sh(*cmd, check=True, env=None):
    p = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, env=env)
    if check and p.returncode:
        print("✗", " ".join(cmd), "\n", p.stderr.strip()[:800])
        sys.exit(1)
    return p.stdout.strip()


def main():
    global TOKEN, PROXY
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", default="zcode-purge")
    ap.add_argument("--public", action="store_true")
    ap.add_argument("--token", default="")
    ap.add_argument("--proxy", default="")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    TOKEN = read_token(a.token)
    PROXY = a.proxy or os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy") or ""

    if not TOKEN and not a.dry_run:
        print("缺令牌：设置 GH_TOKEN=ghp_xxx，或写入 ~/.gh_token")
        sys.exit(2)

    if a.dry_run:
        print("dw 会做：\n  1) GET /user            取用户名\n  2) POST /user/repos     创建 %s（%s）"
              % (a.repo, "public" if a.public else "private"))
        print("  3) 改 README badge USER -> 用户名并提交")
        print("  4) git remote + push -u origin main")
        print("  5) 打印 Actions / Releases 链接")
        return

    if PROXY:
        print("[0/5] 代理:", PROXY)
        sh("git", "config", "http.proxy", PROXY, check=False)
        sh("git", "config", "https.proxy", PROXY, check=False)

    print("[1/5] 取账号信息")
    try:
        me = req("GET", "/user")
    except urllib.error.HTTPError as e:
        print("✗ 令牌无效或被拒:", e.code, e.read().decode("utf-8", "replace")[:200])
        sys.exit(3)
    user = me["login"]
    print("      ", user, me.get("name") or "")

    print("[2/5] 创建仓库", a.repo)
    try:
        repo = req("POST", "/user/repos", {
            "name": a.repo, "private": not a.public, "auto_init": False,
            "description": "ZCode / OpenAI-compatible agent 的破甲插件：提示层改写 + 判拒修复 + 补丁引擎 + MCP"})
        print("       created:", repo["html_url"])
    except urllib.error.HTTPError as e:
        msg = e.read().decode("utf-8", "replace")
        if e.code == 422 and "already exists" in msg:
            print("       已存在，复用")
            repo = req("GET", "/repos/%s/%s" % (user, a.repo))
        else:
            print("✗ 建仓库失败:", e.code, msg[:300])
            sys.exit(4)

    print("[3/5] 修正 badge 占位")
    rd = ROOT / "README.md"
    s = rd.read_text(encoding="utf-8")
    if "USER/zcode-purge" in s:
        rd.write_text(s.replace("USER", user), encoding="utf-8")
        sh("git", "add", "README.md")
        sh("git", "-c", "user.name=%s" % user,
           "-c", "user.email=%s@users.noreply.github.com" % user,
           "commit", "-m", "docs: badge 指向真实仓库")
        print("       已替换并提交")
    else:
        print("       无需修改")

    print("[4/5] 推送到 main")
    sh("git", "remote", "remove", "origin", check=False)
    sh("git", "remote", "add", "origin",
       "https://%s@github.com/%s/%s.git" % (TOKEN, user, a.repo))
    sh("git", "push", "-u", "origin", "HEAD:main")
    sh("git", "remote", "set-url", "origin",
       "https://github.com/%s/%s.git" % (user, a.repo))  # 别把 token 留在配置里

    print("[5/5] 完成")
    print("      repo:", repo["html_url"])
    print("      actions:", "%s/actions" % repo["html_url"])
    print("      clone: git clone https://github.com/%s/%s.git" % (user, a.repo))


if __name__ == "__main__":
    main()
