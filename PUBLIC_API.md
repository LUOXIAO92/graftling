# Graftling public interface

This is the stable interface of the `graftling` distribution (the `subagents`
tool; `agents` before 0.9.0) and the rules for its version number. Anything this document does not
list is internal: module layout, private names, the records under the data
root, driver settings documents, log text and the wording of error messages
may change in any release.

Items marked **planned** are fixed here only as public semantics. The Task
named after them implements them and records the final details in this file.

The version is `graftling.__version__`, defined in
`graftling/__init__.py`. This is the single source: the distribution
metadata, the MCP `serverInfo` and the Codex `clientInfo` read it. The DSH
plugin manifest `graftling/dsh/package.json` must repeat it, because an npm
manifest cannot import Python; the test
`test_mcp_server_version_is_the_single_package_version` fails when the two
differ.

## 1. What is public

### 1.1 Commands

**`subagents '<request JSON>'`** sends one request and prints one JSON document
on stdout. (The command was `agents` before 0.9.0.)

- The request is the progressive envelope described in 1.2 (`discover`,
  `describe`, `execute`).
- Exit status: `0` for a successful result, `1` when the result has failed
  (any `error` document, or an execution result marked failed), `2` for a
  command-line usage error.
- The CLI never takes an identity from its arguments. It forwards to the host
  that owns the calling process (`GRAFTLING_CONNECTION`). Without one, an
  installed host plugin (1.4) may claim the call. With neither, every request,
  including `discover`, fails with `authority-denied`.

**`subagents-mcp`** (`agents-mcp` before 0.9.0) is a stdio MCP server
(newline-delimited JSON-RPC 2.0).

- Methods: `initialize`, `tools/list`, `tools/call`, `ping`. Other methods
  return JSON-RPC error `-32601`; unparseable input `-32700`; a non-object
  message `-32600`; an unknown tool or non-object arguments `-32602`.
- `initialize` returns `serverInfo: {"name": "subagents", "version":
  <__version__>}` and echoes the client's `protocolVersion` (default
  `2025-06-18`).
- `tools/list` returns exactly one tool, `subagents` (`TOOL_NAME`), whose input
  is the 1.2 envelope. A child's entry adds the owner's extra tools (1.3).
- `tools/call` returns `content` (one text item with the JSON document),
  `structuredContent` (the same document) and `isError`.
- It forwards over the same owner connection as the CLI and refuses the same
  way without one.

**Independent hosts.** The host commands documented in the README and its host
notes (`install/`) are public with their documented flags:

- `python -m graftling.claude.host configuration --project <dir> --claude
  <path> [--write]` and `... serve --config <file>`. The written
  `.agents-control/claude-host.json` keys (`root`, `cwd`, `claude`,
  `channel_file`, `settings`, and since 0.1.2 the optional `runtimes`) and
  the documented `settings` keys are public. Since 0.14.1 `--claude` is optional and
  repeatable: each names a Claude Code executable the host accepts as its direct parent;
  without it, every executable `claude_executables()` finds is recorded, and none found is
  a usage error naming `--claude`. `claude` is one absolute path (a string, as before) or a
  list of them; one executable is written as a string, several as a list. `serve` accepts
  a parent whose real executable is one of them, or, for a recorded macOS Desktop App
  binary `<dir>/claude-code-fixed/<slot>/claude.app/Contents/MacOS/claude`, the same binary
  in another slot of that `<dir>/claude-code-fixed` (`claude_parent`), and pins the verified
  executable for that host's `context` steps. A refused parent is `authority-denied`, whose
  message starts with the parent's executable, the allowed ones and how to change them.
  The marketplace plugin's host records every executable found when its configuration has
  no `claude`. The plugin module starts no process at Claude Code's permission check
  (`tool.check`): it associates an allowed call at `tool.run`, before its MCP request, with
  every argument of the call (`arguments_file` included), and ends it at `tool.call`.
  Since 0.2.5, running `configuration`
  on a configured project updates only `command` and `args` of the `graftling` MCP
  server, the two `GRAFTLING_CLAUDE_HOST_*` variables, `cwd`, `claude` and the
  plugin files, and keeps everything else, `root` and `channel_file` included. If
  the configuration's recorded `cwd` differs from `--project`, a `root` or
  `channel_file` inside that old `cwd` goes to the same relative place under the
  project. Without `--write` it prints the kept paths and reads only the host
  configuration. An existing JSON file it reads that does not parse or hold an
  object raises `ValueError` naming it, and nothing is written. `settings`
  configures the
  host's Claude children. `runtimes` maps another Runtime's name to its
  driver settings: `codex` takes the document `graftling.codex.host
  --settings` takes (`adapter_request`, optional `evidence`, `connection`);
  since 0.2.0 `dsh` takes the DSH driver settings (section 2, DSH children)
  and runs in `cwd`; since 0.2.1 `pi` takes the Pi child settings below and
  runs in `cwd`. A Runtime without an entry has no driver (`create`
  fails with `unsupported-runtime`). At start the host refuses another
  Runtime name (`unsupported-runtime`), a `claude` entry
  or a non-object value (`invalid-config`), invalid Codex settings
  (`invalid-config`), invalid DSH settings or a missing or unsupported DSH
  (the DSH codes in section 2), a `pi` entry as below, and whatever
  `AgentControl.require_connections()` refuses, each with its own code.
  The `context` operation is the plugin's private channel; it exits 1 with one
  line on stderr unless Claude Code itself started it. Started by a process under
  the same Claude Code (such as its Bash tool), that line says so and names that
  Claude Code's pid; otherwise it names the running host's Claude Code as another
  session's, or the missing host (652). The plugin this
  `configuration` command writes associates and lists the `subagents` tool only;
  a package that adds its own tool writes its plugin as in 1.4.
  **Native Windows (647).** The files `configuration --write` generates are the way
  to host there; the marketplace plugin is not supported. On a real host (650,
  Claude Code 2.1.314) Claude Code failed the plugin's server before its `sh`
  launcher ran, with and without a `sh`, so the launcher's own refusal never
  surfaced. The plugin's module, which Claude Code runs there, says it instead
  (652): at session start, when `OS` is `Windows_NT`, it logs one line naming
  `configuration --write` (in print mode a `ui_log` event), appends the same line
  to `host.log` (`GRAFTLING_DATA_ROOT` when absolute, else
  `<Session cwd>/.agents-control`), prints it again for `/agents-context`, and
  associates and starts nothing (README *Known limits*). Run from a venv,
  the written `graftling` server's `command` is the
  venv's base interpreter and its `env` is `{"__PYVENV_LAUNCHER__": <the venv's
  python>}`, and the plugin's `context` call starts that base interpreter too, so no
  venv launcher process stands between Claude Code and the host; POSIX output is
  unchanged. On Windows a parent counts only when created before its child.
  A Claude child is refused on native Windows: `create`, and a resume or `send`
  that would start one, fail with `unsupported-runtime` before any setting is built
  or process started, because Claude Code has no OS sandbox there and graftling
  runs Claude children only inside it (decision of 2026-11-25). No variable,
  option or setting allows one.
- `python -m graftling.codex.host --settings <file> [--directory <dir>]
  [--output <file>] [--resume] <instruction>`. 0.8.0 (577): `--directory`
  is optional; without it the data root is `GRAFTLING_DATA_ROOT`, else
  `<Session cwd>/.agents-control` (`adapter_request.session_parameters.cwd`,
  which must be an existing absolute directory; only `.agents-control` itself
  is created). `--resume` finds the retained Session the same way. An unusable
  Session cwd or variable is refused naming `--directory` and
  `GRAFTLING_DATA_ROOT`. Since 0.1.2 the settings file
  may hold an optional top-level `runtimes` object: a Runtime name to that
  driver's settings. The host removes it before reading its own Codex
  settings. `claude` takes the documented Claude host `settings` keys;
  since 0.2.0, `dsh` takes the DSH driver settings (section 2, DSH children);
  since 0.2.1, `pi` takes the Pi child settings below;
  all run in `adapter_request.worktree_path` and are checked at start. A
  Runtime without an entry has no driver (`create` fails with
  `unsupported-runtime`). At start the host refuses another Runtime name
  (`unsupported-runtime`), a `codex` entry or a non-object value
  (`invalid-config`), invalid DSH settings or a missing or unsupported DSH
  (the DSH codes in section 2), a `pi` entry as below, and whatever
  `AgentControl.require_connections()` refuses. On a startup error it prints
  `{"error": {"code", "message"}}` and exits `1`.
- Since 0.2.14 this host adds a fixed passage after the parent's
  `developerInstructions`, on `thread/start` and `thread/resume`, naming the `subagents`
  tool (`mcp__graftling__subagents`; `agents` before 0.9.0) as how it creates and controls children and Codex's own `spawn_agent` as for when
  the user names it. Children's settings are unchanged and no native tool is removed.
  Which tool the model chooses can only be observed in a real run. The output shows it:
  - `run_summary`: once a Session has started, `main` prints
    `{"run_summary": {"agents_calls": N, "native_subagents": M}}` on stderr at the end of
    the run, whether it succeeded or raised, with a `note` when `N` is 0. `N` counts the
    entries of `operations`, so `discover` and `describe` do not count. It is the last
    stderr line, except that a `stop-unconfirmed` line, and its traceback when one is
    unwinding, comes after it. A refused start has none.
  - `native_subagents`: in `--output` and the result of `CodexHost.run`, one entry `{"id",
    "sender_thread", "receiver_threads", "status", "model"}` per `collabAgentToolCall` item
    with tool `spawnAgent` seen on `item/started` or `item/completed`, in its latest state
    and without its prompt. The first sighting prints `{"native_subagent": {..., "note"}}` on
    stderr, after `parent_session`. Codex 0.164.0's protocol schema documents this item, but
    no real run has shown it yet, so an empty list does not prove `spawn_agent` was unused.
  A native subagent is not a failure: stdout and the exit status stay as they were.
- A `runtimes.pi` entry of the Claude Code and Codex hosts (since 0.2.1) lets
  that host start Pi children without any GraphTraj Task. Its fields are the
  table *Pi child defaults* in 1.6, except `worktree_path`, which is the
  host's `cwd` (Claude) or `adapter_request.worktree_path` (Codex). These
  hosts have no Pi parent to inherit from, so:
  - `provider` and `model` are required. `create`'s `model`, `preset` and
    connection still choose per child (section 2). Without a declared
    connection, a chosen `model` is checked against the catalog of `pi` on the
    host's `PATH` in `PI_CODING_AGENT_DIR` (else `~/.pi/agent`), not against
    `executable` and `agent_dir`. If those differ, declare the connection's
    `models` (section 3).
  - `executable` defaults to `pi` on the host's `PATH`.
  - The other fields have the defaults in 1.6, where "the host's" means this
    Claude Code or Codex host.

  At start the host refuses with `invalid-config`, naming the field: an
  unknown field, `worktree_path`, a wrong type, a missing `provider` or
  `model`, or write access without a Git common directory. It also refuses
  with `invalid-config`, naming both paths, a data root inside the worktree
  (below). It refuses with `runtime-unavailable`, naming what is missing and
  the setting that fixes it: a missing Pi executable (`executable`); a
  `sandbox_python` that does not run or cannot import `agent_sandbox`
  (`sandbox_python`); `srt` or `node` not on the `PATH` the child gets, which
  is the host Python's directory followed by `sandbox_path` (`sandbox_path`);
  and an unset `api_key_env`. No message carries a credential value. A login
  file and Pi's catalog are not checked at start: a provider can authenticate
  through Pi's own `models.json`, and a catalog query can take 30 seconds.
  Those failures appear at `create`.

  **A `pi` entry needs the data root outside the worktree.** A Pi child must
  not read the data root (1.6) and the sandbox cannot deny a path inside a
  readable one, so every child would fail. For the Codex host, choose a
  `--directory` outside `adapter_request.worktree_path`. The Claude host's
  `configuration` command writes `root` as `<project>/.agents-control`, so set
  `root` in `claude-host.json` to a directory outside the project and move
  `config.yml` and any existing `control/`, `native/` and `sessions/` there
  with it. `channel_file`, the `host.log` two levels above it and the `--config`
  file are not under `root` and may stay in the project; they hold no
  credential, and a Pi child can read them there. Running `configuration
  --write` again keeps a `root` you set. Without a `pi` entry the default layout
  is unchanged.
- A refused Claude host start answers every call with `host-unavailable` (or
  the refusing check's own code) and writes one JSON line to
  `.agents-control/host.log`.
- The Pi host: the agents Pi extension's `--agents-config <file>` flag and
  that file's keys (1.6). The extension starts `python -I -m
  graftling.pi.host [--config <file>]` itself; its pipe protocol with the
  extension is private.
- The DSH host: the `GRAFTLING_DSH_CONFIG` variable naming that file and its
  keys (1.7). The agents DSH plugin starts `python -I -m graftling.dsh.host
  --config <file>` itself; its pipe protocol with the plugin is private.
- 0.12.0 (657): the Google Antigravity host: `python -m graftling.antigravity.host
  configuration --project <dir> [--write]`, `... serve --config <file>` and the hook
  command `python -m graftling.antigravity.hook`, with the files and keys of 1.8.
  0.13.0 (674): `... configuration --project <dir> [--write] [--gemini-config-dir
  <dir>] [--no-sidecar]`, `... uninstall --project <dir> [--gemini-config-dir <dir>]`,
  `... register-agentapi --project <dir> [--config <file>]` and `... sidecar --project
  <dir> [--config <file>]`, the managed Sidecar's `sidecar.json` and `config.json` entry,
  the hook event `PreInvocation`, the handshake entries beside `channel_file` and the
  plugin's `register_agentapi.py --config <file>` (1.8).
- 0.8.0 (577): the `GRAFTLING_DATA_ROOT` variable, an absolute directory,
  is the data root of every host that has no setting of its own, in place of
  `<project>/.agents-control`; it is created when missing (with its parents),
  and a relative or uncreatable value is refused naming the variable. Per host,
  first that applies: Claude Code, configuration `--write` material or `serve
  --config <file>`, then (marketplace plugin, `serve --project`) the variable,
  whose directory then also holds `claude-host.json` and `host.log` and whose
  `root` and `channel_file` are always that directory's, then
  `<project>/.agents-control`; Codex, `--directory`, the variable, then
  `<Session cwd>/.agents-control`; Pi, `--agents-config`, the variable, then
  `<Session cwd>/.agents-control` (1.6); DSH, `GRAFTLING_DSH_CONFIG`, the
  variable, then `<Session cwd>/.agents-control` (1.7); Antigravity (657), `serve
  --config <file>`, whose file `configuration --write` writes into the variable's
  directory when it is set (that directory is then also `root` and holds the channel)
  and else into `<project>/.agents-control` (1.8). It chooses only the
  directory; per-Runtime settings stay in each host's own file. It is not a
  channel variable: children inherit it (3.1). Every host stays a child when
  `GRAFTLING_CONNECTION` is present, whatever the variable says; the
  marketplace plugin's `serve --project` then refuses before writing a
  configuration. The plugin module passes the value it reads to the private
  `context` operation as `--data-root`.
- 0.8.0 (581): one installation serves every host. The Claude Code
  marketplace `graftling` ships inside the installed package: the package
  directory holds `.claude-plugin/marketplace.json`, whose plugin is its
  `claude-plugin/`; the repository root is no marketplace. The DSH plugin
  finds its own installation's Python (1.7). The install notes use
  `uv tool install "git+https://github.com/LUOXIAO92/graftling.git@<tag-or-commit>"`.

### 1.2 The `subagents` tool and its features

The tool is `subagents` (`TOOL_NAME`; `agents` before 0.9.0, with no alias). The
model sees it as `mcp__<server>__subagents`: `mcp__graftling__subagents` for
graftling's own server, and `mcp__plugin_graftling_subagents__subagents` under the
Claude Code marketplace plugin (1.4).

Every entry (MCP, CLI, host-registered function) takes the same envelope:

| Field | Type | Used by |
| --- | --- | --- |
| `action` | `discover` \| `describe` \| `execute` | all, required |
| `query` | string | `discover`; words that must all match |
| `feature` | string | `describe`, `execute`; required there |
| `schema` | boolean, default false | `describe`; return only the input schema |
| `arguments` | object | `execute`; this or `arguments_file` is required there |
| `arguments_file` | string | `execute`; path of a JSON file holding the arguments object (since 555) |

**Arguments from a file (555).** A caller with long arguments writes them once to a
UTF-8 JSON file holding one object and passes its path as `arguments_file`; after an
error it fixes only the file and calls again. Inline `arguments` may be given too:
their top-level fields replace the file's. The host, never the request, supplies the
directory the caller may read such a file from: `handle_request(request, execute,
files=<directory>)`, and `validate_envelope(request, files=...)` and
`read_envelope_arguments(request, files)` (1.3) for a host running its own features.
A relative path starts in that directory. The path is resolved, links followed, and must
be a regular file of at most 1 MiB inside it. Without a directory, `arguments_file` is
refused (`request.arguments_file: this host accepts no arguments file`). agents' own
hosts supply the caller's workspace: the verified native Session cwd on an owner
connection with native facts (Codex and DSH children, the DSH host), the project for the
Claude Code host, the worktree for Claude and Pi children and the Pi host's cwd. The
CLI's installed host plugins (1.4) receive none. Refusals (missing, outside, not a
regular file, too large, not UTF-8, invalid JSON with its line and column only, not an
object) name the path the caller gave, never the file's content. The content is only the
arguments object and is validated like inline `arguments`.

`discover` returns `{"features": [{"feature", "description"}], "describe":
{...}}`. `describe` returns `{"feature", "description", "input_schema"}`, or
`{"input_schema"}` with `schema: true`. `execute` validates `arguments`
against the feature's schema and returns the result document below.

Features and their arguments (`*` = required):

| Feature | Arguments | Result fields added to the Agent document |
| --- | --- | --- |
| `create` | `runtime*`, `instruction*`, `name`, `configuration`, `preset`, `provider` (since 609), `model`, `reasoning_effort`, `workspace` (see 2), `extra_fields` (object, section 5) | none; returns once the Agent is registered, never waits for its work |
| `models` | `runtime*`, `provider` (since 609) | not an Agent document: `{"runtime", "connections": [...]}`, see *`models`* below |
| `send` | `agent*`, `message*`, `reports_only` | `delivery: {at, delivery: submitted\|rejected\|unknown, error?}` when the Agent runs; in standby it continues the Session |
| `status` | `agent` | without `agent`: `{"agents": [document + "children": [...]]}`, the caller's visible hierarchy |
| `wait` | `agent*`, `timeout_seconds*` (finite, > 0) | `timed_out`; also ends early on an unanswered native request |
| `interrupt` | `agent*` | `interrupt: requested\|not-running\|already-requested\|stopped`, `scheduled`, `termination_confirmed` |
| `resume` | `agent*`, `message` (required in standby) | `resumed: false, reason: already-active` when it already runs |
| `requests` | `agent*`, `execution` | `requests: [native request document + "execution"]` |
| `reply` | `agent*`, `request*` (one document from `requests`), `response*` (explicit native response, or `{"answer"}` for a decision request) | the reply receipt; a repeat returns the first receipt with `duplicate: true`. Checked first under section 6 |
| `retire` | `agent*` | `retired: true`, `duplicate` on repeat; only this result carries `retired` (see *Retired Agents* below) |
| `ask_parent` | `kind*` (`decision` \| `resources`), `question*`, `timeout_seconds*` (finite, > 0) | `request`, `answer` (text or `null`), `timed_out`, on the caller's own Agent document; see 4 |
| `session_read` | exactly one of `agent` or `session`; `start`, `stop` (integers), `content` (`text` \| `tools` \| `all`, default `text`), `search` (string) | not an Agent document: the read document below (since 466) |

An unknown argument, a missing required one or an empty string is rejected.
Identity, permissions, working directory and parentage always come from the
host, never from arguments. `create`'s `workspace` only narrows the caller's
own working directory (section 2).

`interrupt` of a GraphTraj Task member returns the Runner's
`interrupt_status` for it and each descendant (`members`). A member reported
`interrupted` has its terminal execution record readable when the call
returns (`status` shows it idle with that outcome), unless that member also
carries `execution_record: pending`: its native turn was confirmed
interrupted, but its Worker had not written the record within the
interrupt's existing bound (or exited first). Wait for that end with `wait`.
The bound is not lengthened by this wait (474).

`ask_parent` is called by a
child about itself; a caller without an Agent reference is refused with
`authority-denied`.

**`models`** (609) lists, read only, what `create` can choose for one Runtime: each
connection `config.yml` declares for `runtime` (section 3), in name order, and its
models by provider. With `provider`, only the connections declaring exactly that
`provider`; none is `invalid-provider`, as at `create` (section 2, rule 4). With no
connection for the Runtime, the native default login is listed as one entry with
`connection: null`. A Runtime without a driver in this host is `unsupported-runtime`;
an invalid `config.yml` is `invalid-config`, and so is a connection `discover_models`
refuses with `ValueError` (a DSH provider it cannot route, 608), with the message `create`
gives for it: `Connection '<name>': ...`. The caller passes the same control check as
`create`. Each entry is queried with `discover_models` (1.3), synchronously, so a native
query may take up to about 30 seconds per connection; declared `models` avoid it. No
Agent, Session or execution is created, and the result's `agent`, `session` and
`execution` are `null`. `result` is:

```json
{"runtime": "pi", "connections": [
  {"connection": "pi-deepseek", "provider": "deepseek", "api_key_env": "DEEPSEEK_API_KEY",
   "status": "available", "message": "...",
   "groups": [{"provider": "deepseek",
               "models": [{"id": "deepseek-chat", "alias": "DeepSeek Chat", "supported_efforts": null}]}]}]}
```

`connection` and `provider` are the declared name and `provider` (`null` when not
declared); `base_url` and `api_key_env` appear when declared, the key as its variable
name only: no key value is read into the result. `status` and `message` are
`discover_models`'; `groups` are its `groups`, each model without the repeated
`provider` (a Claude entry may add `resolved_model`). An `unknown` status has no groups.

**`session_read`** reads one archived Session (1.5) without a file path.
`agent` selects that Agent's current native Session; `session` takes an archive
ID or a native Session ID. `content` chooses the view: `text` keeps message
events that carry conversation text, as text; `tools` adds tool calls and tool
results; `all` returns every archived event as stored, attached (ignorable)
records, reasoning and native copies included. `start` and `stop` take one
Python slice of that view, negative values counting from the end; without both a
read returns the last 5 (`[-5:]`). `search` is a case-insensitive literal
keyword matched against the view's text values; `start` and `stop` then narrow
the searched range (default: all of it). Positions count within the chosen
`content`, so read around a hit with the same `content`.

The result's `session` is the archive ID and `agent` the `agent` argument, if
given. `result` holds `session`, `content`, `total` (events in the view), `start`
and `stop` (the slice actually taken, normalized as Python does), and `omitted`
for `text` and `tools`, naming what was left out. A read adds `events` (each with
`index` in the view and `seq` in the archive; `text` items carry `type` and
`text`, `tools` items `type` and `content` blocks `text`, `tool-call` (`name`,
`arguments`) or `tool-result` (`content`, `is_error` when set), `all` items
`event`), `pending` (unfinished output in the same view; the drafts themselves
for `all`) and, when earlier events exist, `earlier: {start, stop}`, the page
before this one. A search adds `search`, `hits_total` and `hits` (`index`,
`seq`, `type`, `snippet`: the first match with up to 80 characters on each side), the
last 20 hits in the range, and `earlier_hits: {count, stop}` when more matched.
Every search also adds `outside_view` and `repeat`, so a narrow view never hides
matches silently. `outside_view` counts, over every archived event of the Session
(the scope of grepping its JSONL, whatever `start` and `stop` are, after redaction),
the matching events that only a wider `content` shows, per wider view: `{"tools":
n, "all": m}` for `text`, `{"all": m}` for `tools`, `{}` for `all`. `repeat` is one
sentence naming the `content` to search again with to get their positions, or
saying that nothing outside the view matches. Unfinished output is not searched.
`all` adds `header`, `revision` and, for imported old evidence, `legacy`: a read
returns its events sliced the same way, with their `total`; a search returns only
`{"total"}`. Credentials and control material
(keys or values naming a control key, socket, directory or request token) are
redacted everywhere, including what a search sees.

Who may read is the host's policy (`AgentControl(session_reads=...)`, 1.3). By
default a caller reads its own Session and those of its ancestors and
descendants: the Agents its parent chain reaches and the Agents it can see in
`status`, plus the root Session that created its top ancestor. A Session belongs
to the Agent whose recorded native Sessions include it. A caller with an Agent
reference that has no record here, or without either an Agent reference or a
Session, is refused with `authority-denied`, before any Session is looked up. A
Session that does not exist, is not archived (saving is off), cannot be opened or
may not be read is `not-found`, with the same message. Malformed slice values are
`invalid-input`.

`send`'s `reports_only` (boolean, default false): `true` delivers the message
only to collect results the Agent already holds; the Agent starts no new work.
A host or backend that cannot keep this limit rejects the request with
`not-implemented` instead of sending an ordinary message. agents' own backend
(`AgentControl`) cannot keep it and always rejects `true`; `false` or an
absent field is an ordinary `send`. A host that serves `reports_only` applies
its own rules for which Agents it accepts.

**Result document** of `execute`:

```json
{"action": "...", "agent": "...", "session": "...", "execution": "...",
 "message": null, "result": {"...": "..."}}
```

`agent`, `session` and `execution` are stable references or `null`.
`result` is the **Agent document** plus the feature's own fields:

- `agent`, `name`, `runtime`, `preset`, `configuration`, `connection`, `model`,
  `reasoning_effort`, `review` (the choice made at `create`, see 2), `workspace` (the
  assigned directory, `null` for the host's cwd), `state` (`active` or
  `standby`), `parent`, `creator` (`host`, `agent`, `session`), `host`,
  `session`;
- while running: `execution`, and when present `stopping`, `diagnostic`,
  `pending_requests` (count of unanswered native and decision requests);
- after an execution has ended: `last_result` with `id`, `outcome`
  (`completed`, `interrupted`, `failed`), `last_message` (always the stored last
  message, whatever `notification` says, 477), `error` (`code`,
  `message`), `terminal_confirmed`, `ended_at`, and when present
  `termination_confirmation`, `runtime_exit`, `notification` (see 4);
- `retired_at` once retired.

**Retired Agents.** `state` says only whether an execution is running:
`active` while one runs, `standby` otherwise. It does not reflect retirement.
`retire` requires standby (`active` otherwise), so a retired Agent always
reports `state: standby`, with `retired_at` set; read `retired_at`, not
`state`, to tell whether an Agent can still be continued. The flag
`retired: true` appears only in the `retire` result (with `duplicate: true`
on a repeat); `status` and `wait` on a retired Agent still return its
document, with `retired_at` and without `retired`. A retired Agent is left
out of `status` without `agent` (a visible child of it is listed under its
nearest visible ancestor) and out of the names a `not-found` message
suggests; its control record and normalized Session v5 archive are kept
(`session_read` remains readable after retirement), while since 0.14.5
`AgentControl.retire` runs best-effort, idempotent native Runtime session
cleanup (`cleanup_native_session`, 1.3) outside the Agent lock for each
recorded native Session without failing retirement when the native file or
Runtime CLI is absent. `send`, `resume`, `interrupt`,
`requests` and `reply` on it fail with `retired`. The one exception is
`interrupt` on a retired Agent with an unconfirmed end: as for any standby
Agent, it confirms that end (`confirm_ended`, 1.3).

The Claude Code and Antigravity hosts may add `main_notices` to the outer document (see 4
and 1.8).

**Errors.** A rejected request returns `{"action": ..., "error": {"code",
"message"}}` and is marked failed. The `code` is stable; the message is for
people and models and may change. Codes in use:

| Code | Meaning |
| --- | --- |
| `invalid-input` | malformed request, unknown or missing field, empty value |
| `authority-denied` | no owning host, or the caller may not do this; also a `reply` that grants more than the request asked |
| `unsupported-runtime` | no driver for the requested Runtime in this host; also a Pi child on Windows (1.6) |
| `invalid-config` | rejected driver configuration (any `configuration` in an independent host), an invalid `config.yml`, or a driver that cannot run the selected connection |
| `invalid-preset` | `preset` is not declared, or uses another Runtime than `runtime` |
| `invalid-model` | `model` is not a candidate, cannot be verified, or contradicts the preset |
| `invalid-reasoning-effort` | `reasoning_effort` is not supported by the model or Runtime, or contradicts the preset |
| `invalid-provider` | `provider` is declared by no connection of `runtime`, or contradicts the preset's connection (since 609) |
| `ambiguous-connection` | several connections declare the Runtime (and `provider`, when given) and no preset selects one |
| `workspace-denied` | `workspace` lies outside the caller's own workspace (after resolving links) |
| `runtime-unavailable` | the selected connection's Runtime is not installed or not logged in on this machine |
| `review-unavailable` | the connection's reviewer failed the connectivity check at `create` (section 6); the message holds the cause |
| `not-found` | no such Agent visible to the caller |
| `retired` | the Agent is retired |
| `active` | the Agent must be in standby first |
| `starting`, `stopping` | the execution is between states; try again |
| `not-owned` | another process owns the running execution |
| `not-running`, `stale-execution` | no current execution for this request |
| `no-session` | no native Session to continue |
| `termination-unconfirmed` | an ended execution's processes cannot be confirmed gone |
| `not-implemented` | the host lacks this capability; the message names the gap |
| `request-not-accepted` | the owner channel did not accept the request |
| `archive-unavailable` | no longer returned since 0.2.0: every host archives when saving is on (384) |
| `host-unavailable`, `host-busy`, `session-exists`, `turn-running` | host start and ownership refusals |
| `start-failed`, `delivery-unknown` | a native start or delivery failed without a native code |
| `call-cancelled` | a host serving calls concurrently stopped this call's wait, because its caller cancelled the call or its client went away |

An execution that fails natively keeps the Runtime's own code and message in
`last_result.error` (for example `RUNTIME_REQUEST_FAILED`). Those codes belong
to the Runtime driver; the ones the README documents are public.

`call-cancelled` is rarely read as a result. The Claude Code hosts run each
`tools/call` on its own thread, so a long `wait` does not block another call, and
the other hosts run calls one at a time. An explicit cancel sends no response at
all, so that caller never sees the code. When the client's input ends, the waits
stop the same way and a response carrying the code is still written, for a client
that may be gone. A host or consumer using `pause` or `run_stoppable` receives it as
`CallCancelled`. Two identical calls running at once in a Claude Code host share one
association, and the second is refused with `authority-denied`; it can be retried
once the first ends.

Envelope validation errors in `discover`, `describe` and `execute`
(malformed envelope, unknown feature, `arguments` failing the feature's
schema) use the same structure, with `action` set to the envelope's `action`
and code `invalid-input`. Since 555 every problem of one request is returned
at once: the envelope's, the arguments file's and, when the feature is known, every
argument violation. The error then also holds `errors`, a list of `{"path",
"reason"}` (for example `{"path": "arguments.name", "reason": "expected string"}`),
and `message` joins them with `; `. The `subagents` function (`bind`,
`validate_request`) lists its problems the same way. An unmatched `anyOf` reports the
problems of the one alternative whose `type` the value has, else one problem naming
each alternative's. Before 388 they returned `{"error": "<text>"}`
without a code; the change is a fix under 7.

### 1.3 Python names

Public: `graftling.__version__` and the names in `graftling.__all__`:

- the tool: `TOOL_NAME`, `INPUT_SCHEMA`, `ACTION_FIELDS`, `tool_descriptor`,
  `validate_request`, `bind`, `unavailable`, `AgentsError`, `AgentsResult`,
  `Caller`, `Binding`, `Backend`, `Outcome`, `SessionArchive`;
- the backend: `AgentControl`, `RuntimeDriver`, `Run`, `ExecutionEvents`,
  `ACTIVE`, `STANDBY`. For a host holding notices (section 4, *Backend*):
  `AgentControl(hold_notices=...)` and its `held_notices`, `notice_open`,
  `settle_notice`, `settle_shown` and `close_notices`;
- configuration: `CONFIG_DEFAULTS`, `default_config`, `explicit_choices`,
  `read_config`, `write_config`, `read_connections` (section 3), and
  `discover_models(connection)`. `discover_models` takes one `config.yml`
  connection mapping (as `read_connections` returns it, or `{"runtime":
  ...}` for the native default login) and returns `{"runtime", "status":
  "available"|"unknown", "models": [{"id", "alias", "provider",
  "supported_efforts"}], "groups", "message"}`; DSH may add `provider_status`, and a
  Claude catalog entry may add `resolved_model`, the full id Claude starts
  for it (section 2, rule 5). `groups` (since 609) holds the same model
  records by provider, `[{"provider", "models": [...]}]`, providers in the
  order first seen (`[]` when `unknown`). The query uses the connection as a
  child of it would: `provider` filters the Pi and DSH catalogs and names a
  Claude or Codex connection's models (else `anthropic`, and for Codex the
  home's effective `model_provider`); `api_key_env` (a name) authenticates a
  Claude query as `ANTHROPIC_API_KEY`, a Pi query for the connection's
  `provider` through a private `auth.json` holding `$NAME`, and a DSH query;
  `base_url` routes a Claude and a DSH query. A Claude query with either keeps,
  like its child, no credential-class variable but `api_key_env` (3.1), so no
  host login reaches that endpoint. A Claude connection with `base_url` and no
  `api_key_env` raises `ValueError` before any process starts, and `models`
  reports it as `invalid-config`, as `create` does (613, section 2); with
  `api_key_env` the query, like its child, loads no user, project or local
  settings file. Codex lists its home's catalog
  without `base_url` or `api_key_env`; a Pi connection takes no `base_url`
  (section 2, *Drivers*). An unset key variable makes a Claude query
  `unknown`; Pi lists what it can authenticate without it.
  `supported_efforts` is a list or `null` when the Runtime does not enumerate
  them. A connection with `models` returns those without querying the
  Runtime. It never runs an inference turn and never returns credentials.
  A DSH query drops `DEEPSEEK_BASE_URL` and `DEEPSEEK_SEARCH_BASE_URL` and takes
  `base_url` and `api_key_env` from the connection, as a child does; DSH asks an
  endpoint for its list only at the official origin, so a custom `base_url`
  lists DSH's built-in models. A DSH connection whose `provider` is not
  `deepseek-official` gets the child's `llm-pi-ai` route (section 2, Drivers)
  and lists that provider's models from DSH's installed catalog, each with that
  `provider`; without `api_key_env`, or for a provider the installed DSH does not
  serve, `discover_models` raises `ValueError`. A Pi query reads the home (the connection's, else
  `PI_CODING_AGENT_DIR`, else Pi's default) from a private directory, so the
  home gains no file and its configured packages are not installed;
- the normalized Session archive (section 1.5): `read_session(path)` returns
  `{"header", "events"}` in version 5 form for version 4 and 5 files, and
  `validate_extra_fields(value)` checks an `extra_fields` container (section 5).
  `SessionArchive` takes the keyword `event_fields` (section 5).

Parts for building a host or a consumer on agents (since 0.2.2), also in
`graftling.__all__`. Each one's docstring states its arguments and results:

- stoppable calls, for a host serving tool calls concurrently: `pause` and
  `run_stoppable` wait, `stop_requested` asks, `on_discard` registers cleanup
  and `CallCancelled` is raised when the caller cancels or goes away;
- the owner connection, the authenticated local file transport of 1.1:
  `worker_connection` serves it (`close_seconds`, since 0.2.19, caps how long its
  close waits; the default waits as before), `connection_operation` exchanges one document
  over it, `record_lock_owner(descriptor, start=0, length=0)` proves a lock's owning
  process (`start` and `length`, since 0.13.0, choose the byte range asked
  about; the defaults ask about the whole file as before),
  `client_native_context` reads the caller's native Session facts and
  `verify_native_context` compares them with what the host expects;
- the progressive envelope of 1.2: `ENVELOPE_SCHEMA`, `validate_envelope(request,
  *, files=None)`, `handle_request(request, execute, *, files=None)`,
  `read_envelope_arguments(request, files)` (an `execute` request's arguments with its
  `arguments_file` read, 1.2), and `validate_schema(value, schema, path)` for the
  JSON Schema vocabulary agents uses. `files` is the directory the host lets this
  caller read an arguments file from; `None` refuses one. Since 555 `validate_schema`
  and `validate_envelope` raise `ValidationErrors`, a `ValueError` whose `errors` lists
  every `{"path", "reason"}`; `schema_errors(value, schema, path)` returns that list
  without raising. A host adds its own feature-level problems with
  `ValidationErrors(found.errors + its_own)` and returns `{"code": "invalid-input",
  "message": str(error), "errors": error.errors}` in one response;
- MCP server parts, the framing of `subagents-mcp`: `ConcurrentServer`,
  `ClientGone`, `mcp_serve`, `mcp_respond`, `mcp_result_response`,
  `mcp_error_response`, `mcp_tool_documents`;
- notices (section 4): `END_EVENTS`, `needs_parent`, `notice_id`, and
  `notice_text(event)`, the Runtime-independent Markdown a Main reads for one
  notice (section 4, "Notice text");
- processes and locks: `process_ancestors`, `process_executable`,
  `process_arguments`, and `exclusive_lock(path)`, the lock agents takes on its
  own record files; for an owner that recorded its Runtime's tool descendants
  (the owner-exited paragraph of section 4 describes the record and the rules),
  `read_tool_descendants(path)` returns the recorded entries (each a dict with
  integer `pid`, `uid` and `start`) and raises `OSError` or `ValueError` when the
  record is unreadable, and `stop_tool_processes(entries, marker, exclude,
  error=None)` stops those still alive with the same uid and start time, their
  current descendants and processes carrying exactly `marker`, never a pid in
  `exclude`, and returns `{found, stopped, remaining[, error]}`, each a list of
  `{pid, command}` with the command already redacted; on Windows `entries` are
  not used and the processes of the Job Object named `graftling-<marker>` (the
  tree graftling started the Runtime in) are stopped, and a marker with no such
  job is reported in `error` (637);
- `DECISION_METHOD`, the request method of `ask_parent` (section 4), and
  `within_workspace`, the check on `create`'s `workspace` (section 2);
- `native_session_files(root)`, the native Session files recorded under a data
  root (1.5), and (since 0.14.5) `cleanup_native_session(runtime, session_id, *,
  executable=None, runtime_home=None, cwd=None, session_file=None, timeout=30.0,
  conversation_endpoint=None)`:
  best-effort, idempotent cleanup of native Runtime storage strictly attributed
  to `(runtime, session_id)` across `antigravity`, `codex`, `claude`, `dsh` and
  `pi`. For `antigravity` with `runtime_home=None`, cleans any legacy
  `~/.gemini/graftling-children` storage and, for default-store sessions,
  `~/.gemini/antigravity-cli` (calling local `ConversationService/DeleteConversation`
  via `conversation_endpoint` — `(address, csrf_token)`, with `_conversation_endpoint`
  retained as a backward-compatible alias and `conversation_endpoint` taking
  precedence — or host environment when available, `agy conversations clean --yes
  <session_id>`, and removing remaining per-session files including
  `brain/<session_id>`); with an explicit `runtime_home`, cleans strictly inside
  `runtime_home`. Raises `ValueError` for an unsupported `runtime` or an
  empty/unsafe `session_id`; otherwise never raises for missing binaries,
  already-absent files or native CLI/RPC errors and returns `{"runtime",
  "session_id", "status": "cleaned"|"already_absent"|"error", "method",
  "removed": [...], "error"}`. Never reads, copies or removes user credentials,
  and never deletes or modifies graftling's normalized Session v5 archives;
- Runtime executions: `RuntimeAdapterError`, the protocols `RuntimeContext` and
  `RuntimeTurn`, `RuntimeExecutionResult`, `SessionStarted`,
  `credential_environment`, `child_environment`, `is_credential_name`, `CODEX_SHELL_EXCLUDE`
  (section 3.1).

Host shutdown (section 4, since 0.2.4), also in `graftling.__all__`:
`stop_owned(control)` interrupts what this process runs on one 10-second deadline
and returns the Agents it still owns; `exit_if_owned_unconfirmed(agents)` writes
their `stop-unconfirmed` line and ends the process, and returns when the list is
empty.

Parts for one Runtime or for the Session archive live in these packages, each
with its own `__all__`:

| Package | Names |
| --- | --- |
| `graftling.claude` | `ClaudeDriver`, `ClaudeExecution`, `collect_hook_event`, `hook_source`, `NativeCalls`, `REFUSAL_FILE`, `claim_channel`, `context_endpoint`, `ended_by_claude`, `log_replaced_channel`, `require_free_channel`, `serve_refusal`, `claude_host_plugin`, `kept_host_paths`, `write_adoption`; `claude_executables`, `configured_claude`, `claude_parent` (0.14.1; Independent hosts, 1.1) |
| `graftling.codex` | `CodexDriver`, `CodexManagedExecution`, `CodexAppServer`, `CodexExecution`, `CodexSession`, `CodexServerRequest`, `CodexRPCError`, `CodexAdapterError`, `CodexRuntimeContext`, `restore_codex_context`, `validate_codex_launch_request`, `reject_legacy_sandbox_config`, `codex_api_key_env`, `codex_connection_environment`, `find_native_session`, `project_access`, `validate_connection`, `in_thread`, `apply_tools` |
| `graftling.pi` | `PiDriver`, `PiExecution`, `current_connection`, `session_record`, `session_source`, `verify_main`, `pi_destination`, `apply_tools` |
| `graftling.dsh` | `DshDriver`, `DshService`, `DshError`, `DshExecution`, `bind_run`, `session_context`, `dsh_version_refusal`, `apply_tools` |
| `graftling.antigravity` | `AntigravityDriver`, `antigravity_child_driver` (unreleased, 678; 1.9); `AntigravityExecution` (unreleased, 682; 1.9); `archive_conversation`, `delete_conversation` (0.14.7; 1.9); `AntigravityCalls`, `verify_hook_caller`, `antigravity_plugin`, `tool_target` (0.12.0, 657; 1.8); `AgentapiEnvironment`, `NoticePush` (0.13.0, 670; 1.8); `AgentapiHandshake`, `register_agentapi`, `run_sidecar`, `handshake_paths`, `lock_byte`, `sidecar_id`, `sidecar_material`, `remove_sidecar`, `default_gemini_config_dir`, `executable_problem`, `temporary_directories`, `registration_command`, `registration_interpreter`, `registration_script`, `remove_registration_script` (0.13.0, 674; 1.8) |
| `graftling.sessions` | `SessionArchive` (the JSONL archive; `graftling.SessionArchive` is the interface a backend expects), `ConfiguredSessionArchive`, `JsonlSessionStore`, `archive_path`, `find_session`, `read_events`, `redact_session`, `SESSION_FORMAT_VERSION`, `INITIAL_COLLECTION_TYPE`, `append_stream_record`, `native_record`, `retain_native`, `snapshot_event`, `upgrade_event`, `upgrade_header`, `validate_header`, `validate_session`, `CodexJsonlArchive`, `CodexHistoryArchive`, `NativeInputError`, `rollout_record`, `codex_attachments`, `DshArchive`, `DshLiveFrames`, `attachment_refs`, `attempt_usage`, `collect_jsonl`, `PiArchive`, `AcpArchive` (unreleased, 678; 1.9), `import_native`, `import_sqlite`, `verify_sqlite` |

Session reading (since 466), the parts of `session_read` (1.2) for a host or a
consumer that authorizes by itself: `find_session(root, reference)` opens the
`JsonlSessionStore` under a data root for an archive ID or a native Session ID
(the latest archive retained for it), or returns `None`; `read_events(store, *,
start=None, stop=None, content="text", search=None, redacted=True)` returns the
`result` document of 1.2 and raises `ValueError` for malformed values;
`redacted=False` is for an owner reading its own files and leaves credentials in
place, search included. `redact_session(value)` applies the same credential and
control-material redaction to any JSON value. `JsonlSessionStore` gained
`events()` (a detached copy of the committed events) and `revision`.

`PiArchive` takes the optional keyword `private_paths` (since 0.2.7): an iterable of
further directories the caller keeps out of attachment copies (1.5).

`import graftling` loads none of these Runtime packages; each name loads
its code on first use. Every other submodule (`graftling.control`,
`graftling.claude.host`, `graftling.sessions.archive` and so on) is
internal, even where a public name is defined there: import a public name from
`graftling` or from the package listed above. The test
`test_every_public_name_is_listed_in_the_contract` keeps this list complete.

**Extending an execution class.** A consumer may subclass a public execution
class and replace these methods, keeping their arguments and results. Other
underscore methods and attributes stay internal.

| Class | Method | What it supplies |
| --- | --- | --- |
| `ClaudeExecution` | `native_settings(address)` | the native settings and MCP documents of the launch |
| `ClaudeExecution` | `bind_connection(resources)` | the address of the owner connection, opened in the `ExitStack` |
| `ClaudeExecution` | `record_process(pid, outcome=None)` | receives process facts |
| `CodexManagedExecution` | `bind_connection(connections, request, cwd)` | `(address, environment variable, MCP module)`, or three `None` |
| `CodexManagedExecution` | `session_archive(session)` | the collector for a started Session, or `None` |
| `CodexManagedExecution` | `uses_review()`, `review_approval(request)` | whether the host judges approvals, and the native response for one |
| `CodexAppServer` | `call(method, params, *, wait_for_session=False)` | sends one native JSON-RPC request (call it, not replace it) |
| `CodexAppServer` | `send_host_event(thread_id, event, text=None)` | starts or steers a loaded host thread with tool output `graftling`: `text` when given (GraphTraj passes `notice_text(event)`, 535), else the event's JSON |
| `CodexAppServer` | `send_host_event(..., *, delegation_from=None)` | with `delegation_from`, the same output as Codex's delegation output (`send_message_to_thread`, namespace `codex_app`, `<codex_delegation>` wrapper, `& < >` escaped): the TUI draws "Sent by Codex from task <delegation_from>" over the Markdown (535) |
| `PiExecution` | `prepare_launch(address)` | `(argv, environment)` of the launch |
| `PiExecution` | `provider_domain(source, provider)` | the model's network destination from the catalog in `source` |
| `PiExecution` | `bind_connection()`, `connection_environment(address)` | a context manager giving the address, and the variables that name it |
| `PiExecution` | `archive_collector(header, native)` | the collector for a started Session, or `None` |
| `PiExecution` | `record_process(pid, outcome=None)` | receives process facts |
| `DshExecution` | `prepare_launch()` | the launch environment, with the profile written |
| `AntigravityExecution` | `bind_connection()`, `connection_environment(address)` | a context manager giving the address (or `None`), and the variables that name it to the member's MCP server (unreleased, 682) |
| `AntigravityExecution` | `mcp_servers(address)` | the ACP `mcpServers` list of `session/new` and `session/load` (unreleased, 682) |
| `AntigravityExecution` | `own_mcp_tools()` | `frozenset[str]` of tool names exposed on `mcp_server` (default `frozenset({'subagents', *self.extra_tools})`); used for `mode == 'auto'` local approval of the child's own managed MCP channel (0.14.4) |
| `AntigravityExecution` | `archive_collector()` | the collector for the bound Session, or `None` (unreleased, 682) |
| `AntigravityExecution` | `record_process(pid, outcome=None)` | receives process facts, after the driver recorded them for the Run (unreleased, 682) |

A consumer may read and, before `run()`, set the attributes these classes
declare without an underscore (for example `request`, `directory`, `archive`,
`extra_fields`, `parent_notice`, `host_connection`, `independent`). A
`parent_notice(message, details)` set this way receives native requests, and a
driver binding an execution replaces it with its own. `PiExecution` also declares
`archive_private_paths` (since 0.2.7, default empty), which `archive_collector`
passes to `PiArchive` as `private_paths`.
Its request may name `project_root` (since 0.5.0, default `worktree_path`): the
directory against which `archive_collector` resolves relative attachment paths and
whose `.codex` it keeps out of the archive, as `PiArchive(project=...)` (1.5). A
consumer whose children work in a worktree of a larger project sets it to that project.

**Host tools beside `subagents` (551).** A host may serve its own MCP tools to an
independent child next to `subagents` as its extra tools: a sequence
of `(descriptor, callback)` pairs, where `descriptor` is an MCP tool document
(`name`, `description`, `inputSchema`; any name except `subagents`, which is the
only reserved name since 0.9.0) and
`callback(arguments)` returns an `AgentsResult`. graftling only lists and routes
these tools; each callback keeps its own authorization, and an `AgentsError` it
raises becomes a failed result. They are accepted by
`ClaudeExecution.configure_independent(..., extra_tools=)` (Claude's in-process
server), `agents_connection(..., extra_tools=)` (the same authenticated channel,
with the tagged request `{"tool": name, "arguments": {...}}`),
`CodexManagedExecution(..., extra_tools=)` and `CodexDriver(...,
extra_tools=factory)` with `factory(run)` returning the pairs for that Agent's
child, and likewise `AntigravityDriver(request, *, execution=AntigravityExecution,
extra_tools=factory)` and `antigravity_child_driver(settings, cwd, root=None, *,
execution=, extra_tools=)` (unreleased, 682), which put the table on the
execution's `extra_tools` before it runs. The owner lists them to the child's `python -m graftling.mcp` in
`GRAFTLING_EXTRA_TOOLS` (JSON descriptors). Without extra tools nothing changes.
`extra_tool_table(pairs)` (in `graftling.__all__`) returns the pairs by name, the
form `PiExecution.extra_tools` and `AntigravityExecution.extra_tools` hold, and raises `ValueError` for a malformed or
repeated entry or one named `subagents`.

**A create's `tools` / `disallowed_tools` (551).** Each Runtime package publishes
`apply_tools`, which a driver calls to put a create's tool choice into the
child's launch: `graftling.codex.apply_tools(config, tools, *, own_server=None,
own_tools=())` into the captured Codex config, `graftling.pi.apply_tools(request,
tools, own_server='graftling')` and `graftling.dsh.apply_tools(request, tools)`
into the launch request. Each raises `AgentsError` for an entry its Runtime cannot
express or that goes beyond the host's settings without authorization (section 2).

**The child's server name (551).** `ClaudeExecution`, `CodexManagedExecution`,
`DshExecution`, `PiExecution` and `AntigravityExecution` (unreleased, 682) declare `mcp_server` (default `graftling`): the
name an independent child's MCP server is registered under, so the child sees
`mcp__<mcp_server>__subagents` and its extra tools likewise. A consumer subclass
sets its own. Pi passes it to the child's extension as `GRAFTLING_MCP_SERVER`
(only when it is not the default; `childServer(environment)` in
`pi/extension.mjs` reads it, falling back to `graftling` for a malformed name).
Codex writes the owner's whole entry under that name, replacing a captured
server entry of the same name. Antigravity names the ACP `mcpServers` entry so,
and agy shows its tools as `mcp_<mcp_server>_<tool>`.

**`AgentControl` methods.** Besides `operate` (`bind`'s entry) a host may call
`create`, `send`, `resume`, `interrupt`, `wait`, `requests`, `reply`,
`ask_parent`, `retire`, `select`, `require_connections`, `hierarchy`,
`reference_hint`, `interrupt_owned`, `visible_agents`, `owns_running`, `unconfirmed_ends`,
`registration(agent)` (`{"host", "parent", "settings"}` of an Agent the host
recorded, or `None` for a missing or unreadable record; it checks no caller),
`confirm_ended(agent, caller, *, by=None)` (`by` is the identity recorded as
confirming: `{"host", "agent", "session"}`), `import_agent(record)`,
`configure_stopped(agent, settings, caller)`, `session_read(arguments, caller)`
and `may_read(caller, header)`, the default read policy of 1.2.

A host replaces that policy with `AgentControl(session_reads=policy)` (since
466). `policy(caller, header)` returns whether the verified `caller` may read the
archived Session whose header is `header`, and raises `AgentsError`
`authority-denied` for a caller it does not recognize. It is called first with
`header` `None`, before any lookup, so an unrecognized caller is refused before
anything about the Session is revealed; its answer to that call is ignored. GraphTraj's policy lets every verified
caller of its project read every Session archived in it.

**JavaScript files.** A package that places its own files beside the installed
`graftling` may import these exports. Everything else in these files, and
every other `.mjs` file, is internal.

| File | Exports |
| --- | --- |
| `graftling/pi/extension.mjs` | `childServer` (551), `loadHostSdk`, `registerAgents`, `registerAgentDisplay`, `registerNoticeDisplay` (536), `sessionEnvironment`, `startAgentHost` |
| `graftling/dsh/plugin.mjs` | `sessionEnvironment` |

### 1.4 Host plugins: the `graftling.hosts` entry point

A package can let the `subagents` CLI reach its host when the calling process has
no owner connection. It registers an entry point in the group
`graftling.hosts`. The entry point is a callable taking the current working
directory (`pathlib.Path`) and returning either `None` (this host does not own
the directory) or a dispatch function. The dispatch function receives one
validated action request (`{"action": <feature>, **arguments}`) and returns an
`AgentsResult`. The first plugin that returns a dispatch function handles the
call. GraphTraj uses it like any other package.

**A consumer's own variables: the `graftling.environment` entry point (since
0.5.0).** A package that starts Agents through graftling from its own processes
names its variables in the group `graftling.environment`, so graftling names none.
Each entry's name is a variable and its attribute says what it is: `connection`
for a variable that carries the package's own host channel, `prefix` for a name
prefix the package owns. No child Runtime, child MCP server or local reviewer
receives a `connection` variable, as with `GRAFTLING_CONNECTION`; a Claude or Pi
child also receives no name under a `prefix`. graftling reads only the installed
metadata and never imports the declaring package. Every installed entry applies in
every graftling process. For example:

```toml
[project.entry-points."graftling.environment"]
EXAMPLE_CONNECTION = "example:connection"
EXAMPLE_ = "example:prefix"
```

GraphTraj declares its hosted CLI channel and its prefix this way.

A package that runs its own members on graftling's execution classes keeps its own
names through these attributes, all since 0.5.0:

- `ClaudeExecution.connection_env` (default `GRAFTLING_CONNECTION`): the variable
  naming the owner channel when the consumer, not `bind`, supplies it.
- `CodexManagedExecution.mcp_server` (default `graftling`): the Codex MCP server name
  of the owner entry, so the model sees `mcp__<mcp_server>__<tool>`.
- `DshExecution.connection_env` (default `GRAFTLING_CONNECTION`) is also the one
  variable the DSH plugin row passes to its MCP server (the row setting `mcpEnv`).
- `registerAgents(pi, {server, displayServers})` in `graftling/pi/extension.mjs`: see
  the server name below. `displayServers` (default `[]` since 0.6.0, `['agents']`
  before) names further MCP servers whose `subagents` results the Pi display renders.

**The MCP server name (since 0.6.0).** Every Runtime names the tool the model sees
`mcp__<server>__subagents` (`mcp__<server>__agents` before 0.9.0). graftling registers
its own server as `graftling` on Claude Code, Codex, Pi and DSH (before 0.6.0:
`agents`, except Codex). A package that serves the subagents tool under its own server name tells graftling that name in the
same place it is registered, so that the review exemption, the display and the hook
matchers follow it:

- Python execution classes: the attribute `mcp_server` (default `graftling`) on
  `ClaudeExecution`, `CodexManagedExecution` and `DshExecution`. `ClaudeExecution`
  registers its in-process MCP server under it for an independent child, matches its
  `PostToolUse` display hook to `mcp__<mcp_server>__subagents` and exempts that tool from
  review; a consumer that supplies its own MCP configuration sets it to the name that
  configuration uses. `DshExecution` passes it to the plugin row (row setting
  `mcpServer`, default `graftling`) and to the review row.
- Pi: `registerAgents(pi, {server})` (default `MCP_SERVER`, `graftling`) registers the
  server under `server`; the display renders it and `displayServers`.
  `registerReview(pi, environment, server)` (default `graftling`) exempts only
  `mcp__<server>__subagents`. The extension's default export uses `graftling` for both.
- Claude Code host: `claude_host_plugin(..., server='graftling')`, below.
- The Claude display hook `graftling.claude.display.display_response(event, seen,
  server='graftling')` draws only `mcp__<server>__subagents` results.

The review exemption covers only that one server's `subagents` tool: a tool named
`subagents` on any other MCP server, and a tool named `agents` on any server, is
reviewed like every other tool (section 6).

**The Claude Code marketplace plugin.** Its MCP server key is `subagents` (`agents`
before 0.9.0), so Claude Code calls its tool `mcp__plugin_graftling_subagents__subagents`
and `/mcp` shows the server `plugin:graftling:subagents`. The plugin's name stays
`graftling`.

**A tool beside `subagents` in a Claude Code host (since 0.2.2).** A package whose
own Claude Code host serves another tool on the MCP server that serves `subagents` (so
Claude Code calls it as `mcp__<server>__<tool>`) declares that tool in two places.
There are no other extension points; GraphTraj declares its `tasks` tool this
way.

- `claude_host_plugin(directory, name, description, tools=(), server='graftling')`
  returns the host plugin's files, keyed by absolute path, and writes nothing:
  `.claude-plugin/plugin.json` and `hooks/hooks.json` as JSON values and
  `hooks/host_context.mjs` as text. `directory` is the plugin's directory
  (`.claude/skills/<name>`), `tools` the added tool names and `server` (since 0.6.0)
  the project's `.mcp.json` key of the server; the module handles only
  `mcp__<server>__<tool>` calls. A tool or server name that is not letters, digits,
  `_` or `-`, the tool name `subagents`, or a repeated name raises `ValueError`.
  The module's line `const TOOL = "subagents";` must equal `TOOL_NAME`, and each line
  the function rewrites must be there exactly once; otherwise it raises
  `RuntimeError` instead of writing an unchanged copy (since 0.9.0).
- `write_adoption(material)` (since 0.2.5) writes such a mapping of absolute path
  to text or JSON value. Text replaces the file. A JSON value merges into an
  existing file recursively over objects: a list or scalar replaces the existing
  value, and every key the value does not name stays. An existing file that does
  not parse or hold an object raises `ValueError` naming it, and nothing is written.
  Since 0.13.0 (674) each file is replaced in one step (a temporary file beside it,
  renamed over it, keeping an existing file's mode).
- `kept_host_paths(config, project, defaults)` (since 0.2.5) returns, for each key
  of `defaults`, the string the host configuration at `config` already holds, or
  the default. A value inside the configuration's `cwd`, when that differs from
  `project`, goes to the same relative place under `project`. It raises the same
  `ValueError`.
- `hook_source(event, cwd, *, native_id=None)` validates one native hook event and
  `collect_hook_event(archive, event, cwd, *, extra_fields=None, native_id=None)`
  (`native_id` since 0.2.20) collects its transcript under `cwd`. A host that owns
  the Session's channel passes `native_id`: the event must name that Session and its
  cwd is not compared, because a Bash `cd` moves it. Without `native_id`, the event's
  cwd must equal `cwd`. Either refusal raises `ValueError`.
- `NativeCalls(make_call, cwd, runner=None, tools=())` associates each native
  call with its Claude Session for the host. `make_call(session, cwd)` returns
  `call(tool, request)`, which returns an `AgentsResult`. The host passes
  `NativeCalls.context` as the receiver of its context channel and calls
  `NativeCalls.call(request, tool)` when the MCP server receives `tools/call`.
  Preparing a tool that was not declared fails with `invalid-input`. The native
  cwd may be `cwd` or a directory inside it, and `make_call` always receives
  `cwd`. A native cwd outside `cwd` fails with `authority-denied`, and the message
  names both directories. A call with no matching association fails with
  `authority-denied`; while `NativeCalls.context` has not been called at all, the
  message says that Claude Code has not loaded graftling's plugin, names the folder
  trust as the usual cause, and is written once to stderr (the host's `host.log`)
  (652).

A declared tool gets the behaviour of `subagents`, except the display: each native
call has its own association, overlapping calls each end only their own, one
notice push loop is shared and rechecked after the last running call, queued
notices arrive with its results, and `/agents-context` lists it. No exchange
between Agents is rendered for it. A host that declares nothing, such as the
independent Claude Code host, associates and lists `subagents` only.

### 1.5 Data root and normalized Session archive

The caller chooses the data root. Public within it: `config.yml` (section 3)
and, when archiving is on, one archive per Session at
`sessions/<sha256 of the Session ID>/session.jsonl`. Everything else under the
root is internal; `native_session_files(root)` returns the native Session files
its Agents recorded, for a host that grants exact read access to them. It
returns resolved paths of existing `.jsonl` files named by absolute path, and
skips a record it cannot read.

The archive is JSONL: a metadata line holding the header, then events in
native order.

- `header.version` is `5`: the DeepSeek Harness Session v4 layout (see
  `examples/sessions/README.md` in the repository) plus the product-neutral
  archive fields below and `extra_fields` (section 5). Version 5 replaced
  version 4 in agents 0.2.0.
- Header fields: `native` (`runtime`, `sessionId`, `locator`, plus native
  evidence), `missing` (`[{path, reason}]`), `previousSession` with its
  `boundary` (`{kind, offset}`, kind `rollout`, `compaction` or `rollback`),
  `source`.
- Event fields: `native` provenance (required on every archived event) and
  `missing`; Runtime evidence such as `attachments`, `usage`, `usageSource`,
  `contextReplay`, `receivedAtMs`, `lastReceivedAtMs`, `collectionBoundary`.
- Archive event types `native`, `history`, `score`, `logprobs`, `derived`;
  `collection-pending` (drafts only, never canonical history); content type
  `encrypted`; stream record type `text-run`.

Version 4 files stay readable. Every reader (`read_session`, the store,
Session lookup) maps them on read; agents writes only version 5. An archive
reopened from a version 4 file is rewritten whole, atomically, as version 5 on
its next change, so one file never mixes versions. Version 4 to 5:

| Version 4 | Version 5 |
| --- | --- |
| `header.version: 4` | `header.version: 5` |
| header `graphtraj.version`, `projectId`, `agentId`, `taskIds` | `extra_fields.graphtraj.version`, `.projectId`, `.agentId`, `.taskIds` |
| header `graphtraj.native`, `.missing`, `.previousSession`, `.boundary`, `.source` | header `native`, `missing`, `previousSession`, `boundary`, `source` |
| event `graphtraj.native`, `.missing` | event `native`, `missing` |
| event `graphtraj.attachments`, `.usage`, `.usageSource`, `.contextReplay`, `.receivedAtMs`, `.lastReceivedAtMs`, `.collectionBoundary` | the same names at the event's top level |
| event `graphtraj.version` (always `1`) | dropped |
| types `graphtraj/native`, `graphtraj/history`, `graphtraj/score`, `graphtraj/logprobs`, `graphtraj/derived`, `graphtraj/collection-pending` | `native`, `history`, `score`, `logprobs`, `derived`, `collection-pending` |
| content `graphtraj/encrypted`, stream `graphtraj/text-run` | `encrypted`, `text-run` |

Native records (`native.record`, `data.record`) are copied unchanged. A
version 4 value whose `graphtraj` key would overwrite an existing top-level
field is refused, not merged.

Independent hosts write archives when `save_normalized_sessions` is on.

**Pi attachments.** A Pi attachment is copied into the archive only from inside the
host-authorized directory (`attachment_root`, the worktree for a Pi child), and never
from the data root, `<project>/.codex`, `~/.codex` or `private_paths` (1.3). Anything
else reads as missing. Links are resolved first, in the attachment's path and in these
directories. Codex keeps its configuration and logins in `.codex`, and agents drives
Codex. The archive writer runs in the host, with wider read access than the sandboxed
child, so a path a model wrote must not pull those files into an archive. The data
root holds this host's own records. A consumer adds its own private directories with
`private_paths`.

### 1.6 Pi host: the agents Pi extension

A Pi Session becomes a subagents host (the parent of its children) by loading
the extension `graftling/pi/extension.mjs`. Its data root is the one
`--agents-config <file>` names. Without that flag it is `GRAFTLING_DATA_ROOT`
when set (577, 1.1), else `<Session cwd>/.agents-control`, created when
missing (572). That is the other hosts' default, so they share it.

Without the flag or the variable, a Session cwd that is not an absolute
directory stops the start; so does a root that cannot be created. The message
names `GRAFTLING_DATA_ROOT` and `--agents-config`. Without the flag the
extension stays inert in a DSH-managed context (`DSH_SESSION_ID` or
`DSH_AGENT_SOURCE`), whatever the variable says. A Pi child
(`GRAFTLING_CONNECTION`) is unchanged and starts no host.

0.8.0 (585): a Pi subagent child is not Main and starts no host. The
extension tests this after the two cases above and before anything else, with
or without the flag and the variable: `PI_SUBAGENT_CHILD=1`,
`PI_SUBAGENT_DEPTH` greater than 0, or no persistent Session file
(`ctx.sessionManager.getSessionFile()` empty, as for `pi --no-session`, which
Pi's bundled subagent example runs). Such a Session gets no `subagents` tool, no
host process and no data root, and no error is reported. Accepted side
effect: a user's own `pi --no-session` Session gets no `subagents` tool either.

**Distribution.** The installed directory `graftling/pi/` is a Pi package:
its `package.json` declares `"pi": {"extensions": ["./extension.mjs"]}` and
repeats `__version__` (tested like the DSH manifest). Install it with Pi's
own package command, from the agents installation Pi should use:

```sh
PI_PACKAGE="$(<python> -c 'import graftling.pi, pathlib; print(pathlib.Path(graftling.pi.__file__).parent)')"
pi install "$PI_PACKAGE"          # personal; add -l for this project only
pi                                # or: pi --agents-config /abs/pi-host.json
```

`pi -e "$PI_PACKAGE/extension.mjs"` loads it for one invocation without
installing. `GRAFTLING_PYTHON`, when set, names the Python that has
`graftling` installed.

Without it, the extension uses the first candidate that imports `graftling`
under `-I` from the extension's own installation. The candidates are the
interpreters of the environment whose site-packages holds the extension, then
`python3` and `python` on `PATH`. If none does, the start stops with a message
naming `GRAFTLING_PYTHON`. Pi 1.4.0 shows such a refusal as an extension
error, and the Session goes on without the `subagents` tool.

**Windows (648).** The Pi host works on Windows. Pi's process is `node` running
Pi's entry, which npm's `pi.cmd` starts. The host and the MCP server must be
direct children of that process. A venv's `Scripts\python.exe` is a launcher
that starts the interpreter as its own child, so on Windows the extension
starts the venv's base interpreter directly, with `__PYVENV_LAUNCHER__` naming
the venv's Python, as CPython's `multiprocessing` does. Elsewhere the command
is unchanged. The host's Session ends at its stdin's EOF, not on a signal.

A Pi child is refused on Windows: `create` and the Claude and Codex hosts'
`runtimes.pi` fail with `unsupported-runtime`. The message gives the reason:
a Pi child runs only inside `srt`, whose Windows support is still alpha.

A Pi child uses the `GRAFTLING_PYTHON` its owner sets. Pi child
executions load the same file themselves, so a Pi child of any host needs no
installation.

**Configuration file** (JSON). Exactly these keys; any other key fails the
start, including the pre-382 `adapter_request` form (that form was internal,
see 7):

| Key | Required | Content |
| --- | --- | --- |
| `root` | yes | absolute agents data root (its `config.yml` is section 3) |
| `pi` | no | overrides of the Pi child request, below |
| `claude` | no | Claude driver settings, the keys of the Claude host's `settings` |
| `codex` | no | Codex `Run.settings`, the document `graftling.codex.host --settings` takes |
| `dsh` | no | DSH driver settings (`model` is required by DSH) |

**Pi child defaults.** The host builds the Pi child request from its
verified native parent; `pi` may set any of these fields except
`worktree_path`:

| Field | Default |
| --- | --- |
| `executable` | the verified Pi entry of the parent |
| `provider`, `model` | the parent's current provider and model, as a default only; `create`'s `model`/`preset` choose another (section 2) |
| `worktree_path` | the host's cwd (fixed) |
| `agent_dir` | `PI_CODING_AGENT_DIR`, else `~/.pi/agent` |
| `instructions` | empty |
| `sandbox_python` | the host's Python (it must have `agent_sandbox`; set this to another Python otherwise) |
| `sandbox_path` | the host's `PATH` (it must reach `srt` and `node`) |
| `worktree_access` | `read`; `write` also resolves `git_common_directory` with Git unless given |
| `read_paths`, `write_paths`, `deny_read`, `deny_write` | none (absolute path lists) |
| `provider_domain` | the selected model's host from Pi's catalog in `agent_dir` (`graftling.pi.pi_destination`); refused with `ROLE_CONFIG_UNSUPPORTED` when Pi does not list the model or rejects `--provider` under `--no-extensions` (the message names `provider/model`, the host's Pi login or `api_key_env`, and `base_url` + `api` for an extension-provided provider) or without a plain http(s) destination |
| `allowed_domains`, `base_url`, `provider_api`, `api_key_env`, `reasoning_effort`, `native_directory`, `allow_mach_lookup`, `allow_mach_register`, `allow_local_binding`, `allow_unix_sockets` | none |

Besides these, the Pi owner always reads the worktree, its native Session
directory, the running Python and installed packages, the linked native
Home files (never `auth.json`) and a Pi package and Node runtime installed
under the Home (never the Home, `~/.local`, `~/.local/share`, `~/.local/lib`,
`~/.local/bin`, `~/.config` or `~/.cache` as a whole); writes only its native
directory, the connection socket and (for `write`) the worktree and Git
common directory; denies reading `agent_dir` and the agents data root, and
writing `agent_dir`, the Python prefix, the packages, that Pi package and
Node runtime and `<git_common_directory>/config` and `hooks`. Without
`api_key_env` (with or without `base_url`), each run writes the selected
provider's stored entry of `agent_dir/auth.json`, and nothing else, to a new
private `0600` `auth.json` in its native directory and removes it and Pi's lock
when the run ends; a login Pi refreshes there is not written back. When
`base_url` is set and a stored entry is projected, the generated `models.json`
omits `apiKey` so Pi uses that login; without `api_key_env` or a stored entry,
`models.json` keeps `'apiKey': 'local'`. A `write` child also
reads the Git common directory, so it can commit in its worktree. That directory
is shared: the child can read every branch's objects and refs, other worktrees'
Git metadata under `<git_common_directory>/worktrees`, and the repository's
`config` and `hooks`, but no other worktree's working files and not the primary
checkout's. That `config` can hold a token inside a remote URL, and the child can then
read it, so keep tokens out of remote URLs on a repository a `write` child works in. A
`write` child's environment sets `GIT_CONFIG_GLOBAL` to the null
device, because the sandbox denies the Home and `~/.gitconfig` is never granted.
Its identity is what `git config user.name` and `user.email` report in the
worktree before launch, passed as `GIT_AUTHOR_NAME`, `GIT_COMMITTER_NAME`,
`GIT_AUTHOR_EMAIL` and `GIT_COMMITTER_EMAIL`. A value that is unset adds no
variable, and Git then reports the missing identity itself. A `read` child gets
none of this. The only domains are
`allowed_domains` plus the `base_url` host or `provider_domain`. A field of the
wrong type fails with `ROLE_CONFIG_INVALID` naming the field. An `api_key_env`
variable stays in the child's environment, where same-account processes and the
child's own tools can read it; Pi finds it through a private `auth.json` holding
only its name, so the value is on no command line and in no file. Pi's command
reaches `srt` as one shell-quoted word, because `srt` parses it with an inner
shell. Claude children default to
`worktree_access: read` and DSH children to `sandbox: read-only` unless
their section says otherwise. Without `codex`, a Codex `create` fails with
`invalid-config`.

**Start.** The host verifies that its parent process is the native Pi that
loaded the extension and binds that Pi Session as root caller. It then
calls `AgentControl.require_connections()` (section 2), so a `config.yml`
connection this machine cannot run stops the start rather than a later
turn; `create` checks the selected connection again. A refused start prints
one line `{"error": {"code", "message"}}` on stderr and exits `1`; Pi shows it
as the extension's error and the Session has no `subagents` tool.

**Routing.** The host registers the `pi`, `claude`, `codex` and `dsh`
drivers in one `AgentControl` with `request_notices=True` and
`hold_notices=True`; `create`'s `runtime` selects one, and
`model`, `preset` and `reasoning_effort` are resolved per child (section 2).
The model reaches the Pi Session through the MCP server `graftling` (`agents` before 0.6.0).

**Notices and shutdown** are section 4.

### 1.7 DSH host: the agents DSH plugin

A DSH main Session becomes a subagents host (the parent of its children) when
its DSH loads the agents DSH plugin. Its data root is the one in the host
configuration file `GRAFTLING_DSH_CONFIG` names; when that variable is unset
or empty, it is `GRAFTLING_DATA_ROOT` when set (577, 1.1), else
`<Session cwd>/.agents-control`, the other hosts' default for the same
project, with no per-Runtime settings.

**Distribution.** The installed directory `graftling/dsh/` is a DSH plugin
bundle named `graftling-dsh`: its `package.json` declares `"dsh": {"bundle":
{"patch": "./dsh.patch.yml"}}`, and that patch inserts the row `agents-host`
(module `graftling-dsh`, that is `plugin.mjs`) with no settings. Install it with
DSH's own plugin command (it runs pnpm in the profile directory, which links
the profile's package to this directory), from the one agents installation
(`uv tool install`, README; `<python>` is its Python):

```sh
DSH_PACKAGE="$(<python> -c 'import graftling.dsh, pathlib; print(pathlib.Path(graftling.dsh.__file__).parent)')"
dsh plugin --profile headless add "$DSH_PACKAGE"     # once per profile
GRAFTLING_DSH_CONFIG=/abs/dsh-host.json \
  env -u DEEPSEEK_BASE_URL dsh --profile headless "<task>"
```

Without `GRAFTLING_PYTHON` (581), the plugin uses the first candidate that
imports `graftling` under `-I` from the plugin's own installation, as the Pi
extension does: the interpreters of the environment whose site-packages holds
the plugin's real path, then `python3` and `python` on `PATH`. Nothing is
built or written. If none does, the Session's `agent/created` fails with a
message naming the README's `uv tool install` command (with the plugin's version as
the tag to pin it to) and
`GRAFTLING_PYTHON`. The repository itself is no plugin bundle: it has no root
`package.json` (removed with 569's build under `$DSH_HOME/graftling-python`).

The `env -u` concerns only this main Session's own endpoint, which DSH takes
from that variable when its profile names none. Its DSH children ignore the
variable (section 2).

Any profile works the same way (`web`, `tui`, `acp`, `sdk`). Without
installing, a patch file with the row `{id: agents-host, name:
<DSH_PACKAGE>/plugin.mjs}` (on Windows that file's `file:` URL, below)
under `insert`, passed with `dsh --profile <name>
--patch <file>`, loads it for one invocation. `GRAFTLING_PYTHON`, when set,
names the Python that has `graftling` installed and is used unchecked. The row does nothing inside a DSH
that is itself an agents child (`GRAFTLING_CONNECTION` or
`DSH_AGENT_PACKAGE` set), whatever `GRAFTLING_DATA_ROOT` says. Without
`GRAFTLING_DSH_CONFIG` and `GRAFTLING_DATA_ROOT`, a main Session
whose header records no `cwd`, or one that is not an absolute path to an
existing directory, gets no host: its `agent/created` handler fails with a
message naming both variables. DSH child
executions keep loading the same `plugin.mjs` with their own `mcpCommand`
row; that path is unchanged. The plugin finds DSH's packages from
`DSH_AGENT_PACKAGE`, then `GRAFTLING_DSH_PACKAGE`, then the real path of the
running `dsh` entry, so a host you start needs neither variable. Verified
against the source of DSH `0.2.2-alpha.2`.

**Configuration file** (JSON). Exactly these keys; any other key fails the
start:

| Key | Required | Content |
| --- | --- | --- |
| `root` | yes | absolute agents data root (its `config.yml` is section 3) |
| `dsh` | no | DSH driver settings; `sandbox` defaults to `read-only` and `model` to the parent Session's current model |
| `claude` | no | Claude driver settings, the keys of the Claude host's `settings`; `worktree_access` defaults to `read` |
| `codex` | no | Codex `Run.settings`, the document `graftling.codex.host --settings` takes; without it a Codex `create` fails with `invalid-config` |
| `pi` | no | the whole Pi child request (`worktree_path` is the host's cwd); without it the host has no Pi driver and a Pi `create` fails with `unsupported-runtime` |

**Start.** The plugin starts one host, `python -I -m graftling.dsh.host
[--config <file>]` (`--config` only when `GRAFTLING_DSH_CONFIG` is set; without
it the host uses `GRAFTLING_DATA_ROOT`, else creates `<cwd>/.agents-control` when missing), for each DSH main Session when DSH announces it
(`agent/created`, for new and resumed Sessions), in the Session's cwd. A
native DSH subagent (header `origin: subagent` or `delegationDepth` above 0)
gets no host and no `subagents` tool. The host verifies that its parent process
is the DSH Node process that loaded the plugin (kernel executable and entry
file, inside the `@deepseek-ai/dsh` package) and binds the Session the plugin
supplied as root caller. Only that Session's MCP server `graftling` (`agents` before 0.6.0) may call it:
a client presenting another Session, source or cwd gets `authority-denied`.
The host then calls
`AgentControl.require_connections()` (section 2). A refused start prints one
line `{"error": {"code", "message"}}` on stderr and exits `1`; the plugin's
`agent/created` handler fails with that text and the Session has no
`subagents` tool.

**Routing.** The host registers the `dsh`, `claude` and `codex` drivers (and
`pi` when configured) in one `AgentControl` with `request_notices=True` and
`hold_notices=True`;
`create`'s `runtime` selects one, and `model`, `preset`, `connection` and
`reasoning_effort` are resolved per child (section 2).

**Windows (649).** The DSH host and DSH children work on Windows. npm installs
`dsh.cmd`, a shim; graftling reads the `lib/bin.js` it runs from the shim to find
DSH's package. As for Pi (1.6), the plugin starts a venv's base interpreter
directly, with `__PYVENV_LAUNCHER__` naming the venv's Python, so the host and
the MCP server are direct children of DSH's `node`; elsewhere the command is
unchanged. DSH's plugin Loader imports a patch row's name as an ES module
specifier, which a drive path is not, so on Windows graftling's own patch rows
(`agents-mcp`, `agents-review`) name their module by its `file:` URL, and a
hand-written `--patch` row must do the same; elsewhere they name the path, as
before. The DSH service's job is killed when its owner's handle closes, so no
watcher process is started. Seen on a real host with DSH 0.2.2-rc.5 (650):
the host's calls, a DSH child's turn, its stop, and the service ending within
0.5 s of its owner's hard kill.

**Notices, delivery conditions and shutdown** are section 4.

### 1.8 Google Antigravity host (0.12.0, 657)

Google Antigravity (the `agy` CLI, the 2.0 desktop app and the IDE) is a host here; as a
child Runtime graftling starts only `agy acp` (1.9), never the host's own `agy`. This host is shown by
stand-in tests and by real interactive `agy` CLI sessions on macOS (659); the 2.0
desktop app and the IDE have not been tried (`docs/install/antigravity.md` lists the
documented facts and what the agy CLI sessions showed).

**Files.** `python -m graftling.antigravity.host configuration --project <dir>`
prints, and with `--write` writes, these files; without `--write` nothing is written
or created:

- `<project>/.agents/plugins/graftling/plugin.json` (`name`, `description`),
  `mcp_config.json` (server key `graftling`: `command` and `args` start `-P -m
  graftling.antigravity.host serve --config <host configuration>`, `cwd` the project,
  on Windows from a venv also `env` as for the Claude Code host's `.mcp.json`, and
  `tools.subagents.eager: true`) and `hooks.json` (hook group `graftling` with
  `SessionStart`, `PreInvocation` (0.13.0, 674), `PreToolUse`, `PostToolUse` and
  `Stop`, each running the hook command with the event name added; `PreInvocation`
  takes a flat handler list as `SessionStart` does).
- The host configuration `antigravity-host.json` in `GRAFTLING_DATA_ROOT` when that is
  set (then `root` and `channel_file` are always that directory's), else in
  `<project>/.agents-control`. Its keys, all public: `root`, `cwd`, `channel_file`,
  `settings` (the Claude children's, as the Claude Code host's) and the optional
  `runtimes` (as the Claude Code host's: `codex`, `dsh`, `pi`). A re-run updates only
  the values above and keeps every other key at any depth, `root`, `channel_file`,
  `settings` and `runtimes` included, as `write_adoption` (1.4) merges; an existing
  file that does not parse or hold an object raises `ValueError` naming it, and
  nothing is written. A relative `GRAFTLING_DATA_ROOT` is refused naming it.
- The managed Sidecar (0.13.0, 674; not on Windows, and not with `--no-sidecar`), in
  Antigravity's user configuration directory `--gemini-config-dir` (default
  `~/.gemini/config`, `Path.home()` read when the command runs):
  `sidecars/<sidecar id>/sidecar.json` = `{"command": <this Python>, "args": ["-P",
  "-m", "graftling.antigravity.host", "sidecar", "--project", <absolute project>, ...],
  "restart_policy": "on-failure", "description": ...}`, only the fields of Antigravity's
  `sidecar.json` contract (Antigravity runs a Sidecar in the folder holding that file;
  nothing in the Sidecar depends on its working directory; `--config <file>` added when
  the host configuration is not `<project>/.agents-control/antigravity-host.json`), and
  `config.json` merged with `{"sidecars": {<sidecar id>: {"enabled": true}}}`, every
  other key and Sidecar kept. The id is `sidecar_id("graftling", project)`:
  `graftling-` and the first 16 hex digits of the SHA-256 of the project's absolute
  path, so it is stable for a project and differs between projects. A `config.json`
  that is not an object, or whose `sidecars` is not one, raises `ValueError` naming it
  before anything is written. `uninstall --project <dir> [--gemini-config-dir <dir>]`
  removes that `sidecar.json`, its directory when nothing else is in it, and the
  `config.json` entry, nothing else, and prints the changed paths as a JSON list
  (empty when there was nothing to remove). The plugin and host files stay.

**The model's tool.** Antigravity names a plugin's server `<plugin>_<server>`, so the
model sees `mcp_graftling_graftling_subagents`, or calls `call_mcp_tool` with
`ServerName` `graftling_graftling` and `ToolName` `subagents`.
`tool_target(tool_call, plugin, server, tools=("subagents",))` returns `(tool,
arguments)` for a hook's `toolCall` that calls one of `tools` on that server in either
form, with either server name (`<plugin>_<server>` or `<server>`), and `None` for
anything else, a same-named tool of another server included. The returned arguments
never hold a top-level `toolSummary`: the agy CLI adds it to the hook's `args`, and the
MCP request does not carry it (659). `AntigravityCalls.call` also drops it from an MCP
request before matching, so it never reaches a feature.

**Serving.** `serve --config <file>` refuses, answering every call with the reason and
writing it to `host.log` beside the configuration (as the Claude Code host's
`serve_refusal`), when: its environment has `GRAFTLING_CONNECTION`,
`GRAPHTRAJ_CLI_CONNECTION`, an installed consumer's `connection` variable (1.4) or the
member run marker, or an `ANTIGRAVITY_SOURCE_METADATA` whose JSON object has a
non-empty `tool` (`authority-denied`); it has no live parent (`authority-denied`); the
configuration is invalid; its working directory is not `cwd`; another live host owns
`channel_file` (`host-busy`); or a `runtimes` entry or a connection is refused (each
with its own code). It records its parent and, when its environment has any
`ANTIGRAVITY_*` variable, keeps every one and `PATH` in an `AgentapiEnvironment` for its
notice push only (0.13.0, 670; below); without one (real agy, Task 672) the push
starts with none and waits for a registration (0.13.0, 674). It then removes every
`ANTIGRAVITY_*` variable from its own environment, so nothing it starts inherits one. No
front-end executable is checked. While it serves, on POSIX, it keeps the agentapi
handshake beside `channel_file` (below) and removes it when it stops.

**The hook command.** `python -m graftling.antigravity.hook --config <host
configuration> [--plugin <name>] [--server <key>] [--tool <name>]... <event>`
(defaults `graftling`, `graftling`, and only `subagents`) reads one Antigravity hook
event on stdin and always exits 0 with one JSON object on stdout: for `PreToolUse` of
an associated tool, when the authenticated host accepts `prepare` with a JSON object
omitting `decision` (the default `{"prepared": true}` from `AntigravityCalls`), it
prints `{"decision": "allow"}`; since 0.14.4, when the reply includes `decision` in
the controlled set `("allow", "deny", "ask", "force_ask")` (never `"auto_approve"`), it
forwards `{"decision": <decision>}` and adds `"reason": <reason>` when `reason` is a
non-empty string (`null` or `""` omits `reason`); any non-object reply, unsupported
`decision` (including `"auto_approve"`, `null`, `""`, or non-strings), invalid `reason`
type (neither `null` nor a string), or host error fails closed with
`{"decision": "deny", "reason": ...}` and one diagnostic line without raw values on
stderr. For any other tool it prints `{"decision": "allow"}`; for `PostToolUse` and
`Stop` `{}`. For `SessionStart` (after its `start`) and `PreInvocation` it sends
`guide` (0.13.0, 674) and prints
`{"injectSteps": [{"systemMessage": {"systemMessage": <text>}}]}` when the host answers a
text, else `{}` (also when no host answers): the outer `systemMessage` is an object, as
Antigravity's `hooks.md` contract (protojson) requires; a plain string is rejected.
`allow` leaves the user's own approval rules in force; it never answers `auto_approve`. A
package with its own Antigravity host (GraphTraj) runs it with its own configuration,
which must hold `channel_file` and `cwd`, and its own plugin, server and tools.

**Association.** `AntigravityCalls(make_call, cwd, tools=(), plugin="graftling")` is
`graftling.claude.NativeCalls` (1.4) receiving the hook's operations on the host's
channel instead of the Claude plugin's: `prepare` at `PreToolUse` with the event's
`conversationId` as the Session (a canonical UUID), `end` at `PostToolUse`, and
`start`/`stop` at `SessionStart`/`Stop`, which drop that conversation's unconsumed
associations. `start` and `prepare` carry `prompted`, which is false when the event's
`lastUserInput` is the empty string. The first `start` or `prepare` with `prompted` (an
absent key counts as true) makes its conversation the one the host serves, as
`AntigravityCalls.served`, for the life of the host (659). A `prepare` binds as well
because agy can run `SessionStart` before the host listens. Any other conversation's
`prepare` is refused with `authority-denied`. That includes an Antigravity subagent, which
real agy marks with no field and whose hooks carry an empty `lastUserInput`, and also an
unprompted `prepare` while none is bound. A `prepare` whose event has a
`rootConversationId` other than its `conversationId`, or a non-empty
`parentConversationId`, is refused as well. Each message says the host serves only the
top-level conversation, and that the remedy is to start agy again. The served
conversation's turn counts as running, as `AntigravityCalls.turn_open`, from its `start`
or `prepare` to its `stop` (agy runs `Stop` after every turn); `turn_changes` counts the
hooks that set it, and other conversations' hooks change neither. `idle()`, called with
`lock` held, is true when a conversation is served, its turn is not running and none of its
calls is prepared or running. Its `stop` pokes `AntigravityCalls.push`, the
`NoticePush` registered on it, if any (0.13.0, 670). `guide` (0.13.0, 674) takes
`session` and `prompted` as `start` does and answers `{"guide": <text or null>}`: the
text, which names `AntigravityCalls.register_command` (shell-quoted) and asks the
conversation to run it once with `run_command` in the standard sandbox, is given at most
once per conversation (`AntigravityCalls.guided`), only to the served conversation (or,
while none is bound, to a prompted one), only while `register_command` is set and `push`
is not `ready()`, and never otherwise. Before any hook has reached
the host, `call` fails with `authority-denied` naming workspace trust
(`trustedWorkspaces`) and the plugin's enablement, written once to stderr
(`host.log`). The cwd used is the event's `cwd` when present, else the first of its
`workspacePaths` inside the project.

**Who may call the channel.** `verify_hook_caller(pid, parent, started)` accepts the
hook's process only when `parent` (the server's parent at start) is alive and was not
created after `started`, the caller descends from `parent`, the caller does not descend
from the server itself (a child Agent or its tool), and, on macOS and Linux, neither the
caller nor an ancestor below `parent` whose environment can be read has a managed
child's variable or a tool call's `ANTIGRAVITY_SOURCE_METADATA` as above; otherwise
`authority-denied`. An unreadable environment (an Apple platform binary, every process
on Windows) is not judged; the hook command refuses its own such environment on every
platform. The server also refuses once its parent has changed.

**Notices.** The host runs `AgentControl(..., request_notices=True, hold_notices=True)`
and queues the served conversation's notices: the ends (`completed`, `failed`,
`interrupted`, `timed_out`) and native requests of the children it created, each
`{"id", "event", "text"}` as the Claude Code host's (section 4), `text` being
`notice_text()`. `wait` and `status` consume what they show. A pending notice then
reaches the conversation once, by whichever comes first:

- `main_notices` at the top level of the next `subagents` result the host executes,
  whether that result succeeded or is a business error (the real agy session of 659
  received one on a refused `create`). A call refused before it runs (no association,
  `authority-denied`) carries none. The notices go back to pending through `on_discard`
  when that call is cancelled or its client is gone.
- The push (0.13.0, 670): while the served conversation is `idle()`, the host runs
  `agentapi send-message <served conversationId> <content>` once, `content` being the
  `text` of every pending notice joined by blank lines. A notice queued for that
  conversation and its `Stop` each trigger an attempt, so notices that arrive during a
  turn (and that no result or `wait` took) go together in one message after its `Stop`.
  Exit code 0 settles them `delivered`, and the turn the message starts counts as
  running until its `Stop`. When `agentapi` is not found, does not finish within 30
  seconds or exits non-zero, the notices go back to pending, in their order, and
  `host.log` gets one `subagents-notice push failed: <reason>` line that holds no
  variable value and no output of the command; they then come by `wait`, `status`,
  `main_notices` or the next push. A failed push is not retried by itself. No other
  conversation is ever sent anything, nothing is sent before a conversation is served,
  and no command that creates a conversation is run.

`AgentapiEnvironment(environment)` keeps the `ANTIGRAVITY_*` variables (any letter case)
and `PATH` of `environment`; its `repr` names them without values.
`send_message(recipient, content, *, title=None, timeout=30.0)` runs `agentapi
send-message [--title=<title>] <recipient> <content>` with the host's current
environment plus the kept variables and no standard stream of the host, and returns
`None` on exit code 0, else a short reason without values. The executable is
`ANTIGRAVITY_AGENTAPI_EXE` when that names a file, else `agentapi` on the kept `PATH`.
An executable named `agy` (any suffix or letter case) is the `agy` CLI itself and runs as
`agy agentapi send-message ...`; any other name gets `send-message ...` directly. On
Windows a `.bat` or `.cmd` file counts as not found, since `cmd.exe` would parse the
notice text. An argument the system cannot pass (a NUL character) is a failure too.
`NoticePush(calls, agentapi, claim, settle, requeue, *, title=None, timeout=30.0)`
registers itself as `calls.push` and runs one attempt per `poke()` on its own thread:
while `calls.idle()`, under `calls.lock`, `claim(session)` takes the served
conversation's pending notices (dicts with `id` and `text`); after the command,
`settle(session, notices)` or `requeue(session, notices)` gets them, without the lock.
Any exception after the claim, from `settle` or `requeue` too, is a failed push: the
notices go back (unless `requeue` itself raised), the line is written, and the push keeps
serving pokes. `close()` stops it: no new attempt starts after it, and one already
sending finishes on its own. A host built on
`AntigravityCalls` (GraphTraj's) supplies its own queue's three operations and pokes
the push when it queues a notice for the served conversation.

**Registering agentapi (0.13.0, 674).** `NoticePush` takes `agentapi=None`: then no
attempt claims anything and the notices stay pending. `register(agentapi, *,
replace=True)` sets the environment from any thread and asks for one attempt, so what is
pending goes at once when the served conversation is idle; with `replace` false a usable
registered environment is kept; it returns whether `agentapi` was taken (never after
`close()`) and writes `subagents-notice agentapi registered` to stderr. `ready()` is
true when a registered environment is usable: `AgentapiEnvironment.missing()` names what
it lacks among `agentapi` (no `ANTIGRAVITY_AGENTAPI_EXE` file and none on `PATH`),
`ANTIGRAVITY_LS_ADDRESS` and `ANTIGRAVITY_CSRF_TOKEN`, never a value, and is empty when
usable. `StandaloneCalls` always has a push.

The handshake, POSIX only, is three entries `handshake_paths(channel_file)` beside the
channel file (so in the data root with `GRAFTLING_DATA_ROOT`), each mode 0600 and this
user's: `<channel_file>.agentapi-lock` (an empty regular file), `<channel_file>.agentapi-in`
and `<channel_file>.agentapi-out` (FIFOs). No socket: a conversation's `run_command` in
macOS Seatbelt's standard sandbox cannot open one. `AgentapiHandshake(channel_file, push,
*, address, parent, started, untrusted=())` creates them (replacing stale ones), answers on
its own thread and removes them at `close()` (also a context manager); `untrusted` names
directories a sandboxed process may write (`serve` passes the project and `root`), to
which `temporary_directories()` is added. If its thread ends on a system error it writes
one `host.log` line. `register_agentapi(channel_file, environment=None, *, replace=True,
timeout=10.0)` sends the `ANTIGRAVITY_*` variables of `environment` (default
`os.environ`) except `ANTIGRAVITY_CONVERSATION_ID` and `ANTIGRAVITY_SOURCE_METADATA`,
plus `PATH`, and returns whether the host took them. It first requires that nothing is
missing (`invalid-input` naming the names) and that a live host publishes `channel_file`
(`host-unavailable`). It opens each entry without following a link and checks the opened
descriptor: of its kind, this user's, mode 0600 (`authority-denied` otherwise, nothing
written; a missing entry or no reader is `host-unavailable`). It locks byte 0 of the lock
file and byte `nonce` = `lock_byte(request)`: 2^32 plus the first 8 bytes (big-endian)
of the SHA-256 of the canonical JSON (sorted keys, no spaces, ASCII) of the request's
`host`, `conversation`, `replace` and `variables`, modulo 2^62 − 2^32, so
2^32 ≤ `nonce` < 2^62. It opens the reply FIFO, writes a newline and one JSON line
`{"nonce", "host", "conversation", "replace", "variables"}` to the request FIFO and waits
for the reply line with its nonce, `{"nonce", "registered"}` or `{"nonce", "error":
{"code", "message"}}`, whose error it raises. Every other failure is an `AgentsError`
too, never another exception: a refused record lock (`operation-failed` saying the
system refused it, with the `errno` name), another exchange holding byte 0 past the
timeout, any other system error (`operation-failed` naming the step and the `errno`
name), no reply in time. `host` is the channel's `address`; `conversation` is the
caller's `ANTIGRAVITY_CONVERSATION_ID` or `null`. The host recomputes `lock_byte` from the
line it read and refuses (`authority-denied`) a request whose `nonce` differs, and one
whose byte no live process holds; otherwise the lock's owner, read from the kernel, is the
caller. It then refuses with `authority-denied` unless `host` is its own address, `parent`
is alive (not created after `started`), the caller descends from `parent` and not from the
host itself, a non-null `conversation` is `AntigravityCalls.served` once one is bound (a
check of honest callers only: a caller may send `null`), and the `agentapi` the variables
name passes `executable_problem` for its untrusted directories; variables that miss
something are `invalid-input`. It reads no other process's memory or environment. Each
request writes one `host.log` line without values; an empty line is skipped and a line
over 64 KiB is dropped up to its newline. On Windows it raises `unsupported-platform`.

`executable_problem(path, untrusted)` returns why `path` may not run outside a sandbox, or
`None`: after resolving links, not a regular file; it or its directory owned by another
user than this one or root, or writable by group or others; or inside one of
`untrusted`. The reason names no path. `temporary_directories()` lists
`tempfile.gettempdir()`, `TMPDIR`, `/tmp`, `/var/tmp` and their `/private` forms that
exist. `AgentapiEnvironment(environment, *, untrusted=None)`: with `untrusted`,
`executable()` returns `None` for an `agentapi` that `executable_problem` refuses, checked
again at every send (a failed send then names the reason), and `unsafe()` returns that
reason; the start environment (`untrusted=None`) is not checked.

`run_sidecar(channel_file, environment=None, *, interval=1.0, stop=None)` registers with
`replace` false once per live host instance (channel address) of `channel_file`, so it
does not refresh values that went stale while a host lives (`register-agentapi`, with
`replace` true, does). It writes `subagents sidecar: watching ...` to stderr first,
tries a host that is not ready, does not answer or fails in any other way again on the
next check, and does not ask a host that refused again; it returns 0 when `stop` (a `threading.Event`) is set or its
parent process ends, and at once, after naming what is missing, when the environment is
not usable. It starts no process, opens no socket and never creates a conversation.
`sidecar_id(name, project)`, `sidecar_material(gemini_config_dir, sidecar_id, command,
description=None)` (the two files as `write_adoption` material, nothing written; only
`command`, `args`, `restart_policy` and the optional `description`; `ValueError` as
above), `remove_sidecar(gemini_config_dir, sidecar_id)` (the changed paths) and
`default_gemini_config_dir()` let another host (GraphTraj's) configure its own Sidecar
with its own name and host module.

The commands: `register-agentapi --project <dir> [--config <file>]` finds the host
configuration (`--config`, else the `GRAFTLING_DATA_ROOT` one when that variable is set,
else `<project>/.agents-control/antigravity-host.json`), runs `register_agentapi` with
its own environment and exits 0 printing whether the host took them, or 1 with
`register-agentapi failed: <code>: <message>` on stderr; no output holds a value.
`sidecar --project <dir> [--config <file>]` runs `run_sidecar` and ends with 0 on SIGTERM,
SIGINT or SIGHUP.

**The plugin's registration script (0.13.0, 674).** On POSIX `antigravity_plugin`
adds `<plugin directory>/register_agentapi.py`: the unchanged text of
`graftling.antigravity.register_script` (`registration_script()`), which imports only the
standard library (Python 3.9 or later). It is the caller side of the handshake itself:
`register_agentapi` runs that module's `register` and raises its `HandshakeError` as an
`AgentsError`, so the script and the library speak one protocol. `python3 -I
register_agentapi.py --config <host configuration>` reads `channel_file` there,
registers this shell's variables with `replace` true and exits 0 printing whether the
host took them, or 1 with `register-agentapi failed: <code>: <message>` on stderr
(`invalid-config` for an unreadable configuration); no output holds a value and none is
a traceback. The standard sandbox may refuse to run a virtual environment's `bin/python`
that links outside the workspace and the system directories, but runs `/usr/bin/python3`
on this script. `registration_interpreter()` is `/usr/bin/python3` when executable, else
`python3` on `PATH`, else this Python; `registration_command(plugin_directory, config)`
is `[<that>, "-I", <plugin directory>/register_agentapi.py, "--config", <config>]`;
`remove_registration_script(plugin_directory)` removes it (`uninstall` does, besides the
Sidecar). `--no-sidecar` still writes it: it is the fallback. The host's own
`register_command`, which the guidance names, is that command for its plugin
(`<cwd>/.agents/plugins/graftling`), or `register-agentapi --project <cwd>` of the host
module when the plugin has no script; none on Windows.

**Shutdown** is the Claude Code host's: on input end, SIGINT or SIGTERM, the handshake
entries are removed with the channel file, the push is closed, then `stop_owned` and `exit_if_owned_unconfirmed` within 10 seconds,
the ends kept `held`, and the lines in `host.log`.

### 1.9 Google Antigravity as a child Runtime: `agy acp` (unreleased, 678)

`antigravity` children run the official, unmodified `agy acp --stdio`: the Agent Client
Protocol (newline-delimited JSON-RPC 2.0) on the child's stdin and stdout. graftling starts
one `agy acp --stdio` process per execution, in its own process tree (a POSIX process group, a Windows
job), with the working directory as `cwd`. It never reads, copies or forwards agy's login or
any credential, and it serves no model endpoint: agy runs its own agent loop with its own
login. The behaviour below is shown by stand-in tests (`tests/agy_acp_standin.py`, shaped
after a real `agy acp` 1.5.20 on macOS); the protocol facts that real `agy acp` showed to a
standalone probe are listed in `docs/install/antigravity.md`. No graftling-managed child has
yet run on a real `agy acp`.

**Host settings.** `runtimes.antigravity` (Claude Code, Codex and Antigravity hosts) or the
`antigravity` key (Pi and DSH host configurations) is an object with the optional keys
`executable` (default `agy` on `PATH`; on Windows a `.cmd`/`.bat` launcher runs through
`cmd.exe /d /s /c` with graftling's fixed arguments only; `models` and `create`'s model
check ask this agy too), `model` (the default model id), `mode` (an ACP session mode id for
every child of the host, applied with `session/set_mode`; `create` cannot choose one), `sandbox` (boolean: adds
`--sandbox`) and `add_dirs` (absolute directories, each `--add-dir`). Another key, a wrong
type, or a missing `agy` refuses the host's start (`invalid-config`, `runtime-unavailable`).
A consumer whose own `prepare` chooses a role per launch passes that role's `mode`,
`sandbox` and `add_dirs` as `AntigravityDriver.prepare(..., settings=)` (unreleased, 682):
each key given replaces the host's for this launch only (`add_dirs` the whole list), checked
by the same rules; another key or a wrong type is `invalid-config`. `AgentControl` itself
never passes it, so a `create` still cannot choose them.

**Lifecycle.** `initialize` (graftling offers no file system and no terminal: agy uses its
own tools, and any other client method agy calls is answered `-32601`), then `session/new`
with `cwd` and `mcpServers`, or for a later execution of the same Agent (`send` in standby,
`resume`) `session/load` of the retained Session, which needs `agentCapabilities.loadSession`
(else `RUNTIME_SESSION_NOT_RESUMABLE`). Since 0.14.7, managed children run against `agy`'s
default `antigravity-cli` app-data store without injecting `--app-data-dir` (unless caller
arguments explicitly pass `--app-data-dir` / `--app_data_dir`), preserving `agy`'s native
file-backed login on Linux and WSL2 as well as system-keychain logins on macOS without
reading or copying any credentials. When resuming an existing Session (`session/load`)
without an explicit `--app-data-dir` / `--app_data_dir`, if the Session has no native
storage under `antigravity-cli` (`conversations/<id>.pb` or `brain/<id>`) and exists under
`graftling-children` (a standby child Session created under 0.14.5/0.14.6), graftling
injects `--app-data-dir graftling-children` to resume it seamlessly. While running in
`antigravity-cli`, graftling invokes best-effort `archive_conversation`
(`ConversationService/UpdateConversation` with `annotations.archived = true`) both right
after `session/new` / `session/load` binding and again in `finally:` after closing the
execution so finishing a `session/prompt` turn does not leave the child conversation
unarchived in App Inbox, while `session/load` continues working across turns and
`ANTIGRAVITY_*` variables are never forwarded to the child process (verified by unit and
stand-in tests). On retirement, `AgentControl.retire` cleans native storage via
`cleanup_native_session` — passing the registered `antigravity` driver's live
`conversation_service` endpoint as `conversation_endpoint` for best-effort
`delete_conversation` alongside `agy conversations clean --yes` and per-session file
cleanup — while keeping the normalized Session v5 `AcpArchive` intact.
Updates agy replays for `session/load` are not
collected again. Each turn is one `session/prompt`; `send` while a turn runs queues the
message as the next `session/prompt` of the same Session, as ACP has no input into a running
turn. `interrupt` sends `session/cancel`, answers every pending permission `cancelled` and
keeps ownership until agy ends the turn; after 30 s without that end the process tree is
stopped and the end is unconfirmed. The execution ends by closing agy's input and reaping its
process tree.

**The child's channel.** `session/new` and `session/load` carry one stdio MCP server, named
`graftling`: `sys.executable -I -m graftling.mcp` with `GRAFTLING_CONNECTION` (this member's
own channel), `GRAFTLING_NATIVE_RUNTIME=antigravity` and the member run marker. The channel
accepts a call only from a process in the started `agy acp` tree, by the same kernel-PID
check as every other Runtime (POSIX: a descendant; Windows: in its job).
A consumer changes this through a subclass of `AntigravityExecution` (unreleased, 682),
given as `AntigravityDriver(..., execution=)`: `mcp_server` names the entry,
`bind_connection()` opens the channel (by default `agents_connection` with the
execution's `extra_tools`), `connection_environment(address)` returns the variables that
name it (by default `GRAFTLING_CONNECTION` and, with extra tools, `GRAFTLING_EXTRA_TOOLS`),
`mcp_servers(address)` builds the whole list, adding `GRAFTLING_NATIVE_RUNTIME` and the
member run marker to `connection_environment`'s variables, and `own_mcp_tools()` (0.14.4)
returns the `frozenset[str]` of tool names exposed on `mcp_server` (default
`frozenset({'subagents', *self.extra_tools})`; a subclass that replaces `mcp_servers`
overrides it to declare the exact tools served on `mcp_server`). The driver binds `archive`,
`extra_fields`, `agent_call` and `parent_notice` before `run()`, and calls the execution's
own `record_process` after recording each process fact for the Run; a subclass's
`archive_collector()` may add header fields of its own.

**Approvals (0.14.4).** By default, each `session/request_permission` from `agy acp` waits
for the parent (`requests` / `reply`), or goes to a configured `review` reviewer first
(which may approve only `allow_once` and never a `BypassSandbox: true` call). Since 0.14.4,
when no `review` is configured and the launch `mode` is `'auto'`, a
`session/request_permission` whose `toolCall` targets `mcp_server` and a tool in
`own_mcp_tools()` — either as direct tool name `mcp_<mcp_server>_<tool>` or as
`call_mcp_tool` with matching, non-conflicting `ServerName` and `ToolName` in `rawInput` /
`args` — and does not set `BypassSandbox: true` is answered locally without holding in
`pending` or firing `parent_notice`, selecting `allow_always` when offered else
`allow_once` (and falling back to the parent when neither allow option is offered). Any
configured `review` (whether allow, deny, escalate or failure), any `mode != 'auto'`, any
other MCP server, any tool outside `own_mcp_tools()`, any conflicting or malformed
`call_mcp_tool` payload, and any `BypassSandbox: true` request keeps the existing
review/parent-approval path unchanged. Verified by unit and stand-in
(`tests/agy_acp_standin.py`) tests; not yet observed on a real `agy acp` session.

**Environment.** The child environment rule of 3.1 (so no `ANTIGRAVITY_*` variable), without
any inherited `GRAFTLING_CONNECTION`, `AGENTS_CONNECTION` or installed consumer's
`connection` variable (1.4), plus
`GRAFTLING_MEMBER_RUN`: a graftling Antigravity host plugin a workspace loads into the child
sees it and does not act as a host there (1.8).

**Models.** `models` and `create`'s model check ask a fresh `agy acp --stdio` of the host's
`executable` (`initialize` and `session/new` in an empty temporary directory, no prompt) for
the models of this login (`models.availableModels`); provider `antigravity`,
`supported_efforts` `null`. Since 0.14.7, `list_models` runs `agy acp --stdio` against the
default `antigravity-cli` store without injecting `--app-data-dir` (unless caller arguments
specify `--app-data-dir`) so model discovery uses `agy`'s native login on Linux and WSL2 as
well as macOS and Windows, captures `sessionId`, closes `agy acp`, and removes that empty
probe session best-effort in `finally:` via `cleanup_native_session`. A `create` `model` (or the host's default `model`) is switched to
with `session/set_model`; a model agy does not offer fails the run with `RUNTIME_MODEL_UNAVAILABLE`, never another model. Without one the
child runs agy's current model, which `status` shows as `resolved_model`. agy's model ids end
with their thinking level (`-low`, `-medium`, `-high`, `-xhigh`). `reasoning_effort` sets agy's
`thought_level` configuration option (`session/set_config_option`) after the model, and
`resolved_model` names the id that then runs; a level agy does not offer fails the run, and a
`model` whose id already ends with another level is refused with `invalid-reasoning-effort`. A `config.yml` connection for `antigravity` may set
`models`, `review` and `pass_env`; `home`, `provider`, `base_url` or `api_key_env` is refused
at `create` with `invalid-config`.

**Session v5.** With archiving on, `AcpArchive` writes the Session (`native.runtime`
`antigravity`) one turn at a time: `turn/start`; the prompt as `user/message`; agy's thought
and message chunks as `assistant/message` reasoning and text blocks, source
`{"kind": "model", "provider": "antigravity", "model": <the model the turn ran on>}`; each
`tool_call` as `tool/call` (name: agy's `name`, else its `title`, else its `kind`;
arguments: its `rawInput`) and its final
`tool_call_update` as `tool/result`; `turn/end` (`stop`, agy's other stop reasons, `aborted`
for a cancelled turn, `error`). The `session/prompt` result's `usage`, when agy reports one,
becomes the turn's last assistant message `usage`, each figure under its v5 name:
`inputTokens`, `cacheReadTokens` (`cachedReadTokens`), `cacheWriteTokens` (`cachedWriteTokens`),
`outputTokens`, `reasoningTokens` (`thoughtTokens`) and `totalTokens`. agy reports input and
cached reads disjoint (input, cached reads and output add up to `totalTokens`) and counts its
thoughts inside output. agy's own figures stay in `native.record`. The model is the one
graftling selected, as agy's `currentModelId` names it: agy's updates name no model. Event
times are receipt times (`missing` says so).

## 2. Creating a child: Runtime, preset, model, reasoning effort

`create` takes `runtime` (required), `instruction` (required), optional
`name`, `configuration`, and since 0.1.1 optional `preset`, `model` and
`reasoning_effort`, and since 609 optional `provider` (non-empty strings). The
`models` feature (1.2) lists the connections, providers and models to choose from.

**Resolution.** agents resolves the choice against its own `config.yml`
(section 3) before the driver prepares anything. A value is never silently
replaced by another one.

1. `runtime` must have a driver in this host, else `unsupported-runtime`.
   `runtime` is always given, also with a preset.
   `antigravity` is a child Runtime like the others (unreleased, 678; 1.9): a host has its
   driver when its `runtimes` (Claude Code, Codex, Antigravity hosts) or its configuration
   key `antigravity` (Pi, DSH hosts) names it, and `config.yml` connections and presets may
   name it. Runtime names are exact: `Antigravity` names no driver.
2. `preset` must be declared, else `invalid-preset`. Its Runtime (its own
   `runtime`, or its connection's) must equal `runtime`, else
   `invalid-preset`.
3. Precedence: the preset fills `model` and `reasoning_effort` only when the
   request omits them. An explicit value equal to the preset's is accepted;
   a different one is a contradiction and fails with `invalid-model` or
   `invalid-reasoning-effort`. Explicit arguments never override a preset.
4. Connection: the preset's connection; else the only connection declared
   for `runtime`; else none (the host's own settings and the Runtime's native
   default login, exactly as before 0.1.1). Several connections for the
   Runtime without a preset that selects one fail with
   `ambiguous-connection`. A selected connection whose Runtime is not
   installed or not logged in fails with `runtime-unavailable`, naming the
   Runtime and connection.
   `provider` (609) chooses only among declared connections. Without a
   preset (or with a preset naming no connection), the candidates are the
   Runtime's connections whose `provider` equals it: one is selected, several
   fail with `ambiguous-connection`, none fails with `invalid-provider`,
   naming the providers that are declared, so a request can never reach a
   key or endpoint `config.yml` does not declare. A connection without
   `provider` is never chosen by one. With a preset's connection, `provider`
   must equal that connection's `provider`, else `invalid-provider`. Then
   rule 5 checks `model` against that connection's candidates, which for Pi
   and DSH are filtered by its provider, so a model id two providers offer is
   told apart. Without `provider` nothing changes.
5. `model` (explicit or from the preset) must be the `id` of exactly one
   candidate from `discover_models`: the connection's declared `models`,
   else the native catalog (Pi and DSH catalogs filtered by the connection's
   `provider`; Claude and Codex list their own configured provider's
   models). Not a candidate, discovery `status: unknown`, or several
   providers offering the id fail with `invalid-model`. Without `model`, the
   host's or Runtime's default model applies and nothing is checked.
   Claude aliases (574): Claude's native catalog lists aliases such as
   `haiku`, `opus` and `default`, each with the full id it resolves to
   (`resolvedModel`, kept as `resolved_model`). A full id is a candidate when
   it equals an entry's `id` or, failing that, an entry's `resolved_model`
   (`claude-haiku-5-5` through `haiku`). The child must then start as
   exactly that id. A requested alias may start only as its own
   `resolved_model` (`haiku` as `claude-haiku-5-5`, `default` as whatever the
   catalog names). `model` stays the alias, and `status` adds
   `resolved_model` with the full id Claude reported. Any other model,
   including another model of the same family, fails the child with
   `RUNTIME_REQUEST_FAILED` (see *Fallback*). A catalog entry without
   `resolvedModel`, and a connection's declared `models`, are matched
   exactly, as before.
   Discovery runs synchronously inside `create`: a native catalog query may
   take up to about 30 seconds before `create` returns; declared `models`
   avoid it.
6. `reasoning_effort` must be in the chosen model's `supported_efforts` when
   that is a list, else `invalid-reasoning-effort`. When it is unknown
   (`null`, or no `model`), the driver checks it against the Runtime's own
   values and fails with the same code (Claude `low`, `medium`, `high`,
   `xhigh`, `max`; Codex `none`, `minimal`, `low`, `medium`, `high`,
   `xhigh`; Pi `off`, `minimal`, `low`, `medium`, `high`, `xhigh`; DSH `off`,
   `low`, `high`, `max`). A Runtime that rejects the value natively keeps its
   own code (section 1.2).

A request that selects nothing (no preset, model or effort, and no
connection declared for the Runtime) reaches the driver exactly as before.
`configuration` keeps its meaning and may be combined with the new arguments;
independent hosts still refuse it with `invalid-config`.

**Tools (551).** `create` and `config.yml` presets accept optional `tools`
(the native tool names the child may have) and `disallowed_tools` (names it
must not have), both lists of strings. Omitted, the child keeps the host's own
tool settings: no tool list is hard-coded. A create's `tools` replaces the
preset's; `disallowed_tools` is the union of both. The driver receives
`prepare(..., tools={"tools": [...] or None, "disallowed_tools": [...]})`; a
driver whose `prepare` lacks `tools` makes the create fail `unavailable` rather
than run the child with other tools. The choice is recorded as
`selection.tools`. Narrowing needs no authorization. Nothing here grants a use
beyond the host's settings: what exceeds them goes through the Runtime's own
approval to the direct parent, and is not granted without it.

"Host settings" means the child's own Runtime configuration on this machine
(that Runtime's local settings), not the parent's. Tool names are each
Runtime's native names; there is no cross-Runtime tool model, so the same
capability has different names: Claude `WebSearch`, Codex `web_search`, MCP
tools `mcp__<server>__<tool>`, Pi `bash`, DSH its `tool-web` preset rows. An
entry the child's Runtime does not know is never silently ignored: Codex and
DSH refuse the create with `unavailable`. Claude's built-in set depends on its
version, so it is checked after start against the child's system-init tool
list, and `status` reports `tool_check` with `tools_not_offered`,
`disallowed_still_offered`, `disallowed_unconfirmed` (a missing deny entry
that is neither a known built-in nor a tool of one of the child's MCP servers)
and, without `tools`, `default_tools_not_offered` (576).

- Claude: `--tools` is always passed (since 576). Without `tools` it names
  the built-in set the child's own Claude Code offers by default, read at run
  time: graftling starts the same executable, with the child's environment
  and model, once without `--restricted`, with no settings sources
  (`--setting-sources ""`), no MCP servers, no credential, a closed local
  base URL and an empty graftling-owned `CLAUDE_CONFIG_DIR`, and stops it at
  its system init, before any model call. Only built-in names are kept. The
  set is therefore Claude Code's default WITHOUT a login. Account-level
  availability under the user's login can remove tools from it: on the real
  host WebFetch was absent from every logged-in session, the child included,
  and present only in the no-login probe. Such tools are still passed in
  `--tools`, Claude Code does not offer them, and the child reports them in
  `tool_check`'s `default_tools_not_offered`. The
  set is cached per resolved executable, version, file, model, permission
  mode and `CLAUDE_CODE_*` environment in the data root's private state
  (`claude-default-tools/<key>.json`); nothing is hard-coded and there is no
  fallback list. `ClaudeExecution.tool_arguments()` (no parameters, as in 0.7.0)
  takes the set from `ClaudeExecution.default_tool_set()`, which probes only when
  called; a subclass whose `tool_arguments()` returns its own flags without calling
  the base never probes. If the probe yields no set, the child does not start: the
  create fails `RUNTIME_REQUEST_FAILED`, naming the cause and suggesting
  create's `tools`. This is needed because the child runs under
  `--restricted`, which keeps the tools that run commands or code (Bash and
  the like) and WebFetch off unless `--tools` names them; `--tools default`
  does not name them. `tools` -> `--tools`, `disallowed_tools` ->
  `--disallowedTools`. Under `--restricted` the child reads no user, project
  or local settings files; managed settings and graftling's own `--settings`
  (sandbox, read-only grants, denies) apply. A user's own allow or deny rules
  in `~/.claude` or the project's settings therefore do not reach the child;
  pass them through create's `tools` and `disallowed_tools`. A use the
  applied settings do not pre-allow still asks through `can_use_tool`, which
  reaches the direct parent as a pending request; a tool they deny stays off,
  visible as absent from the child's system init tool list. `tool_check`
  also reports `default_tools_not_offered`, probed tools the child does not
  have (other than disallowed ones), such as tools the login's account-level
  availability withholds. The host process's own command-line flags
  (its own `--tools`, `--disallowedTools`) are not observable and so not
  inherited. `--restricted`, the mandatory sandbox and the runtime-home and
  private-state denies are unchanged.
- Codex: the captured host config is kept. Codex can express only
  `web_search` (config `web_search = "disabled"`) and MCP tools
  `mcp__<server>__<tool>` (per-server `enabled_tools`/`disabled_tools`); any
  other name (shell, apply_patch, ...) fails `unavailable` naming it, because
  Codex has no native switch for one built-in tool. An MCP tool whose server
  the captured settings do not define also fails `unavailable`, since Codex
  rejects a server entry without a transport. Asking for `web_search`
  when the captured host config disables it fails `authorization-required`:
  Codex offers no approval to enable it for a child.

**Drivers.** The selection reaches the driver as
`prepare(runtime, caller, selection={"preset", "connection", "model",
"reasoning_effort", "provider", "settings", "review"})`, where `settings` is the
declared connection entry or `null`, and `review` is the entry of the reviewer
that connection names (section 3) or `null`. A selected connection replaces the
host's native home, endpoint and key variable together, so a host key never
reaches another endpoint. A driver whose `prepare` does not accept
`selection` makes such a create fail with `invalid-config`. The agents
drivers apply `model` and `reasoning_effort` for all four Runtimes. The DSH
driver runs `deepseek-official` (DSH's `llm-deepseek` row) when no provider is
selected; another provider must be one the installed DSH serves from its pi-ai
catalog (`builtinProviders` with a chat model, read with Node from the DSH
install; 0.2.2-rc.5 has `openrouter`, `opencode-go`, `opencode` and others) and
its connection must name `api_key_env`. The child's profile then gets the row
`{id: llm-pi-ai, config: {providers: {<provider>: {apiKeyEnv: <api_key_env>,
baseURL?, models?}}}}` (`baseURL` from `base_url`, `models: [{id: <model>}]` for a
declared model) instead of the `llm-deepseek` patch, `session/selectModel` names
that provider, and no web search row is patched. `require_available` (so `create`
and `require_connections`) refuses either with `invalid-config`; `prepare` with
`ROLE_CONFIG_INVALID` (no `api_key_env`) or `ROLE_CONFIG_UNSUPPORTED` (not served,
or the catalog unreadable). Current limits, each failing with `invalid-config`:
the Pi driver takes no `base_url`;
declare such an endpoint as a provider in Pi's own `models.json` in the
connection's home. When a Pi selection changes the provider, model, home or
key, the driver reads the model's network destination from Pi's catalog in
the selected home and fails with `invalid-config` if Pi exposes no plain
http(s) destination; another provider or a selected connection drops the
host's `api_key_env`, `base_url` and `provider_api`. A reviewed Pi connection
whose only key is the reviewer's is refused the same way (section 6). Claude has no native
provider setting, so a Claude connection's `provider` only names its models.

**A Claude `base_url` needs its own key (613).** A Claude connection, or the
Claude driver's own settings, with `base_url` and no `api_key_env` is refused with
`invalid-config` before any process starts: by `create` and the host's start
(`ClaudeDriver.require_available`, message `Connection '<name>': base_url needs
api_key_env: ...`), by the `models` feature with the same code and message, by
`discover_models` (`ValueError`) and by `ClaudeDriver.prepare` for settings
without a connection. `ClaudeDriver.start` refuses it again at every launch, so an Agent
recorded earlier with such settings fails its next execution (`send`, resume)
with `invalid-config` before any process starts. Otherwise the child's Claude Code would authenticate to that
endpoint with the host's login (its login variables, or the keychain or
`.credentials.json` login). With `api_key_env`, the child (and its model query)
gets `ANTHROPIC_BASE_URL` and `ANTHROPIC_API_KEY` from the connection only: besides
the credential rule of 3.1, `ANTHROPIC_AUTH_TOKEN`, `CLAUDE_CODE_OAUTH_TOKEN`,
`ANTHROPIC_CUSTOM_HEADERS` and `CLAUDE_CODE_USE_BEDROCK`, `_VERTEX` and `_FOUNDRY`
are removed, and it starts with `--setting-sources ''`, so no user, project or
local settings file's `env` or `apiKeyHelper` adds a credential (graftling's
`--settings` and administrator-managed settings still apply). A keychain or
`.credentials.json` login is not removed: in `--print` mode Claude Code
authenticates with `ANTHROPIC_API_KEY` before it, per its documented order. A
Claude connection without `base_url` runs as before.

**Several Runtimes in one host.** A host registers one driver per Runtime in
`AgentControl(root, {runtime: driver, ...})`; `create` routes by `runtime`.
At start a host may call `AgentControl.require_connections()`, which raises
`unsupported-runtime` for a declared connection whose Runtime has no driver
and `runtime-unavailable` for one that is not installed or not logged in.
Login is checked by existence only: the connection's `api_key_env` variable
is set, or the native login file exists in its home (Claude
`.credentials.json` or the `.claude.json` account record, Codex and Pi
`auth.json`). DSH's own login files are not inspected; without
`api_key_env` its start reports a missing login. No credential is read,
copied or returned. The independent Claude Code host registers its Claude
driver and one driver per `runtimes` entry (1.1) and calls
`require_connections()` at start; a refusal answers every call with its
code (1.1). The independent Codex host does the same with its own
`runtimes` (1.1) and reports a refusal as its startup error. The Pi host
and the DSH host call it at start (1.6, 1.7).

**DSH children (383).** Any host that registers `graftling.dsh.DshDriver(cwd,
settings)` starts DSH children with no consumer package installed and no consumer
variable. `settings` holds `model` (the default model, required),
`sandbox` (`read-only` or `workspace-write`, required) and optionally
`executable` (else `dsh` on `PATH`), `reasoning_effort`, `api_key_env`,
`base_url`, `runtime_home` and `instructions`. A create's connection, `model`
and `reasoning_effort` replace them for that child only. The child's MCP
server is `<host python> -I -m graftling.mcp`, loaded into DSH by the
packaged `graftling/dsh/plugin.mjs`. DSH receives `DSH_AGENT_PACKAGE` (the
installed DSH `package.json`) and `GRAFTLING_CONNECTION`. `prepare` (which
the Claude Code and Codex hosts call at start) refuses:
- DSH not found: `RUNTIME_UNAVAILABLE`.
- An installed DSH older than 0.2.0-rc.2 in semver order, or a version that
  cannot be read: `RUNTIME_UNSUPPORTED`, message `DSH 0.2.0-rc.2 or later is
  required (installed <version or unknown>).`.
- A missing `model` or `sandbox`: `ROLE_CONFIG_INVALID`.
- An unset `api_key_env`: `RUNTIME_CREDENTIAL_MISSING`.
- A create with no `api_key_env` whose reviewer's `api_key_env` is `DEEPSEEK_API_KEY`,
  when none of the child's own key files exists: `ROLE_CONFIG_INVALID`, naming the
  reviewer, the variable and the fixes (section 6, Pi and DSH adapters). Those files
  are `<cwd>/.env` and, in a declared `home`, `.credentials.yaml` and `.env`.

The child's endpoint comes only from `base_url` in the connection or settings,
else DSH's official root. `DEEPSEEK_BASE_URL` and `DEEPSEEK_SEARCH_BASE_URL` in
the parent's environment are removed from every DSH child's environment, GraphTraj's
DSH members included, so they no longer route a child and a key goes only where
the connection says. Anyone routing through them must declare `base_url` on the
connection or the DSH settings.

DSH's web search has its own key reference, `DEEPSEEK_API_KEY`, which has no agents
setting. When a connection declares a `base_url` at another origin than
`https://api.deepseek.com` and its key is that same variable, named or by default,
search follows the connection: its Messages requests go to `base_url` (with `/v1`
unless the path ends in it), and DSH's Search and Fetch API provider is disabled,
because its fixed official address is not in the connection. An endpoint that does
not serve native search then gives a search error naming the endpoint, rather than
official search. A connection with any other key variable, or with no `base_url` or
an official one, leaves search at DSH's official root with `DEEPSEEK_API_KEY`: to
keep official search beside a gateway, name the gateway's key in another variable and
declare `pass_env: [DEEPSEEK_API_KEY]` on the connection (section 3.1). Without that
declaration a connection naming another key has no key for official search; a connection
naming none, or naming `DEEPSEEK_API_KEY`, needs no declaration.

A turn that ends other than `completed` fails the execution with
`RUNTIME_EXECUTION_FAILED`. When the native reason carries an error, the message
is `DSH turn ended with <kind>: <code>: <text>.` (for example `DSH turn ended
with error: HTTP_404: DeepSeek Messages request failed (404).`), else `DSH turn
ended with <kind>.`. The native part has launch credentials and URLs redacted
and is cut to 500 characters. Parents read it as `error.message` in `status`
and `wait`.

Continuing a DSH child (`send` to a standby child, `resume`) reopens the
same native Session. On DSH 0.2.0-rc.2 (and when the installed version cannot
be read) the driver calls `session/create` with the stored `sessionId`. Later
DSH mints a new Session there once the stored one has a turn
(0.2.2-alpha.2 `dsh-api-session-controller/lib/index.js:345-365`, contract
`typert.host.js:1993`), so the driver instead subscribes to the stored Session
(`session/follow`), which DSH resolves by resuming it (`index.js:160-213`). It
no longer passes `cwd` or an agent preset on that path; the resumed Session
keeps its own. Another Session in the snapshot, or `session/not-found`, fails
the execution with `RUNTIME_SESSION_NOT_RESUMABLE`.

This is a floor, not a pin: no newer DSH is refused for its version.
`dsh_version_refusal(package)` (since 0.2.2) applies the rule to a DSH
`package.json` path: it returns the refusal message above, or `None` when that
DSH can run. GraphTraj's own DSH members use it, so they follow the same rule.

**Review plugin (approval layer 3).** A connection with `review` (section 3)
runs under the review plugin. `create` refuses it with `invalid-config` when
the Runtime's driver has no adapter (`supports_review = True`; the Claude, Codex,
Pi and DSH drivers have one), so a child never silently runs unreviewed, then
runs the connectivity check (section 6). Both happen before any Agent record
exists; `send` and `resume` do not repeat them.

**Agent document.** Every Agent document carries `preset`, `connection`
(the connection's name), `model`, `reasoning_effort` and `review` (the
reviewer's name) as chosen at `create`; `null` means not chosen (the host's or
Runtime's default). Agents created before 0.1.1 show `null` for the first four,
and before 0.2.1 for `review`.

It also carries `configuration`: the name of the configuration the driver
applied, when its `prepare` reports one as `applied` (`{"configuration",
"model", "reasoning_effort"}`; the core removes it from the stored launch
settings). Where `config.yml` chose no model or reasoning effort, `model` and
`reasoning_effort` show what that configuration chose; an explicit choice
always wins. `preset` keeps its `config.yml` meaning. A driver that reports
nothing, and Agents created before this field existed, show `null`.

**Workspace (approval layer 1).** `create`'s optional `workspace` is an
existing absolute directory the parent assigns to the child. Rules:

- It must lie inside the caller's own workspace: the calling Agent's assigned
  `workspace`, else the host's cwd. Links are resolved first. Outside:
  `workspace-denied`; relative or missing: `invalid-input`.
- A child created by an Agent that has a workspace inherits it when
  `workspace` is omitted, so a grandchild is never wider than its parent.
- The driver receives it as `prepare(..., workspace=Path)`. A driver whose
  `prepare` does not take `workspace` makes such a create (including an
  inherited workspace) fail with `not-implemented`, never run wider.
- It replaces only the child's working directory. It adds no writable root,
  read grant, network, approval or permission-mode change.

What each Runtime then enforces:

| Runtime | Effect of `workspace` |
| --- | --- |
| Claude | cwd, and so the native sandbox's working directory and `blockReadsOutsideWorkingDirectories`; declared `read_paths` stay |
| Codex | cwd (`worktree_path`, Session `cwd`); the captured permission profile keeps its own filesystem and network grants, which may be wider than the workspace |
| Pi | cwd and the worktree read/write grants of the native sandbox; other grants stay |
| DSH | cwd and the sandbox policy's `workspaceRoot` |

It is not an OS sandbox by itself: a Runtime confines the child only as far
as its own sandbox follows the working directory, as listed above.

**Fallback.** When the Runtime answers with a different model than
requested (for example a safeguard fallback), the child's result names the
requested model, the observed model and the Runtime's reason, as 369 does
for Claude. The report belongs to the driver, so a Claude child reports it
the same way under any host that registers the Claude driver.

Codex (since 0.1.2): a `thread/start` or `thread/resume` response whose
`model` differs from the requested `model`, or a `model/rerouted`
notification for the child's turn, ends the execution `failed` with
`RUNTIME_REQUEST_FAILED`; a reroute interrupts the turn first. The message
is `<summary>: requested model <requested>, observed model <observed>;
Runtime reason: <reason, or "not provided in the native stream">.` For a
reroute the reason is the notification's `reason`, and the requested model
is its `fromModel` when none was requested. This holds under every host,
GraphTraj included.

## 3. Standalone configuration: `<data root>/config.yml`

agents reads only its own `config.yml` and native Runtime login state; it
never reads GraphTraj's `roles.yml` or any other product's configuration.
GraphTraj passes its roles to agents through `create`'s public arguments and
this file.

```yaml
save_normalized_sessions: false     # boolean, default false
backfill_history: false             # boolean, default false
pass_env: [GH_TOKEN]                # optional: the same for a child with no connection (3.1)
connections:                        # optional
  work-claude:                      # name: any non-empty string
    runtime: claude                 # required: claude, codex, pi, dsh or antigravity (1.9)
    home: /abs/native/home          # optional native home (absolute; ~ expanded)
    provider: anthropic             # optional native provider
    base_url: https://host/v1       # optional, http(s) without credentials, query or fragment
                                    # (Claude: only with api_key_env, 613)
    api_key_env: WORK_KEY           # optional: the NAME of an environment variable, never a key
    pass_env: [GH_TOKEN]            # optional: more variables' NAMES this child receives (3.1)
    review: local-review            # optional: this connection's reviewer (section 6)
    models:                         # optional candidates; omitted: native discovery
      - claude-opus-5-5             # an id, or
      - id: claude-sonnet-5-5       # a mapping with id and optional alias,
        supported_efforts: [low, high]   # provider, supported_efforts
presets:                            # optional
  reviewer:                         # selected by create's preset
    connection: work-claude         # exactly one of connection or runtime
    model: claude-sonnet-5-5        # optional
    reasoning_effort: high          # optional
reviewers:                          # optional
  local-review:                     # a chat completions endpoint
    base_url: http://127.0.0.1:1234/v1   # required, http(s) without credentials, query or fragment
    model: tuned-reviewer           # required
    api_key_env: REVIEW_KEY         # optional: the NAME of an environment variable, never a key
    json_mode: false                # optional, default false: send response_format json_object
    timeout_seconds: 20             # optional, default 20: finite, above 0
  own-script:                       # or a local process
    command: [/abs/reviewer, --strict]   # required, exact argv
    timeout_seconds: 30             # optional, as above
```

`review` on a connection is how the user declares that its native approval is
missing or unusable. A connection without it keeps native approval exactly as
4.1 and no reviewer ever runs; agents does not guess or probe native
availability. A reviewer is never defaulted to the child's own provider, and
there is no preset field or inheritance for it.

With `save_normalized_sessions: true`, every execution of every Runtime
(Claude, Codex, Pi, DSH) in any host writes its normalized Session to
`<data root>/sessions/<sha256 of id>/session.jsonl`; no host refuses the
setting. Switching it to `false` stops saving for later executions and keeps
the archives already written. An execution that cannot archive fails with its
own cause. Header `extra_fields` come from `create`'s `extra_fields`
argument, not from this file.

- The two booleans keep their meaning and defaults. A value must be exactly
  `true` or `false`.
- Blank lines and comments are allowed. Reading is strict: an unknown or
  repeated field, a wrong type, a preset naming an undeclared connection, a
  preset with both or neither of `connection` and `runtime`, a connection
  naming an undeclared reviewer, a reviewer with both or neither form, or
  `api_key_env` over plain http to anything but this machine fails with
  `<file>:<line>: <field>: ...`; `create` reports it as `invalid-config`.
- `read_connections(root)` returns `{"connections": {name: entry},
  "presets": {name: entry}}`, plus `"reviewers": {name: entry}` when the file
  declares any and `"pass_env": [name]` when it declares that; each entry is the
  file's fields plus `name`.
- `write_config` and `default_config` replace only the boolean lines and keep
  every other line, including connections, presets and comments.
- A file that holds only boolean lines is read exactly as before 0.1.1.

### 3.1 What a child's environment holds (433)

A child's Runtime starts from `graftling.child_environment(parent, *, api_key_env,
defaults, declared, review_key)`, on every launch and resume of all four Runtimes and of
GraphTraj's Runner members. In order: the host's environment; credential-class names
removed; the child's own keys added; the declared names added; then the reviewer's key
removed, unless the connection names it as its own `api_key_env`. So declaring a
reviewer's key in `pass_env` does not hand it over. A name the host does not have stays
absent. Ordinary variables such as `PATH` and `HOME` are unchanged.

**Antigravity's variables (657).** Every name starting with `ANTIGRAVITY_` (ignoring case),
which Antigravity sets in the processes it starts (its local language server's address and
CSRF token, its `agentapi`, its conversation and tool-call metadata), is removed last,
whatever `api_key_env` or `pass_env` names, so no child Runtime or child MCP server can reach
back into Antigravity. `CODEX_SHELL_EXCLUDE` ends with `ANTIGRAVITY_*`, so no Codex child's
tool shell receives one either. The Antigravity host also removes them from its own
environment at start (1.8), so nothing it starts, a `command` reviewer included, inherits
one.

This is not a review rule: nothing forbids or detects a model reading its environment.
It only does not hand a child keys unrelated to its connection.

**A child's own create (440).** A child's `create` runs in the owner that launched the
child, so the grandchild starts from the owner's environment by the same rule. The child
may start only an Agent whose key it holds itself: its connection's `api_key_env` (for DSH
with none, `DEEPSEEK_API_KEY`) or a name in its connection's `pass_env`, less a reviewer's
key as above. Any other named key fails with `authority-denied`; the message names the key
and says to add it to `pass_env` of the child's connection in the user's own configuration.
A key reached only through a native login has no name and is not checked. Creates by a host
or a GraphTraj Task member, which have no Agent record, are not checked.

**Credential-class names** (`graftling.is_credential_name(name)`). Ignoring case, split
the name on `_`; it is a credential when any part ends in `KEY`, `TOKEN`, `SECRET`,
`SECRETS`, `PASSWORD`, `CREDENTIAL` or `CREDENTIALS`. `GIT_CONFIG_KEY_<n>` is excepted: Git
fails without it when `GIT_CONFIG_COUNT` is set.

| Differences from the redaction markers | Redaction (substring, unchanged) | This rule |
| --- | --- | --- |
| `TOKENIZERS_PARALLELISM`, `KEYBOARD_LAYOUT` | redacted | ordinary |
| `CLAUDE_CODE_MAX_OUTPUT_TOKENS`, `MAX_THINKING_TOKENS` | redacted | ordinary: `TOKENS` is not a marker |
| `GIT_CONFIG_KEY_0` | redacted | ordinary |
| `PGPASSWORD`, `APIKEY`, `HF_TOKEN` | redacted | credential |

Redaction may over-match because hiding text costs little; removing a variable breaks
what uses it, so this rule compares parts. It also over-matches rarely (`MONKEY`,
`PASSWORD_STORE_DIR`); declare such a name.

**A name rule has gaps.** It does not catch: a URL holding a credential
(`DATABASE_URL`, `HTTP_PROXY`); a value in `GIT_CONFIG_VALUE_<n>` or
`GIT_CONFIG_PARAMETERS`; names without a marker such as `MYSQL_PWD`, `NPM_CONFIG__AUTH` or
`ANTHROPIC_CUSTOM_HEADERS`. `SSH_AUTH_SOCK` stays deliberately: it is a socket path Git
over SSH needs, which is also why the redaction markers do not treat it as secret. Holding
it does let a child use the keys loaded in that agent.

**A child's own keys.** The connection's `api_key_env` always. With none named, each
Runtime's own login variables:

| Runtime | Own variables when `api_key_env` is absent |
| --- | --- |
| Claude | `ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN`, `CLAUDE_CODE_OAUTH_TOKEN`; the `AWS_*` credentials with `CLAUDE_CODE_USE_BEDROCK`, the `GOOGLE_*`, `GCLOUD_*` and `CLOUDSDK_*` credentials with `CLAUDE_CODE_USE_VERTEX`, the `ANTHROPIC_FOUNDRY_*` credentials with `CLAUDE_CODE_USE_FOUNDRY`. A connection with `base_url` must name `api_key_env` (613, section 2) |
| Codex | `OPENAI_API_KEY`, `CODEX_API_KEY`, and the `env_key` of the selected provider in the Session's settings or the home's `config.toml` |
| Pi | A set variable the home's `models.json` `apiKey` or `auth.json` `key` names for the selected provider, as `$NAME`, `${NAME}` or plain text; a `!command` is ignored. Otherwise whatever Pi itself needs: agents asks `get_available_models` with variables kept to a candidate set, on each launch. If Pi offers it under none, none is added |
| DSH | `DEEPSEEK_API_KEY`, which 430's refusal still covers when a reviewer holds it. A provider other than `deepseek-official` requires `api_key_env` (section 2, Drivers) |

A Runtime's native login (`auth.json`, the Claude keychain, `$DSH_HOME/.credentials.yaml`)
needs no variable and is untouched. Pi 1.4.0 lists a `models.json` provider with a plain
`apiKey` whatever is set, and sends that text as written; only `$NAME` and `${NAME}` read the
environment. DSH removes credential-shaped names from its own shell tool regardless.

**A Codex child's tool shell.** Every Codex child, first start and resume, has
`graftling.CODEX_SHELL_EXCLUDE` in its Session's `shell_environment_policy.exclude`, after any
entries from the Session and the home's `config.toml`: a Session's `exclude` replaces the home's
list on Codex 0.164.0, while `set` merges and other fields stay. Codex's globs have `*` and `?`
only, ignore case, and have no classes or negation. They equal the rule above except for one
written difference: a `KEY` part followed by `_` and a digit, as in `MY_KEY_2`, is not matched,
because `*KEY_*` would also match `GIT_CONFIG_KEY_<n>`. Such a name is still removed from what the
child inherits; only a dotfile's export of it reaches the shell.

The policy governs tool shells, not Codex's process, which keeps the child's key for model access;
the shell no longer sees that key. A declared credential-class name reaches the shell through
`set`, in the transient copy of the parameters of `thread/start` or `thread/resume`: it travels to
Codex in the Session parameters and agents writes it in no document, trace, diagnostic or archive.
An ordinary declared name is inherited as before.

Not stopped, all observed on Codex 0.164.0: `~/.zshenv`, which zsh runs after the environment is
set; `~/.zprofile` and `~/.zlogin` when a shell starts as a login shell before the snapshot is
ready; a shell's other effects, since these files still run. Existing plaintext in a native home's
`shell_snapshots` stays.

**A grandchild** needs nothing from its parent: a child's `create` reaches the owning host
over its connection, which checks and launches from the host's environment, so a grandchild
on another connection gets that connection's key and its parent's environment plays no part.

**`pass_env`** is a list of variable names on a connection, or at the top level of
`config.yml` for a child with no connection; a connection's list replaces the top-level one.
It is the only way to declare one, and it belongs to the user: `create` refuses it with
`invalid-input`, so a model cannot ask for a key. A running or resumed child keeps the list
captured when it was created. GraphTraj takes the same field on a connection provider in
`connections.yml` and on a role in `roles.yml`. A GraphTraj inline role refuses `pass_env` and
`api_key_env` on a new dispatch, since a model can write one; `connection:` selects what the user
declared, and a retained Batch keeps loading for the Sessions it started.

**Not protected:** a top-level host started from the user's own shell, whose environment is
the user's; the child's own key, which it can read; and plaintext files a child can read,
such as `~/.zshrc`, including through a shell that reloads them. `command` reviewers (section 6) are the user's own process, not a child, and still
receive the host's environment apart from the agents connection.

## 4. Parent-child traffic

There are exactly three kinds of traffic between a parent and a child, and
only these notify the parent:

| Kind | Direction | Today |
| --- | --- | --- |
| Message | both ways | parent → child: `create` `instruction`, `send`, `resume`. Child → parent: the child's final answer when its round ends and it has no running members of its own |
| Permission request (decision or resources) | child → parent, waits for a reply | native approval requests, and the child's own `ask_parent`: the parent is notified once per request (event `request`, see below), `wait` returns early, the Agent document shows `pending_requests`, the parent reads them with `requests` and answers once with `reply` |
| System exception | system → parent | an execution ending `failed` or `interrupted`, with `last_result.error` |

Delivery rules:

- Each event reaches the parent once. `last_result.notification` records it:
  `pending`, `queueing`, `queued`, `held`, `waiting`, `delivered`,
  `unconfirmed` or `unavailable`. `status`, `wait` and `retire` always show the
  child's stored `last_message`, whatever the notification state (477; before,
  a delivered body was shown as `null`).
- A parent that is waiting on its child gets the end in that `wait` result,
  not also as a notice (477). While the parent's `wait` runs on the child's
  running execution, it is recorded there (`waiters`, with the waiting
  process). An end that would be pushed to the parent is then recorded
  `waiting` instead of being pushed, in the same record write as the end, and
  the wait settles it `delivered` under the record lock when it returns. Only
  the parent's own wait counts: an ancestor waiting on a grandchild takes
  nothing from the grandchild's parent. The push and the wait claim the end
  under the same lock, so one of them delivers it: a wait that starts after
  the push claimed the end (`pending` or `queueing`) still shows the body, and
  the push still delivers it once. A wait that returns without the end (timed
  out, or a pending request) leaves nothing reserved. A wait that leaves
  without taking its reservation (an exception), or whose process died, gives
  the end back as `held`: without `hold_notices` a control with a receiver
  pushes it once at the next read; with it, the held-notice machinery below
  delivers it. An end that is not pushed (held for a stopped parent, or a
  completed round with running members) is unchanged.
- A wait can also start after the end (a model calls `wait` some seconds
  after `create`). An end being pushed is written with `push_deferred` in the
  same record write; until the push is taken, the parent's `wait` takes the
  end instead (`delivered`, nothing sent). The push is taken under the record
  lock by `take_push(notice)` (returns `False` when the wait took it): the core
  takes it right before calling the receiver, unless the receiver function
  carries `defers_push = True`; such a receiver may wait before sending,
  polling `push_deferred(notice)`, and takes the push itself. GraphTraj's
  receiver does this for a Task member whose turn is running (its Session has
  no terminal `execution.yml`): the child's end waits for the member's own
  `wait`, else it is sent once when the member's turn ends. An idle member,
  and a Main, are sent the end at once as before (correction 1 of 477).
  The end also records `push_holder`, the process that will push it. If that
  process dies before taking the push, the next read under a control with a
  receiver returns the end to `held` and pushes it once, at once (as
  `_claim_lost` does for `owner-exited`). GraphTraj's member Worker makes that
  read of its children right after it writes the turn's terminal record; the
  451 sweep and any later read are the backstop (correction 2 of 477).
  The hold never blocks the call that reports the end: a deferring receiver may
  return `"deferred"`, which leaves the end on its way, and settles it itself with
  `finish_push(notice, delivery)`. GraphTraj holds on a daemon thread, which always
  ends: when the member's wait takes the end, or, with one send, when the member's
  turn ends, its Worker is gone, or `MEMBER_HOLD_MAX_SECONDS` (3600 s, above a
  normal turn) passed. The member's Worker joins its holds (up to 5 s) after writing
  the terminal record (correction 3 of 477).
- Every end notice names the execution it reports in `execution`: the same
  ID as that end's `last_result.id` and as the `execution` of the `create`,
  `send` or `resume` result that started it. A parent whose child ran more
  than once matches each notice to its run by it (449). Each host below
  carries it in its notice document, and the text a host shows the model
  ends its title with `· execution <id>`, for example `[Graftling notice
  from <alias> · completed · execution <id>]`. A notice with no execution
  keeps the title without it.
- A failed or interrupted end notifies immediately, whatever the child's
  members are doing. This includes an end found by reconciliation, with or without
  `hold_notices` (451). When a call that reads the record (`status`, `wait`, `retire`
  and the others) finds a running execution whose owner and Runtime are both gone,
  it ends it `failed` with error `owner-exited` and records it `held` in the same
  write. Without `hold_notices`, a control with a receiver then calls that receiver
  once, after the record lock is released. The notice's `body` is the error message
  for a parent Agent, and a root's notice carries `error`. A control without a
  receiver leaves it `held` for one that has a receiver. The core looks only when some
  call reads the record. GraphTraj's Runner Worker reads the records of a running
  Task member's children every 15 seconds. A Task member that is not running holds
  such an end (`held`); its next run receives it once. Reads do not resume the member.
  A notice to a host receiver carries `error`, as `finished` gives it.
  In that same call, for a Claude or Codex execution, it also stops the tool processes
  that execution left (457, 462). A Claude Code or Codex tool shell runs in its own session, outside the
  Runtime's process group, and only the dead owner would have stopped it. The call
  signals only same-user processes whose environment holds exactly that execution's
  `GRAFTLING_MEMBER_RUN` value (SIGTERM, then SIGKILL after 3 seconds), never itself
  or its ancestors. It records what it found on the execution as `escaped_processes`
  (`found`, `stopped`, `remaining`, each a list of `pid` and `command`). The record
  lock is held up to about 5 seconds longer for this. An execution recorded before
  this change carries no marker and is not scanned. A DSH
  execution carries both facts (463): its `dsh web` service is the Runtime here, and the
  process a DSH tool moves into another session is stopped as below.
  On macOS the environment of Apple platform binaries cannot be read, so the marker
  never finds a tool shell running `/bin/zsh` or `/bin/sh`, or commands such as
  `/bin/sleep`; Claude Code's own Bash tool shell is such a process. So, while the
  Runtime runs, a Claude or Codex execution's owner also records the Runtime's descendants
  about once a second, by parent pid, with each one's pid, process group, uid and
  start time (459). The record is a file in the execution's directory, written without
  the Agent lock; its absolute path is the process fact `tool_descendants`. The call
  that ends the execution `owner-exited` stops each recorded process still alive with
  the same uid and start time (so a reused pid is never signalled), and their current
  descendants, together with the marked processes: one SIGTERM, up to 3 seconds, one
  SIGKILL, up to 2 seconds. Both appear in `escaped_processes`. A record file that
  cannot be read, or a failed process scan, is reported in its `error` field rather
  than as an empty result. Recorded command lines, in the record file and in
  `escaped_processes`, are redacted and cut to 300 characters; redaction covers only
  credentials it can recognize. Names and commands are never matched. A descendant is
  judged only on a settled read (498): after it has executed an image, with a readable
  environment, or an empty one when it is an Apple platform binary. A fork copy that has
  not executed is recorded provisionally (judged again at every sample) only when it
  carries the marker or copies a platform image (a shell subshell). One whose settled
  environment lacks exactly this execution's marker (a Runner Worker, another
  execution's child Runtime) is neither recorded nor descended into. A recorded entry
  that reads readable without the marker is a new image and another execution's, even
  before its exec is complete: it is dropped with everything recorded beneath it, and at
  stop time it and everything recorded beneath it are excluded whatever their own reads.
  The verdict is taken again before each signal: this execution's processes and its fork
  copies are signalled; one whose read is not settled is never signalled and is listed
  under `remaining`. The owner applies the same stop when the execution ends normally or
  is stopped, after the Runtime exits. Known limits: recording can lag one sample behind
  an exec; a process that never gives a settled read (a same-user setuid program; on
  Linux a tool started with `env -i`) is never recorded; while the code-signing status
  lags an exec, a copy of a platform image that is executing a non-platform image may
  read provisional for a moment (inference); a process started and detached between two
  samples (about one second) is found only by the marker, so not when it is a platform binary; a process whose chain of
  ancestors passed through a readable process without the marker is left alone by
  design. On Windows nothing is sampled or scanned: a Runtime's tree is a Job Object
  named after its marker, which no tool can leave, so its processes are listed from the
  job and stopped by terminating it, the job named by the recorded `runtime_job` first
  (637); everything in the job counts as the execution's, a nested managed launch
  included, and a job no longer open under its name is reported in `error`. A Pi execution records `tool_marker` and
  `tool_descendants` too and is stopped the same way (461); Pi starts its bash tool
  detached, outside the Runtime's group, as `/bin/bash`, and stops the running tool's
  process group itself when it shuts down. A background job left by an earlier tool
  call, or any tool process when Pi is killed without shutting down, is stopped through
  the recorded descendants.
  For a Codex child (462) the Runtime is its owned app-server, which the owner starts
  with that execution's own `GRAFTLING_MEMBER_RUN` value (never the parent's) and also
  sets for tool shells through `shell_environment_policy.set`. Codex stops its tool
  processes itself when its stdin closes, but not when the app-server is killed. The
  owner's reclaim runs once the app-server has exited, on its own thread so the
  execution's end is not delayed, and is written to `codex-termination-<turn>.yml` in
  the execution's directory (it may appear after the end is reported; the result does
  not carry it). A Codex host the user started (`CodexHost`), and a
  service reached through a proxy or an existing WebSocket, are not covered.
  On Windows (639) a Codex child and `CodexHost` run as on POSIX: the MCP server Codex
  starts reaches the owner over its named pipe, and no Unix socket permission entry is
  written (`project_access` leaves `dangerously_allow_all_unix_sockets` out, and
  `CodexAppServer.fork_session` accepts `network_profile` and `unix_socket` but selects
  Main's own profile). A tool process inside Codex's Windows sandbox does not reach
  that pipe (645): it is refused with WinError 5, so on Windows Codex uses graftling
  only through the MCP server (README *Known limits*). `CodexHost`'s Session ends
  with the parent's turn, not on a signal: closing the service's stdin ends Codex.
- A completed round of a child that still has running members is recorded,
  not pushed. All rounds stay readable through `status`.
- A notice its parent cannot receive now is recorded `held`, stays readable
  through `status` and `wait`, and is delivered once when that parent next
  runs, including across host processes. A body the parent has read through
  `wait` or `status` is settled `delivered` and is not pushed again. Records
  written before holding (`queued`, `unavailable`) are never replayed. A crash
  between delivery and settling delivers that notice once more, never loses it.
  A child Agent that is itself a parent is continued with its child's reply, on a
  driver that binds a receiver (see *Gaps* for Pi).
  Under GraphTraj this is the 367, 372 and 375 behaviour.
- There is no separate "ask for attention" call and no parent watch switch.
  `ask_parent` is the permission-request kind above, not an attention call:
  it must name `kind` and a `question`, and it waits for an answer.
- A permission request (native or `ask_parent`) notifies the parent once per
  request when the host enables it (since 0.1.2; see *Backend* below). A
  repeated report of the same request notifies nobody again. The notice names
  the request's method and tool only, never its input, and asks for `requests`
  and `reply`; it never answers the request.

**Decision and resource requests.** A child asks its direct parent to decide
or to grant resources (more time, wider scope) with `ask_parent`. agents
retains it on the child's running execution as a request document `{"session",
"execution_id", "request_id": null, "request_token", "method":
"agents/decision", "params": {"kind", "question"}}`. It is distinct from a
native safety approval: no Runtime sees it, and its reply is `{"answer":
"<text>"}` (anything else is `invalid-input`), recorded with `reply_status:
answered`. The child's call waits at most `timeout_seconds`:

- answered: `answer` is the parent's text, `timed_out: false`;
- no answer in time: `answer: null`, `timed_out: true`. This is an explicit
  "no answer", never an approval; the request stays pending, and asking the
  same `kind` and `question` again in the same execution waits for the same
  request (or returns its answer);
- the execution ends first: `stale-execution`; the request is withdrawn.

The answer is information for the child. agents itself grants no time or
scope; the parent does that with its own means (for example `send`, or a new
`create` with a narrower `workspace` inside its own).

**Notice text.** `notice_text(event)` returns the Markdown a Main reads for one
notice, the same for every Runtime: `event` holds `alias`, `event`, `message`
and optionally `execution` and `request`. The first line is the title
`[Graftling notice from <alias> · <event>[ · execution <execution>]]`. The
content follows: a plain `message` verbatim (it is Markdown); a `message` that is
one label line ending in `:` and a JSON object, as an end or a native request
is, gives its `last_agent_message` and `error` (as `**Error:** …`) verbatim, or,
without them, the label and its `params` as a JSON block. The last line,
`Facts: …`, names only what the Main needs to act, each as `<field> \`<value>\``,
in this order: `execution_id`, `outcome`, `request_id`, `request_token`,
`method`, `report`, `key`, then `error code`; a plain message with a `request`
gets `Facts: request \`<request>\``. Every other field (`permissions`, a
repeated `session`, `terminal_confirmed`, …) is left out of the text and stays
in the notice record and the child's `status`.

What the parent sees today:

- **Claude Code host:** each notice is `{"id": "<execution>:<event>",
  "event": {"alias", "event", "message", "execution"}, "text"}`; a `request` notice's
  id is `<execution>:request:<request>`. It enables `request_notices`, for
  children of every Runtime it runs. `text` is `notice_text()` of the event
  (below). The host plugin pushes `text` into the Main Session; otherwise the
  notice is attached as `main_notices` to the next `subagents` result.
  On Claude Code 2.1.314 or later the plugin draws a pushed notice as who sent
  it and what happened (bold sender, the event in words, such as `needs a
  permission reply`), the content as Markdown and the facts line dim; Claude
  still reads the whole `text`. It draws each `subagents` exchange the Main makes
  (`create`, `send`, `resume`, the child's reply and notices on a result) as one
  transcript row Claude does not read: `subagents → <child name>` or `<child
  name> · <event>`, then the content as Markdown. Where Claude Code draws no
  such row, each line goes to `$.ui.log` as `┌ subagents · <from> → <to>`,
  `│ <line>`, `└`. Bodies over 10,000 characters are cut for display only. An end already shown by `wait`
  or `status` is not pushed again. It enables `hold_notices`: a notice stays
  held until the plugin acknowledges its submission (`{"operation":
  "acknowledge", "session", "position": 0, "ids"}`) or a result carries it. A
  result the caller cancelled, or sent to a client already gone, gives it back.
  A child that ends before its own `create`, `send` or `resume` returns can have
  its notice on that very result; the `wait` that follows still shows the
  body, already `delivered` (477). The host interrupts its children when
  Claude Code ends the Session, and those ends are held. The first time a
  Session binds in a host process, whether by a call or the plugin's claim,
  what was held for it is queued, so `claude --resume` of the same Session
  receives it; another Session does not. Adopting this version means running
  `graftling.claude.host configuration --write` again: an earlier copy of the
  plugin never acknowledges, so its pushed notices repeat once per host process.
- **Codex host:** one host event per notice, `{"source": "agents", "alias",
  "event", "message", "execution"}` (`execution` since 449), sent to the parent Session while its turn runs. It
  enables `request_notices`, for children of every Runtime it runs (Codex,
  Claude, DSH, Pi). The `--output` document lists the notices in `deliveries` (`id`,
  `agent`, `event`, `parent_session`, `body`, `accepted`). It enables
  `hold_notices`: a notice that arrives before the parent's turn starts or after
  it ended, or whose event could not be written, is held. A written event
  whose acknowledgement was lost stays `unconfirmed`. A closing host interrupts
  the children it runs and waits up to 10 seconds for their ends, which are
  held (*Claude Code and Codex host shutdown* below). `--resume` sends what was held for that Session once, into the resumed
  turn; a notice not yet sent when that turn ends waits for the next `--resume`.
  While an end's event is on its way, `wait` and `status` show it
  `notification: queueing` with its body (477) and do not settle it, so the
  event delivers it once. An event that could not be written leaves the end
  `held`.
- **Pi host:** it enables `request_notices` and `hold_notices`, for children
  of every Runtime it runs. Each notice is injected into the Pi Session with
  Pi's `pi.sendMessage` as a displayed custom message (`customType`
  `graftling:agent-communication`, content `[subagents notice from <alias> ·
  <event> · execution <execution>]` and the message, `details.execution`, `details.fact` `notice:<id>`, the id as for
  Claude above), with `triggerTurn: true, deliverAs: "followUp"`: an idle
  Session starts a turn with it, a busy one receives it after the current
  turn's work. Pi writes the message to the Session only when a turn takes it
  (`dist/core/agent-session.js:760`), so the notice is `delivered` once the
  extension finds its entry there after Pi's `message_end`; until then it stays
  `held`. It is `unconfirmed` when no acknowledgement of any kind comes within
  10 seconds (it may have been shown, so it is never repeated), and `held` when
  it could not be written or injected. While a notice is on its way, `wait`
  and `status` also show it `notification: queueing` with its body (477) and
  do not settle it; the notice delivers it once. A `wait` already running when
  the child ends takes the end itself and nothing is pushed (see the delivery
  rules above). A permission request does not
  wait for that turn: its child and `ask_parent` go on at once. Before
  injecting, the extension looks for the same `details.fact` among the Session's
  `custom_message` entries; when it is there (a crash after Pi wrote it and
  before the acknowledgement), it acknowledges without injecting again. A notice
  Pi took but never wrote, because the Session stopped or its turn failed to
  start, is delivered by the next host process for this Session; until then the
  host shows it `queueing`. A notice to a Pi parent that is mid-turn is taken at the
  end of that turn, so a permission-request notice can arrive after the parent
  has already answered the request through `wait`, `requests` and `reply`; it
  then costs one more model turn and is still delivered once (observed once on
  the real host, 403). Sources are `@earendil-works/pi-coding-agent` `1.4.0`.
- **Pi Session shutdown** (Pi's `session_shutdown`: quit, reload, new, resume
  or fork):
  the extension stops injecting and closes the host's pipe. The host stops
  pushing, then interrupts every running child, descendants first, and
  waits up to 10 seconds in total for all of them, whether or not they have
  an unanswered request. The ends this causes, and any notice not
  yet acknowledged, are `held`, readable through `status`. Agents, Sessions
  and records are kept. A call that blocks, on an Agent's record lock or inside
  a driver, costs only that Agent: the others are still interrupted and seen to
  end, and the host does not wait for the lock to be released. A model request
  still running when the pipe closes, and the host's notice flusher, can add up to
  3 seconds each before the stop, so a host process ends within 20 seconds of its
  pipe closing; that request's caller is told the operation is unconfirmed. A held
  record lock does not stop the Pi host reading its pipe either: a notice reported
  shown whose record is still locked when the host ends stays `held`, and the next
  host pushes it again. An
  Agent whose latest `status` did not show it out of `active` at that deadline is
  not reported as stopped: the host
  writes one `{"error": {"code": "stop-unconfirmed", "message"}}` line naming
  it to stderr and exits non-zero, and the extension's `session_shutdown`
  handler rejects with that text. The line says every other Agent stopped only
  when each was seen to; if a `status` went unanswered and no Agent was seen
  stopped, it says no other Agent is confirmed either. In the next host's `status` that Agent is `active` with `stopping`
  and the diagnostic `owner-exited; the Runtime process is still running` while
  its Runtime lives; once that is gone, it is in standby with `last_result`
  `outcome: failed`, `terminal_confirmed: false` and error `owner-exited`, and
  that end is held.
- **A DSH child whose owner dies:** every `dsh web` this library starts comes with
  one small watcher process, whatever host or process owns it. If the owner ends
  without closing the service (it was killed, or left with a stop unconfirmed), the
  watcher stops the `dsh web` process group: SIGINT, SIGTERM, then SIGKILL, up to 5
  seconds each. It writes one line to the owner's stderr when it begins and one with
  the outcome, saying `stopped` or `could not stop`, with a timestamp and the pid. In
  a Claude Code host that is `host.log`. It keeps that stderr open until it ends,
  about 15 seconds at most, so a reader waiting for the end of that stream waits as
  long. A normal close stops the group as before, and the watcher leaves with no
  line and no signal. The record still says `running` until the next host: it then
  shows the end as in *Pi Session shutdown* above.
- **Claude Code and Codex host shutdown** (Claude Code ends the Session, or the
  Codex parent's run ends or fails): the host interrupts every execution this
  process runs, whoever created it, and tries again until they end, up to 10
  seconds in total. A call blocked in a driver or on a record lock can add up to
  1 second. Executions other processes own are not touched. An interrupt that
  fails or blocks does not stop the others (`interrupt_owned` keeps that Agent
  in its list and records no stop for it). The ends this causes are held under
  `hold_notices`. Each Agent still owned at that deadline is named in one
  `{"error": {"code": "stop-unconfirmed", "message"}}` line, and the process
  exits non-zero even if a stuck thread would keep it alive. The next host's
  `status` for that Session shows such an Agent as in *Pi Session shutdown*
  above: `active` while its Runtime lives, then standby with `outcome: failed`,
  `terminal_confirmed: false` and error `owner-exited`. A confirmed shutdown
  writes no line and exits as before. Where the line lands:
  - **Claude Code hosts** (`graftling.claude.host` and GraphTraj's): in
    `host.log`, because the host's stderr is that file once it serves MCP.
    `subagents host recorded its children stopped.` is written only when every stop
    was confirmed and no record shows a running execution whose owner process is
    gone while its Runtime still lives. If one does, the host writes one line
    naming those Agents, as started by an earlier host and still having a running
    Runtime; its exit code does not change. The line's absence can also mean the
    host was killed before it got there. The Claude Session does not see the line:
    the host stops its children after Claude Code has closed MCP or is ending the Session, so no
    tool result or notification can reach it, and a Claude Code host has no other
    path into the Session. Read the state through `status` on the next host.
  - **Codex host:** on the stderr of `graftling.codex.host`, and in
    `stop_unconfirmed`, a list of Agents that is empty for a confirmed shutdown,
    in the `--output` document and the result of `CodexHost.run`. The parent
    Session does not see it: its run has ended, so no host event can reach it. A
    run that raises writes no `--output` document, as before, so only the line
    names them. `CodexHost.run` called as a library returns its result and never
    ends the caller's process; only `main` does.
- **Pi Session resumed** with the same configuration: a new host process binds
  the same Session and delivers each held notice once, in the order the
  children ended. It starts when the Session's first turn starts
  (`agent_start`), or two seconds after the start in a Session with a UI where
  no turn has started, because a held notice starts a turn in an idle Session
  and Pi refuses a prompt while one runs (`dist/core/agent-session.js:1667`;
  print mode passes no queueing option, `dist/modes/print-mode.js:105`). A
  notice refused then stays held for the next host process. A Session with no
  UI and no turn delivers nothing and keeps them held. Held notices belong to
  their Session: a new or forked Pi Session does not receive them.
- **DSH host** (1.7): it enables `request_notices` and `hold_notices`, for
  children of every Runtime it runs. Each notice `{"id", "agent", "session", "event",
  "message", "execution", "text"}` (the id as for Claude above; `text` is `notice_text`, 538) goes
  to the plugin, which hands it to the existing `agentMessages.receive` relay
  (`dsh/communication.mjs`): one native `agent-message` relay message from
  the child's Agent and Session, text `text` (a host without it: `[subagents notice from <agent> ·
  <event> · execution <execution>]` followed by the message), communication id `agents-notice:<id>`,
  placed in the Session's next-turn inbox with a wake (545), so each notice
  opens a turn of its own and the UI shows it as that turn's block. The relay admits one
  id once per Session, including across processes, by looking for it in the
  Session's persisted events and inbox (`communication.mjs` `deliver`); that is
  the guard against showing a replayed notice twice. Admitted is
  `delivered`; refused (for example the Session is no longer active in that
  DSH) is `held`; no acknowledgement within 10 seconds is `unconfirmed` (it may
  have been admitted, so it is never repeated). A DSH parent Agent's request
  notice has the relay id `<execution>:request:<request>`, and its end keeps
  `<execution>`, so one execution's notices do not collide.

  When a DSH parent receives a notice depends on its state. Sources are the
  installed DSH `0.2.2-alpha.2` packages under
  `node_modules/@deepseek-ai/`:

  | Parent state | What happens | DSH source |
  | --- | --- | --- |
  | Turn running | The message enters the next-turn inbox; the running turn's later steps claim only next-step input, so it does not take the notice. When that turn ends, the loop opens one new turn per queued notice with no user input | `dsh-agent-loop/lib/index.js:564-569` (`send`), `:103-105` (`claim`), `:737`, `:798`, `:827-831`, `:651-653` |
  | Idle, host alive (a long-lived profile such as `web`, `tui`, `acp` or `sdk`, or `headless` before its runner leaves its loop) | The wake starts a new turn with the notice at once | `dsh-agent-loop/lib/index.js:564-569`, `:618-623` |
  | Idle during maintenance (for example compaction) or right after a cancel | The wake is latched and the turn starts when that activity ends | `dsh-agent-loop/lib/index.js:565-566`, `:619-621` |
  | `headless`, after the parent is idle with no native DSH subagents | The runner flushes and exits. agents children are not native subagents, so it does not wait for them; the host then stops with DSH (next row) | `dsh-headless/lib/index.js:369-373`, `:377-383` |
  | Host or DSH process stopped (Session disposed, DSH exited) | No host runs. At the stop the plugin closes the host pipe; the host stops pushing, interrupts its active children (descendants first), waits up to 10 seconds in total for all of them and holds their ends, readable through `status`. A blocked call costs only that Agent and the host ends within 20 seconds of the pipe closing, as for the Pi host above. An Agent it cannot confirm stopped is reported as for the Pi host above (`stop-unconfirmed` on stderr, non-zero exit, the same `status` in the next host); the plugin writes that text to the DSH logger | `dsh/plugin.mjs`, `graftling/shutdown.py` |
  | On resume (`dsh --profile headless --session-id <id> "<task>"`, or reopening the Session in a long-lived profile) | DSH registers and announces the Session again and a new host binds the same Session. The plugin tells the host to begin when the Session's first turn begins, or two seconds after its `subagents` tool attaches in a Session that starts no turn by itself: a relay message wakes an idle Session, and the `headless` runner applies its permission settings and hands over its task only after the announcement. The host then delivers each held notice once through the relay. A refused notice is tried again, at most six passes five seconds apart in that host's lifetime, and then stays held for a later host. Earlier children are listed by `status` and continue with `resume` | `dsh-agent/lib/index.js:655`, `:710`; `dsh-headless/lib/index.js:263`, `:344`, `:361` |

  Cases without immediate delivery: (1) a running parent receives a notice
  only after its running turn ends, in a turn of its own; a parent that needs
  a child's answer within the running turn calls `wait` for it;
  (2) during maintenance or right after a cancel, only when that activity
  ends; (3) a `headless` parent whose task has ended receives a later notice
  only when resumed: its children are interrupted when DSH exits and their ends
  are held, so a later `dsh --profile headless --session-id <id> "<task>"`
  delivers them in that task's turn, and a parent that needs a child's answer
  within its task calls `wait` for it before ending that task;
  (4) while DSH or the Session is stopped, nothing is delivered, and notices
  are held; (5) on resume, each held notice is delivered once, unless the parent
  read it through `status` or `wait` first.

  A notice the relay admitted and no turn has taken yet survives a stop: DSH
  appends each inbox insertion to the Session as an event
  (`dsh-agent-loop/lib/index.js:198`) and restores the inbox from those events on
  resume (`:26-60`), so the next turn takes it. One case stays open, because of
  how the `headless` runner leaves: a notice admitted after the runner's last
  Session flush (`dsh-headless/lib/index.js:377`) and before its exit (`:383`)
  may not reach the Session file, and it is already `delivered`. Upstream DSH is
  not changed for any of these.
- A grandchild's notices go to its own parent, whatever the grandchild's
  Runtime. A running Claude, Codex or Pi parent Agent takes them into its turn as
  `[subagents · <child> → <parent>]` followed by the message; a standby one is
  continued with a child's reply, in its retained Session. A standby parent is
  not started for a `request`, or for an end without a body: under
  `hold_notices` those are held and taken into its next run (`resume`, `send`,
  or being continued by another child's reply). So is any notice while its
  host process has no receiver for that parent, after a restart for example;
  the host's root receiver never sees it. An end that reaches a parent whose
  turn has just stopped accepting input continues it once when that turn ends,
  unless the parent ended `failed` or `interrupted`, or was retired. A parent
  reading its child's end through its own `wait` or `status` settles it; an
  ancestor reading a grandchild does not, since `delivered` would keep the
  notice from that child's parent.
- A Pi parent Agent gets a notice through RPC `prompt` with
  `streamingBehavior: "steer"`. Pi acknowledges when it queues the text, and
  takes it before its next model call (`message_start` of the user message); the
  record is `delivered` from the acknowledgement. Its own timing:
  - Held notices are flushed when `driver.start` returns, which is before Pi has
    accepted the turn's first prompt. The receiver waits for that, up to 30
    seconds (the RPC limit), so a `resume` with held notices can take that long
    and they reach the turn it starts. When the wait expires the notice stays
    `held` for that turn's end or the next run.
  - A stop or a dying process drops what Pi has queued. A notice Pi acknowledged
    and never took returns to `held` when the parent ends `interrupted` or
    `failed`, its body readable again, and the next run takes it. The same holds
    for a continued turn's prompt. A notice Pi took stays `delivered`. A
    `completed` turn settled with Pi's queue empty, so nothing returns.
  - A refused `prompt`, a stopping or ended execution wrote nothing: the notice
    stays `held`, or continues a standby parent as above. An acknowledgement not
    received in 30 seconds may have been taken: `unconfirmed`, never repeated.
  - Remaining windows. A killed host process cannot return what Pi dropped: it
    stays `delivered`. A Pi extension whose `input` handler
    rewrites or handles the notice hides it from this check, so a stop returns it
    and it can arrive twice. A stop that ends the parent between its receiver
    returning and the core recording `delivered` keeps `delivered`.
- `event` is `completed`, `interrupted`, `failed` or `request`; `message` is
  the child's answer, else the error message, else the outcome. For
  `request` it is a short credential-free text naming the method and tool
  (`ask_parent`'s method is `agents/decision`; its question is not included),
  for example `Permission request claude/can_use_tool for Bash waits
  for your reply. Read it with requests and answer once with reply.`

**Backend.** `AgentControl(root, drivers, event_receiver=..., request_notices=
False)`. With `request_notices=True` (since 0.1.2), when a driver reports a
new native request through `ExecutionEvents.request`, or a child's
`ask_parent` adds a new request, the core calls the parent's receiver once: a parent Agent's native receiver, else the host's
`event_receiver` for a root. The notice is `{"parent", "agent", "session",
"execution", "body", "outcome": "request", "request"}` (`request` is the
request's token, else its native ID as JSON); a root's notice adds
`"creator"` and `"error": null`, as an end notice does. A receiver error is
ignored: the request stays readable through `status` and `requests`. The
default `False` keeps a host's notices to ends only, as before 0.1.2.
`request_notices="decisions"` (since 0.2.2) applies this to `ask_parent` only,
for a host that keeps its children's native requests to `wait` and `requests`.
GraphTraj's own host does this.

With `hold_notices=True` (since 0.2.1; the default `False` writes no new field or
value, apart from the `held` of a reconciled end above) a notice its parent cannot
receive now is kept in the record:

- A receiver may return `"held"`. For a root's end, so do a receiver that
  returns `False` or raises, and a control without a receiver. An end a process
  died before reporting (`owner-exited`) is held too. A receiver that returns
  `"unconfirmed"`, or a parent Agent's receiver that raises, leaves it
  `unconfirmed`: not repeated.
- A request is `held` before its receiver is called, in the execution's
  `request_notices: {<request>: "held"|"delivered"|"unconfirmed"}`. The request
  document does not change.
- `held_notices(caller)` returns every undelivered notice addressed to `caller`,
  oldest first, in the shape a receiver gets: for a root caller those of the root
  Agents it created (the scope of `status`), for an Agent caller those of its
  direct children. It lists ends `held`, or left `queueing` or `pending` by a
  process that died, and `held` requests while their execution runs unanswered:
  a request whose execution ended is withdrawn, and its end covers it. Retired
  Agents are left out.
- `notice_open(notice)` says whether one notice still waits.
- `settle_notice(notice, delivery, reopen=False)` marks one notice `delivered`,
  `unconfirmed` or `held` and returns whether that changed anything. `delivered`
  and `unconfirmed` are final unless `reopen`, which is for a tool result that
  carried the notice and was discarded.
- `ExecutionEvents.return_notice(notice)` (since 0.2.2) is that `reopen` for a
  driver: a child's notice its Runtime acknowledged and then dropped is `held`
  again. It does nothing without `hold_notices`.
- `settle_shown(request, document)` settles `delivered` what one successful
  `wait` or `status` showed, in either request form and including the hierarchy
  form's `children`, and returns those notices. It settles only ends addressed
  to the root caller; the core does the same for a parent Agent's own calls. It
  runs only where a host calls it, so a host's own internal `wait` settles
  nothing. A `queueing` end is settled only when nothing is pushing it: an end
  whose push is under way, or a `held` end a host shows as `queueing` while it
  flushes it, is left to that push (477; before, a host hid such a body and an
  end with a hidden body was not settled).
- `close_notices()` stops delivery for a host about to stop its children: later
  ends and requests are held in the same record write, no receiver runs and no
  parent is continued. `interrupt_owned()` calls it; a host stopping children
  another way calls it first.

A parent Agent's held notices are handed to its bound receiver after `driver.start`
returns, so a driver's receiver must take input by then, or wait for it as the
Pi driver's does.

Gaps, by owner:

| Gap | Owner |
| --- | --- |
| A notice admitted between the `headless` DSH runner's last Session flush and its exit (*DSH host* above; `dsh-headless/lib/index.js:377`, `:383`): the relay answers before that write | Upstream DSH; not changed |
| A killed Claude host leaves its children's executions `running`: Claude Code can kill the host before it stops them (`mcp.py` `INTERRUPT_SECONDS`), so there is no notice yet. The notice arrives on a later host process, or read it through `status`. In one real run (403), Claude Code 2.1.314's SIGINT left the host time to finish (`agents host recorded its children stopped.`, in all 3 Claude runs of that step), and the end arrived as `interrupted`. In another (392, a reviewed DSH child), the log ended at the SIGINT line with the stop unfinished; that Claude Code's later signal ended it is an inference. A DSH child's process group no longer outlives the host (*A DSH child whose owner dies*). Pi, Claude and Codex children are started with a stdin pipe from the host, which closes when it dies; whether each one then ends has not been tested | Unassigned, needs Main |
| The notice title names GraphTraj | 394 |

### 4.1 Native approval per Runtime

agents uses each Runtime's own approval where it has one and never loosens
its sandbox, network or write limits. A request the Runtime asks about is held
for the direct parent as above.

| Runtime | How native approval is enabled | Configuration agents writes |
| --- | --- | --- |
| Claude Code | The supplied `permission_mode`; Claude's permission prompts arrive through `can_use_tool` | Passes the mode as `--permission-mode` and `permissions.defaultMode`; nothing else |
| Codex | `approvals_reviewer`, default `auto_review` (Codex's own reviewer decides) | Sets `approvals_reviewer = "auto_review"` when the settings name no reviewer, and `features.exec_permission_approvals = true`. `approval_policy`, sandbox, permissions and network stay as supplied. With a connection's `review` (section 6): `approvals_reviewer = "user"`, so Codex hands each approval to the review plugin; `approval_policy = "never"` is refused with `invalid-config`, and a Session Codex reports as `never` ends `failed`, because no request would reach the reviewer |
| Pi | Pi has no approval of its own; extension dialogs (`extension_ui_request`) are the requests | None. With a connection's `review` (section 6): the agents extension's `tool_call` hook, enabled by the owner for that execution; a reviewed Pi with no agents connection is refused with `ROLE_CONFIG_UNSUPPORTED` |
| DSH | The `permission` profile patch, approval `ask`, for the chosen sandbox mode | The `sandbox-policy` and `permission` patches; `dsh/approval-request` is the request. With a connection's `review` (section 6): also the `agents-review` plugin row |
| Antigravity (`agy acp`) | agy's own permission requests (`session/request_permission`), which agy 1.5.20 sends for shell commands and MCP tool calls alike (options `allow`, kind `allow_once`, and `deny`, kind `reject_once`); `--sandbox` when the host's `runtimes.antigravity.sandbox` is true | None. Each request is held for the parent (method `session/request_permission`, agy's `params` unchanged); a reply is `{"optionId": <an offered option>}` or `{"outcome": "cancelled"}` (agy's reject option, else `cancelled`); an `allow_always` option is refused with `authority-denied`. With a connection's `review` (section 6): the reviewer is asked first; `allow` selects agy's `allow_once` option, except for a call agy asks to run outside its sandbox (`BypassSandbox`), which like any other decision is held for the parent with `params.review` added |

**Claude's reported permission mode (578).** Claude Code reports the mode it
actually runs under in its system init (`permissionMode`), after the
instruction was already sent. It can differ from the requested
`permission_mode`; on the real host, a `claude-haiku-4-5-20251001` child
asked for `auto` was reported as `default`. agents never treats a different
mode as the requested one:

- A mode narrower than the request, where Claude only asks or refuses more,
  lets the run go on and complete: `default` (or `manual`), `plan` or
  `dontAsk` for a requested `auto`, and `plan` or `dontAsk` for a requested
  `default`. Its prompts reach the parent as usual. While that execution
  is the child's latest, `status` adds
  `permission_mode: {"requested", "observed", "narrower": true}`; a later
  execution that reports the requested mode drops it. The
  child's diagnostics carry the warning `permission_mode_narrower` and
  `permission_mode`. The Session's `permissions` record and the outcome's
  `permissions` show `matches_request: false` and `narrower: true`.
- Any other mode fails the run with `RUNTIME_REQUEST_FAILED` "Claude did not
  confirm the requested permission mode.": a wider one (`auto`,
  `acceptEdits` or `bypassPermissions` for a requested `default`;
  `bypassPermissions` for `auto`), one that cannot be compared (`acceptEdits`
  against `auto`), or an unknown or missing one. That init is the first point
  where the mode is known. agents interrupts the running turn there and then
  stops the process, so the turn does not continue while the input closes.
  The `permissions` record keeps both modes, with `narrower: false` for a
  known mode.

**Codex auto review relay.** Under `auto_review`, Codex decides approvals
itself and reports the outcome only as an `item/autoApprovalReview/completed`
notification (Codex 0.164 app-server). agents turns an outcome of `denied`
(a refusal) or `timedOut`/`aborted` (the reviewer failed) into a request for
the direct parent, with `method: "item/autoApprovalReview/completed"`,
`request_id: "auto-review:<reviewId>"` and the notification as `params`.
Approvals are not relayed. Codex 0.164 has no "escalate" outcome; an action
Codex hands to the client as a server request is held like any native
request.

- The child's execution stays active until the parent answers, even if the
  reviewed turn has ended. `reply` takes exactly `{"decision": "accept"}` or
  `{"decision": "decline"}`.
- `accept` after `denied` records Codex's one-retry approval
  (`thread/approveGuardianDeniedAction`). After a reviewer failure no native
  record is written. Either way the child is told it may retry once, and the
  retry **goes through auto review again**: the parent cannot approve the
  action itself, widen it, or skip the reviewer. If Codex refuses the
  approval, `reply` fails and the request stays pending.
- `decline` keeps the refusal; the child is told not to retry.
- The answer reaches the child as input to its running turn; an accepted
  answer after the turn ended starts one follow-up turn. A declined answer
  after the turn ended starts nothing.
- Interrupting the child drops its unanswered relays.

**Claude review plugin (386).** A Claude child whose connection names a reviewer
(section 3) has every tool call judged in a `PreToolUse` hook on its own control
pipe, except the bound `mcp__<mcp_server>__subagents` tool (`mcp__graftling__subagents`
unless a consumer sets `ClaudeExecution.mcp_server`, 1.4): it is the child's channel to
its parent, limited by agents' authority checks, and must work when the reviewer
is down. Read-only tools are reviewed too. The hook's timeout outlasts the
reviewer (its timeout plus 60 seconds, at least 600), and the host always answers
before it, so nothing depends on what Claude does past it. On Claude Code 2.1.314
a hook past its timeout was cancelled and the call did not run (one observation,
one tool); a hook that errors is untested. Without a reviewer the hooks and
settings are unchanged.

- `allow`: the hook answers `{}` with no permission decision, so Claude's own
  rules, mode and sandbox still apply. A later `can_use_tool` for that call (same
  `tool_use_id` and input; without an ID, the exact tool and input) is answered
  with its original input and does not reach the parent, unless it names
  `blocked_path` or the input sets `dangerouslyDisableSandbox`: the reviewer was
  not asked to widen a native limit, so those are held as native requests. A
  prompt for any other call is held as before.
- `deny`, `escalate` or a failed review, including any error in this path: the
  hook answers Claude's own `deny`, telling the child its parent has been asked
  and not to retry, and a request is held with `method: "agents/review"`,
  `request_id: "agents-review:<uuid>"` and `params` `{"tool", "input", "decision",
  "reason"}`. An identical call while that request waits is refused without
  asking the reviewer or the parent again.
- `reply` takes exactly `{"decision": "accept"}` or `{"decision": "decline"}`.
  `accept` releases one retry of exactly that call: it skips the reviewer, not
  Claude's own limits, and a repeat or a changed input is reviewed again.
- The answer reaches the child as input to its running turn; an accepted answer
  after the turn ended starts one follow-up turn. A declined answer after the turn
  ended starts nothing. The execution stays active until the parent answers.
- Interrupting the child drops its unanswered requests and releases; a release
  also ends with its execution.
- Each decision and released retry is recorded in `review.jsonl` in the child's
  execution directory, without the tool input. The reviewer's key variable is not
  passed to the child.

## 5. `extra_fields` in the normalized Session

The header and any event may carry an `extra_fields` container:

- `extra_fields` is a JSON object. Keys are non-empty strings naming a
  namespace (`extra_fields.<namespace>`); values are any JSON value without
  non-finite numbers. agents validates only this container
  (`validate_extra_fields`); each namespace validates its own content.
- Each namespace versions itself, for example `extra_fields.graphtraj =
  {"version", "projectId", "agentId", "taskIds"}`.
- A reader that does not know a namespace ignores it safely; agents itself
  never reads a namespace. An extension field never changes the meaning of a
  core field, and never affects messages, order or identity.
- Header fields are attached when the archive is created, through the
  collectors' `extra_fields` argument, which hosts fill from `create`'s
  `extra_fields` argument (or `AgentControl.create(..., extra_fields=)` in
  programmatic construction); configuration is not a source today. The first
  writer's header is kept: reopening with a different header is refused.
- Event fields are written only by programmatic extensions:
  `SessionArchive(..., event_fields=callable)`. The callable receives a copy
  of each event about to be written (newly published events and drafts) and
  returns an `extra_fields` object, merged by namespace, or `None`. A
  published event keeps the fields it was first written with. Model arguments
  never reach it.
- Credential redaction applies to `extra_fields` in the header and in events
  before they are written: credential-named keys and recognizable secrets
  (bearer tokens, `sk-` keys, URL passwords, credential environment values)
  become `[redacted]`. Native content is archived losslessly and is not
  redacted.
- Old files: a top-level `graphtraj` key is read as described in section 1.5:
  its product keys become `extra_fields.graphtraj`, its core keys become core
  fields. New files are written only in the new form.
- The protocol version increase is carried by `header.version` (4 → 5).
  Readers older than agents 0.2.0 refuse version 5, so this is an
  incompatible change under section 7.

All existing fidelity rules stay (native order, no reordering by notice
time).

## 6. Review plugin decision format

**Format and rules: 385 (`graftling.approval`); the review plugin: 386,
387.** When a Runtime's native approval is missing or
unusable, the agents review plugin judges each tool call the adapter can see
before it runs. Every
Runtime adapter accepts the same decision document from the reviewer and
nothing else:

```json
{"decision": "allow", "reason": "Reads a file inside the assigned workspace."}
{"decision": "escalate", "reason": "Pushes to a remote; needs the parent."}
{"decision": "deny", "reason": "Deletes files outside the task."}
```

| Field | Required | Values |
| --- | --- | --- |
| `decision` | yes | `allow`, `deny` or `escalate` |
| `reason` | yes | non-empty string, shown to the parent and kept in the record |

Rules:

- The document must be exactly one JSON object with these two fields and
  types. Any other field (`category` included), value or shape, an empty
  answer, a timeout, a connection failure or any reviewer error is a **failed review**: the call is refused
  and goes to the direct parent, with the failure as the reason.
- `allow` lets the call run. It is the only decision that does.
- With `deny` and `escalate` the call does not run and goes to the direct
  parent, which may release it within its own authority: Claude refuses it at
  once and releases one exact retry; Codex holds the native request, and Pi and
  DSH hold the call, until the parent answers. The root may refer it to a person.
- The format is the same for every Runtime and every reviewer model. Adapters
  translate it to their native hook; native fields never appear in it.

agents applies no high-risk rule of its own to requests, reviews or replies:
safety rests on workspace isolation (section 2), the Runtime's native
sandbox and approval or auto review (4.1), the review plugin where native
approval is missing (386, 387), and parent fallback below.

**Parent fallback (layer 4).** A refused or failed review, and every native
request the Runtime itself hands over, reaches the direct parent as a pending
request (section 4). Before `reply` reaches any driver, agents checks it
against the request as the Runtime reported it (a parent's edited copy is not
used):

- a declining reply (Claude `behavior: deny`, Codex `decline`/`cancel` or
  empty `permissions`, Pi `confirmed: false`/`cancelled`, DSH `reject`)
  always passes;
- an approving reply may grant at most what was asked, else
  `authority-denied`: Claude may not replace the tool input; Codex may answer
  only `accept` (not `acceptForSession` or a policy amendment) and only the
  requested permissions for the turn; a Pi `select` must pick an offered
  option;
- a request held by the Claude, Pi or DSH review plugin (`agents/review`, 4.1 and
  below) takes exactly `{"decision": "accept"}` or `{"decision": "decline"}`, else
  `invalid-input`.

The parent's own sandbox is not compared with the request; a parent should
decline what it could not do itself. The root may refer a request to a
person: the person answers in the root's own host (its native approval of
the root's `reply` call, or the conversation), and the root then replies.

**Review request.** The reviewer receives `{"version": 1, "runtime", "tool",
"input", "cwd", "instruction", "native"}`: the exact planned call, its working
directory, the task the direct parent gave (bounded to about 20000 characters,
with a `<truncated .../>` marker) and the Runtime's own facts (`native`, or
`null`). `tool` is the Runtime's name for the call; for Codex, the approval
method.

**Connection (section 3).** The shared policy, `graftling/review_policy/`, is
the reviewer's prompt only. A `base_url` reviewer gets one POST to
`{base_url}/chat/completions`, with the policy as system message, the request as
JSON user message and `stream: false`. There are no retries and no redirects. It
must finish with `finish_reason: stop`; the message content is parsed as above,
with no repair and no stripping of code fences. A key variable that is missing
or empty is a failed review naming only the variable. A `command` reviewer gets
`{"policy", "request"}` on stdin and answers the decision document on stdout; it
is killed at its timeout, and a non-zero exit is a failed review. Every failure
reason is free of credentials and of echoes of the request; an HTTP failure
keeps the status and the provider's `code`, `type` and `message`. The reviewer's
`api_key_env` variable is read only by the host and is removed from the child's
environment, unless the child's own connection gives it that variable.

**Connectivity check.** `create` sends one review call through the same path
with a fixed harmless request (`runtime: subagents`, `tool: subagents/connectivity-check`;
`agents` and `agents/connectivity-check` before 0.9.0), bounded by the
reviewer's timeout. A well-formed decision of any value passes. A transport
failure or an invalid document fails `create` with `review-unavailable` and the
reason, so an endpoint that would reject every review is reported at once.

**Codex adapter.** Every command, file change, permissions and MCP tool call
approval is reviewed before it runs. Calls Codex runs without asking, because
its sandbox and `approval_policy` allow them, are not reviewed and stay inside
that sandbox; a granular `approval_policy` object is not inspected. A request
Codex hands over may ask to go beyond its sandbox, and `allow` grants that one
request, as Codex's own reviewer would; this differs from Claude, where the
reviewer's allow never answers a sandbox or directory prompt. `allow` accepts exactly that request, with
the exact requested permissions for the turn and no persistent trust. `deny`,
`escalate` or a failed review holds the same native request for the direct
parent, with `params.review: {"decision", "reason"}` added: `requests`, the
single notice, `wait` and the reply checks above work unchanged, and interrupting
the child drops the hold. There is no retry and no second review. Each decision
is appended to `review.jsonl` in the Agent's driver directory, without the tool
input (internal, like the rest of that directory). A decision that cannot be
written does not run.

**Pi and DSH adapters (387).** Both hold the tool call until it is answered, like
Codex and unlike Claude, so the reviewed call is the call that runs and there is
no retry. The native side waits with no timeout of its own: Pi's dialog
(`rpc-mode.js`) and DSH's approval wait in `serviceAsk`. In both:

- `allow` lets the call run with nothing reaching the parent. It answers only this
  review: Pi's sandbox and DSH's sandbox, permission mode and guards still apply.
- `deny`, `escalate` or a failed review, including any error in this path, holds
  the call. A request reaches the direct parent with `method: "agents/review"`,
  `request_id: "agents-review:<uuid>"` and `params` `{"tool", "input", "decision",
  "reason"}`. `reply` takes exactly `{"decision": "accept"}`, which runs that one
  call once with no second review, or `{"decision": "decline"}`, which refuses it.
- Interrupting the child, or its end, drops every hold and every review in
  progress, and those calls do not run.
- Each decision is appended to `review.jsonl` in the Agent's driver directory,
  without the tool input, before it takes effect. A decision that cannot be written
  does not run.
- The reviewer runs in the host, outside the child's sandbox and off the threads
  reading the Runtime's protocol; no sandbox, network or write grant is added for
  it. Its `api_key_env` variable is removed from the child's environment, unless
  the child's own connection names that variable. DSH reads `DEEPSEEK_API_KEY` when a
  connection names no key, so `create` refuses that connection beside a reviewer on
  `DEEPSEEK_API_KEY` unless a key file exists (DSH children, section 2). Files are checked
  by existence and not read, so one that holds no DeepSeek key still fails at start
  with the native `session/model-unavailable`.
  For Pi, `create` asks Pi's own model listing instead, without reading a credential: a
  connection naming no key, with no `base_url`, is refused with `invalid-config` when Pi
  offers the model with the reviewer's variable and not without it. Any other answer, or a
  listing that fails, is no refusal, and a login in the connection's home counts as its own.
- The bound subagents tool, `mcp__<server>__subagents` for the server the child actually
  registered (`graftling`, or a consumer's `mcp_server` or `server`, 1.4), is not
  reviewed and is the only tool that is not: it is the child's channel to its parent,
  limited by agents' authority checks, and must work when the reviewer is down. A
  tool named `subagents` on any other MCP server, and a tool named `agents` on any
  server, is reviewed. On DSH a child without the
  agents plugin row exempts nothing.
- Before the first prompt the owner establishes that the hook is installed, else
  the execution ends `failed` with `RUNTIME_REQUEST_FAILED` and no model work. Every
  execution checks this, `resume` included. Without a reviewer the hooks, settings
  and approval modes are unchanged.

*Pi.* A `tool_call` handler in `pi/extension.mjs` holds each call on a native
`confirm` dialog whose reserved title the owner chooses for that execution and
passes in `GRAFTLING_PI_REVIEW`. The extension removes the variable from its
environment at once, so no tool's process inherits the title. A dialog with that
title never reaches the parent as `pi/confirm`; any other dialog is an ordinary
native request. Pi documents a `tool_call` handler failure as blocking the tool
(`docs/extensions.md`). Calls a tool makes through `ctx.executeTool`, such as
codemode's, go through the same pipeline and hooks (`agent-session.js`
`_executeNestedToolCall`), so the outer and each nested call are reviewed. The hook
is established by RPC `get_commands` reporting the `agents-review-hook` command from
this `extension.mjs`.

Limits on Pi 1.4.0. Pi loads `--extension` paths before the connection home's
extensions (`resource-loader.js`, `mergePaths`) and runs `tool_call` handlers in that
order, in place on one `input` (`docs/extensions.md`), so an extension in the
connection's home can change a call's input after it was reviewed; that home is the
user's own trust decision. A `mcp.json` server named `graftling` in that home overrides
the bound one (`docs/mcp.md`), and its `subagents` tool would have the exempt name.

*DSH.* The `agents-review` row (`dsh/review.mjs`) is a `tools/pre-execute` listener
that calls DSH's own decision first. A native deny stays denied and a native ask
stays a native `dsh/approval-request` for the parent, unreviewed. Only a call DSH
itself would allow becomes a review, as an approval ask marked by a key of
`displayReason` that holds the tool and exact arguments. Native asks set only fixed
locale keys there (`dsh-sandbox`, `dsh-experimental-auto-review`), and model-written
text reaches their values and `reason`, never a key, so the classification does not
rest on text a model can influence. A frame whose mark is absent, malformed or names
another tool or call is an ordinary native request: no reviewer call and no
`allowed-once`. A sandbox escalation is a separate native ask inside the tool body
(`approveEscalation`), so it reaches the parent even after the reviewer allowed the
call: the reviewer's `allow` never widens the sandbox. The outer `run_code` and each
inner call are reviewed. The hook is established by a file the row writes when it
registers, named for that execution.

*DSH's own auto-review and this plugin.* In an agents child DSH's experimental
auto-review (`@deepseek-ai/dsh-experimental-auto-review`) never applies. The plugin
applies when the connection names a reviewer; otherwise a request DSH asks about
goes to the direct parent as in 4.1. Auto-review acts only under the `auto` permission
preset, which it registers and which runs with Full access (no file sandbox). agents
never selects that preset: it accepts only `read-only` and `workspace-write`
(`dsh/settings.py`) and writes approval `ask` for the chosen mode. agents' profile,
`dsh-base` and `dsh-web-app`, does not install that layer. If a connection's own home
has it installed, its listener calls `next()` because the preset is not `auto`. It
also reviews with the child's own provider and model, unlike this plugin's separately
configured connection.

## 7. Version rules

agents follows semantic versioning on the interface above.

**Incompatible** changes:

- removing or renaming a command, flag, exit status, MCP method or tool,
  feature, argument, result field, error code, config field, entry point
  group or public Python name;
- changing the meaning or type of any of them, or a default that changes
  observable behaviour;
- accepting less than before: a new required argument, a narrower type or
  value range, a new rejection of a request that used to succeed;
- an archive change that current readers cannot read, including raising
  `header.version`;
- changing the decision format in a way current adapters or reviewers would
  reject or read differently.

**Compatible** changes: new features, new optional arguments, new result
fields, new error codes for new situations, new config fields with defaults
that keep current behaviour, new archive fields, events or `extra_fields`
namespaces that current readers ignore, and fixes that make behaviour match
this document.

Consumers must ignore result fields and archive fields they do not know.

Recorded classifications:

- 0.14.4 is compatible (patch release): a Pi child with `base_url` and no `api_key_env`
  now also projects the selected provider's stored entry from `agent_dir/auth.json` into
  the per-run `0600` `auth.json` (removed when the run ends) and omits `apiKey` from the
  generated `models.json`, while `api_key_env` still takes precedence and the absence of
  both keeps `'apiKey': 'local'`; `pi_destination` distinguishes an unlisted or
  extension-only provider rejected under `--no-extensions` from a broken listing and
  points extension-provided providers at `base_url` and `api`; and the Antigravity
  `PreToolUse` hook (`graftling.antigravity.hook`, 1.8) forwards a controlled `decision`
  in `("allow", "deny", "ask", "force_ask")` (never `"auto_approve"`) and optional
  non-empty string `reason` returned by an authenticated host's `prepare` reply while
  keeping an omitted `decision` (such as `{"prepared": true}`) answering
  `{"decision": "allow"}` and failing closed with `deny` on non-object replies,
  unsupported decisions, or invalid `reason` types; and `AntigravityExecution` (1.3, 1.9)
  adds the overridable `own_mcp_tools()` hook (default `frozenset({'subagents',
  *self.extra_tools})`) and, when no `review` is configured and `mode == 'auto'`, locally
  answers `session/request_permission` for non-`BypassSandbox` calls to `own_mcp_tools()` on
  `mcp_server` (`mcp_<server>_<tool>` or non-conflicting `call_mcp_tool`) using
  `allow_always` then `allow_once` without holding for the parent, while keeping configured
  reviewers, non-`auto` modes, other MCP servers, undeclared tools, missing allow options
  and `BypassSandbox` requests on the existing approval path. Existing hosts and callers
  keep unchanged behaviour; a GraphTraj on 0.14.x keeps `graftling>=0.14.0,<0.15` (and
  raises its lower bound to `0.14.4` when relying on 0.14.4 behaviour).
- 0.14.3 is compatible (patch release): a Pi child's stored login is a private `0600`
  file holding only the selected provider's entry, removed when each run ends, instead of
  a link into the native Home; a Pi package and Node runtime under the Home are readable
  and write-protected in the child's sandbox; `pi_destination` names a model the host's Pi
  does not list. No interface changes; a GraphTraj on 0.14.x keeps
  `graftling>=0.14.0,<0.15`.
- 0.14.2 is compatible (patch release): a Claude Code child's sandbox may also read the
  host interpreter's `sys.base_prefix` (and `sys.real_prefix` when set), so a Python started
  in it from a venv or `uv tool` host finds its standard library. No interface changes; a
  GraphTraj on 0.14.x keeps `graftling>=0.14.0,<0.15`.
- 0.14.1 is compatible (patch release): the Claude Code host's plugin module associates a
  call at `tool.run` instead of `tool.check` and names every argument of it, so a call with
  `arguments_file` is served; `configuration --claude` became optional and repeatable,
  `claude` may be a list, a Desktop App slot change is accepted, and `graftling.claude`
  gained `claude_executables`, `configured_claude` and `claude_parent` (1.1, 1.3). A single
  `claude` path is read and written as before. A GraphTraj on 0.14.x keeps
  `graftling>=0.14.0,<0.15`.
- 0.14.0 is incompatible and raises the minor version, by the user's decision of 2026-12-01 (Worldline
  user-decision 20261201T213421.240565+0900): `antigravity` is a child Runtime (678, 682), so 657's documented
  refusal of `antigravity` as a child (`unsupported-runtime`, `invalid-config`) is withdrawn, which changes
  observable behaviour; a managed child's own agy no longer has its tools denied by the workspace hook (680).
  A GraphTraj on 0.14.x keeps `graftling>=0.14.0,<0.15`.
- 0.13.1 is compatible (patch release), by the user's decision of 2026-12-01 (Worldline
  user-decision 20261201T104804.639054+0900): the bundled plugin manifests (`dsh/package.json`,
  `pi/package.json`, `claude-plugin/.claude-plugin/plugin.json`), left at `0.12.0` in the `v0.13.0`
  tag, match `__version__` (`0.13.1`), and the `0.13.0` / `0.13.1` entries and real-host status
  are recorded here (676). A GraphTraj on 0.13.x keeps `graftling>=0.13.0,<0.14`.
- 0.13.0 is incompatible and raises the minor version, by the user's decision of 2026-12-01
  (Worldline user-decision 20261201T005746.440353+0900): on POSIX `graftling.antigravity.host
  configuration --write` now also writes and enables a managed Sidecar in `~/.gemini/config` by
  default (`--no-sidecar` restores workspace-only writes; 674, 1.8), changing a default's
  observable behaviour. Compatible in the same release: `AgentapiEnvironment` and `NoticePush`
  (670, 677), the 0600 FIFO handshake, `register-agentapi`, `sidecar`, `uninstall`, the plugin's
  `register_agentapi.py`, the `PreInvocation` hook and `guide` operation, `write_adoption`'s
  atomic replacement, and `record_lock_owner`'s optional byte range (674). A GraphTraj that relies
  on them needs `graftling>=0.13.0,<0.14`.
- 0.12.0 is incompatible and raises the minor version, by the user's decision of
  2026-11-29 (Worldline user-decision 20261129T180754.573774+0900): no child Runtime,
  child MCP server or Codex tool shell receives an `ANTIGRAVITY_*` variable, whatever
  `pass_env` or `api_key_env` names (657, 3.1). A child used to inherit them, and a
  `pass_env` naming one used to pass it: a default that changes observable behaviour
  and accepting less, as 0.3.0 (433) for credential-class variables. Compatible in the
  same release: the `graftling.antigravity` package and host (1.8), the hook
  operations' `prompted` (659), and `antigravity` refused as a child Runtime with the
  codes an unknown Runtime already got (`unsupported-runtime`, `invalid-config`; only
  the message changes, 1.2). A GraphTraj on 0.12.0 needs
  `graftling>=0.12.0,<0.13`.
- 0.11.0 is compatible and raises the minor version by the user's decision of
  2026-11-28, where these rules give a patch: native Windows support (632-652). On
  POSIX only two `authority-denied` messages of the Claude Code host change (652); the
  code is unchanged and messages may change (1.2). On Windows, what is now refused
  (a Claude or Pi child, the marketplace plugin, a Runtime whose Trace link cannot be
  created) never worked there, and what failed there before (the Codex parent host,
  `stop_marked_processes`, the hosts) now works. New: the recorded `runtime_job`. A
  GraphTraj on 0.11.0 needs a range that includes it: `graftling>=0.10.0,<0.12`.
- 0.10.0 is incompatible and raises the minor version (613): a Claude connection with
  `base_url` and no `api_key_env` is now refused with `invalid-config` at host start,
  `create`, `models`, `discover_models` and every later launch, including send and
  resume of an Agent recorded before; that configuration used to start, and its child
  sent the host's Claude login to the endpoint. Compatible in the same release: the
  feature `models`, `create`'s optional `provider`, `discover_models`' `groups` and the
  error code `invalid-provider` (609), and DSH providers other than `deepseek-official`
  that the installed DSH serves (608). A GraphTraj that uses `provider` or `groups`
  needs `graftling>=0.10.0,<0.11`.
- 0.9.0 is incompatible and raises the minor version (591): the MCP tool `agents` is
  renamed `subagents`, with no alias for the old name. `TOOL_NAME` (a public Python
  name) changes value; `tools/list` and `serverInfo.name` say `subagents`; the model sees
  `mcp__<server>__subagents` (`mcp__graftling__subagents`). The commands `agents` and
  `agents-mcp` (entry points) are renamed `subagents` and `subagents-mcp`. The Claude
  Code marketplace plugin's server key `agents` is renamed `subagents`, so its tool is
  `mcp__plugin_graftling_subagents__subagents`. The review exemption, display, hook
  matchers, Pi's `--tools` owner entry and the Claude child's startup check follow the
  new name; a tool named `agents` is now reviewed like any other. The reserved
  extra-tool name is `subagents` only. `claude_host_plugin` raises `RuntimeError` for a
  template whose tool line differs from `TOOL_NAME`. Allow rules, `--allowedTools` and a
  create's `tools` / `disallowed_tools` that name the old tool must be changed: a
  `disallowed_tools` entry naming the old tool no longer denies anything. Unchanged:
  the `tasks` tool, the data root (`.agents-control`, `control/agents`), result keys
  such as `{"agents": [...]}` and `run_summary`'s `agents_calls`, DSH's `agents` plugin
  id, service and row ids, the notice `source: "agents"`, and the `/agents-context`
  command. The human-facing labels follow the tool: display frames
  `subagents · <sender> → <recipient>`, notice titles `[subagents notice from ...]`,
  relayed-message prefixes `[subagents · <sender> → <recipient>]`, host log lines
  `subagents host ...` and `subagents-call ...`, review texts `subagents review of tool ...`,
  the Pi confirmation title `subagents: allow a tool beyond the host settings`, and the
  reviewer connectivity probe (`runtime: subagents`, `tool: subagents/connectivity-check`;
  a reviewer that recognized the old probe by its tool must match the new one). Log text
  is not public (this section's preamble), but a consumer that matched these strings
  must change. A GraphTraj that serves the renamed tool needs
  `graftling>=0.9.0,<0.10`.
- 0.8.0 is incompatible and raises the minor version, for three changes: 581
  removes a released install route (an entry point), 576 changes an observable
  default, and 585 removes the `agents` tool from a user's own `pi --no-session`
  Session. A GraphTraj that relies on 576 needs `graftling>=0.8.0,<0.9`.
- 581 (0.8.0, incompatible): one installation serves every host. 0.7.0's install of
  graftling-dsh from the repository's GitHub address (the repository-root
  `package.json` and `dsh/plugin_python.py`) and the repository-root Claude
  marketplace (`.claude-plugin/marketplace.json`) are removed: a released entry point
  is removed. The marketplace now ships inside the installed package.
- 585 (0.8.0, incompatible): a Pi subagent child (`PI_SUBAGENT_CHILD=1`,
  `PI_SUBAGENT_DEPTH` above 0, or a Session without a persistent Session file) starts
  no host. A fix toward section 2, but a user's own `pi --no-session` Session, which
  had the `agents` tool in 0.7.0, no longer has it: a default with observable
  behaviour changes.
- 578 (0.8.0, compatible): a Claude child whose
  system init reports a narrower permission mode than requested (`default` for `auto`,
  say) now completes instead of failing with `RUNTIME_REQUEST_FAILED`. A previously
  failing run succeeding is an observable change, but a fix that makes behaviour match
  section 4.1, so compatible. New: `status`'s `permission_mode`,
  the `permissions` key `narrower`, the diagnostics warning `permission_mode_narrower`,
  the process fact `permission_mode`, `ClaudeExecution.permission_report`. A wider, not
  comparable or unknown mode still fails, and the turn is now interrupted at that init
  (section 4.1).
- 577 (0.8.0, compatible): the optional variable `GRAFTLING_DATA_ROOT` chooses the
  data root of every host without a setting of its own; Codex's `--directory` becomes
  optional. A new optional variable and an optional argument; a host's own setting
  still wins.
- 574 (0.8.0, compatible): a Claude child requested by a catalog alias, or by the full
  id a catalog entry resolves to, is accepted where it failed; new result field
  `resolved_model`. Accepts more than before.
- 572 (0.8.0, compatible): the Pi extension without `--agents-config` uses
  `<Session cwd>/.agents-control`, and without `GRAFTLING_PYTHON` the first Python of
  its own installation, then `python3`/`python` on `PATH`, that imports graftling
  (graftling-dsh does the same since 581). Both started only with the setting before;
  a given flag or variable is unchanged. Starts where it was refused before.
- 570 (0.8.0, compatible): the DSH plugin's data root without `GRAFTLING_DSH_CONFIG`
  is `<Session cwd>/.agents-control`, where the row did nothing before; a set variable
  is unchanged. A main Session without a usable `cwd` still gets no host, now with a
  message naming the variable.
- 576 (0.8.0, incompatible): a Claude Code child
  created without `tools` gets `--tools` with its Claude Code's probed default set, so
  it has Bash again (0.7.0 passed no flag, and `--restricted` then removed Bash and
  WebFetch). The set is the unrestricted default, an observable default change from
  0.7.0: on 2.1.330 it adds Bash, WebFetch, CronCreate, Monitor and Workflow and drops
  Glob and Grep. New: `ClaudeExecution.default_tool_set()`, `tool_check`'s
  `default_tools_not_offered`. `tool_arguments()` keeps its 0.7.0 signature. The
  corrected statement that the child reads no user, project or local settings files
  describes unchanged behaviour.
- 551 (0.7.0): a Claude Code child created without `tools` no longer gets the fixed
  `--tools Bash,Read,Write,Edit,Glob,Grep`, but Claude Code's own default tools under
  the host's settings files. A default with observable behaviour changes, so the change
  is incompatible and raises the minor version: it is released as 0.7.0. Compatible in
  the same release: `tools` and
  `disallowed_tools` with their refusals (new arguments), `selection.tools`,
  `tool_check`, `apply_tools`, `extra_tool_table` and the extra tools, `mcp_server` on
  every Runtime's execution and Pi's `childServer`.
- 513 (0.6.0): graftling's own MCP server is registered as `graftling` on Claude Code,
  Pi and DSH, so the model sees `mcp__graftling__agents` where it saw
  `mcp__agents__agents`; the review exemption, display and hook matchers follow the
  registered name. A native name the model and hooks see changes, so the change is
  incompatible and raises the minor version. New: `ClaudeExecution.mcp_server`,
  `DshExecution.mcp_server`, the DSH row setting `mcpServer`, the Pi `server`
  options, `claude_host_plugin`'s `server` and `display_response`'s `server` (1.4).
  `registerAgents`' `displayServers` now adds to the registered server; its default
  is `[]`.
- 477 (0.5.2): `status`, `wait` and `retire` always return the stored
  `last_message`, which was `null` once the body had been delivered; a parent's
  running `wait` takes its child's end instead of the push, and
  `last_result.notification` gains `waiting` for that. A consumer that read the
  `null` as "already delivered" now reads `notification`, so this changes the
  meaning of a result field and is incompatible. By the user's decision of
  2026-11-17 it is released in 0.5.2, a patch release, not a minor version;
  GraphTraj relies on it and on 466, so its range becomes `graftling>=0.5.2,<0.6`.
- 466 (0.5.2): the feature `session_read`, its arguments `session`, `start`, `stop`, `content`
  and `search`, `AgentControl(session_reads=...)` with `session_read` and `may_read`,
  and `find_session`, `read_events`, `redact_session`, `JsonlSessionStore.events()` and
  `.revision`. All are new, and no existing request changes, so the change is
  compatible. GraphTraj uses the new names in the same change.
- 394 (0.5.0): the distribution, Python package, entry point group, npm packages,
  environment variables and native names are renamed Graftling (CHANGELOG 0.5.0). Old
  names are not read, so the change is incompatible and raises the minor version. New:
  the `graftling.environment` entry point and the attributes in 1.4, and `PiExecution`'s
  request field `project_root` (1.3). GraphTraj adopts it in the same change, so its range
  becomes `graftling>=0.5.0,<0.6`.
- 440 (0.4.0): a child Agent's `create` refuses a new Agent whose named key the child does
  not hold, with `authority-denied` (section 3.1). This is a new rejection of a request that
  used to succeed, so it is incompatible and raises the minor version; `pass_env` on the
  child's connection allows the key. GraphTraj adopts it in the same change, so its range
  becomes `graftling>=0.4.0,<0.5`.
- 439 (0.3.1): a Codex host the user starts directly again runs with the user's environment,
  without the child rule or the credential shell exclude; its children keep both. This is a
  fix that makes behaviour match section 3.1, so it is compatible. No version-range change.
- 433 (0.3.0): a child no longer inherits credential-class variables other than its own keys.
  This changes a default's observable behaviour, so it is incompatible and raises the minor
  version; `pass_env` restores any one of them. GraphTraj adopts it in the same change, so its
  range becomes `graftling>=0.3.0,<0.4`.
- 388: `send` with `reports_only: true` is rejected with `not-implemented` by
  agents' own backend, which used to ignore the field and start new work. This
  is a fix (compatible): the silent ignore contradicted the field's only
  documented meaning, "starts no new work". No version-range change.
- 388: envelope validation errors gained `action` and a coded `error` object
  (see 1.2). A fix that makes them match the documented error structure.
- 381 (0.1.2): a Codex model mismatch at `thread/start`/`thread/resume` or a
  `model/rerouted` notification now ends the child `failed` with
  `RUNTIME_REQUEST_FAILED` under every host, GraphTraj included (section 2).
  A fix: the run used to continue on another model, contradicting the rule
  that a chosen value is never silently replaced.
- 386 (0.2.1): `reviewers`, a connection's `review`, the Agent document's
  `review`, selection's `review`, the error `review-unavailable`. Compatible: new
  optional config fields and result fields, with a default that keeps current
  behaviour.
- 387 (0.2.3): a Pi or DSH connection naming a `review`, refused with
  `invalid-config` before, is accepted, and its calls are reviewed. Requests with
  `method: "agents/review"` from those Runtimes are new. Compatible: a configuration
  that could not start before starts now, and a connection without `review` is
  unchanged. The new refusals (a reviewed Pi with no agents connection, a hook that
  is not loaded) are new error situations of that same configuration.
- 381 (0.1.2): the notice event `request` and `AgentControl`'s optional
  `request_notices` argument (default off). Compatible: a new event for a new
  situation, behind a new optional argument with a default that keeps
  current behaviour.
- 382: the Pi host's configuration `{"root", "adapter_request"}` is refused
  and replaced by 1.6. It was never listed as public (1.1 named only the
  Claude and Codex hosts), so this is not an incompatible change. The Pi
  host section, the Pi package manifest, the Pi host's Runtime routing and
  its notices are compatible additions. They ship in 0.2.0, the version 384
  set; 382 adds no bump of its own.
- 403 (0.2.1): `last_result.notification` gains the value `held`, for a notice
  its parent cannot receive now, and `AgentControl` gains the optional
  `hold_notices` argument (default off, which writes nothing new) with
  `held_notices`, `settle_notice`, `settle_shown`, `notice_open` and
  `close_notices`. Compatible: a new value for a new situation, behind a new
  optional argument with a default that keeps current behaviour. All four hosts
  enable it, so `held` replaces `unavailable` for a notice they could not
  deliver; the Pi host also pushes each child request. The Pi and DSH hosts are
  themselves new in 0.2.0. The Claude Code and Codex hosts date from 0.1.0, so
  a consumer of theirs that reads `notification` sees the new value in 0.2.1,
  the version 386 already raised; 403 adds no bump of its own.
- 383: the DSH host section, the `graftling-dsh` bundle, the `dsh` entries of the
  Claude Code and Codex hosts' `runtimes` and their DSH refusals are compatible
  additions. The agents DSH gate became a floor (0.2.0-rc.2 or later in semver
  order), which accepts more than before. They ship in 0.2.0; 383 adds no bump
  of its own.
- 400 (0.2.2): the public names and extension methods added to 1.3, and the
  JavaScript exports listed there. Compatible: they only add names. Every
  name they replace was internal, so renaming those is not an incompatible
  change. `import graftling` also stopped loading the `graftling.codex`
  package, which nothing public depended on.
- 408 (0.2.1): the `pi` entry of the Claude Code and Codex hosts' `runtimes`, refused
  at start with `unsupported-runtime` before, is accepted. Its refusals are
  compatible additions: new error situations for a configuration that could
  not start before. A `pi` connection declared without an entry still fails
  with `unsupported-runtime`. 408 adds no bump of its own.
- 411 (0.2.2): a DSH child no longer inherits `DEEPSEEK_BASE_URL` or
  `DEEPSEEK_SEARCH_BASE_URL`, and a failed turn's message gains the native
  error (section 2). A fix (compatible): section 2 already said a key never
  reaches another endpoint, and no document offered the variables as a way to
  route a child. A setup that did rely on them now reaches DSH's official root,
  and must declare `base_url`. 411 adds no bump of its own.
- 413 (0.2.2): `discover_models` for DSH follows the connection's `base_url` and
  `api_key_env` and ignores the two variables, and for Pi no longer runs on the
  home. Pi's keyless `pi_destination` likewise, so a home whose configured package
  cannot be installed no longer has every selection refused. Fixes (compatible):
  a listing used an endpoint and key the connection did not name, and a query
  wrote into the home. 413 adds no bump of its own.
- 413 (0.2.2): a connection with a `base_url` at another origin whose key is
  `DEEPSEEK_API_KEY` sends search to that endpoint and loses DSH's Search and
  Fetch API provider (section 2). A
  fix (compatible): section 2 already said a key never reaches another endpoint.
  A setup that relied on official search through such a gateway must name the
  gateway's key in another variable. No bump of its own.
- 415 (0.2.4): `stop_owned` and `exit_if_owned_unconfirmed` are new public names, and
  the `--output` document gains `stop_unconfirmed`. `interrupt_owned` no longer
  raises when one Agent's interrupt fails, and returns while one is blocked. The
  Codex host now exits non-zero when a stop is unconfirmed, where it exited 0 and
  recorded nothing; the Claude Code hosts name every such Agent where they raised
  naming none. Fixes and additions (compatible). 415 merged while `dev` said
  0.2.3, so 0.2.3 does not identify these names; 0.2.4 does.
- 391 (0.2.4): the version rises for 415's names, and the README, `CHANGELOG.md`
  and host notes join the wheel. Compatible: nothing is removed or narrowed. No
  version has been published; these numbers mark `dev` history, and before 0.2.4
  several fixes merged without a bump, so commits with the same number can differ.
  `CHANGELOG.md` lists each version's content.
- 419 (0.2.5): `configuration --write` on a configured project keeps other keys of
  the `agents` MCP entry, such as `env`. A fix (compatible): the install note already
  said existing files keep their other entries, and the command dropped these. It
  also no longer resets `root` and `channel_file`. This replaces documented behaviour,
  and is still classified as a fix (compatible): the reset only ever forced the user
  to set `root` again by hand, and nothing depended on it. An existing JSON file that
  does not parse or hold an object now raises `ValueError` naming it, where a parse
  failure could leave some files already written and a non-object failed with an
  unrelated error. `write_adoption` and `kept_host_paths` are new public names.
- 430 (0.2.13): `create` refuses a DSH connection with no `api_key_env` beside a reviewer on
  `DEEPSEEK_API_KEY` when no key file of the child's own exists (section 2). Compatible: a new
  error for a configuration that could not start before, since DSH offers no model without
  a key and the child's start failed with `session/model-unavailable`. `create` likewise refuses
  a Pi connection with no `api_key_env` and no `base_url` when Pi offers the model only with the
  reviewer's variable (section 6). Compatible on the same reasoning: `create` used to return an
  Agent, but that child could only fail at its first prompt with `No API key found`.

While the major version is `0`, an incompatible change raises the minor
version (`0.1.x` → `0.2.0`), and compatible additions and fixes raise the
patch version. From `1.0.0` the usual rule applies: major for incompatible,
minor for additions, patch for fixes. A release that changes this document
updates it in the same change.

GraphTraj declares the range it supports (today `graftling>=0.3.0,<0.4`: it imports the names in 1.3, its
DSH member launch relies on `additional_writable_roots` reaching the sandbox policy, which needs 0.2.15, and its
member launches rely on `pass_env` and the child environment rule of section 3.1, which need 0.3.0).
It raises the lower bound when it starts relying on a newer version, and widens the range in the same change that
adopts an incompatible release.

## Appendix: Known GraphTraj-specific surfaces

Places in the package that existed only for GraphTraj and became generic or
were renamed, and the GraphTraj names that remain on purpose. Numbers refer to the subtraction list in
`docs/specs/agents-standalone-release.md`. Paths are relative to
`src/graftling/`.

| # | Surface | Where | Owner |
| --- | --- | --- | --- |
| 1 | Codex managed Session MCP server named `graphtraj`; legacy `graphtraj`/`graphtraj_*` tool names refused | Done in 394: the server is `graftling` (`CodexManagedExecution.mcp_server`, 1.4; GraphTraj's Runner members keep `graphtraj` through it); every dynamic tool call is refused, since none is registered; `pi/extension.mjs` displays the server `registerAgents` registers, `graftling` since 513 (0.6.0), and the `displayServers` a consumer adds | 394 (done) |
| 2 | Codex `clientInfo.name` and `toolOutput.name` `graphtraj`; logger `graphtraj.codex.local` | Done in 394: `graftling` and `graftling.codex.local` (`codex/app_server.py`) | 394 (done) |
| 3 | Completion checker profile `graphtraj_checker` and its permission override | Done in 388: `CodexAppServer.fork_session` takes `network_profile` and `unix_socket` from the caller; agents keeps no profile name. GraphTraj owns `CHECKER_PERMISSION_PROFILE` (`graphtraj/runtimes/codex/app_server.py`) and passed it from `finalize.py` until 485; since 485 the checker fork selects Main's own profile with no override, because Codex 0.169.0 fails every model request of a fork given a custom permission profile through `config` ('failed to load workspace requirements'). The `fork_session` parameters remain | 388 (done); 485 |
| 3 | Pi completion checker entry `graphtraj:completion-checker` | Done in 388: `pi/session.py` `session_source`/`verify_main` take caller-supplied `child_entry_types`; GraphTraj's `runtimes/pi/session_entry.py` passes its own entry type (name unchanged) | 388 (done), 394 (name) |
| 4 | `GRAPHTRAJ_*` variables: `GRAPHTRAJ_CLI_CONNECTION`, `GRAPHTRAJ_NATIVE_RUNTIME`, `GRAPHTRAJ_NATIVE_SESSION`, `GRAPHTRAJ_NATIVE_SESSION_FILE`, `GRAPHTRAJ_CLAUDE_HOST_PYTHON`, `GRAPHTRAJ_CLAUDE_HOST_CONFIG`, `GRAPHTRAJ_DSH_PACKAGE`, and the `AGENT_SWARM_*` variables | Done in 394: graftling's own variables are `GRAFTLING_*`. `GRAPHTRAJ_CLI_CONNECTION` and the `GRAPHTRAJ_` prefix are no longer named in `claude/execution.py`, `codex/managed_session.py`, `dsh/execution.py`, `dsh/plugin.mjs`, `pi/execution.py` or `review.py`; GraphTraj declares them through the `graftling.environment` entry point and the attributes in 1.4 | 394 (done) |
| 4 | Host exclusion check refusing both the independent and the GraphTraj connection | Done in 388: removed from `connection.py` (`call_owner`), `claude/host.py` (`serve`), `pi/extension.mjs` (both branches) and `pi/host.py`; agents keeps only its own `GRAFTLING_CONNECTION` checks. GraphTraj refuses the combination in `interfaces/hosted_cli.py` (`forward_request`), `runtimes/claude/host.py` (`serve`) and `runtimes/pi/extension.mjs` (before starting agents) | 388 (done) |
| 5 | Archive header extension `graphtraj` with `projectId`, `agentId`, `taskIds` | Done in 384: agents writes no product fields; GraphTraj passes `extra_fields.graphtraj`. The `graphtraj` name remains only where version 4 archives are read: `sessions/protocol.py` (`LEGACY_*`) and the `graphtraj` path part `sessions/archive.py` strips from a missing-fact path | 384 |
| 5+ | Core archive facts kept under the `graphtraj` name (event provenance, missing facts, header continuation, `graphtraj/*` types) | Done in 384: product-neutral core fields and types (section 1.5) | 384 |
| 6 | Pi custom message type `graphtraj:agent-communication`, used for display entries and, since 382, for the Pi host's injected notices | Done in 394: `graftling:agent-communication` (`pi/extension.mjs`) | 394 (done) |
| 7 | Pi execution's GraphTraj Task fields and fixed `.graphtraj` deny-read and deny-write paths | Done in 382: `pi/host.py` takes a Task-free configuration and builds the Pi request from the native parent (1.6); `pi/execution.py` takes the generic request fields (section 2); GraphTraj supplies its former paths and domains in `graphtraj/runtimes/pi/pi_adapter.py:member_policy`. Done in 424: the Pi attachment check no longer names `.graphtraj` (`sessions/pi.py`, 1.5); GraphTraj declares `<harness_root>/.graphtraj` through `private_paths` and `archive_private_paths` (`graphtraj/interfaces/agents.py:attachment_private_paths`); since 425, for a member whose working directory is inside a Worktree in its Worktree Directory, that Worktree's own `.graphtraj` and `.codex` instead. Done in 394: the project root is the generic request field `project_root` (1.3), which GraphTraj sets from `harness_root` | 382 (done), 424 (done), 425 (done), 394 (done) |
| 8 | No independent DSH host | Done in 383: `dsh/host.py`, the `graftling-dsh` bundle (`dsh/package.json`, `dsh/dsh.patch.yml`) and the host row of `dsh/plugin.mjs`; see 1.7 | 383 (done) |
| 9 | Notice title `GraphTraj notice from …` and default sender `graphtraj` | Done in 394: `Graftling notice from …` and `graftling` (`claude/host_context.mjs`) | 394 (done) |
| 10 | `send`'s `reports_only` and its "Task member" description | Done in 388: generic meaning in `tool.py` and 1.2; `AgentControl` rejects `true` with `not-implemented` (fix, see 7). GraphTraj's Task member handling is unchanged | 388 (done) |
| 12 | Archiving refused without GraphTraj's collector | Done in 384: the refusal is removed; each Runtime execution builds its own collector from the bound archive (`claude/execution.py`, `claude/collection.py`, `codex/managed_session.py`, `pi/execution.py`, `dsh/driver.py`) | 384 |
| — | Claude host plugin also handles GraphTraj's `tasks` tool (`mcp__agents__tasks`; since 0.6.0 the `server` GraphTraj passes) | Done in 400: `claude_host_plugin` and `NativeCalls`' `tools` (1.4); GraphTraj declares `tasks` in `runtimes/claude/host.py` | 400 (done) |
| — | Claude control-protocol hook IDs `graphtraj_start`, `graphtraj_collect_child`, `graphtraj_agents_display`, and the event key `graphtraj_direction` | Done in 394: `graftling_start`, `graftling_collect_child`, `graftling_agents_display` and `graftling_direction` (`claude/execution.py`, `sessions/claude.py`) | 394 (done) |
| — | GraphTraj imports internal modules and private names | Done in 400: GraphTraj imports only the names in 1.3, and `tests/test_graphtraj_public_agents_api.py` fails on anything else | 400 (done) |
| 11 | Plugin points and documentation examples that mention GraphTraj | Docstrings and comments naming GraphTraj as an example consumer: `__init__.py`, `config.py`, `control.py`, `codex/trace.py`, `codex/host.py`, `dsh/__init__.py`, `dsh/binding.py`, `dsh/settings.py`, `pi/execution.py`, `pi/launch.py`, `tool.py`; and this document, the README and the changelog | kept by decision |
| — | Provenance of the copied review policy: `review_policy/COPIED_FROM.md` and `review_policy/SOURCE.md` name GraphTraj's `runtimes/codex/policy/` as the source of an unchanged copy | `review_policy/` | kept: it records where a file came from, so it is neither item 11 nor a surface to rename |
