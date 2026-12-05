# 支持状态与限制

本页如实记录哪些能力已在真实 Runtime 上实跑观测、哪些目前仅由自动化测试覆盖，以及跨平台适用的已知限制。Windows 专属状态参见 [Windows 说明](windows.md)，整体概览参见 [README](../../README.zh-CN.md)。

<a id="what-works-today"></a>
## 当前验证矩阵

下文表格中，**真机实测（Real）** 表示已在运行真实 Runtime 的宿主机上实跑并观测到的行为；**仅测试（Tests）** 表示仅通过基于替身（stand-in）Runtime 的自动化测试验证——请将标为“仅测试”的条目视为尚未在真实宿主上实测。完整的 `Runtime × Runtime` 全排列真机实测尚未全部走完；所有标为**仅测试**的能力按设计预期均可工作，但尚未在真机运行中逐一观测。

| 能力项 | Claude Code 宿主 | Codex 宿主 | Pi 宿主 | DSH 宿主 |
| --- | --- | --- | --- | --- |
| 挂载为宿主 | 支持，通过 `configuration --write` 配置，`/agents-context` 可查看绑定状态（真机实测）。`graftling` 插件市场版插件：项目级作用域下 `claude -p` 已真机实测（`create`、`wait`）；交互模式尚未实测 | 支持，作为每次执行单条指令的无头父进程（`--resume` 可接续），真机实测 | 支持，作为 Pi 扩展。`-e` 加载已真机实测；`pi install` 尚未实测 | 支持，作为 DSH 插件。`--patch` 加载已真机实测；`dsh plugin add` 下的完整会话尚未实测 |
| `create`、`status`、`wait`、`send`、`interrupt`、`resume`、`retire` | 支持。真机实测：`create`、`wait`、`send`、`resume`。仅测试：`interrupt`、`retire` | 支持。真机实测：`create`、`wait`、`status`、`send`、`resume`。仅测试：`interrupt`、`retire` | 支持。真机实测：`create`、`status`、`wait`、`resume`。仅测试：`send`、`interrupt`、`retire` | 支持。真机实测：`create`、`wait`、`send`、`resume`。仅测试：`interrupt`、`retire` |
| 选择子 Agent Runtime | 默认支持 `claude`；`codex`、`dsh` 与 `pi` 需配置 `runtimes` 条目（否则报 `unsupported-runtime`） | 默认支持 `codex`；`claude`、`dsh` 与 `pi` 需配置 `runtimes` 条目（否则报 `unsupported-runtime`） | 默认支持 `pi` 与 `claude`，配置模型后支持 `dsh`；`codex` 需配置 `codex` 段（否则报 `invalid-config`） | 默认支持 `dsh` 与 `claude`；`codex` 需配置 `codex` 段（否则报 `invalid-config`）；`pi` 需配置 `pi` 段（否则报 `unsupported-runtime`） |
| 按子 Agent 指定模型或推理强度 | 支持。Codex 子 Agent 已真机实测：指定与默认一致的模型、以 `low` 推理强度覆盖默认值 | 支持。真机实测：Claude 子 Agent 的模型与推理强度、DSH 子 Agent 的推理强度 | 支持。真机实测：Claude 子 Agent 模型。仅测试：推理强度 | 支持。真机实测：Claude 子 Agent 模型。仅测试：推理强度 |
| 向父节点单次投递通知 | 主动推送进主 Session，或在下次调用结果中以 `main_notices` 附带返回。真机实测：下次结果附带返回。仅测试：主动推送 | 在父节点轮次中作为宿主事件投递；`--resume` 会投递暂存通知。真机实测 | 作为消息投递进 Pi Session，空闲时触发新一轮回复。真机实测：忙碌父节点。仅测试：空闲父节点及恢复后投递 | 通过 DSH 中继作为消息投递。真机实测：运行中的 Session。仅测试：停机暂存与恢复后投递 |
| 权限审批请求中继 | 每条请求发送一次通知，`wait` 提前返回，通过 `requests` 与 `reply` 作答。仅测试 | 机制相同（本宿主下为仅测试；真实 Codex 子 Agent 的拒绝曾通过 Python 接口送达测试父节点）。在 `auto_review` 下由 Codex 先自行裁定，仅拒绝或失败会送达父节点 | 机制相同。真机实测：Claude 子 Agent 的单次请求（通知可能在父节点作答之后才送达） | 机制相同。仅测试 |
| 审查插件（Review） | 通过连接的 `review` 字段支持全部四种 Runtime 的子 Agent。各适配器均已通过 Python 接口配合测试父节点完成真机实测；挂载在本宿主下：仅测试 | 同 Claude Code 宿主 | 同 Claude Code 宿主 | 同 Claude Code 宿主 |
| 会话归档（Archive） | 支持，需开启 `save_normalized_sessions`。仅测试 | 支持。真机实测：Codex 子 Agent | 支持。仅测试 | 支持。仅测试 |
| 跨其他 Runtime 启动子 Agent | 真机实测：Codex。仅测试：DSH、Pi | 真机实测：Claude、DSH。仅测试：Pi | 真机实测：Claude。仅测试：Codex、DSH | 真机实测：Claude。仅测试：Codex、Pi |
| 孙代 Agent 通知路由 | 在任意 Runtime 上均向担任孙代直接父节点的子 Agent 单次投递；该父级子 Agent 停止期间暂存通知。仅测试 | 同 Claude Code 宿主 | 同 Claude Code 宿主 | 同 Claude Code 宿主 |
| 宿主停机清理 | 在总计 10 秒上限内停止当前宿主进程运行的所有子 Agent，并暂存其结果供下次运行读取。真机实测：已确认停止。仅测试：未确认停止（`host.log` 记录 `stop-unconfirmed`），以及守护进程（watcher）在宿主被强杀后停止 DSH 子进程组并写入 `host.log` | 行为相同，输出到 `stderr` 及 `--output` 的 `stop_unconfirmed`。真机实测：已确认停止。仅测试：未确认停止 | 行为相同，输出到 `stderr` 且扩展停机处理函数会 reject。仅测试 | 行为相同，输出到 `stderr` 与 DSH 日志器。仅测试 |

上表不含 Windows 平台——Windows 上会直接拒绝创建 Claude 与 Pi 子 Agent；详见 [Windows 说明](windows.md)。

**Google Antigravity 宿主：自动化测试覆盖，外加 macOS 上的真实 `agy` CLI 会话实测。** 在真实 `agy` 会话中已实测验证：插件目录结构、工具命名、在拉起服务器的同一进程树下运行的钩子、工具调用、Claude 子 Agent、通知送达以及对原生子 Agent 的拦截拒绝。基于替身进程的自动化测试覆盖了：生成的插件文件、通过钩子完成调用关联、各类拒绝分支（尚无钩子到达、在 Antigravity 之外或从模型工具调用中运行钩子、Antigravity 原生子 Agent、受控子 Agent 尝试启动宿主、重复启动第二个宿主）、`main_notices` 及调用取消时退回通知、通过替身 `agentapi` 向空闲对话推送通知（多条合并、`wait` 优先、绝不向其他对话或停机中的宿主推送、任何推送失败均回退至 `main_notices`）、以真实 `agy` 同样的方式在无 `ANTIGRAVITY_*` 且无 `agentapi` 条件下启动宿主并通过替身托管 Sidecar 或 `register-agentapi` 经 `0600` FIFO 握手获取 `agentapi` 后立即推送积压通知、握手拒绝校验、在临时 Antigravity 配置目录中安装与卸载 Sidecar、确认没有任何普通文件写入 CSRF 令牌、强制拦截 `ANTIGRAVITY_*` 流入子进程，以及在无法导入 `graftling` 的环境中运行工作区插件的纯标准库注册脚本。macOS 上的真实交互式 `agy` CLI 会话已端到端跑通 `SessionStart` / `PreInvocation` 系统指引、标准沙盒内的 `register_agentapi.py` `0600` FIFO 握手以及空闲对话唤醒推送（`agy agentapi send-message`），全程无任何普通文件留存 CSRF 令牌；托管 Sidecar 的配置文件已在不启动 `agy` 的前提下于临时配置目录中完成校验。2.0 桌面应用与 IDE 共用相同的 CLI 插件契约，目前尚未在真机上实测（[Antigravity 指南](install/antigravity.md)）。

**Google Antigravity 子 Agent（`agy acp`）：仅测试（Tests only）。** 替身测试覆盖了 `create`、`models`、多轮对话、经由 `session/load` 的 `send` 与 `resume`、子 Agent 专属 MCP 通道及内核 PID 校验、由父节点或审查器答复的权限请求、`interrupt`、`retire` 以及 `Session v5` 归档；其中替身行为严格参照真实 `agy acp`（1.5.20，macOS）对独立协议探测脚本的实际响应构造。目前尚未在任何宿主下使用真实 `agy acp` 实跑过由 graftling 托管的 Antigravity 子 Agent（[Antigravity 作为子 Agent](install/antigravity.md#antigravity-as-a-child-agy-acp)）。

Pi 子 Agent 尚未在真实的父宿主下运行过：真实 Pi 子 Agent 仅通过 Python 接口配合测试父节点实跑过，且真实 Pi 子 Agent 调用 `ask_parent` 尚未实跑。

既往真机实测分别使用了 DSH `0.2.2-alpha.2`、Pi `1.4.0`、`codex-cli` 0.164.0 以及 Claude Code 2.1.312 与 2.1.314（各自对应当时的 graftling 构建版本）。针对当前最新版本的全量真机回归尚未执行——尤其是停机清理代码在真机停机实测之后的 0.2.2 与 0.2.4 版本中发生过修改。

<a id="known-limits"></a>
## 已知限制

- Antigravity 子 Agent 使用你本人的 `agy` 登录态运行官方 `agy acp`，目前仅经替身测试验证；`agy` 在执行每条 shell 命令与每次 MCP 工具调用（包括子 Agent 自身的 `subagents` 调用）前都会向父节点或审查器发起权限请求（[Antigravity 作为子 Agent](install/antigravity.md#antigravity-as-a-child-agy-acp)）。
- Antigravity 宿主仅服务于单次 `agy` 会话中的第一个对话。由于 `agy` 在同一进程内向原生子 Agent（`invoke_subagent`）传递与顶层对话相同的钩子输入且不带父会话标记，同一 `agy` 进程内的所有其他对话均会在 `PreToolUse` 阶段被拒绝——包括原生子 Agent 及你自己新建的对话。如需开启新对话，请退出 `agy` 并在项目目录中重新启动。宿主会绑定到首个携带用户提示词到达 `SessionStart` 或 `PreToolUse` 的对话（`agy` 可能在宿主就绪监听前触发 `SessionStart`，而子 Agent 钩子不携带用户提示词）。对于从模型工具调用中直接运行的钩子命令，仅在宿主能够读取调用方进程环境的平台上（macOS 与 Linux，不含 Apple 平台签名二进制）可由宿主侧直接拦截；在其他平台上仅靠钩子命令自身自检拒绝，无法识别事先主动清除了自身环境标记的工具调用（[调用身份如何校验](install/antigravity.md#how-a-call-is-verified)）。
- Antigravity 宿主只有在持有 `agentapi` 后才能通过 `agentapi send-message` 向空闲对话主动推送通知。真实 `agy` 启动服务器时不附带 `agentapi`，因此需由托管 Sidecar 或由对话执行一次 `register-agentapi` 来获取；这两者均尚未在真实会话中运行过，且 Sidecar 配置文件的字段以及请求对话执行命令的钩子返回结构均取自规格说明，而非 Antigravity 公开文档。在获取 `agentapi` 之前或推送失败时，通知通过 `wait`、`status` 或下一次 `subagents` 结果送达（[通知机制](install/antigravity.md#notices)）。
- 宿主会在任何沙盒之外直接运行由 Sidecar 或对话命令移交的 `agentapi`。虽然宿主会拒绝位于项目目录、数据根目录或临时目录内、同组或其他用户可写、或由宿主下属子进程移交的可执行文件，但同一 Antigravity 进程内任意对话中的模型命令仍可通过隐去对话 ID 完成注册，且同一操作系统用户名下任何未受沙盒约束的进程都可在握手请求流经 `0600` FIFO 的瞬间读取管道内容。宿主存活期间若令牌过期，Sidecar 不会覆盖更新已持有的可用配置，而再次运行 `register-agentapi` 则会覆盖刷新。若数据根目录设在工作区与 `/tmp` 之外，标准沙盒可能会拦截握手文件访问（[握手协议的局限](install/antigravity.md#limits-of-the-handshake)）。
- `create` 上的 `workspace` 仅将子 Agent 的工作目录收窄至调用方目录之内，本身并非独立沙盒；实际文件隔离取决于各 Runtime 自带沙盒是否跟随工作目录生效（[`PUBLIC_API.md`](../../PUBLIC_API.md) 第 2 节）。
- 原生 Session 在不同 Runtime 之间不可互换：子 Agent 只能在最初启动它的 Runtime 上接续运行。
- 环境变量过滤仅将子进程环境收窄至其所属连接的凭据，无法阻止模型读取磁盘上其有权限访问的文件（[子 Agent 环境变量规则](configuration.md#what-a-childs-environment-holds)）。
- 各宿主特有的限制详见对应指南末尾：[Claude Code](install/claude-code.md#limits)、[Codex](install/codex.md#limits)、[Pi](install/pi.md#limits) 与 [DSH](install/dsh.md#limits)。
- Windows 平台特有的限制见 [Windows 说明](windows.md#known-limits)。
