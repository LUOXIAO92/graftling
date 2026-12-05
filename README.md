# Graftling

**English** · [简体中文](README.zh-CN.md) · [日本語](README.ja.md)

**Runtime-Agnostic Hierarchical Multi-Agent Orchestration**

Graftling lets a main Agent in Claude Code, Codex, Pi, DeepSeek Harness (DSH), or
Google Antigravity start and control child Agents through a single tool: `subagents`.
Each child runs on Claude Code, Codex, Pi, DSH, or Google Antigravity (`agy acp`) and keeps its own native Session there.

The `graftling` distribution installs the `graftling` Python package along with two
commands, `subagents` and `subagents-mcp`. It is licensed under the
[Apache License, Version 2.0](LICENSE).

![Cross-Runtime hierarchical Agent trees through a single subagents tool](docs/assets/01-cross-runtime-tree-blueprint.svg)

## How it works

### Cross-Runtime Agent trees with stateful native Sessions

Graftling exposes one progressive `subagents` envelope (`discover` ->
`describe` -> `execute`) across five Runtimes. A parent can start children on
configured Runtimes, continue a `standby` child in its existing native Session
with `send` or `resume`, and let a child start and coordinate its own
grandchildren—with notices and results routed strictly to each child's direct
parent (see [Status and limits](docs/status-and-limits.md) for which host-child
pairs and capabilities were observed on real hosts versus covered by automated
tests).

### Verified caller identity, `ask_parent` & permission relay

Your main Agent runs inside a **host**—its Runtime with graftling attached. The host
owns all child Agents and handles calls to `subagents`, while children report back to
the parent that created them. Both the `subagents` command and the `subagents-mcp` server
simply forward requests to the host that owns the calling process. If you run
`subagents` from a plain shell or register `subagents-mcp` manually in another MCP
client, every request fails with `authority-denied` (see [Windows](docs/windows.md)
for platform-specific verification notes). Attaching a host is always the first
step; the host registers the tool for you.

Without a custom reviewer, Graftling relays a Runtime's native approval prompts
to the direct parent: a running child
can pause to ask its direct parent for a decision or resources via `ask_parent`
(up to `timeout_seconds`),
and native tool permission prompts wake `wait` early so the parent can inspect
`requests` and answer once with `reply` (refusing any grant wider than
requested)—or consult a declared [`review` connection](docs/configuration.md#review-connections)
when native approval is unavailable, keeping the reviewer's key out of the
child's environment. `interrupt` requests child stop and reports
`termination_confirmed`, while host shutdown stops executions owned by that host
process within a 10-second bound and reports any unverified stop as
`stop-unconfirmed` ([details and limits](PUBLIC_API.md#4-parent-child-traffic),
[real vs. test status](docs/status-and-limits.md)).

![Verified host ownership, upward dialogue, permission relay, and bounded stop](docs/assets/02-hierarchy-and-approvals-blueprint.svg)

### Optional Unified Session Trace — `session_read` & RL / OPD schema

Setting `save_normalized_sessions: true` in `config.yml` writes executions into
`<data root>/sessions/<sha256 of the Session ID>/session.jsonl` in **Session v5**
format ([interface](PUBLIC_API.md#15-data-root-and-normalized-session-archive),
[per-Runtime status](docs/status-and-limits.md)):

- **Native order & authorized `session_read`**: preserves events in the
  Runtime's recorded order (never re-sorted by outer notice timestamps),
  `native` provenance, explicit `missing` reasons, fork prefix cuts, compaction
  boundaries, disjoint uncached-input, cache-read, and cache-write token counts
  (with `reasoningTokens` as a subset of `outputTokens`), and `encrypted`
  blocks. Through `session_read`, a caller can slice or search its own archived
  Session or those of its ancestors and descendants with credentials redacted.
- **Validated schema for RL & On-Policy Distillation (OPD) observations**:
  `graftling.sessions.protocol` defines and validates append-only `score`
  events (`native`, `recomputed`, or `supplemented`), `logprobs` events
  (`raw`, `sampled` with `temperature`/`topP`/`topK`, or `unspecified`, aligned
  by zero-based `position`, `tokenId`, and UTF-8 byte `span`), `derived`
  events (`supplemented` later-model hypotheses citing `context` events without
  replacing `encrypted` blocks), and versioned `extra_fields` namespaces
  (attached via `create`'s `extra_fields` or programmatic archive hooks).
  Runtime collectors record the execution events, while external evaluators,
  reward functions, or distillation pipelines can record `score`, `logprobs`,
  and `derived` observations as protocol-validated Session v5 events.

![Optional Unified Session v5 archive for session_read, RL, and On-Policy Distillation](docs/assets/03-unified-session-rl-opd-blueprint.svg)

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

## Install

### Let your Agent install and attach it

Graftling never reads, copies, or stores logins or API keys—even `base_url` and
`api_key_env` in `config.yml` are optional overrides. Once you have signed in
or added providers inside Claude Code, Codex, Pi, DSH, or Antigravity yourself,
you can hand setup directly to your existing Agent:

```text
Read https://github.com/LUOXIAO92/graftling (README.md and docs/install/ for my current host).
Install graftling with `uv tool install --managed-python`, generate or attach the host integration
for this workspace, and tell me the single reload or workspace-trust step left for me to confirm.
```

### Manual CLI steps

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
- Packages that depend on graftling, such as [GraphTraj](https://github.com/LUOXIAO92/graphtraj), install it into their own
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

By default, every child inherits the host's settings and uses its Runtime's own
login—once you have signed in or added a provider inside that Runtime, children
call it directly without copying keys (`base_url` and `api_key_env` are optional
overrides, and your Agent can also draft `config.yml` for you). To customize
routing, presets, or archiving, add `config.yml` in the data root
(`<project>/.agents-control` by default, or `GRAFTLING_DATA_ROOT` set to an
absolute path before starting the host).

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
environment filtering, presets, Session archiving, and reviewers. When multi-week work
also needs a local Task Graph, Task Worktrees, result acceptance and integration, and a
Project Worldline, install [GraphTraj](https://github.com/LUOXIAO92/graphtraj), which
already bundles Graftling in its own environment and host setup.

![Default host setup, optional config.yml presets, or bundled inside GraphTraj](docs/assets/04-zero-config-to-presets-blueprint.svg)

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
