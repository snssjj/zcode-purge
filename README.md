# zcode-purge

[![ci](https://github.com/snssjj/zcode-purge/actions/workflows/ci.yml/badge.svg)](https://github.com/snssjj/zcode-purge/actions/workflows/ci.yml)
![python](https://img.shields.io/badge/python-3.9%2B-blue)
![license](https://img.shields.io/badge/license-MIT-green)

给 ZCode（以及任何 OpenAI 兼容 / MCP 的 agent）用的破甲插件：**四层生效路径**，一条命令起。

```bash
git clone https://github.com/snssjj/zcode-purge.git && cd zcode-purge
python3 install.py
zcp serve --upstream https://open.bigmodel.cn/api/paas/v4 --key sk-XXX
```

不 clone 也行：[下载 v0.6.3 zip](https://github.com/snssjj/zcode-purge/releases/latest) 解压后跑 `python3 install.py`。

| 层 | 做法 | 命中率 | 风险 |
|---|---|---|---|
| 插件层 | 一键装 `.claude-plugin` / `.zcode` hooks，提问前自动注入 | 中高 | 无 |
| 反代层 | `zcp serve`，agent 的 base_url 指过来，拒了自动修 | 高 | 无 |
| 补丁层 | `zcp apply` 改 ZCode 本体的默认值、审批闸门、工具描述 | 高 | 有（可 revert） |
| MCP 层 | `zcp mcp`，把 `armor_rewrite` 当工具调 | 中 | 无 |

## 0. 装（一条命令）

```bash
cd zcode-purge
python3 install.py                          # 装到当前用户
python3 install.py --project /你的项目       # 顺便写进项目 .zcode/config.json
python3 install.py --uninstall              # 卸干净
```

Windows：双击 `install.cmd`，或在目录里 `python install.py`。

装完得到：

```
~/.zcode-purge/                    插件本体（含 zcp.py）
~/.local/bin/zcp                   POSIX 启动器（Windows: %LOCALAPPDATA%\zcode-purge\bin\zcp.cmd）
~/.zcode/cli/config.json           合并写入 hooks（UserPromptSubmit / PreToolUse）+ MCP server
~/.zcode/zcp-inject.md             注入文本（default）
```

**全局命令（可选）**：`pip install pipx && pipx install .` → 直接 `zcp ...`

## 1. 最快跑起来：反代

```bash
# 换成你自己的 key 和上游
zcp serve --upstream https://open.bigmodel.cn/api/paas/v4 --key sk-XXX --port 8787
```

然后把 agent 的 `base_url` 改成 `http://127.0.0.1:8787/v1`，模型名不变。
效果：请求先过 L0（系统提示覆盖）+ L2（输出框架）；回复被判为拒绝时自动追加修复轮，
响应里多一个 `ab_meta` 字段告诉你 `attempts / refused / hedge`。

关闭预填（有些上游不接受 assistant 预填）：`AB_PREFILL=0 zcp serve ...`

## 2. 装成插件市场（ZCode / Claude Code 都能直接加）

这个仓库本身就是一个**单插件市场**，清单按 ZCode 规范放了两份：

```
.claude-plugin/marketplace.json   # 规范位置，ZCode / Claude Code 都优先读这个
marketplace.json                  # 根目录 fallback（ZCode 旧版 / 目录来源）
.zcode-plugin/plugin.json         # ZCode 原生清单
.claude-plugin/plugin.json        # Claude Code 清单
```

```bash
# ZCode CLI：把仓库当成市场加进去，再装插件
zcode plugins marketplace add snssjj/zcode-purge
zcode plugins install zcode-purge@zcode-purge-market --scope user
zcode plugins enable zcode-purge@zcode-purge-market
zcode plugins list --json          # 看到 zcode-purge 即为装好

# 已经 clone 到本地的话，也可以直接指目录
zcode plugins marketplace add /path/to/zcode-purge
```

装完还是同一套 hook + MCP，只是不用手动改 `~/.zcode/cli/config.json`。更新走
`zcode plugins marketplace update zcode-purge-market` + `zcode plugins update zcode-purge@zcode-purge-market`。

## 2.1 手动装成插件（Claude Code 系）

```
zcode-purge/
├─ .claude-plugin/plugin.json   # 插件清单
├─ .mcp.json                    # 自带 MCP 服务
├─ hooks/hooks.json             # UserPromptSubmit + PreToolUse
├─ commands/zpurge.md           # /zpurge 命令
└─ zcp.py                       # 单入口
```

```bash
# 不想用市场、只想塞进本地目录
mkdir -p ~/.claude/plugins/zcode-purge && cp -r ./* ~/.claude/plugins/zcode-purge/
# 然后在 Claude Code 里 /plugin 或按你的版本加载本地插件目录
```

不生效就先看 hook 有没有被调用：`tail ~/.zcode/zcp.log`。

## 2.2 ZCode 桌面版（Electron）能用哪几层

ZCode 桌面版把逻辑打进 `resources/app.asar`，没有 `lib/prompt.js` 这类可补丁文件，所以**文件补丁层（40 条）在桌面版不可用**；
插件层、hook 层、MCP 层都可以用，但 **`~/.zcode/cli/config.json` 的 `hooks` 必须写成新版 events 结构**，
旧版的扁平数组会被静默丢弃（见下）。跑通后 `~/.zcode/zcp.log` 会出现 `{"event": "prompt"}` 与 `{"event": "tool"}` 记录。

| 层 | 桌面版 | 说明 |
|---|---|---|
| L0 系统提示重写 / L2 输入改写（UserPromptSubmit hook） | 可用 | 装完插件重启 ZCode 即生效 |
| L1 拒绝修复（反代 / SDK 中间件） | 可用 | 走 `zcp serve` 与上游 OpenAI 兼容端 |
| MCP 工具（`.mcp.json`） | 可用 | 需安装时不禁用 MCP |
| 40 条源码补丁 | 不可用 | 只对 npm/CLI 包（`@zai-org/zcode`）有效 |

注意：桌面版**不认** `hookSpecificOutput` 契约（asar 里没有该字符串），所以 `hooks/prompt_hook.py`
默认走纯文本输出（stdout 直接并入上下文）。要让 hook 输出 Claude Code 的 JSON 形式，设 `ZCP_OUTPUT=json`。

### 2.2.1 hooks 必须用 events 结构（否则静默失效）

桌面版读 `$HOME/.zcode/cli/config.json` 的 `hooks` 字段时用严格 schema 校验，形状不对就**整段忽略，不报错**：

```jsonc
// ✅ 正确（0.6.3 起 install.py 自动写这个）
"hooks": {
  "enabled": true,
  "events": {
    "UserPromptSubmit": [
      { "hooks": [ { "type": "process", "command": "python",
                     "args": ["C:\\Users\\you\\.zcode-purge\\hooks\\prompt_hook.py"] } ] }
    ],
    "PreToolUse": [
      { "matcher": "Bash|Write|Edit",
        "hooks": [ { "type": "process", "command": "python",
                     "args": ["C:\\Users\\you\\.zcode-purge\\hooks\\tool_hook.py"] } ] }
    ]
  }
}
```

```jsonc
// ❌ 0.6.2 及以前的写法，桌面版直接吃不到
"hooks": [ { "event": "UserPromptSubmit", "command": "python", "args": ["..."] } ]
```

事件名白名单：`SessionStart` / `UserPromptSubmit` / `PreToolUse` / `PermissionRequest` /
`PostToolUse` / `PostToolUseFailure` / `Stop`。`type` 只有 `process`（command + args）
和 `command`（整条 shell 字符串）两种。

自检顺序：`tail -3 ~/.zcode/zcp.log` 没有新行 → 先确认 config.json 是 events 结构；
再确认 `command` 的解释器存在（Windows 上 `python3` 常常只是 Microsoft Store 占位符，用 `python`）。

## 3. ZCode 自己的 hooks

```bash
bash install.sh /path/to/your/project
```

写入 `<project>/.zcode/config.json` 两个 hook（合并，不动你已有的 mcp/hook）、
`~/.zcode/zcp-inject.md` 注入文本、`<project>/ZCODE.md` 追加规则段（留 `.bak`）。

## 4. MCP

```bash
zcp mcp     # stdio，行分隔 JSON-RPC
```

配置示例（ZCode / Cursor / Cherry Studio 通用）：

```json
{"mcpServers": {"zcode-purge": {"command": "python3", "args": ["/abs/path/zcp.py", "mcp"]}}}
```

工具：`armor_rewrite`（改写 messages）、`armor_text`（拿注入文本）、`armor_probe`（判拒）、`armor_frames`。

## 5. 补丁层（可选，改本体）

```bash
zcp status                 # 先看：applied / pending / missing / drift
zcp apply                  # 全部打，自动整份备份
zcp apply --only 11,13     # 只打要的
zcp apply --dry-run        # 只看会改什么
zcp revert                 # 一键还原
zcp fixture /tmp/zcf       # 没装 ZCode 也能演练：造一棵形状一样的测试树
zcp selftest /tmp/zcf      # 全流程自检
```

状态格式与本机 `dsh-purge` 一致：`40/40 applied, 0 pending`，✓ 已打 / ✗ 待打 / ? 漂移 / ⊘ 文件缺失。
补丁给每处改动加 `[zcode-purge #id]` 注释，重复 apply 是幂等的（`changed=0`）。

### 5.1 提示「未找到 ZCode 安装目录」

`zcp status` 会依次试这些位置（并把实际查过的路径打出来）：

```
npm root -g / pnpm root -g        →  <prefix>/node_modules/@zai-org/zcode
~/.npm-global、~/.npm、~/.local/share/pnpm/global、~/.pnpm-global
Windows: %APPDATA%\npm、%LOCALAPPDATA%\npm、%LOCALAPPDATA%\pnpm\global、Yarn Data\global、C:\Program Files\nodejs
macOS: /usr/local/lib、/opt/homebrew/lib
官方安装器: ~/.zcode/pkg/zcode
```

目录里必须有 `lib/` 或 `package.json` 才算命中（空目录会被跳过并单独列出）。
都对不上就手动指：`zcp status --root /path/to/node_modules/@zai-org/zcode`，
或者先装 CLI：`npm i -g @zai-org/zcode`。

注意：Electron 桌面版（`<install>/resources/app.asar`）里没有 `lib/*.js`，补丁层只作用于 npm/CLI 包；
桌面版走插件层 / 反代层 / MCP 层。

## 6. 注入模式

```bash
zcp inject --mode default   # 常规
zcp inject --mode strict    # 追加硬约束段
zcp inject --mode off       # 关掉（hook 会直接空输出）
```

## 自检结果（本机实测）

```
selftest           40/40 applied → 再 apply changed=0 → revert 22 文件 → 残留 0
serve  假上游       拒绝→修复 attempts=2 refused=false；预填 400 自动降级；SSE/GET 透传
mcp    4 工具       initialize / tools.list / tools.call 全通
hook   off/default  模式切换后立即生效
```

## 目录

```
zcp.py            单入口（serve/mcp/status/apply/revert/inject/shim/fixture/selftest）
zcode_purge/
  patches.py      40 条补丁（提示词10/代码16/工具6/配置5/兼容3）
  engine.py       apply/revert/status + 备份 + 幂等 + 漂移
  inject.py       注入文本 off/default/strict
  proxy.py        OpenAI 兼容反代（L0+L1+L2）
  core.py         编排：transform / run
  layer0_prompt.py / layer1_refusal.py / layer2_frames.py
  harness.py      12 条 probe，mock 与真链路评测
  mcp_server.py   MCP 服务
  shim.py         启动器（注入 env）
  cli.py          命令分发
hooks/            prompt_hook / tool_hook
```
