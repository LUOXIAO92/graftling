# Windows

graftling runs on native Windows. The real runs used Windows Server 2022 x64; other
Windows versions have not been tried. Back to the [README](../README.md).

| Runtime | As host on Windows | As child on Windows |
| --- | --- | --- |
| Claude Code | Yes, with `configuration --write` only. The marketplace plugin is not supported | No: `create` fails with `unsupported-runtime`, because Claude Code has no OS sandbox there |
| Codex | Yes, `graftling.codex.host` | Yes |
| Pi | Yes, the Pi extension | No: `create` fails with `unsupported-runtime`, because a Pi child runs only inside `srt`, whose Windows support is still alpha |
| DSH | Yes, the DSH plugin | Yes |
| Google Antigravity | Not tried ([Antigravity](install/antigravity.md#windows)) | Never |

Seen on a real Windows host: the Claude Code (2.1.314), Pi (1.4.0) and DSH (0.2.2-rc.5)
hosts each created a DSH child that answered, the Claude Code host refused a Claude child
and the Pi host a Pi child; a Codex parent host created a Codex child through its MCP
tool, and a Codex child's tools ran, stopped and were taken over (Codex 0.172.0). Other
host and child pairs have not run with real Runtimes on Windows.

## Prerequisites

- **Developer Mode** (Settings > System > For developers), or administrator rights.
  Every Runtime's Trace entry is a symbolic link to its native Session file. Where the
  account cannot create one, starting the Runtime fails with `runtime-unavailable`:
  "<Runtime> needs symbolic links, which this Windows account cannot create. Turn on
  Windows Developer Mode (Settings > System > For developers) and start again."
- **uv**, and graftling installed with the `uv tool install --managed-python` command of
  the [README](../README.md#install). The real runs used that command from PowerShell, on
  uv's own CPython. On Windows the installation's Python is `Scripts\python.exe` under
  `<uv tool dir>\graftling`, not `bin/python`; use that path wherever the guides write
  `$AGENTS_PYTHON`. The guides' shell lines are POSIX and have not been walked as written
  on Windows.
- **Git for Windows.** The real runs had Git for Windows 2.47.1 installed. Claude Code's
  setup recommends it for its shell, and Pi runs its tools in Git Bash or PowerShell
  (their own documentation). Running without it has not been tried.
- **Node.js** for Pi and DSH, which are npm packages; DSH 0.2.2-rc.5 declares Node 24.9 or
  later. The real runs used Node 24.22.3 and `npm install -g`, and that npm skipped the
  install scripts of the global packages (`npm warn install-scripts`). pnpm, which
  `dsh plugin add` runs, then needed its own skipped script, `node install.js` in its
  package directory, before it answered; DSH ran without its skipped scripts. Seen on one
  host with pnpm 12.21.0, Pi 1.4.0 and DSH 0.2.2-rc.5; other npm versions and settings have
  not been tried.
- **An interactive logon session.** Codex's tools fail under a non-interactive logon, such
  as an OpenSSH session ([below](#codex-needs-an-interactive-logon)). The real Claude Code,
  Pi and DSH runs were also made in an interactive console session; other logons have not
  been tried with them.

## Per host

- **Claude Code:** generate the plugin files
  ([guide](install/claude-code.md#generate-the-plugin-files)) and accept Claude Code's
  folder trust for the project, which print mode needs too
  ([Start it](install/claude-code.md#start-it)). Do not use the marketplace plugin
  ([below](#claude-code-hosts-only-through-generated-plugin-files)).
- **Codex:** use graftling only through its MCP tool inside Codex
  ([below](#codex-sandboxed-commands-cannot-reach-the-host)).
- **Pi:** the Pi extension works as a host; Pi children are refused.
- **DSH:** with `--patch`, the patch names the plugin by a `file:` URL
  ([guide](install/dsh.md#local-files---patch-for-one-invocation)). On Windows the plugin
  starts the venv's base interpreter directly
  ([Which Python](install/dsh.md#which-python-the-plugin-runs)).
- **Every host:** call graftling through its MCP tool. A command run by a Runtime's shell
  tool is refused ([below](#a-runtimes-shell-tool-cannot-call-graftling)).

## Known limits

### The owner connection is a named pipe

On Windows the owner connection is a named pipe that only the host's own user account can
open, and a caller sends a request only to a pipe its own account owns, so other local
users can neither reach a host nor pose as one, as on POSIX. Which process may send a
request is decided by its parent-process chain (and, for a Runtime the host started, by
the Runtime's process tree), and on Windows that check is weaker than on POSIX against a
deliberately hostile process of the same user: Windows lets such a process start a child
that names any process it can open as the child's parent, and the child then also joins
that parent's job. A Runtime whose sandbox stops its commands from opening other processes
closes this gap; a Runtime without a sandbox does not.

### Codex: sandboxed commands cannot reach the host

A command that a Codex child's or Codex parent host's tool runs inside Codex's Windows
sandbox cannot reach the owner connection: the named pipe refuses it with WinError 5, and
the call fails with `operation-failed` 'The mapped Session owner did not acknowledge the
operation: [WinError 5] Access is denied.'. The error is raised in the caller's own
exchange with the pipe, so the host never sees the request. Inside Codex on Windows, use
graftling only through its MCP tools: Codex starts the MCP server outside its tool
sandbox, and creating a child through it worked where the command was refused. Calling
graftling from a command line, for example the `subagents` command, works on macOS and
Linux but not inside Codex's Windows sandbox. Seen with a Codex parent host's tool and
`[windows] sandbox = "unelevated"`; other sandbox modes were not tried. That the pipe's
access check denies Codex's restricted sandbox token is an inference.

### Codex needs an interactive logon

Codex's tool sandbox needs an interactive logon session. Under a non-interactive logon,
for example a session opened over OpenSSH, the tool processes Codex starts fail during
initialization (exit code -1073741502, 0xC0000142), with or without graftling; in an
interactive console session the same tools run. Observed on Windows Server 2022 with Codex
0.172.0 and `[windows] sandbox = "unelevated"`; the comparison was not made in other
sandbox modes, in Remote Desktop sessions or with other versions. That the restricted
sandbox token fails in the non-interactive session's window station or desktop is an
inference.

### Pi is a host only

Pi works as a host but not as a child: creating a Pi child fails with
`unsupported-runtime`, because a Pi child runs only inside `srt`, whose Windows support is
still alpha.

### Claude Code hosts only through generated plugin files

Claude Code hosts only through `configuration --write`, and a Claude child fails with
`unsupported-runtime`: Claude Code has no OS sandbox on native Windows, and graftling runs
Claude children only inside one. The marketplace plugin is not supported there: Claude
Code 2.1.314 fails its server before its `sh` launcher runs, with and without an `sh` on
`PATH`. At session start the plugin says so and names `configuration --write`: in the
transcript (in print mode a `ui_log` event), in `/agents-context` and as a line in
`host.log` ([`PUBLIC_API.md`](../PUBLIC_API.md) section 1.1).

### A Runtime's shell tool cannot call graftling

A command run by a Runtime's shell tool cannot call graftling; use the MCP tool, which the
Runtime starts itself. From Pi's bash tool the `subagents` command was refused with
`authority-denied`. Under Claude Code, the plugin's context step run from a Bash tool
script was refused, with a message saying that it was not started by Claude Code itself
but by a process under that Claude Code session, with its pid; the `subagents` command
there was refused with `authority-denied`. Seen with Claude Code 2.1.314 and Pi 1.4.0; a
DSH tool was not tried. A same-user process that forges its parent is the weaker case in
[The owner connection is a named pipe](#the-owner-connection-is-a-named-pipe).
