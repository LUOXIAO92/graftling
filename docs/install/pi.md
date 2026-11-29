# Pi host

Run a Pi Session as the host for child Agents through a Pi extension. (See the
[README](../../README.md) for an overview.)

## Prerequisites

- [uv](https://docs.astral.sh/uv/), which provides Python 3.12 or later.
- Pi installed, with a model selected and logged in. graftling enforces no version floor;
  source alignment and real runs used Pi `1.4.0`.
- A Pi child also needs [its sandbox tools](#what-a-pi-child-needs); Claude, Codex, and
  DSH children under a Pi host do not.
- On Windows, follow the [Windows prerequisites](../windows.md#prerequisites). The Pi host
  works on Windows (seen with Pi 1.4.0 on a real host), while Pi children are refused.

## Install graftling

Install graftling once with uv as described in the [README](../../README.md#install); all
hosts share this single installation:

```sh
uv tool install --managed-python "git+https://github.com/LUOXIAO92/graftling.git"
AGENTS_PYTHON="$(uv tool dir)/graftling/bin/python"
```

`AGENTS_PYTHON` is only a shell convenience variable for the commands below; graftling
never reads it. The extension finds the installation's Python itself, making
`GRAFTLING_PYTHON` optional (see Which Python below).

## Distribution: `pi install`

The `graftling/pi/` directory in your installation is a Pi package. Install it with Pi's
own package command: Pi loads it from there and runs that installation's Python, keeping
the extension and the Python package in sync. It is not on a public market.

```sh
PI_PACKAGE="$("$AGENTS_PYTHON" -c 'import graftling.pi, pathlib; print(pathlib.Path(graftling.pi.__file__).parent)')"
pi install "$PI_PACKAGE"       # for you; add -l for this project only
```

`pi install -l` writes only to the project's `.pi/settings.json`. Pi loads that
declaration once the project is trusted (pass `--approve` to trust it for a single run).

> Walked in a sandbox using Pi 1.4.0 with an isolated `PI_CODING_AGENT_DIR` and no model
> login: running `pi install -l` on this directory from a wheel install and starting a
> Session served `<project>/.agents-control/live/pi-host`. Not yet walked: a full turn
> using the `subagents` tool after `pi install`, or `pi install` without `-l`.

## Local files: `-e` for one invocation

Nothing is installed; this loads the extension for a single run:

```sh
pi -e "$PI_PACKAGE/extension.mjs"
```

## Data root and configuration

When neither a flag nor `GRAFTLING_DATA_ROOT` is set, the data root defaults to
`<project>/.agents-control` and is created automatically when missing. `<project>` is the
Session's working directory (`ctx.cwd`), which in Pi 1.4.0 is always the directory where
`pi` was launched (Pi has no option to change it). Claude Code, Codex, and DSH hosts
share this default, so all hosts in a project share one data root while each Main Session
sees only its own children.

Setting `GRAFTLING_DATA_ROOT` to an absolute directory replaces `<project>/.agents-control`.
It is the shared variable across every host and the preferred way to choose the data root:

```sh
export GRAFTLING_DATA_ROOT=/absolute/agents-data
```

The directory is created when missing; a relative value or one that cannot be created
stops startup with a message naming the variable. Because `GRAFTLING_DATA_ROOT` chooses
only the directory, per-Runtime child settings still require `--agents-config`, which
wins when both are given.

**Pi children need more.** A Pi child is refused on the default root because the root lies
inside the readable project directory (`Pi cannot deny reading <project>/.agents-control
inside the readable <project>`). Claude, Codex, and DSH children are not refused for this
reason (only a DSH child has been shown on a real host for this case). For Pi children:

- set a data root outside the project using `GRAFTLING_DATA_ROOT` or `--agents-config`;
- install [what a Pi child needs](#what-a-pi-child-needs) (agent-sandbox, srt, node, rg).

When neither setting is given and the Session's working directory is not an existing
absolute directory, the Session receives no `subagents` tool. A data root that cannot be
created also stops startup, with messages naming `GRAFTLING_DATA_ROOT` and
`--agents-config`.

Inside a DSH-managed context (`DSH_SESSION_ID` or `DSH_AGENT_SOURCE` set), the extension
stays inert without `--agents-config`, regardless of `GRAFTLING_DATA_ROOT`. Inside a Pi
child spawned by a `subagents` host (`GRAFTLING_CONNECTION` set), it uses the owner's
connection and ignores the inherited `GRAFTLING_DATA_ROOT` instead of starting a host.

**Subagent children start nothing.** A Pi subagent child is not Main. Whenever
`PI_SUBAGENT_CHILD=1` (set by `pi-subagents`), `PI_SUBAGENT_DEPTH` is greater than 0
(set by `pi-subagent`), or the Session has no persistent Session file (`pi --no-session`,
which Pi's bundled subagent example uses), the extension starts no host, creates no data
root, and reports no error—with or without `--agents-config` and `GRAFTLING_DATA_ROOT`.
Only the Main Session that started the subagent has the `subagents` tool.

This includes launching `pi --no-session` yourself: that Session gets no `subagents` tool.
Start `pi` with a Session file (the default) to use graftling.

Pass `--agents-config <file>` to select an explicit configuration instead.

### Minimal explicit configuration

Example `/absolute/pi-host.json`:

```json
{"root": "/absolute/agents-data"}
```

Allowed keys: `root` (required, absolute), `pi`, `claude`, `codex`, and `dsh`. Any other
key stops startup.

`config.yml` for connections and presets goes in `root`; see
[Configuration](../configuration.md).

## Start it

```sh
pi                                          # data root <project>/.agents-control
GRAFTLING_DATA_ROOT=/absolute/agents-data pi   # another directory
pi --agents-config /absolute/pi-host.json   # an explicit configuration
```

Add `-e "$PI_PACKAGE/extension.mjs"` if you did not run `pi install`.

**Which Python.** When set, `GRAFTLING_PYTHON` names the Python interpreter that has
`graftling`. Otherwise, the extension looks for the Python of the installation it was
loaded from:

- first, the interpreter beside the `site-packages` holding the extension
  (`<prefix>/lib/pythonX.Y/site-packages/graftling/pi/` maps to `<prefix>/bin/pythonX.Y`,
  `python3`, `python`);
- then `python3` and `python` on `PATH`, covering editable installs from a checkout.

A candidate interpreter is accepted only when `python -I` imports `graftling` from that
same directory (requiring no network). If none matches, startup stops with a message
naming `GRAFTLING_PYTHON`.

A refused start appears as Pi's `Extension error (<path>/extension.mjs): <message>`, with
a host refusal adding one `{"error": {"code", "message"}}` line. In Pi 1.4.0, the Session
still opens and runs its prompt without the `subagents` tool.

**Turning it off.** The Pi package acts as the switch:

- `pi remove -l "$PI_PACKAGE"` for a project install (requires `--approve` in an untrusted
  project), or `pi remove "$PI_PACKAGE"` for a personal install.
- `pi --no-extensions` for a single run.
- `pi config` can disable the extension (not walked).

No environment variable disables the default host. In sandbox runs, starting Pi after
`pi remove -l --approve` or with `--no-extensions` created no `.agents-control` directory.

> Walked from a wheel install in a sandbox (Pi 1.4.0, isolated `PI_CODING_AGENT_DIR`, no
> model login), with no flag and no variable:
>
> - startup served `<project>/.agents-control/live/pi-host` using the Python it found;
> - a copy of the package lacking an interpreter gave the `GRAFTLING_PYTHON` error;
> - `--agents-config` with `GRAFTLING_PYTHON` served the configured explicit root.
>
> Not yet walked: a model turn that creates a child this way.

## See that it worked

- The model can call the `subagents` tool through the MCP server `graftling`, exposed as
  `mcp__graftling__subagents`.
- Ask it to use the `subagents` tool to create a Claude child that answers with one word. A
  message appears in the Pi Session titled
  `[subagents notice from <agent> · completed · execution <execution>]`.
- `status` then shows `last_result.notification: delivered`, with the child's answer
  still in `last_message`.

Print mode works too, though a Session without a UI delivers held notices only once a turn
has started.

## Children on other Runtimes

`create`'s `runtime` selects the driver. `claude` needs no extra setup, a `pi` child needs
its sandbox settings, and `dsh` needs a model. The sections below configure defaults for
each:

```json
{
  "root": "/absolute/agents-data",
  "claude": {"model": "claude-sonnet-5-5"},
  "dsh": {"model": "deepseek-flash", "api_key_env": "DEEPSEEK_API_KEY"},
  "codex": {
    "adapter_request": {
      "arguments": ["codex"],
      "worktree_path": "/absolute/work",
      "session_parameters": {
        "cwd": "/absolute/work",
        "model": "your-codex-model",
        "developerInstructions": "",
        "config": {
          "default_permissions": "work",
          "permissions": {
            "work": {"extends": ":workspace", "filesystem": {":workspace_roots": {".": "write"}}}
          }
        }
      }
    }
  },
  "pi": {
    "sandbox_python": "/absolute/pi-sandbox/venv/bin/python",
    "sandbox_path": "/absolute/pi-sandbox/srt/node_modules/.bin:/absolute/node/bin:/absolute/ripgrep/bin:/usr/bin:/bin:/usr/sbin:/sbin"
  }
}
```

- `claude`: accepts the keys of the
  [Claude host's `settings`](claude-code.md#minimal-configuration). Children default to read
  access. Needs Claude Code 2.1.299 or later.
- `dsh`: `model` is required. Children default to the `read-only` sandbox. Needs DSH
  0.2.0-rc.2 or later.
- `codex`: takes the JSON format read by [`graftling.codex.host --settings`](codex.md).
  Without it, a Codex `create` fails with `invalid-config`.
- `pi`: overrides the child's defaults (without it, a child inherits the parent's
  provider, model, and Pi). It also takes `sandbox_python` (a Python with `agent_sandbox`)
  and `sandbox_path` (which must reach `srt`, `node`, and `rg`; see
  [What a Pi child needs](#what-a-pi-child-needs)). Children default to
  `worktree_access: read`. The data root must sit outside the directory the Pi child works
  in, so keep `root` outside the directory you launch Pi from.

Set `model` on `create` to override the model for one child.

> Not yet walked on a real host: Codex, DSH, and Pi children under this host. Claude
> children have run on a real host.

## What a Pi child needs

On any host, a Pi child always runs in a native sandbox, so the host must provide four
tools beyond Pi itself (installing graftling does not install them):

| Needed | Where it comes from |
| --- | --- |
| A Python that can import `agent_sandbox` (setting `sandbox_python`) | `agent-sandbox` 0.1.0, commit `705d8801356e758819dfbbe4fba7022fe96475f8` of `https://github.com/anonx3247/agent-sandbox.git` |
| `srt` on the child's PATH (setting `sandbox_path`) | npm package `@anthropic-ai/sandbox-runtime` 0.0.49 |
| `node` on the child's PATH | Node.js |
| `rg` on the child's PATH | ripgrep (`srt` refuses to start without it) |

```sh
PI_SANDBOX=/absolute/pi-sandbox
python3 -m venv "$PI_SANDBOX/venv"
"$PI_SANDBOX/venv/bin/python" -m pip install \
  "git+https://github.com/anonx3247/agent-sandbox.git@705d8801356e758819dfbbe4fba7022fe96475f8"
npm --prefix "$PI_SANDBOX/srt" install --ignore-scripts --save-exact \
  @anthropic-ai/sandbox-runtime@0.0.49
```

Then point `sandbox_python` to `$PI_SANDBOX/venv/bin/python`, and set `sandbox_path` to
`$PI_SANDBOX/srt/node_modules/.bin`, the directories holding `node` and `rg`, and
`/usr/bin:/bin:/usr/sbin:/sbin` (all paths must be absolute). Configure these in your
host's Pi section: [Claude Code](claude-code.md#children-on-other-runtimes),
[Codex](codex.md#children-on-other-runtimes), [DSH](dsh.md#children-on-other-runtimes),
and this host's [`pi` section](#children-on-other-runtimes).

What happens when a dependency is missing depends on the host:

- **Claude Code and Codex hosts** validate their `runtimes.pi` entry at startup. If
  `sandbox_python` fails to run or cannot import `agent_sandbox`, or if `srt` or `node` is
  missing from the child's PATH, startup stops with `runtime-unavailable` and names the
  setting that fixes it.
- **Pi and DSH hosts** do not check these at startup. The host starts normally, and the Pi
  child's own launch fails: `create` returns `last_result.outcome: failed` with the cause
  in the error message.

`rg` is excluded from the Claude Code and Codex startup checks as well: without it, the
child itself fails on any host.

The graftling data root must also sit outside the directory the Pi child works in because
the child must not read it; see the guide for your host.

On Windows, Pi children are refused ([Windows](../windows.md#pi-is-a-host-only)).

> Not yet walked on a real host: these install commands as written. Real runs used an
> equivalent install at the same two pinned sources.

## Upgrade

1. Upgrade your uv installation as in the [README](../../README.md#install)
   (`uv tool upgrade graftling` when installed without a tag). The installation stays in
   the same directory.
2. If you used `pi install`, run it again with the same `$PI_PACKAGE` so Pi loads the new
   extension (the directory changes only if uv picks a different Python minor version).
   With `-e`, nothing else is needed.
3. Start Pi with the same configuration. Resuming the same Session binds a new host, which
   delivers any held notices.

> Not yet walked on a real host: running `pi install` over an earlier install of this
> package.

## Limits

- Notices sent to a Pi parent mid-turn wait until the end of that turn. As a result, a
  permission-request notice can arrive after the parent has already answered the request,
  costing one extra model turn (seen once during real runs).
- On `session_shutdown` (quit, reload, new, resume, or fork), the host stops every child
  within 10 seconds total. Any Agent it cannot confirm stopped is named in a
  `stop-unconfirmed` line on stderr, the host exits non-zero, and the extension's shutdown
  handler rejects with that text.
- Held notices belong to their Session; a new or forked Session does not receive them.
- `subagents` calls run sequentially on this host.
- Connections on Pi have no `base_url` support: declare the endpoint as a provider in Pi's
  own `models.json` inside that connection's home directory.
- An extension in a connection's home directory can alter a call's input after review, and
  an `mcp.json` server named `graftling` there shares the name exempted by review. That
  home is your own trust decision.
