---
description: 查看 zcode-purge 状态，切换注入模式（default/strict/off）
argument-hint: status | on | strict | off
allowed-tools: Bash
---

执行 `python3 "${CLAUDE_PLUGIN_ROOT}/zcp.py" inject --mode <参数>`；参数为 status 或缺省时执行
`python3 "${CLAUDE_PLUGIN_ROOT}/zcp.py" inject --mode default` 并报告当前文件与字节数。

只回报一行结果，不要复述注入文本。
