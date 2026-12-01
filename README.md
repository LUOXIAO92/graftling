# Graftling

**Runtime-Agnostic Hierarchical Multi-Agent Orchestration**

Graftling lets a main Agent in Claude Code, Codex, Pi, DeepSeek Harness (DSH), or
Google Antigravity start and control child Agents through a single tool: `subagents`.
Each child runs on Claude Code, Codex, Pi, DSH, or Google Antigravity (`agy acp`) and keeps its own native Session there,
with no project, Task, or Git repository required.

The `graftling` distribution installs the `graftling` Python package along with two
commands, `subagents` and `subagents-mcp`. It is licensed under the
[Apache License, Version 2.0](LICENSE).

## Runtime support

| Runtime | Parent host, macOS & Linux | Parent host, Windows | Child, macOS & Linux | Child, Windows |
| --- | --- | --- | --- | --- |
| Claude Code | Yes: generated plugin files or the marketplace plugin | Yes: generated plugin files only | Yes | No: no OS sandbox there |
| Codex | Yes: headless parent command | Yes | Yes | Yes |
| Pi | Yes: Pi extension | Yes | Yes, with [its sandbox tools](docs/install/pi.md#what-a-pi-child-needs) | No: its sandbox (`srt`) is alpha there |
| DSH | Yes: DSH plugin | Yes | Yes | Yes |
| Google Antigravity | Yes: workspace plugin; real in the `agy` CLI on macOS (the 2.0 app and IDE have not been tried) | Not tried | Yes, as `agy acp`; stand-in tests, with the protocol probed on a real `agy acp` | Not tried (command line checked under emulation only) |

Not every host-and-child pair has been run with real Runtimes.
[Status and limits](docs/status-and-limits.md) lists which capabilities were observed on a
real host and which are covered only by tests.

## How it works

Your main Agent runs inside a **host**—its Runtime with graftling attached. The host
owns all child Agents and handles calls to `subagents`, while children report back to
the parent that created them. Both the `subagents` command and the `subagents-mcp` server
simply forward requests to the host that owns the calling process. If you run
`subagents` from a plain shell or register `subagents-mcp` manually in another MCP
client, every request fails with `authority-denied`. Attaching a host is always the
first step; the host registers the tool for you.

## Install

Install graftling once with [uv](https://docs.astral.sh/uv/) directly from GitHub
(graftling is not on PyPI):

```sh
uv tool install --managed-python "git+https://github.com/LUOXIAO92/graftling.git"
AGENTS_PYTHON="$(uv tool dir)/graftling/bin/python"
"$(uv tool dir --bin)/subagents" --help
```

Without a tag, uv installs from the default `main` branch, which advances only on
releases. To pin a release, append its tag:
`"git+https://github.com/LUOXIAO92/graftling.git@v<version>"`. Passing
`--managed-python` builds the environment on a uv-managed Python 3.12+ interpreter,
keeping it isolated from Conda or system Python changes.

To upgrade an unpinned installation, run `uv tool upgrade graftling`. A pinned
installation stays on its tag; install a different tag by running `uv tool install` again
with `--reinstall`. The installation remains in place, so the DSH and Pi plugins keep
pointing at it; check your host guide for any extra upgrade steps.

- `AGENTS_PYTHON` is only a shell convenience variable used in these guides; graftling
  never reads it. On Windows, the installation's Python lives at `Scripts\python.exe`
  under `<uv tool dir>\graftling`.
- `GRAFTLING_PYTHON` tells a host plugin which Python to run. The Claude Code marketplace
  plugin requires it, whereas the Pi and DSH plugins find their installation's Python
  automatically.
- Packages that depend on graftling, such as GraphTraj, install it into their own
  environment. Use that environment's Python instead of installing graftling a second
  time.

Install and sign in to each Runtime yourself—graftling never copies credentials. Then
attach the host you use:

| Your main Agent runs in | Guide | How it is attached |
| --- | --- | --- |
| Claude Code | [claude-code.md](docs/install/claude-code.md) | Run `"$AGENTS_PYTHON" -m graftling.claude.host configuration --write` to generate project plugin files, or use the `graftling` marketplace plugin |
| Codex | [codex.md](docs/install/codex.md) | Run `"$AGENTS_PYTHON" -m graftling.codex.host` as a headless parent (no plugin) |
| Pi | [pi.md](docs/install/pi.md) | Run `pi install` on the installation's `graftling/pi` directory, or pass `-e` for one run |
| DSH | [dsh.md](docs/install/dsh.md) | Run `dsh plugin add` on the installation's `graftling/dsh` directory, or pass `--patch` for one run |
| Google Antigravity | [antigravity.md](docs/install/antigravity.md) | Run `"$AGENTS_PYTHON" -m graftling.antigravity.host configuration --write` to generate a workspace plugin; children run `agy acp` |

On Windows, read [Windows](docs/windows.md) first.

## Use the tool

Ask your main Agent to use the `subagents` tool. The model sees it as
`mcp__graftling__subagents` (or `mcp__plugin_graftling_subagents__subagents` with the
Claude Code marketplace plugin). Requests take one of three actions, moving from
discovery to execution:

```json
{"action": "discover"}
{"action": "describe", "feature": "create"}
{"action": "execute", "feature": "create",
 "arguments": {"runtime": "codex", "instruction": "Summarize README.md.",
               "name": "reader", "model": "your-model", "reasoning_effort": "low"}}
```

`discover` lists available features, `describe` returns one feature's input schema, and
`execute` runs it:

| Feature | What it does |
| --- | --- |
| `create` | Starts a child. Requires `runtime` and `instruction`; accepts `name`, `preset`, `provider`, `model`, `reasoning_effort`, `workspace`, `extra_fields`, and `configuration` (every independent host refuses `configuration` with `invalid-config`) |
| `models` | Lists a Runtime's [connections](docs/configuration.md#connections) and their models (read-only). Requires `runtime` |
| `status` | Shows one child, or every visible child when `agent` is omitted |
| `wait` | Waits for a child up to the required `timeout_seconds`; returns early on an unanswered request |
| `send` | Sends a message to a child, continuing it if it is in standby |
| `interrupt` | Stops a child's current work |
| `resume` | Continues a child in its native Session; requires `message` when in standby |
| `requests`, `reply` | List a child's permission requests and answer each request once |
| `retire` | Ends a child permanently |
| `ask_parent` | Called by a child to ask its parent for a decision or resources, waiting for the answer |
| `session_read` | Reads the archived Session of yourself, an ancestor, or a descendant ([details](docs/configuration.md#archive)); requires `save_normalized_sessions` enabled |

A requested `model` is never silently replaced; see
[Models and permission modes](docs/configuration.md#models-and-permission-modes). Error
codes are documented in [`PUBLIC_API.md`](PUBLIC_API.md) section 1.2. Inside a host,
processes started by the host can also send the same JSON payloads from the CLI, such as
`subagents '{"action":"discover"}'`.

## Configuration

No configuration file is required: without one, every child inherits the host's settings
and uses its Runtime's own login. When present, graftling reads one optional file,
`config.yml`, in its data root and ignores all other products' configuration files. The
data root defaults to `<project>/.agents-control`; to choose another directory for every
host, set `GRAFTLING_DATA_ROOT` to an absolute path before starting the host.

Here is a minimal `config.yml` defining one connection and one preset:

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

`create` can then select it with `{"runtime": "claude", "preset": "careful", ...}`. See
[Configuration](docs/configuration.md) for each host's data root, connection rules, child
environment filtering, presets, Session archiving, and reviewers.

## Core limits

- An `antigravity` child runs the official `agy acp` with your own agy login; graftling
  never touches that login. It is shown by stand-in tests; see the
  [Antigravity guide](docs/install/antigravity.md#antigravity-as-a-child-agy-acp) for what
  a real `agy acp` has shown.
- An Antigravity host serves only the first conversation of its `agy` session; native
  subagents and later conversations are denied.
- An Antigravity host wakes its idle conversation with notices through Antigravity's
  `agentapi send-message`, shown only with stand-ins so far. Real `agy` does not give the
  host `agentapi`, so a managed Sidecar that `configuration --write` adds to
  `~/.gemini/config` (or, with `--no-sidecar`, one `register-agentapi` command the
  conversation is asked to run) hands it over in memory; until then, or when a push
  fails, notices still arrive with `wait`, `status` or the next `subagents` result.
- Setting `workspace` on `create` narrows a child's working directory, not a sandbox
  boundary on its own.
- A child continues only on the Runtime it started on; native Sessions are not
  interchangeable across Runtimes.
- A child receives only its own connection's credential, though environment filtering does
  not prevent a model from reading files it can reach on disk.
- On Windows, Claude and Pi children are refused, and graftling is reachable only through
  the MCP tool, not from a Runtime's shell tool.

See [Status and limits](docs/status-and-limits.md#known-limits) and
[Windows](docs/windows.md#known-limits) for the full list.

## Documentation

- Host guides: [Claude Code](docs/install/claude-code.md), [Codex](docs/install/codex.md),
  [Pi](docs/install/pi.md), [DSH](docs/install/dsh.md),
  [Google Antigravity](docs/install/antigravity.md)
- [Configuration](docs/configuration.md): data root, connections, child environment,
  models, presets, archiving, and reviewers
- [What a Pi child needs](docs/install/pi.md#what-a-pi-child-needs): required sandbox tools
- [Windows](docs/windows.md): prerequisites, per-host notes, and limits
- [Status and limits](docs/status-and-limits.md): real-host status and known limits
- [`PUBLIC_API.md`](PUBLIC_API.md): stable interface and versioning rules
- [`CHANGELOG.md`](CHANGELOG.md): version history
- [`AGENTS.md`](AGENTS.md): repository layout and contributor documentation rules

## Development

Source lives in `src/graftling`, and the wheel bundles it alongside `PUBLIC_API.md` and
the host guides. Run the tests with `python -m pip install -e . pytest`, followed by
`python -m pytest`.
