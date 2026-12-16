# Google Antigravity 宿主

将交互式 Google Antigravity 对话作为管理子 Agent 的父宿主运行——支持通过 Antigravity CLI（`agy`）、Antigravity 2.0 桌面应用或 Antigravity IDE 接入（整体概览参见 [README](../../../README.zh-CN.md)）。

**当前状态**：严格按照 Antigravity 文档化的工作区插件契约构建，并已在 macOS 上的真实交互式 `agy` CLI 会话中实跑验证：涵盖请求服务、Claude 子 Agent、通知送达以及对原生子 Agent 的拦截拒绝。凡 `agy` 实际行为与官方文档存在出入之处，本指南均以 `agy` 实测观测行为为准（见[插件契约](#plugin-contract)）。2.0 桌面应用与 IDE 共用相同的插件文件，目前尚未在真机上实测。

**graftling 会启动什么进程**：作为父宿主时，graftling 唯一运行的 Antigravity 命令是向当前所服务的对话调用 `agentapi send-message`（见[通知机制](#notices)）。此外，任意父宿主（包括本宿主、Claude Code、Codex、Pi 或 DSH）均可运行受控的 `antigravity` 子 Agent——每个子 Agent 都是未经修改的官方 `agy acp` 进程（见[Antigravity 作为子 Agent](#antigravity-as-a-child-agy-acp)）。graftling 绝不运行 `agy -p`、`agentapi new-conversation` 或其 SDK，也绝不读取、复制或转发 `agy` 的登录凭据。

<a id="prerequisites"></a>
## 前置条件

- [uv](https://docs.astral.sh/uv/)（提供 Python 3.12 及以上版本）。
- 已按 Google 官方文档自行安装并完成登录的 Antigravity。
- 一个将在 Antigravity 中打开的项目目录（无需是 Git 仓库）。

<a id="install-graftling"></a>
## 安装 graftling

按 [README](../../../README.zh-CN.md#install) 所述使用 uv 一次性安装 graftling：

```sh
uv tool install --managed-python "git+https://github.com/LUOXIAO92/graftling.git"
AGENTS_PYTHON="$(uv tool dir)/graftling/bin/python"
```

<a id="generate-the-plugin-files"></a>
## 生成插件文件

```sh
"$AGENTS_PYTHON" -m graftling.antigravity.host configuration --project /path/to/project          # preview
"$AGENTS_PYTHON" -m graftling.antigravity.host configuration --project /path/to/project --write  # write
```

不传 `--write` 时，命令仅预览打印将要生成的所有文件内容，不向磁盘写入任何内容。传入 `--write` 时会创建：

| 文件路径 | 内容说明 |
| --- | --- |
| `<project>/.agents/plugins/graftling/plugin.json` | 插件的 `name`（`graftling`）与 `description` |
| `<project>/.agents/plugins/graftling/mcp_config.json` | stdio MCP 服务器 `graftling`：使用当前 Python 运行 `-P -m graftling.antigravity.host serve --config <host configuration>`，`cwd` 设为项目目录，并配置 `tools.subagents.eager: true` |
| `<project>/.agents/plugins/graftling/hooks.json` | 钩子组 `graftling`：包含 `SessionStart`、`PreInvocation`、`PreToolUse`、`PostToolUse` 与 `Stop`，分别调用 `python -P -m graftling.antigravity.hook --config <host configuration> <event>` |
| `<project>/.agents-control/antigravity-host.json` | 宿主配置文件：包含 `root`、`cwd`、`channel_file`、`settings` 及可选的 `runtimes` |
| `<project>/.agents/plugins/graftling/register_agentapi.py` | 仅依赖 Python 标准库的 `agentapi` 注册脚本，供钩子指引对话调用（[获取 agentapi](#getting-agentapi)）；传入 `--no-sidecar` 时同样会写入 |
| `~/.gemini/config/sidecars/graftling-<16 hex digits>/sidecar.json` | 托管 Sidecar，仅含 `command`（当前 Python）、`args`（`-P -m graftling.antigravity.host sidecar --project <absolute project>`）、`restart_policy: "on-failure"` 与 `description`；Antigravity 会在该目录下运行它（[通知机制](#notices)） |
| `~/.gemini/config/config.json` | 向该文件合并 `"sidecars": {"graftling-<16 hex digits>": {"enabled": true}}`，其余所有配置项与 Sidecar 原样保留 |

Sidecar ID 由项目绝对路径派生，因此每个项目各有一份独立配置。`--gemini-config-dir <dir>` 可将两个 Sidecar 相关文件写入 `<dir>` 而非默认的 `~/.gemini/config`（在运行命令时解析路径）；`--no-sidecar` 则完全不写这两个文件，适合不希望改动全局 Antigravity 配置的临时测试项目。若已有 `config.json` 顶层不是 JSON 对象或其 `sidecars` 字段不是对象，则不会写入任何内容。如需日后单独移除该 Sidecar（保留工作区插件文件）：

```sh
"$AGENTS_PYTHON" -m graftling.antigravity.host uninstall --project /path/to/project  # same --gemini-config-dir, if you used one
```

该命令仅移除当前项目的 `sidecar.json`（目录为空时一并删除目录）及其在 `config.json` 中的条目，不触碰任何其他内容，打印发生变更的路径；重复执行时幂等无改动。Windows 上不会写入任何 Sidecar（见 [Windows](#windows)）。

再次运行 `configuration --write` 仅更新归 graftling 管理的字段，其余一切原样保留：包括你自定义的 `root`、`channel_file`、`settings` 与 `runtimes`，`mcp_config.json` 中的其他服务器，`hooks.json` 中的其他钩子组，以及任意深度的其他自定义键。若已有文件顶层不是 JSON 对象，命令会在写入任何内容前报错中止并指明问题文件。迁移项目目录或重装 graftling 后请重新运行一次。

**数据根目录**：若运行 `configuration --write` 时将 `GRAFTLING_DATA_ROOT` 设为了某个绝对目录，`antigravity-host.json` 与 `host.log` 会存放在该目录下，且该目录会同时成为 `root` 并存放通信通道文件；否则默认位于 `<project>/.agents-control`（[`PUBLIC_API.md`](../../../PUBLIC_API.md) 第 1.1 节）。此后服务器启动时仅读取生成的宿主配置文件。

**子 Agent 配置**：`settings` 用于配置 Claude 子 Agent，支持的键名与 Claude Code 宿主完全一致（见 [Claude Code 最小配置](claude-code.md#minimal-configuration)）。`runtimes` 将 `codex`、`dsh` 或 `pi` 映射到对应驱动的配置，结构与 Claude Code 宿主的 `claude-host.json` 相同；未在此声明条目的非 Claude Runtime 没有可用驱动，而 Claude 子 Agent 无需额外条目即可使用。用于声明连接与预设的 `config.yml` 存放在数据根目录下（见[配置指南](../configuration.md)）。

<a id="start-it"></a>
## 启动

1. 在 Antigravity 中打开项目（使用 CLI 时请自行进入项目目录运行 `agy`）。
2. 当 Antigravity 弹出提示时信任该工作区。Antigravity 文档规定工作区插件的钩子仅在受信任工作区中运行；CLI 会将该状态记录在其 `trustedWorkspaces` 设置中。未信任工作区的行为尚未测试。
3. 确认 `graftling` 插件已启用（CLI 中输入 `/plugin`，桌面应用中查看 *Customizations > Installed*）。

模型看到的工具名为 `mcp_graftling_graftling_subagents`（Antigravity 将插件服务器命名为 `<plugin>_<server>`，`agy` CLI 界面将其渲染为 `McpGraftlingGraftlingSubagents`），也可通过 Antigravity 的 `call_mcp_tool`（传入 `ServerName: "graftling_graftling"` 与 `ToolName: "subagents"`）调用。钩子对这两种调用形式均能完成关联，且不会干扰其他服务器上的同名 `subagents` 工具。真实会话中目前仅观测到 eager 直接调用形式。

<a id="how-a-call-is-verified"></a>
## 调用身份如何校验

- Antigravity 负责启动 MCP 服务器。若服务器没有存活的父进程、运行在受控子 Agent 内部（带有 `GRAFTLING_CONNECTION`、`GRAPHTRAJ_CLI_CONNECTION` 或 graftling 成员运行标记）或模型工具调用内部、工作目录与配置的 `cwd` 不符，或已有另一个宿主正在服务该项目（`host-busy`），服务器会拒绝提供服务并对每次调用返回具体原因。启动时服务器会记录拉起它的父进程；在 `agy` CLI 中，MCP 服务器与每一次钩子命令都是 `agy` 主进程的直接子进程。
- 每次钩子命令通过本地通道与服务器通信。服务器仅接受由同一个存活的 Antigravity 父进程拉起的钩子进程——绝不接受服务器自身派生的子孙进程（如子 Agent 或其工具），且在 macOS 与 Linux 上绝不接受自身或上溯至 Antigravity 的祖先进程环境中带有含 `tool` 字段的 `ANTIGRAVITY_SOURCE_METADATA` 的进程（即 `run_command` 等模型工具调用）。钩子命令自身在所有平台上遇到该标记时也会主动自检拒绝。
- `PreToolUse` 为对应 `conversationId` 预登记精确的工具名与参数；MCP `tools/call` 单次消费该登记；`PostToolUse` 将其关闭；`SessionStart` 与 `Stop` 则清理该对话遗留的任何未消费登记（`agy` 在每轮对话所有调用结束后都会触发 `Stop`）。并发重叠的调用各自独立清理自身的登记。任何没有对应钩子预登记的调用一律以 `authority-denied` 拒绝。
- `agy` 会向每次工具调用钩子的 `args` 中额外注入一个 `toolSummary` 字符串，而实际发往 MCP `tools/call` 的参数中并不包含该字段。由于这是 Antigravity 平台自用字段，graftling 在比对参数前会剔除 `toolSummary`，并从 MCP 请求中将其剥离以免流入底层功能。其余所有参数必须逐字精确匹配。
- 宿主仅服务于单一对话：即首个携带用户提示词（非空 `lastUserInput`）到达 `SessionStart` 或 `PreToolUse` 的对话。由于 `agy` 可能在仍在拉起服务器、宿主尚未开始监听时就运行初始 `SessionStart`，该次钩子可能找不到存活通道；此时会由首个带用户提示词的 `PreToolUse` 完成对话绑定。所有其他对话的调用，以及尚未绑定任何对话时的无提示词调用，均会在 `PreToolUse` 阶段被直接拒绝（返回 `decision: "deny"` 及原因）。
- 这一机制会自动拦截 Antigravity 原生子 Agent（`invoke_subagent`、`/swarm`）。在真实 `agy` 会话观测中，原生子 Agent 在同一 `agy` 进程内作为独立对话运行，钩子输入键完全相同，但每次钩子的 `lastUserInput` 均为空且不带父会话标记。任何钩子输入中 `rootConversationId` 与自身 `conversationId` 不同、或带有 `parentConversationId` 的子 Agent 同样会被拒绝。
- **限制**：你在同一个 `agy` 进程内新建的第二个自有对话同样会被拒绝。请退出 `agy` 后在项目目录下重新启动；对话绑定周期与宿主（即该 `agy` 进程）同寿命。
- 校验通过后，若宿主未提供 `decision`，`PreToolUse` 返回 `allow`（完整保留你自己的工具审批规则）；若受认证宿主在 `prepare` 应答中提供了受控集合 `allow`、`deny`、`ask`、`force_ask` 内的 `decision`，则原样转发该决策并在 `reason` 为非空字符串时一并返回。钩子绝不返回 `auto_approve`：任何不在受控集合内的 `decision`、非对象应答或非字符串类型的 `reason` 均按 fail-closed 返回 `deny`，并在 `stderr` 输出一行无敏感值的诊断信息。

<a id="notices"></a>
## 通知机制

子 Agent 完成事件与审批请求会按以下最先到达的路径向受服务对话投递一次：

- 调用 `wait` 直接返回，或调用 `status` 查看。
- 宿主执行的下一次 `subagents` 调用结果会将所有尚待投递的通知放在 `main_notices` 中一并带回——无论该次调用业务成功还是返回业务错误（已在真实 `agy` 会话中被拒绝的 `create` 调用上观测验证）；在进入执行前即被拦截拒绝的调用不携带通知。若调用被取消或客户端断开连接，通知会退回待投递状态。
- 当对话处于空闲状态——当前轮次已结束（触发 `Stop`）且无任何已预登记或执行中的调用——宿主会调用 `agentapi send-message <conversationId> <notices>` 将待处理通知主动推送进该对话，预期会拉起新一轮模型回复（尚未在真实会话中观测到）。在轮次进行期间到达的多条通知会在该轮 `Stop` 后合并为一条消息发出。

通知推送严格限定发往宿主当前服务的唯一对话；在完成对话绑定前绝不发送，绝不发往原生子 Agent 或其他对话，且宿主开始停机后不再发起新推送。当 Antigravity 启动服务器时带有 `ANTIGRAVITY_*` 变量，宿主仅保留这些变量与 `PATH` 供该推送命令专用，子 Agent 依然完全拿不到这些变量。若 `ANTIGRAVITY_AGENTAPI_EXE` 指向有效文件则直接运行该文件，否则在保存的 `PATH` 中查找 `agentapi`；当该可执行文件正是 `agy` CLI 本身时（文件名为 `agy`，即真实 `agy` 设置的形式），实际执行的命令为 `agy agentapi send-message`。仅退出码为 `0` 时才将通知标为已送达；若找不到 `agentapi`、运行超过 30 秒或返回非零退出码，通知会退回待投递队列，并在 `host.log` 中记录一行不含任何变量值的 `subagents-notice push failed` 原因说明，随后通过 `wait`、`status`、`main_notices` 或下一次推送送达。失败的推送不会自行后台重试。

<a id="getting-agentapi"></a>
### 获取 agentapi

真实的 `agy` CLI 启动服务器时既不传递 `ANTIGRAVITY_*` 变量，`PATH` 中也没有 `agentapi`。此时宿主以无 `agentapi` 状态启动，既不消费队列中的通知，也不写失败日志，直至通过以下两种方式之一在内存中拿到 `agentapi`：

1. **托管 Sidecar（主路径）**：Antigravity 启动 `configuration --write` 所启用的 Sidecar 时会附带 `agentapi` 及相关环境变量。Sidecar 每秒检查一次项目的通道文件，自动向每一个尚无可用 `agentapi` 的存活新宿主完成注册，并在父进程 Antigravity 退出或收到 `SIGTERM` 时结束。它不启动额外子进程、不打开网络套接字，也绝不新建对话。若宿主已持有可用的 `agentapi`，Sidecar 会保持原状，不会在同一宿主存活期间覆盖旧值（见[握手协议的局限](#limits-of-the-handshake)）。
2. **对话内执行一次注册命令（兜底路径，例如使用 `--no-sidecar` 时）**：当宿主尚无可用 `agentapi` 时，受服务对话的 `SessionStart` 与 `PreInvocation` 钩子会对每个对话至多返回一次 `{"injectSteps": [{"systemMessage": {"systemMessage": ...}}]}`，通过系统消息指引模型在标准沙盒内用 `run_command` 执行 `/usr/bin/python3 -I <project>/.agents/plugins/graftling/register_agentapi.py --config <host configuration>`（无 `/usr/bin/python3` 时依次回退至 `PATH` 上的 `python3` 或 graftling 的 Python）。标准沙盒可能会拒绝运行符号链接指向工作区之外的虚拟环境 Python，但允许使用系统 Python 运行这个仅依赖标准库的脚本；该脚本实现的握手协议与 `"$AGENTS_PYTHON" -m graftling.antigravity.host register-agentapi --project <project>` 完全相同。原生子 Agent、其他对话或已被提示过的对话均只收到 `{}`；一旦宿主拿到 `agentapi`，所有对话也均只收到 `{}`。你也可以自己在对话终端中手动运行上述命令；它会覆盖宿主当前持有的配置，因此重新运行即可刷新过期令牌。

两种路径均通过宿主运行期间维护在通道文件旁的三个 `0600` 权限条目完成变量移交（`channel.json.agentapi-lock`、`-in` 与 `-out`，停机时自动删除）：两条仅在内核缓冲区传递数据的命名管道（FIFO）和一个空锁文件。它们跟随 `channel_file` 存放，因此在设置 `GRAFTLING_DATA_ROOT` 时也位于数据根目录内。之所以不用 Unix 套接字，是因为 macOS Seatbelt 标准沙盒禁止套接字但允许访问工作区与 `/tmp` 下的 FIFO。没有任何普通文件或日志行会写入变量值；调用方在写入前会逐一校验所打开条目的文件类型、属主与 `0600` 权限。

调用方根据请求内容 SHA-256 派生的偏移量对锁文件中的单个字节加记录锁，宿主直接向内核查询该字节锁的持有进程作为真实调用方身份——因此即便其他进程猜到了字节偏移，也无法将篡改后的请求嫁接到原调用方名下。随后宿主仅放行同时满足以下条件的注册：

- 调用方由启动宿主的那个 Antigravity 进程派生，且并非在宿主自身进程树下启动（排除子 Agent 及其工具）；
- 若调用方声明了对话 ID（`ANTIGRAVITY_CONVERSATION_ID`），必须与宿主当前服务的对话一致（此项仅防误操作：命令行可主动删去该变量，此时按与 Sidecar 相同的方式接受）；
- `agentapi` 可执行文件（由 `ANTIGRAVITY_AGENTAPI_EXE` 指定或在移交的 `PATH` 中查找到）不可能是沙盒内进程植入或篡改的文件（因为宿主会在沙盒外运行它）：必须是普通文件，文件本身及所在目录均归你本人或 `root` 所有、同组与其他用户均不可写，且不在项目目录、数据根目录或临时目录（`$TMPDIR`、`/tmp`、`/var/tmp`）之内。每次执行推送前都会重复执行这项检查。

移交保留 `ANTIGRAVITY_*` 与 `PATH`，但剔除调用方的 `ANTIGRAVITY_CONVERSATION_ID` 与 `ANTIGRAVITY_SOURCE_METADATA`。宿主一旦拿到凭据且对话处于空闲状态，便会立即推送积压的通知。当调用环境缺少 `agentapi`、`ANTIGRAVITY_LS_ADDRESS` 或 `ANTIGRAVITY_CSRF_TOKEN`、宿主未运行、宿主拒绝注册、系统拒绝文件记录锁（某些沙盒可能拦截）或其他系统调用失败时，`register-agentapi` 会以非零状态码退出并打印单行原因（不含变量值，绝不打印堆栈回溯），同时 `host.log` 每次尝试记录一行日志。Sidecar 遇到此类失败时仅记录一次日志，并在下一轮检查时继续重试。

<a id="limits-of-the-handshake"></a>
### 握手协议的局限

- 同一系统用户名下任何运行在所有沙盒之外的进程都能打开这些 `0600` 条目——它既可以在请求流经 FIFO 时读取其中的令牌，也同样有权限直接读取 Antigravity 自身进程的环境变量。
- 同一 Antigravity 进程内任意对话（含原生子 Agent）中的模型命令，若主动删去 `ANTIGRAVITY_CONVERSATION_ID` 即可发起注册；但它所能指定的 `agentapi` 仍受限于必须位于工作区与临时目录之外、归你本人或 `root` 所有且其他用户不可写。
- Sidecar 不会覆盖替换宿主手中已有的可用 `agentapi`。若宿主运行期间 Antigravity 更换了监听地址或令牌，推送会失败并回退至其他通知路径，直至你在对话内运行一次 `register-agentapi` 覆盖刷新。
- 若数据根目录位于工作区与 `/tmp` 之外，标准沙盒可能会拒绝访问那里的握手文件。

以上流程均仅针对替身进程运行过（[插件契约](#plugin-contract)）。

<a id="stop-it"></a>
## 停止宿主

当 Antigravity 关闭服务器的标准输入或发送 `SIGINT` / `SIGTERM` 终止它时，宿主会先移除握手条目并停止通知推送，再于 10 秒内停止所有运行中的子 Agent，暂存其运行结果供下次启动读取，并在 `host.log` 中记录停机日志。

<a id="refusals"></a>
## 显式拒绝规则

- 任何子 Agent Runtime、子 MCP 服务器或 Codex 工具 shell 绝不会收到任何 `ANTIGRAVITY_*` 变量（[`PUBLIC_API.md`](../../../PUBLIC_API.md) 第 3.1 节），`antigravity` 子 Agent 也不例外。
- `config.yml` 中的 `antigravity` 连接若设置了 `home`、`provider`、`base_url` 或 `api_key_env`，会在 `create` 时以 `invalid-config` 拒绝：`agy` 固定使用自身登录态与服务端点，graftling 绝不读取或替换。
- 创建 `antigravity` 子 Agent 时，若传入的 `reasoning_effort` 与其 `model` ID 自带的思考等级冲突（例如模型为 `gemini-4-neon-high` 却传入 `low`），会以 `invalid-reasoning-effort` 拒绝。

<a id="antigravity-as-a-child-agy-acp"></a>
## Antigravity 作为子 Agent（agy acp）

任何父宿主均可通过 `create` 配合 `"runtime": "antigravity"` 运行受控的 Antigravity 子 Agent。每次执行都会在独立进程树与子 Agent 工作目录下启动官方 `agy acp --stdio`（基于 stdio 的 Agent Client Protocol），由 `agy` 运行自身的智能体循环与登录态。

**当前状态**：已通过替身测试验证 `create`、`models`、多轮交互、经由 `session/load` 的 `send` 与 `resume`、子 Agent 专属 MCP 通道及内核 PID 校验、由父节点或审查器答复的权限请求、`interrupt`、`retire` 以及 `Session v5` 归档。该替身严格依照真实 `agy acp --stdio`（1.5.20，macOS）对独立协议探测脚本（自建客户端 `tests/agy_acp_probe/steps.zsh`，非 graftling 驱动本体）的实际响应构造；目前尚未在真实 `agy acp` 上实跑过由 graftling 托管的子 Agent。在独立探测中，真实 `agy acp` 表现出以下行为：

- 对 `initialize` 返回 `loadSession: true`、无 `mcpCapabilities`，但依然会将传给 `session/new` 的 stdio MCP 服务器作为自身直接子进程拉起并注入指定环境变量（因此子通道可通过 graftling 的内核 PID 校验）；
- 在 `session/new` 中列出各模型（每个模型 ID 内含思考等级后缀），支持通过 `session/set_model` 切换模型，并单独提供 `thought_level` 选项调整思考等级；
- 在执行 shell 命令与调用 MCP 工具前均发送 `session/request_permission`（提供 `allow` 与 `deny` 选项）；启用 `--sandbox` 时先对命令本身询问一次并在沙盒内执行，若需脱离沙盒（`BypassSandbox`）则会再次发起询问；
- 收到 `session/cancel` 后在 0.01 秒内以 `cancelled` 结束当前轮次（即使当时正挂着待决的权限请求），并能在同一 Session 中继续接收下一轮提示词；
- 仅在 `session/prompt` 最终结果中报告 token 用量（输入与缓存读取互不重叠），流式更新事件中不报告模型名；
- 在新进程中执行 `session/load` 时会重放历史对话并正常接续。

`agy` 需要对其自身数据目录（`~/.gemini/antigravity-cli`）拥有写权限：若父宿主运行在未放行该目录的操作系统沙盒内，`session/new` 会被拒绝。

**启用方式**：将 `antigravity` 加入父宿主的子 Runtime 配置——在 Claude Code、Codex 或 Antigravity 宿主配置中写入 `runtimes` 下，在 Pi 或 DSH 宿主配置中则直接作为顶层 `antigravity` 键：

```json
"runtimes": {"antigravity": {"sandbox": true}}
```

可选键包括：`executable`（默认查找 `PATH` 上的 `agy`；`models` 与 `create` 的模型校验均访问同一 `agy`）、`model`（默认模型 ID）、`mode`（应用于该宿主下所有子 Agent 的 ACP 会话模式 ID：`agy` 1.5.20 提供 `default`、`accept-edits`、`auto` 与 `plan`）、`sandbox`（对应 `agy acp --sandbox`）以及 `add_dirs`（绝对目录路径列表，逐一展开为 `--add-dir`）。请先自行完成 `agy` 登录；graftling 不检查也不管理其登录状态。

**模型查询与选择**：对 `"runtime": "antigravity"` 调用 `models` 会拉起一个全新的临时 `agy acp` 查询当前登录态支持的模型（不发送提示词，因此不消耗模型配额；`agy` 可能会留下一条空 Session 记录）。`create` 严格运行你指定的 `model`，不匹配则直接报错；未指定时使用 `agy` 当前默认模型，并在 `status` 中显示为 `resolved_model`。`reasoning_effort` 用于设置 `agy` 的思考等级（`low`、`medium`、`high`、`xhigh`）。

**权限审批**：`agy` 的权限请求会挂起等待父节点处理：`requests` 原样展示每条请求（方法名为 `session/request_permission`，保留 `agy` 原始选项），`reply` 通过 `{"optionId": "allow"}`、`{"optionId": "deny"}` 或 `{"outcome": "cancelled"}` 作答。父节点每次仅批准单次请求（`allow_always` 选项会被拒绝）。`agy` 在每次调用 MCP 工具（包括子 Agent 自身的 `subagents` 调用）前同样会发起审批。当 `mode` 为 `"auto"` 且未配置审查器时，若请求仅针对该子 Agent 自身的受控宿主 MCP 服务器及其声明的工具（`subagents` 与该服务器上的额外宿主工具，兼容直接工具名 `mcp_<server>_<tool>` 与 `call_mcp_tool` 形态）、未脱离 `agy` 沙盒（非 `BypassSandbox`）且 `agy` 提供了可用放行选项，graftling 会在本地直接应答放行（优先 `allow_always`，否则 `allow_once`），不挂起也不通知父节点；该路径目前由单元测试与替身测试验证，尚未在真实 `agy acp` 会话中实测。其他 MCP 服务器、未声明工具、其他会话模式、无可用放行选项以及 `BypassSandbox` 请求仍一律等待父节点审批。若连接配置了审查器（reviewer），无论是否处于 `"auto"` 模式都会先询问审查器，但审查器至多只能单次放行常规请求，绝无权批准脱离 `agy` 沙盒运行（`BypassSandbox`）——越出沙盒的请求一律交由父节点亲自裁定。

**限制**：

- 在轮次运行期间发送的输入，会在当前轮次结束后再拉起下一轮（ACP 协议不支持向运行中的轮次流式追加用户输入）。
- `mode` 是作用于当前宿主下全部 Antigravity 子 Agent 的宿主级配置，无法在单次 `create` 中按子 Agent 单独指定。
- 若工作区装有 graftling 的 Antigravity 宿主插件且被子 Agent 的 `agy` 加载，该插件会识别出子进程的成员标记，不会在子进程内充当宿主。至于真实 `agy` 是否会向 `agy acp` 子进程加载其他工作区或用户级自定义项，以及 `--include-default-customizations` 的具体影响，尚未在真实 `agy` 上核验；graftling 不会传递该标志。
- 归档中的事件时间戳为 graftling 侧接收时间；归档记录的模型名即 graftling 所选定的模型（`agy` 的流式更新不返回模型名）。

<a id="plugin-contract"></a>
## 插件契约

graftling 遵循 Antigravity 官方文档（Plugins、Build plugins、Customization discovery、MCP、Lifecycle hooks 与 Settings）中定义的插件规范。macOS 上的 `agy` CLI 实测行为如下所述；2.0 桌面应用与 IDE 尚未实测：

- 工作区插件位于 `<project>/.agents/plugins/<plugin>/` 下，插件根目录包含 `plugin.json`、`mcp_config.json` 与 `hooks.json`（CLI、2.0 桌面应用与 IDE 共用该布局）。
- `plugin.json` 仅要求包含 `name`（kebab-case 短横线命名）。`mcp_config.json` 定义 `mcpServers.<key>`，包含 `command`、`args`、`cwd`、`env` 及按工具配置的 `tools.<name>.eager`。
- 插件服务器被命名为 `<plugin>_<server>`：eager 工具名为 `mcp_<server name>_<tool>`，lazy 工具则通过 `call_mcp_tool`（传入 `ServerName`、`ToolName`、`Arguments`）调用。
- `hooks.json` 将组名映射到各生命周期事件，单个文件内可并存多个钩子组。`PreToolUse` 与 `PostToolUse` 接受带工具名正则匹配器的 `{matcher, hooks}`；`SessionStart` 与 `Stop` 接受扁平处理器列表。每个处理器形如 `{type: "command", command, timeout}`，以插件根目录为工作目录通过 shell 执行。
- 钩子输入通过 `stdin` 传入：所有事件均提供 `artifactDirectoryPath`、`conversationId`、`cwd`、`hookEventName`、`lastUserInput`、`modelName`、`transcriptPath` 与 `workspacePaths`。工具事件额外附带 `stepIdx` 与 `toolCall`（`{args, id, name}`，其中 `agy` 会向 `args` 注入 `toolSummary`）；`PostToolUse` 额外附带 `error`（工具报错文本，成功时为空字符串）；`Stop` 额外附带 `continuationActive`、`error`、`executionNum`、`fullyIdle` 与 `terminationReason`——它在每一轮对话结束时都会运行（`terminationReason` 为 `NO_TOOL_CALL`），而非仅在会话退出时运行，且当原生子 Agent 仍在后台运行时，父对话的 `Stop` 会报告 `fullyIdle: false`。
- 钩子输出写往 `stdout`：`PreToolUse` 返回 `{decision, reason}`（文档规定 `allow` 交回用户策略裁定、`deny` 直接拦截、`ask` 弹窗询问用户、`force_ask` 强制弹窗且忽略既有放行缓存；钩子仅从受认证宿主转发这四个受控值，绝不转发 `auto_approve`）；`{}` 用于确认 `PostToolUse` 并放行 `Stop`；文档还规定非零退出码按默认放行（fail-open）处理。真实 `agy` CLI 会话中目前仅观测过 `allow` 与 `deny`；`ask` 与 `force_ask` 的透传当前由替身测试与单元测试验证，它们以及最后两项文档所述行为尚未在真实会话中观测。
- 在钩子环境中，唯一观测到的 `ANTIGRAVITY_*` 变量是 `ANTIGRAVITY_CONVERSATION_ID`；`ANTIGRAVITY_LS_ADDRESS`、`ANTIGRAVITY_CSRF_TOKEN`、`ANTIGRAVITY_AGENTAPI_EXE` 与 `ANTIGRAVITY_SOURCE_METADATA` 并未出现在那里。MCP 服务器自身的环境（宿主从中提取 `agentapi` 及相关变量用于[通知推送](#notices)）尚未被观测到；模型工具调用的环境（graftling 预期其中包含带 `tool` 字段的 `ANTIGRAVITY_SOURCE_METADATA`）也尚未被观测到。无论如何，子 Agent 都绝不会收到任何 `ANTIGRAVITY_*` 变量（[显式拒绝规则](#refusals)）。
- 根据 Antigravity 文档：Sidecar 在 `~/.gemini/config/sidecars/<id>/sidecar.json` 中声明 `command`、`args`、`restart_policy` 及可选的 `description`，在该文件夹下运行，并通过 `~/.gemini/config/config.json` 中的 `sidecars.<id>.enabled` 启用；钩子的 `injectSteps` 条目结构为 `{"systemMessage": {"systemMessage": <text>}}`。
- 在 macOS 标准沙盒内的真实 `agy` 会话中已实测确认：对话内 `run_command` 拉起的 shell 确系启动 MCP 服务器的同一主进程的后代；对工作区或 `/tmp` 内文件超过 `2^32` 字节偏移处加记录锁工作正常；真实的 `ANTIGRAVITY_AGENTAPI_EXE`（权限 `0755`，归当前用户所有，位于 Antigravity 应用数据目录下）可通过宿主的可执行文件安全校验；标准沙盒会拒绝运行符号链接指向工作区与系统目录之外的虚拟环境 `bin/python`，但允许 `/usr/bin/python3` 运行工作区内的纯标准库脚本；更早的检查也已确认标准沙盒禁止套接字但允许工作区或 `/tmp` 下的 `0600` FIFO。
- 尚未在真实运行中观测到的环节：Sidecar 进程本身的实际运行与注册（以及确认其派生自启动 MCP 服务器的进程）；使用扁平处理器列表的 `PreInvocation` 事件及指引信息实际送达模型；位于工作区与 `/tmp` 之外的数据根目录下的 FIFO；剔除调用方 `ANTIGRAVITY_CONVERSATION_ID` 与 `ANTIGRAVITY_SOURCE_METADATA` 后的 `send-message`。

<a id="troubleshooting"></a>
## 故障排查

- 报 `authority-denied` 并提及 `trustedWorkspaces`：当前会话中没有任何插件钩子到达宿主。请信任该工作区、启用插件并重新开启新对话（该提示也会在 `host.log` 中记录一次）。
- `PreToolUse` 因 `"not running"` 被拒绝：宿主未能启动；请查看 `antigravity-host.json` 同目录下的 `host.log` 定位原因。
- `PreToolUse` 因并非受服务对话而被拒绝：单个 `agy` 进程仅服务首个携带用户提示词的对话，原生子 Agent 及你自己新建的第二个对话均会被拒绝。请退出 `agy` 后在项目目录重新启动。
- `host-busy`：已有另一个宿主（Antigravity 或 Claude Code 宿主）占用了该项目的通道。请关闭另一个宿主，或为其中一个单独配置不同的 `root` 与 `channel_file`。
- 通知只能通过 `wait` 或下次调用结果收到：说明宿主尚未持有 `agentapi`。请检查 `host.log` 中是否有 `subagents-notice agentapi registered` 或 `handshake refused` 日志行，检查 `~/.gemini/config/config.json` 中对应 Sidecar 是否已启用，或在对话终端中手动运行一次 `register-agentapi --project <project>`。

<a id="windows"></a>
## Windows

`antigravity` 子 Agent 尚未在 Windows 上实跑，仅在 macOS 模拟 Windows 环境下校验过命令行拼接：`.cmd` 或 `.bat` 形式的 `agy` 启动器会通过 `cmd.exe` 携带 graftling 的固定参数运行。

Antigravity 父宿主本身也尚未在 Windows 上实测。生成的钩子命令已针对 `cmd.exe` 完成引号转义，服务器启动方式与 Windows 上的 Claude Code 宿主相同（直接拉起虚拟环境的底层基础解释器）。由于 Windows 上宿主无法跨进程读取其他进程的环境变量，仅靠钩子命令自身拦截来自模型工具调用的环境。此外 Windows 没有 FIFO 命名管道：`configuration` 不会生成 Sidecar，钩子不会注入注册提示，调用 `register-agentapi` 会直接返回 `unsupported-platform`。
