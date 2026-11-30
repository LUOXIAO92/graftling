# Google Antigravity host

Run an interactive Google Antigravity conversation as the host for child Agents—through
the Antigravity CLI (`agy`), the Antigravity 2.0 desktop app, or the Antigravity IDE.
(See the [README](../../README.md) for an overview.)

**Status.** Built to Antigravity's documented workspace-plugin contract and run for real
in interactive `agy` CLI sessions on macOS: calls served, Claude children, notices, the
refused `antigravity` child, and the denied native subagent. Where `agy` differs from the
documentation, this guide describes `agy`'s observed behavior
([Plugin contract](#plugin-contract)). The 2.0 desktop app and the IDE use the same
plugin files and have not been tried on any machine.

**Antigravity is host-only.** graftling never launches Antigravity—not as a child, not
headless, and not via `agy -p`, ACP, `agentapi new-conversation`, or its SDK. The only
Antigravity command it runs is `agentapi send-message` into the conversation it already
serves ([Notices](#notices)). Any child Runtime named `antigravity` is refused before
anything is created or started, and nothing enables it ([Refusals](#refusals)).

## Prerequisites

- [uv](https://docs.astral.sh/uv/), which provides Python 3.12 or later.
- Antigravity installed and signed in by you as Google documents.
- A project directory to open in Antigravity (it does not need to be a Git repository).

## Install graftling

Install graftling once with uv as described in the [README](../../README.md#install):

```sh
uv tool install --managed-python "git+https://github.com/LUOXIAO92/graftling.git"
AGENTS_PYTHON="$(uv tool dir)/graftling/bin/python"
```

## Generate the plugin files

```sh
"$AGENTS_PYTHON" -m graftling.antigravity.host configuration --project /path/to/project          # preview
"$AGENTS_PYTHON" -m graftling.antigravity.host configuration --project /path/to/project --write  # write
```

Without `--write`, the command prints every file it would write without writing to disk.
With `--write`, it creates:

| File | Holds |
| --- | --- |
| `<project>/.agents/plugins/graftling/plugin.json` | the plugin's `name` (`graftling`) and `description` |
| `<project>/.agents/plugins/graftling/mcp_config.json` | the stdio MCP server `graftling`: this Python running `-P -m graftling.antigravity.host serve --config <host configuration>`, `cwd` set to the project, and `tools.subagents.eager: true` |
| `<project>/.agents/plugins/graftling/hooks.json` | the hook group `graftling`: `SessionStart`, `PreToolUse`, `PostToolUse`, and `Stop`, each invoking `python -P -m graftling.antigravity.hook --config <host configuration> <event>` |
| `<project>/.agents-control/antigravity-host.json` | the host configuration: `root`, `cwd`, `channel_file`, `settings`, and optional `runtimes` |

Running `configuration --write` again updates only what graftling owns and leaves
everything else intact: your `root`, `channel_file`, `settings`, and `runtimes`, other
servers in `mcp_config.json`, other hook groups in `hooks.json`, and other keys at any
depth. If an existing file does not hold a JSON object, the command aborts before writing
anything and names the file. Run it again after moving the project or reinstalling
graftling.

**Data root.** When `GRAFTLING_DATA_ROOT` is set to an absolute directory while running
`configuration --write`, `antigravity-host.json` and `host.log` are placed there, and that
directory also becomes `root` and holds the channel; otherwise they default to
`<project>/.agents-control` ([`PUBLIC_API.md`](../../PUBLIC_API.md) section 1.1).
Afterwards, the server reads only its configuration file.

**Children.** `settings` configures Claude children using the same keys as the Claude Code
host ([Claude Code](claude-code.md#minimal-configuration)). `runtimes` maps `codex`,
`dsh`, or `pi` to that driver's settings, matching the Claude Code host's
`claude-host.json`; any Runtime without an entry has no driver, while Claude children work
without an entry. `config.yml` for connections and presets goes in the data root
([Configuration](../configuration.md)).

## Start it

1. Open the project in Antigravity (for the CLI, start `agy` inside the project
   directory yourself).
2. Trust the workspace when Antigravity prompts. Antigravity's documentation states that a
   workspace plugin's hooks run only in a trusted workspace; the CLI records this in its
   `trustedWorkspaces` setting. Untrusted workspaces have not been tried.
3. Verify that the `graftling` plugin is enabled (via `/plugin` in the CLI, or
   *Customizations > Installed* in the app).

The model sees the tool as `mcp_graftling_graftling_subagents` (Antigravity names plugin
servers `<plugin>_<server>`; the `agy` CLI renders it as `McpGraftlingGraftlingSubagents`),
or calls it via Antigravity's `call_mcp_tool` with `ServerName` `graftling_graftling` and
`ToolName` `subagents`. The hooks associate either form while leaving any `subagents` tool
on another server untouched. Only the eager form has been seen in a real session.

## How a call is verified

- Antigravity launches the MCP server. The server refuses to serve—answering every call
  with the reason—if it has no live parent process, if it runs inside a managed child Agent
  (`GRAFTLING_CONNECTION`, `GRAPHTRAJ_CLI_CONNECTION`, or graftling's member run marker) or
  inside a model's tool call, if its working directory differs from the configured `cwd`, or
  if another host already serves the project (`host-busy`). It records the parent process
  that started it; in the `agy` CLI, both the MCP server and every hook command are direct
  children of the `agy` process.
- Each hook command communicates with the server over a local channel. The server accepts
  hooks only from processes started by that same live Antigravity process—never from
  processes under the server itself (such as a child Agent or its tools), and on macOS and
  Linux never from a process whose own or ancestor environment up to Antigravity carries
  `ANTIGRAVITY_SOURCE_METADATA` with a `tool` field (a model's tool call such as
  `run_command`). The hook command also refuses itself in that case on every platform.
- `PreToolUse` prepares the exact call (tool and arguments) for its `conversationId`; the
  MCP `tools/call` consumes it once; `PostToolUse` closes it; and `SessionStart` and `Stop`
  drop anything the conversation left unconsumed (`agy` fires `Stop` after every turn once
  its calls finish). Overlapping calls each clean up their own registration. Any call with
  no hook-prepared association is refused with `authority-denied`.
- `agy` adds a `toolSummary` string to every tool call's hook `args`, whereas MCP
  `tools/call` arguments omit it. Because this is Antigravity's own field, graftling drops
  `toolSummary` before matching arguments and strips it from MCP requests so it never
  reaches a feature. Every other argument must match exactly.
- The host serves a single conversation: the first whose `SessionStart` or `PreToolUse`
  reaches it with the user's prompt (a non-empty `lastUserInput`). Because `agy` can run
  the initial `SessionStart` while still starting the server—before the host is
  listening—that hook may find no live channel, in which case the first prompted
  `PreToolUse` binds the conversation. Every other conversation's call is denied at
  `PreToolUse` (`decision: "deny"` with the reason), as are unprompted calls while no
  conversation is bound.
- This blocks Antigravity's own subagents (`invoke_subagent`, `/swarm`). In real `agy`
  sessions, a subagent ran as its own conversation in the same `agy` process with the same
  hook input keys, an empty `lastUserInput` on every hook, and no parent marker. Any
  subagent whose hook input carries a `rootConversationId` differing from its
  `conversationId`, or a `parentConversationId`, is denied as well.
- **Limit.** A second conversation of your own in the same `agy` process is also denied.
  Exit `agy` and start it again in the project folder; the binding lasts as long as the
  host (`agy` process).
- On success, `PreToolUse` answers `allow`, keeping your own approval rules intact; it
  never answers `auto_approve`.

## Notices

Child completions and approval requests reach the served conversation once, by whichever
comes first:

- `wait` returns them and `status` shows them.
- The next `subagents` result the host executes carries anything still pending as
  `main_notices`, whether the call succeeded or returned an error (observed on a refused
  `create` in a real `agy` session); calls refused before execution carry none. If that
  call is cancelled or the client disconnects, the notices return to pending.
- When the conversation is idle—its turn has ended (`Stop`) and none of its calls is
  prepared or running—the host pushes the pending notices into it with
  `agentapi send-message <conversationId> <notices>`, which is expected to start a model
  turn (not yet observed in a real session). Notices that arrive during a turn go
  together in one message after that turn's `Stop`.

The push goes only to the conversation the host serves; nothing is sent before one is
bound, to a native subagent or another conversation, and no new push starts once the host
begins stopping. The host keeps the `ANTIGRAVITY_*` variables and `PATH` that Antigravity
started it with for this command only; children still receive none. It runs
`ANTIGRAVITY_AGENTAPI_EXE` when that names a file, else `agentapi` on that `PATH`. Only exit code 0 marks the
notices delivered. If `agentapi` is not found, takes longer than 30 seconds or exits
non-zero, the notices go back to pending and `host.log` gets one
`subagents-notice push failed` line naming the reason (never a variable's value); they
then arrive by `wait`, `status`, `main_notices` or the next push. A failed push is not
retried on its own.

The push has been run only with stand-in processes. Whether the server that `agy` starts
receives `agentapi` and its variables has not been observed (see
[Plugin contract](#plugin-contract)); without them every push fails and the notices
arrive the other ways.

## Stop it

When Antigravity closes the server's input or terminates it with `SIGINT` or `SIGTERM`,
the host stops pushing notices, then stops every running child within 10 seconds, holds
their outcomes for the next startup, and records the stop in `host.log`.

## Refusals

- Any `create`, `models`, `config.yml` connection or preset, host `runtimes` entry
  (Claude Code, Codex, Antigravity), or configuration key (Pi, DSH) naming `antigravity`
  is refused before any directory is created or process started—returning
  `unsupported-runtime` from a tool call, or `invalid-config` (or the host's own startup
  refusal) from configuration. The message states that Antigravity is supported only as an
  interactive host.
- No child Runtime, child MCP server, or Codex tool shell ever receives an
  `ANTIGRAVITY_*` variable ([`PUBLIC_API.md`](../../PUBLIC_API.md) section 3.1).

## Plugin contract

graftling follows Antigravity's documented conventions (Plugins, Build plugins,
Customization discovery, MCP, Lifecycle hooks, and Settings) for these entries. The `agy`
CLI on macOS behaved as described below; the 2.0 app and the IDE have not been tried.

- Workspace plugins live in `<project>/.agents/plugins/<plugin>/`, with `plugin.json`,
  `mcp_config.json`, and `hooks.json` at the plugin root (shared by the CLI, 2.0 app, and
  IDE).
- `plugin.json` requires only `name` (kebab-case). `mcp_config.json` defines
  `mcpServers.<key>` with `command`, `args`, `cwd`, `env`, and per-tool
  `tools.<name>.eager`.
- A plugin's server is named `<plugin>_<server>`. An eager tool is
  `mcp_<server name>_<tool>`, while a lazy tool is called via `call_mcp_tool`
  (`ServerName`, `ToolName`, `Arguments`).
- `hooks.json` maps a group name to events, and multiple groups can share one file.
  `PreToolUse` and `PostToolUse` take `{matcher, hooks}` with a regex matcher on the tool
  name; `SessionStart` and `Stop` take a flat handler list. Each handler is `{type:
  "command", command, timeout}`, run through a shell with the plugin root as its working
  directory.
- Hook input arrives on stdin. Every event provides `artifactDirectoryPath`,
  `conversationId`, `cwd`, `hookEventName`, `lastUserInput`, `modelName`,
  `transcriptPath`, and `workspacePaths`. Tool events add `stepIdx` and `toolCall`
  (`{args, id, name}`), with `agy` adding `toolSummary` to `args`. `PostToolUse` adds
  `error` (the tool's error text, empty on success). `Stop` adds `continuationActive`,
  `error`, `executionNum`, `fullyIdle`, and `terminationReason`; it runs after every turn
  (`terminationReason` `NO_TOOL_CALL`) rather than only at session end, and while a
  subagent runs, the parent's `Stop` reports `fullyIdle: false`.
- Hook output goes to stdout: `PreToolUse` returns `{decision, reason}`, where the docs
  state `allow` defers to user policy and `deny` blocks; `{}` acknowledges `PostToolUse`
  and allows `Stop`; and the docs state that a non-zero exit fails open. Neither of the
  last two documented behaviors has been observed.
- In the hook environment, the only `ANTIGRAVITY_*` variable seen was
  `ANTIGRAVITY_CONVERSATION_ID`; `ANTIGRAVITY_LS_ADDRESS`, `ANTIGRAVITY_CSRF_TOKEN`,
  `ANTIGRAVITY_AGENTAPI_EXE`, and `ANTIGRAVITY_SOURCE_METADATA` did not appear there. The
  MCP server's own environment, from which the host takes `agentapi` and its variables for
  the [notice push](#notices), has not been observed. A model tool call's
  environment—where graftling expects `ANTIGRAVITY_SOURCE_METADATA` with a `tool`
  field—has not been observed. Children never receive any `ANTIGRAVITY_*`
  variable either way ([Refusals](#refusals)).

## Troubleshooting

- `authority-denied` naming `trustedWorkspaces`: no plugin hook reached the host in this
  session. Trust the workspace, enable the plugin, and start a new conversation (the
  message also appears once in `host.log`).
- `PreToolUse` denied with "not running": the host did not start; check `host.log` beside
  `antigravity-host.json` for the cause.
- `PreToolUse` denied as not the served conversation: the host serves only the first
  prompted conversation of the `agy` process, so native subagents and any second
  conversation of your own are denied. Exit `agy` and start it again in the project folder.
- `host-busy`: another host (an Antigravity or Claude Code host) serves the project's
  channel. Close it, or give one of them its own `root` and `channel_file`.

## Windows

Not tried. The generated hook command is quoted for `cmd.exe`, and the server launches
like the Claude Code host on Windows (via the venv's base interpreter). Because the host
does not inspect other processes' environments on Windows, only the hook command itself
refuses a tool call's environment there.
