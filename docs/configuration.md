# Configuration

graftling reads one optional file, `config.yml`, inside its data root, along with each
Runtime's native login state. It reads no other product's configuration. Without
`config.yml`, every child inherits the host's settings and uses its Runtime's own login.
(See the [README](../README.md) for an overview.)

Parsing is strict: unknown fields, duplicate keys, or type mismatches fail immediately
with an error naming the file and line number. Every host also validates all declared
connections at startup, so if a Runtime lacks a driver on that host, is not installed, or
is not logged in, startup fails with the corresponding error code. See
[`PUBLIC_API.md`](../PUBLIC_API.md) section 3 for the exact schema.

## Data root

By default, every host's data root is `<project>/.agents-control`, where `<project>` is
the Session's working directory, so hosts in the same project share it. To choose a
different directory for every host, set one environment variable before starting the host:

```sh
export GRAFTLING_DATA_ROOT=/abs/agents-data   # absolute; created when missing
```

This is the preferred way to relocate the data root. A host's own configuration still
takes precedence when provided:

| Host | Data root, first that applies |
| --- | --- |
| Claude Code | `root` in `<project>/.agents-control/claude-host.json` written by `configuration --write` (via `GRAFTLING_CLAUDE_HOST_CONFIG`); with the marketplace plugin, `GRAFTLING_DATA_ROOT` (which then also stores `claude-host.json`); otherwise `<project>/.agents-control` ([Claude Code](install/claude-code.md)) |
| Codex | `--directory`; then `GRAFTLING_DATA_ROOT`; otherwise `<Session cwd>/.agents-control` ([Codex](install/codex.md#local-files)) |
| Pi | `root` in the JSON file named by `--agents-config`; then `GRAFTLING_DATA_ROOT`; otherwise `<project>/.agents-control` ([Pi](install/pi.md#data-root-and-configuration)) |
| DSH | `root` in the JSON file named by `GRAFTLING_DSH_CONFIG`; then `GRAFTLING_DATA_ROOT`; otherwise `<project>/.agents-control` ([DSH](install/dsh.md#data-root-and-configuration)) |
| Google Antigravity | `root` in `antigravity-host.json`, which `configuration --write` puts in `GRAFTLING_DATA_ROOT` when set (which then also becomes the root), otherwise in `<project>/.agents-control` ([Antigravity](install/antigravity.md#generate-the-plugin-files)) |

`GRAFTLING_DATA_ROOT` sets only the data-root directory; per-Runtime child settings remain
in each host's own file (`--agents-config`, `GRAFTLING_DSH_CONFIG`, or Codex
`--settings`). Because it is a normal environment variable, child processes inherit it,
though a child carries `GRAFTLING_CONNECTION` pointing to its owner and never starts a
host of its own.

Because a Pi child must not read the data root, Pi children need a data root outside the
directory they work in ([What a Pi child needs](install/pi.md#what-a-pi-child-needs)).

## Connections

A connection defines how to reach a Runtime. Connections are optional: without one, a
child uses the host's settings and the Runtime's native login (for a DSH child, that login
comes from the environment key rather than your DSH home—see
[below](#a-dsh-childs-provider-home-and-key)). `api_key_env` is optional as well: when
omitted, the child keeps the variables its Runtime uses to log in, such as
`DEEPSEEK_API_KEY` for DSH.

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

`runtime` is required (`claude`, `codex`, `pi`, `dsh`, or `antigravity`; an `antigravity`
connection takes no `home`, `provider`, `base_url` or `api_key_env`, since agy runs with
its own login). Optional fields are `home` (the native home directory),
`provider`, `base_url`, `api_key_env` (the name of an environment variable, never a key),
`pass_env` ([below](#what-a-childs-environment-holds)), `review`
([below](#review-connections)), and `models` (when omitted, graftling queries the Runtime
directly, which can make `create` take up to about 30 seconds).

### Claude connections with `base_url`

A Claude connection (or Claude host setting) with `base_url` must also name `api_key_env`.
Otherwise `create`, `models`, and host startup refuse it with `invalid-config` before
launching anything, because Claude Code would otherwise log in to that endpoint with your
own Claude credentials (environment variables, keychain, or `.credentials.json`). When
`api_key_env` is set, the child reaches `base_url` using only that key: graftling strips
your other Claude login and routing variables (`ANTHROPIC_AUTH_TOKEN`,
`CLAUDE_CODE_OAUTH_TOKEN`, `ANTHROPIC_CUSTOM_HEADERS`,
`CLAUDE_CODE_USE_BEDROCK`/`_VERTEX`/`_FOUNDRY`, and other keys) and starts Claude Code
without your user, project, and local Claude settings files (`--setting-sources ''`),
whose `env` or `apiKeyHelper` fields could supply another credential. graftling's own
child settings still apply, though Claude Code may also skip `CLAUDE.md` files from those
excluded sources. Connections without `base_url` are unchanged.

### Choosing a connection: `provider`

When multiple connections target the same Runtime, `create` requires either a `preset` or
a `provider` that selects one; otherwise it fails with `ambiguous-connection`. `provider`
matches the Runtime connection declaring that exact `provider` value and also
disambiguates model IDs offered by two providers. Selection is limited strictly to what
`config.yml` declares: a `provider` with no matching connection fails with
`invalid-provider`, ensuring requests can never name arbitrary keys or endpoints. When
used with a preset, `provider` must match the preset connection's declared provider, or
`create` fails with `invalid-provider`. Use the `models` feature to inspect available
choices—for example, with two Pi connections:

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

`models` is read-only and starts no child processes. It lists a Runtime's connections along
with their providers and models, grouped by provider (or filtered to a single `provider`
when passed). It shows the key's variable name, never its value. It queries each
connection's Runtime just as a child of that connection would: with its `home`, `provider`
(Pi and DSH list only that provider's models, while a Claude or Codex connection's models
are named after the connection), key variable (for Claude, Pi with a `provider`, and DSH),
and `base_url` (for Claude and DSH). A Claude query with a `base_url` or key variable
receives no other credentials from your environment so your personal login never reaches
that endpoint; like its child, a Claude `base_url` query without `api_key_env` fails with
`invalid-config`. If the Runtime has no declared connections, `models` lists its native
login under `connection: null`.

### A DSH child's provider, home and key

- **Provider.** Defaults to DSH's `deepseek-official` (its `llm-deepseek` row). Any other
  `provider` must come from the installed DSH's pi-ai catalog—such as `openrouter`,
  `opencode-go`, or `opencode` (DSH 0.2.2-rc.5 lists roughly forty)—which graftling queries
  through Node. The child runs on that DSH `llm-pi-ai` route using only the key named by
  `api_key_env`, which such a connection must specify. If `api_key_env` is missing or DSH
  does not serve the provider, `create`, host startup, and `discover_models` refuse it
  (`invalid-config`, or a `ValueError` from `discover_models`), preventing DSH from looking
  up that provider's key in your environment automatically. Its `models` use that
  provider's IDs, such as `openai/gpt-4.1-nano`. Providers configured in your personal DSH
  setup are used only through a connection that names them.
- **Home.** Without `home`, each child runs in an isolated DSH home generated by graftling
  that holds only a profile (DSH's official bundles plus graftling's patch) and no login,
  leaving your `~/.dsh` and its `.credentials.yaml` unused. Setting `home` points `DSH_HOME`
  to that directory instead and applies the same patch.
- **Key.** Read from the host's environment. Without `api_key_env`, the child retains
  `DEEPSEEK_API_KEY`; with it, the child receives only that variable and DSH reads it
  instead (failing with `RUNTIME_CREDENTIAL_MISSING` if missing or empty).
  `DEEPSEEK_BASE_URL` and `DEEPSEEK_SEARCH_BASE_URL` are stripped from the child.
- **Web search on another provider.** DSH searches through its DeepSeek route using
  `DEEPSEEK_API_KEY`, which a non-DeepSeek child does not hold, so web search fails unless
  you add `DEEPSEEK_API_KEY` to the connection's `pass_env`. Web fetch needs no key and
  works regardless.
- **`base_url`.** On another provider, `base_url` replaces that provider's address in DSH's
  catalog while keeping its catalog protocol. On `deepseek-official`, it replaces only that
  address, so the endpoint must serve the same API. URLs must use `http` or `https` with
  no user, password, query, or fragment; otherwise it is refused with `ROLE_CONFIG_INVALID`. The
  model is then declared directly to DSH rather than read from its catalog. With the
  default key, web search targets the same address and the DeepSeek Search and Fetch row is
  disabled; to keep official search alongside a gateway, name the gateway's key in another
  variable.

These rules are demonstrated by tests and by graftling's launch preparation against an
installed DSH 0.2.2-rc.5, without running a model turn. Not yet run: a real DSH child
model turn on any provider using only these sources, or web search on another provider with
`DEEPSEEK_API_KEY` in `pass_env`. DSH itself may also read a `.env` file in the child's
working directory—and, when `home` is set, that home's `.credentials.yaml`, `.env`, and any
provider credentials signed in via DSH's credential store—while graftling only checks that
those files exist.

## What a child's environment holds

A child receives only its own connection's key. All other variables whose names indicate a
credential stay with the host—specifically anything containing an underscore-separated
part ending in `KEY`, `TOKEN`, `SECRET`, `PASSWORD`, or `CREDENTIAL`, such as `HF_TOKEN`,
`AWS_SECRET_ACCESS_KEY`, or `PGPASSWORD`. Ordinary variables like `PATH` and `HOME` pass
through unchanged. A connection with no `api_key_env` retains the variables its Runtime
logs in with, and native login files remain untouched. A reviewer's key is never passed to
the child it judges, and no child, child MCP server, or Codex tool shell ever receives a
Google Antigravity variable (`ANTIGRAVITY_*`), declared or not. This rule is implemented
by `graftling.child_environment` ([`PUBLIC_API.md`](../PUBLIC_API.md) section 3.1).

To give a child another variable, declare its name in `pass_env`. A model cannot request
variables through `create`, which refuses them:

```yaml
pass_env: [GH_TOKEN]              # a child with no connection
connections:
  work-claude:
    runtime: claude
    api_key_env: WORK_KEY
    pass_env: [GH_TOKEN]          # this connection's children; replaces the list above
```

Declaring a reviewer's key does not pass it to the child. For a DSH child to use official
web search alongside a connection that names another key, declare `DEEPSEEK_API_KEY`.

Environment filtering is not a guard against a model reading files it can reach on disk.
Three cases remain unprotected:

- **Top-level hosts started from your own shell:** a host inherits your shell environment.
- **The child's own key:** the child can still read that key.
- **Readable plaintext files:** files such as `~/.zshrc` and anything they load, along with
  shells that reload them. Pi and DSH shells reload none of these, and DSH strips
  credential-like names from its shell as well. Claude Code's shell behavior has not been
  observed; expect any `zsh` process to read `~/.zshenv`.

Because the rule matches variable names, credentials inside URLs are not caught.
`SSH_AUTH_SOCK` is also preserved because Git over SSH requires it. See
[`PUBLIC_API.md`](../PUBLIC_API.md) section 3.1 for the exact rule.

### A Codex child's shell

Codex reloads your dotfiles into its tool shell and writes the result in plaintext to
`$CODEX_HOME/shell_snapshots`. To prevent leaks, graftling configures Codex's
`shell_environment_policy` to exclude credential-named variables on every Codex child,
both on initial start and on resume. Exports from `~/.zshrc` and sourced files—whether
guarded by `[[ -o interactive ]]` or not—stay out of both the shell and the snapshot (seen
with Codex 0.164.0). Several caveats remain:

- `~/.zshenv` runs after Codex initializes the environment, so exports there still reach
  the shell.
- `~/.zprofile` and `~/.zlogin` run before Codex's snapshot is ready, because shells
  started then are login shells. Keep keys out of those files (the snapshot itself still
  leaves them out).
- The dotfiles still execute: commands inside them still run, only credential names are
  filtered from what the shell keeps, and the model can still read the files.
- Names that globs cannot match—specifically a middle `KEY` segment followed by a digit,
  such as `MY_KEY_2` (which must stay unblocked to spare Git's `GIT_CONFIG_KEY_0`)—are
  still stripped from what a child inherits, though dotfile exports of them get through.
- Old plaintext snapshots in a native home's `shell_snapshots` from earlier runs are not
  removed by graftling.

This policy applies to tool shells only. Codex's own process keeps the child's key for
model access while keeping it hidden from the child's shell. For a Codex child, a declared
credential name is sent to Codex in the Session parameters because globs cannot exempt a
single name. graftling writes it nowhere; whether Codex writes it into a Session rollout
during a turn has not been verified. Any `shell_environment_policy` in your home's
`config.toml` is preserved: graftling appends to your `exclude` list while leaving `set`
and all other fields intact.

## Models and permission modes

`model` must be a known candidate, and graftling never silently replaces it. When a Runtime
responds with a different model (such as a safeguard fallback), the child ends `failed`
with `RUNTIME_REQUEST_FAILED`, and `last_result.error` names the requested model, the
observed model, and the reason.

Claude model aliases such as `haiku` are the one stated exception: Claude may launch it as
the full ID listed in its catalog, such as `claude-haiku-5-5`. `model` keeps the requested
alias while `status` reports the full ID as `resolved_model`. You can also request that
full ID directly ([`PUBLIC_API.md`](../PUBLIC_API.md) section 2, rule 5).

A Claude child may also run under a different permission mode than requested in
`permission_mode`. A narrower mode—such as `default` instead of `auto`, where Claude asks
more often—still allows completion, and `status` reports both modes under
`permission_mode` for the latest execution only. A wider or unknown mode fails with
`RUNTIME_REQUEST_FAILED` ([`PUBLIC_API.md`](../PUBLIC_API.md) section 4.1). All other
error codes are listed in [`PUBLIC_API.md`](../PUBLIC_API.md) section 1.2.

## Presets

A preset defines a reusable configuration. Pass `preset` on `create` while still providing
`runtime`:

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

Each preset must specify either `connection` or `runtime`, never both. An explicit `model`
or `reasoning_effort` passed on `create` must equal the preset's; differing values raise
an error rather than overriding it.

## Archive

```yaml
save_normalized_sessions: true
backfill_history: false
```

When `save_normalized_sessions: true` is enabled, every execution on every Runtime writes
a normalized Session log to `<data root>/sessions/<sha256 of the Session ID>/session.jsonl`.
The default is `false`; switching it off stops future saves while keeping existing files.
See [`PUBLIC_API.md`](../PUBLIC_API.md) section 1.5 for the format, which `read_session`
parses.

The `session_read` feature reads archived Sessions for yourself, an ancestor, or a
descendant by `agent` or `session`. It supports slicing events (`start` and `stop`,
defaulting to the last 5), filtering via `content` (conversation text by default, or
`tools` / `all`), and keyword `search` returning match positions. Credentials are redacted.
`save_normalized_sessions` must be on to use it.

## Review connections

Where a Runtime's own approval mechanism is missing or unusable—for example through a
third-party provider—declare `review` on the connection. graftling does not infer this for
you: setting `review` is your explicit declaration that native approval cannot be relied
upon. Connections without `review` keep native approval and never invoke a reviewer.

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

A reviewer is either a chat-completions endpoint (`base_url`, `model`, optional
`api_key_env`, `json_mode`, and `timeout_seconds`) or a local process (`command` and
optional `timeout_seconds`). It must reply with `{"decision": "allow" | "deny" |
"escalate", "reason": "..."}`. Only `allow` permits the call to run; anything else,
including a malformed answer or a failure, escalates to the direct parent. The decision
schema is in [`PUBLIC_API.md`](../PUBLIC_API.md) section 6.

`allow` does not change the child's native permission mode. A Claude child with
`permission_mode: default` may still raise Claude's own prompt for an allowed call;
graftling answers that prompt itself once when it names the same tool and input. A prompt
that names a `blocked_path`, requests to leave the sandbox, or alters the input escalates
to the direct parent as an ordinary permission request, which you answer with `reply`.

`create` probes the reviewer once with a harmless request. If that probe fails, `create`
fails immediately with `review-unavailable` and the cause, recording no Agent. The
reviewer never falls back to the child's own provider.

Review exempts only the `subagents` tool on the server registered for that child. Every
other tool is reviewed, including a tool of the same name on another MCP server.
