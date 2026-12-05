# 配置指南

graftling 仅读取其数据根目录下的单个可选文件 `config.yml` 以及各 Runtime 自身的原生登录态，不读取任何其他产品的配置文件。未提供 `config.yml` 时，所有子 Agent 均继承宿主设置并使用所属 Runtime 的原生登录态（概览参见 [README](../../README.zh-CN.md)）。

配置解析采用严格校验：未知字段、重复键或类型不匹配都会立即报错中止，并精确指出文件名与行号。每个宿主在启动时还会校验所有已声明的连接，一旦某个 Runtime 在当前宿主上缺少驱动、未安装或未登录，宿主启动就会直接返回对应错误码中止。精确 Schema 见 [`PUBLIC_API.md`](../../PUBLIC_API.md) 第 3 节。

<a id="data-root"></a>
## 数据根目录（Data root）

默认情况下，所有宿主的数据根目录均为 `<project>/.agents-control`（`<project>` 为当前 Session 的工作目录），因此同一项目内的不同宿主默认共用该目录。若要统一将所有宿主的数据根目录迁移到其他位置，只需在启动宿主前设置一个环境变量：

```sh
export GRAFTLING_DATA_ROOT=/abs/agents-data   # absolute; created when missing
```

这是重定位数据根目录的首选方式。若宿主自身的配置文件中显式指定了路径，则宿主专属配置优先级更高：

| 宿主 | 数据根目录生效优先级（取首个命中项） |
| --- | --- |
| Claude Code | `configuration --write` 写入的 `<project>/.agents-control/claude-host.json` 中的 `root`（经由 `GRAFTLING_CLAUDE_HOST_CONFIG` 定位）；使用插件市场版插件时取 `GRAFTLING_DATA_ROOT`（此时 `claude-host.json` 也存于该目录下）；否则取 `<project>/.agents-control`（[Claude Code](install/claude-code.md)） |
| Codex | `--directory`；其次 `GRAFTLING_DATA_ROOT`；否则取 `<Session cwd>/.agents-control`（[Codex](install/codex.md#local-files)） |
| Pi | `--agents-config` 所指 JSON 文件中的 `root`；其次 `GRAFTLING_DATA_ROOT`；否则取 `<project>/.agents-control`（[Pi](install/pi.md#data-root-and-configuration)） |
| DSH | `GRAFTLING_DSH_CONFIG` 所指 JSON 文件中的 `root`；其次 `GRAFTLING_DATA_ROOT`；否则取 `<project>/.agents-control`（[DSH](install/dsh.md#data-root-and-configuration)） |
| Google Antigravity | `antigravity-host.json` 中的 `root`——执行 `configuration --write` 时若设置了 `GRAFTLING_DATA_ROOT` 则写入该目录（同时将其设为 `root`），否则写入 `<project>/.agents-control`（[Antigravity](install/antigravity.md#generate-the-plugin-files)） |

`GRAFTLING_DATA_ROOT` 仅指定数据根目录位置；按 Runtime 区分的子 Agent 设置仍保存在各宿主自己的配置文件中（`--agents-config`、`GRAFTLING_DSH_CONFIG` 或 Codex 的 `--settings`）。作为普通环境变量，子进程也会继承 `GRAFTLING_DATA_ROOT`；但子进程同时携带指向其所属宿主的 `GRAFTLING_CONNECTION`，因此绝不会自行拉起新的宿主。

由于 Pi 子 Agent 绝不能读取数据根目录，启用 Pi 子 Agent 时必须将数据根目录设在子 Agent 工作目录之外（见 [Pi 子 Agent 所需依赖](install/pi.md#what-a-pi-child-needs)）。

<a id="connections"></a>
## 连接（Connections）

连接（connection）定义如何访问某个 Runtime。连接是可选的：未声明连接时，子 Agent 直接沿用宿主设置与 Runtime 原生登录态（对于 DSH 子 Agent，登录凭据来自环境变量密钥而非你的个人 DSH 主目录——见[下文](#a-dsh-childs-provider-home-and-key)）。`api_key_env` 同样可选：省略时，子 Agent 会保留该 Runtime 登录所需的默认环境变量（例如 DSH 的 `DEEPSEEK_API_KEY`）。

```yaml
connections:
  work-claude:
    runtime: claude
    models:
      - claude-opus-5-5
      - id: claude-sonnet-5-5
        supported_efforts: [low, high]
  deepseek-dsh:
    runtime: dsh
    provider: deepseek-official
    api_key_env: DEEPSEEK_API_KEY
  openrouter-dsh:
    runtime: dsh
    provider: openrouter          # a provider DSH routes through its pi-ai catalog
    api_key_env: OPENROUTER_API_KEY
```

`runtime` 为必填项（`claude`、`codex`、`pi`、`dsh` 或 `antigravity`；其中 `antigravity` 连接不接受 `home`、`provider`、`base_url` 或 `api_key_env`，因为 `agy` 始终使用自身登录态运行）。可选字段包括：`home`（原生主目录）、`provider`、`base_url`、`api_key_env`（填写环境变量名，绝不填写密钥明文）、`pass_env`（[见下文](#what-a-childs-environment-holds)）、`review`（[见下文](#review-connections)）以及 `models`（省略时 graftling 会实时向 Runtime 查询可用模型，可能使 `create` 耗时增加至多约 30 秒）。

<a id="claude-connections-with-base_url"></a>
### 带 `base_url` 的 Claude 连接

凡设置了 `base_url` 的 Claude 连接（或 Claude 宿主 `settings`）都必须同时指定 `api_key_env`。否则 `create`、`models` 与宿主启动均会在拉起任何进程前以 `invalid-config` 拒绝——因为一旦缺失该项，Claude Code 就会拿着你个人的 Claude 登录凭据（环境变量、系统钥匙串或 `.credentials.json`）去请求该自定义端点。设置 `api_key_env` 后，子 Agent 仅凭该指定密钥访问 `base_url`：graftling 会剥离你环境中其余所有 Claude 登录与路由变量（`ANTHROPIC_AUTH_TOKEN`、`CLAUDE_CODE_OAUTH_TOKEN`、`ANTHROPIC_CUSTOM_HEADERS`、`CLAUDE_CODE_USE_BEDROCK`/`_VERTEX`/`_FOUNDRY` 及其他密钥），并在启动 Claude Code 时屏蔽用户级、项目级与本地 Claude 设置文件（`--setting-sources ''`），防止其中的 `env` 或 `apiKeyHelper` 注入其他凭据。graftling 自身的子进程设置依然生效，不过 Claude Code 也可能一并跳过来自那些被排除配置源的 `CLAUDE.md` 文件。未设置 `base_url` 的连接不受影响。

<a id="choosing-a-connection-provider"></a>
### 选择连接：`provider`

当同一个 Runtime 下声明了多个连接时，`create` 必须传入 `preset` 或 `provider` 以明确选定其一，否则会返回 `ambiguous-connection`。`provider` 精确匹配声明了相同 `provider` 值的 Runtime 连接，同时也可用于区分两个不同提供商下重名的模型 ID。可选范围严格限定在 `config.yml` 已声明的内容之内：找不到匹配连接的 `provider` 会返回 `invalid-provider`，确保模型调用绝不可能自行指定任意密钥或任意端点。与 `preset` 同时传入时，`provider` 必须与该预设所属连接声明的 `provider` 一致，否则同样返回 `invalid-provider`。可通过 `models` 功能查看当前可选项——例如配置了两个 Pi 连接时：

```yaml
connections:
  pi-deepseek:
    runtime: pi
    provider: deepseek
    api_key_env: DEEPSEEK_API_KEY
  pi-openrouter:
    runtime: pi
    provider: openrouter
    api_key_env: OPENROUTER_API_KEY
```

```json
{"action": "execute", "feature": "models", "arguments": {"runtime": "pi"}}
{"action": "execute", "feature": "create",
 "arguments": {"runtime": "pi", "provider": "openrouter", "model": "your-model",
               "instruction": "Summarize README.md."}}
```

`models` 是纯只读查询，不会启动任何子 Agent 进程。它按 `provider` 分组列出指定 Runtime 的连接、提供商与可用模型（传入 `provider` 时则仅过滤该提供商），且只展示密钥对应的环境变量名，绝不暴露变量值。查询各连接的 Runtime 时采用与启动该连接子进程完全一致的隔离参数：携带对应的 `home`、`provider`（Pi 与 DSH 仅列出该提供商的模型，Claude 或 Codex 连接的模型则归于连接名下）、密钥变量（适用于 Claude、带 `provider` 的 Pi 以及 DSH）与 `base_url`（适用于 Claude 与 DSH）。带 `base_url` 或密钥变量的 Claude 查询不会收到你环境中的任何其他凭据，确保个人登录态绝不会发往第三方端点；与子进程启动一致，未配 `api_key_env` 的 Claude `base_url` 查询也会返回 `invalid-config`。若该 Runtime 未声明任何连接，`models` 会在 `connection: null` 下展示其原生登录态的模型。

<a id="a-dsh-childs-provider-home-and-key"></a>
### DSH 子 Agent 的提供商、主目录与密钥

- **提供商（Provider）**：默认为 DSH 的 `deepseek-official`（对应其 `llm-deepseek` 路由行）。任何其他 `provider` 都必须来自当前安装的 DSH 内置 pi-ai 目录——例如 `openrouter`、`opencode-go` 或 `opencode`（DSH 0.2.2-rc.5 内置约四十种），graftling 会通过 Node 查询该目录。子 Agent 仅使用连接必填的 `api_key_env` 所指密钥运行在对应的 DSH `llm-pi-ai` 路由上。若缺失 `api_key_env` 或 DSH 不支持该提供商，`create`、宿主启动与 `discover_models` 均会拒绝（返回 `invalid-config`，`discover_models` 则抛出 `ValueError`），防止 DSH 自动从你的宿主环境中扫描读取该提供商的密钥。其 `models` 填写对应提供商的模型 ID（如 `openai/gpt-4.1-nano`）。你在个人 DSH 配置中添加的提供商，只有通过显式声明它的连接才会被启用。
- **主目录（Home）**：未设置 `home` 时，每个子 Agent 运行在由 graftling 动态生成的隔离 DSH 主目录中，其中仅包含一份 profile（DSH 官方组件包加 graftling 补丁），不含任何登录信息，完全不触碰你的 `~/.dsh` 及其 `.credentials.yaml`。设置 `home` 则会将 `DSH_HOME` 指向所指目录并应用相同的补丁。
- **密钥（Key）**：从宿主进程环境中读取。未设置 `api_key_env` 时，子进程保留 `DEEPSEEK_API_KEY`；设置后，子进程仅接收所指定的变量并由 DSH 读取该变量（若变量缺失或为空，以 `RUNTIME_CREDENTIAL_MISSING` 失败退出）。`DEEPSEEK_BASE_URL` 与 `DEEPSEEK_SEARCH_BASE_URL` 始终从子进程环境中剥离。
- **非官方提供商下的网页搜索**：DSH 的网页搜索固定走其 DeepSeek 路由并依赖 `DEEPSEEK_API_KEY`，而使用其他提供商的子进程默认不持有该变量；因此除非将 `DEEPSEEK_API_KEY` 加入该连接的 `pass_env`，否则网页搜索会失败。网页抓取（web fetch）无需密钥，不受影响。
- **`base_url`**：在其他提供商上，`base_url` 仅替换 DSH 目录中该提供商的服务地址并保留原目录协议；在 `deepseek-official` 上则仅替换官方地址，因此目标端点必须兼容相同 API。URL 必须使用 `http` 或 `https` 且不得包含用户名、密码、查询参数或片段（fragment），否则以 `ROLE_CONFIG_INVALID` 拒绝；启用后模型会直接向 DSH 声明，而不再从内置目录读取。若沿用默认的 `DEEPSEEK_API_KEY`，网页搜索也会指向该自定义地址，且 DeepSeek Search and Fetch 组件行会被禁用；若想在使用网关的同时保留官方网页搜索，请将网关密钥存放在另一个环境变量名下。

上述规则已通过自动化测试及针对已安装的 DSH 0.2.2-rc.5 的启动准备校验，但尚未跑通真实模型对话轮次：目前尚未在任意提供商上仅凭上述配置实跑 DSH 子 Agent 的真实模型轮次，也尚未实跑在 `pass_env` 中透传 `DEEPSEEK_API_KEY` 后的跨提供商网页搜索。此外，DSH 自身仍可能读取子进程工作目录下的 `.env` 文件——且在设置了 `home` 时还会读取该主目录下的 `.credentials.yaml`、`.env` 及通过 DSH 凭据库登录的提供商凭据——graftling 仅负责检查这些文件是否存在。

<a id="what-a-childs-environment-holds"></a>
## 子 Agent 环境变量规则

子 Agent 仅接收自身所属连接的密钥变量。其余所有变量名带有凭据特征的环境变量一律留在宿主侧——具体而言，凡以下划线分隔的词段以 `KEY`、`TOKEN`、`SECRET`、`PASSWORD` 或 `CREDENTIAL` 结尾的变量（如 `HF_TOKEN`、`AWS_SECRET_ACCESS_KEY`、`PGPASSWORD`）均会被剥离。`PATH`、`HOME` 等常规变量原样透传。未配置 `api_key_env` 的连接保留该 Runtime 登录所需的默认变量，原生登录文件也保持不动。审查器（reviewer）的密钥绝不会传给受审子进程；任何子 Agent、子 MCP 服务器或 Codex 工具 shell 也绝不会收到任何 Google Antigravity 环境变量（`ANTIGRAVITY_*`），无论是否显式声明。该过滤规则由 `graftling.child_environment` 实现（[`PUBLIC_API.md`](../../PUBLIC_API.md) 第 3.1 节）。

如需向子 Agent 额外透传某个环境变量，请在 `pass_env` 中声明其变量名。模型无法通过 `create` 参数请求额外环境变量（传入会被直接拒绝）：

```yaml
pass_env: [GH_TOKEN]              # a child with no connection
connections:
  work-claude:
    runtime: claude
    api_key_env: WORK_KEY
    pass_env: [GH_TOKEN]          # this connection's children; replaces the list above
```

即便在 `pass_env` 中声明了审查器的密钥变量，该变量也不会传给子进程。若要让使用其他密钥的 DSH 子 Agent 同时使用官方网页搜索，请在 `pass_env` 中声明 `DEEPSEEK_API_KEY`。

环境变量过滤并不能阻止模型直接读取磁盘上其可访问的文件。以下三类情形不在环境变量过滤的保护范围内：

- **从你自己的交互式 shell 启动的顶层宿主**：宿主进程本身继承了你的完整 shell 环境。
- **子 Agent 自身所属的密钥**：子进程依然可以读取分配给它自己的那把密钥。
- **磁盘上的可读明文文件**：例如 `~/.zshrc` 及其加载的脚本，以及会重新加载这些配置的 shell。Pi 与 DSH 的工具 shell 不会重新加载这些文件，且 DSH 还会对自己的工具 shell 再次剥离凭据类变量名；Claude Code 的 shell 行为尚未专门观测，但通常任何 `zsh` 进程都会读取 `~/.zshenv`。

由于该规则仅按环境变量名匹配，内嵌在 URL 字符串中的凭据不会被识别拦截。此外，Git over SSH 依赖的 `SSH_AUTH_SOCK` 会被保留。完整判定规则见 [`PUBLIC_API.md`](../../PUBLIC_API.md) 第 3.1 节。

<a id="a-codex-childs-shell"></a>
### Codex 子 Agent 的工具 shell

Codex 会将你的用户点文件（dotfiles）重新加载进工具 shell，并将展开后的环境以明文写入 `$CODEX_HOME/shell_snapshots`。为防止凭据泄露，graftling 在每次首次启动及恢复 Codex 子 Agent 时，都会配置 Codex 的 `shell_environment_policy` 以排除凭据命名的变量。来自 `~/.zshrc` 及其 `source` 脚本的导出项——无论是否包裹在 `[[ -o interactive ]]` 判断内——都不会进入工具 shell 或快照文件（已在 Codex 0.164.0 上实测确认）。但仍需注意以下边界：

- `~/.zshenv` 在 Codex 完成环境初始化之后才执行，因此写在其中的 `export` 仍会进入工具 shell。
- `~/.zprofile` 与 `~/.zlogin` 在 Codex 生成快照前会以登录 shell（login shell）方式运行。请勿将密钥写入这两个文件（不过生成的快照本身仍会滤除它们）。
- 点文件本身仍会被执行：其中的命令照常运行，仅保留下来的环境变量中滤除了凭据变量名，且模型依然可以直接读取点文件源码。
- 通配符（glob）无法匹配的变量名——特指中间包含 `KEY` 词段且紧跟数字的名称，如 `MY_KEY_2`（为了放行 Git 自身的 `GIT_CONFIG_KEY_0` 必须保留此类通配）——虽然在子进程初始继承环境时会被剥离，但若在点文件中重新 `export` 则会穿透进入 shell。
- 原生主目录 `shell_snapshots` 下由早期运行遗留的旧明文快照，graftling 不会主动删除。

该策略仅作用于工具 shell：Codex 主进程自身仍持有子 Agent 的模型访问密钥，同时将其对子 Agent 的工具 shell 隐藏。对于 Codex 子 Agent，由于 glob 模式无法单独豁免单个变量名，显式声明放行的凭据变量名会通过 Session 参数传给 Codex；graftling 绝不会将其落盘，但 Codex 在轮次运行中是否会将其写入自身的 Session rollout 文件尚未验证。你主目录 `config.toml` 中原有的 `shell_environment_policy` 会被保留：graftling 仅向 `exclude` 列表追加规则，保持 `set` 及其他所有字段原样不动。

<a id="models-and-permission-modes"></a>
## 模型与权限模式

`model` 必须是已知的候选模型，且 graftling 绝不会静默替换。若底层 Runtime 实际以另一个模型响应（例如触发服务端安全降级回退），该子 Agent 会以 `RUNTIME_REQUEST_FAILED` 标记为 `failed` 结束，并在 `last_result.error` 中同时列出所请求的模型、实际观测到的模型及原因。

唯一的例外是 Claude 模型别名（如 `haiku`）：Claude 可能将其解析为目录中的完整版本 ID（如 `claude-haiku-5-5`）启动。此时 `model` 保留所请求的别名，而 `status` 会在 `resolved_model` 中报告完整 ID；你也可以直接请求完整 ID（[`PUBLIC_API.md`](../../PUBLIC_API.md) 第 2 节规则 5）。

Claude 子 Agent 实际生效的权限模式也可能与请求的 `permission_mode` 不同。若实际模式比请求的更严格（例如请求 `auto` 但降级为更频繁询问的 `default`），执行仍允许正常完成，且 `status` 会在最新一次执行的 `permission_mode` 下同时报告请求值与实际值；若实际模式比请求的更宽泛或未知，则直接以 `RUNTIME_REQUEST_FAILED` 失败退出（[`PUBLIC_API.md`](../../PUBLIC_API.md) 第 4.1 节）。其余所有错误码见 [`PUBLIC_API.md`](../../PUBLIC_API.md) 第 1.2 节。

<a id="presets"></a>
## 预设（Presets）

预设用于定义可复用的参数组合。在 `create` 中传入 `preset` 时仍需同时提供 `runtime`：

```yaml
connections:
  work-claude:
    runtime: claude
presets:
  careful:
    connection: work-claude
    model: claude-opus-5-5
    reasoning_effort: high
  quick-codex:
    runtime: codex
    reasoning_effort: low
```

每个预设必须在 `connection` 与 `runtime` 中二选一，不可同时指定。若 `create` 调用时同时显式传入了 `model` 或 `reasoning_effort`，其取值必须与预设完全一致；不一致时会直接报错，而不会静默覆盖预设值。

<a id="archive"></a>
## 会话归档（Archive）

```yaml
save_normalized_sessions: true
backfill_history: false
```

开启 `save_normalized_sessions: true` 后，所有 Runtime 上的每次执行都会将归一化后的 Session 日志写入 `<data root>/sessions/<sha256 of the Session ID>/session.jsonl`。默认值为 `false`；关闭该开关仅停止后续新写入，已有归档文件完整保留。日志格式详见 [`PUBLIC_API.md`](../../PUBLIC_API.md) 第 1.5 节，可通过 `read_session` 解析。

`session_read` 功能支持按 `agent` 或 `session` 读取自身、祖先节点或后代节点的归档 Session：支持按事件区间切片（`start` 与 `stop`，默认返回最后 5 条）、按 `content` 过滤内容类型（默认仅对话文本，可选 `tools` 或 `all`），以及返回匹配位置的关键词 `search`。凭据内容会自动脱敏。使用该功能前必须开启 `save_normalized_sessions`。

<a id="review-connections"></a>
## 审查连接（Review connections）

当某个 Runtime 自身的权限审批机制缺失或不可用时（例如经由第三方网关调用），可在连接上声明 `review`。graftling 不会替你自动推断——设置 `review` 即代表你显式声明原生审批不可依赖。未设置 `review` 的连接继续使用原生审批，绝不会调用外部审查器。

```yaml
connections:
  gateway-claude:
    runtime: claude
    review: local-review
  gateway-pi:
    runtime: pi
    review: own-script
reviewers:
  local-review:
    base_url: http://127.0.0.1:1234/v1
    model: tuned-reviewer
    timeout_seconds: 20
  own-script:
    command: [/absolute/reviewer, --strict]
    timeout_seconds: 30
```

审查器可以是兼容 Chat Completions 的服务端点（包含 `base_url`、`model`，以及可选的 `api_key_env`、`json_mode` 与 `timeout_seconds`），也可以是本地可执行进程（包含 `command` 与可选的 `timeout_seconds`）。审查器必须返回 `{"decision": "allow" | "deny" | "escalate", "reason": "..."}`：仅 `allow` 会放行工具调用；其余任何结果（包括返回格式异常或调用失败）一律向上升级（escalate）给直接父节点裁定。判定结果 Schema 见 [`PUBLIC_API.md`](../../PUBLIC_API.md) 第 6 节。

审查器给出 `allow` 并不会改变子 Agent 的原生权限模式。例如配置了 `permission_mode: default` 的 Claude 子 Agent 对已获审查放行的调用仍可能弹出 Claude 原生审批提示；只要该提示对应的工具名与输入参数完全一致，graftling 就会自动代为单次应答放行。一旦提示涉及 `blocked_path`、请求脱离沙盒或篡改了输入参数，则会作为普通权限请求升级给直接父节点，由你通过 `reply` 作答。

`create` 启动前会先向审查器发送一次无害探测请求；若探测失败，`create` 立即返回 `review-unavailable` 及具体原因，且不会记录任何 Agent。审查器绝不会回退借用受审子 Agent 自身的模型提供商。

审查仅豁免注册给该子 Agent 的官方服务器上的 `subagents` 工具；其余一切工具（包括其他 MCP 服务器上的同名工具）均须经过审查。
