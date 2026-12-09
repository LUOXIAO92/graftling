# Claude Code host

Run a Claude Code Session as the host for child Agents. (See the
[README](../../README.md) for an overview.)

## Prerequisites

- [uv](https://docs.astral.sh/uv/), which provides Python 3.12 or later.
- Claude Code 2.1.299 or later, installed and logged in. Earlier versions are refused
  when starting a Claude child; real runs used 2.1.312 and 2.1.314.
- A directory to launch Claude Code from (it does not need to be a Git repository).
- On Windows, follow the [Windows prerequisites](../windows.md#prerequisites). There, the
  host works only via generated plugin files, and Claude children are refused.

## Install graftling

Install graftling once with uv as described in the [README](../../README.md#install); all
hosts share this single installation:

```sh
uv tool install --managed-python "git+https://github.com/LUOXIAO92/graftling.git"
AGENTS_PYTHON="$(uv tool dir)/graftling/bin/python"
```

`AGENTS_PYTHON` is only a shell convenience variable for the commands below; graftling
never reads it. The marketplace plugin reads `GRAFTLING_PYTHON` instead, which is required
in step 1 below.

## Distribution

Two mechanisms attach the Claude Code host to the installation above (use one per
project):

- **Generated plugin files:** `configuration --write`, described in
  [Generate the plugin files](#generate-the-plugin-files), writes the MCP server config and
  plugin files into your project, pointing both at `$AGENTS_PYTHON`. The other host guides
  assume this approach.
- **The `graftling` marketplace plugin:** described below. Because the marketplace ships
  inside your graftling installation, the plugin comes from the same place as the Python
  package, and nothing is written into your project until the host starts.

Nothing is published to a public marketplace, and a repository checkout is not a
marketplace—always add the marketplace bundled inside your installation.

## Install the marketplace plugin

Not supported on native Windows: the plugin's server fails there, and at session start
the plugin warns that native Windows is unsupported and names `configuration --write`—in
the transcript (as a `ui_log` event in print mode), in `/agents-context`, and as a line in
`.agents-control/host.log`
([Windows limits](../windows.md#claude-code-hosts-only-through-generated-plugin-files)).
Generate the plugin files instead.

> Seen on a real host only in print mode (`claude -p`), with the marketplace added from a
> local checkout, the plugin installed at project scope, and `GRAFTLING_PYTHON` exported
> in the shell: the plugin loaded, its tool created a Claude child, and `wait` returned it
> completed. A missing Python appeared in `host.log` and as a failed server in
> `claude mcp list`, and a project with both hosts attached refused with `host-busy`. Not
> yet seen: adding the marketplace from a uv installation, interactive Claude Code under
> the plugin (including `/agents-context` and its advice), and notices pushed into the
> Session. Not yet run: `GRAFTLING_PYTHON` under `env` in `settings.json`, user scope, and
> the upgrade steps. Tests cover the host and module with stand-ins.

1. Point the plugin at your installation's Python with `GRAFTLING_PYTHON`, either in the
   shell where you launch Claude Code or under `env` in `~/.claude/settings.json` (run
   `echo "$AGENTS_PYTHON"` to print the path):

   ```json
   {"env": {"GRAFTLING_PYTHON": "/absolute/home/.local/share/uv/tools/graftling/bin/python"}}
   ```

   Because Claude Code keeps its own copy of a marketplace plugin, the plugin cannot locate
   your installation by itself. Without `GRAFTLING_PYTHON`, it tries `python3` on `PATH`,
   which works only if a development checkout is installed into that `python3`. Once
   `GRAFTLING_PYTHON` is set, `python3` is never tried.

2. Add the marketplace from your installation and install the plugin:

   ```sh
   claude plugin marketplace add "$("$AGENTS_PYTHON" -c 'import graftling, pathlib; print(pathlib.Path(graftling.__file__).parent)')"
   claude plugin install graftling@graftling --scope project
   ```

   `--scope project` enables the plugin in this project's `.claude/settings.json`. With the
   default user scope, every directory where you launch Claude Code gets a host and its
   `.agents-control/` directory.

3. Start Claude Code in the project as described in [Start it](#start-it). The plugin's
   MCP server is `subagents`; Claude Code exposes its tool as
   `mcp__plugin_graftling_subagents__subagents`.

On first start, the host writes `.agents-control/claude-host.json`—the same file
`configuration --write` produces: `cwd` is the directory Claude Code started in, `claude`
lists every Claude Code executable found on this machine (as under
[Generate the plugin files](#generate-the-plugin-files); an existing value is preserved),
and any other keys you set persist across restarts. Edit it as shown under [Minimal configuration](#minimal-configuration).

**Another data root.** To store the data root outside the project, set
`GRAFTLING_DATA_ROOT` to an absolute path in Claude Code's startup environment—for example,
`export GRAFTLING_DATA_ROOT=/abs/agents-data` in your shell or under `env` in
`.claude/settings.local.json`. This same variable chooses the data root for Codex, Pi, and
DSH hosts. When set, the plugin's host stores `claude-host.json`, `host.log`, and all
other state in that directory (whose `root` and `channel_file` always stay inside it) and
creates no `.agents-control/` in the project. A relative path or one that cannot be created
is refused with a message naming the variable. One directory serves a single running
Claude Code host at a time; a second fails with `host-busy`. The variable does not apply
to files generated with `configuration --write` below, which continue to use the `root` in
their own `claude-host.json`. Children inherit `GRAFTLING_DATA_ROOT`, though each child
carries `GRAFTLING_CONNECTION` pointing to its owner, so its plugin server refuses before
writing anything.

If the plugin cannot find a Python interpreter that imports `graftling`, it reports what to
install and configure in three places: `/mcp` shows `plugin:graftling:subagents` as failed
with the instructions in its error output; `.agents-control/host.log` ends with a line
starting with `graftling plugin: the subagents host did not start`; and `/agents-context`
prints the same guidance instead of `graftling <version> at <python>`.

**Both in one project.** If the project's `.mcp.json` already launches the host via
`configuration --write`, that host serves the project. The plugin's host refuses with
`host-busy` and names both ways to resolve the conflict (visible in `/mcp`, `host.log`, and
every call to the plugin's tool), while the plugin's module stays inactive. The module
yields only when `GRAFTLING_CLAUDE_HOST_CONFIG` points to this project's
`.agents-control/claude-host.json` (in the Session's directory or an ancestor); a value
inherited from another configured project, such as from a shell opened inside its Claude
Code session, is ignored. Keep only one: run
`claude plugin disable graftling@graftling --scope local` in that project, or remove the
`graftling` server from `.mcp.json`, the two `GRAFTLING_CLAUDE_HOST_*` entries from
`.claude/settings.local.json`, and `.claude/skills/agents-claude-host/`.

To upgrade, update your uv installation as in the [README](../../README.md#install)
(`uv tool upgrade graftling` when installed without a tag), run
`claude plugin marketplace update graftling` and `claude plugin update graftling@graftling`,
and start a new Claude Code process.

## Generate the plugin files

```sh
PROJECT=/absolute/working-directory
"$AGENTS_PYTHON" -m graftling.claude.host configuration \
  --project "$PROJECT" --claude "$(command -v claude)" --write
```

`--claude` names a Claude Code executable the host accepts as the process that starts it;
repeat it to accept several. Without `--claude`, the command records every one it finds:
`claude` on `PATH`, `~/.local/bin/claude`, and on macOS each installed copy of the Claude
Desktop App's own Claude Code,
`~/Library/Application Support/Claude/claude-code-fixed/<slot>/claude.app/Contents/MacOS/claude`.
If it finds none, it stops and asks for `--claude`. One executable is recorded as a string,
several as a list. A Desktop App update that moves its Claude Code to a new `<slot>` needs no
new configuration: the same binary in another slot of the same `claude-code-fixed`
directory is accepted.

Without `--write`, the command only prints what it would write. With `--write`, it prints
the list of written paths and creates:

| Path under the project | What it is |
| --- | --- |
| `.mcp.json` | Configures the `graftling` MCP server using the installation's Python (`$AGENTS_PYTHON`) |
| `.agents-control/claude-host.json` | Host configuration |
| `.claude/settings.local.json` | Two `env` entries pointing the plugin to this Python and host configuration |
| `.claude/skills/agents-claude-host/` | Plugin directory containing the manifest, hooks, and `host_context.mjs` |

Running it again on a configured project updates only what the command owns: `command` and
`args` for the `graftling` server, the two `env` entries, `cwd` and `claude` in the host
configuration, and the plugin files. Everything else stays intact—including extra keys on
the `graftling` server (such as `env`), other MCP servers, and `root`, `channel_file`,
`settings`, and `runtimes` in the host configuration. The one exception is a legacy server
named `agents` pointing to `graftling.claude.host`, which is removed so the model does
not see two sets of tools (an `agents` server pointing elsewhere is kept). Without
`--write`, the dry-run output still shows the `root` and `channel_file` values that would
be preserved.

If you move the project, any `root` or `channel_file` path inside the old directory shifts
to the same relative location inside the new one; paths outside the old directory stay
unchanged.

If an existing JSON file fails to parse or does not hold a JSON object, the command aborts
with an error naming the file and writes nothing; fix or remove that file first.

## Minimal configuration

The generated file is already sufficient to start Claude children:

```json
{
  "root": "/absolute/working-directory/.agents-control",
  "cwd": "/absolute/working-directory",
  "claude": "/absolute/path/to/claude",
  "channel_file": "/absolute/working-directory/.agents-control/live/channel.json",
  "settings": {}
}
```

`settings` applies to every Claude child unless `create` specifies otherwise. All keys are
optional: `model` (default `claude-opus-5-5`), `reasoning_effort`, `runtime_home`,
`instructions`, `read_paths`, `worktree_access` (default `write`), `permission_mode`
(`auto` by default, or `default`), `base_url`, and `api_key_env` (the name of a variable,
never its value).

A `base_url` here or in a Claude connection requires `api_key_env`; without it, child
startup fails with `invalid-config` before starting anything, because Claude Code would
otherwise log in to that endpoint using your personal Claude credentials (environment
variables, keychain, or `.credentials.json`). With `api_key_env` set, the child connects to
`base_url` using only that key and starts without your user, project, and local Claude
settings files, whose `env` or `apiKeyHelper` fields could add another credential
([Claude connections with `base_url`](../configuration.md#claude-connections-with-base_url)).
Without `base_url`, nothing changes.

`config.yml` for connections and presets goes in the data root,
`.agents-control/config.yml`; see [Configuration](../configuration.md).

## Start it

```sh
cd "$PROJECT"
claude
```

Launch a Claude Code the configuration records (`claude`), and approve Claude Code's folder
trust and project MCP server prompts. Start or resume Claude Code from this exact project
directory: a host started from a subdirectory is refused, and Claude Code does not load
this project's `.mcp.json` from elsewhere.

Folder trust is also required in print mode (`claude -p`). In an untrusted folder, Claude
Code 2.1.314 does not load the generated plugin, yet the `graftling` server still connects
and offers the tool—so every call fails with `authority-denied`. The error states that
Claude Code has not loaded graftling's plugin, explains that a project's plugin loads only
after folder trust is accepted (and how to accept it), and logs the refusal once in
`host.log` as `subagents-call refused: ...`. Observed in print mode on Claude Code 2.1.314:
on macOS, the generated plugin loaded only after the folder was trusted; on Windows Server
2022, every call failed as above in an untrusted folder until trust was recorded. Those
runs recorded trust as `hasTrustDialogAccepted` for the project in Claude Code's
`.claude.json`; whether the interactive trust dialog records the same key is an inference.

> Not yet walked on a real host from a uv-only install: these steps run as written in a
> clean environment. Earlier checks ran the same host against real Claude Code.

## See that it worked

- In the Session, `/agents-context` prints the current Session, `MCP subagents
  registered`, and the state of notice push without triggering a model turn. `/mcp` lists
  `graftling`, and the model calls the tool `mcp__graftling__subagents`.
- Ask the model to use the `subagents` tool (not Claude Code's own Task subagents) to
  create a Claude child that answers one word, then `wait` for it. The result shows
  `state: standby` and `last_result.outcome: completed`.
- On Claude Code 2.1.314 or later, the transcript shows each message the model sends as a
  row `subagents → <child>` with the message rendered as Markdown, and the child's reply as
  `<child> · replied`. A pushed notice shows its sender and event in bold, the content as
  Markdown, and a dim facts line (execution, outcome, request ID, and token). Earlier
  versions show the same exchange as `graftling:` log lines.
- After you quit, `.agents-control/host.log` ends with `subagents host recorded its
  children stopped.` If that line is missing, the host could not confirm a stop, was
  killed before finishing, or an Agent started by an earlier host still has a running
  Runtime (the lines above it identify which). If the host was killed with a DSH child, a
  DSH watcher line reports up to ~15 seconds later whether the child's process group was
  stopped.

If every `subagents` call returns `host-unavailable`, the host refused to start.
`.agents-control/host.log` contains the reason as a single JSON line; search for `did not
start`, fix the cause, and restart Claude Code.

## Children on other Runtimes

Add a `runtimes` object alongside `settings`. Any Runtime without an entry fails `create`
with `unsupported-runtime`. Every entry is validated when the host starts.

```json
{
  "root": "/absolute/working-directory/.agents-control",
  "cwd": "/absolute/working-directory",
  "claude": "/absolute/path/to/claude",
  "channel_file": "/absolute/working-directory/.agents-control/live/channel.json",
  "settings": {},
  "runtimes": {
    "codex": {
      "adapter_request": {
        "arguments": ["codex"],
        "worktree_path": "/absolute/working-directory",
        "session_parameters": {
          "cwd": "/absolute/working-directory",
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
    "dsh": {"model": "deepseek-flash", "sandbox": "read-only", "api_key_env": "DEEPSEEK_API_KEY"}
  }
}
```

`codex` takes the JSON format read by [`graftling.codex.host --settings`](codex.md). `dsh`
requires `model` and `sandbox` (`read-only` or `workspace-write`) and needs DSH
0.2.0-rc.2 or later.

Before enabling Pi children, install [what a Pi child needs](pi.md#what-a-pi-child-needs).
Pi's entry requires `provider` and `model`, and `executable` defaults to `pi` on the
host's `PATH`:

```json
{
  "root": "/absolute/agents-data",
  "cwd": "/absolute/working-directory",
  "claude": "/absolute/path/to/claude",
  "channel_file": "/absolute/working-directory/.agents-control/live/channel.json",
  "settings": {},
  "runtimes": {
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

**Pi children need `root` outside the project.** Because a Pi child must not read the data
root and its sandbox cannot deny access inside a readable directory, the host refuses an
in-project root at startup with `invalid-config`. Set `root` outside the project as shown
above and move `config.yml` along with any existing `control/`, `native/`, and
`sessions/` directories there (`channel_file` and `host.log` can remain in the project).

> Not yet walked on a real host: Pi and DSH children under this host. Codex children have
> run on a real host.

## Upgrade

1. Upgrade your uv installation as in the [README](../../README.md#install)
   (`uv tool upgrade graftling` when installed without a tag).
2. Run `configuration --write` again. **This step is required:** plugin files from an
   earlier version never acknowledge notices, causing pushed notices to repeat once per
   host process.
3. Start a new Claude Code process.

## Limits

- Notice push requires prompt submission. In print mode (`claude -p`), notices arrive only
  as `main_notices` on the next `subagents` result.
- The host serves `subagents` calls concurrently, so a long `wait` does not block
  subsequent calls Claude Code sends while it runs. Within a single turn, however, Claude
  Code executes tool calls one at a time until it moves a long one to the background (up
  to 120 seconds, observed on 2.1.314; print mode showed no overlap). Calls you cancel get
  no response.
- Two identical parallel calls share one association, and the second receives a retryable
  refusal.
- A stop graftling cannot confirm is recorded only in `host.log`, since the
  Session has already closed; inspect child state through `status` on the next host. If
  Claude Code kills the host prematurely, a child can stay `running` with no notice until
  a later host process starts.
- Only one host can run per project at a time; another start is refused like the cases
  above.
