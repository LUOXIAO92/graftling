# Codex host

Run a Codex Session as the host for child Agents. (See the [README](../../README.md) for
an overview.)

## Prerequisites

- [uv](https://docs.astral.sh/uv/), which provides Python 3.12 or later.
- Codex, installed and logged in. graftling sets no version floor; real runs used
  `codex-cli` 0.164.0, and some behavior described below reflects that version.
- On Windows, follow the [Windows prerequisites](../windows.md#prerequisites): Codex's
  tools require an interactive logon session, and inside Codex graftling is reachable
  only through its MCP tool ([Windows limits](../windows.md#known-limits); Codex 0.172.0).

## Install graftling

Install graftling once with uv as described in the [README](../../README.md#install); all
hosts share this single installation:

```sh
uv tool install --managed-python "git+https://github.com/LUOXIAO92/graftling.git"
AGENTS_PYTHON="$(uv tool dir)/graftling/bin/python"
```

`AGENTS_PYTHON` is only a shell convenience variable for the commands below; graftling
never reads it, so you do not need to set it permanently.

## Distribution

There is no Codex plugin and nothing to install into Codex. The host is a command from
your installation (`"$AGENTS_PYTHON" -m graftling.codex.host`) that starts its own Codex
service and a single parent Session, registering the `subagents` tool
(`mcp__graftling__subagents`) for that Session.

As a result, it **cannot** attach to a Codex session you already have open in the terminal
or desktop app, and you cannot converse with the parent while it runs: each invocation
takes one instruction, and `--resume` supplies the next one.

## Local files

Nothing is generated into your project—you write one settings file. The host keeps its
data in its data root: `--directory` if passed, otherwise `GRAFTLING_DATA_ROOT` when set
(the shared variable across all hosts), or `<Session cwd>/.agents-control`, where the
Session cwd comes from `adapter_request.session_parameters.cwd`. This matches the default
directory used by the Claude Code, Pi, and DSH hosts for the same project. Only that
directory itself is created; a missing, relative, or non-directory Session cwd—or a
relative `GRAFTLING_DATA_ROOT`—is refused with an error naming `--directory` and the
variable.

## Minimal configuration

Create `native-settings.json` with your model and an absolute working directory:

```json
{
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
}
```

`session_parameters.config` can also set Codex's own provider, reasoning, and network
options. A top-level `connection` object may set `runtime_home`, `base_url`, or
`api_key_env` (the name of a variable, never its value). Codex's own `auto_review` handles
approvals unless your settings specify another reviewer.

`config.yml` for connections and presets goes in the data root; see
[Configuration](../configuration.md).

For the parent only, the host appends a short note after your `developerInstructions`
explaining that `subagents` is how this host creates and controls children and that
Codex's own `spawn_agent` is reserved for when the user names it. Your text comes first
and is what children receive; no native tool is removed.

## Run it

```sh
export GRAFTLING_DATA_ROOT=/absolute/agents-data   # or omit for /absolute/work/.agents-control
"$AGENTS_PYTHON" -m graftling.codex.host \
  --settings native-settings.json \
  --output /absolute/agents-data/last-run.json \
  'Use only the MCP tool subagents, not spawn_agent. Make these tool calls one at a time, in this order. Where an argument says <agent from 1>, use the "agent" field returned by call 1.
1. {"action": "execute", "feature": "create", "arguments": {"runtime": "codex", "instruction": "Do not use any tool. Reply with exactly: PONG"}}
2. {"action": "execute", "feature": "wait", "arguments": {"agent": "<agent from 1>", "timeout_seconds": 240}}
A notice from agents may arrive at any time and changes nothing. Then reply with the answer of the child, and stop.'
```

| Flag | Meaning |
| --- | --- |
| `--settings <file>` | Required. Path to the settings file shown above |
| `--directory <dir>` | Optional. Data root and parent's retained state; takes precedence over `GRAFTLING_DATA_ROOT` (the variable is preferred) |
| `--output <file>` | Optional. Writes the result document as JSON |
| `--resume` | Continues the retained parent Session in the resolved data root |
| `<instruction>` | Required. Instruction for the parent |

Without `--resume`, a directory that already holds a parent Session is refused with
`session-exists`. Launching a second host on the same directory is refused with
`turn-running`. Any refused start prints `{"error": {"code", "message"}}` and exits `1`.

If the parent itself requires a native approval, the request prints to stderr as
`{"native_request": ...}` and the host reads one JSON response from stdin.

> Not yet walked on a real host from a uv-only install: these steps run as written in a
> clean environment. Earlier checks ran the same host against real Codex 0.164.0.

## See that it worked

- `--output`'s `operations` lists a `create` and a `wait` for the child, and stderr's last
  line is `{"run_summary": {"agents_calls": 2, "native_subagents": 0}}`. Together, these
  two show the parent used `subagents` (its last message alone does not).
- stderr starts with `{"parent_session": ..., "source": "thread/start"}`.
- stderr prints each exchange as `┌ <parent session> → <agent>` for the instruction and
  `┌ <agent> → <parent session>` for the child's reply.
- stdout ends with the parent's last message, and the exit status is 0.
- `--output`'s `deliveries` lists each notice sent, and `stop_unconfirmed` is an empty
  list.

**`operations: []` means the parent made no `subagents` call in that run, regardless of
what its last message says.** In that case, `run_summary` reports `agents_calls: 0` with a
note saying so; any child the parent claims to have created in that run is not a
`subagents` child, does not appear in `status`, and was neither approved nor recorded by
graftling.

A `{"native_subagent": ...}` line on stderr paired with an entry in `--output`'s
`native_subagents` means the parent started Codex's own subagent. This is not a failure
and does not change the exit status, since you may request one deliberately (by writing
`Use spawn_agent to ...` in the instruction). Because this line comes from a notification
in Codex 0.164.0's protocol schema that no real run here has emitted yet, a run without it
can still have used `spawn_agent`—trust `operations`, not the absence of this line.

Which tool the model chooses can only be observed in a real run. Both the instruction
above and the host's added passage make `subagents` the clear choice, and tests check that
those literal calls work, though neither forces the choice.

`deliveries` confirms only that a notice was submitted, not that the model read it. A
notice that arrives after the parent's turn ends is held and delivered on the next
`--resume`.

## Children on other Runtimes

Add a top-level `runtimes` object to the settings file. Any Runtime without an entry fails
`create` with `unsupported-runtime`. All children run in `adapter_request.worktree_path`,
and every entry is checked when the host starts.

```json
{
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
  },
  "runtimes": {
    "claude": {"model": "claude-sonnet-5-5"},
    "dsh": {"model": "deepseek-flash", "sandbox": "read-only", "api_key_env": "DEEPSEEK_API_KEY"},
    "pi": {
      "provider": "deepseek",
      "model": "deepseek-flash",
      "api_key_env": "DEEPSEEK_API_KEY",
      "sandbox_python": "/absolute/pi-sandbox/venv/bin/python",
      "sandbox_path": "/absolute/pi-sandbox/srt/node_modules/.bin:/absolute/node/bin:/absolute/ripgrep/bin:/usr/bin:/bin:/usr/sbin:/sbin"
    }
  }
}
```

`claude` accepts the keys of the
[Claude host's `settings`](claude-code.md#minimal-configuration) and requires Claude Code
2.1.299 or later. `dsh` requires `model` and `sandbox` and needs DSH 0.2.0-rc.2 or later.
`pi` requires `provider` and `model`, along with
[what a Pi child needs](pi.md#what-a-pi-child-needs).

**Pi children need a data root outside `worktree_path`** (set via `--directory` or
`GRAFTLING_DATA_ROOT`, since the default `<Session cwd>/.agents-control` lies inside it).
Because a Pi child must not read the data root and its sandbox cannot deny a path inside
a readable directory, the host refuses that layout at startup with `invalid-config`.

> Not yet walked on a real host: Pi children under this host. Claude and DSH children have
> run on a real host.

## Upgrade

Upgrade your uv installation as in the [README](../../README.md#install) (`uv tool upgrade
graftling` when installed without a tag). Nothing else is generated, so there is nothing to
regenerate. Pass `--resume` with the same data root to continue the parent; its children
remain listed by `status`.

## Limits

- Headless parent model: each invocation takes one instruction and cannot attach to an
  open Codex session.
- Under `auto_review`, Codex decides its children's approvals itself. Only a refusal or a
  reviewer failure reaches the parent, which can `accept` one retry or `decline` (the
  retry goes through auto review again). The `accept` path is shown by tests only.
- `subagents` calls run sequentially on this host.
- Any shutdown graftling cannot confirm is printed on stderr as `{"error": {"code":
  "stop-unconfirmed", ...}}` and recorded in `stop_unconfirmed` in `--output`, and the
  host exits non-zero. The parent cannot see it because its run has ended. A run that
  raises an exception writes no `--output` file, leaving only the stderr line to name those
  Agents.
- Notices not yet sent when a resumed turn ends wait for the next `--resume`.
