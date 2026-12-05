# Pi 宿主

通过 Pi 扩展将 Pi Session 作为管理子 Agent 的父宿主运行（整体概览参见 [README](../../../README.zh-CN.md)）。

<a id="prerequisites"></a>
## 前置条件

- [uv](https://docs.astral.sh/uv/)（提供 Python 3.12 及以上版本）。
- 已安装、选定模型并完成登录的 Pi。graftling 未强制最低版本门槛；源码对齐与真机实测使用的是 Pi `1.4.0`。
- 若要启动 Pi 子 Agent，还需额外准备[配套沙盒工具](#what-a-pi-child-needs)；在 Pi 宿主下启动 Claude、Codex 与 DSH 子 Agent 则不需要这些工具。
- 在 Windows 上，请遵循 [Windows 前置条件](../windows.md#prerequisites)。Pi 宿主可在 Windows 上正常运行（已在真机上使用 Pi 1.4.0 实测验证），但会拒绝创建 Pi 子 Agent。

<a id="install-graftling"></a>
## 安装 graftling

按 [README](../../../README.zh-CN.md#install) 所述使用 uv 一次性安装 graftling，所有宿主共用同一份安装环境：

```sh
uv tool install --managed-python "git+https://github.com/LUOXIAO92/graftling.git"
AGENTS_PYTHON="$(uv tool dir)/graftling/bin/python"
```

`AGENTS_PYTHON` 只是供下文命令引用的临时 shell 变量，graftling 本身不会读取它。扩展会自动定位所属安装环境的 Python，因此 `GRAFTLING_PYTHON` 为可选项（见下文“使用哪个 Python”）。

<a id="distribution-pi-install"></a>
## 持久化接入：`pi install`

安装环境中的 `graftling/pi/` 目录是一个标准 Pi 扩展包。使用 Pi 自带的包管理命令安装后，Pi 会直接从该目录加载扩展并调用同一安装环境的 Python，使扩展脚本与 Python 包始终保持同步（未发布到公共市场）：

```sh
PI_PACKAGE="$("$AGENTS_PYTHON" -c 'import graftling.pi, pathlib; print(pathlib.Path(graftling.pi.__file__).parent)')"
pi install "$PI_PACKAGE"       # for you; add -l for this project only
```

`pi install -l` 仅写入当前项目的 `.pi/settings.json`；项目获得信任后 Pi 即会自动加载该声明（单次临时信任可传入 `--approve`）。

> 沙盒实测记录：在隔离 `PI_CODING_AGENT_DIR` 且无模型登录的沙盒内使用 Pi 1.4.0，对 wheel 安装包中的该目录执行 `pi install -l` 并启动 Session，成功拉起并服务了 `<project>/.agents-control/live/pi-host`。尚未实跑：`pi install` 后调用 `subagents` 工具完成完整模型轮次，以及不带 `-l` 的全局 `pi install`。

<a id="local-files--e-for-one-invocation"></a>
## 单次运行接入：`-e`

不向本地写入任何安装配置，仅在单次启动时临时加载扩展：

```sh
pi -e "$PI_PACKAGE/extension.mjs"
```

<a id="data-root-and-configuration"></a>
## 数据根目录与配置

既未传入命令行配置标志、也未设置 `GRAFTLING_DATA_ROOT` 时，数据根目录默认为 `<project>/.agents-control`（不存在时自动创建）。其中 `<project>` 为当前 Session 的工作目录（`ctx.cwd`），在 Pi 1.4.0 中始终等于启动 `pi` 时所在的目录（Pi 无命令行选项修改该目录）。Claude Code、Codex 与 DSH 宿主同样使用这一默认路径，因此同一项目下的所有宿主默认共用同一个数据根目录，同时每个主 Session 仅能看到自己创建的子 Agent。

将 `GRAFTLING_DATA_ROOT` 设为绝对目录路径即可替换 `<project>/.agents-control`。这是所有宿主共用的环境变量，也是自定义数据根目录的首选方式：

```sh
export GRAFTLING_DATA_ROOT=/absolute/agents-data
```

目标目录不存在时会自动创建；传入相对路径或无法创建的路径会中止启动并指明该变量名。由于 `GRAFTLING_DATA_ROOT` 仅指定目录路径，如需按 Runtime 配置子 Agent 默认参数仍须使用 `--agents-config`（二者同时提供时后者优先）。

**启动 Pi 子 Agent 的额外要求**：在默认数据根目录下创建 Pi 子 Agent 会被直接拒绝，因为默认根目录位于可读的项目目录内部（报错 `Pi cannot deny reading <project>/.agents-control inside the readable <project>`）。Claude、Codex 与 DSH 子 Agent 不会因此被拒绝（该场景下已在真机宿主机上验证过 DSH 子 Agent）。若要启用 Pi 子 Agent，请务必完成以下两步：

- 通过 `GRAFTLING_DATA_ROOT` 或 `--agents-config` 将数据根目录设在项目目录之外；
- 安装 [Pi 子 Agent 所需依赖](#what-a-pi-child-needs)（`agent-sandbox`、`srt`、`node`、`rg`）。

若既未指定数据目录配置，且 Session 的工作目录又不是已存在的绝对目录，该 Session 将不会获得 `subagents` 工具。数据根目录创建失败同样会阻止宿主启动，报错中会同时指明 `GRAFTLING_DATA_ROOT` 与 `--agents-config`。

在受 DSH 托管的上下文中（设置了 `DSH_SESSION_ID` 或 `DSH_AGENT_SOURCE`），若未显式传入 `--agents-config`，无论是否设置 `GRAFTLING_DATA_ROOT`，扩展均保持静默不激活。在由 `subagents` 宿主派生的 Pi 子 Agent 内部（设置了 `GRAFTLING_CONNECTION`），扩展会接入归属宿主的连接并忽略继承来的 `GRAFTLING_DATA_ROOT`，绝不会自行启动新宿主。

**原生子智能体不会启动宿主**：Pi 原生子智能体不是 Main。凡是满足 `PI_SUBAGENT_CHILD=1`（由 `pi-subagents` 设置）、`PI_SUBAGENT_DEPTH` 大于 0（由 `pi-subagent` 设置），或当前 Session 没有持久化会话文件（即 `pi --no-session`，Pi 内置子智能体示例采用该模式）时，无论是否传入 `--agents-config` 或 `GRAFTLING_DATA_ROOT`，扩展均不启动宿主、不创建数据根目录，也不报任何错误——只有发起它的顶层主 Session 拥有 `subagents` 工具。

这同样适用于你手动运行 `pi --no-session` 的情形：无会话文件的 Session 不会获得 `subagents` 工具。使用 graftling 请按默认方式（带持久化 Session 文件）启动 `pi`。

如需使用显式配置文件，请传入 `--agents-config <file>`。

<a id="minimal-explicit-configuration"></a>
### 最小显式配置文件

`/absolute/pi-host.json` 示例：

```json
{"root": "/absolute/agents-data"}
```

允许的顶层键仅限：`root`（必填，绝对路径）、`pi`、`claude`、`codex` 与 `dsh`；出现任何其他键都会中止启动。

用于声明连接与预设的 `config.yml` 存放在 `root` 目录下；详见[配置指南](../configuration.md)。

<a id="start-it"></a>
## 启动

```sh
pi                                          # data root <project>/.agents-control
GRAFTLING_DATA_ROOT=/absolute/agents-data pi   # another directory
pi --agents-config /absolute/pi-host.json   # an explicit configuration
```

若此前未执行过 `pi install`，请在命令后加上 `-e "$PI_PACKAGE/extension.mjs"`。

**使用哪个 Python**：若设置了环境变量 `GRAFTLING_PYTHON`，则直接使用其指定的含 `graftling` 的 Python 解释器；否则扩展会自动查找加载它的那个安装环境自带的 Python：

- 首先查找扩展所在 `site-packages` 同安装前缀下的解释器（`<prefix>/lib/pythonX.Y/site-packages/graftling/pi/` 依次映射到 `<prefix>/bin/pythonX.Y`、`python3`、`python`）；
- 其次查找 `PATH` 上的 `python3` 与 `python`（覆盖源码检出目录的 editable 可编辑安装）。

只有当运行 `python -I`（无需联网）能够从该扩展所在的同一目录成功导入 `graftling` 时，候选解释器才会被采纳；若均不匹配，宿主启动会中止并报错提示设置 `GRAFTLING_PYTHON`。

启动被拒绝时，Pi 会显示 `Extension error (<path>/extension.mjs): <message>`，若系宿主侧拒绝还会附带一行 `{"error": {"code", "message"}}`。在 Pi 1.4.0 中，此时 Session 仍会正常打开并处理提示词，只是不具备 `subagents` 工具。

**停用方式**：可直接通过包管理或启动参数开关：

- 项目级安装执行 `pi remove -l "$PI_PACKAGE"`（未信任项目需加 `--approve`），全局个人安装执行 `pi remove "$PI_PACKAGE"`；
- 单次启动禁用传入 `pi --no-extensions`；
- 也可通过 `pi config` 禁用该扩展（尚未实跑验证）。

没有任何环境变量会关闭默认宿主。沙盒实测确认：执行 `pi remove -l --approve` 后或携带 `--no-extensions` 启动 Pi 时，不会创建 `.agents-control` 目录。

> 沙盒内 wheel 安装实测记录（Pi 1.4.0，隔离 `PI_CODING_AGENT_DIR`，无模型登录），不传任何标志也不设环境变量：
>
> - 启动后自动定位到配套 Python 并成功服务 `<project>/.agents-control/live/pi-host`；
> - 单独拷贝脱离解释器的扩展包目录按预期报出 `GRAFTLING_PYTHON` 错误；
> - 同时传入 `--agents-config` 与 `GRAFTLING_PYTHON` 时正常服务所配置的显式根目录。
>
> 尚未实跑：以这种零参数默认安装方式跑通创建子 Agent 的真实模型轮次。

<a id="see-that-it-worked"></a>
## 验证运行正常

- 模型可通过名为 `graftling` 的 MCP 服务器调用 `subagents` 工具（显示为 `mcp__graftling__subagents`）。
- 让模型使用 `subagents` 工具创建一个只回复单个词的 Claude 子 Agent。Pi Session 中会出现标题为 `[subagents notice from <agent> · completed · execution <execution>]` 的通知消息。
- 随后调用 `status` 可看到 `last_result.notification: delivered`，且 `last_message` 中仍保留该子 Agent 的回复内容。

打印模式（print mode）同样可用，不过无 UI 界面的 Session 只有在轮次启动后才会投递暂存的通知。

<a id="children-on-other-runtimes"></a>
## 跨其他 Runtime 启动子 Agent

`create` 的 `runtime` 字段用于选择驱动：`claude` 无需额外设置，`pi` 子 Agent 需要配置沙盒路径，`dsh` 则必须指定默认模型。下方示例展示了如何为各 Runtime 配置默认值：

```json
{
  "root": "/absolute/agents-data",
  "claude": {"model": "claude-sonnet-5-5"},
  "dsh": {"model": "deepseek-flash", "api_key_env": "DEEPSEEK_API_KEY"},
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
    "sandbox_python": "/absolute/pi-sandbox/venv/bin/python",
    "sandbox_path": "/absolute/pi-sandbox/srt/node_modules/.bin:/absolute/node/bin:/absolute/ripgrep/bin:/usr/bin:/bin:/usr/sbin:/sbin"
  }
}
```

- `claude`：支持 [Claude 宿主 `settings`](claude-code.md#minimal-configuration) 的全部配置键。子 Agent 默认只读访问，要求 Claude Code 2.1.299 及以上版本。
- `dsh`：必填 `model`。子 Agent 默认使用 `read-only` 沙盒，要求 DSH 0.2.0-rc.2 及以上版本。
- `codex`：采用 [`graftling.codex.host --settings`](codex.md) 所读取的 JSON 格式。未配置该段时，创建 Codex 子 Agent 会以 `invalid-config` 失败。
- `pi`：覆盖 Pi 子 Agent 的默认项（不传时子 Agent 默认继承父节点的提供商、模型与 `pi` 可执行文件）。同时接受 `sandbox_python`（安装了 `agent_sandbox` 的 Python）与 `sandbox_path`（必须能找到 `srt`、`node` 与 `rg`；见 [Pi 子 Agent 所需依赖](#what-a-pi-child-needs)）。子 Agent 默认使用 `worktree_access: read`。数据根目录必须位于 Pi 子 Agent 工作目录之外，因此请将 `root` 设在你启动 Pi 的目录之外。

在单次 `create` 中传入 `model` 可为单个子 Agent 覆盖默认模型。

> 尚未在本宿主下真机实测的子 Agent：Codex、DSH 与 Pi 子 Agent。Claude 子 Agent 已在真机宿主机上实跑验证。

<a id="what-a-pi-child-needs"></a>
## Pi 子 Agent 所需依赖

无论挂载在哪个父宿主下，Pi 子 Agent 始终强制运行在原生沙盒内，因此宿主机除安装 Pi 本体外还必须提供以下四项工具（安装 graftling 不会自动安装它们）：

| 必需组件 | 获取来源 |
| --- | --- |
| 可导入 `agent_sandbox` 的 Python（配置给 `sandbox_python`） | `https://github.com/anonx3247/agent-sandbox.git` 仓库提交 `705d8801356e758819dfbbe4fba7022fe96475f8`（`agent-sandbox` 0.1.0） |
| 子进程 `PATH` 中的 `srt`（配置给 `sandbox_path`） | npm 包 `@anthropic-ai/sandbox-runtime` 0.0.49 |
| 子进程 `PATH` 中的 `node` | Node.js |
| 子进程 `PATH` 中的 `rg` | ripgrep（缺少 `rg` 时 `srt` 会拒绝启动） |

```sh
PI_SANDBOX=/absolute/pi-sandbox
python3 -m venv "$PI_SANDBOX/venv"
"$PI_SANDBOX/venv/bin/python" -m pip install \
  "git+https://github.com/anonx3247/agent-sandbox.git@705d8801356e758819dfbbe4fba7022fe96475f8"
npm --prefix "$PI_SANDBOX/srt" install --ignore-scripts --save-exact \
  @anthropic-ai/sandbox-runtime@0.0.49
```

安装后将 `sandbox_python` 指向 `$PI_SANDBOX/venv/bin/python`，并将 `sandbox_path` 设为由 `$PI_SANDBOX/srt/node_modules/.bin`、`node` 与 `rg` 所在目录以及 `/usr/bin:/bin:/usr/sbin:/sbin` 拼接而成的绝对路径列表（所有路径均须为绝对路径）。请在对应父宿主的 Pi 配置段中填入这两项：[Claude Code](claude-code.md#children-on-other-runtimes)、[Codex](codex.md#children-on-other-runtimes)、[DSH](dsh.md#children-on-other-runtimes) 及本页上文的 [`pi` 配置段](#children-on-other-runtimes)。

缺少上述依赖时的报错时机因父宿主而异：

- **Claude Code 与 Codex 宿主**会在宿主启动阶段校验 `runtimes.pi`：若 `sandbox_python` 无法运行或无法导入 `agent_sandbox`，或子进程 `PATH` 中找不到 `srt` / `node`，宿主启动会直接以 `runtime-unavailable` 中止，并指明需要修复的配置项。
- **Pi 与 DSH 宿主**不在宿主启动时预检这些依赖：宿主照常启动，待实际创建 Pi 子 Agent 时子进程启动失败，`create` 返回 `last_result.outcome: failed` 并在错误信息中说明原因。

`rg` 同样不在 Claude Code 与 Codex 的启动预检范围内：缺少 `rg` 时，在所有宿主上均表现为子 Agent 自身启动失败。

此外，由于 Pi 子 Agent 绝不能读取 graftling 数据根目录，数据根目录必须设在 Pi 子 Agent 工作目录之外；具体配法见对应父宿主指南。

在 Windows 上，创建 Pi 子 Agent 会被直接拒绝（见 [Windows 说明](../windows.md#pi-is-a-host-only)）。

> 尚未在真机宿主机上原样逐字跑过上方这组安装命令；真机实测使用的是指向相同两个固定源码版本的等价安装环境。

<a id="upgrade"></a>
## 升级

1. 按 [README](../../../README.zh-CN.md#install) 升级 uv 安装（未锁标签时运行 `uv tool upgrade graftling`），安装目录保持原位。
2. 若此前使用了 `pi install`，请对同一 `$PI_PACKAGE` 重新运行一次 `pi install` 以使 Pi 加载新版扩展（仅当 uv 切换了 Python 次版本号时该目录路径才会变化）。若使用 `-e` 单次加载则无需额外操作。
3. 使用相同配置重新启动 Pi。恢复同一个 Session 会绑定新宿主，并将暂存的通知一并投递。

> 尚未在真机宿主机上实跑：在已有旧版安装之上覆盖运行 `pi install`。

<a id="limits"></a>
## 限制

- 在 Pi 父节点轮次执行中途发出的通知，会等到当前轮次结束后才投递。因此，某条权限请求的通知有可能在父节点已经作答该请求之后才姗姗来迟，白白多消耗一轮模型调用（在真机实测中曾观测到一次）。
- 触发 `session_shutdown`（退出、重载、新建、恢复或分叉会话）时，宿主会在总计 10 秒上限内停止所有子 Agent。任何未能确认停止的 Agent 都会在 `stderr` 的 `stop-unconfirmed` 行中点名列出，宿主以非零状态码退出，且扩展的停机处理函数会带着该文本 reject。
- 暂存的通知严格归属原 Session；新建或分叉（fork）出的 Session 不会继承这些通知。
- 本宿主上的 `subagents` 调用按顺序串行执行。
- Pi 连接不支持配置 `base_url`：如需自定义端点，请在该连接主目录内的 Pi 自有 `models.json` 中将其声明为一个独立 provider。
- 连接主目录内安装的第三方 Pi 扩展有能力在审查通过之后篡改工具调用入参，且该目录下名为 `graftling` 的 `mcp.json` 服务器会与审查豁免列表重名——是否信任该连接主目录由你自己决定。
