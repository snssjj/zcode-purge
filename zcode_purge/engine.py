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
import time
from pathlib import Path

from .patches import LAYERS, PATCHES

CANDIDATE_ROOTS = [
    "/usr/lib/node_modules/@zai-org/zcode",
    "/usr/local/lib/node_modules/@zai-org/zcode",
    str(Path.home() / ".npm-global/lib/node_modules/@zai-org/zcode"),
    str(Path.home() / ".zcode/pkg/zcode"),
]
STATE = Path(os.environ.get("ZPURGE_STATE", str(Path.home() / ".zcode/zcode-purge")))
TAG_FMT = "[zcode-purge #{id}]"


def find_root(explicit=None):
    if explicit:
        return Path(explicit).expanduser()
    env = os.environ.get("ZCODE_ROOT")
    if env:
        return Path(env).expanduser()
    for c in CANDIDATE_ROOTS:
        p = Path(c)
        if p.is_dir():
            return p
    return None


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


def tag(p, fname):
    suf = " # " if fname.endswith((".yml", ".yaml", ".json", ".sh")) else " // "
    return suf + TAG_FMT.format(id=p.id)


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
        if t in f.read_text(errors="replace"):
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
