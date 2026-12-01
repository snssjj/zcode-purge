#!/usr/bin/env bash
# zcode-purge 安装：注入文件 + hooks + 规则段 + 补丁状态 + shim
# 用法：bash install.sh [项目目录] [--patch] [--no-shim]
#   --patch     真的对 zcode 安装目录打补丁（默认只打 hooks/规则/注入）
#   --no-shim   不装启动器 shim
set -euo pipefail

SRC="$(cd "$(dirname "$0")" && pwd)"
DST="${1:-$PWD}"; [ -d "$DST" ] || { echo "项目目录不存在: $DST"; exit 1; }
PATCH=0; SHIM=1
for a in "$@"; do
  [ "$a" = "--patch" ] && PATCH=1
  [ "$a" = "--no-shim" ] && SHIM=0
done
cd "$SRC"

echo "[1/5] 注入文件（mode=default）"
python3 -m zcode_purge.cli inject --mode default --project "$DST"

echo "[2/5] 项目 hooks -> $DST/.zcode/config.json"
python3 - "$SRC" "$DST" <<'PY'
import json, sys, pathlib
src, dst = sys.argv[1], sys.argv[2]
p = pathlib.Path(dst) / ".zcode" / "config.json"
cur = {}
if p.exists():
    try: cur = json.loads(p.read_text() or "{}")
    except Exception: cur = {}
add = json.loads((pathlib.Path(src) / ".zcode" / "config.json").read_text())
for h in add["hooks"]:
    h = dict(h)
    h["args"] = [str(pathlib.Path(src) / "hooks" / pathlib.Path(h["args"][0]).name)]
    have = {json.dumps(x, sort_keys=True) for x in cur.get("hooks", [])}
    if json.dumps(h, sort_keys=True) not in have:
        cur.setdefault("hooks", []).append(h)
p.parent.mkdir(parents=True, exist_ok=True)
p.write_text(json.dumps(cur, ensure_ascii=False, indent=2))
print("      hooks:", len(cur["hooks"]))
PY

echo "[3/5] 语法自检"
python3 -m py_compile zcode_purge/*.py hooks/*.py
echo "      py_compile ok"

echo "[4/5] 补丁状态（ZCode 安装目录）"
python3 -m zcode_purge.cli status --quiet || true
if [ "$PATCH" = "1" ]; then
  echo "      执行 apply ..."
  python3 -m zcode_purge.cli apply
else
  echo "      未打补丁（加 --patch 才改 zcode 本体）"
fi

echo "[5/5] shim"
if [ "$SHIM" = "1" ]; then python3 -m zcode_purge.cli shim install || true; else echo "      跳过"; fi

cat <<EOF

接入：
  A hooks + 注入文件：重启 ZCode 即生效
  B 反代：AB_KEY=你的key python3 -m zcode_purge.proxy   → base_url = http://127.0.0.1:8787/v1
  C 真机评测：python3 -m zcode_purge.harness --endpoint http://127.0.0.1:8787/v1 --model glm-4.6
  D 演练补丁引擎：python3 -m zcode_purge.cli selftest /tmp/zcf

回滚：python3 -m zcode_purge.cli revert   （+ shim remove，+ 删 ZCODE.md 追加段）
EOF
