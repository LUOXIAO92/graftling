# Windows 说明

graftling 支持在原生 Windows 上运行。所有真机实测均基于 Windows Server 2022 x64；其他 Windows 版本尚未实测（整体概览参见 [README](../../README.zh-CN.md)）。

| Runtime | 在 Windows 上作为父宿主 | 在 Windows 上作为子 Agent |
| --- | --- | --- |
| Claude Code | 支持，仅限 `configuration --write` 生成插件文件方式（不支持插件市场版插件） | 不支持：由于 Claude Code 在 Windows 上无操作系统级沙盒，`create` 会以 `unsupported-runtime` 失败 |
| Codex | 支持，通过 `graftling.codex.host` 运行 | 支持 |
| Pi | 支持，通过 Pi 扩展运行 | 不支持：由于 Pi 子 Agent 仅允许在 `srt` 沙盒内运行，而 `srt` 的 Windows 支持仍处于 alpha 阶段，`create` 会以 `unsupported-runtime` 失败 |
| DSH | 支持，通过 DSH 插件运行 | 支持 |
| Google Antigravity | 尚未实测（[Antigravity](install/antigravity.md#windows)） | 尚未实测：仅在 macOS 模拟 Windows 环境下校验过 `agy.cmd` 启动器的命令行拼接 |

真实 Windows 宿主机上已观测验证的组合：Claude Code（2.1.314）、Pi（1.4.0）与 DSH（0.2.2-rc.5）宿主各自成功创建了 DSH 子 Agent 并收回回复；Claude Code 宿主按预期拒绝了 Claude 子 Agent，Pi 宿主按预期拒绝了 Pi 子 Agent；Codex 父宿主通过其 MCP 工具成功创建了 Codex 子 Agent，且该子 Agent 的工具执行、停止与接管流程均实跑通过（Codex 0.172.0）。其余“父宿主 × 子 Runtime”组合尚未在 Windows 真机上实跑。

<a id="prerequisites"></a>
## 前置条件

- **开发者模式（Developer Mode）**（设置 > 系统 > 开发者选项）或管理员权限。每个 Runtime 的 Trace 记录条目都是指向其原生 Session 文件的符号链接（symlink）；若当前 Windows 账户无权创建符号链接，启动 Runtime 时会返回 `runtime-unavailable`：
  `"<Runtime> needs symbolic links, which this Windows account cannot create. Turn on Windows Developer Mode (Settings > System > For developers) and start again."`
- **uv**，并按 [README](../../README.zh-CN.md#install) 中的 `uv tool install --managed-python` 命令安装 graftling。真机实测是在 PowerShell 中使用 uv 自带的托管 CPython 执行该命令。在 Windows 上，安装环境的 Python 可执行文件位于 `<uv tool dir>\graftling` 下的 `Scripts\python.exe`（而非 `bin/python`）；文档各处提及 `$AGENTS_PYTHON` 时请替换为该路径。各指南中的 POSIX shell 示例命令未在 Windows 上原样逐行执行。
- **Git for Windows**。真机实测环境安装了 Git for Windows 2.47.1。Claude Code 官方安装指引推荐为其 shell 安装 Git for Windows，Pi 文档也说明其工具运行在 Git Bash 或 PowerShell 中；未安装 Git for Windows 的环境尚未实测。
- **Node.js**（供作为 npm 包分发的 Pi 与 DSH 使用；DSH 0.2.2-rc.5 要求 Node 24.9 及以上版本）。真机实测使用 Node 24.22.3 执行 `npm install -g`，默认跳过了全局包的安装脚本（提示 `npm warn install-scripts`）。这导致 `dsh plugin add` 所调用的 `pnpm` 必须先进入其包目录手动补跑一次被跳过的 `node install.js` 才能正常响应，而 DSH 本体在跳过安装脚本的情况下仍可直接运行。上述现象在安装了 pnpm 12.21.0、Pi 1.4.0 与 DSH 0.2.2-rc.5 的单台宿主机上观测到；其他 npm 版本与配置尚未测试。
- **交互式登录会话（Interactive logon session）**。在非交互式登录会话（如 OpenSSH 远程会话）下，Codex 的工具会初始化失败（[见下文](#codex-needs-an-interactive-logon)）。Claude Code、Pi 与 DSH 的真机实测同样是在交互式控制台会话中完成的；其他登录会话类型尚未测试。

<a id="per-host"></a>
## 各宿主注意事项

- **Claude Code**：请生成项目插件文件（[指南](install/claude-code.md#generate-the-plugin-files)），并确认通过项目的目录信任提示——打印模式（`claude -p`）同样需要该信任确认（[启动说明](install/claude-code.md#start-it)）。请勿使用插件市场版插件（[见下文](#claude-code-hosts-only-through-generated-plugin-files)）。
- **Codex**：在 Codex 内仅通过其 MCP 工具调用 graftling（[见下文](#codex-sandboxed-commands-cannot-reach-the-host)）。
- **Pi**：Pi 扩展可正常作为父宿主运行；Pi 子 Agent 会被拒绝。
- **DSH**：使用 `--patch` 时，请以 `file:` URL 格式引用插件路径（[指南](install/dsh.md#local-files---patch-for-one-invocation)）。在 Windows 上，插件会直接拉起虚拟环境的底层基础解释器（[插件运行哪个 Python](install/dsh.md#which-python-the-plugin-runs)）。
- **所有宿主通用**：请一律通过 MCP 工具调用 graftling；从 Runtime 的 shell 工具内执行命令调用会被拒绝（[见下文](#a-runtimes-shell-tool-cannot-call-graftling)）。

<a id="known-limits"></a>
## 已知限制

<a id="the-owner-connection-is-a-named-pipe"></a>
### 归属方通信通道采用命名管道（Named pipe）

在 Windows 上，宿主归属通道是一条仅允许宿主所属系统账户打开的命名管道（named pipe），且调用方也只会连接归属自身账户的管道——因此与 POSIX 平台一样，本机其他系统用户既无法访问该宿主，也无法伪造冒充宿主。至于同一账户下哪个进程有权发送请求，则依据其父进程链判定（对于宿主拉起的 Runtime，则依据该 Runtime 的进程树）。面对同一用户账户下蓄意构造的恶意进程，Windows 上的这一校验强度弱于 POSIX：Windows 允许进程在创建子进程时将任意可打开句柄的进程伪造指定为其父进程，且该子进程还会一并加入目标父进程的作业对象（Job Object）。若 Runtime 自带的沙盒禁止命令打开其他进程句柄，则可封堵这一缺口；无沙盒约束的 Runtime 则无法防御同账户下的父进程伪造。

<a id="codex-sandboxed-commands-cannot-reach-the-host"></a>
### Codex：沙盒内命令无法访问宿主管道

在 Codex 的 Windows 沙盒内运行的命令——无论来自 Codex 子 Agent 还是 Codex 父宿主的 shell 工具——均无法连接宿主归属管道。命名管道会以 WinError 5 拒绝访问，返回 `operation-failed`：`'The mapped Session owner did not acknowledge the operation: [WinError 5] Access is denied.'`。由于该拒绝发生在调用方自身的管道握手中，宿主侧甚至不会看到这条请求。因此在 Windows 上的 Codex 内部，请仅通过 MCP 工具使用 graftling：Codex 会在其工具沙盒之外启动 MCP 服务器，实测通过 MCP 创建子 Agent 完全正常，而 shell 命令则会失败。在 macOS 与 Linux 上从命令行直接调用 `subagents` 可行，但在 Codex 的 Windows 沙盒内不可行。该现象在 Codex 父宿主工具配合 `[windows] sandbox = "unelevated"` 配置下实测观测到；其他沙盒模式尚未测试。据推断，命名管道的访问控制检查拒绝了 Codex 受限沙盒令牌（restricted token）。

<a id="codex-needs-an-interactive-logon"></a>
### Codex 要求交互式登录会话

Codex 的工具沙盒依赖交互式登录会话。在 OpenSSH 等非交互式登录会话下，无论是否挂载 graftling，Codex 工具子进程都会在初始化阶段直接崩溃（退出码 `-1073741502`，即 `0xC0000142`）；而在交互式控制台会话中，相同的工具均可正常运行。该现象在 Windows Server 2022 上配合 Codex 0.172.0 与 `[windows] sandbox = "unelevated"` 实测观测到；其他沙盒模式、远程桌面（RDP）会话及其他版本尚未横向对比。据推断，受限沙盒令牌在非交互式会话的窗口站（Window Station）或桌面对象上初始化失败。

<a id="pi-is-a-host-only"></a>
### Pi 仅支持作为父宿主

在 Windows 上，Pi 只能作为父宿主运行，不能作为子 Agent：创建 Pi 子 Agent 会返回 `unsupported-runtime`，因为 Pi 子 Agent 强制要求运行在 `srt` 沙盒内，而 `srt` 对 Windows 的支持目前仍处于 alpha 阶段。

<a id="claude-code-hosts-only-through-generated-plugin-files"></a>
### Claude Code 仅支持通过生成的插件文件挂载为宿主

在原生 Windows 上，Claude Code 宿主仅能通过 `configuration --write` 工作，而创建 Claude 子 Agent 会因 Claude Code 在原生 Windows 上缺少操作系统沙盒而返回 `unsupported-runtime`（graftling 仅允许在系统沙盒内运行 Claude 子 Agent）。Windows 上不支持插件市场版插件：在 Claude Code 2.1.314 中，无论 `PATH` 中是否存在 `sh`，插件服务器都会在其 `sh` 启动脚本运行前直接失败。会话启动时，插件会在三处明确提示原生 Windows 不受支持并指引改用 `configuration --write`：对话记录（打印模式下为 `ui_log` 事件）、`/agents-context` 输出，以及 `host.log` 中的日志行（[`PUBLIC_API.md`](../../PUBLIC_API.md) 第 1.1 节）。

<a id="a-runtimes-shell-tool-cannot-call-graftling"></a>
### Runtime 的 shell 工具无法调用 graftling

由各 Runtime 的 shell 工具拉起的命令无法调用 graftling；请一律使用由 Runtime 主进程直接启动的 MCP 工具。实测从 Pi 的 bash 工具运行 `subagents` 返回 `authority-denied`；在 Claude Code 下从 Bash 工具脚本运行插件上下文步骤同样失败，报错明确指出该进程是由 Claude Code 会话下的子进程（附带具体 PID）而非 Claude Code 主进程直接派生的，在其中调用 `subagents` 也返回 `authority-denied`。上述行为已在 Claude Code 2.1.314 与 Pi 1.4.0 上实测确认；DSH 的 shell 工具尚未测试。同账户进程主动伪造父进程句柄的边界情形见上文[归属方通信通道采用命名管道](#the-owner-connection-is-a-named-pipe)。
