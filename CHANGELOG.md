# Changelog

`graftling` follows semantic versioning on its [public interface](PUBLIC_API.md);
section 7 there holds the rules. Each version is marked compatible or incompatible
with the version before it.

Releases are git tags on GitHub, from `v0.5.2` on; install one as the
[README](README.md) shows. There is no PyPI release. Before 0.5.2 the version
numbers only mark points in the repository's `dev` history. Before 0.2.4 several fixes
merged without raising the number, so two commits with the same number can differ. A
wheel names only a version, so build it from a commit you know. 0.2.4 is the first
version that identifies everything listed under it.

The numbers in parentheses are the project's Task numbers.

## 0.14.7 (compatible)

### Added

- Public Antigravity `ConversationService` helpers (`graftling.antigravity.archive_conversation`
  and `graftling.antigravity.delete_conversation`, listed in `PUBLIC_API.md` 1.3 and
  `graftling.antigravity.__all__`).
- Public `conversation_endpoint: tuple[str, str] | None = None` keyword argument on
  `graftling.cleanup_native_session` (`PUBLIC_API.md` 1.3), retaining
  `_conversation_endpoint` as a backward-compatible alias (`conversation_endpoint` takes
  precedence when provided).

### Fixed

- Antigravity (`agy acp`) cross-OS default-store login compatibility (Linux/WSL2/macOS/Windows)
  and dual-boundary child archiving:
  - `_launch_app_data` no longer injects `--app-data-dir graftling-children` for new child
    Sessions or resumed Sessions present in `antigravity-cli` (or absent from both stores),
    preserving `agy`'s file-backed native login in `~/.gemini/antigravity-cli` on headless
    Linux and WSL2 without reading or copying credentials. Any explicit caller
    `--app-data-dir` / `--app_data_dir` stays unchanged, and resuming an existing standby
    Session (`session/load`) that is absent from `antigravity-cli` and present in
    `graftling-children` (from 0.14.5/0.14.6) still injects `--app-data-dir
    graftling-children`.
  - `list_models` runs `agy acp --stdio` against the default `antigravity-cli` store
    without injecting `--app-data-dir graftling-models-*` (unless caller arguments specify
    `--app-data-dir`), captures `sessionId`, closes `agy acp`, and removes the empty probe
    session best-effort in `finally:` via `cleanup_native_session`.
  - `AntigravityExecution.run` now invokes best-effort `_hide_child_session()` both right
    after `session/new` / `session/load` binding and again in `finally:` after closing the
    process so completing a `session/prompt` turn does not leave a child conversation
    unarchived in App Inbox.
  - `AgentControl._cleanup_retired_sessions` passes the registered `antigravity` driver's
    live `conversation_service` endpoint to `cleanup_native_session` via the public
    `conversation_endpoint` keyword argument.
  - Verified by unit and stand-in tests, including Linux/WSL2 default-store-only login
    simulation.

## 0.14.6 (compatible)

### Fixed

- Antigravity (`agy acp`) pre-0.14.5 standby Session `session/load` upgrade compatibility:
  - When caller arguments do not explicitly pass `--app-data-dir` / `--app_data_dir`,
    new child Sessions (`expected_session is None`) continue injecting
    `--app-data-dir graftling-children`, while resuming an existing child Session
    (`session/load`) checks native per-session storage (`conversations/<id>.pb` or
    `brain/<id>`, respecting `--gemini-dir` / `--gemini_dir` and guarding against unsafe
    session IDs) under `graftling-children` versus `antigravity-cli`.
  - If the Session exists in `graftling-children` (or in neither location), resumption
    keeps using `--app-data-dir graftling-children`. If it is absent from
    `graftling-children` and present in `antigravity-cli` (a standby child Session
    created prior to 0.14.5), graftling falls back to `antigravity-cli` (omitting
    `--app-data-dir graftling-children`) and invokes best-effort
    `ConversationService/UpdateConversation` archiving after `session/load` when an
    endpoint is present, while retirement cleanup via `cleanup_native_session` continues
    cleaning `antigravity-cli` and keeping Session v5 archives intact. Verified with unit
    and stand-in tests.

## 0.14.5 (compatible)

### Added

- Public native session cleanup API (`graftling.cleanup_native_session`, `PUBLIC_API.md`
  1.3): best-effort, idempotent removal of native Runtime child Session storage strictly
  attributed to an explicit `(runtime, session_id)` across `antigravity`, `codex`,
  `claude`, `dsh` and `pi`, returning `{"runtime", "session_id", "status", "method",
  "removed", "error"}`. Never reads, copies or deletes credentials and never deletes or
  corrupts graftling's normalized Session v5 archives.
- `AgentControl.retire` now invokes best-effort, idempotent native Runtime session
  cleanup outside the Agent lock for each recorded native Session of the retired Agent
  while preserving the Agent's control record and normalized Session v5 archive
  (`session_read` remains readable after retirement).
- Codex `CodexAppServer` (`thread/archive`, `thread/unarchive`, `thread/delete`) and
  managed child `threadSource: "subAgent"` attribution on `thread/start`: managed Codex
  children classify their threads as `subAgent` without changing `CodexHost` top-level
  sessions, `resume_session` automatically unarchives an archived thread before retrying
  `thread/resume`, and retirement / `cleanup_native_session("codex", ...)` deletes (with
  `thread/archive` and rollout-file fallbacks) native thread state in `CODEX_HOME`.
  `threadSource: "subAgent"`, `thread/archive`, `thread/unarchive`, `thread/resume`
  after unarchive and `thread/delete` were verified against a real `codex app-server`
  (0.171.0) in an isolated temporary `CODEX_HOME`, alongside unit/stand-in tests.

### Fixed

- Antigravity (`agy acp`) universal child isolation, probe ephemerality and retirement
  cleanup:
  - Managed `agy acp` children now pass `--app-data-dir graftling-children` by default
    (respecting any explicit caller `--app-data-dir` / `--app_data_dir` override),
    isolating child conversations under `~/.gemini/graftling-children` outside
    `~/.gemini/antigravity-cli` so they stay invisible in Antigravity App / Remote
    Control / default `ListConversations` views from creation across all hosts while
    preserving `agy`'s existing login and multi-turn `session/load` with zero credential
    reads or copies. Verified against a real `agy` CLI (`--app-data-dir` relative name
    preserves login, keeps `brain/<id>` out of `antigravity-cli` and default
    `ListConversations`, and resumes via `session/load` in a fresh process). When an
    explicit override runs in default `antigravity-cli`, newly created child
    conversations are archived best-effort (`annotations.archived = true`) via local
    `ConversationService/UpdateConversation` (also verified against a real `agy` host).
  - `graftling.antigravity.acp.list_models` now passes a per-call unique relative
    `--app-data-dir graftling-models-<hex>` (unless caller arguments supply one) and
    removes that entire temporary directory in `finally:` after closing `agy acp`, so
    model discovery never touches `antigravity-cli` and leaves zero residue even if
    `session/new` fails before returning a session ID.
  - `cleanup_native_session("antigravity", ...)` (and `AgentControl.retire`) cleans both
    `~/.gemini/graftling-children` and, for default-store sessions, invokes local
    `DeleteConversation` when available plus `agy conversations clean --yes <sessionId>`
    followed by filesystem removal of remaining per-session targets (`brain/<id>`,
    `conversations/<id>.pb`, `annotations/<id>.pbtxt`, `implicit/<id>.pb`) because real
    `agy conversations clean --yes` leaves `brain/<id>` on disk, while keeping
    `AcpArchive` Session v5 archives intact.
- Claude Code model discovery (`discover_models`) now passes `--no-session-persistence`,
  matching the tool probe, and retirement / `cleanup_native_session("claude", ...)`
  precisely removes only the child's `<session_id>.jsonl` (and `<session_id>/` subdir)
  under Claude's projects directory without touching unrelated sessions or credentials.
- DSH and Pi retirement cleanup (`cleanup_native_session` / `AgentControl.retire`) now
  safely remove child native session files under `DSH_HOME` / `dsh-native` and any
  external Pi residue under `PI_CODING_AGENT_DIR/sessions` (plus isolated Pi native
  traces whose JSON header matches `session_id`) while preserving Pi's isolated
  `--session` launch and every Runtime's Session v5 archive.

## 0.14.4 (compatible)

### Fixed

- Pi child login with `base_url`: without `api_key_env`, a launch with `base_url` now also
  projects only the selected provider's stored entry (`api_key` or `oauth`) from the
  native Home's `auth.json` into a per-run `0600` `<native>/agent/auth.json` (removed
  with `auth.json.lock` when the run ends) and omits `apiKey` from the generated
  `models.json`, so Pi uses the projected login without injecting a placeholder API key
  onto OAuth-only extension providers. An explicit `api_key_env` still takes precedence
  (writing a `$VAR` key reference and `'apiKey': '$VAR'`); without `api_key_env` or a
  stored login for the provider, no `auth.json` is written and `models.json` keeps
  `'apiKey': 'local'`. The native Home stays in `denyRead` and `denyWrite`, and `srt`
  network allowlisting for `base_url` stays restricted to `base_url`'s hostname and
  explicit `allowed_domains`.
- `pi_destination`: when a `--no-extensions` listing omits `provider/model` or exits
  non-zero on an unrecognized `--provider` while an unfiltered `--no-extensions` listing
  succeeds, `ROLE_CONFIG_UNSUPPORTED` names `provider/model`, points at the host's stored
  Pi login or `api_key_env`, and states that a provider supplied by a Pi extension needs
  `base_url` and `api` on the connection. A broken listing or a destination that is not a
  credential-free http(s) host keeps the unsupported-destination message.

### Added

- Antigravity `PreToolUse` hook (`python -m graftling.antigravity.hook`): when an
  authenticated host's `prepare` reply includes a controlled `decision` in
  `("allow", "deny", "ask", "force_ask")` (never `"auto_approve"`), the hook forwards
  `{"decision": <decision>}` and includes `"reason": <reason>` when `reason` is a
  non-empty string (`null` or `""` omits `reason`). A reply omitting `decision` (such as
  `AntigravityCalls`'s default `{"prepared": true}`) keeps returning
  `{"decision": "allow"}`. Non-object replies, unsupported `decision` values (including
  `"auto_approve"`, `null`, `""`, or non-strings), and `reason` values that are neither
  `null` nor a string fail closed with `{"decision": "deny", "reason": ...}` and a
  single non-sensitive diagnostic line on stderr (`PUBLIC_API.md` 1.8). Verified with
  unit and local-channel tests; `ask` and `force_ask` have not been observed in a real
  `agy` session yet.
- `AntigravityExecution.own_mcp_tools()` and `mode: "auto"` local approval of the child's
  own managed host MCP channel (`PUBLIC_API.md` 1.3, 1.9): `own_mcp_tools()` defaults to
  `frozenset({'subagents', *self.extra_tools})` and may be overridden by subclasses that
  replace `mcp_servers`. When no `review` is configured and `mode == 'auto'`,
  `AntigravityExecution._permission` locally answers `session/request_permission` for
  non-`BypassSandbox` calls targeting `self.mcp_server` and `self.own_mcp_tools()`
  (`mcp_<server>_<tool>` or non-conflicting `call_mcp_tool` `rawInput`/`args`), selecting
  `allow_always` when offered else `allow_once`, without holding the request in `pending`
  or firing `parent_notice`. Requests with a configured `review`, `mode != 'auto'`,
  another MCP server, an undeclared tool, conflicting/malformed `call_mcp_tool` payloads,
  no offered allow option, or `BypassSandbox: true` keep the existing review/parent
  approval path. Verified with unit and `tests/agy_acp_standin.py` tests; not yet
  observed in a real `agy acp` session.

## 0.14.3 (compatible)

### Fixed

- Pi child login: `<native>/agent/auth.json` is no longer a link to the native Home's
  `auth.json`, and that file is no longer in the child's `allowRead`. Pi 1.9.0 locks the
  target of a link beside it, inside the denied Home, so the first prompt failed with
  `EPERM`. Without `api_key_env` and `base_url`, each run now writes a new `0600` regular
  file holding only the selected provider's stored entry (none when the Home stores no
  entry for it) and removes it and Pi's `auth.json.lock` when the run ends, however it
  ends; a send or resume writes it again. A link or file left in a retained execution is
  removed first, never written through. A login Pi refreshes inside the sandbox is not
  written back to the Home.
- Pi model listings (`discover_models`, `pi_destination`) give Pi a private `0600` copy
  of the native login instead of a link, so a read-only Home no longer blocks Pi's lock.
- Pi child sandbox: a Pi package and Node runtime installed under the Home (nvm, fnm,
  volta, asdf, a user npm prefix) are added to `allowRead` and `denyWrite`: the
  executable entry and its target, the npm package holding it, `node` from the child's
  `PATH` or the entry's shebang, and the `lib`, `share` and `include` beside that
  `node`'s `bin` unless its prefix is the Home or one of the directories below. The
  Home itself and `~/.local`, `~/.local/share`, `~/.local/lib`, `~/.local/bin`,
  `~/.config` and `~/.cache` as a whole are never added.
- `pi_destination`: a listing without the selected model now fails with
  `ROLE_CONFIG_UNSUPPORTED` naming `provider/model` and pointing at the host's stored Pi
  login or provider API key variable; the unsupported-destination message remains for a
  failed listing or a destination that is not a plain http(s) host.

## 0.14.2 (compatible)

### Fixed

- Claude Code child sandbox: `sandbox.filesystem.allowRead` now lists the interpreter's
  `sys.base_prefix` (and a legacy `sys.real_prefix`) after `sys.prefix`, resolved and
  without repeats. A host run from a venv or a `uv tool` environment keeps its standard
  library outside `sys.prefix`, so a Python started inside the child's sandbox could not
  read modules such as `encodings`. `denyRead` is unchanged.

## 0.14.1 (compatible)

### Fixed

- Claude Code host plugin: the module starts no process at Claude Code's permission check
  (`tool.check`), so Claude Code's plugin process policy no longer refuses the `subagents`
  tool there. It associates an allowed call with the Session at `tool.run`, just before the
  MCP request, and keeps refusing a native subagent at both points. A call that is denied
  or still waiting for confirmation leaves no association behind.
- The association names every argument of the call except the hook's own fields, so a
  request with `arguments_file` (or any other schema field) matches across the
  association, the MCP request and its end instead of failing with "No matching current
  native call association".

### Added

- `graftling.claude.host configuration`: `--claude` is optional and repeatable. Without it,
  every Claude Code found on the machine is recorded: `claude` on `PATH`,
  `~/.local/bin/claude` and each slot of the macOS Claude Desktop App's own Claude Code.
  `claude` in `claude-host.json` may be one path, as before, or a list; the marketplace
  plugin's host records every one found when the configuration has none.
- A Desktop App update that moves its Claude Code to another slot of the same
  `claude-code-fixed` directory is accepted without reconfiguring; the verified executable
  is pinned for the session.
- `graftling.claude.claude_executables`, `configured_claude` and `claude_parent`, for hosts
  that verify their Claude Code parent the same way (`PUBLIC_API.md` 1.1, 1.3).

### Changed

- A host started by a process that is not an allowed Claude Code is refused with a message
  that starts with that process's executable, the allowed executables and the command or
  configuration key that changes them. Its facts list `allowed_executables` in place of
  `expected_executable`.

## 0.14.0 (incompatible)

### Added

- Google Antigravity is a child Runtime (678): `create` with `"runtime": "antigravity"`
  runs the official, unmodified `agy acp --stdio` (Agent Client Protocol over stdio) with
  agy's own login, which graftling never reads or forwards. `models` asks the host's
  `agy acp` itself; a named model runs exactly or fails; agy's permission requests wait for the parent's `reply`
  (one request at a time) or a connection's reviewer; `send` queues the next turn,
  `resume` and later executions use `session/load`, `interrupt` uses `session/cancel`;
  each member's own `graftling` MCP server carries its channel under the same kernel-PID
  check as the other Runtimes; the Session v5 archive keeps the conversation, thinking,
  tool calls, the model and split token usage (`AcpArchive`). Enabled with
  `runtimes.antigravity` (Claude Code, Codex and Antigravity hosts) or the `antigravity`
  key (Pi and DSH hosts); `AntigravityDriver` and `antigravity_child_driver` are public
  (`PUBLIC_API.md` 1.9). `reasoning_effort` sets agy's `thought_level`. Shown by stand-in
  tests shaped after the probed real `agy acp` 1.5.20; no managed child has run on a real
  `agy acp` yet.
- A consumer can extend `antigravity` members as it does the other Runtimes (682):
  `AntigravityExecution` is public, with `mcp_server`, `extra_tools` and the replaceable
  `bind_connection()`, `connection_environment(address)`, `mcp_servers(address)`,
  `archive_collector()` and `record_process(pid, outcome=None)`;
  `AntigravityDriver(request, *, execution=, extra_tools=)` and
  `antigravity_child_driver(..., execution=, extra_tools=)` run a consumer's execution
  and serve its own tools beside `subagents`; `AntigravityDriver.prepare(..., settings=)`
  sets one launch's `mode`, `sandbox` and `add_dirs` (`PUBLIC_API.md` 1.3, 1.9).

### Fixed

- A managed `antigravity` child's own `agy acp` loads the project's workspace plugin, whose hook denied every
  `PreToolUse` there, so the child could not call its own MCP tools (680, found on real agy). In a
  managed child that hook now steps aside with `{"decision": "allow"}`, as for a tool it does not target
  (agy's approval rules stay in force); a hook run from a model's tool call is still denied.

### Changed

- `antigravity` is no longer refused as a child Runtime: `create`, `models`, `config.yml`
  connections and presets, host `runtimes` and the Pi and DSH configuration key now accept
  it (previously `unsupported-runtime` or `invalid-config`, 657). `ANTIGRAVITY_*` variables
  are still removed from every child's environment.

## 0.13.1 (compatible)

### Fixed

- The bundled plugin manifests (`dsh/package.json`, `pi/package.json`,
  `claude-plugin/.claude-plugin/plugin.json`), left at `0.12.0` in `v0.13.0`, now carry the
  package version again, and `PUBLIC_API.md` records the `0.13.0` and `0.13.1` classifications
  and the real `agy` CLI acceptance of the notice push and FIFO handshake (676).

## 0.13.0 (incompatible)

### Added

- The Antigravity host pushes notices into its idle served conversation (670). While the
  conversation it serves has ended its turn (`Stop`) and has no call prepared or running,
  the host runs `agentapi send-message <served conversationId> <content>` once with every
  pending notice's `text`, so notices that arrive during a turn go together after its
  `Stop`. Exit code 0 settles them `delivered`; a missing `agentapi`, a timeout or another
  exit code puts them back for `wait`, `status`, `main_notices` or the next push, with one
  line in `host.log` that holds no variable value. No other conversation is sent anything,
  and no command that creates a conversation is run. `serve` keeps the `ANTIGRAVITY_*`
  variables and `PATH` it started with for this command only; children still receive no
  `ANTIGRAVITY_*` variable. New in `graftling.antigravity`: `AgentapiEnvironment` and
  `NoticePush`, for a host built on `AntigravityCalls` (GraphTraj's) to push from its own
  queue; `AntigravityCalls` gained `turn_open`, `turn_changes`, `idle()` and `push`.
  Shown with stand-in processes only (PUBLIC_API 1.8).
- The Antigravity host gets `agentapi` after it starts (674). Real `agy` starts the
  plugin's server with no `ANTIGRAVITY_*` variable and no `agentapi` (672), so the push
  now starts without one and waits; notices are not claimed meanwhile. `configuration
  --write` also writes a managed Sidecar into Antigravity's user configuration
  (`--gemini-config-dir`, default `~/.gemini/config`: `sidecars/<id>/sidecar.json` and
  `sidecars.<id>.enabled` in `config.json`, other entries kept; `--no-sidecar` skips it),
  and the new `uninstall --project <dir>` removes exactly that again. The Sidecar
  (`sidecar --project <dir>`) and the new `register-agentapi --project <dir>` hand their
  own `agentapi` variables to the live host through a 0600 FIFO handshake beside its
  channel file (no socket, no regular file holds a value; the caller checks each opened
  entry). The host takes the caller from the kernel as the owner of a record lock on a
  byte derived from the request's content, accepts only a caller descended from the
  Antigravity process and not from the host (and, for a caller naming its conversation,
  the served one), refuses an `agentapi` a sandboxed process could have planted or
  changed (in the project, the data root or a temporary directory, writable by others,
  not a regular file; checked again at every push), and pushes what is pending at once.
  Every failure of `register-agentapi` is one line and a non-zero exit, never a
  traceback; the Sidecar logs it and tries again. While the host has
  none, the plugin's `SessionStart` and new `PreInvocation` hooks ask the served
  conversation once, with `injectSteps`, to run `register-agentapi`. New in
  `graftling.antigravity`: `AgentapiHandshake`, `register_agentapi`, `run_sidecar`,
  `handshake_paths`, `lock_byte`, `sidecar_id`, `sidecar_material`, `remove_sidecar`,
  `default_gemini_config_dir`, `executable_problem` and `temporary_directories`;
  `AgentapiEnvironment` takes `untrusted` and gained `unsafe()`; `write_adoption`
  replaces each file in one step; `NoticePush` gained `register()` and `ready()` and takes
  `agentapi=None`, `AgentapiEnvironment` gained `missing()`, `AntigravityCalls` the
  `guide` operation, `register_command` and `guided`, and `record_lock_owner` an optional
  byte range. The plugin also carries `register_agentapi.py`, a standard-library-only copy
  of the handshake's caller side (`graftling.antigravity.register_script`, which
  `register_agentapi` runs too), and the guidance names it under `/usr/bin/python3`,
  which the standard sandbox runs where it refuses a virtual environment's Python;
  `uninstall` removes it. `sidecar.json` holds only `command`, `args`, `restart_policy`
  and `description`, and the guidance is `{"injectSteps": [{"systemMessage":
  {"systemMessage": <text>}}]}`, both as Antigravity documents them. The Sidecar and
  the guidance have not run end to end in a real `agy` session (PUBLIC_API 1.8).

### Fixed

- The notice push works when `ANTIGRAVITY_AGENTAPI_EXE` names the `agy` CLI itself, as
  real `agy` sets it (677). `AgentapiEnvironment.send_message` ran `agy send-message ...`,
  which `agy` refused with exit code 2; for an executable named `agy` it now runs `agy
  agentapi send-message ...`. Any other executable still gets `send-message ...`, and
  every safety check is unchanged. The one-time handshake guidance now puts the
  registration command on its own lines; a model had copied the `--` that followed it
  into the command, which the registration script refused.

## 0.12.0 (incompatible)

Google Antigravity as an independent host (657), with the fixes from its real
acceptance in the `agy` CLI (659). The release is incompatible by section 7 of the
public interface, by the user's decision of 2026-11-29 (Worldline user-decision
20261129T180754.573774+0900): no child Runtime, child MCP server or Codex tool shell
receives an `ANTIGRAVITY_*` variable any more, whatever `pass_env` or `api_key_env`
names (under Changed), as 0.3.0 (433) stopped children inheriting credential-class
variables. The new host and the hook operations' `prompted` are compatible additions.
GraphTraj's range `graftling>=0.10.0,<0.12` excludes 0.12.0, so GraphTraj moves to
`graftling>=0.12.0,<0.13`.

### Added

- Google Antigravity as an independent host (657): `python -m graftling.antigravity.host
  configuration --project <dir> [--write]` generates the workspace plugin
  `<project>/.agents/plugins/graftling/` (`plugin.json`, `mcp_config.json`, `hooks.json`)
  and `antigravity-host.json`; `serve --config <file>` is the plugin's MCP server and
  `python -m graftling.antigravity.hook` its hook command. Each call is associated with the
  conversation whose `PreToolUse` hook prepared it, from a hook run by the same live
  Antigravity process that started the server; a call without one, a hook outside that
  process or from a model's tool call, an Antigravity subagent and a managed child starting
  the host are refused. Notices use `wait`, `status` and `main_notices`, with no sidecar.
  New package `graftling.antigravity` (`AntigravityCalls`, `verify_hook_caller`,
  `antigravity_plugin`, `tool_target`). Shown with stand-in processes and in real
  interactive `agy` CLI sessions on macOS (659); the 2.0 desktop app and the IDE have not
  been tried (`docs/install/antigravity.md`; PUBLIC_API 1.8).

### Fixed

- The Antigravity host serves a real `agy` CLI call (659). agy adds a `toolSummary` string
  to every tool call's hook `args`, and the MCP request does not carry it. The exact match
  therefore refused every call with `authority-denied` ("No matching current native call
  association"). `toolSummary` is now Antigravity's own field: `tool_target` drops it, and
  `AntigravityCalls.call` drops it from an MCP request. It is never matched and never
  dispatched; every other argument still matches exactly. `docs/install/antigravity.md`
  lists what the real agy CLI session confirmed and what it contradicted.
- An Antigravity native subagent can no longer use the host (659). In the real agy session,
  `invoke_subagent` ran as its own conversation inside the same agy process. Its hook input
  had no `rootConversationId`/`parentConversationId` and an empty `lastUserInput`, so with
  the fix above it would have been served as a separate root caller. The host now serves
  only the first conversation whose `SessionStart` or `PreToolUse` reached it with the user's
  prompt. It denies every other conversation at `PreToolUse`, and any unprompted call while
  none is bound. A `PreToolUse` binds as well because agy can run `SessionStart` before the
  host listens: in the second real run that start never reached GraphTraj's host, and an
  earlier draft of this fix then refused every call. A second conversation of your own in
  the same agy process is denied as well; start agy again. The `start` and `prepare` hook
  operations carry `prompted` (PUBLIC_API 1.8).

### Changed

- `antigravity` is never a child Runtime (657): `create`, `models`, `AgentControl`'s
  drivers, `config.yml` connections and presets, the Claude Code and Codex hosts'
  `runtimes` and the Pi and DSH host configurations refuse it (`unsupported-runtime`, or
  `invalid-config` from configuration) before anything is created or started, saying
  Antigravity is supported only as an interactive host. Before, `create` and `models`
  failed with `unsupported-runtime` and configuration with `invalid-config` as for any
  unknown Runtime, with another message.
- No child Runtime, child MCP server or Codex tool shell receives an `ANTIGRAVITY_*`
  variable: `child_environment` removes them and `CODEX_SHELL_EXCLUDE` ends with
  `ANTIGRAVITY_*` (657; PUBLIC_API 3.1).

## 0.11.0 (compatible; minor release by the user's decision of 2026-11-28)

Native Windows support, in two rounds (632-651). Claude Code, Codex, Pi and DSH work
as hosts on Windows; Codex and DSH also as children, while Claude and Pi children are
refused there. POSIX behaviour is unchanged apart from two Claude Code host refusal
messages, which now name their cause on every platform (652, under Changed). The README's *Windows* section lists the
prerequisites and *Known limits* the remaining limits.

The release is compatible by section 7 of the public interface: error codes stay as
they were and only message text changes, which section 1.2 says may change; what is
refused on Windows never worked there; and what used to fail on Windows (the Codex
parent host, listing and stopping marked processes) now works. Section 7 would make it
a patch release; by the user's decision it raises the minor version. GraphTraj's range
`graftling>=0.10.0,<0.11` excludes 0.11.0, so GraphTraj widens it to
`graftling>=0.10.0,<0.12`.

### Added

- A Windows test workflow (`.github/workflows/windows.yml`, `windows-latest` x64, no
  secrets) runs the suite file by file and records hangs (632).
- Process facts on Windows: whether a process is alive, its creation time and its
  parent. A parent counts only when it was created before its child, which makes the
  Windows parent chain weaker than POSIX against a hostile process of the same user
  (633).
- Locks and durable writes on Windows: file locks through `LockFileEx`, durable
  replacement of published files, and readers that retry a transient open refusal
  (634).
- Owned process trees: a Runtime's processes run in a named Job Object on Windows (a
  process group on POSIX, as before), recorded as `runtime_job` beside `runtime_pid`;
  only the DSH service's job is killed when its owner's handle closes (635).
- The owner connection on Windows is a named pipe per host that only the host's own
  user account can open; a caller talks only to a pipe its own account owns, and a
  caller is accepted by its parent chain or, for a Runtime the owner started, by that
  Runtime's job (636).
- Tool and member processes are listed and stopped through the execution's job on
  Windows; nothing is sampled or scanned (637).
- Paths and encoding on Windows: text files and the Python probes state UTF-8, so
  non-ASCII paths work under a non-UTF-8 code page, and the hosts' Python search finds
  a venv's `Scripts\python.exe`. Every Runtime's Trace entry is a symbolic link, so
  where the account cannot create one (no Developer Mode or administrator rights) the
  Runtime is refused with `runtime-unavailable`, naming Developer Mode (638).
- Codex on Windows: Codex children and the Codex parent host
  (`python -m graftling.codex.host`), which no longer refuses there; no Unix socket
  permission entry is written (639).
- Claude Code host on Windows, through the files `configuration --write` generates:
  in a venv the `graftling` server and the plugin's context call start the venv's base
  interpreter with `__PYVENV_LAUNCHER__`, so no launcher process stands between Claude
  Code and the host (647).
- Pi host on Windows: the extension starts the host and the MCP server as direct
  children of Pi's `node` in the same way (648).
- DSH host and DSH children on Windows: graftling finds DSH's package behind npm's
  `dsh.cmd`, the plugin starts the base interpreter in the same way, and graftling's
  own DSH patch rows name their modules by `file:` URL (649).

### Refused on Windows

- A Claude child: `create`, and a resume or `send` that would start one, fail with
  `unsupported-runtime`, because Claude Code has no OS sandbox on native Windows (647).
- A Pi child: `create` and the Claude and Codex hosts' `runtimes.pi` fail with
  `unsupported-runtime`, because a Pi child runs only inside `srt`, whose Windows
  support is still alpha (648).
- The Claude Code marketplace plugin is not supported. Claude Code 2.1.314 fails its
  server there before its `sh` launcher runs, so the launcher's own refusal never showed
  (647, 650). The plugin's module now says it at session start: a transcript line (in
  print mode a `ui_log` event), `/agents-context` and a line in `host.log`, each naming
  `configuration --write` (652).

### Changed

- A `subagents` call that reaches the Claude Code host before graftling's plugin has sent
  it any context is still refused with `authority-denied`, but the message now says that
  Claude Code has not loaded the plugin and that the usual cause is a folder whose trust
  was not accepted, and `host.log` records it once (652). Before, the message was only
  'No matching current native call association. ...'.
- A context step started by a process under the same Claude Code, such as a command of its
  Bash tool, is refused saying so, with that Claude Code's pid. Before, it was described as
  the host of another Claude Code session (652).

### Documentation

- Real Windows Server 2022 runs: Codex 0.172.0 children, tools, stop and takeover, and
  the parent host's MCP call (640, 644); Codex's tools need an interactive logon
  session, which is the logon type and not graftling (643); a tool inside Codex's
  Windows sandbox reaches graftling only through MCP (645); the Claude Code 2.1.314,
  Pi 1.4.0 and DSH 0.2.2-rc.5 hosts with a DSH child (650).
- README *Windows* (prerequisites: Developer Mode, uv's managed Python, Git for
  Windows, Node, an interactive logon) and *Known limits*; the Claude Code note on
  folder trust in print mode; the DSH note's `file:` URL for `--patch` on Windows
  (651).
- A real-entry job in the Windows workflow (`claude-real-entry`, on 652's branch and by
  hand only) runs Claude Code 2.1.314 against a local stub of the Messages API, with no
  model and no login (`.github/claude_real_entry.py`) (652).

## 0.10.2 (compatible)

`import graftling` works on Windows again, and on Windows process listing and the Codex
parent host now fail with clear errors (`OSError`, and the existing error code
`authority-denied`) instead of failing at import. POSIX behaviour is unchanged: the
Session archive takes the same `flock` on the same lock file through graftling's
shared lock. No public name, argument, result field, error code or result shape
changes, and nothing that used to succeed is refused, so the release is compatible
by section 7 and raises the patch version. GraphTraj's range
`graftling>=0.10.0,<0.11` includes it.

### Fixed

- `import graftling` works on Windows again; since before 0.5.2 it stopped at
  `import fcntl` in the Session archive. The archive lock now uses graftling's
  shared cross-platform lock (`flock` on POSIX as before, `msvcrt.locking` on
  Windows) (619).
- On Windows, listing marked processes (`find_marked_processes`,
  `stop_marked_processes` and the marker scan of `stop_tool_processes`) reports
  "Listing marked processes is not supported on Windows." instead of trying to
  load `/usr/lib/libproc.dylib` as a Windows path, and a process's parent reads
  as unknown (619).
- On Windows, the Codex parent host (`python -m graftling.codex.host`) refuses
  with `authority-denied` "Windows does not support the Codex parent host."
  instead of failing on `import fcntl` (619).
- Still unsupported on Windows, unchanged: starting or controlling Agent Runtimes
  and the Pi host (the local control pipe refuses with `authority-denied`), the
  Claude and DSH hosts (they refuse because they cannot read their native parent
  process), and writing Session archives (the directory sync after a write raises
  `PermissionError`) (619).

## 0.10.1 (compatible)

Only the description `discover` returns for `models` changes, so that an intent query
for `create` lists `create` alone again. No public name, argument, result field, error
code or result shape changes; the fix makes `discover` behave as documented, so the
release is compatible by section 7 and raises the patch version. GraphTraj's range
`graftling>=0.10.0,<0.11` includes it.

### Fixed

- `discover` with an intent query for `create`, such as `start an agent`, lists only
  `create` again. The `models` description ended with "starts no Agent", whose words
  matched such a query, so 0.10.0 also listed `models`. The description now ends with
  "read only"; `models` is still found by its own words (`models`, `providers`,
  `list models`, `choose a model`). Discovery matching itself is unchanged (615).

## 0.10.0 (incompatible)

One change is incompatible by section 7 of the public interface, so the minor version
rises: 613 refuses a configuration that used to start, a Claude `base_url` without
`api_key_env` (a new rejection of a request that used to succeed). It closes a
credential leak: such a child sent the host's Claude login to that endpoint. Compatible
in the same release: a new feature, a new optional argument, a new result field and a
new error code for a new situation (609), and DSH providers accepted that were refused
before (608). A GraphTraj that uses `create`'s `provider` or `discover_models`'
`groups` needs `graftling>=0.10.0,<0.11`.

### Added

- The `subagents` feature `models` lists, read only, a Runtime's connections from
  `config.yml` with their providers and models, grouped by provider (`runtime`, optional
  `provider`). It starts nothing and shows a key's variable name, never its value; with
  no connection it lists the native login (609).
- `create` takes an optional `provider`: it selects the Runtime's connection that
  declares that provider, which also tells apart a model id two providers offer. A
  provider no connection of the Runtime declares, or one other than the preset
  connection's, fails with the new code `invalid-provider`, so a request still cannot
  name a key or endpoint. Without `provider` the choice is as before (609).
- `discover_models` results carry `groups`, the models by provider. The query uses the
  connection's `provider`, `api_key_env` and `base_url` as its child would: Claude
  reaches the connection's endpoint with its key and no other credential from the
  environment (no host login reaches a `base_url`), Pi lists a provider with the key the
  connection names (through `auth.json`, as a child does), and a Claude or Codex
  connection's `provider` names its models instead of `anthropic` or the home's
  provider (609).
- A DSH connection may name a `provider` other than `deepseek-official` that the
  installed DSH serves from its pi-ai catalog, such as `openrouter`, `opencode-go`
  or `opencode` (608). The child, and `discover_models` for that connection, get
  DSH's `llm-pi-ai` route for that provider keyed only by the connection's
  `api_key_env` (with `base_url` and a declared model when given), and
  `session/selectModel` names that provider. The child keeps only that key
  variable, so DSH's web search, which uses `DEEPSEEK_API_KEY`, fails unless
  `pass_env` adds it.

### Changed

- A DSH `provider` other than `deepseek-official` was refused with
  `invalid-config`; now it is refused only without `api_key_env` (DSH would
  otherwise look for that provider's key itself) or when the installed DSH does not
  serve it, checked with Node against DSH's own catalog by `create`, the host's
  start (`require_connections`) and `discover_models` (`ValueError`) (608).
- A Claude connection or Claude host setting with `base_url` and no `api_key_env`
  is refused with `invalid-config` by `create`, the host's start and the `models`
  feature (alike, `Connection '<name>': base_url needs api_key_env: ...`), and by
  `discover_models` (`ValueError`), before any process starts. Before, its child and
  its model query kept the host's Claude login variables and sent them, or the
  keychain or `.credentials.json` login, to that endpoint. With `api_key_env` the
  child and its query also lose `ANTHROPIC_AUTH_TOKEN`, `CLAUDE_CODE_OAUTH_TOKEN`,
  `ANTHROPIC_CUSTOM_HEADERS` and the `CLAUDE_CODE_USE_BEDROCK`/`_VERTEX`/`_FOUNDRY`
  switches, and start with `--setting-sources ''`, so no user, project or local
  settings file's `env` or `apiKeyHelper` adds a credential; the connection's key is
  the only one sent there. Every later launch checks again: an Agent recorded earlier
  with `base_url` and no `api_key_env` is refused the same way at `send` or resume
  (its new execution fails `invalid-config`), and nothing starts. Without `base_url`
  nothing changes (613).

- The install command has no tag: `uv tool install --managed-python
  "git+https://github.com/LUOXIAO92/graftling.git"` installs the default branch
  `main`, which moves only at a release, so it is the latest release (605). Pinning a
  tag (`...graftling.git@v0.9.1`) stays optional. The README, every install note, the
  Claude Code plugin's start-failure message and the DSH plugin's missing-Python
  message use it; the two messages add the plugin's version as the tag to pin.
- The README says how to upgrade: `uv tool upgrade graftling` moves an installation
  made without a tag to `main`'s new commit; one pinned to a tag stays on it
  (observed with uv 0.12.3 on a local git source whose default branch gained a
  commit). The install notes' upgrade steps point to it.

### Documentation

- `AGENTS_PYTHON` is explained as a shell variable for the commands that follow it,
  which graftling never reads, unlike `GRAFTLING_PYTHON`: required by the Claude
  Code marketplace plugin, optional for Pi and DSH (605).
- The README says connections and `api_key_env` are optional and what applies
  without them, and where a DSH child's provider (`deepseek-official`; others since 608), home
  (its own generated one unless `home` is set) and key (the environment) come from,
  including what `base_url` changes (605).

## 0.9.1 (compatible)

Only the printed install command and the documentation change; no public name,
result, archive format or behavior changes (the wording of error messages is internal
by the preamble of the public interface), so the release is compatible by section 7
and raises the patch version. GraphTraj's range `graftling>=0.9.0,<0.10` includes it.

### Changed

- The install command is `uv tool install --managed-python
  "git+https://github.com/LUOXIAO92/graftling.git@<tag-or-commit>"` (597) in the
  README, every install note, the Claude Code plugin's start-failure message and the
  DSH plugin's missing-Python message. Without the option uv may build the tool
  environment on a Conda or system Python it finds first, and the environment
  breaks when that interpreter is upgraded or removed. An existing installation
  moves to a uv-managed Python with `uv tool uninstall graftling` and the new
  command. Only the printed command text changes (the two messages included); no
  behavior or interface changes.

### Documentation

- PUBLIC_API, section 1.2, *Retired Agents* (599): `state` says only whether an
  execution is running, so a retired Agent reports `standby` with `retired_at`
  set. `retired: true` appears only in the `retire` result, not in `status` or
  `wait`. Retired Agents are left out of listings, and `send`, `resume`,
  `interrupt`, `requests` and `reply` on them fail with `retired` (except an
  `interrupt` that confirms an unconfirmed end). This describes 0.9.0 behavior;
  no code changes.

## 0.9.0 (incompatible)

The MCP tool `agents` is renamed `subagents`, a rename section 7 lists as
incompatible, so the minor version rises. There is no alias: the old names are
neither served nor listed. A GraphTraj that serves the renamed tool needs
`graftling>=0.9.0,<0.10`.

### Changed

- The MCP tool is `subagents` (591). `TOOL_NAME` is `"subagents"`; `tools/list`
  returns `subagents` and `serverInfo.name` is `subagents`. The model sees
  `mcp__graftling__subagents` (generally `mcp__<server>__subagents`) on Claude Code,
  Codex, Pi and DSH. The review exemption, the display, the Claude hook and its
  `PostToolUse` matcher, the Claude child's startup check, Pi's `--tools` owner entry
  and the Codex parent's guidance all use the new name; the tool's description now
  says that a host's own native subagents (Codex `spawn_agent`, Claude's Task tool)
  are not this tool. A tool named `agents` is now reviewed like any other.
- The commands `agents` and `agents-mcp` are now `subagents` and `subagents-mcp` (591).
- The Claude Code marketplace plugin's MCP server key is `subagents` (591): its tool
  is `mcp__plugin_graftling_subagents__subagents` and `/mcp` shows
  `plugin:graftling:subagents`. The plugin is still named `graftling`.
- The human-facing labels say `subagents` too (591): the display frames
  `subagents · <sender> → <recipient>` (Claude Code transcript rows and log,
  `subagents → <child>`; Pi), notice titles `[subagents notice from ...]`, the prefix of a
  message relayed into a child's turn `[subagents · <sender> → <recipient>]`, host log
  lines `subagents host ...` and `subagents-call ...` (including the plugin launcher's
  `graftling plugin: the subagents host did not start`), the review texts
  `subagents review of tool ...` and `subagents review did not allow ...`, and the Pi
  confirmation title `subagents: allow a tool beyond the host settings`.
- The reviewer connectivity probe at `create` is now `runtime: subagents`,
  `tool: subagents/connectivity-check` (was `agents`, `agents/connectivity-check`). A
  reviewer that answers the probe specially, by its tool, must match the new value (591).
- The reserved extra-tool name is `subagents` only; `agents` may now name an extra
  tool (591).
- The tool name has one source: `TOOL_NAME` in Python, and one `TOOL` constant in each
  of `claude/host_context.mjs`, `pi/extension.mjs` and `dsh/review.mjs`, which tests
  compare with it. `claude_host_plugin` and the marketplace copy derive the hook's tool
  line from `TOOL_NAME` and raise `RuntimeError` when a line they rewrite is missing,
  instead of writing an unchanged copy (591).

### Migration

- Claude Code host: run `configuration --write` again and restart Claude Code, so the
  project's hook plugin handles `mcp__graftling__subagents`; `/agents-context` then
  shows `MCP subagents registered`. Marketplace plugin users update the plugin.
- Pi and DSH: reinstall the packages from the upgraded installation.
- Change every place that names the old tool or commands: Claude Code allow rules
  (`permissions.allow` in a settings file, such as `mcp__graftling__agents`),
  `--allowedTools` values, scripts calling `agents` or `agents-mcp`, and a create's
  `tools` and `disallowed_tools` entries (a child's own allow or deny list). A
  `disallowed_tools` entry naming `mcp__<server>__agents` names no tool any more, so
  it **silently stops denying**; replace it with `mcp__<server>__subagents`.
- Unchanged: the `tasks` tool, the data root (`.agents-control`, `control/agents`),
  result fields such as `{"agents": [...]}` from `status`, DSH's `agents` plugin id and
  service, the DSH patch rows `agents-host`, `agents-mcp` and `agents-review`, the
  notice `source: "agents"`, `run_summary`'s `agents_calls`, and the `/agents-context`
  command.
- Anything that matched the old labels or the probe in logs, transcripts or a reviewer
  (for example a test reading `host.log` for `agents host ...`, or a reviewer allowing
  `agents/connectivity-check`) must match the new text.
- Sessions and archives created before keep their earlier calls under the old name;
  they are drawn as ordinary tool calls, not as exchanges.

## 0.8.0 (incompatible)

Three changes are incompatible by section 7, so the minor version rises. 581 removes
0.7.0's released install route: graftling-dsh from the repository's GitHub address
(the root `package.json` and `dsh/plugin_python.py`) and the repository-root Claude
marketplace (see Removed). 576 changes a default with observable behaviour: a Claude
Code child created without `tools` gets Claude Code's probed default tool set instead
of 0.7.0's restricted one (see Changed). 585 leaves a user's own `pi --no-session`
Session without the `agents` tool (see Fixed). Everything else adds optional
variables, arguments or result fields, accepts more than before, or fixes behaviour
toward `PUBLIC_API.md`. A GraphTraj that relies on 576's default tools needs
`graftling>=0.8.0,<0.9`; the 0.7 range `graftling>=0.7.0,<0.8` does not include 0.8.0.

### Added

- One variable, `GRAFTLING_DATA_ROOT`, chooses the data root of every host
  (Claude Code plugin, Codex, Pi, DSH) in place of `<project>/.agents-control`.
  It must be absolute and is created when missing. A host's own setting still
  wins and is unchanged: configuration `--write` material and `serve --config`,
  Codex `--directory`, Pi `--agents-config`, `GRAFTLING_DSH_CONFIG`. The Codex
  host's `--directory` is now optional: without it and the variable, the data
  root is `<Session cwd>/.agents-control`, as for the other hosts. Children
  inherit the variable; a child holding `GRAFTLING_CONNECTION` starts no host,
  and the Claude Code plugin's server in such a child now refuses before
  writing `claude-host.json` (577).
- graftling-dsh works without `GRAFTLING_DSH_CONFIG` (570): a DSH main Session's
  data root is then `<Session cwd>/.agents-control`, the Claude Code host's default
  for the same project; the host starts without `--config` and creates it when
  missing. A Session without a usable `cwd` gets no host and its `agent/created`
  handler names the variable. A set variable is unchanged.
- Pi works once installed (572): without `--agents-config` the extension's data root
  is `<Session cwd>/.agents-control`, created when missing; without
  `GRAFTLING_PYTHON` it uses the first Python of its own installation, then `python3`
  or `python` on `PATH`, that imports graftling, and otherwise stops naming
  `GRAFTLING_PYTHON`. In a DSH-managed context without the flag it stays inert. A Pi
  child (`GRAFTLING_CONNECTION`) is unchanged.

### Changed

- One installation, from one source (581): install graftling once with
  `uv tool install "git+https://github.com/LUOXIAO92/graftling.git@<tag-or-commit>"`;
  every host's MCP server and hook plugin come from it. The install notes
  (README, `docs/install/*`) use it in place of building a wheel.
- graftling-dsh without `GRAFTLING_PYTHON` runs the Python of the installation
  it belongs to (the environment whose site-packages holds the plugin's real
  path; `dsh plugin add` links the profile's package there), then `python3` or
  `python` on `PATH` that imports this same graftling, as the Pi extension does
  (572). Otherwise the start is refused with the `uv tool install` command and
  `GRAFTLING_PYTHON`. An explicit `GRAFTLING_PYTHON` is still used unchanged.
- The Claude Code marketplace moved into the installed package
  (`graftling/.claude-plugin/marketplace.json`, plugin `graftling/claude-plugin/`,
  now in the wheel), so the marketplace plugin is added from the installation.
  Its missing-Python message names the `uv tool install` command.
- An observable default change (576): a Claude child created without `tools` now has
  Claude Code's unrestricted default built-in set (without a login) instead of 0.7.0's
  restricted one. On Claude Code 2.1.330 the probed set adds Bash, WebFetch, CronCreate,
  Monitor and Workflow and drops Glob and Grep, which the restricted set had. Under the
  user's login on the real host the child had Bash but not WebFetch, which account-level
  availability withheld (see Fixed).
- `tool_check` reports `default_tools_not_offered`: probed default tools a child
  without `tools` does not have, other than disallowed ones, such as tools the
  login's account-level availability withholds (576).

### Removed

- 569's install of graftling-dsh from the repository's GitHub address
  (incompatible for that route): the root `package.json` and
  `dsh/plugin_python.py`, which built a second graftling under
  `$DSH_HOME/graftling-python`. The repository-root Claude marketplace
  (`.claude-plugin/marketplace.json`) is gone too. To move a 0.7.0 DSH profile:
  `dsh plugin --profile <profile> remove graftling-dsh`, delete
  `$DSH_HOME/graftling-python` with DSH stopped, install with uv and
  `dsh plugin add` the installed `graftling/dsh` directory
  (`docs/install/dsh.md`, "Moving from the 0.7.0 DSH install").

### Fixed

- A Pi subagent child no longer starts a second graftling host (585). The Pi extension
  starts no host, creates no data root and reports no error when `PI_SUBAGENT_CHILD=1`,
  `PI_SUBAGENT_DEPTH` is greater than 0, or the Session has no persistent Session file,
  with or without `--agents-config` and `GRAFTLING_DATA_ROOT`. Before, a child of Pi's
  bundled subagent example (`pi --no-session`) started its own host and its result
  carried `Extension error ...: The Pi native Session association is unavailable.`
  `GRAFTLING_CONNECTION` children and DSH-managed contexts are unchanged. Side effect:
  a user's own `pi --no-session` Session no longer has the `agents` tool.
- A Claude child no longer fails with `RUNTIME_REQUEST_FAILED` "Claude did not confirm
  the requested permission mode." when Claude reports a narrower mode than requested
  (578). On the real host, `claude-haiku-4-5-20251001` children requested `auto` and
  were reported as `default`. 0.7.0 failed them, although the turn had already started
  and, when it was short, finished its work while the input closed; a longer turn was
  killed after 5 s. Now a narrower mode (`default`, `manual`, `plan` or `dontAsk` for
  `auto`; `plan` or `dontAsk` for `default`) lets the run complete. Both modes are
  kept: the `permissions` record and outcome add `narrower: true`, the diagnostics add
  the warning `permission_mode_narrower`, and `status` adds `permission_mode` for the
  latest execution only. A wider,
  not comparable (`acceptEdits` against `auto`) or unknown mode still fails. The turn
  is now interrupted at that system init instead of running on while the input closes.
  See `PUBLIC_API.md` 4.1.
- A Claude child requested by a catalog alias such as `haiku` no longer fails at
  start with `RUNTIME_REQUEST_FAILED` when Claude reports the full id its catalog
  resolves the alias to (`resolvedModel`, `claude-haiku-5-5`). `model` keeps the
  alias, and `status` adds `resolved_model`. Any other model still fails the child.
  A full id that a catalog entry resolves to, such as `claude-haiku-5-5`, is now a
  candidate of the native Claude login instead of `invalid-model`. Claude entries
  from `discover_models` carry `resolved_model` (574).
- A Claude Code child created without `tools` has Bash again (576). 0.7.0 passed no
  `--tools`, and the child's `--restricted` then removed the tools that run commands
  or code (Bash and the like) and WebFetch; `--tools default` does not bring them back.
  Now `ClaudeExecution.tool_arguments()` passes `--tools` with
  `ClaudeExecution.default_tool_set()`: the default built-in set of the child's own
  Claude Code, read at run time by starting the same executable once without
  `--restricted`, with no settings sources, MCP servers or credential, a closed base URL
  and an empty graftling-owned config directory, stopped at its system init before any
  model call. That is Claude Code's default set without a login: account-level
  availability under the user's login can remove tools from it (on the real host
  WebFetch was absent from every logged-in session and present only in the no-login
  probe). Such tools are still passed in `--tools`, Claude Code does not offer them,
  and the child reports them in `tool_check`'s `default_tools_not_offered`. The set
  is cached in the data root's private state
  (`claude-default-tools/`); nothing is hard-coded. If it cannot be read, the child does
  not start and the create fails `RUNTIME_REQUEST_FAILED`, naming the cause and
  suggesting create's `tools`. A subclass whose `tool_arguments()` returns its own flags
  without calling the base never probes. `--restricted`, the mandatory sandbox and the
  runtime-home and private-state denies are unchanged.
- Corrected documentation (576): a Claude child does not read user, project or local
  settings files (`--restricted`), unlike what 0.7.0's notes said; managed settings and
  graftling's own `--settings` apply. A user's own allow or deny rules reach a child
  only through create's `tools` and `disallowed_tools`.

## 0.7.0 (incompatible)

One change is incompatible by section 7: a Claude Code child no longer gets the fixed
tool set `--tools Bash,Read,Write,Edit,Glob,Grep` by default, but Claude Code's own
default tools under the host's settings files (551). That changes a default with
observable behaviour, so the minor version rises. Everything else adds public names,
optional arguments, result fields or exports, or applies only to the new arguments.
A GraphTraj that uses 551's names (`extra_tool_table`, `apply_tools`, a create's
`tools` and `disallowed_tools`, the children's `mcp_server`) needs
`graftling>=0.7.0,<0.8`; the 0.6 range `graftling>=0.6.3,<0.7` does not include 0.7.0.

- A child's tools are no longer hard-coded (551). `create` and `config.yml` presets
  accept optional `tools` (the native names the child may have) and `disallowed_tools`;
  a create's `tools` replaces the preset's and the denies are united; the choice is
  recorded as `selection.tools` and reaches the driver as `prepare(..., tools=)`. A
  driver whose `prepare` lacks `tools` refuses such a create with `unavailable`.
  Omitted, the child keeps its host's own tools: on Claude Code no `--tools` flag (the
  incompatible change above; the settings' deny rules still win and an unallowed use
  still asks the parent through `can_use_tool`), on Codex the captured config, on Pi and
  DSH the host's tools. Narrowing needs no authorization; nothing grants a use beyond
  the host's settings. Each Runtime package publishes `apply_tools`. An entry the
  Runtime cannot express or does not know is refused with `unavailable` (Codex, DSH,
  Pi when it provably does not know it) or, on Claude Code, checked after start and
  reported by `status` as `tool_check` (`tools_not_offered`,
  `disallowed_still_offered`, `disallowed_unconfirmed`). Enabling what the host
  disables fails `authorization-required` where the Runtime offers no approval.
- A host can serve its own MCP tools to an independent child beside `agents` (551):
  `(descriptor, callback)` pairs through `configure_independent(extra_tools=)`,
  `agents_connection(extra_tools=)`, `CodexManagedExecution(extra_tools=)`,
  `CodexDriver(extra_tools=factory)`, `PiExecution.extra_tools` and DSH's
  `bind_run(extra_tools=)`; the child's `graftling.mcp` lists them from
  `GRAFTLING_EXTRA_TOOLS`. New public name `extra_tool_table`. The child calls them
  without an approval ask, like `agents`, unless `disallowed_tools` names them.
- Every Runtime's child declares `mcp_server` (default `graftling`), the name its MCP
  server is registered under (551). Pi passes it to the child's extension as
  `GRAFTLING_MCP_SERVER`; `pi/extension.mjs` exports `childServer`. Codex writes the
  owner's entry under that name. Without a consumer's own name nothing changes.
- graftling-dsh installs from the repository itself (569). A root `package.json`
  (no install scripts) makes the repository the plugin bundle, so DSH's
  `dsh plugin add` and its Plugins page take the GitHub address. Without
  `GRAFTLING_PYTHON`, a plugin running from the repository builds its own Python
  environment from its sources under the DSH home on first start (offline, once per
  content and base Python); PyYAML and websockets come from the base Python or one
  named pip command. A plugin installed from the package directory is unchanged.

## 0.6.3 (compatible)

Every change below adds a public name, field, parameter or export, or changes only what a
host shows; none removes or renames a public name, result or archive format, so the
release is compatible by section 7 and raises the patch version. GraphTraj's range
`graftling>=0.6.0,<0.7` includes it; a GraphTraj that uses 555's names needs
`graftling>=0.6.3,<0.7`.

- The repository uses a conventional layout (560). `pyproject.toml`, `README.md`,
  `CHANGELOG.md` and `PUBLIC_API.md` are at the repository root and the install guides
  in `docs/install/`; `src/graftling/` holds the code and the files it reads at run
  time. Build a wheel with `pip wheel .` from the root (no longer `./src/graftling`).
  The wheel's modules, data files, entry points (`agents`, `agents-mcp`) and public
  interface are unchanged; it no longer carries `README.md` or `CHANGELOG.md`.
  `PUBLIC_API.md` and the install guides are still shipped as `graftling/PUBLIC_API.md` and
  `graftling/install/*.md`, because GraphTraj's tests read the installed copies.
- `agents send` that reaches an execution which already closed input at its turn end, but
  has not reported that end yet, goes to the next execution of the same Session (546).
  Claude, Codex and DSH close input at the turn end and report the end only after
  archiving; a send in that window was refused with `runtime-input-closed` while the Agent
  still showed active. `AgentControl.send` now waits, at most
  `input_closed_wait_seconds` (60 s), for that end, but only when nothing is unanswered, no
  stop is requested and the refusal does not say the turn is still running; the result's
  `delivery` is then `next-execution` with `closed_execution` and `execution`, and the
  refused receipt records the same. Any other refusal returns at once, rejected, as before.
  DSH refuses such a send as `runtime-input-closed` instead of `operation-unavailable`; Pi
  queues natively and is unchanged. Error codes and messages are unchanged.
- DSH places a relayed agents notice in the Session's next-turn inbox instead of the
  next-step inbox (545), so a notice that reaches a running turn opens a turn of its own
  after it ends and shows as that turn's block; a parent that needs a child's answer within
  the running turn calls `wait`. An idle parent is unchanged.
- One call returns every input problem, and `execute` can take its arguments from a JSON
  file (555). Envelope validation, a feature's argument schema and the flat `agents`
  function now report all problems at once: an `invalid-input` error keeps its `code` and
  readable `message` (the problems joined by `; `, unchanged for a single one) and gains
  `errors`, a list of `{path, reason}`. An unmatched `anyOf` reports the one alternative of
  the value's type, else names each alternative's problems. New public names:
  `ValidationErrors` (a `ValueError` carrying `errors`, raised by `validate_schema` and
  `validate_envelope`), `schema_errors` and `read_envelope_arguments`. The envelope gains
  `arguments_file`: a UTF-8 JSON object file whose fields inline `arguments` replace. The
  host supplies the directory it may come from (`handle_request(..., files=)`; agents'
  own hosts pass the caller's verified workspace); the path must resolve,
  links followed, to a regular file of at most 1 MiB inside it, and without a directory it
  is refused. Errors name the given path and a JSON position, never the content.

- The DSH relay service `agentMessages` (`dsh/communication.mjs`) declares the services it reads
  (`static inject = ['sessionQuery', 'agents']`) instead of relying on the context it is
  installed in (561). With DSH 0.2.2-rc.5 a context without them refused
  `cannot get property "sessionQuery" without inject`; the bundled `plugin.mjs` already injects
  both, so its path is unchanged. Same cordis code for DSH 0.2.2-alpha.2 (4.0.6-alpha) and
  rc.5 (4.1.0): a class's `static inject` is read by `Inject.resolve(plugin.inject)` in both,
  so the declaration is supported from 0.2.2-alpha.2 on. Compatible: no public name changes.
- DSH shows an agents notice as who · event over its Markdown (538). The DSH host relays
  `notice_text` (its notice line gains `text`); graftling-dsh's browser module draws the
  notice title's sender and event over the content through DSH's `MarkdownText`, prints an
  equal agent/session pair once and leaves out a recipient that is the open conversation.
  DSH's own card below keeps the model's text.

- The Claude Code Main shows agents traffic as who and what (533). A pushed notice's text
  is the new public `notice_text(event)`, the same for every Runtime: the unchanged title
  `[Graftling notice from <alias> · <event>[ · execution <id>]]`, then the content as
  Markdown (an end's `last_agent_message` and `error` verbatim instead of the whole end
  record as escaped JSON), then one `Facts: …` line with execution, outcome, request ID
  and token, method, report, budget key and error code. `permissions`, the repeated
  session and `terminal_confirmed` are no longer in the text; they stay in the record and
  `status`. Each queued Claude notice gains the field `text`, which the plugin submits.
  On Claude Code 2.1.314 or later the plugin draws that notice (bold sender and event,
  Markdown, dim facts) and each `create`/`send`/`resume` exchange as one transcript row
  (`agents → <child>`, `<child> · replied`) with the content as Markdown, instead of one
  `ui.log` line per text line; it falls back to those lines where no row is drawn. A row
  names the child by its `name` where the result has one. Compatible under section 7: a
  new public name, a new field, the title unchanged; the pushed body is model input that
  section 7 does not fix, and its facts keep what a Main needs to act. Codex and Pi still
  show their own text (Tasks 535, 536 can call `notice_text`).
- The Pi Main draws an agents notice as `[agents · <sender> · <event>]` over its Markdown
  body (536) instead of the `[graftling:agent-communication]` label over the notice title
  and body; the model input is unchanged. New public export `registerNoticeDisplay(pi, sdk,
  customType)` of `graftling/pi/extension.mjs` draws any custom message type whose
  `details` carry `sender`, `event` and `body` that way; `registerAgentDisplay` uses it.
  Compatible: a new export; a message without those details keeps Pi's default drawing.
- `CodexAppServer.send_host_event(thread_id, event, text=None)` takes an optional `text`, the
  tool output the Codex host shows and its model reads; without it the output stays the
  event's JSON, so graftling's own Codex host is unchanged. GraphTraj's interactive Codex Main
  passes `notice_text(event)` (535). Compatible under section 7: a new optional parameter.
- `send_host_event(..., *, delegation_from=None)`: when given, the output goes as Codex's own
  delegation output (`send_message_to_thread`, namespace `codex_app`, `<codex_delegation>` with
  `& < >` escaped), which the Codex TUI draws as "Sent by Codex from task <delegation_from>"
  over the rendered Markdown (535, found by 542, probed on Codex 0.171.0). Compatible: a new
  keyword-only parameter; without it nothing changes.

## 0.6.2 (compatible)

- graftling keeps its runtime directories out of the caller's git work tree (526). When
  a data root sits inside a git repository, DSH's per-turn changes card (which snapshots
  the work tree with `git add --all`) listed the rewritten session archive as a file
  edit. graftling now writes a `.gitignore` holding `*` into the graftling-named
  subdirectories it writes (`sessions/`, `control/`, `live/`, `native/`) when they exist:
  never at the caller's root, never over an existing file, and a failed write is
  ignored. Archive content and format, public names and results are unchanged, so the
  change is compatible (section 7 of the public interface). GraphTraj's range
  `graftling>=0.6.0,<0.7` includes it.
- DSH's browser shows agents calls in its own native Tool card (527). The `graftling-dsh`
  client module no longer registers a `tool.call.toolview` view for
  `mcp__graftling__agents` or the older `mcp__agents__agents`, so both now show as the
  collapsible card DSH uses for every other tool (title, then the call's input and
  output when expanded), as `mcp__graphtraj__agents` already did; the one-line
  `agents · … · …` row and its *Details* button are gone. The module keeps the sender and
  recipient it adds to incoming agent messages, and no longer asks DSH to load
  `@deepseek-ai/dsh-client-ui-tool` first, which only that view used. The browser view is
  not part of the public interface; nothing a model, host or archive sees changes.

## 0.6.1 (compatible)

- A native Session lookup reads only archive headers (518). `SessionArchive.native_header`,
  which `find_session` uses for every `session_read` by native ID and Claude collection
  uses when a Session starts, decoded the whole first line of every archive under the
  root to take its header. That line also holds the archive's resolved observations, so
  each lookup decoded them all: in one store of 1490 archives (13 GB, 5.09 GB of it on
  first lines) a lookup took 30.7 s CPU, now 0.17 s. The header is now decoded from the
  line's compact prefix (`{"archiveVersion":1,"header":...}`); any other shape, or a
  header that does not decode there, is read whole as before, with the same errors.
  Opening an archive still reads and validates all of it. No public name, argument,
  result, error or archive format changes; the results are the same, only faster, so
  the change is compatible (section 7 of the public interface). GraphTraj's range
  `graftling>=0.6.0,<0.7` includes it.

## 0.6.0 (incompatible)

graftling's own MCP server is named `graftling` on every Runtime (513). Claude Code,
Pi and DSH called it `agents`; Codex already used `graftling` (394). The model now sees
the tool as `mcp__graftling__agents` instead of `mcp__agents__agents`. The tool name
`agents` and the marketplace plugin's `mcp__plugin_graftling_agents__agents` stay.
A name the model and hooks see changes, so the minor version rises. See the README's
*Moving to 0.6.0*.

- Everything that recognised the tool by the name `mcp__agents__agents` now uses the
  server the Session actually registered: the review exemption on Claude, Pi and DSH,
  the Claude `PostToolUse` display hook and init check, the Claude Code host plugin's
  hooks and the Pi display. The review exempts only that one server's `agents` tool.
  Before, the `agents` tool of any server named `agents` was exempt, whoever registered
  it; now an `agents` tool of any other server is reviewed. A DSH child without the agents plugin row
  exempts nothing.
- A consumer that serves the tool under its own server name tells graftling where it
  registers it: `ClaudeExecution.mcp_server` and `DshExecution.mcp_server` (default
  `graftling`, like `CodexManagedExecution.mcp_server`), the DSH row setting `mcpServer`,
  `registerAgents(pi, {server})` and `registerReview(pi, environment, server)`,
  `claude_host_plugin(..., server=)` and `display_response(..., server=)` (PUBLIC_API.md
  1.4). `registerAgents`' `displayServers` now names servers in addition to the one it
  registers; its default is `[]` instead of `['agents']`.
- The Claude Code host's `configuration --write` writes the `.mcp.json` server
  `graftling` and removes the `agents` server it wrote before, when that entry starts
  `graftling.claude.host`. The marketplace plugin still stands aside for either entry.
- Old records: the DSH browser tool view renders both `mcp__graftling__agents` and
  `mcp__agents__agents` rows, so Sessions recorded before still show their agents calls.
  Archives never keyed on the name and read as before.
- Resuming a Session created under the old name continues the same native Session, now
  with the tool `mcp__graftling__agents`. Its earlier calls stay recorded as
  `mcp__agents__agents`, and a call the model makes under that old name finds no tool.
  Claude Code's MCP documentation says a resumed conversation needs the same server name
  for its MCP tools; graftling serves only `graftling`, so a resumed Claude Session reaches
  agents only through the new name. A Claude Code host project that still runs an `agents`
  server (no `configuration --write` since upgrading) keeps that name until the command
  runs again. The behaviour of a real resumed Session after the rename has not been
  observed on any Runtime.
- GraphTraj's range `graftling>=0.5.2,<0.6` excludes this version; GraphTraj adopts it in
  its own change (514), declaring its server names through the points above.

## 0.5.2 (patch release by the user's decision of 2026-11-17)

Everything below since 0.5.0 ships as 0.5.2. The change of 477 is incompatible by
section 7 of the public interface; by the user's decision it is released as a patch,
not a minor version. GraphTraj relies on 466 and 477, so its range becomes
`graftling>=0.5.2,<0.6`.

- Tool descendants are judged only on a settled read (498). Before, a read that was
  unreadable or empty counted as this execution's. So another execution's process
  sampled in its exec window was recorded, and its later tool shell was signalled when
  this execution stopped. A tool sampled as a fork copy of a Runtime without the marker
  was never recorded. Now kernel facts decide: darwin P_EXEC and csops platform binary;
  Linux PF_FORKNOEXEC, which is not run on a real host. A fork copy carrying the marker,
  or copying a platform image, is provisional. A recorded entry that reads readable
  without the marker is another execution's even before its exec completes: it is
  dropped with what was recorded beneath it, and stop excludes them all. Stop signals this execution's processes and their fork copies
  (subshells); `stop_tool_processes` never signals a process whose read is not settled
  and lists it under `remaining`. Recording can lag one
  sample. A process that never reads settled (setuid; Linux `env -i`) is not recorded.

- The Claude Code host's receiver carries `defers_push`: it only queues a root
  child's notice, which a result or the mod hands over later (494). Before, the core
  took the push before calling it, so a Main's `wait` arriving while it queued the
  end showed the body as `queueing` and did not take it, and the same result's
  `main_notices` (or the mod's next claim) brought the end a second time. When a
  `defers_push` receiver's answer settles the end, `push_deferred` and `push_holder`
  are dropped in that write.
- A `wait` that times out drops its `waiters` mark in the same record write that
  decides the timeout (487). Before, an end arriving in between was reserved for the
  departed wait, released as `held` and pushed at once, so a deferring receiver
  (a running Task member's child end) could not hold it for the parent's next `wait`.
- **Incompatible, released in 0.5.2 (477; see section 7 of the public interface).**
  `status`, `wait` and `retire` always return the child's stored
  `last_result.last_message`. Before, once the body had been delivered (or might
  have been: `pending`, `delivered`, `unconfirmed`), it was shown as `null`, and the
  Codex, Pi and DSH hosts and GraphTraj's Task member path also hid it while it was
  `queueing`. `notification` still reports the delivery state. In exchange, a reply
  is not pushed to a parent that is waiting for it: while the parent's own `wait`
  runs on the child's running execution it is recorded there (`waiters`), the end
  is recorded with the new `notification` value `waiting` instead of being pushed,
  and the wait settles it `delivered` under the record lock when it returns. So
  "create, then wait" gives the parent the reply once, in the wait result. An end
  nobody waited for is pushed once, as before; a wait that starts after the push
  claimed the end shows the body and the push still delivers it once. A wait that
  leaves without its reserved end, or whose process died, gives it back `held`, and
  it is pushed once (without `hold_notices`, at the next read) or delivered by the
  held-notice rules. `settle_shown` no longer relies on a hidden body: a `queueing`
  end is settled only when no push is under way and the host is not flushing it.
  The version number is not raised here.
  Correction 1: a wait that starts after the end also takes it while its push has not
  been taken. The end is written with `push_deferred`; new `AgentControl.take_push`
  and `push_deferred`, and a receiver attribute `defers_push`. GraphTraj holds a
  running Task member's child end until the member's own wait takes it or its turn
  ends (then one push); on the real host the member's wait came after the child's end
  and the end was pushed as well.
  Correction 2: the end records `push_holder`; an untaken end whose holder process died
  is held again and pushed once by the next read with a receiver. GraphTraj's member
  Worker makes that read right after the member's turn ends.
  Correction 3: the hold no longer blocks `finished()` (a single-threaded caller hung):
  a receiver may return `"deferred"` and settle later with `AgentControl.finish_push`.
  GraphTraj holds on a daemon thread bounded by `MEMBER_HOLD_MAX_SECONDS` (3600 s); the
  end is also sent once when the member's Worker is gone.
- New feature `session_read` in every entry (MCP `agents`, the `agents` CLI, host
  functions), 466. It reads one archived Session by `agent` or `session` without a file
  path: a Python slice (`start`, `stop`, negative from the end; by default the last 5)
  of the conversation text, or with `content` `tools` or `all` also tool calls and
  results or every archived record; `search` returns hit positions and snippets to slice
  around, plus `outside_view`, the count of matching archived events only a wider
  `content` shows (the scope of grepping the JSONL), and `repeat`, which `content` to
  search again with. Credentials and control material are redacted, before searching
  too. An unrecognized caller is refused before any lookup. By default a caller reads its
  own Session and its ancestors' and descendants'; a host replaces that with
  `AgentControl(session_reads=...)`. New public names `find_session`, `read_events`,
  `redact_session` in `graftling.sessions`, and `JsonlSessionStore.events()` and
  `.revision` (PUBLIC_API 1.2, 1.3). GraphTraj plugs in its project-wide policy, and its
  `tasks` `session_read` now forwards to this reading as a transitional entry.
- A Codex child whose owning process's main thread has already returned now ends with its
  own outcome instead of `RUNTIME_WORKER_FAILED` "cannot schedule new futures after
  interpreter shutdown" (473). The owner's blocking calls no longer use an executor, which
  refuses work once interpreter shutdown begins. New public name `in_thread` (section 1.3)
  runs one blocking call on its own thread for code on the Codex owner's loop.
- A DSH execution's tool processes are reclaimed the same way (463). DSH starts each
  Bash tool in its own session and on shutdown stops only those groups, so a process a
  tool moved into yet another session (`setsid`) outlived both a normal end and a
  killed owner. The `dsh web` service now gets this execution's `GRAFTLING_MEMBER_RUN`
  marker, its descendants are recorded as for Claude, and both drivers record
  `tool_marker` and `tool_descendants`. After a normal end or stop the owner stops the
  survivors once the service has exited and keeps the report in
  `dsh-termination-<execution>.yml` and the result's `escaped_processes`; reconciling an
  `owner-exited` execution stops them as for Claude.
- New public names `read_tool_descendants` and `stop_tool_processes` (section 1.3), so a
  host can stop a killed owner's recorded tool processes the way owner-exited
  reconciliation does (460). The functions themselves are unchanged.
- A Codex child's tool processes are now stopped after its owner or its service ends
  (462). Codex runs a tool shell in its own session below its app-server and stops it
  when its stdin closes, but a killed app-server leaves the shell and its command
  running. The Codex owner now starts its owned app-server with the execution's own
  `GRAFTLING_MEMBER_RUN` value (the parent's is still removed, 450) and sets it for
  tool shells, records the app-server's descendants as 459 does, and stops what is left
  once the app-server has exited, on its own thread so the end is not delayed
  (`codex-termination-<turn>.yml`, possibly written after the end is reported). The Codex driver and GraphTraj's agents
  driver record `tool_marker` and `tool_descendants`, so reconciling an `owner-exited`
  Codex execution stops them too. Limits are 459's; in addition a user-started
  `CodexHost` and a service reached through a proxy or an existing WebSocket are not
  covered, and Pi and DSH executions are unchanged.
- A Pi execution's tool processes are now stopped the same way as a Claude
  execution's (461): Pi starts its bash tool detached as `/bin/bash` and stops the
  running tool's process group itself when it shuts down; a background job left by an
  earlier tool call, or any tool process when Pi is killed without shutting down, is
  stopped through the recorded descendants. The Pi driver and GraphTraj's agents driver
  now record `tool_marker` and `tool_descendants` for Pi too.
- A Claude execution's tool processes that are Apple platform binaries are now stopped
  too (459): Claude Code's `/bin/zsh` Bash tool shell and commands such as
  `/bin/sleep`, whose environment macOS hides from the 457 marker scan. While the
  Runtime runs, its owner records the Runtime's descendants about once a second (pid,
  process group, uid, start time) in a file whose absolute path is the new process fact
  `tool_descendants`. Reconciling an `owner-exited` execution, and the owner's own
  reclaim after a normal end or stop, stop the recorded processes still alive with the
  same uid and start time, and their current descendants, along with the marked ones,
  and list them in `escaped_processes`. An unreadable record or a failed scan appears
  in its `error` field. Recorded command lines (the record file and `escaped_processes`)
  are redacted and cut to 300 characters; redaction covers only recognizable
  credentials. A readable descendant without this execution's marker (another
  execution's child Runtime, a Runner Worker) is not recorded or followed. Known limits:
  a process started and detached between two samples (about one second) is found only
  by the marker, so not when it is a platform binary; a process below a readable
  process without the marker is left alone by design; Windows is not covered. Older
  records, and Codex (until 462), Pi and DSH executions, are unchanged. The macOS pid listing also
  retries when its buffer was full, instead of returning a cut-short list.
- Reconciling an owner-exited Claude execution now stops the tool processes it left
  (457). The Claude driver and GraphTraj's agents driver record the execution's
  `GRAFTLING_MEMBER_RUN` value as the process fact `tool_marker`. The call that ends
  the execution `owner-exited` stops same-user processes carrying exactly that value
  and records them as `escaped_processes`. Before, a killed owner left the child's
  Bash tool shell and its command running, since they run outside the Runtime's
  process group. Older records, and Codex, Pi and DSH executions, are unchanged. On
  macOS this does not reach Apple platform binaries, whose environment cannot be read:
  Claude Code's `/bin/zsh` tool shell and commands such as `/bin/sleep` stay running.
- A process that runs `create` now keeps the execution's owner until it reports its end
  (452). The Claude, Codex, Pi and DSH drivers start that owner as a non-daemon thread, so
  a `create` answered on a daemon thread no longer loses its end when the process exits.
- The Agent document gains `configuration`, the configuration a driver applied at
  `create` (455). A driver may return `applied` (`configuration`, `model`,
  `reasoning_effort`) from `prepare`; the core records it and fills `model` and
  `reasoning_effort` only where `config.yml` chose none. GraphTraj's driver reports
  the role preset it resolved, so a child created with `configuration` (or the
  Runtime's own preset) no longer shows `null` for its model. Other drivers and older
  records show `null` as before.
- An end found by reconciliation now notifies the parent once without `hold_notices`
  too (451). When a call finds a running execution whose owner and Runtime are gone,
  it ends it `failed` with error `owner-exited` and records it `held` in the same write.
  A control with a receiver claims it and calls the receiver once, after the record
  lock is released, as for any other failed end. Before, only `hold_notices` hosts
  recorded such an end, and other hosts notified nobody. `last_result.notification`
  can now be `held` for such an end on a host without `hold_notices`, a value the
  field already had. GraphTraj's Runner Worker now checks a running Task member's
  children every 15 seconds, so such an end reaches the member within about that time.
  A Task member that is not running holds the end, and its next run receives it once;
  a read never resumes it. The claimed notice names the end's `error` for a host
  receiver, as `finished()` does.
- Each end notice names the execution it reports (449). The Codex host event gains
  `execution`, the same ID as the end's `last_result.id`; the Claude Code queue record,
  the Pi `details` and the DSH notice already held it. The text shown to the model ends
  its title with `· execution <id>` on the Claude Code, Pi and DSH hosts, for example
  `[Graftling notice from <alias> · completed · execution <id>]`. A new field and a longer
  title are compatible under section 7; a reader matching the title up to the event is
  unaffected.
- A Claude Code marketplace package (418): `.claude-plugin/marketplace.json` at the
  repository root lists the plugin `graftling` in `src/graftling/claude-plugin/`. It
  starts the `agents` host without `configuration --write`, finds its Python through
  `GRAFTLING_PYTHON` and then `python3` on `PATH`, and says what to install when neither
  imports `graftling`. `graftling.claude.host serve --project` and
  `context --project-from` are its entries. A project with `configuration --write`
  material keeps that host; the plugin's host refuses there. Seen on a real host in
  `claude -p` only: installed from a local marketplace at project scope, it created a
  Claude child and `wait` returned it completed. Interactive use, `/agents-context` and
  notice push are untried.

## 0.5.0 (incompatible)

The distribution is renamed Graftling (394). Every renamed name below is part of the
public interface, so the minor version rises. Old names are not read any more; the
README's *Moving from agent-swarm 0.4* lists the steps. Entries below 0.5.0 use the new
names; the distribution was then called `agent-swarm` and imported as `agent_swarm`.

- Distribution and Python package `graftling`; the host entry point group is
  `graftling.hosts`. The `agents` and `agents-mcp` commands and the `agents` tool keep
  their names. The Pi and DSH packages are `graftling-pi` and `graftling-dsh`.
- Environment variables: `AGENT_SWARM_<NAME>` became `GRAFTLING_<NAME>` (for example
  `GRAFTLING_CONNECTION`, `GRAFTLING_PYTHON`, `GRAFTLING_DSH_CONFIG`, `GRAFTLING_PI_REVIEW`),
  and the variables that carried the GraphTraj prefix became `GRAFTLING_NATIVE_RUNTIME`,
  `GRAFTLING_NATIVE_SESSION`, `GRAFTLING_NATIVE_SESSION_FILE`, `GRAFTLING_CLAUDE_HOST_PYTHON`,
  `GRAFTLING_CLAUDE_HOST_CONFIG` and `GRAFTLING_DSH_PACKAGE`. Run the Claude Code host
  install again so `.claude/settings.local.json` holds the new names.
- Native names: Codex's MCP server, `clientInfo` and `toolOutput` are `graftling`, so the
  Codex model sees `mcp__graftling__agents`; Pi's custom message type is
  `graftling:agent-communication`; Claude's hook callbacks are `graftling_start`,
  `graftling_collect_child` and `graftling_agents_display`; the Claude host's notice title
  is `[Graftling notice from <alias> · <event>]`, `graftling` when a notice names no sender.
  A resumed native Session keeps the entries it already holds under the old names.
- graftling no longer names a consumer's variables. A consumer declares its own channel
  variable and name prefix in the new entry point group `graftling.environment`
  (`PUBLIC_API.md` 1.4); without one, children lose only graftling's own channel. New
  public attributes let a consumer keep its own names: `ClaudeExecution.connection_env`,
  `CodexManagedExecution.mcp_server`, `registerAgents(pi, {displayServers})` and the DSH
  plugin's `mcpEnv` setting.
- `PiExecution` reads the project root from the request field `project_root`
  (default `worktree_path`); it read GraphTraj's `harness_root` before.
- Codex refuses every dynamic tool call, as it did for the retired names: no
  dynamic tool is registered.
- GraphTraj adopts it in the same change: its range becomes `graftling>=0.5.0,<0.6`, and
  it declares its own names through the points above, so its behaviour is unchanged.
- Version 4 Session archives stay readable: their `graphtraj` namespace is still read as
  `extra_fields.graphtraj`.

## 0.4.0 (incompatible)

Classified under `PUBLIC_API.md` section 7 as a new rejection of a request that used to
succeed, so the minor version rises. GraphTraj adopts it in the same change: its range
becomes `graftling>=0.4.0,<0.5`.

- A child Agent's `create` now refuses a new Agent whose connection uses a key the child
  does not hold, with `authority-denied` (440). A child holds its own connection's key
  (DSH's `DEEPSEEK_API_KEY` when it names none) and its connection's `pass_env`. The
  message names the key and says to add it to `pass_env` of the child's connection in
  your own configuration. A grandchild on the child's own connection is unaffected, and
  so are creates by a host or a GraphTraj Task member. Before, the owner ran the create
  with its own environment, so a child could start a grandchild on a key it was never given.
- GraphTraj: a DSH child started by `agents` can create a grandchild again (440). Its
  `agents` tool ran GraphTraj's own MCP entry, which ignored the child's channel and ran the
  create inside the MCP server as the Task member. DSH strips credential names from an MCP
  server's environment, so the launch failed with `RUNTIME_CREDENTIAL_MISSING`. The child
  now runs `graftling.mcp`, and its create runs in its owner as the child.

## 0.3.1 (compatible)

- A Codex host you start yourself (`CodexHost`) again runs its own Codex with your
  environment: 0.3.0 had applied the child rule and the credential shell exclude to it
  too, so its tool shell lost names such as `GH_TOKEN`. Children it starts still get the
  0.3.0 rule and exclude. This matches the README and `PUBLIC_API.md` 3.1, which leave a
  top-level host's environment to the user, so it is a compatible fix. (439)

## 0.3.0 (incompatible)

Classified under `PUBLIC_API.md` section 7 as a default that changes observable
behaviour, so the minor version rises. GraphTraj adopts it in the same change: its
range becomes `graftling>=0.3.0,<0.4`.

- A child Agent now receives only its own connection's key (433). Every launch path of
  all four Runtimes and of GraphTraj's Runner members calls one function,
  `graftling.child_environment`, on first start and on resume. Other credential-class
  variables, chosen by `graftling.is_credential_name`, no longer reach the child.
- `pass_env`, a list of variable names, declares more variables on a connection or at the
  top level of `config.yml` for a child with no connection. It is user configuration only:
  `create` still refuses it as an unexpected parameter. It never brings back a reviewer's
  key. GraphTraj takes it on a connection provider and on a role in `roles.yml`.
- A Codex child's tool shell now excludes credential names through
  `shell_environment_policy`, including exports reloaded from dotfiles and written to Codex's
  shell snapshot (433). `~/.zshenv` is not stopped, and `~/.zprofile` and `~/.zlogin` are not
  stopped before the snapshot is ready. The child's own key stays with Codex's process and leaves
  its shell. A declared credential name travels to Codex in the Session parameters.
- A GraphTraj inline role on a new dispatch refuses `pass_env` and `api_key_env` with
  `ROLE_NOT_CONFIGURED`; select a `connection:` instead (433). A retained Batch keeps loading.
- A Pi connection naming no key keeps the variable its home's `models.json` or `auth.json` names
  for the selected provider (433).
- **What a user may need to change:** a child that used an unrelated key from its parent's
  environment must now declare it. That covers tools in its shell such as `gh` with
  `GH_TOKEN`, a Codex MCP server with `bearer_token_env_var`, and DSH's official web search
  beside a connection naming another key (`pass_env: [DEEPSEEK_API_KEY]`).

## 0.2.20 (compatible)

- A Bash `cd` no longer ends a Claude child or loses its result (437). A native helper
  that finished while the child's working directory was moved raised `Hook working
  directory differs from collection entry`, and the execution failed with
  `RUNTIME_WORKER_FAILED`. The execution now compares the hook's Session with the Session
  it owns and ignores the hook's working directory. This is stricter: a hook naming another
  Session now fails the execution and archives nothing, where it used to be accepted.
  `hook_source` and `collect_hook_event` gain a `native_id` keyword for this; without it
  they keep comparing the working directory.
- A Claude host's `agents` call no longer fails with `Native Session/cwd/request is invalid`
  after a `cd` inside the project (437); the call still runs with the project's directory.
  A `cd` outside the project is still refused, with `authority-denied` and a message naming
  both directories and how to return.

## 0.2.19 (compatible)

- One blocked call no longer holds a closing Pi or DSH host (434). With another process
  holding one Agent's record lock, or a driver's `interrupt` that never returns, the other
  children are still interrupted and seen to end, only that Agent is named in the
  `stop-unconfirmed` line, and the process ends within 20 seconds of its pipe closing instead
  of when the lock is released. A model request in flight at the close and the notice flusher
  can add up to 3 seconds each; that request's caller is told the operation is unconfirmed.
  The line no longer says every other Agent stopped when a `status` went unanswered and no
  Agent was seen stopped.
  New: `worker_connection` and `agents_connection` take `close_seconds` (default: unchanged),
  and `AgentControl.visible_agents` names a caller's Agents without taking a record lock.
  The Pi host's stdin loop no longer writes a shown notice's record itself, so a held lock
  cannot stop it reading the close. A notice still locked when the host ends stays `held`, and
  the next host pushes it again.
  Claude and Codex hosts are unchanged.

## 0.2.18 (compatible)

- A Pi child that ends by itself before its first prompt, for example because a sandbox
  tool is missing, now fails with `RUNTIME_START_FAILED`, and the message opens with
  `Pi did not start:` and Pi's stderr (438). It used to read `RUNTIME_SHUTDOWN_FAILED`,
  `Pi native stop is unconfirmed`. That stop is still not certified.
- Esc on a running Claude host call no longer leaves that call's association prepared or
  shows `agents context cleanup failed` (438). A later hook ends it. A failure outside the
  interrupted hook is still shown, once.
- The `invalid-model` error for a model off the list now says to list its id under
  `models` of a connection in `config.yml` (438).
- The README states what a reviewer's `allow` means for a Claude child with
  `permission_mode: default`. `PUBLIC_API.md` warns that a `write` Pi child can read a token
  held in a remote URL in the repository's `config` (438).

## 0.2.17 (compatible)

- A DSH child no longer leaves `dsh web` and `graftling.mcp` running when the process
  that owns it dies before closing it (436). Every `dsh web` now comes with one small
  watcher process, with no inherited environment, that stops the process group if its
  owner ends without closing it, and writes `stopped` or `could not stop` to the owner's
  stderr: `host.log` in a Claude Code host. It keeps that stderr open until it ends,
  about 15 seconds at most. A normal close behaves as before and writes nothing.
- `agents host recorded its children stopped.` is no longer written while an Agent
  started by an earlier host still has a running Runtime (436). The host names those
  Agents in `host.log` instead. Its exit code does not change.

## 0.2.16 (compatible)

- A refused `reply` on a Claude child no longer makes the agents tool of a Pi, DSH or Codex
  host stop answering (435). The call returns its failure at once, with the code and the
  reason, and the request stays pending, so a reply in the right form still answers it. The
  refusal now names the form: a `claude/can_use_tool` request takes `{"behavior": "allow"}`
  or `{"behavior": "deny"}`. Any other unexpected failure while the channel handles a call,
  including a result it cannot serialise, is also answered as an error, with the traceback
  on the host's stderr.
- `send` to a Claude child that refuses the input now records the delivery as `rejected`
  and returns the Runtime's code and reason, as on Pi, Codex and DSH. It was recorded as
  `unknown` (435).

## 0.2.15 (compatible)

- A DSH launch can name extra writable directories (428). `DshExecution` adds the
  request's `additional_writable_roots` to the `sandbox-policy` row as DSH's own
  `additionalWritableRoots`. A launch that names none, which includes every independent
  DSH child, writes the same row as before. The package does not choose these
  directories; GraphTraj's member launch does, which is why GraphTraj now needs this
  version.

## 0.2.14 (compatible)

- The Codex install note's example could leave the parent using Codex's own `spawn_agent`,
  with `operations: []` and a last message saying the child had answered (432). The
  example now gives the literal `create` and `wait` calls and excludes `spawn_agent`. The
  `agents` tool description says what it is for, and `graftling.codex.host` adds a
  passage after the parent's `developerInstructions` naming `agents` as the way to make
  children. Children's settings are unchanged, and Codex's native tools stay available.
- A Codex host run now shows when a child did not come through `agents` (432). Stderr ends
  with `{"run_summary": {"agents_calls": N, "native_subagents": M}}`, with a note when N is
  0. A `collabAgentToolCall` `spawnAgent` item prints one `{"native_subagent": ...}` line and
  adds an entry to the new `native_subagents` in `--output` and `CodexHost.run`. stdout and
  the exit status are unchanged: a native subagent is not a failure. Which tool the model
  chooses can only be observed in a real run, and no real run has yet shown that item.
- The Claude Code, DSH and Pi install notes' examples now name the `agents` tool (432).
  This is the same wording risk; no bypass was seen on those hosts.

## 0.2.13 (compatible)

- A DSH connection that names no `api_key_env`, beside a reviewer whose `api_key_env` is
  `DEEPSEEK_API_KEY`, is now refused at `create` with `ROLE_CONFIG_INVALID` when no key
  file of the child's own exists (430). The child never receives the reviewer's key and
  DSH's default key is that same variable, so such a child could only fail at start with
  `session/model-unavailable`. The message names the reviewer, the variable and the fixes.
  A file that exists but holds no DeepSeek key still fails at start, because it is not read.
- A Pi connection with no `api_key_env`, beside a reviewer whose key is the only one that
  authenticates its model, is now refused at `create` with `invalid-config` (430). Such a
  child could only fail at its first prompt with `No API key found`. `create` asks Pi's own
  model listing with and without the reviewer's variable, so no credential is read and a
  login in the connection's home is not refused. The message names the reviewer, the
  variable, the provider and the fixes.

## 0.2.12 (compatible)

- A Codex parent no longer receives one child answer twice when its `wait` or `status`
  meets the host event carrying that answer (431). While the event is on its way, or a
  held end is being sent on `--resume`, these results show `notification: queueing` and
  `last_message: null`, as on the Pi and DSH hosts. An event that could not be written
  leaves the end `held`, so the next `status` or `--resume` still gives the answer.

## 0.2.11 (compatible)

- A Pi child with `worktree_access: write` can now commit in a linked worktree (429). It
  had write access to the Git common directory but could not read it, and Git also stopped
  on the `~/.gitconfig` the sandbox denies. The child now reads that directory, so it can
  read every branch's objects and refs, other worktrees' Git metadata and the repository's
  `config` and `hooks`, but no other worktree's working files. Its environment sets
  `GIT_CONFIG_GLOBAL` to the null device and carries the `user.name` and `user.email` the
  host's Git reports, as the `GIT_AUTHOR_*` and `GIT_COMMITTER_*` variables. Without a value
  no variable is added, and Git reports the missing identity. A `read` child is unchanged.

## 0.2.10 (compatible)

- A resumed Claude Session with a full archive no longer raises `Unresolved observations
  remain` for good because its transcript holds a record outside the conversation, such
  as an attachment (427). Only conversation messages the resume really left out now count
  as missing. A resume with no archive, and a message really missing, still make
  `messages()` raise. An archive that already holds this false gap stays pending, because
  it cannot be told from a real one.
- A Claude first start that reads a half-written last line no longer loses its messages
  (427). A resume that reads one, including a `SessionStart` hook with `source=resume`,
  now counts that line as history instead of collecting the whole history as new. A bad
  line before the last is still reported.

## 0.2.9 (compatible)

- Reading a Claude transcript while a line is still being written no longer leaves a
  resumed archive stuck (426). The failed read stayed pending once the line completed,
  and `messages()` raised `Unresolved observations remain` for good. The next successful
  read now clears it, and the partial line stays in `observations()`. History that was
  really left out, and a line that never completes, still make `messages()` raise.
- A read that failed and later cleared no longer hides a later gap in the same archive.
- A failed read now appears under the archive locator `read-gap:<n>`, not `history-gap`.
  An archive saved by an earlier version recovers its old read failures on the next
  successful read, unless history is missing from that resume too.

## 0.2.8 (compatible)

- A resumed Claude execution no longer loses its reply from the archive (422). A reply
  that reached the transcript before the history boundary was read counted as history,
  and `messages()` raised `Unresolved observations remain`. The boundary is now measured
  before Claude's hook is answered, so what Claude writes afterwards is always new. Only
  the controlled test peer has shown this; a real Claude would need the same delay.
- Records written after the hook, including off-chain ones, are now collected however
  late the archive's first read runs. A late read used to drop them as history. A resume
  without delay and a first start archive the same content as before.

## 0.2.7 (compatible)

- A standalone Pi attachment under `.graphtraj` is now copied (424). agents read it as
  missing because it named that directory itself; it no longer does.
- New keyword `private_paths` on `PiArchive` and new attribute `archive_private_paths` on
  `PiExecution`: further directories kept out of attachment copies. The data root,
  `<project>/.codex` and `~/.codex` stay protected, and the rule is now in the public
  interface (1.5).
- A `.codex` that is itself a link now stays protected. It used to be compared unresolved,
  so its files were copied if the link's target lay inside the authorized directory.
- GraphTraj requires `graftling>=0.2.7,<0.3` because it passes these to keep its own
  `.graphtraj` protected.

## 0.2.6 (compatible)

- A failure while closing up no longer replaces the failure already on its way to the
  parent (421). A DSH child that could not start used to report an empty
  `RUNTIME_TRACE_FAILED` on a resume with session saving on; it now reports
  `RUNTIME_START_FAILED` with DSH's own words. The second failure goes to the child's
  `stderr.log`, and a stop that could not be confirmed still gives
  `terminal_confirmed: false`.
- The same holds for Claude and Pi. Codex keeps `RUNTIME_SHUTDOWN_FAILED` for a service
  that will not exit, and its message now ends with the original failure.
- A DSH Trace that is empty after a completed turn reports `RUNTIME_TRACE_FAILED` with
  text; its message used to be empty.
- GraphTraj relies on this for its members, so it now requires `graftling>=0.2.6,<0.3`.

## 0.2.5 (compatible)

- `graftling.claude.host configuration --write` on a configured project (419) now
  updates only what the command owns: `command` and `args` of the `agents` MCP server,
  the two `GRAFTLING_CLAUDE_HOST_*` variables, `cwd`, `claude` and the plugin files.
  Other keys of the `agents` entry, such as `env`, were lost before and are now kept.
- The same re-run no longer resets `root` and `channel_file`, so a host with Pi children
  still starts afterwards. If the project itself moved, a path inside its old directory
  moves with it. Without `--write`, the printed configuration shows the kept paths.
- An existing JSON file that does not parse or does not hold an object now raises
  `ValueError` naming it, and nothing is written.
- New public names `write_adoption` and `kept_host_paths` in `graftling.claude`.
  GraphTraj's Claude host imports them, so GraphTraj now requires
  `graftling>=0.2.5,<0.3`.

## 0.2.4 (compatible)

- New public names `stop_owned` and `exit_if_owned_unconfirmed` (415). GraphTraj's
  Claude host imports them, and commits numbered 0.2.3 may lack them, so GraphTraj now
  requires `graftling>=0.2.4,<0.3`.
- Claude Code and Codex host shutdown (415): each child's stop is tried on its own, so
  one failed or blocked interrupt no longer leaves the others running. A stop still
  unconfirmed after 10 seconds is named in one `stop-unconfirmed` line, and the process
  exits non-zero. Before, the Codex host exited 0 and recorded nothing, and Claude Code
  hosts raised an error naming no Agent.
- The Codex host's `--output` document gains `stop_unconfirmed`.
- `interrupt_owned` no longer raises when one Agent's interrupt fails, and returns
  while one is blocked.
- This README, `CHANGELOG.md` and the host notes under `install/`, all in the wheel
  (391).

## 0.2.3 (compatible)

- The review plugin now covers Pi and DSH children (387). A Pi or DSH connection with
  `review` was refused with `invalid-config`, and is now accepted. Both adapters hold
  the tool call until it is answered.

## 0.2.2 (compatible)

- Public names for building a host or a consumer on agents (400): stoppable calls, the
  owner connection, the progressive envelope, MCP server parts, notices, processes and
  locks, Runtime executions, and per-Runtime packages. JavaScript exports. `import
  graftling` stopped loading the `graftling.codex` package.
- A package can declare a tool beside `agents` in its own Claude Code host:
  `claude_host_plugin` and `NativeCalls` with `tools` (400).
- `request_notices="decisions"` applies request notices to `ask_parent` only (400).
- A Pi child that is itself a parent receives its children's ends and permission
  requests, once each, held while it is stopped (410). `ExecutionEvents.return_notice`
  is new for that.
- A Pi child's key is off the command line and out of files, and its command reaches
  `srt` as one quoted word, so paths with spaces work (412).
- A DSH child no longer inherits `DEEPSEEK_BASE_URL` or `DEEPSEEK_SEARCH_BASE_URL`, and
  a failed DSH turn's message includes the native error (411). A setup that relied on
  those variables must declare `base_url`.
- `discover_models` for DSH follows the connection's `base_url` and `api_key_env`, and
  for Pi no longer writes into the home. So does Pi's keyless `pi_destination` (413).
- A DSH connection with `DEEPSEEK_API_KEY` at another origin sends web search to that
  endpoint, not to official search (413). To keep official search beside a gateway,
  name the gateway's key in another variable.
- Pi and DSH host shutdown with an unanswered request no longer abandons the other
  children or hangs (414). 10 seconds in total, all interrupts first. An Agent still
  unconfirmed is named in a `stop-unconfirmed` line, with a non-zero exit.

## 0.2.1 (compatible)

- Review plugin core and the Claude and Codex adapters (386): `reviewers`, a
  connection's `review`, the Agent document's `review`, and the error
  `review-unavailable`.
- Host notice holding (403): `last_result.notification` gains `held`, and
  `AgentControl(hold_notices=...)` with `held_notices`, `settle_notice`, `settle_shown`,
  `notice_open` and `close_notices`. All four hosts enable it, so a notice for a stopped
  parent is delivered once when it next runs. On the Claude Code host, a body shown by
  `wait` or `status` is then `delivered`, so a second read shows `last_message: null`.
  Adopting this means running `configuration --write` again.
- A Codex child that is itself a parent receives its children's notices (403).
- The Claude Code and Codex hosts accept a `pi` entry in `runtimes` (408). A Pi child
  needs the data root outside the worktree.

## 0.2.0 (incompatible)

- **Incompatible:** the normalized Session archive moves to `header.version` 5 (384).
  Readers older than 0.2.0 refuse it. Version 4 files stay readable and are rewritten
  whole as version 5 on their next change.
- Archives work in every independent host, with no refusal (384). `extra_fields`
  namespaces are new, on `create` and in the archive.
- Pi host, as a Pi extension (382), and DSH host, as a DSH plugin (383). The DSH gate is
  now a floor: 0.2.0-rc.2 or later.
- The Claude Code and Codex hosts accept a `dsh` entry in `runtimes` (383).
- Approval layers (385): `workspace` on `create`, `ask_parent`, the `reply` checks, and
  the relay of Codex's `auto_review` refusals to the direct parent.
- The Claude Code host serves `agents` calls concurrently (404). The code
  `call-cancelled` comes with it.

## 0.1.2 (compatible)

- The Claude Code and Codex hosts run children on each other's Runtime through
  `runtimes` (381).
- The notice event `request` and `AgentControl(request_notices=...)` (381).
- A Codex model mismatch at start or resume, or a `model/rerouted` notification, ends
  the child `failed` with `RUNTIME_REQUEST_FAILED` under every host, naming both models
  and the reason (381, a fix).

## 0.1.1 (compatible)

- `create` takes `preset`, `model` and `reasoning_effort`. `config.yml` gains
  `connections` and `presets`. `discover_models` and `read_connections` are new. The
  Agent document gains `preset`, `connection`, `model` and `reasoning_effort` (380).

## 0.1.0

- The first numbered version: the public interface and these version rules (379),
  around the existing `agents` tool, its CLI and MCP entries, and the independent
  Claude Code and Codex hosts. Each host ran children on its own Runtime only.
- Merged later without a bump (388, fixes): `send` with `reports_only: true` is rejected
  with `not-implemented` by agents' own backend, which used to ignore the field and
  start new work, and envelope validation errors use the coded error structure.
