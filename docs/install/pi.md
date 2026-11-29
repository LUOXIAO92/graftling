# Pi host

This makes a Pi Session the host of its child Agents, through a Pi extension. Back to
the [README](../../README.md).

## Prerequisites

- [uv](https://docs.astral.sh/uv/). It provides Python 3.12 or later.
- Pi, installed, with a model selected and logged in. There is no version floor in
  graftling; the sources and real runs are Pi `1.4.0`.
- A Pi child also needs [its sandbox tools](#what-a-pi-child-needs). A Claude, Codex or
  DSH child of a Pi host does not.
- On Windows, the [Windows prerequisites](../windows.md#prerequisites). There the Pi host
  works, with Pi 1.4.0 on a real host, and a Pi child is refused.

## Install graftling

Once, with uv, as in the [README](../../README.md#install). Every host uses this one
installation:

```sh
uv tool install --managed-python "git+https://github.com/LUOXIAO92/graftling.git"
AGENTS_PYTHON="$(uv tool dir)/graftling/bin/python"
```

`AGENTS_PYTHON` is only a shell variable for the commands below; graftling never reads
it. The extension finds the installation's Python itself; `GRAFTLING_PYTHON` is
optional (see Which Python below).

## Distribution: `pi install`

The directory `graftling/pi/` of the one installation is a Pi package. Install it with
Pi's own command. Pi loads it from there, and the extension runs that installation's
Python, so the extension and the Python package are always the same graftling. It is
not on a public market.

```sh
PI_PACKAGE="$("$AGENTS_PYTHON" -c 'import graftling.pi, pathlib; print(pathlib.Path(graftling.pi.__file__).parent)')"
pi install "$PI_PACKAGE"       # for you; add -l for this project only
```

`pi install -l` writes only the project's `.pi/settings.json`. Pi loads that
declaration once the project is trusted (`--approve` trusts it for one run).

> Walked in a sandbox with an isolated `PI_CODING_AGENT_DIR` and no model login (Pi 1.4.0):
> `pi install -l` of this directory from a wheel install, then a Session start. The
> start served `<project>/.agents-control/live/pi-host`. Not yet walked: a full turn
> with the `subagents` tool after `pi install`, and `pi install` without `-l`.

## Local files: `-e` for one invocation

Nothing is installed; the extension loads for this one run:

```sh
pi -e "$PI_PACKAGE/extension.mjs"
```

## Data root and configuration

With no flag and no `GRAFTLING_DATA_ROOT`, the data root is
`<project>/.agents-control`. It is created when
missing. The project is the Session's working directory (`ctx.cwd`). In Pi 1.4.0
that is the directory `pi` starts in, because Pi has no option to set it. This is
the default of the Claude Code, Codex and DSH hosts too, so the hosts share one data
root and each Main sees only its own children.

`GRAFTLING_DATA_ROOT`, an absolute directory, replaces `<project>/.agents-control`.
It is the one variable that chooses the data root of every host, and the preferred
way to choose it:

```sh
export GRAFTLING_DATA_ROOT=/absolute/agents-data
```

It is created when missing; a relative value, or one that cannot be created, stops
the start with a message naming the variable. It chooses only the directory:
per-Runtime settings still need `--agents-config`, which wins when both are given.

**Pi children need more.** A Pi child is refused on the default root, because
the root lies inside the project the child may read (`Pi cannot deny reading
<project>/.agents-control inside the readable <project>`). Claude, Codex and DSH
children are not refused for this reason (only a DSH child has been shown on a real
host). For Pi children:

- give a data root outside the project with `GRAFTLING_DATA_ROOT` or `--agents-config`;
- install [what a Pi child needs](#what-a-pi-child-needs)
  (agent-sandbox, srt, node, rg).

A Session whose working directory is not an absolute, existing directory gets no
`subagents` tool when neither is given. A data root that cannot be created stops the
start too. The messages name `GRAFTLING_DATA_ROOT` and `--agents-config`.

Inside a DSH-managed context (`DSH_SESSION_ID` or `DSH_AGENT_SOURCE` set), the
extension stays inert without the flag, whatever `GRAFTLING_DATA_ROOT` says. In a Pi
child of a subagents host (`GRAFTLING_CONNECTION` set), it uses the owner's connection;
the inherited `GRAFTLING_DATA_ROOT` starts no host there.

**Subagent children start nothing.** A Pi subagent child is not Main. When
`PI_SUBAGENT_CHILD=1` (set by `pi-subagents`), `PI_SUBAGENT_DEPTH` is greater than 0
(set by `pi-subagent`), or the Session has no persistent Session file (`pi
--no-session`, which Pi's bundled subagent example runs), the extension starts no
host, creates no data root and reports no error, with or without `--agents-config` and
`GRAFTLING_DATA_ROOT`. Only the Main Session that started the subagent has the `subagents`
tool.

This includes your own `pi --no-session`: that Session gets no `subagents` tool. Start
`pi` with a Session file (the default) to use graftling.

`--agents-config <file>` selects an explicit configuration instead.

### Minimal explicit configuration

`/absolute/pi-host.json`:

```json
{"root": "/absolute/agents-data"}
```

Allowed keys: `root` (required, absolute), `pi`, `claude`, `codex` and `dsh`. Any other
key stops the start.

`config.yml` for connections and presets goes in `root`. See
[Configuration](../configuration.md).

## Start it

```sh
pi                                          # data root <project>/.agents-control
GRAFTLING_DATA_ROOT=/absolute/agents-data pi   # another directory
pi --agents-config /absolute/pi-host.json   # an explicit configuration
```

Add `-e "$PI_PACKAGE/extension.mjs"` if you did not `pi install`.

**Which Python.** `GRAFTLING_PYTHON`, when set, names the Python that has
`graftling`. Without it the extension looks for the Python of the installation it
was loaded from:

- the interpreter beside the site-packages holding the extension
  (`<prefix>/lib/pythonX.Y/site-packages/graftling/pi/` gives `<prefix>/bin/pythonX.Y`,
  `python3`, `python`);
- then `python3` and `python` on `PATH`, which covers an editable install from a
  checkout.

A candidate is used only when `python -I` imports `graftling` from that same
directory. This needs no network. If none does, the start stops with a message
naming `GRAFTLING_PYTHON`.

A refused start shows as Pi's `Extension error (<path>/extension.mjs): <message>`. A
host refusal adds one `{"error": {"code", "message"}}` line. In Pi 1.4.0 the Session
still starts and runs its prompt, without the `subagents` tool.

**Turning it off.** The package is the switch:

- `pi remove -l "$PI_PACKAGE"` for a project install. It needs `--approve` in a
  project that is not trusted. Use `pi remove "$PI_PACKAGE"` for a personal install.
- `pi --no-extensions` for one run.
- `pi config` can disable the extension (not walked).

No variable turns the default off. In a sandbox, a start after
`pi remove -l --approve`, and a start with `--no-extensions`, created no
`.agents-control`.

> Walked from a wheel install in a sandbox (Pi 1.4.0, isolated `PI_CODING_AGENT_DIR`,
> no model login), with no flag and no variable:
>
> - the start served `<project>/.agents-control/live/pi-host` with the Python it found;
> - a copy of the package with no interpreter gave the `GRAFTLING_PYTHON` message;
> - `--agents-config` with `GRAFTLING_PYTHON` served the explicit root.
>
> Not yet walked: a model turn that creates a child this way.

## See that it worked

- The model can call the `subagents` tool, through the MCP server `graftling`: it sees
  `mcp__graftling__subagents`.
- Ask it to use the `subagents` tool to create a Claude child that answers one word. A message
  appears in the Pi Session titled `[subagents notice from <agent> · completed · execution <execution>]`.
- `status` then shows `last_result.notification: delivered`, with the child's answer
  still in `last_message`.

Print mode works too, but a Session with no UI delivers held notices only once a turn
has started.

## Children on other Runtimes

`create`'s `runtime` selects the driver. `claude` needs nothing more. A `pi` child
needs its sandbox settings, and `dsh` a model. The sections below set defaults for each:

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

- `claude`: the keys of the [Claude host's `settings`](claude-code.md#minimal-configuration).
  Children default to read access. Needs Claude Code 2.1.299 or later.
- `dsh`: `model` is required. Children default to the `read-only` sandbox. Needs DSH
  0.2.0-rc.2 or later.
- `codex`: the document [`graftling.codex.host --settings`](codex.md) reads. Without
  it a Codex `create` fails with `invalid-config`.
- `pi`: overrides of the child's defaults. Without it a child inherits the parent's
  provider, model and Pi. It also takes `sandbox_python`, the Python that has
  `agent_sandbox`, and `sandbox_path`, which must reach `srt` and `node`, and `rg`
  ([What a Pi child needs](#what-a-pi-child-needs)). Children default to
  `worktree_access: read`. The data root must lie outside the directory the Pi child
  works in, so keep `root` outside the directory you start Pi from.

Set a model at `create` to choose another one for one child.

> Not yet walked on a real host: Codex, DSH and Pi children of this host. Claude children
> have run on a real host.

## What a Pi child needs

A Pi child, on any host, always runs in a native sandbox, so its host must reach four
things beyond Pi. Installing graftling does not install them:

| Needed | Where it comes from |
| --- | --- |
| A Python that can import `agent_sandbox` (setting `sandbox_python`) | `agent-sandbox` 0.1.0, commit `705d8801356e758819dfbbe4fba7022fe96475f8` of `https://github.com/anonx3247/agent-sandbox.git` |
| `srt` on the child's PATH (setting `sandbox_path`) | npm package `@anthropic-ai/sandbox-runtime` 0.0.49 |
| `node` on the child's PATH | Node.js |
| `rg` on the child's PATH | ripgrep. `srt` does not start without it |

```sh
PI_SANDBOX=/absolute/pi-sandbox
python3 -m venv "$PI_SANDBOX/venv"
"$PI_SANDBOX/venv/bin/python" -m pip install \
  "git+https://github.com/anonx3247/agent-sandbox.git@705d8801356e758819dfbbe4fba7022fe96475f8"
npm --prefix "$PI_SANDBOX/srt" install --ignore-scripts --save-exact \
  @anthropic-ai/sandbox-runtime@0.0.49
```

Then set `sandbox_python` to `$PI_SANDBOX/venv/bin/python`, and `sandbox_path` to
`$PI_SANDBOX/srt/node_modules/.bin`, the directories holding `node` and `rg`, and
`/usr/bin:/bin:/usr/sbin:/sbin`. All values are absolute. Each host takes them in its own
Pi entry: [Claude Code](claude-code.md#children-on-other-runtimes),
[Codex](codex.md#children-on-other-runtimes), [DSH](dsh.md#children-on-other-runtimes) and
this host's [`pi` section](#children-on-other-runtimes).

What happens when one of these is missing depends on the host:

- **Claude Code and Codex hosts** check their `runtimes.pi` entry when they start. A
  `sandbox_python` that does not run or cannot import `agent_sandbox`, or `srt` or `node`
  not on the child's PATH, stops the start with `runtime-unavailable`, and the message
  names the setting that fixes it.
- **Pi and DSH hosts** do not check these when they start. The host starts, and the Pi
  child's own start fails: `create` returns a failed result with
  `last_result.outcome: failed`, and the error message holds the cause.

`rg` is outside the Claude Code and Codex check too: without it the child itself fails,
on any host.

The graftling data root must also lie outside the directory the Pi child works in,
because the child must not read it. See the guide for your host.

On Windows a Pi child is refused ([Windows](../windows.md#pi-is-a-host-only)).

> Not yet walked on a real host: these install commands as written. The real runs
> used an equivalent install at the same two pinned sources.

## Upgrade

1. Upgrade the uv installation as in the [README](../../README.md#install)
   (`uv tool upgrade graftling` when installed without a tag). The
   installation stays in the same directory.
2. If you used `pi install`, run it again with the same `$PI_PACKAGE`, so Pi loads the new
   extension (the directory changes only when uv picks another Python minor version).
   With `-e` there is nothing else to do.
3. Start Pi with the same configuration. Resuming the same Session binds a new host,
   which delivers what was held.

> Not yet walked on a real host: `pi install` over an earlier install of this package.

## Limits

- A notice to a Pi parent that is mid-turn is taken at the end of that turn. A
  permission-request notice can therefore arrive after the parent has answered the
  request, and then costs one more model turn. The real run saw this once.
- On `session_shutdown` (quit, reload, new, resume or fork), the host stops every child
  within 10 seconds in total. An Agent it cannot confirm stopped is named in a
  `stop-unconfirmed` line on stderr, the host exits non-zero, and the extension's
  shutdown handler rejects with that text.
- Held notices belong to their Session: a new or forked Session does not get them.
- `subagents` calls run one at a time on this host.
- A connection without `base_url` support on Pi: declare the endpoint as a provider in
  Pi's own `models.json` in that connection's home.
- An extension in a connection's home can change a call's input after review, and a
  `mcp.json` server named `graftling` there gets the name the review exempts. That home is
  your own trust decision.
