# Google Antigravity host

Run an interactive Google Antigravity conversation as the host for child Agents—through
the Antigravity CLI (`agy`), the Antigravity 2.0 desktop app, or the Antigravity IDE.
(See the [README](../../README.md) for an overview.)

**Status.** Built to Antigravity's documented workspace-plugin contract and run for real
in interactive `agy` CLI sessions on macOS: calls served, Claude children, notices and the
denied native subagent. Where `agy` differs from the
documentation, this guide describes `agy`'s observed behavior
([Plugin contract](#plugin-contract)). The 2.0 desktop app and the IDE use the same
plugin files and have not been tried on any machine.

**What graftling starts.** As a host, the only Antigravity command graftling runs is
`agentapi send-message` into the conversation it already serves ([Notices](#notices)). Any
host—this one, Claude Code, Codex, Pi or DSH—can also run managed `antigravity` children:
each is the official, unmodified `agy acp` ([Antigravity as a child](#antigravity-as-a-child-agy-acp)).
graftling never runs `agy -p`, `agentapi new-conversation` or the SDK, and never reads,
copies or forwards agy's login.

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
| `<project>/.agents/plugins/graftling/hooks.json` | the hook group `graftling`: `SessionStart`, `PreInvocation`, `PreToolUse`, `PostToolUse`, and `Stop`, each invoking `python -P -m graftling.antigravity.hook --config <host configuration> <event>` |
| `<project>/.agents-control/antigravity-host.json` | the host configuration: `root`, `cwd`, `channel_file`, `settings`, and optional `runtimes` |
| `<project>/.agents/plugins/graftling/register_agentapi.py` | the standard-library-only `agentapi` registration the hooks ask a conversation to run ([Getting agentapi](#getting-agentapi)); written with `--no-sidecar` too |
| `~/.gemini/config/sidecars/graftling-<16 hex digits>/sidecar.json` | the managed Sidecar, with only `command` (this Python), `args` (`-P -m graftling.antigravity.host sidecar --project <absolute project>`), `restart_policy: "on-failure"` and `description`; Antigravity runs it in that folder ([Notices](#notices)) |
| `~/.gemini/config/config.json` | `"sidecars": {"graftling-<16 hex digits>": {"enabled": true}}`, merged into the file; every other setting and Sidecar stays |

The Sidecar id is derived from the project's absolute path, so each project has its own.
`--gemini-config-dir <dir>` puts the two Sidecar files in `<dir>` instead of
`~/.gemini/config` (resolved when the command runs), and `--no-sidecar` writes neither;
use it for a throwaway project that must not touch your Antigravity configuration. If
`config.json` does not hold a JSON object, or its `sidecars` is not one, nothing is
written. To remove the Sidecar again (the plugin files stay):

```sh
"$AGENTS_PYTHON" -m graftling.antigravity.host uninstall --project /path/to/project  # same --gemini-config-dir, if you used one
```

It removes that project's `sidecar.json` (and its directory when nothing else is in it)
and its `config.json` entry, nothing else, prints the changed paths, and changes nothing
when run again. On Windows no Sidecar is written ([Windows](#windows)).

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
- On success, `PreToolUse` answers `allow` when the host omits `decision` (keeping your
  own approval rules intact), or forwards a host-supplied `decision` in `allow`, `deny`,
  `ask`, or `force_ask` together with a non-empty string `reason`. It never answers
  `auto_approve`: any unsupported `decision`, non-object reply, or non-string `reason`
  fails closed with `deny` and a single diagnostic line on stderr.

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
begins stopping. When Antigravity starts the server with `ANTIGRAVITY_*` variables, the
host keeps them and `PATH` for this command only; children still receive none. It runs
`ANTIGRAVITY_AGENTAPI_EXE` when that names a file, else `agentapi` on that `PATH`; when
that file is the `agy` CLI itself (named `agy`, as real `agy` sets it), the command is
`agy agentapi send-message`. Only exit code 0 marks the
notices delivered. If `agentapi` is not found, takes longer than 30 seconds or exits
non-zero, the notices go back to pending and `host.log` gets one
`subagents-notice push failed` line naming the reason (never a variable's value); they
then arrive by `wait`, `status`, `main_notices` or the next push. A failed push is not
retried on its own.

### Getting agentapi

The real `agy` CLI starts the server with no `ANTIGRAVITY_*` variable and no `agentapi` on
`PATH`. The host then starts without `agentapi`; it claims no notice and
writes no failure line until it gets one, in memory, in one of two ways:

1. **The managed Sidecar** (the main path). Antigravity starts the Sidecar that
   `configuration --write` enabled, with `agentapi` and its variables. The Sidecar checks
   the project's channel file every second and registers with each new live host that
   has no usable `agentapi`; it ends when Antigravity, its parent, ends or on `SIGTERM`.
   It starts no process, opens no socket and never creates a conversation. It keeps a
   usable `agentapi` the host already holds, and does not replace stale values while the
   same host lives (see [Limits of the handshake](#limits-of-the-handshake)).
2. **One command in the conversation** (the fallback, for example with `--no-sidecar`).
   While the host has no usable `agentapi`, the `SessionStart` and `PreInvocation` hooks
   of the served conversation answer, once per conversation, with
   `{"injectSteps": [{"systemMessage": {"systemMessage": ...}}]}`: a message asking the
   model to run, with `run_command` in the standard sandbox,
   `/usr/bin/python3 -I <project>/.agents/plugins/graftling/register_agentapi.py --config
   <host configuration>` (`python3` on `PATH`, else graftling's Python, where there is no
   `/usr/bin/python3`). The standard sandbox may refuse to run a virtual environment's
   Python that links outside the workspace, but runs the system Python on this script,
   which needs nothing beyond the standard library and speaks the same handshake as
   `"$AGENTS_PYTHON" -m graftling.antigravity.host register-agentapi --project <project>`.
   A native subagent, another conversation, or a conversation already asked gets `{}`,
   and so does every conversation once the host has `agentapi`. You may also run that
   command yourself from the conversation's shell. It replaces what the host holds, so
   running it again refreshes stale values.

Both hand the variables over through three entries the host keeps beside its channel
file while it serves (`channel.json.agentapi-lock`, `-in` and `-out`, mode 0600, removed
when it stops): two FIFOs, which pass data through the kernel only, and an empty lock
file. They follow `channel_file`, so with `GRAFTLING_DATA_ROOT` they are in the data
root. No socket is used, because macOS Seatbelt's standard sandbox refuses sockets but
allows FIFOs in the workspace and `/tmp`. No regular file and no log line ever holds a
value; the caller checks each entry it opened (kind, owner, mode 0600) before writing.

The caller locks a byte of the lock file derived from the SHA-256 of its request's
content, and the host takes the owner of that lock from the kernel as the caller, so a
process that learns another caller's byte cannot get a different request attributed to
it. The host then accepts only:

- a caller started by the Antigravity process that started the host, and not one
  started under the host (a child Agent or its tool);
- when the caller names its conversation (`ANTIGRAVITY_CONVERSATION_ID`), the
  conversation the host serves. This guards honest callers only: a command can leave
  the variable out and is then taken like the Sidecar;
- an `agentapi` (named by `ANTIGRAVITY_AGENTAPI_EXE` or found on the handed-over `PATH`)
  that a sandboxed process could not have planted or changed, because the host runs it
  outside any sandbox: a regular file, it and its directory owned by you or root and not
  writable by group or others, and not inside the project, the data root or a temporary
  directory (`$TMPDIR`, `/tmp`, `/var/tmp`). The check is repeated before every push.

It passes on `ANTIGRAVITY_*` and `PATH` but not the caller's
`ANTIGRAVITY_CONVERSATION_ID` and `ANTIGRAVITY_SOURCE_METADATA`. As soon as it has them,
it pushes whatever is pending when the conversation is idle. `register-agentapi` exits
non-zero with one line naming the problem but no value, never a traceback: when its shell
lacks `agentapi`, `ANTIGRAVITY_LS_ADDRESS` or `ANTIGRAVITY_CSRF_TOKEN`, when no host is
running, when the host refuses it, when the system refuses the record lock (a sandbox may)
or another system call fails; `host.log` gets one line per attempt. The Sidecar logs such
a failure once and tries again on its next check.

### Limits of the handshake

- Any process of your user that runs outside every sandbox can open the 0600 entries.
  It could read a request line, and so the token, while it passes through the FIFO; it
  could equally read the environment of Antigravity's own processes.
- A model command in a conversation of the same Antigravity process, a native subagent
  included, can register by leaving out `ANTIGRAVITY_CONVERSATION_ID`. It can only name
  an `agentapi` outside the workspace and the temporary directories, owned by you or
  root and not writable by others.
- The Sidecar does not replace a usable `agentapi` the host holds. If Antigravity
  changed its address or token while the host lives, pushes fail and the notices arrive
  the other ways until you run `register-agentapi` in the conversation, which replaces it.
- With a data root outside the workspace and `/tmp`, the standard sandbox may refuse the
  handshake entries there.

All of this has been run only with stand-in processes ([Plugin contract](#plugin-contract)).

## Stop it

When Antigravity closes the server's input or terminates it with `SIGINT` or `SIGTERM`,
the host removes its handshake entries, stops pushing notices, then stops every running child within 10 seconds, holds
their outcomes for the next startup, and records the stop in `host.log`.

## Refusals

- No child Runtime, child MCP server, or Codex tool shell ever receives an
  `ANTIGRAVITY_*` variable ([`PUBLIC_API.md`](../../PUBLIC_API.md) section 3.1), and that
  includes an `antigravity` child.
- An `antigravity` connection in `config.yml` that sets `home`, `provider`, `base_url` or
  `api_key_env` is refused at `create` (`invalid-config`): agy runs with its own login and
  endpoint, which graftling never reads or replaces.
- An `antigravity` `create` whose `reasoning_effort` contradicts the thinking level its
  `model` id already names (for example `gemini-4-neon-high` with `low`) is refused
  (`invalid-reasoning-effort`).

## Antigravity as a child (agy acp)

Any host can run managed Antigravity children with `create` and `"runtime": "antigravity"`.
Each execution starts the official `agy acp --stdio` (the Agent Client Protocol on stdio), with its
own process tree and the child's working directory; agy runs its own agent loop and login.

**Status.** Shown by stand-in tests: create, `models`, several turns, `send` and `resume`
through `session/load`, the child's own MCP channel and its kernel-PID check, permission
requests answered by the parent or a reviewer, `interrupt`, `retire`, and the Session v5
archive. The stand-in follows what a real `agy acp --stdio` (1.5.20, macOS) showed to a
standalone protocol probe (a client of its own, `tests/agy_acp_probe/steps.zsh`, not
graftling's driver); no graftling-managed child has run on a real `agy acp` yet. That real
`agy acp`:

- answered `initialize` with `loadSession: true`, no `mcpCapabilities`, and still ran the
  stdio MCP server given to `session/new` as its own child process, with the variables given
  for it (so the child's channel passes graftling's kernel-PID check);
- listed its models in `session/new` with the thinking level in each id, switched with
  `session/set_model`, and offered the level separately as the `thought_level` option;
- asked `session/request_permission` before a shell command and before an MCP tool call,
  with the options `allow` and `deny`; with `--sandbox` it asked for the command, ran it in
  its sandbox, and then asked again to run it outside (`BypassSandbox`);
- ended a prompt `cancelled` within 0.01 s of `session/cancel`, also with a permission
  request pending, and took the next prompt in the same Session;
- reported token usage only in the `session/prompt` result, with input and cached reads
  disjoint; no update named the model;
- replayed the conversation for `session/load` in a new process and continued it.

agy needs write access to its own data directory (`~/.gemini/antigravity-cli`): a host that
runs under an OS sandbox without it gets `session/new` refused.

**Enable it.** Add `antigravity` to the host's child Runtimes—`runtimes` in the Claude Code,
Codex or Antigravity host configuration, the `antigravity` key in a Pi or DSH host
configuration:

```json
"runtimes": {"antigravity": {"sandbox": true}}
```

Optional keys: `executable` (default `agy` on `PATH`; `models` and `create`'s model check
ask the same agy), `model` (default model id), `mode` (an ACP session mode id for every
child of this host: agy 1.5.20 offers `default`, `accept-edits`, `auto` and `plan`),
`sandbox` (`agy acp --sandbox`) and `add_dirs` (absolute directories, each passed as
`--add-dir`). Log in with `agy` yourself first; graftling does
not inspect or manage that login.

**Models.** `models` with `"runtime": "antigravity"` asks a fresh `agy acp` for this
login's models (no prompt is sent, so no quota is used; graftling removes the empty probe
session best-effort after closing `agy acp`). `create` runs exactly the `model` you name, or fails; without one, agy's current
model, shown as `resolved_model` in `status`. `reasoning_effort` sets agy's thinking level
(`low`, `medium`, `high`, `xhigh`).

**Approvals.** agy's permission requests wait for the parent: `requests` shows each one
(method `session/request_permission`, agy's options unchanged) and `reply` answers it with
`{"optionId": "allow"}`, `{"optionId": "deny"}` or `{"outcome": "cancelled"}`. A parent
approves one request at a time (an `allow_always` option is refused). agy also asks before
each MCP tool call, including the child's own `subagents` calls. When `mode` is `"auto"`
and no reviewer is configured, graftling answers `session/request_permission` locally
(preferring `allow_always`, else `allow_once`) without notifying the parent for calls
targeting only the child's own managed MCP server and its declared tools (`subagents` and
any extra host tools on that server, whether invoked directly as `mcp_<server>_<tool>` or
through `call_mcp_tool`), provided the call does not bypass agy's sandbox
(`BypassSandbox`) and agy offers an allow option; this path is verified by unit and
stand-in tests and has not yet been observed in a real `agy acp` session. Other MCP
servers, undeclared tools, other session modes, missing allow options, and `BypassSandbox`
requests still wait for the parent. A connection's reviewer, when set, is always asked
first (including in `"auto"` mode) and can approve only that one request, never a run
outside agy's sandbox (`BypassSandbox`), which stays with the parent.

**Limits.**

- Input sent while a turn runs starts the next turn when this one ends (ACP has no input
  into a running turn).
- `mode` is a host setting for all its Antigravity children; `create` cannot choose one.
- A workspace's graftling Antigravity host plugin, if agy loads it in the child, sees the
  child's member marker and does not act as a host there. Whether agy loads other
  workspace or user customizations into an `agy acp` child, and what
  `--include-default-customizations` changes, has not been checked on a real agy;
  graftling does not pass that flag.
- Event times in the archive are graftling's receipt times. The archived model is the one
  graftling selected; agy's updates name none.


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
  state `allow` defers to user policy, `deny` blocks, `ask` prompts for confirmation, and
  `force_ask` prompts regardless of cached approvals (the hook forwards only these four
  values from an authenticated host and never `auto_approve`); `{}` acknowledges
  `PostToolUse` and allows `Stop`; and the docs state that a non-zero exit fails open.
  Only `allow` and `deny` have been observed in real `agy` CLI sessions; forwarding of
  `ask` and `force_ask` is verified by stand-in and unit tests, and neither `ask` /
  `force_ask` nor the last two documented behaviors has been observed in a real session.
- In the hook environment, the only `ANTIGRAVITY_*` variable seen was
  `ANTIGRAVITY_CONVERSATION_ID`; `ANTIGRAVITY_LS_ADDRESS`, `ANTIGRAVITY_CSRF_TOKEN`,
  `ANTIGRAVITY_AGENTAPI_EXE`, and `ANTIGRAVITY_SOURCE_METADATA` did not appear there. The
  MCP server's own environment, from which the host takes `agentapi` and its variables for
  the [notice push](#notices), has not been observed. A model tool call's
  environment—where graftling expects `ANTIGRAVITY_SOURCE_METADATA` with a `tool`
  field—has not been observed. Children never receive any `ANTIGRAVITY_*`
  variable either way ([Refusals](#refusals)).
- From Antigravity's documentation: a Sidecar is declared in
  `~/.gemini/config/sidecars/<id>/sidecar.json` with the fields `command`, `args`,
  `restart_policy` and an optional `description`, runs in that folder and is enabled
  with `sidecars.<id>.enabled` in `~/.gemini/config/config.json`; a hook's
  `injectSteps` entry carries `{"systemMessage": {"systemMessage": <text>}}`.
- Seen in a real `agy` session in the standard sandbox: a conversation's `run_command`
  shell descends from the process that started the MCP server; a record lock on a byte
  beyond 2^32 of a file in the workspace or `/tmp` works; the real
  `ANTIGRAVITY_AGENTAPI_EXE` (mode 0755, owned by you, in Antigravity's application data
  directory) passes the host's executable check; the sandbox refuses to run a virtual
  environment's `bin/python` that links outside the workspace and the system
  directories but runs `/usr/bin/python3` on a standard-library script in the workspace.
  An earlier check found that it refuses sockets and allows 0600 FIFOs in the workspace
  or `/tmp`.
- Not yet seen in a real run: the Sidecar itself running and registering (and that it
  descends from the process that started the MCP server); the `PreInvocation` event with
  a flat handler list and the guidance reaching the model; FIFOs in a data root outside
  the workspace and `/tmp`; `send-message` without the caller's
  `ANTIGRAVITY_CONVERSATION_ID` and `ANTIGRAVITY_SOURCE_METADATA`.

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
- Notices only arrive with `wait` or the next result: the host has no `agentapi`. Check
  `host.log` for `subagents-notice agentapi registered` or a `handshake refused` line,
  check that the Sidecar is enabled in `~/.gemini/config/config.json`, or run
  `register-agentapi --project <project>` from the conversation's shell.

## Windows

An `antigravity` child has not run on Windows. Only its command line is checked, under an
emulation of Windows on macOS: a `.cmd` or `.bat` `agy` launcher runs through `cmd.exe`
with graftling's fixed arguments.

The host itself is not tried. The generated hook command is quoted for `cmd.exe`, and the server launches
like the Claude Code host on Windows (via the venv's base interpreter). Because the host
does not inspect other processes' environments on Windows, only the hook command itself
refuses a tool call's environment there. Windows has no FIFOs: `configuration` writes no
Sidecar, the hooks ask nothing, and `register-agentapi` fails with
`unsupported-platform`.
