# Status and limits

What has run with real Runtimes, what only tests show, and the limits that apply on every
platform. Windows has [its own page](windows.md). Back to the [README](../README.md).

## What works today

**Real** means seen on a real host with the real Runtime. **Tests** means shown only by
automated tests with stand-in Runtimes, so treat it as untried on a real host. A real run
of the whole Runtime × Runtime matrix is not finished yet. Everything marked Tests is
expected to work and has not been seen to.

| Capability | Claude Code host | Codex host | Pi host | DSH host |
| --- | --- | --- | --- | --- |
| Attach as host | Yes, with `configuration --write`. `/agents-context` shows the binding. Real. The marketplace plugin `graftling`: real in `claude -p` at project scope (`create`, `wait`); interactive use untried | Yes, a headless parent that runs one instruction per invocation; `--resume` continues it. Real | Yes, as a Pi extension. Real with `-e`; `pi install` untried | Yes, as a DSH plugin. Real with `--patch`; `dsh plugin add` untried |
| `create`, `status`, `wait`, `send`, `interrupt`, `resume`, `retire` | Yes. Real: `create`, `wait`, `send`, `resume`. Tests: `interrupt`, `retire` | Yes. Real: `create`, `wait`, `status`, `send`, `resume`. Tests: `interrupt`, `retire` | Yes. Real: `create`, `status`, `wait`, `resume`. Tests: `send`, `interrupt`, `retire` | Yes. Real: `create`, `wait`, `send`, `resume`. Tests: `interrupt`, `retire` |
| Choose the child Runtime | `claude` always. `codex`, `dsh`, `pi` with a `runtimes` entry, else `unsupported-runtime` | `codex` always. `claude`, `dsh`, `pi` with a `runtimes` entry, else `unsupported-runtime` | `pi`, `claude` always, `dsh` with a model. `codex` needs a `codex` section, else `invalid-config` | `dsh`, `claude` always. `codex` needs a `codex` section, else `invalid-config`; `pi` needs a `pi` section, else `unsupported-runtime` |
| Choose model or effort per child | Yes. Real on a Codex child: model equal to its default, effort `low` different from it | Yes. Real: a Claude child's model and effort, a DSH child's effort | Yes. Real: a Claude child's model. Tests: effort | Yes. Real: a Claude child's model. Tests: effort |
| Notices to the parent, each once | Pushed into the Main Session, or attached as `main_notices` to the next result. Real: the next-result form. Tests: the push | Host events during the parent's turn; `--resume` delivers what was held. Real | A message in the Pi Session, starting a turn when idle. Real: on a busy parent. Tests: on an idle parent, after a resume | A message through DSH's relay. Real: on a running Session. Tests: holding and delivery on resume |
| Relay of approval requests | One notice per request; `wait` ends early; `requests` and `reply`. Tests | The same. Tests under this host; a real Codex child's refusal reached a test parent through the Python interface. Under `auto_review` Codex decides first and only refusals and failures reach the parent | The same. Real: a Claude child's request, once. Its notice can arrive after the parent has already answered | The same. Tests |
| Review plugin | Children on all four Runtimes, through a connection's `review`. Each adapter is real with a test parent through the Python interface. Tests: under this host | As Claude Code host | As Claude Code host | As Claude Code host |
| Archive | Yes, with `save_normalized_sessions`. Tests | Yes. Real: a Codex child | Yes. Tests | Yes. Tests |
| Children on other Runtimes | Real: Codex. Tests: DSH, Pi | Real: Claude, DSH. Tests: Pi | Real: Claude. Tests: Codex, DSH | Real: Claude. Tests: Codex, Pi |
| Grandchild notices | Go to the child that is the grandchild's parent, on any Runtime, once each; held while it is stopped. Tests | As Claude Code host | As Claude Code host | As Claude Code host |
| Host shutdown | Stops every child this process runs, up to 10 seconds in total. Their ends are held for the next run. Real: a confirmed stop. Tests: an unconfirmed one, reported as `stop-unconfirmed` in `host.log`; a killed host's DSH child, whose process group a watcher stops and reports in `host.log` | The same, reported on stderr and in `stop_unconfirmed` in `--output`. Real: a confirmed stop. Tests: an unconfirmed one | The same, reported on stderr, and the extension's shutdown handler rejects. Tests | The same, reported on stderr and in DSH's logger. Tests |

The table does not cover Windows. There, Claude and Pi children are refused; see
[Windows](windows.md).

**Google Antigravity host: Tests, plus real `agy` CLI sessions on macOS.** Real `agy`
sessions confirmed the plugin layout, the tool name and that the hooks run under the
process that starts the server, and served calls, Claude children, notices, the refused
`antigravity` child and the denied native subagent. Stand-in processes in place of
Antigravity show the generated plugin files, each call's association through the plugin's
hooks, the refusals (no hook yet, a hook run outside Antigravity's own process or from a
model's tool call, an Antigravity subagent, a managed child starting the host, a second
host), `main_notices` and its return when a call is cancelled, and that `antigravity` is
never a child and `ANTIGRAVITY_*` never reaches one. The 2.0 desktop app and the IDE share
the CLI's plugin contract and have not been tried
([Antigravity](install/antigravity.md)).

A Pi child has not yet run under a real host parent. Real Pi children have only run with a
test parent through the Python interface. `ask_parent` from a real Pi child has not run at
all.

The real runs used DSH `0.2.2-alpha.2`, Pi `1.4.0`, `codex-cli` 0.164.0 and Claude Code
2.1.312 and 2.1.314, each on the graftling code of its time. A real run of this version as
a whole has not been made yet. In particular the stop code changed in 0.2.2 and 0.2.4,
after the real shutdown runs.

## Known limits

- Google Antigravity is a host only. `antigravity` as a child Runtime is refused
  everywhere, and graftling never starts Antigravity in any way
  ([Refusals](install/antigravity.md#refusals)).
- An Antigravity host serves only the first conversation of its agy session. agy gives a
  native subagent (`invoke_subagent`) the same hook input as a top-level conversation,
  with no parent marker and in the same process. So every other conversation in that agy
  process is denied at `PreToolUse`: a subagent, and also a new conversation of your own
  (for example after starting a fresh conversation inside agy). Remedy: exit agy and start
  it again in the project folder. The host serves the first conversation whose
  `SessionStart` or `PreToolUse` reached it with the user's prompt. agy can run
  `SessionStart` before the host listens, and a subagent's hooks carry no prompt. A hook
  command run from a model's tool call is refused by the host only where it can read the
  caller's environment (macOS, Linux, and not an Apple platform binary); elsewhere only the
  hook command itself refuses it, and a tool call that removes the marker from its own
  environment before running the hook is not detected there
  ([How a call is verified](install/antigravity.md#how-a-call-is-verified)).
- `workspace` on `create` narrows a child to a directory inside the caller's own. It is
  not a sandbox by itself; each Runtime confines the child only as far as its own sandbox
  follows the working directory ([`PUBLIC_API.md`](../PUBLIC_API.md) section 2).
- Native Sessions are not interchangeable between Runtimes. A child continues only on the
  Runtime it started on.
- A child's environment holds only its own credential, but that rule is not a guard
  against a model reading what it can reach
  ([What a child's environment holds](configuration.md#what-a-childs-environment-holds)).
- Each host has limits of its own, listed at the end of its guide:
  [Claude Code](install/claude-code.md#limits), [Codex](install/codex.md#limits),
  [Pi](install/pi.md#limits), [DSH](install/dsh.md#limits).
- Windows has further limits: [Windows](windows.md#known-limits).
