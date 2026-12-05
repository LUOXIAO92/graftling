# Codex 宿主

将 Codex Session 作为管理子 Agent 的父宿主运行（整体概览参见 [README](../../../README.zh-CN.md)）。

<a id="prerequisites"></a>
## 前置条件

- [uv](https://docs.astral.sh/uv/)（提供 Python 3.12 及以上版本）。
- 已安装并登录的 Codex。graftling 未设最低版本门槛；真机实测使用的是 `codex-cli` 0.164.0，下文部分行为描述对应于该版本。
- 在 Windows 上，请遵循 [Windows 前置条件](../windows.md#prerequisites)：Codex 的工具要求在交互式登录会话中运行，且在 Codex 内部只能通过其 MCP 工具访问 graftling（[Windows 限制](../windows.md#known-limits)；基于 Codex 0.172.0 实测）。

<a id="install-graftling"></a>
## 安装 graftling

按 [README](../../../README.zh-CN.md#install) 所述使用 uv 一次性安装 graftling，所有宿主共用同一份安装环境：

```sh
uv tool install --managed-python "git+https://github.com/LUOXIAO92/graftling.git"
AGENTS_PYTHON="$(uv tool dir)/graftling/bin/python"
```

`AGENTS_PYTHON` 只是供下文命令引用的临时 shell 变量，graftling 本身不会读取它，无需写入长期环境变量配置。

<a id="distribution"></a>
## 运行形态

Codex 没有插件机制，也无需向 Codex 安装任何文件。该宿主直接由安装环境提供的一条命令启动（`"$AGENTS_PYTHON" -m graftling.codex.host`）：它会自行拉起独立的 Codex 服务与单个父 Session，并为该 Session 注册 `subagents` 工具（`mcp__graftling__subagents`）。

因此，它**无法**挂载到你已在终端或桌面应用中打开的交互式 Codex 会话上，运行期间你也无法实时与父节点对话：每次调用接收一条指令，后续指令通过 `--resume` 接续传入。

<a id="local-files"></a>
## 本地文件与数据目录

不会向你的项目目录生成任何插件文件——你只需自行编写一份设置文件。宿主将运行数据保存在数据根目录下：若传入 `--directory` 则使用该路径；否则若设置了跨宿主通用的环境变量 `GRAFTLING_DATA_ROOT` 则使用该变量值；均未设置时使用 `<Session cwd>/.agents-control`（其中 `Session cwd` 取自 `adapter_request.session_parameters.cwd`），与同一项目下 Claude Code、Pi 和 DSH 宿主的默认目录保持一致。宿主仅会自动创建数据根目录这一层；若 `Session cwd` 不存在、是相对路径、不是目录，或 `GRAFTLING_DATA_ROOT` 是相对路径，启动均会报错拒绝并指明 `--directory` 与该变量名。

<a id="minimal-configuration"></a>
## 最小配置

新建 `native-settings.json`，填写你的模型名称与工作目录绝对路径：

```json
{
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
}
```

`session_parameters.config` 中还可配置 Codex 原生的提供商、推理强度与网络选项。顶层可选的 `connection` 对象支持设置 `runtime_home`、`base_url` 或 `api_key_env`（填写环境变量名，绝不填密钥值）。除非设置中另行指定了审查器，否则默认由 Codex 自身的 `auto_review` 处理权限审批。

用于声明连接与预设的 `config.yml` 存放在数据根目录下；详见[配置指南](../configuration.md)。

仅针对父 Session，宿主会在你的 `developerInstructions` 末尾追加一小段说明，告知模型应通过 `subagents` 创建和操控子 Agent，而将 Codex 自带的 `spawn_agent` 留给用户显式点名要求时再使用。你编写的指令排在最前，也是子 Agent 实际收到的内容；不会移除任何原生工具。

<a id="run-it"></a>
## 运行

```sh
export GRAFTLING_DATA_ROOT=/absolute/agents-data   # or omit for /absolute/work/.agents-control
"$AGENTS_PYTHON" -m graftling.codex.host \
  --settings native-settings.json \
  --output /absolute/agents-data/last-run.json \
  'Use only the MCP tool subagents, not spawn_agent. Make these tool calls one at a time, in this order. Where an argument says <agent from 1>, use the "agent" field returned by call 1.
1. {"action": "execute", "feature": "create", "arguments": {"runtime": "codex", "instruction": "Do not use any tool. Reply with exactly: PONG"}}
2. {"action": "execute", "feature": "wait", "arguments": {"agent": "<agent from 1>", "timeout_seconds": 240}}
A notice from agents may arrive at any time and changes nothing. Then reply with the answer of the child, and stop.'
```

| 参数 | 含义 |
| --- | --- |
| `--settings <file>` | 必填。上文编写的设置文件路径 |
| `--directory <dir>` | 可选。数据根目录及父 Session 状态保存位置；优先级高于 `GRAFTLING_DATA_ROOT`（推荐使用环境变量） |
| `--output <file>` | 可选。将本次运行结果以 JSON 文档写入文件 |
| `--resume` | 在解析出的数据根目录中接续已保存的父 Session |
| `<instruction>` | 必填。发给父节点的任务指令 |

未传 `--resume` 时，若目标数据目录中已存在父 Session，启动会以 `session-exists` 拒绝。对同一目录并发启动第二个宿主会以 `turn-running` 拒绝。任何启动拒绝均打印 `{"error": {"code", "message"}}` 并以状态码 `1` 退出。

若父节点自身触发了需要人工裁定的原生审批，请求会以 `{"native_request": ...}` 打印到 `stderr`，宿主随即从 `stdin` 读取一行 JSON 响应。

> 尚未在仅使用 uv 全新安装的干净环境上原样逐行重走一遍完整命令；早期真机验证已针对真实 Codex 0.164.0 跑通同一宿主实现。

<a id="see-that-it-worked"></a>
## 验证运行正常

- `--output` 输出文件的 `operations` 中依次包含针对该子 Agent 的 `create` 与 `wait`，且 `stderr` 最后一行为 `{"run_summary": {"agents_calls": 2, "native_subagents": 0}}`。这两项共同证明父节点确实调用了 `subagents`（仅凭父节点最后一条自然语言回复不足为据）。
- `stderr` 首行输出 `{"parent_session": ..., "source": "thread/start"}`。
- `stderr` 将每次父子交互打印为 `┌ <parent session> → <agent>`（下发指令）与 `┌ <agent> → <parent session>`（子 Agent 回复）。
- `stdout` 以父节点的最后一条回复结尾，进程退出码为 `0`。
- `--output` 的 `deliveries` 列出每条已发出的通知，`stop_unconfirmed` 为空列表。

**只要 `operations: []` 为空，无论父节点最后一条回复怎么写，都说明本次运行中父节点根本没有调用 `subagents`。** 此时 `run_summary` 会报告 `agents_calls: 0` 并附说明提示；父节点声称创建的任何子智能体都不是 `subagents` 托管节点，不会出现在 `status` 中，也未经 graftling 审批或记录。

若 `stderr` 出现 `{"native_subagent": ...}` 且 `--output` 的 `native_subagents` 中有对应条目，说明父节点调用了 Codex 自带的原生子智能体。这并不算报错，也不会改变退出码——因为你有时可能有意在指令中要求 `Use spawn_agent to ...`。不过该日志依赖 Codex 0.164.0 协议 Schema 中的通知事件，而目前真机运行中尚未见 Codex 实际发出过该事件，因此没有这行日志也不能排除模型调用了 `spawn_agent`——请始终以 `operations` 记录为准。

模型最终选用哪个工具只能在真机运行中观测：上面的示例指令和宿主追加的系统说明都明确引导模型选择 `subagents`，自动化测试也验证了字面调用链路畅通，但二者都不会硬性禁用原生工具。

`deliveries` 仅确认通知已提交给父会话，不保证模型在结束前一定读到了它。父节点轮次结束之后才到达的通知会被暂存，留待下一次 `--resume` 时投递。

<a id="children-on-other-runtimes"></a>
## 跨其他 Runtime 启动子 Agent

在设置文件顶层添加 `runtimes` 对象。未在此声明条目的非 Codex Runtime 在调用 `create` 时会返回 `unsupported-runtime`。所有子 Agent 默认运行在 `adapter_request.worktree_path` 下，每个条目均在宿主启动时完成校验。

```json
{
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
  },
  "runtimes": {
    "claude": {"model": "claude-sonnet-5-5"},
    "dsh": {"model": "deepseek-flash", "sandbox": "read-only", "api_key_env": "DEEPSEEK_API_KEY"},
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

`claude` 接受与 [Claude 宿主 `settings`](claude-code.md#minimal-configuration) 相同的配置键，要求 Claude Code 2.1.299 及以上版本。`dsh` 必填 `model` 与 `sandbox`，要求 DSH 0.2.0-rc.2 及以上版本。`pi` 必填 `provider` 与 `model`，并需提前备好 [Pi 子 Agent 所需依赖](pi.md#what-a-pi-child-needs)。

**Pi 子 Agent 要求数据根目录位于 `worktree_path` 之外**（需通过 `--directory` 或 `GRAFTLING_DATA_ROOT` 指定，因为默认的 `<Session cwd>/.agents-control` 位于工作目录内部）。由于 Pi 子 Agent 绝不能读取数据根目录，而其沙盒无法在可读目录内部单独屏蔽子路径，宿主启动时遇到此类布局会直接以 `invalid-config` 拒绝。

> 尚未在本宿主下真机实测的子 Agent：Pi 子 Agent。Claude 与 DSH 子 Agent 已在真机宿主机上实跑验证。

<a id="upgrade"></a>
## 升级

按 [README](../../../README.zh-CN.md#install) 升级 uv 安装即可（未锁标签时运行 `uv tool upgrade graftling`）。由于没有向项目生成额外文件，无需重新生成任何配置。指定相同数据根目录并传入 `--resume` 即可继续原有父 Session，其名下子 Agent 仍可通过 `status` 正常查看。

<a id="limits"></a>
## 限制

- 无头父会话模式：每次调用仅执行单条指令，无法挂载到已打开的交互式 Codex 会话。
- 在 `auto_review` 下，Codex 会先自行裁定其子 Agent 的审批请求；只有被拒绝或审查失败时才会升级到父节点，由父节点选择 `accept` 允许重试一次（重试时仍会再次经过自动审查）或 `decline` 拒绝。其中 `accept` 分支目前仅经自动化测试覆盖。
- 本宿主上的 `subagents` 调用按顺序串行执行。
- 停机时任何未能确认停止的子进程都会以 `{"error": {"code": "stop-unconfirmed", ...}}` 打印到 `stderr`，同步写入 `--output` 的 `stop_unconfirmed` 列表，且宿主以非零状态码退出。由于此时父节点轮次已结束，父模型本身看不到该告警。若运行期间抛出未捕获异常，则不会写出 `--output` 文件，仅由 `stderr` 日志行指明对应 Agent。
- 恢复轮次结束时仍未发出的通知会继续暂存，留待下一次 `--resume` 投递。
