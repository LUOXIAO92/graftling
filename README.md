# Graftling

**Runtime-Agnostic Hierarchical Multi-Agent Orchestration**

Graftling lets the main Agent of Claude Code, Codex, Pi, DeepSeek Harness (DSH) or
Google Antigravity start and control child Agents through one tool, `subagents`. A
child runs on Claude Code, Codex, Pi or DSH and keeps its own native Session there.
It needs no project, Task or Git repository.

The distribution is `graftling`. It installs the Python package `graftling` and two
commands, `subagents` and `subagents-mcp`. Licensed under the
[Apache License, Version 2.0](LICENSE).

## Runtime support

| Runtime | Parent host, macOS & Linux | Parent host, Windows | Child, macOS & Linux | Child, Windows |
| --- | --- | --- | --- | --- |
| Claude Code | Yes: generated plugin files, or the marketplace plugin | Yes, generated plugin files only | Yes | No: no OS sandbox there |
| Codex | Yes: a headless parent command | Yes | Yes | Yes |
| Pi | Yes: a Pi extension | Yes | Yes, with [its sandbox tools](docs/install/pi.md#what-a-pi-child-needs) | No: its sandbox, `srt`, is alpha there |
| DSH | Yes: a DSH plugin | Yes | Yes | Yes |
| Google Antigravity | Yes: a workspace plugin; real in the `agy` CLI on macOS, the 2.0 app and the IDE not tried | Not tried | Never | Never |

Not every pair has run with real Runtimes. [Status and limits](docs/status-and-limits.md)
says which capabilities were seen on a real host and which only in tests.

## How it works

Your main Agent runs inside a **host**: its Runtime with graftling attached. The host
owns the children and answers the `subagents` tool, and children report back to the
parent that created them. The `subagents` command and the `subagents-mcp` server only
forward a request to the host that owns the calling process. Run from a plain shell,
or registered by hand in another MCP client, every request fails with
`authority-denied`, so attaching a host is the first step; the host registers the tool
for you.

## Install

Install graftling once with [uv](https://docs.astral.sh/uv/), straight from GitHub (it
is not on PyPI):

```sh
uv tool install --managed-python "git+https://github.com/LUOXIAO92/graftling.git"
AGENTS_PYTHON="$(uv tool dir)/graftling/bin/python"
"$(uv tool dir --bin)/subagents" --help
```

Without a tag uv installs the default branch, `main`, which moves only on a release.
To pin a release, add its tag: `"git+https://github.com/LUOXIAO92/graftling.git@v<version>"`.
`--managed-python` builds the environment on a Python 3.12 or later that uv manages,
so it does not break when a Conda or system Python changes.

To upgrade an installation made without a tag, run `uv tool upgrade graftling`. A
pinned installation stays on its tag; install another tag the same way with
`--reinstall`. The installation stays in place, so the DSH and Pi plugins keep pointing
at it; each host note says what else to run.

- `AGENTS_PYTHON` is only a shell variable for the commands in these notes; graftling
  never reads it. On Windows the installation's Python is `Scripts\python.exe` under
  `<uv tool dir>\graftling`.
- `GRAFTLING_PYTHON` names the Python a host plugin runs. The Claude Code marketplace
  plugin needs it; the Pi and DSH plugins find their installation's Python themselves.
- A package that depends on graftling, such as GraphTraj, installs it into its own
  environment instead. Use that environment's Python and do not install graftling a
  second time.

Install and log in to each Runtime yourself; graftling never copies credentials. Then
attach the host you use:

| Your main Agent runs in | Guide | How it is attached |
| --- | --- | --- |
| Claude Code | [claude-code.md](docs/install/claude-code.md) | `"$AGENTS_PYTHON" -m graftling.claude.host configuration --write` generates the plugin files into your project, or the `graftling` marketplace plugin |
| Codex | [codex.md](docs/install/codex.md) | `"$AGENTS_PYTHON" -m graftling.codex.host` runs a headless parent; no plugin |
| Pi | [pi.md](docs/install/pi.md) | `pi install` of the installation's `graftling/pi` directory, or `-e` for one run |
| DSH | [dsh.md](docs/install/dsh.md) | `dsh plugin add` of the installation's `graftling/dsh` directory, or `--patch` for one run |
| Google Antigravity | [antigravity.md](docs/install/antigravity.md) | `"$AGENTS_PYTHON" -m graftling.antigravity.host configuration --write` generates a workspace plugin; host only |

On Windows, read [Windows](docs/windows.md) first.

## Use the tool

Ask your main Agent to use the `subagents` tool. The model sees it as
`mcp__graftling__subagents` (under the Claude Code marketplace plugin,
`mcp__plugin_graftling_subagents__subagents`). It takes three actions, from the
general to the specific:

```json
{"action": "discover"}
{"action": "describe", "feature": "create"}
{"action": "execute", "feature": "create",
 "arguments": {"runtime": "codex", "instruction": "Summarize README.md.",
               "name": "reader", "model": "your-model", "reasoning_effort": "low"}}
```

`discover` lists the features, `describe` gives one feature's input, and `execute` runs
it:

| Feature | What it does |
| --- | --- |
| `create` | Starts a child. Requires `runtime` and `instruction`; optional `name`, `preset`, `provider`, `model`, `reasoning_effort`, `workspace`, `extra_fields`, and `configuration`, which every independent host refuses with `invalid-config` |
| `models` | Lists a Runtime's [connections](docs/configuration.md#connections) and their models, read only. Requires `runtime` |
| `status` | Shows one child, or without `agent` every child you can see |
| `wait` | Waits for a child, up to the `timeout_seconds` you must give; ends early on an unanswered request |
| `send` | Sends a message to a child; continues it if it is in standby |
| `interrupt` | Stops a child's current work |
| `resume` | Continues a child in its native Session; needs `message` in standby |
| `requests`, `reply` | Read a child's permission requests and answer each once |
| `retire` | Ends a child for good |
| `ask_parent` | Called by a child: asks its parent to decide something or grant resources, and waits for the answer |
| `session_read` | Reads the archived Session of yourself, an ancestor or a descendant ([details](docs/configuration.md#archive)); needs `save_normalized_sessions` on |

A requested `model` is never silently replaced; see
[Models and permission modes](docs/configuration.md#models-and-permission-modes). Every
error code is in [`PUBLIC_API.md`](PUBLIC_API.md) section 1.2. Inside a host, a process
the host started can also send the same request as `subagents '{"action":"discover"}'`.

## Configuration

Nothing is required: without a configuration file, every child uses the host's settings
and its Runtime's own login. graftling reads one optional file, `config.yml`, in its
data root, and reads no other product's configuration. The data root is
`<project>/.agents-control` by default; to choose another directory for every host, set
`GRAFTLING_DATA_ROOT` to an absolute path before starting the host.

A small `config.yml` with one connection and one preset:

```yaml
connections:
  work-claude:
    runtime: claude
    models:
      - claude-opus-5-5
presets:
  careful:
    connection: work-claude
    model: claude-opus-5-5
    reasoning_effort: high
```

`create` then selects it with `{"runtime": "claude", "preset": "careful", ...}`.
[Configuration](docs/configuration.md) covers the data root of each host, every
connection rule, what a child's environment holds, presets, the Session archive and
reviewers.

## Core limits

- Google Antigravity is a host only; `antigravity` as a child Runtime is refused
  everywhere.
- An Antigravity host serves only the first conversation of its `agy` session; native
  subagents and later conversations are denied.
- `workspace` on `create` narrows a child's directory but is not a sandbox by itself.
- A child continues only on the Runtime it started on; native Sessions are not
  interchangeable.
- A child receives only its own connection's credential, but the environment rule is not
  a guard against a model reading files it can reach.
- On Windows, Claude and Pi children are refused, and graftling is reachable only through
  the MCP tool, not from a Runtime's shell tool.

The full list is in [Status and limits](docs/status-and-limits.md#known-limits) and
[Windows](docs/windows.md#known-limits).

## Documentation

- Host guides: [Claude Code](docs/install/claude-code.md), [Codex](docs/install/codex.md),
  [Pi](docs/install/pi.md), [DSH](docs/install/dsh.md),
  [Google Antigravity](docs/install/antigravity.md)
- [Configuration](docs/configuration.md): data root, connections, child environment,
  models, presets, archive and reviewers
- [What a Pi child needs](docs/install/pi.md#what-a-pi-child-needs): its sandbox tools
- [Windows](docs/windows.md): prerequisites, per-host notes and limits
- [Status and limits](docs/status-and-limits.md): what has run for real, and known limits
- [`PUBLIC_API.md`](PUBLIC_API.md): the stable interface and the version rules
- [`CHANGELOG.md`](CHANGELOG.md): what changed in each version
- [`AGENTS.md`](AGENTS.md): repository layout and documentation rules for contributors

## Development

The code is in `src/graftling`; the wheel carries it with `PUBLIC_API.md` and the host
guides. Run the tests with `python -m pip install -e . pytest`, then `python -m pytest`.
