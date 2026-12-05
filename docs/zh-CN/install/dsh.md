# DSH 宿主

通过 DSH 插件将 DeepSeek Harness（DSH）主 Session 作为管理子 Agent 的父宿主运行（整体概览参见 [README](../../../README.zh-CN.md)）。

<a id="prerequisites"></a>
## 前置条件

- [uv](https://docs.astral.sh/uv/)（提供 Python 3.12 及以上版本）。
- 已完成登录或配置好 API 密钥的 DSH 0.2.0-rc.2 及以上版本。更旧的 DSH 版本或无法读取版本号的构建会被拒绝；源码对齐与真机实测使用的是 DSH `0.2.2-alpha.2`。
- `pnpm`：执行 `dsh plugin add` 时需要（该命令会在 profile 目录下调用 `pnpm`；单次 `--patch` 模式无需安装 `pnpm`）。
- 在 Windows 上，请遵循 [Windows 前置条件](../windows.md#prerequisites)，包括 `npm` 默认跳过安装脚本对 `pnpm` 的影响。DSH 0.2.2-rc.5 已在 Windows 真机上作为父宿主与子 Agent 实跑通过。

<a id="install-graftling"></a>
## 安装 graftling

按 [README](../../../README.zh-CN.md#install) 所述使用 uv 一次性安装 graftling，所有宿主共用同一份安装环境：

```sh
uv tool install --managed-python "git+https://github.com/LUOXIAO92/graftling.git"
AGENTS_PYTHON="$(uv tool dir)/graftling/bin/python"
```

`AGENTS_PYTHON` 只是供下文命令引用的临时 shell 变量，graftling 本身不会读取它。插件会自动定位所属安装环境的 Python，因此 `GRAFTLING_PYTHON` 为可选项（见[插件运行哪个 Python](#which-python-the-plugin-runs)）。

<a id="distribution-dsh-plugin-add"></a>
## 持久化接入：`dsh plugin add`

安装环境中的 `graftling/dsh/` 目录是一个名为 `graftling-dsh` 的 DSH 插件包。使用 DSH 自带的插件命令按需添加到各 profile 即可（未发布到公共市场）：

```sh
DSH_PACKAGE="$("$AGENTS_PYTHON" -c 'import graftling.dsh, pathlib; print(pathlib.Path(graftling.dsh.__file__).parent)')"
dsh plugin --profile headless add "$DSH_PACKAGE"
```

所有 profile 的添加方式完全一致：`headless`、`web`、`tui`、`acp` 或 `sdk`。DSH 会运行 `pnpm`，将对应 profile 的 `node_modules/graftling-dsh` 符号链接到 `$DSH_PACKAGE`（在配置中保存为 `"graftling-dsh": "link:<that directory>"`），不复制文件。

无需任何其他步骤：下一次启动的 Session 即会自动获得 `subagents` 工具，并将数据保存在项目的 `.agents-control` 目录下（见[数据根目录与配置](#data-root-and-configuration)）。

> 已在真机宿主机上实跑验证：在 DSH 0.2.2-rc.5 与 pnpm 12.21.0 环境下对已安装的 `graftling/dsh` 目录执行 `dsh plugin add`，成功将 `graftling-dsh` 注册为 `link:` 依赖。尚未真机实跑：从 uv 安装环境添加插件后完整跑通一次该 profile 的模型会话。

<a id="which-python-the-plugin-runs"></a>
### 插件运行哪个 Python

插件使用其所属安装环境自带的 Python 同时启动宿主与 `subagents` MCP 服务器——不触发编译或网络下载，也不会在 DSH 主目录下写入任何文件。

| 情形 | 解析行为 |
| --- | --- |
| 设置了 `GRAFTLING_PYTHON` | 直接按给定路径运行，不做前置校验 |
| 未设置，且插件从正式安装环境添加 | 使用该安装环境的 Python：插件真实路径为 `<installation>/lib/pythonX.Y/site-packages/graftling/dsh/`，依次尝试同安装前缀下的 `<installation>/bin/pythonX.Y`、`python3`、`python` |
| 未设置，且来自开发源码检出 | 当 `PATH` 上的 `python3`（其次 `python`）导入的正是该精确检出目录（即 editable 可编辑安装）时，使用该解释器 |
| 以上候选均无法导入插件同目录的 graftling | 拒绝启动（见[启动被拒绝时](#a-refused-start)），报错 `graftling-dsh: no Python that imports this graftling (...) was found; tried ...`，并附上 README 中的 `uv tool install` 命令（锁定当前插件版本标签）以及设置 `GRAFTLING_PYTHON` 的备选方案 |

只有当候选 Python 导入的 `graftling` 恰好来自插件自身所在目录时才算匹配，从而保证插件脚本与 Python 包始终处于同一安装版本。被单独拷贝脱离原安装环境的插件目录（例如直接从 Git URL 拷贝安装的副本）会因此被拦截拒绝。

在 Windows 上，对应安装路径为 `<installation>\Lib\site-packages\graftling\dsh\` 与 `<installation>\Scripts\python.exe`（其次同级 `python.exe`）。由于 Windows 虚拟环境的 `python.exe` 是一个会再派生一层子进程的启动器（launcher），插件会将 `__PYVENV_LAUNCHER__` 指向虚拟环境 Python 并直接拉起底层基础解释器——确保宿主与 MCP 服务器始终是 DSH `node` 进程的直接子进程，满足宿主的父子进程树校验要求（已在真机宿主机上验证通过）。

<a id="local-files---patch-for-one-invocation"></a>
## 单次运行接入：`--patch`

无需持久安装任何插件：编写一份指向该插件的补丁文件并在单次运行时传入即可：

```sh
cat > /absolute/agents-host.patch.yml <<EOF
- insert:
    - id: agents-host
      name: $DSH_PACKAGE/plugin.mjs
EOF
```

随后在下文的 `dsh` 启动命令中加上 `--patch /absolute/agents-host.patch.yml`。

在 Windows 上，`name` 必须填写插件的 `file:` URL 而非盘符路径：因为 DSH 插件加载器会将 `name` 作为 ES 模块说明符直接 `import`，Node 会把 `C:\...` 这类盘符路径误判为未知 URL 协议（`ERR_UNSUPPORTED_ESM_URL_SCHEME`），而加载器仅记录该错误日志并静默跳过该条目。可通过以下命令打印 `file:` URL：

```sh
"$AGENTS_PYTHON" -c 'import graftling.dsh, pathlib; print((pathlib.Path(graftling.dsh.__file__).parent / "plugin.mjs").as_uri())'
```

在 Windows 上，graftling 为 DSH 子 Agent 生成内部补丁行时正是采用这种方式。手写的 `--patch` 文件尚未在真实 Windows 宿主机上实跑；Windows 真机实测均使用 `dsh plugin add`。

<a id="data-root-and-configuration"></a>
## 数据根目录与配置

<a id="default-the-projects-agents-control"></a>
### 默认位置：项目的 `.agents-control`

当 `GRAFTLING_DSH_CONFIG` 与 `GRAFTLING_DATA_ROOT` 均未设置或为空时，每个主 Session 的宿主默认将数据保存在 `<project>/.agents-control` 下——与其他宿主在同一项目下的默认路径一致。目录不存在时会自动创建（仅创建 `.agents-control` 本身，上层项目目录必须已存在）。此时宿主不使用任何按 Runtime 定制的子配置，等价于显式配置 `{"root": "<project>/.agents-control"}`。

`<project>` 取 DSH 在创建 Session 时记录的会话工作目录：

- `headless` 与 TUI 模式：启动 `dsh` 时所在的当前目录。
- Web 界面模式：Session 所属的 Workspace 目录；不属于任何 Workspace 的 Session 则取启动 `dsh web` 时所在的目录。

> 推断结论（基于阅读 DSH 0.2.2-rc.5 源码）：上述工作目录取值规则。TUI 与 Web 界面尚未挂载本插件实跑验证。

若某个 Session 未记录工作目录，或记录的路径不是已存在的绝对目录，则不会为其分配宿主，且该 Session 启动直接失败（见[启动被拒绝时](#a-refused-start)），报错 `graftling-dsh: this DSH Session records no usable project directory (...)` 并提示通过 `GRAFTLING_DATA_ROOT` 或 `GRAFTLING_DSH_CONFIG` 修复。无法在项目目录下创建 `.agents-control` 时同样会以 `Cannot create the default data root ...` 拒绝启动。用户主目录不做特殊豁免：与在 `~` 下启动 Claude Code 一样，在 `~` 下启动的 DSH Session 会将数据保存在 `~/.agents-control`。

<a id="another-directory-graftling_data_root"></a>
### 改用其他目录：`GRAFTLING_DATA_ROOT`

将 `GRAFTLING_DATA_ROOT` 设为绝对目录路径，即可为当前 DSH 进程下的所有 Session 替换默认的 `<project>/.agents-control`。这是所有宿主（Claude Code、Codex、Pi 与 DSH）共用的单一环境变量，也是自定义数据根目录的首选方式：

```sh
export GRAFTLING_DATA_ROOT=/absolute/agents-data
```

目标目录不存在时会自动创建；若传入相对路径或目录无法创建，启动会报错中止并指明该变量名。由于 `GRAFTLING_DATA_ROOT` 仅指定目录路径，如需配置各子 Runtime 的专属参数仍须使用 [`GRAFTLING_DSH_CONFIG`](#explicit-configuration-graftling_dsh_config)（二者同时设置时后者优先）。子进程会照常继承该环境变量，但 DSH 子 Agent 同时持有 `GRAFTLING_CONNECTION`，其内部插件会保持静默不激活（见[停用插件](#turning-it-off)）。

<a id="sharing-agents-control-with-claude-code"></a>
### 与 Claude Code 共用 `.agents-control`

DSH 宿主与 [Claude Code 宿主](claude-code.md)可以共用同一个 `.agents-control` 目录，同时服务同一个项目：

- 每个主 Session 仅能看到自己创建的子 Agent（`status`、`wait` 与通知均按宿主隔离），看不到另一个宿主创建的子 Agent。
- Agent 记录按单节点加锁并原子替换，与多个 DSH Session 共用同一配置根目录的并发机制一致。
- DSH 宿主的通信端点位于 `live/dsh-host/` 下，绝不改写 Claude Code 的 `claude-host.json`、`host.log` 或 `live/channel.json`；Claude Code 的单项目单宿主检查也会忽略 DSH 宿主。
- 两个宿主都会读取同一份 `config.yml`。若其中声明了某一侧宿主缺少驱动或在本机无法运行的连接，该侧宿主启动时会报错中止（返回 `unsupported-runtime` 或 `runtime-unavailable` 并指明连接名）：Claude Code 宿主除非额外配置，默认仅支持 Claude 子 Agent；DSH 宿主默认启用 DSH、Claude 与 Codex 驱动，仅 Pi 需要额外配置 `pi` 段。因此在共用的 `config.yml` 中，请仅声明两侧宿主都能运行的连接，或为其中一侧单独指定独立的 `root`。
- 会话归档（`save_normalized_sessions`）按 Session ID 分目录存放，绝不会发生冲突。

若某个 Claude Code 项目的 `claude-host.json` 将 `root` 改到了其他路径，其数据会保存在新路径下，而 DSH 宿主不会读取 `claude-host.json`。若仍想共用数据目录，可为 DSH 将 `GRAFTLING_DATA_ROOT` 设为同一个 `root`（或将 `GRAFTLING_DSH_CONFIG` 指向具有相同 `root` 的配置文件）；为两侧同时设置相同的 `GRAFTLING_DATA_ROOT` 则无需任何 JSON 文件即可直接共用同一目录。

<a id="explicit-configuration-graftling_dsh_config"></a>
### 显式配置文件：`GRAFTLING_DSH_CONFIG`

当 `GRAFTLING_DSH_CONFIG` 指向某个配置文件时，该文件会统管当前 DSH 进程的所有 Session，忽略会话工作目录与 `GRAFTLING_DATA_ROOT`。需要配置各子 Runtime 专属参数时请使用此方式（[见下文](#children-on-other-runtimes)）。`/absolute/dsh-host.json` 最小示例：

```json
{"root": "/absolute/agents-data"}
```

允许的顶层键仅限：`root`（必填，绝对路径）、`dsh`、`claude`、`codex` 与 `pi`；出现任何其他键都会阻止启动。配置各子 Runtime 默认参数（[见下文](#children-on-other-runtimes)）必须使用该配置文件。

用于声明连接与预设的 `config.yml` 存放在数据根目录下；详见[配置指南](../configuration.md)。

<a id="turning-it-off"></a>
### 停用插件

执行 `dsh plugin --profile <profile> remove graftling-dsh` 即可从指定 profile 中移除插件（其他 profile 不受影响）。此外，当某个 DSH 进程本身就是受控子 Agent 时（环境中带有 `GRAFTLING_CONNECTION` 或 `DSH_AGENT_PACKAGE`），无论是否设置了 `GRAFTLING_DATA_ROOT` 或 `GRAFTLING_DSH_CONFIG`，插件都会自动保持静默不激活。Web 界面 Plugins 页面上的开关切换尚未实测。

<a id="start-it"></a>
## 启动

```sh
env -u DEEPSEEK_BASE_URL dsh --profile headless "Your task."
```

无需设置 `GRAFTLING_PYTHON`（见[插件运行哪个 Python](#which-python-the-plugin-runs)）。如需[改用其他数据目录](#another-directory-graftling_data_root)可加上 `GRAFTLING_DATA_ROOT=/absolute/agents-data`，如需使用[显式配置文件](#explicit-configuration-graftling_dsh_config)可加上 `GRAFTLING_DSH_CONFIG=/absolute/dsh-host.json`。`env -u` 仅影响当前主 Session 自身的服务端点（当 profile 未指定端点时 DSH 会读取 `DEEPSEEK_BASE_URL`）；DSH 子 Agent 本就会忽略该变量。

在同一目录下接续之前的 `headless` Session：

```sh
env -u DEEPSEEK_BASE_URL dsh --profile headless --session-id "<session id>" "Next task."
```

<a id="a-refused-start"></a>
### 启动被拒绝时

一旦宿主拒绝启动，整个 DSH Session 也会启动失败：要么宿主输出一行 `{"error": {"code", "message"}}`，要么插件在拉起宿主前直接拒绝，随后 DSH 的 `agent/created` 处理器带着该错误信息中止。由于插件安装后默认开启，找不到匹配的 Python 解释器、Session 缺少可用工作目录或无法创建 `.agents-control` 都会触发此中止。在 `headless` 模式下实测表现为：仅打印 `dsh: graftling-dsh: ...` 错误文本并以状态码 `1` 退出，任务本身不会运行。请按报错提示修复问题（或按[停用插件](#turning-it-off)从 profile 中移除插件）后再重新启动。TUI 与 Web 界面下的拒绝启动表现尚未实跑观测。

> 尚未在仅使用 uv 全新安装的干净环境上原样逐行重走一遍完整命令；早期真机验证已通过 `--patch` 针对真实 DSH 0.2.2-alpha.2 跑通同一宿主实现。

<a id="see-that-it-worked"></a>
## 验证运行正常

- 模型可通过名为 `graftling` 的 MCP 服务器调用 `subagents` 工具（显示为 `mcp__graftling__subagents`）。
- 让模型使用 `subagents` 工具（而非 DSH 原生子智能体）创建一个只回复单个词的 Claude 子 Agent，并在结束任务前调用 `wait` 等待其返回。
- Session 中会在按 Markdown 渲染的回复正文上方显示 `<agent> · completed`；下方的 DSH 原生卡片内包含供模型读取的 `[Graftling notice from <agent> · completed · execution <execution>]`、回复内容及一行 `Facts:` 摘要。
- 调用 `status` 可看到 `last_result.notification: delivered` 且 `state: standby`。

<a id="children-on-other-runtimes"></a>
## 跨其他 Runtime 启动子 Agent

`create` 的 `runtime` 字段用于选择目标驱动。`dsh` 与 `claude` 开箱即用，无需额外配置。DSH 子 Agent 默认使用 `deepseek-official` 提供商（除非其连接显式指定了 `opencode-go`、`openrouter` 等其他 DSH 支持的提供商及对应的 `api_key_env`），运行在自动生成的隔离 DSH 主目录中（除非连接声明了 `home`），并从环境变量读取密钥——详细规则及尚未实跑验证的分支见 [DSH 子 Agent 的提供商、主目录与密钥](../configuration.md#a-dsh-childs-provider-home-and-key)。下方配置文件示例展示了如何为各 Runtime 设置默认参数：

```json
{
  "root": "/absolute/agents-data",
  "dsh": {"sandbox": "workspace-write", "api_key_env": "DEEPSEEK_API_KEY"},
  "claude": {"model": "claude-sonnet-5-5"},
  "codex": {
    "adapter_request": {
      "arguments": ["codex"],
      "worktree_path": "/absolute/work",
      "session_parameters": {
        "cwd": "/absolute/work",
        "model": "your-codex-model",
        "developerInstructions": "",
        "config": {
          "default_permissions": "work",
          "permissions": {
            "work": {"extends": ":workspace", "filesystem": {":workspace_roots": {".": "write"}}}
          }
        }
      }
    }
  },
  "pi": {
    "executable": "/absolute/path/to/pi",
    "provider": "deepseek",
    "model": "deepseek-flash",
    "agent_dir": "/absolute/home/.pi/agent",
    "instructions": "",
    "worktree_access": "read",
    "api_key_env": "DEEPSEEK_API_KEY",
    "sandbox_python": "/absolute/pi-sandbox/venv/bin/python",
    "sandbox_path": "/absolute/pi-sandbox/srt/node_modules/.bin:/absolute/node/bin:/absolute/ripgrep/bin:/usr/bin:/bin:/usr/sbin:/sbin"
  }
}
```

- `dsh`：`sandbox` 默认为 `read-only`，`model` 默认继承父节点当前使用的模型。
- `claude`：支持 [Claude 宿主 `settings`](claude-code.md#minimal-configuration) 的全部配置键。子 Agent 默认只读访问，要求 Claude Code 2.1.299 及以上版本。
- `codex`：采用 [`graftling.codex.host --settings`](codex.md) 所读取的 JSON 格式。未配置该段时，创建 Codex 子 Agent 会以 `invalid-config` 失败。
- `pi`：完整的 Pi 子 Agent 请求模板；除 `api_key_env` 外上方所有字段均为必填，`worktree_path` 会自动设为宿主的工作目录。未配置该段时，创建 Pi 子 Agent 会以 `unsupported-runtime` 失败。需提前安装 [Pi 子 Agent 所需依赖](pi.md#what-a-pi-child-needs)，且数据根目录必须位于 Pi 子 Agent 工作目录之外。

在单次 `create` 中传入 `model` 可为单个子 Agent 覆盖默认模型。

> 尚未在本宿主下真机实测的子 Agent：Codex、DSH 与 Pi 子 Agent。Claude 子 Agent 已在真机宿主机上实跑验证。

<a id="upgrade"></a>
## 升级

1. 按 [README](../../../README.zh-CN.md#install) 升级 uv 安装（未锁标签时运行 `uv tool upgrade graftling`）。安装目录保持原位，因此 profile 中的符号链接仍然有效。
2. 对每个启用了插件的 profile 重新运行一次 `dsh plugin add "$DSH_PACKAGE"`，使 DSH 读取新版插件包的版本号与补丁定义（当 uv 升级了 Python 次版本号导致 `$DSH_PACKAGE` 路径变化时，此步骤为必需）。使用 `--patch` 模式时，更新补丁文件中的 `$DSH_PACKAGE` 路径即可。
3. 使用原有配置启动 DSH。重新打开原有 Session 会绑定新宿主，并将暂存的通知逐条单次投递。

> 尚未在真机宿主机上实跑：在已有旧版安装的 profile 上覆盖执行 `dsh plugin add`。

<a id="limits"></a>
## 限制

- 发往运行中父节点的通知会在当前模型回复或工具调用结束后，于父节点的下一步（next step）送达。
- `headless` 模式的 DSH 一旦自身任务进入空闲状态就会直接退出，不会自动等待后台运行中的 graftling 子 Agent，并会停止所有活跃子 Agent。若父节点需要在当次任务内拿到子 Agent 的回复，必须在结束前显式调用 `wait`；退出后才产生的通知会在下次恢复该 Session 时送达。
- DSH 进程或该 Session 停止期间，通知会暂存在本地而非丢弃；恢复 Session 后，除非父节点已提前通过 `status` 或 `wait` 读过，否则每条通知都会单次送达。
- 若某条通知恰好卡在 `headless` 运行器最后一次写入 Session 文件之后、进程正式退出之前的极短窗口内进入，可能虽已被标记为 `delivered` 却未能落盘写入 Session 文件（这是上游 DSH 的已知行为边界）。
- 宿主停机时任何未能确认停止的 Agent 都会在 `stderr` 的 `stop-unconfirmed` 行中点名列出，宿主以非零状态码退出，且插件会将该告警写入 DSH 日志器。Session 对话本身不会显示该信息；请在下次启动宿主后通过 `status` 检查子 Agent 状态。
- 本宿主上的 `subagents` 调用按顺序串行执行。
- DSH 驱动支持运行 `deepseek-official`，或在连接同时声明了提供商名与 `api_key_env` 时运行当前安装的 DSH 在其 pi-ai 目录中提供的其他提供商；缺少 `api_key_env` 或 DSH 不支持的提供商会被拒绝。由于非官方提供商的子进程环境内没有 `DEEPSEEK_API_KEY`，DSH 的网页搜索会失败，除非在连接的 `pass_env` 中显式补加该变量；网页抓取功能不受影响（见[配置指南](../configuration.md#a-dsh-childs-provider-home-and-key)）。
- 环境变量 `DEEPSEEK_BASE_URL` 与 `DEEPSEEK_SEARCH_BASE_URL` 不会影响 DSH 子 Agent 的路由；请在连接配置或 DSH 宿主设置中声明 `base_url`。当某个指向非官方源站的连接仍使用 `DEEPSEEK_API_KEY` 作为其密钥变量时，网页搜索也会发往该源站，且 DSH 的 Search and Fetch API 提供商会被禁用；若想在使用网关的同时保留官方网页搜索，请将网关密钥存入其他环境变量名。
- DSH 原生子智能体不会获得宿主绑定，也没有 `subagents` 工具。
