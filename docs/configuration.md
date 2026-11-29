# Configuration

graftling reads one optional file, `config.yml`, in its data root, and the native login
state of each Runtime. It reads no other product's configuration. Without `config.yml`,
every child uses the host's settings and its Runtime's own login. Back to the
[README](../README.md).

Reading is strict: an unknown or repeated field or a wrong type stops the read, and the
message names the file and line. Each host also checks every declared connection when it
starts, so a Runtime that has no driver in that host, is not installed or is not logged
in stops the start with its own code. The exact schema is in
[`PUBLIC_API.md`](../PUBLIC_API.md) section 3.

## Data root

Every host's data root is `<project>/.agents-control` by default, where the project is
the Session's working directory, so the hosts of one project share it. To choose another
directory for every host, set one variable before starting the host:

```sh
export GRAFTLING_DATA_ROOT=/abs/agents-data   # absolute; created when missing
```

This is the preferred way to choose the directory. A host's own setting still wins when
given:

| Host | Data root, first that applies |
| --- | --- |
| Claude Code | `root` in configuration `--write`'s `<project>/.agents-control/claude-host.json` (its `GRAFTLING_CLAUDE_HOST_CONFIG`); with the marketplace plugin, `GRAFTLING_DATA_ROOT` (which then also holds `claude-host.json`); else `<project>/.agents-control` ([Claude Code](install/claude-code.md)) |
| Codex | `--directory`; `GRAFTLING_DATA_ROOT`; else `<Session cwd>/.agents-control` ([Codex](install/codex.md#local-files)) |
| Pi | `root` in the JSON file `--agents-config` names; `GRAFTLING_DATA_ROOT`; else `<project>/.agents-control` ([Pi](install/pi.md#data-root-and-configuration)) |
| DSH | `root` in the JSON file `GRAFTLING_DSH_CONFIG` names; `GRAFTLING_DATA_ROOT`; else `<project>/.agents-control` ([DSH](install/dsh.md#data-root-and-configuration)) |
| Google Antigravity | `root` in `antigravity-host.json`, which configuration `--write` puts in `GRAFTLING_DATA_ROOT` when set (then also the root), else in `<project>/.agents-control` ([Antigravity](install/antigravity.md#generate-the-plugin-files)) |

`GRAFTLING_DATA_ROOT` only chooses the directory; per-Runtime child settings stay in the
host's own file (`--agents-config`, `GRAFTLING_DSH_CONFIG`, Codex `--settings`). It is an
ordinary variable, so children inherit it; a child holds `GRAFTLING_CONNECTION` to its
owner and starts no host of its own.

A Pi child must not read the data root, so Pi children need a data root outside the
directory they work in ([What a Pi child needs](install/pi.md#what-a-pi-child-needs)).

## Connections

A connection says how to reach a Runtime. Connections are optional. Without one, a child
uses the host's settings and the Runtime's own login; for a DSH child that login is the
key in the environment, not your DSH home
([below](#a-dsh-childs-provider-home-and-key)). `api_key_env` is optional too: without it
the child keeps the variables its Runtime logs in with, such as `DEEPSEEK_API_KEY` for
DSH.

```yaml
connections:
  work-claude:
    runtime: claude
    models:
      - claude-opus-5-5
      - id: claude-sonnet-5-5
        supported_efforts: [low, high]
  deepseek-dsh:
    runtime: dsh
    provider: deepseek-official
    api_key_env: DEEPSEEK_API_KEY
  openrouter-dsh:
    runtime: dsh
    provider: openrouter          # a provider DSH routes through its pi-ai catalog
    api_key_env: OPENROUTER_API_KEY
```

`runtime` is required: `claude`, `codex`, `pi` or `dsh` (`antigravity` is refused; it is
never a child). Optional: `home` (the native home), `provider`, `base_url`, `api_key_env`
(the name of an environment variable, never a key), `pass_env`
([below](#what-a-childs-environment-holds)), `review` ([below](#review-connections)), and
`models` (without it, graftling asks the Runtime, which can make `create` take up to about
30 seconds).

### Claude connections with `base_url`

A Claude connection (or Claude host setting) with `base_url` must also name
`api_key_env`. Without it, `create`, `models` and the host's start refuse it with
`invalid-config` before starting anything, because the child's Claude Code would log in to
that endpoint with your own Claude login (environment variables, keychain or
`.credentials.json`). With it, the child reaches `base_url` with that key alone: graftling
removes your other Claude login and route variables (`ANTHROPIC_AUTH_TOKEN`,
`CLAUDE_CODE_OAUTH_TOKEN`, `ANTHROPIC_CUSTOM_HEADERS`,
`CLAUDE_CODE_USE_BEDROCK`/`_VERTEX`/`_FOUNDRY`, other keys) and starts it without your
user, project and local Claude settings files (`--setting-sources ''`), whose `env` or
`apiKeyHelper` could add another credential. graftling's own child settings still apply.
Claude Code may then also skip those sources' `CLAUDE.md` files. A connection without
`base_url` is unchanged.

### Choosing a connection: `provider`

If several connections declare one Runtime, `create` needs a preset or a `provider` that
selects one, else it fails with `ambiguous-connection`. `provider` picks the Runtime's
connection that declares exactly that `provider`; it also tells apart a model id two
providers offer. It chooses only among what this file declares: a provider no connection
of the Runtime declares fails with `invalid-provider`, so a request can never name a key
or an endpoint. With a preset, `provider` must be the one the preset's connection
declares, else `invalid-provider`. The `models` feature shows what you can choose, for
example with two Pi connections:

```yaml
connections:
  pi-deepseek:
    runtime: pi
    provider: deepseek
    api_key_env: DEEPSEEK_API_KEY
  pi-openrouter:
    runtime: pi
    provider: openrouter
    api_key_env: OPENROUTER_API_KEY
```

```json
{"action": "execute", "feature": "models", "arguments": {"runtime": "pi"}}
{"action": "execute", "feature": "create",
 "arguments": {"runtime": "pi", "provider": "openrouter", "model": "your-model",
               "instruction": "Summarize README.md."}}
```

`models` is read only and starts nothing. It lists a Runtime's connections with their
providers and models, grouped by provider; with `provider` it lists only the connections
declaring it. It shows a key's variable name, never its value. It asks each connection's
Runtime as a child of it would ask: its `home`, its `provider` (Pi and DSH list only that
provider's models; a Claude or Codex connection's models are named after it) and its key
variable (Claude, Pi with a `provider`, DSH) and `base_url` (Claude, DSH). A Claude query
with a `base_url` or key variable gets no other credential from your environment, so your
own login never reaches that endpoint; like its child, a Claude `base_url` query needs
`api_key_env`, else `invalid-config`. With no connection for the Runtime it lists the
native login, as `connection: null`.

### A DSH child's provider, home and key

- **Provider.** Without `provider`, DSH's `deepseek-official` (its `llm-deepseek` row).
  Another `provider` must be one the installed DSH serves from its pi-ai catalog, such as
  `openrouter`, `opencode-go` or `opencode` (DSH 0.2.2-rc.5 lists about forty); graftling
  asks the installed DSH with Node. The child then runs on that DSH `llm-pi-ai` route,
  keyed only by the connection's `api_key_env`, which such a connection must name: without
  it, or for a provider that DSH does not serve, `create`, the host's start and
  `discover_models` refuse it (`invalid-config`, or a `ValueError` from
  `discover_models`), so DSH never looks for that provider's key in your environment on
  its own. Its `models` are that provider's ids, such as `openai/gpt-4.1-nano`. Providers
  you set up in your own DSH are used only through a connection that names them.
- **Home.** Without `home`, each child runs on a DSH home of its own that graftling
  generates, holding only a profile (DSH's official bundles and graftling's patch) and no
  login, so your `~/.dsh` and its `.credentials.yaml` are not used. With `home`,
  `DSH_HOME` is that directory and the same patch applies.
- **Key.** From the host's environment. Without `api_key_env` the child keeps
  `DEEPSEEK_API_KEY`; with it, the child gets only that variable, and DSH reads it instead
  (missing or empty: `RUNTIME_CREDENTIAL_MISSING`). `DEEPSEEK_BASE_URL` and
  `DEEPSEEK_SEARCH_BASE_URL` are removed from the child.
- **Web search on another provider.** DSH searches through its DeepSeek route with
  `DEEPSEEK_API_KEY`, which such a child does not hold, so its web search fails for want
  of that key unless you add `DEEPSEEK_API_KEY` to the connection's `pass_env`; web fetch
  needs no key and works.
- **`base_url`.** On another provider it replaces that provider's address in DSH's catalog
  (its protocol stays the catalog's). On `deepseek-official` it replaces only that
  address, so the endpoint must serve the same API. It must be `http` or `https` with no
  user, password, query or fragment, else `ROLE_CONFIG_INVALID`. The model is then
  announced to DSH instead of read from its catalog. With the default key, web search goes
  to the same address and the DeepSeek Search and Fetch row is turned off. To keep
  official search beside a gateway, name the gateway's key in another variable.

These rules are shown by tests and by graftling's launch preparation against an installed
DSH 0.2.2-rc.5, without a model turn. Not yet run: a real DSH child's model turn with only
these sources, on any provider, and web search on another provider with
`DEEPSEEK_API_KEY` in `pass_env`. DSH itself may also read a `.env` in the child's working
directory, and with `home` that home's `.credentials.yaml` and `.env`, and a provider
signed in there through DSH's credential store; graftling only checks that those files
exist.

## What a child's environment holds

A child receives only its own connection's key. Every other variable whose name marks it
as a credential stays with the host: anything with a `_`-separated part ending in `KEY`,
`TOKEN`, `SECRET`, `PASSWORD` or `CREDENTIAL`, such as `HF_TOKEN`, `AWS_SECRET_ACCESS_KEY`
or `PGPASSWORD`. Ordinary variables such as `PATH` and `HOME` are unchanged. A connection
naming no `api_key_env` keeps the variables that Runtime logs in with, and a Runtime's own
login file is untouched. A reviewer's key is not handed to the child it judges. No child,
child MCP server or Codex tool shell receives a Google Antigravity variable
(`ANTIGRAVITY_*`), declared or not. The Python function that applies this rule is
`graftling.child_environment` ([`PUBLIC_API.md`](../PUBLIC_API.md) section 3.1).

To give a child another variable, declare its name with `pass_env`. A model cannot ask for
one through `create`, which refuses it:

```yaml
pass_env: [GH_TOKEN]              # a child with no connection
connections:
  work-claude:
    runtime: claude
    api_key_env: WORK_KEY
    pass_env: [GH_TOKEN]          # this connection's children; replaces the list above
```

Declaring a reviewer's key does not hand it over. For a DSH child to use official web
search beside a connection that names another key, declare `DEEPSEEK_API_KEY`.

This is not a guard against a model reading what it can reach. Three cases are not
protected:

- **A top-level host you start from your own shell.** Its environment is yours.
- **The child's own key.** It can still read that.
- **Plaintext files the child can read**, such as `~/.zshrc` and anything it loads, and
  shells that reload them. Pi's and DSH's shells reload none of these, and DSH removes
  credential names from its shell as well. Claude Code's has not been observed; expect any
  zsh to read `~/.zshenv`.

The rule matches names, so a URL holding a credential is not caught, and `SSH_AUTH_SOCK`
stays because Git over SSH needs it. See [`PUBLIC_API.md`](../PUBLIC_API.md) section 3.1
for the exact rule.

### A Codex child's shell

Codex reloads your dotfiles into its tool shell and writes the result in plaintext to
`$CODEX_HOME/shell_snapshots`. So graftling sets Codex's `shell_environment_policy` to
exclude credential names on every Codex child, first start and resume. Exports from
`~/.zshrc` and anything it sources, whether guarded by `[[ -o interactive ]]` or not, then
stay out of the shell and the snapshot (seen with Codex 0.164.0). What this does not stop:

- `~/.zshenv`: zsh runs it after Codex sets the environment, so exports there reach the
  shell.
- `~/.zprofile` and `~/.zlogin`, before Codex's snapshot is ready: a shell started then is
  a login shell, which runs them. The snapshot itself still leaves them out. Keep keys out
  of those files.
- The files still run. A command in them still executes; only credential names are
  filtered from what the shell keeps. The model can still read the files.
- A name the globs cannot express: a middle `KEY` part followed by a digit, such as
  `MY_KEY_2`, because that shape must spare Git's `GIT_CONFIG_KEY_0`. Such a name is still
  removed from what a child inherits; only a dotfile's export of it gets through.
- Old plaintext in a native home's `shell_snapshots` from earlier runs. graftling does not
  remove it.

The policy applies to tool shells only. Codex's own process keeps the child's key for
model access, but the child's shell does not see it. For a Codex child, a declared
credential name is sent to Codex in the Session's parameters, because the globs have no
way to spare one name. graftling writes it nowhere; whether Codex writes it into a Session
rollout during a turn has not been verified. Your own `shell_environment_policy` in the
home's `config.toml` is kept: graftling adds to your `exclude` list, and your `set` and
other fields stay.

## Models and permission modes

`model` must be a known candidate, and graftling never silently replaces it. When a
Runtime answers with another model, as with a safeguard fallback, the child ends `failed`
with `RUNTIME_REQUEST_FAILED`, and `last_result.error` names the requested model, the
observed model and the reason.

A Claude alias such as `haiku` is the one stated exception: Claude may start it as the
full id its own model catalog names for it, such as `claude-haiku-5-5`. `model` keeps the
alias, and `status` shows the full id as `resolved_model`. You can also request that full
id directly ([`PUBLIC_API.md`](../PUBLIC_API.md) section 2, rule 5).

A Claude child may also run under another permission mode than its `permission_mode`. A
narrower one, such as `default` for `auto`, where Claude asks more, lets it complete, and
`status` shows both modes as `permission_mode` for the latest execution only. A wider or
unknown one fails it with `RUNTIME_REQUEST_FAILED` ([`PUBLIC_API.md`](../PUBLIC_API.md)
section 4.1). Every other code is in [`PUBLIC_API.md`](../PUBLIC_API.md) section 1.2.

## Presets

A preset names a choice you reuse. `create` selects it with `preset` and still gives
`runtime`.

```yaml
connections:
  work-claude:
    runtime: claude
presets:
  careful:
    connection: work-claude
    model: claude-opus-5-5
    reasoning_effort: high
  quick-codex:
    runtime: codex
    reasoning_effort: low
```

A preset names exactly one of `connection` and `runtime`. An explicit `model` or
`reasoning_effort` on `create` must equal the preset's; a different value is an error,
not an override.

## Archive

```yaml
save_normalized_sessions: true
backfill_history: false
```

With `save_normalized_sessions: true`, every execution of every Runtime writes its
normalized Session to `<data root>/sessions/<sha256 of the Session ID>/session.jsonl`. The
default is `false`. Switching it back stops later saves and keeps what was written. The
format is in [`PUBLIC_API.md`](../PUBLIC_API.md) section 1.5, and `read_session` reads it.

The `session_read` feature reads the archived Session of yourself, an ancestor or a
descendant by `agent` or `session`: a Python slice of its events (`start`, `stop`; by
default the last 5), conversation text unless `content` asks for `tools` or `all`, or a
keyword `search` returning hit positions. Credentials are redacted. It needs
`save_normalized_sessions` on.

## Review connections

Where a Runtime's own approval is missing or unusable, for example through a third-party
provider, declare a reviewer on the connection. graftling does not detect this for you:
`review` is your statement that native approval cannot be relied on. A connection without
it keeps native approval and no reviewer ever runs.

```yaml
connections:
  gateway-claude:
    runtime: claude
    review: local-review
  gateway-pi:
    runtime: pi
    review: own-script
reviewers:
  local-review:
    base_url: http://127.0.0.1:1234/v1
    model: tuned-reviewer
    timeout_seconds: 20
  own-script:
    command: [/absolute/reviewer, --strict]
    timeout_seconds: 30
```

A reviewer is either a chat completions endpoint (`base_url`, `model`, optional
`api_key_env`, `json_mode`, `timeout_seconds`) or a local process (`command`, optional
`timeout_seconds`). It answers with `{"decision": "allow" | "deny" | "escalate",
"reason": "..."}`. Only `allow` lets the call run. Anything else, including a bad answer
or a failure, goes to the direct parent. The decision format is in
[`PUBLIC_API.md`](../PUBLIC_API.md) section 6.

`allow` does not change the child's native permission mode. A Claude child with
`permission_mode: default` can still raise Claude's own prompt for an allowed call.
graftling answers that prompt itself, once, when it names the same tool and input. A
prompt that names a `blocked_path`, asks to leave the sandbox or changes the input goes to
the direct parent as an ordinary permission request, which you answer with `reply`.

`create` calls the reviewer once with a harmless request. If that fails, `create` fails at
once with `review-unavailable` and the cause, and no Agent is recorded. The reviewer never
defaults to the child's own provider.

Review exempts only the `subagents` tool of the server the child registered. Every other
tool is reviewed, including a tool of the same name on another MCP server.
