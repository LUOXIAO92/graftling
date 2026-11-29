# DSH host

Run a DeepSeek Harness (DSH) main Session as the host for child Agents using a DSH
plugin. (See the [README](../../README.md) for an overview.)

## Prerequisites

- [uv](https://docs.astral.sh/uv/), which provides Python 3.12 or later.
- DSH 0.2.0-rc.2 or later, with a login or an API key. Older DSH versions, or builds whose
  version cannot be read, are refused; source alignment and real runs used DSH
  `0.2.2-alpha.2`.
- `pnpm`, required for `dsh plugin add` (which runs `pnpm` in the profile directory;
  `--patch` does not require it).
- On Windows, follow the [Windows prerequisites](../windows.md#prerequisites), including
  what npm's skipped install scripts meant for `pnpm`. DSH 0.2.2-rc.5 ran there as both
  host and child.

## Install graftling

Install graftling once with uv as described in the [README](../../README.md#install); all
hosts share this single installation:

```sh
uv tool install --managed-python "git+https://github.com/LUOXIAO92/graftling.git"
AGENTS_PYTHON="$(uv tool dir)/graftling/bin/python"
```

`AGENTS_PYTHON` is only a shell convenience variable for the commands below; graftling
never reads it. The plugin locates the installation's Python itself, making
`GRAFTLING_PYTHON` optional ([Which Python](#which-python-the-plugin-runs)).

## Distribution: `dsh plugin add`

The `graftling/dsh/` directory in your installation is a DSH plugin bundle named
`graftling-dsh`. Add it once per profile with DSH's plugin command (it is not on a public
market):

```sh
DSH_PACKAGE="$("$AGENTS_PYTHON" -c 'import graftling.dsh, pathlib; print(pathlib.Path(graftling.dsh.__file__).parent)')"
dsh plugin --profile headless add "$DSH_PACKAGE"
```

All profiles work the same way: `headless`, `web`, `tui`, `acp`, or `sdk`. DSH runs
`pnpm`, linking the profile's `node_modules/graftling-dsh` to `$DSH_PACKAGE` (saving
`"graftling-dsh": "link:<that directory>"`) without copying files.

Nothing else is required: the next Session gets the `subagents` tool, storing its data in
the project's `.agents-control` directory ([Data root](#data-root-and-configuration)).

> Walked on a real host: `dsh plugin add` on an installed `graftling/dsh` directory
> registered `graftling-dsh` as a `link:` dependency, using DSH 0.2.2-rc.5 and pnpm
> 12.21.0. Not yet walked: a Session of a profile added from a uv installation.

### Which Python the plugin runs

The plugin runs both the host and the `subagents` MCP server using the Python from its own
installation. Nothing is built or downloaded, and nothing is written under the DSH home.

| Case | What happens |
| --- | --- |
| `GRAFTLING_PYTHON` set | Used as given, without checking |
| Not set, plugin added from an installation | Uses that installation's Python: the plugin's real path is `<installation>/lib/pythonX.Y/site-packages/graftling/dsh/`, so it runs `<installation>/bin/pythonX.Y`, else `python3`, else `python` there |
| Not set, development checkout | Runs `python3`, else `python`, on `PATH`, when it imports this exact checkout (an editable install) |
| None of these imports the plugin's own graftling | Refuses startup ([A refused start](#a-refused-start)) with `graftling-dsh: no Python that imports this graftling (...) was found; tried ...`, followed by the README's `uv tool install` command (pinned with the plugin's version tag) and `GRAFTLING_PYTHON` as an alternative |

A Python counts only when it imports `graftling` from the plugin's own directory, keeping
the plugin and the Python package in the same installation. A plugin directory copied away
from its installation (such as one installed from a Git URL) is refused this way.

On Windows, the installation's paths are `<installation>\Lib\site-packages\graftling\dsh\`
and `<installation>\Scripts\python.exe` (else `python.exe` there). Because a venv's
`python.exe` is a launcher that starts the interpreter as its own child, the plugin starts
the venv's base interpreter directly with `__PYVENV_LAUNCHER__` pointing to the venv's
Python—keeping the host and MCP server as direct children of DSH's `node` process, as the
host requires (verified on a real host).

## Local files: `--patch` for one invocation

Nothing is installed. Write a patch file naming the plugin and pass it for a single run:

```sh
cat > /absolute/agents-host.patch.yml <<EOF
- insert:
    - id: agents-host
      name: $DSH_PACKAGE/plugin.mjs
EOF
```

Then pass `--patch /absolute/agents-host.patch.yml` to the `dsh` command below.

On Windows, `name` must be the plugin's `file:` URL rather than its path. Because DSH's
plugin loader imports `name` as an ES module specifier, Node reads a drive path such as
`C:\...` as a URL scheme (`ERR_UNSUPPORTED_ESM_URL_SCHEME`); the loader only logs that
error, so the row never loads. Print the URL with:

```sh
"$AGENTS_PYTHON" -c 'import graftling.dsh, pathlib; print((pathlib.Path(graftling.dsh.__file__).parent / "plugin.mjs").as_uri())'
```

graftling writes its own patch rows for DSH children this way on Windows. A hand-written
`--patch` file has not been run on a real Windows host; real Windows runs used
`dsh plugin add`.

## Data root and configuration

### Default: the project's `.agents-control`

When both `GRAFTLING_DSH_CONFIG` and `GRAFTLING_DATA_ROOT` are unset or empty, each main
Session's host stores its data in `<project>/.agents-control`—matching the other hosts'
default for that project. It is created when missing (only `.agents-control` is created;
the project directory itself must already exist). The host then uses no per-Runtime
settings, equivalent to configuring `{"root": "<project>/.agents-control"}`.

`<project>` is the Session's working directory as DSH records it at Session creation:

- `headless` and the TUI: the directory `dsh` was started in.
- The web interface: the Workspace folder the Session belongs to, or the directory `dsh web`
  was started in for Sessions outside any Workspace.

> Inference (source reading of DSH 0.2.2-rc.5): the rules above. Neither the TUI nor the
> web interface has been run with this plugin.

A Session that records no working directory—or records a path that is not an existing
absolute directory—gets no host, and the Session fails to start
([A refused start](#a-refused-start)). The error reads `graftling-dsh: this DSH Session
records no usable project directory (...)` and names `GRAFTLING_DATA_ROOT` and
`GRAFTLING_DSH_CONFIG` as the fix. A project directory where `.agents-control` cannot be
created is refused similarly with `Cannot create the default data root ...`. Home
directories receive no special handling: a Session started in `~` keeps its data in
`~/.agents-control`, just as Claude Code started in `~` does.

### Another directory: `GRAFTLING_DATA_ROOT`

Setting `GRAFTLING_DATA_ROOT` to an absolute directory replaces `<project>/.agents-control`
for every Session of that DSH process. It is the single shared variable across all hosts
(Claude Code, Codex, Pi, and DSH) and the preferred way to choose the data root:

```sh
export GRAFTLING_DATA_ROOT=/absolute/agents-data
```

The directory is created when missing; a relative value or one that cannot be created
stops startup with a message naming the variable. Because `GRAFTLING_DATA_ROOT` chooses
only the directory, per-Runtime settings still require
[`GRAFTLING_DSH_CONFIG`](#explicit-configuration-graftling_dsh_config), which wins when
both are set. Children inherit the variable like any other, though a DSH child holds
`GRAFTLING_CONNECTION`, keeping its plugin inactive ([Turning it off](#turning-it-off)).

### Sharing `.agents-control` with Claude Code

The DSH host and the [Claude Code host](claude-code.md) can serve the same project at the
same time using a shared `.agents-control` directory:

- Each main Session sees only the children it created (`status`, `wait`, notices); a child
  belonging to the other host is not found.
- Records are locked per Agent and replaced atomically, just as multiple DSH Sessions
  already share one configured root.
- The DSH host's endpoint lives under `live/dsh-host/`; it never writes Claude Code's
  `claude-host.json`, `host.log`, or `live/channel.json`. Claude Code's
  one-host-per-project check ignores DSH hosts.
- Both hosts read `config.yml`. A connection that one host lacks a driver for—or cannot
  run on this machine—stops that host's startup (`unsupported-runtime` or
  `runtime-unavailable`, naming the connection). The Claude Code host supports only Claude
  children unless its configuration adds others; the DSH host enables DSH, Claude, and
  Codex drivers by default, and Pi only with a `pi` section. In a shared `config.yml`,
  declare only connections both hosts can run, or give one host its own root.
- Archives (`save_normalized_sessions`) are stored per Session ID, so they never collide.

A Claude Code project whose `claude-host.json` sets a different `root` keeps its data
there; the DSH host does not read that file. Set `GRAFTLING_DATA_ROOT` to that `root` for
DSH—or point `GRAFTLING_DSH_CONFIG` at a configuration with the same `root`—to share it.
Using the same `GRAFTLING_DATA_ROOT` for both hosts shares one directory without either
JSON file.

### Explicit configuration: `GRAFTLING_DSH_CONFIG`

When `GRAFTLING_DSH_CONFIG` names a file, it governs every Session of that DSH regardless
of its working directory or `GRAFTLING_DATA_ROOT`. Use it when you need per-Runtime
settings ([below](#children-on-other-runtimes)). Example `/absolute/dsh-host.json`:

```json
{"root": "/absolute/agents-data"}
```

Allowed keys: `root` (required, absolute), `dsh`, `claude`, `codex`, and `pi`. Any other
key stops startup. Per-Runtime settings ([below](#children-on-other-runtimes)) require
this file.

`config.yml` for connections and presets goes in the data root; see
[Configuration](../configuration.md).

### Turning it off

Remove the plugin from the profile with `dsh plugin --profile <profile> remove
graftling-dsh` (other profiles keep it). The plugin also stays inactive inside a DSH that
is itself an Agent (`GRAFTLING_CONNECTION` or `DSH_AGENT_PACKAGE` set), regardless of
`GRAFTLING_DATA_ROOT` or `GRAFTLING_DSH_CONFIG`. Toggling the switch on the web Plugins
page has not been walked.

## Start it

```sh
env -u DEEPSEEK_BASE_URL dsh --profile headless "Your task."
```

No `GRAFTLING_PYTHON` is needed ([Which Python](#which-python-the-plugin-runs)). Add
`GRAFTLING_DATA_ROOT=/absolute/agents-data` for
[another directory](#another-directory-graftling_data_root), or
`GRAFTLING_DSH_CONFIG=/absolute/dsh-host.json` for an
[explicit configuration](#explicit-configuration-graftling_dsh_config). `env -u` affects
only this main Session's own endpoint, which DSH reads from `DEEPSEEK_BASE_URL` when its
profile names none; DSH children ignore that variable.

To continue a `headless` Session from the same directory:

```sh
env -u DEEPSEEK_BASE_URL dsh --profile headless --session-id "<session id>" "Next task."
```

### A refused start

A refused host start makes the DSH Session fail to start. Either the host prints one
`{"error": {"code", "message"}}` line or the plugin refuses before starting it, and DSH's
`agent/created` handler fails with that text. Because the plugin is on by default, this
covers missing Python interpreters, Sessions without a usable working directory, and
uncreatable `.agents-control` paths. Observed in `headless`: the run prints only
`dsh: graftling-dsh: ...` with the message and exits `1`; the task does not run. Fix the
cause named in the message (or remove the plugin from the profile via
[Turning it off](#turning-it-off)) and start again. The TUI and web interface have not
been run with a refused start.

> Not yet walked on a real host from a uv-only install: these steps run as written in a
> clean environment. Earlier checks ran the same host against real DSH 0.2.2-alpha.2 with
> `--patch`.

## See that it worked

- The model can call the `subagents` tool through the MCP server `graftling`, exposed as
  `mcp__graftling__subagents`.
- Ask it to use the `subagents` tool (not DSH's own subagents) to create a Claude child
  that answers with one word, and to `wait` for it before ending the task.
- A notice appears in the Session as `<agent> · completed` above the answer rendered as
  Markdown; DSH's native card underneath holds the model text
  `[Graftling notice from <agent> · completed · execution <execution>]`, the answer, and a
  `Facts:` line.
- `status` shows `last_result.notification: delivered` and `state: standby`.

## Children on other Runtimes

`create`'s `runtime` selects the driver. `dsh` and `claude` need no extra setup. A DSH
child runs on the `deepseek-official` provider unless its connection names another
DSH-served provider (such as `opencode-go` or `openrouter`, with that connection's
`api_key_env`), in an isolated generated DSH home unless the connection declares `home`,
using the key from the environment—see
[A DSH child's provider, home and key](../configuration.md#a-dsh-childs-provider-home-and-key)
for details and what is not yet walked. The sections below configure defaults for each:

```json
{
  "root": "/absolute/agents-data",
  "dsh": {"sandbox": "workspace-write", "api_key_env": "DEEPSEEK_API_KEY"},
  "claude": {"model": "claude-sonnet-5-5"},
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
    "executable": "/absolute/path/to/pi",
    "provider": "deepseek",
    "model": "deepseek-flash",
    "agent_dir": "/absolute/home/.pi/agent",
    "instructions": "",
    "worktree_access": "read",
    "api_key_env": "DEEPSEEK_API_KEY",
    "sandbox_python": "/absolute/pi-sandbox/venv/bin/python",
    "sandbox_path": "/absolute/pi-sandbox/srt/node_modules/.bin:/absolute/node/bin:/absolute/ripgrep/bin:/usr/bin:/bin:/usr/sbin:/sbin"
  }
}
```

- `dsh`: `sandbox` defaults to `read-only`, and `model` defaults to the parent's current
  one.
- `claude`: accepts the keys of the
  [Claude host's `settings`](claude-code.md#minimal-configuration). Children default to read
  access. Needs Claude Code 2.1.299 or later.
- `codex`: takes the JSON format read by [`graftling.codex.host --settings`](codex.md).
  Without it, a Codex `create` fails with `invalid-config`.
- `pi`: the full Pi child request; every field above except `api_key_env` is required, and
  `worktree_path` is set to the host's working directory. Without it, a Pi `create` fails
  with `unsupported-runtime`. It requires
  [what a Pi child needs](pi.md#what-a-pi-child-needs), and the data root must sit outside
  the directory the Pi child works in.

Set `model` on `create` to override the model for one child.

> Not yet walked on a real host: Codex, DSH, and Pi children under this host. Claude
> children have run on a real host.

## Upgrade

1. Upgrade your uv installation as in the [README](../../README.md#install)
   (`uv tool upgrade graftling` when installed without a tag). The installation stays in
   the same directory, so the profile's link keeps pointing at it.
2. Run `dsh plugin add "$DSH_PACKAGE"` again for each profile so DSH reads the new
   bundle's version and patch (required whenever uv picks a different Python minor version,
   which moves `$DSH_PACKAGE`). With `--patch`, use the updated `$DSH_PACKAGE`.
3. Start DSH with the same configuration. Reopening a Session binds a new host, which
   delivers each held notice once.

> Not yet walked on a real host: running `dsh plugin add` over an earlier install of this
> package.

## Limits

- Notices reach a running parent on its next step, after the current model response or tool
  call finishes.
- A `headless` DSH exits once its task goes idle without waiting for graftling children,
  stopping any active children. A parent that needs a child's answer within its task must
  call `wait` before ending it; later notices arrive when you resume the Session.
- While DSH or the Session is stopped, notices are held instead of delivered. On resume,
  each arrives once unless the parent already read it via `status` or `wait`.
- A notice admitted between the `headless` runner's final Session write and its exit may
  not reach the Session file even though it remains marked `delivered` (this is in
  upstream DSH).
- Any Agent the host cannot confirm stopped is named in a `stop-unconfirmed` line on
  stderr, the host exits non-zero, and the plugin writes that text to the DSH logger. The
  Session does not show it; inspect child state through `status` on the next host.
- `subagents` calls run sequentially on this host.
- The DSH driver runs `deepseek-official`, or another provider the installed DSH serves
  from its pi-ai catalog when the connection names it and its `api_key_env`; a provider
  without `api_key_env`, or one DSH does not serve, is refused. Because such a child has
  no `DEEPSEEK_API_KEY`, DSH's web search fails unless the connection's `pass_env` adds it;
  web fetch still works
  ([Configuration](../configuration.md#a-dsh-childs-provider-home-and-key)).
- `DEEPSEEK_BASE_URL` and `DEEPSEEK_SEARCH_BASE_URL` do not route a DSH child. Declare
  `base_url` on the connection or in the DSH settings instead. When `DEEPSEEK_API_KEY` is
  used as that connection's key at another origin, web search goes to that same endpoint
  and DSH's Search and Fetch API provider is disabled; to keep official search alongside a
  gateway, store the gateway's key in another variable.
- Native DSH subagents get no host and no `subagents` tool.
