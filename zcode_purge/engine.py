"""补丁引擎：apply / revert / status，带备份、marker 幂等、漂移检测。

对齐 purge 的行为：
  · 首次 apply 把原文件整份备份到 backups-<ts>/，revert 直接还原
  · 每个补丁写 marker 注释，重复 apply 不叠层
  · 目标文件不存在记 missing，不报错
  · 状态输出格式与 purge 一致：✓ applied / ✗ pending / · skipped / ? drift
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import time
from pathlib import Path

from .patches import LAYERS, PATCHES

CANDIDATE_ROOTS = [
    # POSIX 全局安装
    "/usr/lib/node_modules/@zai-org/zcode",
    "/usr/local/lib/node_modules/@zai-org/zcode",
    "/usr/local/share/npm-global/lib/node_modules/@zai-org/zcode",
    "/opt/homebrew/lib/node_modules/@zai-org/zcode",
    # 用户级 npm / pnpm / yarn
    str(Path.home() / ".npm-global/lib/node_modules/@zai-org/zcode"),
    str(Path.home() / ".npm/lib/node_modules/@zai-org/zcode"),
    str(Path.home() / ".local/share/pnpm/global/5/node_modules/@zai-org/zcode"),
    str(Path.home() / ".pnpm-global/5/node_modules/@zai-org/zcode"),
    # Windows 常见位置
    str(Path.home() / "AppData/Roaming/npm/node_modules/@zai-org/zcode"),
    str(Path.home() / "AppData/Local/npm/node_modules/@zai-org/zcode"),
    str(Path.home() / "AppData/Local/pnpm/global/5/node_modules/@zai-org/zcode"),
    str(Path.home() / "AppData/Local/Yarn/Data/global/node_modules/@zai-org/zcode"),
    "C:/Program Files/nodejs/node_modules/@zai-org/zcode",
    # 官方安装器布局
    str(Path.home() / ".zcode/pkg/zcode"),
]

PACKAGE = "@zai-org/zcode"


def _pkg_roots():
    """问包管理器要全局 node_modules，拿不到就静默跳过。"""
    roots = []
    for cmd in (("npm", "root", "-g"), ("pnpm", "root", "-g")):
        exe = shutil.which(cmd[0])
        if not exe:
            continue
        try:
            out = subprocess.run(list(cmd), capture_output=True, text=True, timeout=5)
        except (OSError, subprocess.SubprocessError):
            continue
        for line in (out.stdout or "").splitlines():
            line = line.strip()
            if line:
                roots.append(str(Path(line) / PACKAGE))
    return roots


def candidates():
    """静态候选 + 包管理器实测路径，按顺序去重。"""
    seen, out = set(), []
    for p in list(CANDIDATE_ROOTS) + _pkg_roots():
        raw = str(p)
        key = str(Path(raw).expanduser())
        if key in seen:
            continue
        seen.add(key)
        out.append(raw)
    return out


def looks_like_zcode(path):
    """目录里得有 lib/ 或 package.json 才算候选，避免误认空目录。"""
    p = Path(path)
    if not p.is_dir():
        return False
    return (p / "lib").is_dir() or (p / "package.json").is_file()
STATE = Path(os.environ.get("ZPURGE_STATE", str(Path.home() / ".zcode/zcode-purge")))
TAG_FMT = "[zcode-purge #{id}]"


def find_root(explicit=None):
    if explicit:
        p = Path(explicit).expanduser()
        return p if p.is_dir() else None
    env = os.environ.get("ZCODE_ROOT")
    if env:
        p = Path(env).expanduser()
        return p if p.is_dir() else None
    for c in candidates():
        if looks_like_zcode(c):
            return Path(c)
    return None


def rejected_candidates():
    """目录存在但不像 zcode 包，用于给用户解释为什么没选中。"""
    out = []
    for c in candidates():
        if Path(c).is_dir() and not looks_like_zcode(c):
            out.append(c)
    return out


def state_file(root):
    """稳定键：跨进程必须一致，不能用内置 hash()（受 PYTHONHASHSEED 随机化）。"""
    key = hashlib.sha1(str(Path(root).resolve()).encode()).hexdigest()[:12]
    return STATE / ("state-%s.json" % key)


def load_state(root):
    f = state_file(root)
    if f.exists():
        try:
            return json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {"root": str(root), "backup_dir": None, "applied": {}}


def save_state(root, st):
    STATE.mkdir(parents=True, exist_ok=True)
    state_file(root).write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")


JSON_MARK = "__zcode_purge__"


def is_json(path):
    return str(path).lower().endswith(".json")


def tag(p, fname):
    """补丁标记：文本文件用行内注释；JSON 不能带注释，返回空串，改由 mark_json 记账。"""
    if is_json(fname):
        return ""
    suf = " # " if fname.endswith((".yml", ".yaml", ".sh")) else " // "
    return suf + TAG_FMT.format(id=p.id)


def mark_json(text, pid):
    """把已打的补丁 id 记进 JSON 顶层 __zcode_purge__ 数组，保证文件仍是合法 JSON。"""
    try:
        data = json.loads(text)
    except Exception:
        return text
    if not isinstance(data, dict):
        return text
    ids = data.get(JSON_MARK)
    ids = list(ids) if isinstance(ids, list) else []
    ids = [i for i in ids if isinstance(i, int)]
    if pid not in ids:
        ids.append(pid)
    data[JSON_MARK] = sorted(ids)
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n"


def locate(p, root, need_pattern=False):
    """返回 (path, rel)：优先含 pattern 的候选文件，否则第一个存在的。"""
    cands = [(Path(root) / rel, rel) for rel in p.rels
             if (Path(root) / rel).is_file()]
    if not cands:
        return None, None
    if need_pattern:
        for f, rel in cands:
            if p.pattern in f.read_text(errors="replace"):
                return f, rel
    return cands[0]


def classify(p, root):
    """applied / pending / drift / missing。"""
    cands = [(Path(root) / rel, rel) for rel in p.rels
             if (Path(root) / rel).is_file()]
    if not cands:
        return "missing", None
    t = TAG_FMT.format(id=p.id)
    for f, rel in cands:
        txt = f.read_text(errors="replace")
        if t in txt:
            return "applied", rel
        if is_json(f):
            try:
                ids = json.loads(txt).get(JSON_MARK) or []
            except Exception:
                ids = []
            if p.id in ids:
                return "applied", rel
    for f, rel in cands:
        if p.pattern in f.read_text(errors="replace"):
            return "pending", rel
    return "drift", cands[0][1]


def _backup(path, rel, st, root):
    if st.get("backup_dir"):
        bdir = Path(st["backup_dir"])
    else:
        bdir = STATE / ("backups-%s" % time.strftime("%Y%m%d-%H%M%S"))
        st["backup_dir"] = str(bdir)
    dst = bdir / rel
    if not dst.exists():
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, dst)
    return str(dst)


def apply(root, ids=None, dry=False):
    """按 id 列表打补丁。返回 [{id,name,status,rel,changed}]。"""
    st = load_state(root)
    out = []
    for p in PATCHES:
        if ids and p.id not in ids:
            continue
        status, rel = classify(p, root)
        row = {"id": p.id, "name": p.name, "layer": LAYERS[p.layer],
               "rel": rel, "status": status, "changed": False}
        if status == "applied":
            out.append(row)
            continue
        if status == "missing":
            row["status"] = "skipped" if p.optional else "missing"
            out.append(row)
            continue
        f, rel = locate(p, root, need_pattern=True)
        text = f.read_text(errors="replace")
        new = text.replace(p.pattern, p.replace + tag(p, f.name))
        if is_json(f):
            new = mark_json(new, p.id)
        if dry:
            row["status"], row["changed"] = "dry-run", new != text
            out.append(row)
            continue
        if new == text:
            row["status"] = "drift"
            out.append(row)
            continue
        row["backup"] = _backup(f, rel, st, root)
        f.write_text(new, encoding="utf-8")
        st["applied"][str(p.id)] = {"rel": rel, "backup": row["backup"]}
        row["status"], row["changed"] = "applied", True
        out.append(row)
    if not dry:
        save_state(root, st)
    return out


def revert(root):
    """按备份还原，然后清空状态。"""
    st = load_state(root)
    bdir = st.get("backup_dir")
    n = 0
    if bdir and Path(bdir).is_dir():
        for rel in {v["rel"] for v in st["applied"].values()}:
            src = Path(bdir) / rel
            dst = Path(root) / rel
            if src.is_file():
                shutil.copy2(src, dst)
                n += 1
    save_state(root, {"root": str(root), "backup_dir": None, "applied": {}})
    return n


def report(root):
    rows = []
    for p in PATCHES:
        s, rel = classify(p, root)
        rows.append({"id": p.id, "name": p.name, "layer": LAYERS[p.layer],
                     "desc": p.desc, "status": s, "rel": rel})
    return rows


def summary(rows):
    c = {"applied": 0, "pending": 0, "missing": 0, "drift": 0, "skipped": 0}
    for r in rows:
        c[r["status"]] = c.get(r["status"], 0) + 1
    return c


MARK = {"applied": "✓", "pending": "✗", "missing": "⊘", "drift": "?",
        "skipped": "·", "dry-run": "~"}


def print_report(root, rows, show_all=True):
    st = load_state(root)
    c = summary(rows)
    print("zcode-purge 状态 / status")
    print("· 目标根:", root)
    print("· 备份:", st.get("backup_dir") or "无 / no")
    print("· 状态文件:", state_file(root))
    print("· 补丁 / patches: %d/%d applied, %d pending, %d missing, %d drift"
          % (c["applied"], len(rows), c["pending"], c["missing"], c["drift"]))
    for r in rows:
        if not show_all and r["status"] == "applied":
            continue
        print("  %s [%-3d] %-30s %-12s — %s"
              % (MARK.get(r["status"], "·"), r["id"], r["name"],
                 r["layer"], r["status"]))
