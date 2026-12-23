"""Best-effort, idempotent cleanup of native Runtime child Session storage.

Removes only native Runtime artifacts strictly attributable to an explicit
``(runtime, session_id)`` pair (Antigravity, Codex, Claude Code, DSH, Pi).
Never reads, copies or deletes user credentials, and never deletes or modifies
graftling's own normalized Session v5 archives.
"""
from __future__ import annotations

import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
from typing import Any

from graftling.child_env import child_environment
from graftling.models import RUNTIMES, _run_async

CLEANUP_TIMEOUT = 30.0
_HEX64 = re.compile(r'^[0-9a-f]{64}$')
_ARCHIVE_HEADER_PREFIX = b'{"archiveVersion":1,"header":'


def _validate_inputs(runtime: str, session_id: str) -> None:
    """Validate ``runtime`` and ``session_id`` before touching any native path or CLI."""
    if runtime not in RUNTIMES:
        raise ValueError('Choose claude, codex, pi, dsh or antigravity.')
    if (not isinstance(session_id, str) or not session_id or session_id in {'.', '..'}
            or any(character in session_id for character in ('/', '\\', '\x00'))):
        raise ValueError('A valid native Session ID is required.')


def _is_v5_archive(path: Path) -> bool:
    """Return whether ``path`` is a graftling normalized Session v5 archive (never deleted)."""
    try:
        resolved = path.resolve()
    except OSError:
        resolved = path
    if (resolved.name == 'session.jsonl'
            and _HEX64.fullmatch(resolved.parent.name) is not None
            and resolved.parent.parent.name == 'sessions'):
        return True
    try:
        if path.is_file() and not path.is_symlink():
            with path.open('rb') as stream:
                return stream.read(len(_ARCHIVE_HEADER_PREFIX)) == _ARCHIVE_HEADER_PREFIX
    except OSError:
        return False
    return False


def _remove_entry(path: Path, removed: list[str], errors: list[str]) -> None:
    """Remove one regular file, symlink or directory safely; never delete a Session v5 archive."""
    if not path.exists() and not path.is_symlink():
        return
    if _is_v5_archive(path):
        return
    try:
        if path.is_symlink() or not path.is_dir():
            path.unlink()
        else:
            shutil.rmtree(path)
        removed.append(str(path))
    except FileNotFoundError:
        return
    except OSError as error:
        errors.append(f'{type(error).__name__}: {error}')


def _add_target(candidate: Path, targets: list[Path], seen: set[Path]) -> None:
    """Append ``candidate`` once if it exists (or is a symlink) and is not a Session v5 archive."""
    if (not candidate.exists() and not candidate.is_symlink()) or _is_v5_archive(candidate):
        return
    try:
        key = candidate.resolve()
    except OSError:
        key = candidate
    if key not in seen:
        seen.add(key)
        targets.append(candidate)


def _remove_targets(runtime: str, session_id: str, targets: list[Path]) -> dict[str, Any]:
    """Remove collected filesystem ``targets`` and return the normalized cleanup receipt."""
    removed: list[str] = []
    errors: list[str] = []
    for path in targets:
        _remove_entry(path, removed, errors)
    status = 'cleaned' if removed else ('error' if errors else 'already_absent')
    return {
        'runtime': runtime, 'session_id': session_id, 'status': status,
        'method': 'filesystem' if removed else 'none',
        'removed': removed, 'error': '; '.join(errors) if status == 'error' else None,
    }


def _matches_jsonl_id(path: Path, session_id: str) -> bool:
    """Whether ``path`` is a ``.jsonl`` file strictly named for ``session_id``."""
    if path.suffix != '.jsonl':
        return False
    stem = path.stem
    return stem == session_id or stem.endswith('-' + session_id) or stem.endswith('_' + session_id)


def _agy_clean_argv(executable: str, session_id: str) -> list[str]:
    """Build ``agy conversations clean --yes <session_id>`` (wrapped via cmd.exe for Windows ``.cmd``/``.bat``)."""
    command = [executable, 'conversations', 'clean', '--yes', session_id]
    if os.name == 'nt' and Path(executable).suffix.lower() in ('.cmd', '.bat'):
        return [os.environ.get('COMSPEC') or 'cmd.exe', '/d', '/s', '/c', *command]
    return command


def _antigravity_targets(app_data: Path, session_id: str) -> list[Path]:
    """Return the per-session native Antigravity paths strictly scoped to ``session_id``."""
    return [
        app_data / 'brain' / session_id,
        app_data / 'conversations' / f'{session_id}.pb',
        app_data / 'annotations' / f'{session_id}.pbtxt',
        app_data / 'implicit' / f'{session_id}.pb',
    ]


def _cleanup_antigravity(
    session_id: str,
    *,
    executable: str | None,
    runtime_home: Path | None,
    session_file: Path | None,
    timeout: float,
    conversation_endpoint: tuple[str, str] | None = None,
) -> dict[str, Any]:
    """Remove one Antigravity conversation from isolated/default app-data storage and CLI/service."""
    from graftling.antigravity.acp import (
        CHILD_APP_DATA_DIR, CONVERSATION_SERVICE_TIMEOUT, DEFAULT_APP_DATA_DIR, _conversation_endpoint,
        agy_executable, app_data_path, child_launch_environment, delete_conversation,
    )
    from graftling.member_processes import new_marker

    removed: list[str] = []
    errors: list[str] = []
    methods: list[str] = []

    if runtime_home is not None:
        targets = _antigravity_targets(runtime_home, session_id)
        for path in targets:
            _remove_entry(path, removed, errors)
        if session_file is not None and not _is_v5_archive(session_file):
            if (session_file.name == session_id or session_file.parent.name == session_id
                    or _matches_jsonl_id(session_file, session_id)):
                _remove_entry(session_file, removed, errors)
        still_present = any(path.exists() or path.is_symlink() for path in targets)
        status = 'cleaned' if removed else ('error' if still_present and errors else 'already_absent')
        return {
            'runtime': 'antigravity', 'session_id': session_id, 'status': status,
            'method': 'filesystem' if removed else 'none',
            'removed': removed, 'error': '; '.join(errors) if status == 'error' else None,
        }

    # Default (runtime_home is None): clean managed graftling-children first, then default antigravity-cli
    # if it holds matching files or nothing was found in graftling-children (legacy/checker sessions).
    child_targets = _antigravity_targets(app_data_path(CHILD_APP_DATA_DIR), session_id)
    default_targets = _antigravity_targets(app_data_path(DEFAULT_APP_DATA_DIR), session_id)
    child_removed_before = len(removed)
    for path in child_targets:
        _remove_entry(path, removed, errors)
    cleaned_in_children = len(removed) > child_removed_before
    if cleaned_in_children:
        methods.append('filesystem')

    default_existed = [path for path in default_targets if path.exists() or path.is_symlink()]
    ls_deleted = False
    if default_existed or not cleaned_in_children:
        endpoint = conversation_endpoint or _conversation_endpoint()
        if endpoint is not None:
            if delete_conversation(session_id, address=endpoint[0], csrf_token=endpoint[1],
                                   timeout=min(timeout, CONVERSATION_SERVICE_TIMEOUT)):
                ls_deleted = True
                methods.append('conversation-service-delete')
        exe = agy_executable(executable)
        if exe is not None:
            methods.append('agy-conversations-clean')
            try:
                done = subprocess.run(
                    _agy_clean_argv(exe, session_id),
                    env=child_launch_environment({}, new_marker()),
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    text=True,
                    encoding='utf-8',
                    timeout=timeout,
                )
                if done.returncode == 0:
                    for path in default_existed:
                        if not path.exists() and not path.is_symlink():
                            removed.append(str(path))
                    if not default_existed:
                        output = ((done.stdout or '') + (done.stderr or '')).lower()
                        if (any(word in output for word in ('deleted', 'cleaned', 'removed'))
                                and '0 conversation' not in output):
                            removed.append(session_id)
                else:
                    errors.append(f'agy conversations clean exited with code {done.returncode}')
            except subprocess.TimeoutExpired:
                errors.append(f'agy conversations clean timed out after {timeout:g}s')
            except OSError as error:
                errors.append(f'{type(error).__name__}: {error}')
        # Real agy conversations clean leaves brain/<id> on disk; always remove remaining targets.
        fs_before = len(removed)
        for path in default_targets:
            _remove_entry(path, removed, errors)
        if len(removed) > fs_before and 'filesystem' not in methods:
            methods.append('filesystem')

    if session_file is not None and not _is_v5_archive(session_file):
        if (session_file.name == session_id or session_file.parent.name == session_id
                or _matches_jsonl_id(session_file, session_id)):
            fs_before = len(removed)
            _remove_entry(session_file, removed, errors)
            if len(removed) > fs_before and 'filesystem' not in methods:
                methods.append('filesystem')

    if ls_deleted and not removed:
        removed.append(session_id)

    still_present = any(path.exists() or path.is_symlink() for path in (*child_targets, *default_targets))
    if removed:
        status = 'cleaned'
    elif still_present and errors:
        status = 'error'
    else:
        status = 'already_absent'
    return {
        'runtime': 'antigravity', 'session_id': session_id, 'status': status,
        'method': '+'.join(methods) if methods else 'none',
        'removed': removed, 'error': '; '.join(errors) if status == 'error' else None,
    }


def _codex_rollouts(home: Path, session_id: str, session_file: Path | None) -> list[Path]:
    """Return existing Codex rollout files strictly matching ``session_id``."""
    found: list[Path] = []
    seen: set[Path] = set()
    for folder in (home / 'sessions', home / 'archived_sessions'):
        if not folder.is_dir():
            continue
        try:
            for path in folder.rglob(f'*{session_id}.jsonl'):
                if _matches_jsonl_id(path, session_id):
                    _add_target(path, found, seen)
        except OSError:
            continue
    if session_file is not None and _matches_jsonl_id(session_file, session_id):
        _add_target(session_file, found, seen)
    return found


def _codex_has_db_row(home: Path, session_id: str) -> bool:
    """Return whether a Codex SQLite database in ``home`` has a non-archived row for ``session_id`` (read-only)."""
    if not home.is_dir():
        return False
    for db_path in sorted(home.glob('state_*.sqlite')):
        connection = None
        try:
            connection = sqlite3.connect(f'{db_path.as_uri()}?mode=ro', uri=True, timeout=2.0)
            try:
                row = connection.execute(
                    'SELECT 1 FROM threads WHERE id = ? AND COALESCE(archived, 0) = 0 LIMIT 1',
                    (session_id,),
                ).fetchone()
            except sqlite3.OperationalError:
                row = connection.execute(
                    'SELECT 1 FROM threads WHERE id = ? LIMIT 1',
                    (session_id,),
                ).fetchone()
            if row is not None:
                return True
        except sqlite3.Error:
            continue
        finally:
            if connection is not None:
                connection.close()
    return False


def _codex_cleanup_environment(home: Path) -> dict[str, str | None]:
    """Scrubbed environment overrides for short-lived Codex cleanup app-server (keeps CODEX_HOME only)."""
    kept = child_environment(os.environ)
    return {**{name: None for name in os.environ if name not in kept}, **kept, 'CODEX_HOME': str(home)}


def _cleanup_codex(
    session_id: str,
    *,
    executable: str | None,
    runtime_home: Path | None,
    cwd: Path | None,
    session_file: Path | None,
    timeout: float,
) -> dict[str, Any]:
    """Delete (else archive) one Codex thread via app-server and/or unlink its rollout file."""
    home = runtime_home if runtime_home is not None else Path(os.environ.get('CODEX_HOME') or Path.home() / '.codex')
    rollouts = _codex_rollouts(home, session_id, session_file)
    has_db = _codex_has_db_row(home, session_id)
    if not rollouts and not has_db:
        return {
            'runtime': 'codex', 'session_id': session_id, 'status': 'already_absent',
            'method': 'none', 'removed': [], 'error': None,
        }

    removed: list[str] = []
    errors: list[str] = []
    method = 'none'
    rpc_acted = False
    exe = executable if (executable and Path(executable).is_file()) else shutil.which(executable or 'codex')

    if exe is None and has_db:
        errors.append('codex executable not found')
    elif exe is not None and home.is_dir():
        from graftling.codex.app_server import CodexAppServer, CodexRPCError
        from graftling.runtime import RuntimeAdapterError

        work_dir = cwd if (cwd is not None and cwd.is_dir()) else home

        async def _rpc_cleanup() -> str:
            async with CodexAppServer(
                cwd=work_dir,
                command=(exe, 'app-server', '--listen', 'stdio://'),
                environment=_codex_cleanup_environment(home),
                request_timeout=min(timeout, 15.0),
                experimental_api=True,
            ) as server:
                try:
                    await server.delete_session(session_id)
                    return 'codex-thread-delete'
                except CodexRPCError:
                    await server.archive_session(session_id)
                    return 'codex-thread-archive'

        try:
            method = _run_async(_rpc_cleanup)
            rpc_acted = True
            for path in rollouts:
                if not path.exists():
                    removed.append(str(path))
            if not removed and has_db:
                removed.append(session_id)
        except (RuntimeAdapterError, OSError, ValueError) as error:
            errors.append(f'{type(error).__name__}: {error}')

    # Remove any remaining matching rollout files (for example when codex is absent or archived only).
    fs_before = len(removed)
    for path in _codex_rollouts(home, session_id, session_file):
        _remove_entry(path, removed, errors)
    if len(removed) > fs_before and not rpc_acted:
        method = 'filesystem'

    remaining = _codex_rollouts(home, session_id, session_file)
    remaining_db = _codex_has_db_row(home, session_id)
    if removed or rpc_acted:
        status = 'cleaned'
    elif (remaining or remaining_db) and errors:
        status = 'error'
    else:
        status = 'already_absent'
    return {
        'runtime': 'codex', 'session_id': session_id, 'status': status,
        'method': method, 'removed': removed, 'error': '; '.join(errors) if status == 'error' else None,
    }


def _cleanup_claude(
    session_id: str,
    *,
    runtime_home: Path | None,
    session_file: Path | None,
) -> dict[str, Any]:
    """Remove only ``<session_id>.jsonl`` (and its sibling ``<session_id>/`` folder) under Claude's projects dir."""
    home = runtime_home if runtime_home is not None else Path(os.environ.get('CLAUDE_CONFIG_DIR') or Path.home() / '.claude')
    projects = home / 'projects'
    targets: list[Path] = []
    seen: set[Path] = set()

    if projects.is_dir():
        _add_target(projects / f'{session_id}.jsonl', targets, seen)
        _add_target(projects / session_id, targets, seen)
        try:
            for entry in sorted(projects.iterdir()):
                if entry.is_dir() and not entry.is_symlink():
                    _add_target(entry / f'{session_id}.jsonl', targets, seen)
                    _add_target(entry / session_id, targets, seen)
        except OSError:
            pass
    if session_file is not None and session_file.name == f'{session_id}.jsonl':
        _add_target(session_file, targets, seen)
    return _remove_targets('claude', session_id, targets)


def _cleanup_dsh(
    session_id: str,
    *,
    runtime_home: Path | None,
    session_file: Path | None,
) -> dict[str, Any]:
    """Remove native DSH session storage strictly matching ``session_id`` without touching user config or auth."""
    home = runtime_home if runtime_home is not None else Path(os.environ.get('DSH_HOME') or Path.home() / '.dsh')
    targets: list[Path] = []
    seen: set[Path] = set()

    def scan_root(root: Path) -> None:
        if not root.is_dir():
            return
        try:
            for entry in root.rglob(session_id):
                if entry.name == session_id:
                    _add_target(entry, targets, seen)
            for suffix in ('.jsonl', '.json', '.jsonl.gz'):
                for entry in root.rglob(f'{session_id}{suffix}'):
                    if entry.name == f'{session_id}{suffix}':
                        _add_target(entry, targets, seen)
        except OSError:
            pass

    for folder in (home / 'sessions', home / 'data' / 'sessions', home / 'dsh-native'):
        scan_root(folder)
    if session_file is not None:
        if session_file.is_dir() and not session_file.is_symlink():
            if session_file.name == session_id:
                _add_target(session_file, targets, seen)
            else:
                scan_root(session_file)
        elif session_file.exists() or session_file.is_symlink():
            if (session_file.parent.name == session_id
                    or session_file.name in (f'{session_id}.jsonl', f'{session_id}.json', f'{session_id}.jsonl.gz')):
                _add_target(session_file, targets, seen)
    return _remove_targets('dsh', session_id, targets)


def _pi_header_matches(path: Path, session_id: str) -> bool:
    """Return whether ``path`` starts with a Pi native session header for ``session_id``."""
    import json

    try:
        with path.open('r', encoding='utf-8') as stream:
            first = stream.readline(65536)
        header = json.loads(first)
    except (OSError, UnicodeError, ValueError):
        return False
    return isinstance(header, dict) and header.get('type') == 'session' and header.get('id') == session_id


def _cleanup_pi(
    session_id: str,
    *,
    runtime_home: Path | None,
    session_file: Path | None,
) -> dict[str, Any]:
    """Remove any external Pi native session file in ``PI_CODING_AGENT_DIR/sessions`` and optional native trace."""
    home = runtime_home if runtime_home is not None else Path(
        os.environ.get('PI_CODING_AGENT_DIR') or Path.home() / '.pi' / 'agent'
    )
    targets: list[Path] = []
    seen: set[Path] = set()

    sessions_dir = home / 'sessions'
    if sessions_dir.is_dir():
        try:
            for path in sessions_dir.rglob(f'*{session_id}.jsonl'):
                if _matches_jsonl_id(path, session_id):
                    _add_target(path, targets, seen)
        except OSError:
            pass
    if session_file is not None and session_file.exists() and not session_file.is_symlink():
        if _matches_jsonl_id(session_file, session_id) or (
            session_file.name == 'session.jsonl' and _pi_header_matches(session_file, session_id)
        ):
            _add_target(session_file, targets, seen)
    return _remove_targets('pi', session_id, targets)


def cleanup_native_session(
    runtime: str,
    session_id: str,
    *,
    executable: str | None = None,
    runtime_home: Path | str | None = None,
    cwd: Path | str | None = None,
    session_file: Path | str | None = None,
    timeout: float = CLEANUP_TIMEOUT,
    conversation_endpoint: tuple[str, str] | None = None,
    _conversation_endpoint: tuple[str, str] | None = None,
) -> dict[str, Any]:
    """Best-effort, idempotent removal of one native Runtime child Session.

    Removes only native Runtime storage strictly attributed to ``(runtime,
    session_id)`` across ``antigravity``, ``codex``, ``claude``, ``dsh`` and
    ``pi``. Never reads, copies or removes credentials, and never deletes
    graftling's normalized Session v5 archives.

    Parameters
    ----------
    runtime
        One of ``antigravity``, ``codex``, ``claude``, ``dsh`` or ``pi``.
    session_id
        The native Runtime Session/conversation/thread identifier.
    executable
        Optional explicit Runtime CLI path (used by ``antigravity`` and ``codex``).
    runtime_home
        Optional Runtime data/home directory override (Antigravity app-data dir,
        ``CODEX_HOME``, ``CLAUDE_CONFIG_DIR``, ``DSH_HOME``, or ``PI_CODING_AGENT_DIR``).
    cwd
        Optional working directory for Runtime CLI invocation (used by ``codex``).
    session_file
        Optional explicit native session file or directory recorded for this Session.
    timeout
        Seconds allowed for any native CLI or RPC cleanup call (default ``30.0``).
    conversation_endpoint
        Optional ``(address, csrf_token)`` pair for Antigravity's local
        ``ConversationService`` (used for best-effort ``DeleteConversation``
        before CLI/filesystem cleanup). ``_conversation_endpoint`` is retained
        as a backward-compatible alias; ``conversation_endpoint`` takes
        precedence when provided.

    Returns
    -------
    dict
        ``{"runtime", "session_id", "status", "method", "removed", "error"}``
        where ``status`` is ``"cleaned"``, ``"already_absent"`` or ``"error"``.

    Raises
    ------
    ValueError
        ``runtime`` is unsupported or ``session_id`` is empty or unsafe as a filename.
    """
    _validate_inputs(runtime, session_id)
    home = Path(runtime_home) if runtime_home is not None else None
    work_dir = Path(cwd) if cwd is not None else None
    recorded = Path(session_file) if session_file is not None else None
    if runtime == 'antigravity':
        endpoint = conversation_endpoint if conversation_endpoint is not None else _conversation_endpoint
        return _cleanup_antigravity(
            session_id,
            executable=executable,
            runtime_home=home,
            session_file=recorded,
            timeout=timeout,
            conversation_endpoint=endpoint,
        )
    if runtime == 'codex':
        return _cleanup_codex(session_id, executable=executable, runtime_home=home,
                              cwd=work_dir, session_file=recorded, timeout=timeout)
    if runtime == 'claude':
        return _cleanup_claude(session_id, runtime_home=home, session_file=recorded)
    if runtime == 'dsh':
        return _cleanup_dsh(session_id, runtime_home=home, session_file=recorded)
    return _cleanup_pi(session_id, runtime_home=home, session_file=recorded)
