# Windows

graftling runs on native Windows. All real runs used Windows Server 2022 x64; other
Windows versions have not been tried. (See the [README](../README.md) for an overview.)

| Runtime | As host on Windows | As child on Windows |
| --- | --- | --- |
| Claude Code | Yes, with `configuration --write` only (the marketplace plugin is not supported) | No: `create` fails with `unsupported-runtime` because Claude Code has no OS sandbox on Windows |
| Codex | Yes, via `graftling.codex.host` | Yes |
| Pi | Yes, via the Pi extension | No: `create` fails with `unsupported-runtime` because Pi children run only inside `srt`, whose Windows support is still alpha |
| DSH | Yes, via the DSH plugin | Yes |
| Google Antigravity | Not tried ([Antigravity](install/antigravity.md#windows)) | Not tried: only the command line for an `agy.cmd` launcher is checked, under an emulation of Windows on macOS |

Observed on a real Windows host: Claude Code (2.1.314), Pi (1.4.0), and DSH (0.2.2-rc.5)
hosts each created and received replies from a DSH child; the Claude Code host refused a
Claude child and the Pi host refused a Pi child; and a Codex parent host created a Codex
child through its MCP tool, and that child's tools ran, stopped, and were taken over
(Codex 0.172.0).
Other host-and-child pairs have not run with real Runtimes on Windows.

## Prerequisites

- **Developer Mode** (Settings > System > For developers), or administrator rights. Every
  Runtime's Trace entry is a symbolic link to its native Session file; where the Windows
  account cannot create symlinks, starting the Runtime fails with `runtime-unavailable`:
  `"<Runtime> needs symbolic links, which this Windows account cannot create. Turn on
  Windows Developer Mode (Settings > System > For developers) and start again."`
- **uv**, with graftling installed using the `uv tool install --managed-python` command in
  the [README](../README.md#install). Real runs ran that command from PowerShell using uv's
  own CPython. On Windows, the installation's Python executable is `Scripts\python.exe`
  under `<uv tool dir>\graftling` (not `bin/python`); use that path wherever these guides
  refer to `$AGENTS_PYTHON`. The POSIX shell lines in the guides have not been walked
  verbatim on Windows.
- **Git for Windows.** Real runs had Git for Windows 2.47.1 installed. Claude Code's
  setup recommends it for its shell, and Pi runs its tools in Git Bash or PowerShell (per
  their documentation). Running without it has not been tried.
- **Node.js** for Pi and DSH, which are npm packages (DSH 0.2.2-rc.5 declares Node 24.9
  or later). Real runs used Node 24.22.3 with `npm install -g`, which skipped the global
  packages' install scripts (`npm warn install-scripts`). `pnpm`, invoked by
  `dsh plugin add`, then needed its own skipped `node install.js` run inside its package
  directory before responding, whereas DSH ran without its skipped scripts. Observed on one
  host with pnpm 12.21.0, Pi 1.4.0, and DSH 0.2.2-rc.5; other npm versions and settings
  have not been tried.
- **An interactive logon session.** Codex's tools fail under a non-interactive logon, such
  as an OpenSSH session ([below](#codex-needs-an-interactive-logon)). Real Claude Code,
  Pi, and DSH runs also used an interactive console session; other logon types have not been
  tried with them.

## Per host

- **Claude Code:** generate the plugin files
  ([guide](install/claude-code.md#generate-the-plugin-files)) and accept Claude Code's
  folder trust prompt for the project, which print mode requires as well
  ([Start it](install/claude-code.md#start-it)). Do not use the marketplace plugin
  ([below](#claude-code-hosts-only-through-generated-plugin-files)).
- **Codex:** call graftling only through its MCP tool inside Codex
  ([below](#codex-sandboxed-commands-cannot-reach-the-host)).
- **Pi:** the Pi extension works as a host; Pi children are refused.
- **DSH:** with `--patch`, reference the plugin using a `file:` URL
  ([guide](install/dsh.md#local-files---patch-for-one-invocation)). On Windows, the plugin
  launches the venv's base interpreter directly
  ([Which Python](install/dsh.md#which-python-the-plugin-runs)).
- **Every host:** invoke graftling through its MCP tool. A command executed via a
  Runtime's shell tool is refused ([below](#a-runtimes-shell-tool-cannot-call-graftling)).

## Known limits

### The owner connection is a named pipe

On Windows, the owner connection is a named pipe that only the host's own user account can
open, and a caller connects only to a pipe owned by its own account—so as on POSIX, other
local users can neither reach a host nor impersonate one. Which process may send a request
is determined by its parent-process chain (and, for a Runtime the host launched, by the
Runtime's process tree). Against a deliberately hostile process under the same user, this
check is weaker on Windows than on POSIX: Windows allows such a process to spawn a child
with any openable process set as its parent, and that child joins the parent's job as
well. A Runtime whose sandbox blocks commands from opening other processes closes this
gap; an unsandboxed Runtime does not.

### Codex: sandboxed commands cannot reach the host

A command run inside Codex's Windows sandbox—from either a Codex child or a Codex parent
host tool—cannot reach the owner connection. The named pipe rejects it with WinError 5,
failing with `operation-failed` 'The mapped Session owner did not acknowledge the
operation: [WinError 5] Access is denied.'. Because this error happens in the caller's own
pipe exchange, the host never sees the request. Inside Codex on Windows, use graftling
only through its MCP tools: Codex launches the MCP server outside its tool sandbox, so
creating a child through MCP succeeded where shell commands failed. Calling `subagents`
from a command line works on macOS and Linux, but not inside Codex's Windows sandbox.
Observed with a Codex parent host's tool and `[windows] sandbox = "unelevated"`; other
sandbox modes were not tried. By inference, the pipe's access check rejects Codex's
restricted sandbox token.

### Codex needs an interactive logon

Codex's tool sandbox requires an interactive logon session. Under a non-interactive logon,
such as an OpenSSH session, Codex tool processes fail during initialization (exit code
-1073741502, 0xC0000142) with or without graftling; in an interactive console session, the
same tools run. Observed on Windows Server 2022 with Codex 0.172.0 and
`[windows] sandbox = "unelevated"`; other sandbox modes, Remote Desktop sessions, and other
versions were not compared. By inference, the restricted sandbox token fails in a
non-interactive session's window station or desktop.

### Pi is a host only

Pi works as a host on Windows, not as a child: creating a Pi child fails with
`unsupported-runtime` because Pi children run only inside `srt`, whose Windows support is
still alpha.

### Claude Code hosts only through generated plugin files

Claude Code hosts work on Windows only through `configuration --write`, and Claude children
fail with `unsupported-runtime` because Claude Code has no OS sandbox on native Windows
(graftling runs Claude children only inside one). The marketplace plugin is unsupported on
Windows: Claude Code 2.1.314 fails its server before its `sh` launcher runs, with or
without `sh` on `PATH`. At session start, the plugin reports this and points to
`configuration --write`—in the transcript (as a `ui_log` event in print mode), in
`/agents-context`, and as a line in `host.log`
([`PUBLIC_API.md`](../PUBLIC_API.md) section 1.1).

### A Runtime's shell tool cannot call graftling

A command run by a Runtime's shell tool cannot call graftling; use the MCP tool, which the
Runtime starts directly. From Pi's bash tool, `subagents` failed with `authority-denied`.
Under Claude Code, running the plugin's context step from a Bash tool script failed with a
message stating that it was spawned by a child process under that Claude Code session (with
its pid) rather than by Claude Code itself, and `subagents` there failed with
`authority-denied`. Observed on Claude Code 2.1.314 and Pi 1.4.0; a DSH shell tool was not
tried. A same-user process forging its parent is the weaker case noted in
[The owner connection is a named pipe](#the-owner-connection-is-a-named-pipe).
