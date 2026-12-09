# Claude Code 宿主

将 Claude Code Session 作为管理子 Agent 的父宿主运行（整体概览参见 [README](../../../README.zh-CN.md)）。

<a id="prerequisites"></a>
## 前置条件

- [uv](https://docs.astral.sh/uv/)（提供 Python 3.12 及以上版本）。
- 已安装并登录的 Claude Code 2.1.299 及以上版本。启动 Claude 子 Agent 时会拒绝更早的版本；真机实测使用的是 2.1.312 与 2.1.314。
- 一个用于启动 Claude Code 的工作目录（无需是 Git 仓库）。
- 在 Windows 上，请先遵循 [Windows 前置条件](../windows.md#prerequisites)：Windows 上父宿主仅支持通过生成插件文件方式接入，且会拒绝创建 Claude 子 Agent。

<a id="install-graftling"></a>
## 安装 graftling

按 [README](../../../README.zh-CN.md#install) 所述使用 uv 一次性安装 graftling，所有宿主共用同一份安装环境：

```sh
uv tool install --managed-python "git+https://github.com/LUOXIAO92/graftling.git"
AGENTS_PYTHON="$(uv tool dir)/graftling/bin/python"
```

`AGENTS_PYTHON` 只是供下文命令引用的临时 shell 变量，graftling 本身不会读取它。插件市场版插件读取的是 `GRAFTLING_PYTHON`（见下文第 1 步，该方式下为必填项）。

<a id="distribution"></a>
## 接入方式对比

有两种方式可将 Claude Code 宿主挂载到上述安装环境（每个项目请仅选用其中一种）：

- **生成项目插件文件**：运行 `configuration --write`（见[生成插件文件](#generate-the-plugin-files)），向你的项目目录写入指向 `$AGENTS_PYTHON` 的 MCP 服务器配置与插件文件。其他宿主指南均默认以该方式为参照。
- **`graftling` 插件市场版插件**：见下文。由于插件市场目录直接随 graftling 安装包一并分发，插件与 Python 包来自同一安装位置，且在宿主首次启动前不会向项目目录写入任何文件。

本项目未发布到任何公共插件市场，源码仓库检出目录本身也不是插件市场——请务必从你本地安装环境的包目录中添加内置市场。

<a id="install-the-marketplace-plugin"></a>
## 安装插件市场版插件

原生 Windows 不支持该方式：插件服务器在 Windows 上无法启动，且会话启动时插件会在三处提示原生 Windows 不受支持并指引改用 `configuration --write`——包括对话记录（打印模式下为 `ui_log` 事件）、`/agents-context` 输出，以及 `.agents-control/host.log` 日志行（[Windows 限制](../windows.md#claude-code-hosts-only-through-generated-plugin-files)）。在 Windows 上请改用生成插件文件方式。

> 真机实测范围：目前仅在打印模式（`claude -p`）下完成真机实测——从本地检出目录添加市场、以项目级作用域（`project` scope）安装插件并在 shell 中导出 `GRAFTLING_PYTHON`：插件成功加载，其工具成功创建了 Claude 子 Agent，且 `wait` 正常返回执行完成；Python 缺失时会在 `host.log` 中记录并在 `claude mcp list` 中显示为失败服务器；同时挂载两种宿主方式的项目按预期返回 `host-busy` 拒绝。尚未真机实测：从 uv 安装环境添加市场、插件下的交互式 Claude Code（含 `/agents-context` 及其修复建议）以及将通知主动推送进 Session。尚未实跑：在 `settings.json` 的 `env` 中配置 `GRAFTLING_PYTHON`、用户级作用域（user scope）以及升级步骤。自动化测试已通过替身进程覆盖该宿主与模块。

1. 通过 `GRAFTLING_PYTHON` 将插件指向安装环境的 Python——既可在启动 Claude Code 的 shell 中导出，也可写入 `~/.claude/settings.json` 的 `env` 字段（可运行 `echo "$AGENTS_PYTHON"` 查看具体路径）：

   ```json
   {"env": {"GRAFTLING_PYTHON": "/absolute/home/.local/share/uv/tools/graftling/bin/python"}}
   ```

   由于 Claude Code 会将插件市场版插件复制到自身缓存目录中独立保存，插件无法自行反推你的 graftling 安装路径。未设置 `GRAFTLING_PYTHON` 时，插件会尝试查找 `PATH` 上的 `python3`（仅当开发检出版本直接安装在该 `python3` 中时才有效）；一旦设置了 `GRAFTLING_PYTHON`，就绝不会再回退尝试 `python3`。

2. 从你的安装目录添加内置插件市场并安装插件：

   ```sh
   claude plugin marketplace add "$("$AGENTS_PYTHON" -c 'import graftling, pathlib; print(pathlib.Path(graftling.__file__).parent)')"
   claude plugin install graftling@graftling --scope project
   ```

   `--scope project` 仅在当前项目的 `.claude/settings.json` 中启用插件。若使用默认的用户级作用域（user scope），你在任意目录下启动 Claude Code 都会自动拉起一个宿主并在当地生成 `.agents-control/` 目录。

3. 按[启动](#start-it)一节在项目目录中启动 Claude Code。该插件的 MCP 服务器名为 `subagents`，Claude Code 将其工具暴露为 `mcp__plugin_graftling_subagents__subagents`。

首次启动时，宿主会自动写入 `.agents-control/claude-host.json`——与 `configuration --write` 生成的文件格式完全一致：`cwd` 为 Claude Code 启动目录，`claude` 记录本机找到的全部 Claude Code 可执行文件（探测方式同[生成插件文件](#generate-the-plugin-files)；若已有值则保留），你手动添加的其他配置键均会跨重启保留。可按[最小配置](#minimal-configuration)一节进行编辑。

**自定义数据根目录**：若要将数据根目录存放在项目目录之外，请在 Claude Code 启动环境中将 `GRAFTLING_DATA_ROOT` 设为绝对路径——例如在 shell 中执行 `export GRAFTLING_DATA_ROOT=/abs/agents-data`，或写入 `.claude/settings.local.json` 的 `env` 中。Codex、Pi 与 DSH 宿主同样共用这一环境变量。设置后，插件宿主会将 `claude-host.json`、`host.log` 及所有其他状态统一保存在该目录下（其 `root` 与 `channel_file` 始终位于该目录内），不会在项目目录中创建 `.agents-control/`。传入相对路径或无法创建的路径会报错拒绝并指明该变量名。单个数据目录同一时刻只能服务一个运行中的 Claude Code 宿主，第二个会返回 `host-busy`。该环境变量不影响下文通过 `configuration --write` 生成的配置——后者继续读取其自身 `claude-host.json` 中的 `root`。子进程会继承 `GRAFTLING_DATA_ROOT`，但每个子进程都携带指向其归属宿主的 `GRAFTLING_CONNECTION`，因此子进程内的插件服务器会在写入任何文件前直接拒绝启动。

若插件找不到能够导入 `graftling` 的 Python 解释器，会在三处同步给出安装与配置指引：`/mcp` 将 `plugin:graftling:subagents` 标为失败并在错误输出中附上配置说明；`.agents-control/host.log` 末尾写入以 `graftling plugin: the subagents host did not start` 开头的日志；`/agents-context` 也会打印相同的修复指引，而非正常的 `graftling <version> at <python>`。

**同一项目混用两种接入方式**：若项目的 `.mcp.json` 已通过 `configuration --write` 启动了宿主，则由该宿主服务当前项目；插件市场版宿主会以 `host-busy` 拒绝启动，并在 `/mcp`、`host.log` 及每次插件工具调用中同时给出两种消解冲突的方法，同时插件钩子模块保持静默不激活。仅当 `GRAFTLING_CLAUDE_HOST_CONFIG` 指向当前项目（位于 Session 当前目录或祖先目录）的 `.agents-control/claude-host.json` 时，插件模块才会主动退让；从其他已配置项目继承来的环境变量值（例如在另一个 Claude Code 会话内打开的子 shell）会被忽略。每个项目请只保留一种接入方式：要么在该项目中运行 `claude plugin disable graftling@graftling --scope local`，要么移除 `.mcp.json` 中的 `graftling` 服务器、`.claude/settings.local.json` 中的两个 `GRAFTLING_CLAUDE_HOST_*` 条目以及 `.claude/skills/agents-claude-host/` 目录。

升级时，先按 [README](../../../README.zh-CN.md#install) 更新 uv 安装（未锁标签时运行 `uv tool upgrade graftling`），再依次执行 `claude plugin marketplace update graftling` 与 `claude plugin update graftling@graftling`，最后重新启动一个新的 Claude Code 进程。

<a id="generate-the-plugin-files"></a>
## 生成插件文件

```sh
PROJECT=/absolute/working-directory
"$AGENTS_PYTHON" -m graftling.claude.host configuration \
  --project "$PROJECT" --claude "$(command -v claude)" --write
```

`--claude` 指定宿主接受为其启动进程的 Claude Code 可执行文件；可重复传入以接受多个。省略 `--claude` 时，命令记录找到的全部可执行文件：`PATH` 上的 `claude`、`~/.local/bin/claude`，以及 macOS 上 Claude Desktop App 内置 Claude Code 的每个副本 `~/Library/Application Support/Claude/claude-code-fixed/<slot>/claude.app/Contents/MacOS/claude`。一个也找不到时命令停止并提示传入 `--claude`。一个可执行文件记录为字符串，多个记录为列表。Desktop App 更新将其 Claude Code 移到新的 `<slot>` 后无需重新配置：同一 `claude-code-fixed` 目录下其他槽位中的同一二进制会被接受。

不传 `--write` 时仅打印预览内容；传入 `--write` 时打印写入路径列表并创建以下文件：

| 项目内相对路径 | 用途说明 |
| --- | --- |
| `.mcp.json` | 使用安装环境的 Python（`$AGENTS_PYTHON`）配置 `graftling` MCP 服务器 |
| `.agents-control/claude-host.json` | 宿主配置文件 |
| `.claude/settings.local.json` | 写入两个 `env` 条目，将插件指向当前 Python 与宿主配置文件 |
| `.claude/skills/agents-claude-host/` | 插件目录，包含清单文件、钩子配置与 `host_context.mjs` |

在已配置项目上再次运行该命令，仅更新归该命令管理的字段：`graftling` 服务器的 `command` 与 `args`、两个 `env` 条目、宿主配置中的 `cwd` 与 `claude`，以及插件目录文件。其余所有内容原样保留——包括 `graftling` 服务器上的额外键（如自定义 `env`）、其他 MCP 服务器，以及宿主配置中的 `root`、`channel_file`、`settings` 与 `runtimes`。唯一的例外是指向 `graftling.claude.host` 的旧版 `agents` 服务器条目会被自动移除，以免模型看到两套重复工具（指向其他目标的 `agents` 服务器仍会保留）。不传 `--write` 预览时，输出同样会展示将予保留的既有 `root` 与 `channel_file` 值。

若你迁移了项目目录，原本位于旧目录内的 `root` 或 `channel_file` 路径会自动平移到新目录下的相同相对位置；原本位于旧目录之外的外部路径保持不变。

若已有 JSON 文件解析失败或顶层不是 JSON 对象，命令会报错指明该文件并直接中止，不写入任何内容；请先修复或删除问题文件。

<a id="minimal-configuration"></a>
## 最小配置

生成的默认配置文件已足以直接启动 Claude 子 Agent：

```json
{
  "root": "/absolute/working-directory/.agents-control",
  "cwd": "/absolute/working-directory",
  "claude": "/absolute/path/to/claude",
  "channel_file": "/absolute/working-directory/.agents-control/live/channel.json",
  "settings": {}
}
```

除非 `create` 调用时显式覆盖，`settings` 适用于该项目启动的所有 Claude 子 Agent。其中所有键均为可选：`model`（默认 `claude-opus-5-5`）、`reasoning_effort`、`runtime_home`、`instructions`、`read_paths`、`worktree_access`（默认 `write`）、`permission_mode`（默认 `auto`，可选 `default`）、`base_url` 以及 `api_key_env`（填写环境变量名，绝不填密钥值）。

在此处或 Claude 连接中设置 `base_url` 时必须同时指定 `api_key_env`；否则子 Agent 启动前会直接返回 `invalid-config` 失败退出——因为若不指定，Claude Code 会使用你个人的 Claude 凭据（环境变量、系统钥匙串或 `.credentials.json`）登录该自定义端点。指定 `api_key_env` 后，子进程仅凭该密钥连接 `base_url`，并在启动时屏蔽你的用户级、项目级与本地 Claude 设置文件，防止其中的 `env` 或 `apiKeyHelper` 混入其他凭据（见[带 `base_url` 的 Claude 连接](../configuration.md#claude-connections-with-base_url)）。未设置 `base_url` 时行为不变。

用于声明连接与预设的 `config.yml` 存放在数据根目录 `.agents-control/config.yml` 下；详见[配置指南](../configuration.md)。

<a id="start-it"></a>
## 启动

```sh
cd "$PROJECT"
claude
```

请直接运行配置中记录（`claude`）的 Claude Code，并在弹窗提示时批准 Claude Code 的目录信任与项目 MCP 服务器启用请求。务必从该精确项目根目录启动或恢复 Claude Code：在子目录中启动会被宿主拒绝，而在其他目录启动则不会加载该项目的 `.mcp.json`。

打印模式（`claude -p`）同样需要先完成目录信任。在未受信任的目录中，Claude Code 2.1.314 不会加载生成的项目插件，但 `graftling` MCP 服务器仍会连接并暴露工具——导致每次调用都因 `authority-denied` 失败。报错信息会明确指出 Claude Code 未加载 graftling 插件、说明项目插件仅在完成目录信任后才会加载并给出信任方法，同时在 `host.log` 中记录一次 `subagents-call refused: ...`。该行为已在 Claude Code 2.1.314 打印模式下实测确认：macOS 上目录受信任后生成的插件才正常加载；Windows Server 2022 上未信任目录内的每次调用均按上述方式失败，直至写入信任记录后恢复正常。上述实测在 Claude Code 的 `.claude.json` 中看到项目记录了 `hasTrustDialogAccepted`；交互式信任弹窗是否写入同一个键属于推断结论。

> 尚未在仅使用 uv 全新安装的干净环境上原样逐行重走一遍完整命令；早期真机验证已针对真实 Claude Code 跑通同一宿主实现。

<a id="see-that-it-worked"></a>
## 验证运行正常

- 在会话内输入 `/agents-context`，无需触发模型轮次即可打印当前 Session、`MCP subagents registered` 以及通知主动推送状态；`/mcp` 中列出 `graftling`，模型调用的工具名为 `mcp__graftling__subagents`。
- 让模型使用 `subagents` 工具（而非 Claude Code 自带的 Task 子智能体）创建一个只回复单个词的 Claude 子 Agent 并调用 `wait` 等待完成。返回结果应显示 `state: standby` 且 `last_result.outcome: completed`。
- 在 Claude Code 2.1.314 及以上版本中，对话界面会将模型发出的每条消息渲染为 `subagents → <child>`（正文按 Markdown 渲染），将子 Agent 的回复渲染为 `<child> · replied`；主动推送的通知会以粗体展示发送方与事件类型、以 Markdown 渲染正文，并附一行浅色事实摘要（执行轮次、结果状态、请求 ID 与 token 数）。更早版本则以 `graftling:` 前缀日志行展示相同交互。
- 退出会话后，`.agents-control/host.log` 末尾应记录 `subagents host recorded its children stopped.`。若缺少该行，说明宿主未能确认某个子进程已停止、在清理完成前被强杀，或更早的宿主启动的某个 Agent 仍有运行中的 Runtime（其上方的日志行会指明具体节点）。若宿主在挂有 DSH 子 Agent 时被强杀，DSH 守护进程会在至多约 15 秒后追加一行日志，报告该子进程组是否已被成功停止。

若每次 `subagents` 调用都返回 `host-unavailable`，说明宿主拒绝启动。`.agents-control/host.log` 中有一行单行 JSON 记录了具体原因；请搜索 `did not start`，修复问题后重启 Claude Code。

<a id="children-on-other-runtimes"></a>
## 跨其他 Runtime 启动子 Agent

在 `settings` 同级添加 `runtimes` 对象。未在此声明条目的非 Claude Runtime 在调用 `create` 时会返回 `unsupported-runtime`；所有条目均在宿主启动时完成校验。

```json
{
  "root": "/absolute/working-directory/.agents-control",
  "cwd": "/absolute/working-directory",
  "claude": "/absolute/path/to/claude",
  "channel_file": "/absolute/working-directory/.agents-control/live/channel.json",
  "settings": {},
  "runtimes": {
    "codex": {
      "adapter_request": {
        "arguments": ["codex"],
        "worktree_path": "/absolute/working-directory",
        "session_parameters": {
          "cwd": "/absolute/working-directory",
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
    "dsh": {"model": "deepseek-flash", "sandbox": "read-only", "api_key_env": "DEEPSEEK_API_KEY"}
  }
}
```

`codex` 采用 [`graftling.codex.host --settings`](codex.md) 所读取的 JSON 格式。`dsh` 必填 `model` 与 `sandbox`（`read-only` 或 `workspace-write`），且要求 DSH 0.2.0-rc.2 及以上版本。

启用 Pi 子 Agent 前，请先安装 [Pi 子 Agent 所需依赖](pi.md#what-a-pi-child-needs)。Pi 条目必填 `provider` 与 `model`，`executable` 默认查找宿主 `PATH` 上的 `pi`：

```json
{
  "root": "/absolute/agents-data",
  "cwd": "/absolute/working-directory",
  "claude": "/absolute/path/to/claude",
  "channel_file": "/absolute/working-directory/.agents-control/live/channel.json",
  "settings": {},
  "runtimes": {
    "pi": {
      "provider": "deepseek",
      "model": "deepseek-flash",
      "api_key_env": "DEEPSEEK_API_KEY",
      "sandbox_python": "/absolute/pi-sandbox/venv/bin/python",
      "sandbox_path": "/absolute/pi-sandbox/srt/node_modules/.bin:/absolute/node/bin:/absolute/ripgrep/bin:/usr/bin:/bin:/usr/sbin:/sbin"
    }
  }
}
```

**Pi 子 Agent 要求 `root` 位于项目目录之外**：由于 Pi 子 Agent 绝不能读取数据根目录，而其沙盒无法在可读目录内部单独屏蔽子目录，宿主启动时会以 `invalid-config` 拒绝位于项目内的 `root`。请如上所示将 `root` 设在项目目录之外，并将 `config.yml` 及既有的 `control/`、`native/`、`sessions/` 目录一并移至该处（`channel_file` 与 `host.log` 可继续留在项目目录内）。

> 尚未在本宿主下真机实测的子 Agent：Pi 与 DSH 子 Agent。Codex 子 Agent 已在真机宿主机上实跑验证。

<a id="upgrade"></a>
## 升级

1. 按 [README](../../../README.zh-CN.md#install) 升级 uv 安装（未锁标签时运行 `uv tool upgrade graftling`）。
2. 重新运行一次 `configuration --write`。**此步骤必不可少**：旧版本生成的插件文件不会确认消费通知，若不更新会导致已推送的通知在每次重启宿主进程时重复推送一次。
3. 启动新的 Claude Code 进程。

<a id="limits"></a>
## 限制

- 通知主动推送依赖提示词提交通道；在打印模式（`claude -p`）下，通知仅在下次 `subagents` 调用结果中通过 `main_notices` 附带返回。
- 宿主支持并发处理多个 `subagents` 请求，因此耗时较长的 `wait` 不会阻塞 Claude Code 在等待期间发出的后续调用。但在单轮回复内部，Claude Code 默认串行逐个执行工具调用，直至将长耗时调用转入后台（在 2.1.314 上实测最长约 120 秒；打印模式下无并发重叠）。被用户主动取消的调用不会收到响应。
- 两个参数完全相同的并发调用会共享同一个预登记关联，第二个调用会收到可重试的拒绝错误。
- graftling 未能确认停止的子进程仅记录在 `host.log` 中（因为此时 Session 已关闭）；请在下次启动宿主后通过 `status` 检查子 Agent 状态。若 Claude Code 提前强杀了宿主进程，子 Agent 在下一次宿主进程启动接管前可能一直停留在 `running` 状态且不发出通知。
- 每个项目同一时刻只能运行一个宿主实例；重复启动会与上述拒绝情形一样被拦截。
