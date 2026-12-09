"""The Claude Code executables a Claude Code host accepts as its direct parent."""
from __future__ import annotations
import json
import os
from pathlib import Path
import shutil
import sys
from typing import Iterable

from graftling import AgentsError
from graftling.process import process_ancestors, process_executable

# The Claude Desktop App's own Claude Code on macOS: one directory per slot under
# ~/Library/Application Support/Claude/claude-code-fixed, which an App update can
# replace with a slot of another name.
DESKTOP_SLOTS = Path('Library') / 'Application Support' / 'Claude' / 'claude-code-fixed'
DESKTOP_BINARY = ('claude.app', 'Contents', 'MacOS', 'claude')


def parent_pid() -> int:
    """Return this process's parent: ``os.getppid()`` on POSIX.

    Windows keeps a dead parent's PID, which a later process can reuse, so
    there the parent counts only when it was created before this process
    (``process_ancestors``, 633); otherwise 0, which no rule accepts.
    """
    if sys.platform != 'win32':
        return os.getppid()
    chain = process_ancestors(os.getpid())
    return chain[1] if len(chain) > 1 else 0


def claude_executables() -> list[Path]:
    """Return the Claude Code executables found on this machine, each file once.

    In this order: ``claude`` on ``PATH``, ``~/.local/bin/claude``, and each
    slot of the macOS Claude Desktop App,
    ``~/Library/Application Support/Claude/claude-code-fixed/<slot>/claude.app/Contents/MacOS/claude``
    (slots sorted by name). Only executable files count. Each path is absolute
    as found, a launcher symlink not resolved; a second path to a file already
    listed is left out. Nothing is started.
    """
    home = Path.home()
    try:
        slots = sorted((home / DESKTOP_SLOTS).glob('*/' + '/'.join(DESKTOP_BINARY)))
    except OSError:
        slots = []
    found: list[Path] = []
    seen: set[Path] = set()
    for candidate in (shutil.which('claude'), home / '.local' / 'bin' / 'claude', *slots):
        if candidate is None:
            continue
        path = Path(os.path.abspath(candidate))
        try:
            if not path.is_file() or not os.access(path, os.X_OK):
                continue
        except OSError:  # unreadable: not found
            continue
        try:
            real = path.resolve()
        except OSError:  # a link this process may not read is still the executable found
            real = path
        if real not in seen:
            seen.add(real)
            found.append(path)
    return found


def configured_claude(value: object) -> list[Path]:
    """Return the executables a host configuration's ``claude`` value allows.

    The value is one absolute path, or a non-empty list of absolute paths.
    Raises ``ValueError`` for anything else.
    """
    paths = [value] if isinstance(value, str) else value
    if (not isinstance(paths, list) or not paths
            or not all(isinstance(path, str) and path for path in paths)):
        raise ValueError('"claude" must be one absolute path or a non-empty list of absolute paths.')
    if not all(os.path.isabs(path) for path in paths):
        raise ValueError('Native host paths must be absolute.')
    return [Path(path) for path in paths]


def _slot_root(path: Path) -> Path | None:
    """Return the ``claude-code-fixed`` directory of a Desktop App slot's binary, else ``None``."""
    parts = Path(os.path.normpath(path)).parts
    size = len(DESKTOP_BINARY)
    if (len(parts) < size + 3 or parts[-size:] != DESKTOP_BINARY
            or parts[-size - 2] != DESKTOP_SLOTS.name or parts[-size - 1] in ('.', '..')):
        return None
    return Path(os.path.realpath(Path(*parts[:-size - 1])))


def _allowed(actual: Path, allowed: Iterable[Path]) -> bool:
    """Whether ``actual`` is an allowed executable, or another slot of an allowed Desktop App binary."""
    real = actual.resolve()
    roots = {root for path in (actual, real) if (root := _slot_root(path)) is not None}
    for path in allowed:
        if real == Path(path).resolve():
            return True
        if roots & {root for form in (Path(path), Path(path).resolve()) if (root := _slot_root(form)) is not None}:
            return True
    return False


def claude_parent(allowed: Iterable[Path], *, stage: str = 'serve', hint: str = '') -> tuple[int, Path]:
    """Verify this process's direct parent is an allowed Claude Code; return its pid and real executable.

    The parent's real executable must be one of ``allowed``, or, for an
    allowed macOS Desktop App binary
    ``<dir>/claude-code-fixed/<slot>/claude.app/Contents/MacOS/claude``, the
    same binary in another slot of that same ``claude-code-fixed`` directory:
    an App update moves it to a new slot. Pin the returned executable for later
    checks of the same process. Nothing is read from the environment or argv.

    Raises ``AgentsError`` ``authority-denied`` otherwise. Its message starts
    with the parent's executable and the allowed ones, then ``hint`` (how to
    change them), then the facts as JSON: ``stage``, ``parent_pid``,
    ``observed_executable`` and ``allowed_executables``.
    """
    allowed = [Path(path) for path in allowed]
    parent = parent_pid()
    actual = process_executable(parent)
    if parent > 1 and actual is not None and _allowed(actual, allowed):
        return parent, actual.resolve()
    observed = str(actual) if actual is not None else 'an executable that could not be read'
    # Keep only process/path facts, never argv, environment or credentials.
    facts = {'stage': stage, 'parent_pid': parent, 'observed_executable': str(actual) if actual else None,
             'allowed_executables': [str(path) for path in allowed]}
    raise AgentsError('authority-denied', ' '.join(filter(None, [
        f'This host was started by {observed} (pid {parent}), but it accepts only a direct parent that is one '
        f"of these Claude Code executables: {', '.join(map(str, allowed))}.", hint, json.dumps(facts, sort_keys=True)])))
