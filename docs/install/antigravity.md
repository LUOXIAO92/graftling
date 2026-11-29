# Google Antigravity host

This makes an interactive Google Antigravity conversation the host of its child
Agents: the Antigravity CLI (`agy`), the Antigravity 2.0 desktop app or the
Antigravity IDE. Back to the [README](../../README.md).

**Status.** Implemented to Antigravity's documented workspace-plugin contract, and run
for real in interactive `agy` CLI sessions on macOS: calls served, Claude children,
notices, the refused `antigravity` child and the denied native subagent. Where agy
differs from the documentation, this guide describes what agy does
([Plugin contract](#plugin-contract)). The 2.0 desktop app and the IDE use the same
plugin files and have not been tried on any machine.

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
`settings` do ([Claude Code](claude-code.md#minimal-configuration)). `runtimes` maps
`codex`, `dsh` or `pi` to that driver's settings, exactly as in the Claude Code host's
`claude-host.json`; a Runtime without an entry has no driver. Claude children are
available without an entry. `config.yml` for connections and presets goes in the data
root ([Configuration](../configuration.md)).

## Start it

1. Open the project in Antigravity (for the CLI, start `agy` in the project directory
   yourself).
2. Trust the workspace when Antigravity asks. Antigravity's documentation says a
   workspace plugin's hooks run only in a trusted workspace; the CLI records it in its
   `trustedWorkspaces` setting. A run in an untrusted workspace has not been tried.
3. Make sure the plugin `graftling` is enabled (the CLI's `/plugin`, the app's
   *Customizations > Installed*).

The model sees the tool as `mcp_graftling_graftling_subagents` (Antigravity names a
plugin's server `<plugin>_<server>`; the agy CLI shows it on screen as
`McpGraftlingGraftlingSubagents`), or calls it through Antigravity's `call_mcp_tool`
with `ServerName` `graftling_graftling` and `ToolName` `subagents`. The hooks associate
either form; a tool named `subagents` on any other server is left alone. Only the eager
form has been seen in a real session.

## How a call is verified

- Antigravity starts the MCP server. The server refuses to serve, and answers every
  call with its reason, when it has no live parent, when it runs under a managed child
  Agent (`GRAFTLING_CONNECTION`, `GRAPHTRAJ_CLI_CONNECTION`, graftling's member run
  marker) or a model's tool call, when its working directory is not the configured
  `cwd`, or when another host serves the project (`host-busy`). It records the process
  that started it. In the agy CLI the MCP server and every hook command are direct
  children of the `agy` process.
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
  it with the user's prompt (a non-empty `lastUserInput`). agy can run the first
  `SessionStart` while it is still starting the server, before the host listens, so the
  hook may find no live channel; the first prompted `PreToolUse` then binds the
  conversation. Every other conversation's call is denied at `PreToolUse`
  (`decision: "deny"` with the reason), and so is a call without a prompt while no
  conversation is bound.
- This is how an Antigravity subagent (`invoke_subagent`, `/swarm`) is kept out. In real
  agy sessions a subagent ran as its own conversation in the same agy process, with the
  same hook input keys, an empty `lastUserInput` in every hook, and no parent marker. A
  subagent whose hook input has a `rootConversationId` other than its `conversationId`,
  or a `parentConversationId`, is denied as well.
- **Limit.** A second conversation of your own in the same agy process is denied too. Exit
  agy and start it again in the project folder. The binding lasts as long as the host,
  which is the agy process.
- On success `PreToolUse` answers `allow`, which leaves your own approval rules in
  force; it never answers `auto_approve`.

## Notices

Children's ends and approval requests reach you the way graftling already delivers
them (`PUBLIC_API.md` section 4): a `wait` returns them, `status` shows them, and what
neither consumed comes once with the next `subagents` result the host executes as
`main_notices`, a failed one included (in a real agy session a refused `create`
carried it); a call refused before it runs carries none. If that call is cancelled or
the client is gone, the notices go back to pending. No sidecar runs and nothing sends a
message into an idle conversation: Antigravity starts no model turn because of
graftling.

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
  variable ([`PUBLIC_API.md`](../../PUBLIC_API.md) section 3.1).

## Plugin contract

graftling follows Antigravity's documentation (Plugins, Build plugins, Customization
discovery, MCP, Lifecycle hooks, Settings) for these names. The agy CLI on macOS behaved
as described here; the 2.0 app and the IDE have not been tried.

- Workspace plugins live in `<project>/.agents/plugins/<plugin>/`, with `plugin.json`,
  `mcp_config.json` and `hooks.json` at the plugin root, shared by the CLI, the 2.0 app
  and the IDE.
- `plugin.json` needs only `name` (kebab-case). `mcp_config.json` holds
  `mcpServers.<key>` with `command`, `args`, `cwd`, `env` and per-tool
  `tools.<name>.eager`.
- A plugin's server is named `<plugin>_<server>`. An eager tool is
  `mcp_<server name>_<tool>`; a lazy one is called through `call_mcp_tool`
  (`ServerName`, `ToolName`, `Arguments`).
- `hooks.json` maps a group name to events, and several groups can share one file.
  `PreToolUse` and `PostToolUse` take `{matcher, hooks}` with a regular-expression
  matcher on the tool name; `SessionStart` and `Stop` take a flat handler list. A
  handler is `{type: "command", command, timeout}`, run through a shell with the plugin
  root as its working directory.
- Hook input arrives on stdin. Every event has `artifactDirectoryPath`,
  `conversationId`, `cwd`, `hookEventName`, `lastUserInput`, `modelName`,
  `transcriptPath` and `workspacePaths`. Tool events add `stepIdx` and `toolCall`
  `{args, id, name}`, and agy adds `toolSummary` to `args`. `PostToolUse` adds `error`
  (the tool's error text, empty on success). `Stop` adds `continuationActive`, `error`,
  `executionNum`, `fullyIdle` and `terminationReason`; it runs after every turn
  (`terminationReason` `NO_TOOL_CALL`), not only when a session ends, and while a
  subagent runs the parent's `Stop` has `fullyIdle: false`.
- Hook output goes to stdout: `PreToolUse` answers `{decision, reason}`, where the
  documentation says `allow` defers to the user's policy and `deny` blocks; `{}` answers
  `PostToolUse` and allows a `Stop`; the documentation says a non-zero exit fails open.
  Neither of the last two documented behaviours has been observed.
- In the hook environment the only `ANTIGRAVITY_*` variable seen was
  `ANTIGRAVITY_CONVERSATION_ID`; `ANTIGRAVITY_LS_ADDRESS`, `ANTIGRAVITY_CSRF_TOKEN`,
  `ANTIGRAVITY_AGENTAPI_EXE` and `ANTIGRAVITY_SOURCE_METADATA` did not appear there. A
  model tool call's environment, where graftling expects `ANTIGRAVITY_SOURCE_METADATA`
  with a `tool` field, has not been observed. Children never receive any
  `ANTIGRAVITY_*` variable either way ([Refusals](#refusals)).

## Troubleshooting

- `authority-denied` naming `trustedWorkspaces`: no hook of the plugin has reached the
  host in this session. Trust the workspace, enable the plugin and start a new
  conversation. The message is also in `host.log`, once.
- `PreToolUse` denied with "not running": the host did not start; its reason is in
  `host.log` beside `antigravity-host.json`.
- `PreToolUse` denied as not the served conversation: the host serves only the first
  prompted conversation of the agy process, so a native subagent or a second
  conversation of your own is denied. Exit agy and start it again in the project folder.
- `host-busy`: another host (an Antigravity or Claude Code host) serves the project's
  channel. Close it, or give one of them its own `root` and `channel_file`.

## Windows

Not tried. The generated hook command is quoted for `cmd.exe`, and the server is
started like the Claude Code host's on Windows (a venv's base interpreter). The host does
not read other processes' environments on Windows, so there only the hook command itself
refuses a tool call's environment.
