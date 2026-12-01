# Status and limits

What has run with real Runtimes, what is covered only by automated tests, and the limits
that apply across platforms. See [Windows](windows.md) for Windows-specific status, or
the [README](../README.md) for an overview.

## What works today

**Real** means behavior observed on a real host running the actual Runtime. **Tests**
means behavior verified solely by automated tests with stand-in Runtimes—treat those
entries as untried on a real host. Running the full Runtime × Runtime matrix on real hosts
is not finished yet; everything marked **Tests** is expected to work but has not yet been
observed in a real run.

| Capability | Claude Code host | Codex host | Pi host | DSH host |
| --- | --- | --- | --- | --- |
| Attach as host | Yes, via `configuration --write`; `/agents-context` shows the binding. Real. The `graftling` marketplace plugin: Real in `claude -p` at project scope (`create`, `wait`); interactive use untried | Yes, as a headless parent executing one instruction per run (`--resume` continues it). Real | Yes, as a Pi extension. Real with `-e`; `pi install` untried | Yes, as a DSH plugin. Real with `--patch`; `dsh plugin add` untried |
| `create`, `status`, `wait`, `send`, `interrupt`, `resume`, `retire` | Yes. Real: `create`, `wait`, `send`, `resume`. Tests: `interrupt`, `retire` | Yes. Real: `create`, `wait`, `status`, `send`, `resume`. Tests: `interrupt`, `retire` | Yes. Real: `create`, `status`, `wait`, `resume`. Tests: `send`, `interrupt`, `retire` | Yes. Real: `create`, `wait`, `send`, `resume`. Tests: `interrupt`, `retire` |
| Choose the child Runtime | `claude` always; `codex`, `dsh`, and `pi` require a `runtimes` entry (otherwise `unsupported-runtime`) | `codex` always; `claude`, `dsh`, and `pi` require a `runtimes` entry (otherwise `unsupported-runtime`) | `pi` and `claude` always, `dsh` with a configured model; `codex` requires a `codex` section (otherwise `invalid-config`) | `dsh` and `claude` always; `codex` requires a `codex` section (otherwise `invalid-config`); `pi` requires a `pi` section (otherwise `unsupported-runtime`) |
| Choose model or effort per child | Yes. Real on a Codex child: model matching its default, `low` effort overriding it | Yes. Real: Claude child model and effort; DSH child effort | Yes. Real: Claude child model. Tests: effort | Yes. Real: Claude child model. Tests: effort |
| Notices to the parent, each once | Pushed into the Main Session, or attached as `main_notices` on the next result. Real: next-result form. Tests: push | Delivered as host events during the parent's turn; `--resume` delivers held notices. Real | Delivered as a message in the Pi Session, starting a turn when idle. Real: on a busy parent. Tests: on an idle parent and after resume | Delivered as a message through DSH's relay. Real: on a running Session. Tests: holding and delivery on resume |
| Relay of approval requests | One notice per request; `wait` ends early; answered via `requests` and `reply`. Tests | Same mechanism (Tests under this host; a real Codex child's refusal reached a test parent via the Python interface). Under `auto_review`, Codex decides first and only refusals or failures reach the parent | Same mechanism. Real: a Claude child's request, once (its notice can arrive after the parent has already answered) | Same mechanism. Tests |
| Review plugin | Children on all four Runtimes via a connection's `review` setting. Each adapter is Real against a test parent via the Python interface; under this host: Tests | Same as Claude Code host | Same as Claude Code host | Same as Claude Code host |
| Archive | Yes, with `save_normalized_sessions`. Tests | Yes. Real: a Codex child | Yes. Tests | Yes. Tests |
| Children on other Runtimes | Real: Codex. Tests: DSH, Pi | Real: Claude, DSH. Tests: Pi | Real: Claude. Tests: Codex, DSH | Real: Claude. Tests: Codex, Pi |
| Grandchild notices | Delivered once each to the child acting as the grandchild's parent, on any Runtime; held while that child is stopped. Tests | Same as Claude Code host | Same as Claude Code host | Same as Claude Code host |
| Host shutdown | Stops every child this process runs (up to 10 seconds total) and holds their outcomes for the next run. Real: confirmed stop. Tests: unconfirmed stop (`stop-unconfirmed` in `host.log`), and a watcher stopping a killed host's DSH child process group and reporting it in `host.log` | Same behavior, reported on stderr and in `--output`'s `stop_unconfirmed`. Real: confirmed stop. Tests: unconfirmed stop | Same behavior, reported on stderr, and the extension's shutdown handler rejects. Tests | Same behavior, reported on stderr and in DSH's logger. Tests |

The table above does not cover Windows, where Claude and Pi children are refused; see
[Windows](windows.md).

**Google Antigravity host: Tests, plus real `agy` CLI sessions on macOS.** Real `agy`
sessions verified the plugin layout, the tool name, hooks running under the process that
starts the server, tool calls, Claude children, notice delivery and the denied native
subagent. Automated tests with stand-in processes cover
generated plugin files, call association via hooks, the refusals (no hook yet, hook
run outside Antigravity or from a model tool call, Antigravity subagents, managed children
starting a host, and a second host), `main_notices` and returning notices when a call is
cancelled, the push of notices into the idle conversation with a stand-in `agentapi`
(merging, `wait` first, no push to another conversation or while stopping, and every
failure falling back to `main_notices`), the host started with no `ANTIGRAVITY_*` and no
`agentapi` (as real `agy` starts it) getting `agentapi` from a stand-in managed Sidecar or
from `register-agentapi` over its 0600 FIFO handshake and then pushing what waited, the
handshake's refusals, the Sidecar's install and removal in a temporary Antigravity
configuration directory, and no regular file holding the CSRF token, plus enforcement
that `ANTIGRAVITY_*` never reaches a child, and the
workspace plugin's standard-library registration script registering where graftling
cannot be imported. Real interactive `agy` CLI sessions on macOS ran the `SessionStart` /
`PreInvocation` guidance, the standard-sandbox `register_agentapi.py` 0600 FIFO handshake
and the idle-conversation wake-up (`agy agentapi send-message`) end to end, with no regular
file holding the CSRF token; the managed Sidecar's files were checked in a temporary
configuration directory without starting `agy`.
The 2.0 desktop app and the IDE share the CLI's plugin contract and have not been tried
([Antigravity](install/antigravity.md)).

**Google Antigravity child (`agy acp`): Tests only.** Stand-in tests cover `create`,
`models`, several turns, `send` and `resume` through `session/load`, the child's own MCP
channel and its kernel-PID check, permission requests answered by the parent or a reviewer,
`interrupt`, `retire` and the Session v5 archive, with a stand-in shaped after what a real
`agy acp` (1.5.20, macOS) answered to standalone protocol probes. No graftling-managed
Antigravity child has run on a real `agy acp`, from any host
([Antigravity as a child](install/antigravity.md#antigravity-as-a-child-agy-acp)).

A Pi child has not yet run under a real host parent. Real Pi children have run only with a
test parent through the Python interface, and `ask_parent` from a real Pi child has not
run at all.

The real runs used DSH `0.2.2-alpha.2`, Pi `1.4.0`, `codex-cli` 0.164.0, and Claude Code
2.1.312 and 2.1.314, each against the graftling build available at the time. A full
real-host pass of the current version has not been made yet—in particular, the stop code
changed in 0.2.2 and 0.2.4, after the real shutdown runs.

## Known limits

- An Antigravity child is the official `agy acp` with your own agy login, and is shown only
  by stand-in tests; agy asks the parent (or a reviewer) before every shell command and
  MCP tool call, the child's own `subagents` calls included
  ([Antigravity as a child](install/antigravity.md#antigravity-as-a-child-agy-acp)).
- An Antigravity host serves only the first conversation of its `agy` session. Because
  `agy` passes a native subagent (`invoke_subagent`) the same hook input as a top-level
  conversation—within the same process and with no parent marker—every other conversation
  in that `agy` process is denied at `PreToolUse`, including native subagents and any new
  conversation you start yourself. To start another conversation, exit `agy` and relaunch
  it in the project folder. The host binds to the first conversation whose `SessionStart` or
  `PreToolUse` reaches it with a user prompt (`agy` can fire `SessionStart` before the host
  is listening, and subagent hooks carry no prompt). A hook command run from a model's tool
  call is refused by the host only where it can read the caller's environment (macOS and
  Linux, excluding Apple platform binaries); elsewhere only the hook command itself refuses
  it, which cannot detect a tool call that removes the marker from its own environment
  first ([How a call is verified](install/antigravity.md#how-a-call-is-verified)).
- An Antigravity host pushes notices into its idle conversation with `agentapi
  send-message` only once it has `agentapi`. Real `agy` starts the server without it,
  so it comes from the managed Sidecar or from the conversation running
  `register-agentapi` once; neither has run in a real session, and the Sidecar file's
  fields and the hook output that asks the conversation are taken from the
  specification, not from Antigravity's documentation. Until then, or when a push fails,
  the notices arrive with `wait`, `status` or the next `subagents` result
  ([Notices](install/antigravity.md#notices)).
- The host runs the `agentapi` a Sidecar or a conversation's command hands it outside
  any sandbox. It refuses one inside the project, the data root or a temporary
  directory, one writable by group or others, and one handed over by a process it
  started; but a model command in any conversation of the same Antigravity process can
  register by leaving out its conversation id, and any unsandboxed process of your user
  can read the handshake's 0600 FIFOs while a request passes. The Sidecar does not
  replace values that went stale while the host lives; running `register-agentapi`
  does. With a data root outside the workspace and `/tmp`, the sandbox may refuse the
  handshake ([Limits of the handshake](install/antigravity.md#limits-of-the-handshake)).
- `workspace` on `create` narrows a child to a directory inside the caller's own, not a
  standalone sandbox; confinement depends on each Runtime's own sandbox following the
  working directory ([`PUBLIC_API.md`](../PUBLIC_API.md) section 2).
- Native Sessions are not interchangeable between Runtimes: a child continues only on the
  Runtime it started on.
- Environment filtering limits a child's environment to its own credential, but does not
  prevent a model from reading files it can reach on disk
  ([What a child's environment holds](configuration.md#what-a-childs-environment-holds)).
- Host-specific limits are listed at the end of each guide:
  [Claude Code](install/claude-code.md#limits), [Codex](install/codex.md#limits),
  [Pi](install/pi.md#limits), and [DSH](install/dsh.md#limits).
- Windows-specific limits are in [Windows](windows.md#known-limits).
