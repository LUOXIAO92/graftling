# Repository guidance

## Layout

- `src/graftling/` is the Python package; `pyproject.toml` builds it. `tests/` holds the
  pytest suite.
- `README.md` is the short entry page for first-time users: what graftling is, Runtime
  support, install, the `subagents` tool, a minimal configuration, core limits and the
  documentation index.
- `docs/install/<host>.md` is one guide per host (Claude Code, Codex, Pi, DSH, Google
  Antigravity). `src/graftling/install` is a symbolic link to `docs/install`, so the
  wheel ships these guides; runtime error messages and tests name their paths, headings
  and example blocks, so keep those stable.
- `docs/configuration.md`, `docs/windows.md` and `docs/status-and-limits.md` are topic
  guides kept in the repository only; do not add them to `package-data`.
- `PUBLIC_API.md` is the stable interface and version contract, shipped in the wheel.
  `CHANGELOG.md` records what changed in each version.

## Writing user-facing documentation

`README.md` and `docs/**/*.md` describe only the current public behaviour, its
configuration and honest known limits. Keep the distinction between what was seen with
real Runtimes and what only tests show; never claim a run that did not happen.

Do not write internal Task or Issue numbers, the history of defects already fixed, what
an earlier version did, or the log of a single acceptance run into these files. Version
changes and migration notes belong in `CHANGELOG.md`. A fact that is still true after a
fix, such as a compatibility clean-up a command performs, is stated as current behaviour
without its history.
