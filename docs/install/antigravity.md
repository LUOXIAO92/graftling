# agents on Google Antigravity

This makes an interactive Google Antigravity conversation the host of its child
Agents: the Antigravity CLI (`agy`), the Antigravity 2.0 desktop app or the
Antigravity IDE. Back to the [README](../../README.md).

**Status (0.12.0; 657, 659).** Implemented to Antigravity's documented
workspace-plugin contract. A real interactive `agy` CLI session on macOS (Task 659)
confirmed most of that contract. It also showed two differences, both fixed by 659.
First, agy adds a `toolSummary` to the hook's tool arguments; before 659 that made
every call fail with `authority-denied`. Second, a native subagent carries no parent
marker; the host now serves only the agy session's first conversation (see the limit
under [How a call is verified](#how-a-call-is-verified)). The 2.0 desktop app and the IDE use the same plugin
files and have not been tried on any machine (implemented to the shared contract, not
tried). [What a real session must confirm](#what-a-real-session-must-confirm) lists
each fact and what the agy CLI session showed.

**Antigravity is a host only.** graftling never starts Antigravity: not as a child,
not headless, not through `agy -p`, ACP, `agentapi` or its SDK. A child Runtime
named `antigravity` is refused before anything is created or started, and nothing
turns that on ([Refusals](#refusals)).

## Prerequisites

- [uv](https://docs.astral.sh/uv/). It provides Python 3.12 or later.
- Antigravity installed and signed in, by you, in the way Google documents.
- A project directory you open in Antigravity. It does not need to be a Git
  repository.

## Install graftling

Once, with uv, as in the [README](../../README.md#install):

```sh
uv tool install --managed-python "git+https://github.com/LUOXIAO92/graftling.git"
AGENTS_PYTHON="$(uv tool dir)/graftling/bin/python"
```

## Generate the plugin files

```sh
"$AGENTS_PYTHON" -m graftling.antigravity.host configuration --project /path/to/project          # preview
"$AGENTS_PYTHON" -m graftling.antigravity.host configuration --project /path/to/project --write  # write
```

Without `--write` it prints every file it would write and writes nothing. With
`--write` it writes:

| File | Holds |
| --- | --- |
| `<project>/.agents/plugins/graftling/plugin.json` | the plugin's `name` (`graftling`) and `description` |
| `<project>/.agents/plugins/graftling/mcp_config.json` | the stdio MCP server `graftling`: this Python, `-P -m graftling.antigravity.host serve --config <host configuration>`, `cwd` the project, and `tools.subagents.eager: true` |
| `<project>/.agents/plugins/graftling/hooks.json` | the hook group `graftling`: `SessionStart`, `PreToolUse`, `PostToolUse` and `Stop`, each running `python -P -m graftling.antigravity.hook --config <host configuration> <event>` |
| `<project>/.agents-control/antigravity-host.json` | the host configuration: `root`, `cwd`, `channel_file`, `settings` and the optional `runtimes` |

Running it again updates only what it owns and keeps the rest: your `root`,
`channel_file`, `settings` and `runtimes`, other servers in `mcp_config.json`, other
hook groups in `hooks.json`, and other keys at any depth. An existing file that is not
a JSON object stops it before anything is written, naming the file. Run it again after
moving the project or reinstalling graftling.

**Data root.** With `GRAFTLING_DATA_ROOT` set to an absolute directory when you run
`configuration --write`, `antigravity-host.json` and `host.log` go there, and it is
also `root` and holds the channel; otherwise `<project>/.agents-control`
([`PUBLIC_API.md`](../../PUBLIC_API.md) section 1.1). The server reads only its
configuration file afterwards.

**Children.** `settings` configures Claude children, as the Claude Code host's
`settings` do ([Claude Code](claude-code.md)). `runtimes` maps `codex`, `dsh` or `pi` to
that driver's settings, exactly as in the Claude Code host's `claude-host.json`; a
Runtime without an entry has no driver. Claude children are available without an entry.

## Start it

1. Open the project in Antigravity (for the CLI, start `agy` in the project directory
   yourself).
2. Trust the workspace when Antigravity asks. Antigravity runs a workspace plugin's
   hooks only in a trusted workspace; the CLI records it in its `trustedWorkspaces`
   setting.
3. Make sure the plugin `graftling` is enabled (the CLI's `/plugin`, the app's
   *Customizations > Installed*).

The model sees the tool as `mcp_graftling_graftling_subagents` (Antigravity names a
plugin's server `<plugin>_<server>`), or calls it through Antigravity's
`call_mcp_tool` with `ServerName` `graftling_graftling` and `ToolName` `subagents`. The
hooks associate either form; a tool named `subagents` on any other server is left alone.

## How a call is verified

- Antigravity starts the MCP server. The server refuses to serve, and answers every
  call with its reason, when it has no live parent, when it runs under a managed child
  Agent (`GRAFTLING_CONNECTION`, `GRAPHTRAJ_CLI_CONNECTION`, graftling's member run
  marker) or a model's tool call, when its working directory is not the configured
  `cwd`, or when another host serves the project (`host-busy`). It records the process
  that started it.
- Each hook command calls the server over its local channel. The server accepts only a
  process started by that same live Antigravity process, not one under the server
  itself (a child Agent or its tools), and on macOS and Linux not one whose
  environment, or an ancestor's up to Antigravity, carries `ANTIGRAVITY_SOURCE_METADATA`
  with a `tool` field (a model's tool call, such as `run_command`). The hook command
  refuses itself in that case on every platform.
- `PreToolUse` prepares the exact call (tool and arguments) for its
  `conversationId`; the MCP `tools/call` consumes it once; `PostToolUse` ends it;
  `SessionStart` and `Stop` drop what the conversation left unconsumed (agy runs `Stop`
  after every turn, when the turn's calls have ended). Overlapping calls each end their
  own. A call for which no hook prepared an association is refused with
  `authority-denied`.
- agy adds a `toolSummary` string to every tool call's hook `args`, and the MCP
  `tools/call` arguments do not carry it. It is Antigravity's own field: it is dropped
  before the arguments are matched, and dropped from an MCP request too, so it never
  reaches a feature. Every other argument must match exactly.
- The host serves one conversation: the first whose `SessionStart` or `PreToolUse` reached
  it with the user's prompt (a non-empty `lastUserInput`). agy can run `SessionStart`
  before the host listens: in 659's second real run, GraphTraj's host never received it.
  So the first prompted `PreToolUse` binds the conversation as well. Every other
  conversation's call is denied at `PreToolUse` (`decision: "deny"` with the reason), and so
  is a call without a prompt while no conversation is bound.
- This is how an Antigravity subagent (`invoke_subagent`, `/swarm`) is kept out. Real agy
  sessions (659) gave it its own conversation in the same agy process, the same hook input
  keys, an empty `lastUserInput` in every hook, and no parent marker. A subagent whose hook
  input has a `rootConversationId` other than its `conversationId`, or a
  `parentConversationId`, is denied as well.
- **Limit.** A second conversation of your own in the same agy process is denied too. Exit
  agy and start it again in the project folder. The binding lasts as long as the host,
  which is the agy process.
- On success `PreToolUse` answers `allow`, which leaves your own approval rules in
  force; it never answers `auto_approve`.

## Notices

Children's ends and approval requests reach you the way graftling already delivers
them (`PUBLIC_API.md` section 4): a `wait` returns them, `status` shows them, and what
neither consumed comes once with the next `subagents` result the host executes as
`main_notices`, a failed one included (in the real agy session a refused `create`
carried it); a call refused before it runs carries none. If that call is cancelled or the client is gone, the notices go back
to pending. No sidecar runs and nothing sends a message into an idle conversation:
Antigravity starts no model turn because of graftling.

## Stop it

When Antigravity closes the server's input, or ends it with SIGINT or SIGTERM, the host
stops every child it runs within 10 seconds; their ends are held for the next start, and
`host.log` records the stop.

## Refusals

- `create`, `models`, a `config.yml` connection or preset, and every host's child
  `runtimes` (Claude Code, Codex, Antigravity) or configuration keys (Pi, DSH) naming
  `antigravity` are refused before any directory is created or process started:
  `unsupported-runtime` from a tool call, `invalid-config` (or the host's own startup
  refusal) from configuration. The message says Antigravity is supported only as an
  interactive host.
- No child Runtime, child MCP server or Codex tool shell receives an `ANTIGRAVITY_*`
  variable (`PUBLIC_API.md` section 3.1).

## Troubleshooting

- `authority-denied` naming `trustedWorkspaces`: no hook of the plugin has reached the
  host in this session. Trust the workspace, enable the plugin and start a new
  conversation. The message is also in `host.log`, once.
- `PreToolUse` denied with "not running": the host did not start; its reason is in
  `host.log` beside `antigravity-host.json`.
- `host-busy`: another host (an Antigravity or Claude Code host) serves the project's
  channel. Close it, or give one of them its own `root` and `channel_file`.

## Windows

Not tried. The generated hook command is quoted for `cmd.exe`, and the server is
started like the Claude Code host's on Windows (a venv's base interpreter). The host does
not read other processes' environments on Windows, so there only the hook command itself
refuses a tool call's environment.

## What a real session must confirm

Each fact comes from Antigravity's documentation (antigravity.google/docs, read on
2026-11-29) or from the specification. The last column is what one real interactive
`agy` CLI session on macOS showed (Task 659, 2026-11-29). Its hook inputs were recorded
by a separate diagnostic hook group in the same `hooks.json`, which kept names only and
no variable values. The 2.0 desktop app and the IDE have not been tried (implemented to
the shared contract, not tried).

| Fact | Source | agy CLI session (659) |
| --- | --- | --- |
| Workspace plugins live in `<project>/.agents/plugins/<plugin>/` with `plugin.json`, `mcp_config.json` and `hooks.json` at the plugin root, shared by the CLI, the 2.0 app and the IDE | docs: Plugins, Build plugins, Customization discovery | Confirmed for the CLI: it loaded the plugin, started its server and ran its hooks |
| `plugin.json` needs only `name` (kebab-case); `mcp_config.json` holds `mcpServers.<key>` with `command`, `args`, `cwd`, `env` and per-tool `tools.<name>.eager` | docs: Build plugins, MCP | Confirmed: the generated files worked as written |
| A plugin's server is named `<plugin>_<server>`; an eager tool is `mcp_<server name>_<tool>`, a lazy one is called through `call_mcp_tool` (`ServerName`, `ToolName`, `Arguments`) | docs: Plugins, MCP (tool loading) | Confirmed for the eager form: `mcp_graftling_graftling_subagents` (shown on screen as `McpGraftlingGraftlingSubagents`); `call_mcp_tool` was not used |
| `hooks.json` maps a group name to events; `PreToolUse`/`PostToolUse` take `{matcher, hooks}` with a regular-expression matcher on the tool name; `SessionStart`/`Stop` take a flat handler list; a handler is `{type: "command", command, timeout}` run through a shell with the plugin root as its working directory | docs: Lifecycle hooks, Build plugins | Confirmed, with two hook groups in one file |
| Hook input on stdin: `conversationId`, `workspacePaths`, `toolCall.name`, `toolCall.args`, `stepIdx`; output on stdout: `PreToolUse` `{decision, reason}` with `allow` delegating to the user's policy and `deny` blocking; `{}` for `PostToolUse` and to allow a `Stop`; a non-zero exit fails open | docs: Lifecycle hooks, Build plugins | Input confirmed, with more: every event has `artifactDirectoryPath`, `conversationId`, `cwd`, `hookEventName`, `lastUserInput`, `modelName`, `transcriptPath` and `workspacePaths`; tool events add `stepIdx` and `toolCall` `{args, id, name}`; `PostToolUse` adds `error` (the tool's error text, empty on success); `Stop` adds `continuationActive`, `error`, `executionNum`, `fullyIdle` and `terminationReason`. `Stop` runs after **every turn** (`terminationReason` `NO_TOOL_CALL`), not only when a session ends. Whether `allow` only defers to the user's policy, and what a non-zero exit does, were not observed |
| The hook input's `args` equal the MCP `tools/call` arguments | inference; graftling matches them exactly | **Contradicted**: agy adds `toolSummary` (a one-line description of the call) to the hook `args`, and the MCP request did not match them. Before 659 every call was refused with `authority-denied` ("No matching current native call association"). Since 659, `toolSummary` is dropped on both sides; the rest still matches exactly |
| The process that starts the MCP server also runs the hook commands, as their ancestor | specification D3; not documented | Confirmed: the MCP server and every hook command are direct children of the `agy` process |
| `SessionStart` runs once the plugin's MCP server is listening | assumed, not documented | **Contradicted**: agy runs the first `SessionStart` while it starts the server. The hook found no live channel and nothing reached GraphTraj's host (659 r2). graftling's host was reached in the same second, by a narrow margin. The hook does not wait, and in the sandbox each host listens about 0.1 s after it starts. So a missed `SessionStart` is harmless: the first prompted `PreToolUse` binds the conversation. Every later hook of the session reached the host |
| `rootConversationId` / `parentConversationId` in a subagent's hook input | specification D3; not documented | **Contradicted**: a native subagent (`invoke_subagent`) ran as its own conversation inside the same agy process, with its own `SessionStart`, `PreToolUse`, `PostToolUse` and `Stop`. Its input has exactly a top-level conversation's keys and no parent marker; it differs only in an empty `lastUserInput`. While it ran, the parent's `Stop` had `fullyIdle: false`. Its host-tool call carried `toolSummary` too. The same shape appeared in both projects of 659's second run: `lastUserInput` was empty in every subagent hook, and non-empty in every top-level `SessionStart` and `PreToolUse`. Since 659 the host serves only the agy session's first prompted conversation, so the subagent is denied at `PreToolUse` (see the limit above). The second run confirmed it on graftling's host ("not the served conversation") |
| `ANTIGRAVITY_*` variables (`ANTIGRAVITY_LS_ADDRESS`, `ANTIGRAVITY_CSRF_TOKEN`, `ANTIGRAVITY_AGENTAPI_EXE`, `ANTIGRAVITY_SOURCE_METADATA` with a `tool` field in a tool call) | specification D1.2, D3; the documentation names only `ANTIGRAVITY_EXECUTABLE_DATA_DIR` (Sidecars) | In the hook environment the only one is `ANTIGRAVITY_CONVERSATION_ID`. None of the named variables appears there; a model tool call's environment was not observed |
| `trustedWorkspaces` gates a workspace's hooks | docs: Settings (the CLI's `trustedWorkspaces`); that it gates plugin hooks is the specification's | Not tested: the hooks ran in a workspace the user had been asked to trust, and no untrusted run was tried |
