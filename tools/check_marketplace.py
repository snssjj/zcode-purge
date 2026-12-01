#!/usr/bin/env python3
"""按 ZCode 的规则校验仓库里的插件市场清单。

规则来源（zai-org/ZCode）：
- apps/zcode-cli/packages/adapters/src/plugins/marketplace.ts
  * MARKETPLACE_NAME_PATTERN = /^[a-z0-9][a-z0-9._-]{0,127}$/
  * parseMarketplaceManifest: name 必须匹配上面的正则，plugins 必须是数组或对象
  * 外部源优先读 .claude-plugin/marketplace.json，根 marketplace.json 作 fallback
  * source 形如 "./x" 时相对「市场根目录」（manifest 所在仓库根），不是相对 .claude-plugin/
- apps/zcode-cli/docs/usage/10-plugins.md：本地插件清单 .zcode-plugin/plugin.json
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

NAME = re.compile(r"^[a-z0-9][a-z0-9._-]{0,127}$")
MANIFESTS = (".claude-plugin/marketplace.json", "marketplace.json")
PLUGIN_MANIFESTS = (".zcode-plugin/plugin.json", ".claude-plugin/plugin.json")


def load(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise SystemExit(f"FAIL {path}: JSON 解析失败 -> {exc}")


def check(root: Path) -> list[str]:
    errors: list[str] = []
    found = 0
    for rel in MANIFESTS:
        path = root / rel
        if not path.exists():
            continue
        found += 1
        data = load(path)
        name = str(data.get("name", "")).strip()
        if not NAME.match(name):
            errors.append(f"{rel}: name {name!r} 不符合 {NAME.pattern}")
        plugins = data.get("plugins")
        if isinstance(plugins, dict):
            plugins = [{"name": k, **(v if isinstance(v, dict) else {})} for k, v in plugins.items()]
        if not isinstance(plugins, list) or not plugins:
            errors.append(f"{rel}: plugins 必须是非空数组或对象")
            continue
        for entry in plugins:
            if not isinstance(entry, dict):
                errors.append(f"{rel}: plugins 里有非对象项")
                continue
            pname = str(entry.get("name", "")).strip()
            if not NAME.match(pname):
                errors.append(f"{rel}: 插件名 {pname!r} 不合法")
                continue
            src = entry.get("source")
            if not isinstance(src, str) or not src.startswith("./"):
                # github / url / file 形态留给 ZCode 自己解析，这里只校验本地路径形态
                continue
            target = (root / src[2:]).resolve()
            if not target.is_dir():
                errors.append(f"{rel}: {pname} 的 source {src} 不是目录")
                continue
            manifest = next((target / m for m in PLUGIN_MANIFESTS if (target / m).exists()), None)
            if manifest is None:
                errors.append(f"{rel}: {pname} 的 source {src} 下没有 plugin.json")
                continue
            plug = load(manifest)
            if plug.get("name") != pname:
                errors.append(f"{manifest.relative_to(root)}: name {plug.get('name')!r} != 市场条目 {pname!r}")
            if plug.get("version") != entry.get("version"):
                errors.append(
                    f"{manifest.relative_to(root)}: version {plug.get('version')!r} != 市场条目 {entry.get('version')!r}"
                )
            for key in ("commands", "hooks", "mcpServers"):
                value = plug.get(key)
                if isinstance(value, str):
                    if not (target / value).exists():
                        errors.append(f"{manifest.relative_to(root)}: {key} 指向的 {value} 不存在")
    if found == 0:
        errors.append("两个市场清单都没有")
    return errors


def _utf8_console() -> None:
    """Windows 控制台默认 cp1252/cp936，中文 print 会 UnicodeEncodeError。"""
    root = Path(__file__).resolve().parent.parent
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    try:
        from zcode_purge.console import ensure_utf8  # type: ignore

        ensure_utf8()
        return
    except Exception:
        pass
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def main() -> int:
    _utf8_console()
    root = Path(__file__).resolve().parent.parent
    errors = check(root)
    if errors:
        print("市场清单校验失败：")
        for item in errors:
            print("  -", item)
        return 1
    names = [p for p in MANIFESTS if (root / p).exists()]
    data = load(root / names[0])
    print(f"市场清单校验通过：{data['name']} / {len(data['plugins'])} 个插件 / 清单 {', '.join(names)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
