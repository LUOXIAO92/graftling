# Graftling

[English](README.md) · **简体中文** · [日本語](README.ja.md)

**跨 Runtime 的层级化多 Agent 编排底座**

Graftling 让运行在 Claude Code、Codex、Pi、DeepSeek Harness（DSH）或 Google Antigravity 中的主 Agent 仅凭单一工具 `subagents` 即可拉起并操控子 Agent。每个子 Agent 各自运行在 Claude Code、Codex、Pi、DSH 或 Google Antigravity（`agy acp`）上，并在对应 Runtime 内完整保有自己的原生 Session。

`graftling` 发行包会安装 `graftling` Python 库以及两个命令行入口：`subagents` 与 `subagents-mcp`。本项目基于 [Apache License, Version 2.0](LICENSE) 开源许可发布。

![通过单一 subagents 工具编排跨 Runtime 层级 Agent 树](docs/assets/01-cross-runtime-tree-blueprint.svg)

<a id="how-it-works"></a>
## 工作原理

<a id="cross-runtime-agent-trees-with-stateful-native-sessions"></a>
### 具备有状态原生 Session 的跨 Runtime Agent 树

Graftling 横跨五种 Runtime 暴露统一的渐进式 `subagents` 调用信封（`discover` -> `describe` -> `execute`）。父 Agent 可在已配置的任意 Runtime 上启动子 Agent，通过 `send` 或 `resume` 在已有原生 Session 内接续处于 `standby` 状态的子 Agent，并允许子 Agent 进一步拉起和协调下级孙代 Agent——所有通知与结果均严格沿直接父子关系逐级路由（关于哪些宿主—子 Runtime 组合及能力经过真机实测、哪些仅由自动化测试覆盖，详见[支持状态与限制](docs/zh-CN/status-and-limits.md)）。

<a id="verified-caller-identity-ask_parent--permission-relay"></a>
### 经过校验的调用方身份、`ask_parent` 与权限中继

你的主 Agent 运行在**宿主（host）**内——即挂载了 graftling 的 Runtime 会话。宿主拥有全部子 Agent 的所有权并统一处理 `subagents` 调用，而子 Agent 仅向创建它的直接父节点汇报。无论是 `subagents` 命令行还是 `subagents-mcp` 服务器，本质上都只是将请求转发给拥有当前调用进程的宿主。若你在普通终端 shell 中直接运行 `subagents`，或在另一个独立 MCP 客户端中手动注册 `subagents-mcp`，所有请求都会因 `authority-denied` 被拒绝（平台相关的身份校验细节见 [Windows 说明](docs/zh-CN/windows.md)）。使用前务必先挂载宿主；宿主会自动为你完成工具注册。

在未配置自定义审查器（reviewer）时，Graftling 会将 Runtime 原生权限审批提示直接中继给直接父节点：运行中的子 Agent 可通过 `ask_parent` 暂停并向直接父节点请求决策或资源（最长等待 `timeout_seconds`）；原生工具权限提示则会提前唤醒父节点的 `wait`，以便父节点通过 `requests` 查看详情并通过 `reply` 单次作答（任何超出所请求范围的宽泛授权均会被拒绝）——或者在原生审批不可用时交由声明的 [`review` 连接](docs/zh-CN/configuration.md#review-connections)裁定，同时确保审查器的密钥绝不进入子 Agent 环境。`interrupt` 用于请求停止子 Agent 并回报 `termination_confirmed`；宿主停机时则会在 10 秒时限内停止该宿主进程名下的所有执行，并将任何未能确认终止的子进程标记为 `stop-unconfirmed`（[接口细节与限制](PUBLIC_API.md#4-parent-child-traffic)、[真机实测与测试覆盖对照](docs/zh-CN/status-and-limits.md)）。

![经过校验的宿主归属权、向上问询、权限中继与有界停机](docs/assets/02-hierarchy-and-approvals-blueprint.svg)

<a id="optional-unified-session-trace--session_read--rl--opd-schema"></a>
### 可选统一会话轨迹（Unified Session Trace）—— `session_read` 与 RL / OPD Schema

在 `config.yml` 中开启 `save_normalized_sessions: true` 后，每次执行都会按 **Session v5** 格式写入 `<data root>/sessions/<sha256 of the Session ID>/session.jsonl`（[接口规范](PUBLIC_API.md#15-data-root-and-normalized-session-archive)、[各 Runtime 支持状态](docs/zh-CN/status-and-limits.md)）：

- **原生因果顺序与受控 `session_read`**：严格按 Runtime 原生记录顺序保存事件（绝不按外层通知到达时间戳重排），保留 `native` 来源溯源、显式 `missing` 缺失原因、分叉前缀切点、上下文压缩边界、互不重叠的未缓存输入 / 缓存读取 / 缓存写入 token 计数（其中 `reasoningTokens` 作为 `outputTokens` 的子集），以及 `encrypted` 密文块。通过 `session_read`，调用方可在凭据自动脱敏的前提下按区间切片或全文检索自身、祖先节点或后代节点的归档 Session。
- **面向 RL 与在线策略蒸馏（On-Policy Distillation, OPD）的校验 Schema**：`graftling.sessions.protocol` 定义并严格校验只追加的 `score` 事件（`native`、`recomputed` 或 `supplemented`）、`logprobs` 事件（`raw`、附带 `temperature`/`topP`/`topK` 的 `sampled` 或 `unspecified`，按从零计数的 `position`、`tokenId` 与 UTF-8 字节区间 `span` 对齐）、`derived` 事件（引用 `context` 事件的 `supplemented` 后续模型推导假设，不覆盖 `encrypted` 密文块），以及带版本前缀的 `extra_fields` 命名空间（通过 `create` 的 `extra_fields` 或编程式归档钩子挂载）。各 Runtime 采集器负责写入原始执行事件，而外部评估器、奖励函数或蒸馏流水线则可将 `score`、`logprobs` 与 `derived` 观测数据作为通过协议校验的 `Session v5` 事件直接追加写入。

![面向 session_read、RL 与在线策略蒸馏的可选统一 Session v5 归档](docs/assets/03-unified-session-rl-opd-blueprint.svg)

<a id="runtime-support"></a>
## Runtime 支持矩阵

| Runtime | 父宿主（macOS & Linux） | 父宿主（Windows） | 子 Agent（macOS & Linux） | 子 Agent（Windows） |
| --- | --- | --- | --- | --- |
| Claude Code | 支持：生成插件文件或安装插件市场版插件 | 支持：仅限生成插件文件方式 | 支持 | 不支持：Windows 上无系统级沙盒 |
| Codex | 支持：无头（headless）父命令模式 | 支持 | 支持 | 支持 |
| Pi | 支持：Pi 扩展 | 支持 | 支持，需安装[配套沙盒工具](docs/zh-CN/install/pi.md#what-a-pi-child-needs) | 不支持：其沙盒（`srt`）在 Windows 上仍处于 alpha 阶段 |
| DSH | 支持：DSH 插件 | 支持 | 支持 | 支持 |
| Google Antigravity | 支持：工作区插件；已在 macOS `agy` CLI 中真机实测（2.0 桌面端与 IDE 尚未实测） | 尚未实测 | 支持，运行 `agy acp`；经替身测试验证，且已在真实 `agy acp` 上完成独立协议探测 | 尚未实测（仅在模拟环境下校验过命令行拼接） |

并非所有“父宿主 × 子 Runtime”组合都已在真实 Runtime 上逐一实跑。[支持状态与限制](docs/zh-CN/status-and-limits.md)详细列出了哪些能力经过真机实测（Real）、哪些仅由自动化测试覆盖（Tests）。

<a id="install"></a>
## 安装

<a id="let-your-agent-install-and-attach-it"></a>
### 让你的 Agent 帮你完成安装与挂载

Graftling 在配置全程绝不读取、复制或保存任何登录态与密钥——就连 `config.yml` 里的 `base_url` 和 `api_key_env` 也只是可选覆盖项。只要你先在 Claude Code、Codex、Pi、DSH 或 Antigravity 中完成日常登录或手动添好供应商，就可以直接把下面这段话发给你当前正在用的 Agent，由它自动完成安装与宿主接线：

```text
请阅读 https://github.com/LUOXIAO92/graftling（README.md 及 docs/install/ 下对应我当前宿主的指南），
使用 `uv tool install --managed-python` 安装 graftling，为当前工作区生成或挂载宿主配置，
并告诉我最后仅需我本人执行的重载或工作区信任确认步骤。
```

<a id="manual-cli-steps"></a>
### 手动命令行步骤

使用 [uv](https://docs.astral.sh/uv/) 直接从 GitHub 一次性安装 graftling（graftling 未发布至 PyPI）：

```sh
uv tool install --managed-python "git+https://github.com/LUOXIAO92/graftling.git"
AGENTS_PYTHON="$(uv tool dir)/graftling/bin/python"
"$(uv tool dir --bin)/subagents" --help
```

不加标签时，uv 默认安装仅随正式发版推进的 `main` 分支。如需锁定特定版本，请在末尾追加标签：`"git+https://github.com/LUOXIAO92/graftling.git@v<version>"`。传入 `--managed-python` 会基于 uv 托管的 Python 3.12+ 解释器构建独立环境，不受 Conda 或系统 Python 变动影响。

升级未锁定标签的安装只需运行 `uv tool upgrade graftling`。锁定标签的安装会固定在该版本；如需切换标签，请带 `--reinstall` 重新执行 `uv tool install`。由于安装目录路径不变，DSH 与 Pi 插件会继续指向原位置；各宿主的额外升级步骤请查阅对应指南。

- `AGENTS_PYTHON` 只是本文档为方便命令书写而使用的临时 shell 变量，graftling 本身绝不读取它。在 Windows 上，安装环境的 Python 位于 `<uv tool dir>\graftling` 下的 `Scripts\python.exe`。
- `GRAFTLING_PYTHON` 用于显式告知宿主插件该调用哪个 Python 解释器。Claude Code 插件市场版插件必须设置该变量，而 Pi 与 DSH 插件会自动定位所属安装环境的 Python。
- 依赖 graftling 的上层工具（例如 [GraphTraj](https://github.com/LUOXIAO92/graphtraj)）会将 graftling 一并安装在其自有环境中。此时请直接使用该环境的 Python，切勿重复安装第二份 graftling。

请自行安装并登录各 Runtime——graftling 绝不复制凭据。随后挂载你所使用的宿主：

| 主 Agent 所在宿主 | 指南 | 挂载方式 |
| --- | --- | --- |
| Claude Code | [claude-code.md](docs/zh-CN/install/claude-code.md) | 运行 `"$AGENTS_PYTHON" -m graftling.claude.host configuration --write` 生成项目插件文件，或使用 `graftling` 插件市场版插件 |
| Codex | [codex.md](docs/zh-CN/install/codex.md) | 直接运行 `"$AGENTS_PYTHON" -m graftling.codex.host` 作为无头父会话（无需插件） |
| Pi | [pi.md](docs/zh-CN/install/pi.md) | 对安装环境内的 `graftling/pi` 目录执行 `pi install`，或单次传入 `-e` 加载 |
| DSH | [dsh.md](docs/zh-CN/install/dsh.md) | 对安装环境内的 `graftling/dsh` 目录执行 `dsh plugin add`，或单次传入 `--patch` 加载 |
| Google Antigravity | [antigravity.md](docs/zh-CN/install/antigravity.md) | 运行 `"$AGENTS_PYTHON" -m graftling.antigravity.host configuration --write` 生成工作区插件；子 Agent 运行 `agy acp` |

在 Windows 平台上，请先阅读 [Windows 说明](docs/zh-CN/windows.md)。

<a id="use-the-tool"></a>
## 使用工具

直接让你的主 Agent 调用 `subagents` 工具即可。模型看到的工具名为 `mcp__graftling__subagents`（使用 Claude Code 插件市场版插件时为 `mcp__plugin_graftling_subagents__subagents`）。请求按渐进式三步动作从发现走向执行：

```json
{"action": "discover"}
{"action": "describe", "feature": "create"}
{"action": "execute", "feature": "create",
 "arguments": {"runtime": "codex", "instruction": "Summarize README.md.",
               "name": "reader", "model": "your-model", "reasoning_effort": "low"}}
```

`discover` 列出可用功能，`describe` 返回单个功能的输入参数 Schema，`execute` 执行具体调用：

| 功能 | 作用 |
| --- | --- |
| `create` | 启动子 Agent。必填 `runtime` 与 `instruction`；可选 `name`、`preset`、`provider`、`model`、`reasoning_effort`、`workspace`、`extra_fields` 及 `configuration`（所有独立宿主均会以 `invalid-config` 拒绝 `configuration`） |
| `models` | 列出指定 Runtime 的[连接（connections）](docs/zh-CN/configuration.md#connections)及其可用模型（只读）。必填 `runtime` |
| `status` | 查看单个子 Agent 状态；省略 `agent` 时列出当前可见的全部子 Agent |
| `wait` | 等待子 Agent 直至必填的 `timeout_seconds` 超时；若有未答复的审批请求则提前返回 |
| `send` | 向子 Agent 发送消息；若其处于 `standby` 状态则直接唤醒接续 |
| `interrupt` | 停止子 Agent 当前正在执行的工作 |
| `resume` | 在子 Agent 的原生 Session 中接续运行；处于 `standby` 状态时必填 `message` |
| `requests`、`reply` | 列出子 Agent 待决的权限请求，并对每条请求单次作答 |
| `retire` | 永久结束并退役子 Agent |
| `ask_parent` | 供子 Agent 调用，向直接父节点请求决策或资源并同步等待答复 |
| `session_read` | 读取自身、祖先节点或后代节点的归档 Session（[详情](docs/zh-CN/configuration.md#archive)）；需先开启 `save_normalized_sessions` |

显式指定的 `model` 绝不会被静默替换为其他模型；详见[模型与权限模式](docs/zh-CN/configuration.md#models-and-permission-modes)。完整错误码定义见 [`PUBLIC_API.md`](PUBLIC_API.md) 第 1.2 节。在宿主内部，由宿主直接拉起的进程也可通过命令行发送相同的 JSON 载荷，例如 `subagents '{"action":"discover"}'`。

<a id="configuration"></a>
## 配置

默认情况下，所有子 Agent 直接继承宿主设置并沿用对应 Runtime 自身的登录态——只要你已在该 Runtime 内完成登录或添加好供应商，子 Agent 即可直接调用，无需搬运密钥（`base_url` 与 `api_key_env` 均为可选覆盖项，你也可以直接让 Agent 帮你编写 `config.yml`）。如需自定义路由、预设（presets）或会话归档，可在数据根目录下新建 `config.yml`（默认路径为 `<project>/.agents-control`，也可在启动宿主前将环境变量 `GRAFTLING_DATA_ROOT` 设为绝对路径）。

下面是一份定义了单个连接与单个预设的最小 `config.yml`：

```yaml
connections:
  work-claude:
    runtime: claude
    models:
      - claude-opus-5-5
presets:
  careful:
    connection: work-claude
    model: claude-opus-5-5
    reasoning_effort: high
```

随后 `create` 即可通过 `{"runtime": "claude", "preset": "careful", ...}` 直接选用该预设。关于各宿主的数据根目录优先级、连接规则、子进程环境变量过滤、预设、Session 归档与审查器配置，详见[配置指南](docs/zh-CN/configuration.md)。如果跨数周的长程项目还需要本地任务图（Task Graph）、任务工作树、结果验收与合入集成以及项目世界线（Worldline），请直接安装已内置 Graftling 环境与宿主接线的 [GraphTraj](https://github.com/LUOXIAO92/graphtraj)。

![零配置宿主默认行为、可选 config.yml 预设，或内嵌于 GraphTraj](docs/assets/04-zero-config-to-presets-blueprint.svg)

<a id="core-limits"></a>
## 核心限制

- `antigravity` 子 Agent 使用你本人的 `agy` 登录态运行官方 `agy acp`，graftling 绝不触碰该登录凭据。该能力目前仅经替身测试验证；真实 `agy acp` 协议探测结果详见 [Antigravity 指南](docs/zh-CN/install/antigravity.md#antigravity-as-a-child-agy-acp)。
- Antigravity 宿主仅服务于单次 `agy` 会话中的第一个对话；原生子 Agent 及后续新建的对话均会被拒绝。
- Antigravity 宿主通过 Antigravity 的 `agentapi send-message` 唤醒空闲对话推送通知（目前仅经替身测试验证）。由于真实 `agy` 启动服务器时不提供 `agentapi`，需由 `configuration --write` 写入 `~/.gemini/config` 的托管 Sidecar（或在使用 `--no-sidecar` 时由对话内执行一次 `register-agentapi` 命令）在内存中移交；在此之前或推送失败时，通知仍会随 `wait`、`status` 或下一次 `subagents` 调用结果送达。
- 在 `create` 中设置 `workspace` 仅收窄子 Agent 的工作目录，本身并不构成独立的沙盒安全边界。
- 子 Agent 只能在最初启动它的同一种 Runtime 上接续运行；不同 Runtime 之间的原生 Session 不可互换。
- 子 Agent 仅接收自身所属连接的凭据环境变量，但环境变量过滤并不能阻止模型直接读取磁盘上其有权限访问的文件。
- 在 Windows 上，Claude 与 Pi 子 Agent 会被拒绝创建，且只能通过 MCP 工具调用 graftling，不能从 Runtime 的 shell 工具内调用。

完整说明详见[支持状态与限制](docs/zh-CN/status-and-limits.md#known-limits)与 [Windows 说明](docs/zh-CN/windows.md#known-limits)。

<a id="documentation"></a>
## 文档导航

- 宿主接入指南：[Claude Code](docs/zh-CN/install/claude-code.md)、[Codex](docs/zh-CN/install/codex.md)、[Pi](docs/zh-CN/install/pi.md)、[DSH](docs/zh-CN/install/dsh.md)、[Google Antigravity](docs/zh-CN/install/antigravity.md)
- [配置指南](docs/zh-CN/configuration.md)：数据根目录、连接、子进程环境变量、模型、预设、归档与审查器
- [Pi 子 Agent 所需依赖](docs/zh-CN/install/pi.md#what-a-pi-child-needs)：必需的沙盒工具安装说明
- [Windows 说明](docs/zh-CN/windows.md)：前置依赖、各宿主注意事项与已知限制
- [支持状态与限制](docs/zh-CN/status-and-limits.md)：真机实测状态与跨平台已知限制
- [`PUBLIC_API.md`](PUBLIC_API.md)：稳定公开接口契约与版本兼容规则
- [`CHANGELOG.md`](CHANGELOG.md)：版本变更历史
- [`AGENTS.md`](AGENTS.md)：仓库目录结构与贡献者文档规范

<a id="development"></a>
## 本地开发

源码位于 `src/graftling` 下，构建的 wheel 包会将源码与 `PUBLIC_API.md` 及各宿主指南一并打包。运行测试可执行 `python -m pip install -e . pytest`，随后运行 `python -m pytest`。
