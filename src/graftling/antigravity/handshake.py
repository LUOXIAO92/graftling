"""Hand a running Antigravity host the ``agentapi`` environment it was not started with (674).

Real ``agy`` starts a workspace plugin's MCP server with no ``ANTIGRAVITY_*``
variable and no ``agentapi`` on ``PATH`` (Task 672). Two processes Antigravity
starts do have them: a managed Sidecar (``<gemini config>/sidecars/<id>/sidecar.json``,
enabled in ``<gemini config>/config.json``) and the top-level conversation's
``run_command`` shell. Either hands them to the project's live host with
:func:`register_agentapi`; the host's :class:`AgentapiHandshake` checks the
caller and gives them to its :class:`graftling.antigravity.NoticePush`, in memory.

The handshake is three entries beside the host's channel file, each mode 0600,
created by the host when it starts serving and removed when it stops:

- ``<channel file>.agentapi-lock``: an empty regular file for POSIX record locks;
- ``<channel file>.agentapi-in``: a FIFO the host reads requests from;
- ``<channel file>.agentapi-out``: a FIFO the host writes replies to.

No socket is used: macOS Seatbelt's standard sandbox, where a conversation's
``run_command`` runs, refuses sockets but allows FIFOs in the workspace. A FIFO
passes data through a kernel buffer only, so the token never reaches a regular
file; neither side logs a value.

One exchange:

1. the caller locks byte 0 of the lock file (one exchange at a time) and byte
   ``nonce``, a random number from ``2**32``, which it keeps until the reply;
2. it opens the reply FIFO for reading and writes one JSON line
   ``{"nonce", "host", "conversation", "replace", "variables"}`` to the request FIFO;
3. the host answers ``{"nonce", "registered"}`` or ``{"nonce", "error"}`` on the
   reply FIFO, and the caller keeps only the line with its own nonce.

The host takes the caller's PID from the kernel: the owner of the lock on byte
``nonce``, so a request cannot borrow another caller's lock. It accepts the
request only when ``host`` names this host's channel address (this host
instance, not an earlier one), the Antigravity process that started the host is
alive, the caller descends from that process and not from the host itself (so
no child Agent or tool the host started can register an ``agentapi`` of its own
choosing), a ``conversation`` (``ANTIGRAVITY_CONVERSATION_ID`` of the caller) is
the conversation the host serves once one is bound, and the variables are
usable (:meth:`AgentapiEnvironment.missing`). No other process's memory or
environment is read.
"""
from __future__ import annotations

import errno
import hashlib
import json
import os
from pathlib import Path
import secrets
import select
import stat
import sys
import threading
import time
from typing import TYPE_CHECKING, Mapping
from uuid import UUID

from graftling.child_env import is_antigravity_name
from graftling.claude.host import live_channel
from graftling.claude.plugin import _existing_document
from graftling.process import process_alive, process_ancestors
from graftling.tool import AgentsError
from .push import AgentapiEnvironment

if os.name != 'nt':
    import fcntl

if TYPE_CHECKING:
    from .push import NoticePush

# The suffixes of the handshake's lock file, request FIFO and reply FIFO beside the channel file.
SUFFIXES = ('.agentapi-lock', '.agentapi-in', '.agentapi-out')
# The caller's step, not the transport: these variables are never registered.
CALLER_ONLY = frozenset({'ANTIGRAVITY_CONVERSATION_ID', 'ANTIGRAVITY_SOURCE_METADATA'})
CONVERSATION = 'ANTIGRAVITY_CONVERSATION_ID'
# A request line longer than this is dropped unread.
REQUEST_LIMIT = 1 << 16
# The lowest and the bound of a caller's nonce: byte 0 is the exchange lock.
NONCE_LOW, NONCE_HIGH = 1 << 32, 1 << 62
EXCHANGE_TIMEOUT = 10.0
REQUEST_KEYS = frozenset({'nonce', 'host', 'conversation', 'replace', 'variables'})


def handshake_paths(channel_file: Path) -> tuple[Path, Path, Path]:
    """Return the lock file, request FIFO and reply FIFO of the host that publishes ``channel_file``."""
    channel_file = Path(channel_file)
    return tuple(channel_file.with_name(channel_file.name + suffix) for suffix in SUFFIXES)


def handshake_variables(environment: Mapping[str, str]) -> dict[str, str]:
    """The variables a registration passes: ``ANTIGRAVITY_*`` but the caller's own step, and ``PATH``."""
    return {name: value for name, value in environment.items()
            if is_antigravity_name(name) and name.upper() not in CALLER_ONLY or name.upper() == 'PATH'}


def _log(line: str) -> None:
    """Write one time-stamped line, without values, to stderr (the host's ``host.log``)."""
    print(time.strftime('%Y-%m-%dT%H:%M:%S%z'), line, file=sys.stderr, flush=True)


def _private(path: Path, kind: int) -> None:
    """Refuse ``path`` unless it is of ``kind``, this user's, and closed to everyone else."""
    try:
        metadata = os.lstat(path)
    except FileNotFoundError:
        raise AgentsError('host-unavailable', f'{path} is missing: the subagents host of this project is not '
                                              'running, or it does not take an agentapi handshake.') from None
    if (stat.S_IFMT(metadata.st_mode) != kind or metadata.st_uid != os.getuid()
            or metadata.st_mode & 0o077):
        raise AgentsError('authority-denied', f'{path} is not a mode 0600 entry of this user that the subagents '
                                              'host made, so nothing was written to it.')


class AgentapiHandshake:
    """The host's end of the handshake: create its three entries, answer requests, remove them at :meth:`close`.

    Parameters
    ----------
    channel_file
        The channel file this host published; the entries go beside it.
    push
        The host's notice push; an accepted request calls its :meth:`NoticePush.register`.
    address
        This host's channel address, which a request must name.
    parent
        The Antigravity process that started this host.
    started
        A time at or after ``parent`` was known alive, so a reused PID is refused.

    POSIX only. Existing entries of the same names (left by a host that was
    killed) are replaced. Every request writes one ``host.log`` line naming
    the outcome, never a value.
    """

    def __init__(self, channel_file: Path, push: NoticePush, *, address: str, parent: int,
                 started: float | None) -> None:
        """Create the entries and start answering."""
        self.paths = handshake_paths(channel_file)
        self.push, self.address, self.parent, self.started = push, address, parent, started
        lock, request, reply = self.paths
        for path in self.paths:
            path.unlink(missing_ok=True)
        self._lock = os.open(lock, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        try:
            os.fchmod(self._lock, 0o600)
            for fifo in (request, reply):
                os.mkfifo(fifo, 0o600)
                os.chmod(fifo, 0o600)
            # Read and write: the request FIFO always has a writer, so a read never sees an end of file.
            self._request = os.open(request, os.O_RDWR | os.O_NONBLOCK | os.O_NOFOLLOW)
        except BaseException:
            os.close(self._lock)
            for path in self.paths:
                path.unlink(missing_ok=True)
            raise
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name='antigravity-agentapi-handshake', daemon=True)
        self._thread.start()

    def __enter__(self) -> AgentapiHandshake:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def close(self) -> None:
        """Stop answering and remove the three entries."""
        self._stop.set()
        self._thread.join(5)
        for path in self.paths:
            path.unlink(missing_ok=True)
        for descriptor in (self._request, self._lock):
            try:
                os.close(descriptor)
            except OSError:
                pass

    def _run(self) -> None:
        """Answer each request line until :meth:`close`."""
        pending = b''
        while not self._stop.is_set():
            if not select.select([self._request], [], [], 0.2)[0]:
                continue
            try:
                pending += os.read(self._request, REQUEST_LIMIT)
            except (BlockingIOError, InterruptedError):
                continue
            except OSError:
                return
            while b'\n' in pending:
                line, pending = pending.split(b'\n', 1)
                self._answer(line)
            if len(pending) > REQUEST_LIMIT:
                pending = b''

    def _answer(self, line: bytes) -> None:
        """Check one request, register its environment, and write the reply for its nonce."""
        nonce = None
        try:
            request = json.loads(line)
            if isinstance(request, dict):
                nonce = request.get('nonce')
            reply = {'registered': self._register(request)}
            _log(f"subagents-notice agentapi handshake {'registered' if reply['registered'] else 'kept the registered one'}")
        except AgentsError as error:
            reply = {'error': {'code': error.code, 'message': error.message}}
            _log(f'subagents-notice agentapi handshake refused: {error.message}')
        except Exception as error:  # noqa: BLE001 - a malformed request is refused, the handshake goes on
            reply = {'error': {'code': 'invalid-input', 'message': f'The handshake request is malformed '
                                                                   f'({type(error).__name__}).'}}
            _log(f'subagents-notice agentapi handshake refused: malformed request ({type(error).__name__})')
        if not isinstance(nonce, int):
            return
        try:
            descriptor = os.open(self.paths[2], os.O_WRONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
        except OSError:
            return  # The caller stopped waiting.
        try:
            os.write(descriptor, json.dumps({'nonce': nonce, **reply}).encode() + b'\n')
        except OSError:
            pass
        finally:
            os.close(descriptor)

    def _register(self, request: object) -> bool:
        """Verify the caller of ``request`` and register its variables; return whether they were taken."""
        if (not isinstance(request, dict) or set(request) != REQUEST_KEYS or type(request['nonce']) is not int
                or not NONCE_LOW <= request['nonce'] < NONCE_HIGH or not isinstance(request['host'], str)
                or request['replace'] not in (True, False) or not isinstance(request['variables'], dict)
                or not all(isinstance(key, str) and isinstance(value, str)
                           for key, value in request['variables'].items())
                or request['conversation'] is not None and not _conversation(request['conversation'])):
            raise AgentsError('invalid-input', 'Expected one agentapi handshake request.')
        if request['host'] != self.address:
            raise AgentsError('authority-denied', 'The request names another subagents host instance; run the '
                                                  'command again.')
        from graftling.connection import record_lock_owner
        pid = record_lock_owner(self._lock, request['nonce'], 1)
        if not process_alive(self.parent, self.started):
            raise AgentsError('authority-denied', f'The Antigravity process (pid {self.parent}) that started this '
                                                  'host has ended; this host takes no agentapi.')
        chain = process_ancestors(pid)
        if os.getpid() in chain:
            raise AgentsError('authority-denied', 'The caller runs under this subagents host (a child Agent or one '
                                                  'of its tools); only Antigravity itself gives the host agentapi.')
        if self.parent not in chain[1:]:
            raise AgentsError('authority-denied', f'The caller (pid {pid}) was not started by the Antigravity '
                                                  f'process (pid {self.parent}) that started this host.')
        calls = self.push.calls
        with calls.lock:
            served = calls.served
        if request['conversation'] is not None and served is not None and request['conversation'] != served:
            raise AgentsError('authority-denied', 'The caller runs in a conversation this host does not serve; '
                                                  'only the served conversation or a Sidecar registers agentapi.')
        agentapi = AgentapiEnvironment(handshake_variables(request['variables']))
        missing = agentapi.missing()
        if missing:
            raise AgentsError('invalid-input', f"The caller's environment lacks {', '.join(missing)}.")
        return self.push.register(agentapi, replace=request['replace'])


def _conversation(value: object) -> bool:
    """Whether ``value`` is a conversation id in canonical UUID form."""
    try:
        return isinstance(value, str) and str(UUID(value)) == value
    except ValueError:
        return False


def register_agentapi(
    channel_file: Path,
    environment: Mapping[str, str] | None = None,
    *,
    replace: bool = True,
    timeout: float = EXCHANGE_TIMEOUT,
) -> bool:
    """Register this process's ``agentapi`` environment with the live host that publishes ``channel_file``.

    Parameters
    ----------
    channel_file
        The host's channel file (``channel_file`` of its configuration).
    environment
        Where the variables come from; ``os.environ`` by default.
    replace
        Whether a usable environment the host already holds is replaced.
    timeout
        Seconds to wait for the exchange lock and for the reply, each.

    Returns
    -------
    bool
        Whether the host took the environment (``False``: it kept a usable one).

    Raises
    ------
    AgentsError
        ``invalid-input`` naming what the environment lacks (never a value),
        ``host-unavailable`` when no live host takes a handshake,
        ``unsupported-platform`` on Windows, the host's refusal, or
        ``operation-failed`` when it does not answer in time.
    """
    if os.name == 'nt':
        raise AgentsError('unsupported-platform', 'The agentapi handshake uses POSIX FIFOs; Windows has none.')
    environment = os.environ if environment is None else environment
    variables = handshake_variables(environment)
    missing = AgentapiEnvironment(variables).missing()
    if missing:
        raise AgentsError('invalid-input', f"This environment lacks {', '.join(missing)}: run the command where "
                                           'Antigravity gives them (a conversation\'s run_command or a Sidecar).')
    endpoint = live_channel(Path(channel_file))
    if endpoint is None:
        raise AgentsError('host-unavailable', f'No live subagents host publishes {channel_file}: open the project '
                                              'in Antigravity first.')
    lock, request, reply = handshake_paths(channel_file)
    _private(lock, stat.S_IFREG)
    _private(request, stat.S_IFIFO)
    _private(reply, stat.S_IFIFO)
    conversation = next((value for name, value in environment.items() if name.upper() == CONVERSATION), None)
    nonce = NONCE_LOW + secrets.randbelow(NONCE_HIGH - NONCE_LOW)
    deadline = time.monotonic() + timeout
    descriptors = [os.open(lock, os.O_RDWR | os.O_NOFOLLOW)]
    try:
        while True:
            try:
                fcntl.lockf(descriptors[0], fcntl.LOCK_EX | fcntl.LOCK_NB, 1, 0)
                break
            except OSError as error:
                if error.errno not in (errno.EACCES, errno.EAGAIN) or time.monotonic() >= deadline:
                    raise AgentsError('operation-failed', 'Another agentapi handshake holds the host; try again.') from None
                time.sleep(0.05)
        fcntl.lockf(descriptors[0], fcntl.LOCK_EX | fcntl.LOCK_NB, 1, nonce)
        descriptors.append(os.open(reply, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW))
        try:
            writer = os.open(request, os.O_WRONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
        except OSError as error:
            if error.errno == errno.ENXIO:
                raise AgentsError('host-unavailable', 'The subagents host does not read its handshake; it is not '
                                                      'running.') from None
            raise
        try:
            os.set_blocking(writer, True)
            data = json.dumps({'nonce': nonce, 'host': endpoint['address'], 'conversation': conversation,
                               'replace': replace, 'variables': variables}).encode() + b'\n'
            while data:
                data = data[os.write(writer, data):]
        finally:
            os.close(writer)
        answer = _reply(descriptors[1], nonce, deadline)
    finally:
        for descriptor in reversed(descriptors):
            os.close(descriptor)
    if 'error' in answer:
        raise AgentsError(answer['error'].get('code', 'operation-failed'), answer['error'].get('message', ''))
    return answer['registered'] is True


def _reply(descriptor: int, nonce: int, deadline: float) -> dict:
    """Read reply lines until the one for ``nonce``; raise when ``deadline`` passes first."""
    pending = b''
    while time.monotonic() < deadline:
        try:
            chunk = os.read(descriptor, 4096)
        except BlockingIOError:
            chunk = b''
        pending += chunk
        while b'\n' in pending:
            line, pending = pending.split(b'\n', 1)
            try:
                answer = json.loads(line)
            except ValueError:
                continue
            if isinstance(answer, dict) and answer.get('nonce') == nonce:
                return answer
        if not chunk:
            time.sleep(0.02)
    raise AgentsError('operation-failed', 'The subagents host did not answer the agentapi handshake in time.')


def run_sidecar(
    channel_file: Path,
    environment: Mapping[str, str] | None = None,
    *,
    interval: float = 1.0,
    stop: threading.Event | None = None,
) -> int:
    """Register this Sidecar's ``agentapi`` with each new live host of ``channel_file`` that has none.

    Watches ``channel_file`` every ``interval`` seconds; for each host instance
    (channel address) it registers once with ``replace`` false, so a host that
    holds a usable environment keeps it. A host that is not ready yet or does
    not answer is tried again; one that refuses is not. It returns 0 when ``stop`` is set or
    its parent process ends; at once when the environment lacks a variable,
    after saying which on stderr. It starts no process, never creates a
    conversation and opens no socket. Lines on stderr never hold a value.
    """
    environment = os.environ if environment is None else environment
    missing = AgentapiEnvironment(handshake_variables(environment)).missing()
    if missing:
        _log(f"subagents sidecar: this environment lacks {', '.join(missing)}; nothing to register.")
        return 0
    stop = stop or threading.Event()
    parent = os.getppid()
    done, reported = None, None
    while not stop.is_set() and os.getppid() == parent:
        endpoint = live_channel(Path(channel_file))
        address = endpoint.get('address') if endpoint else None
        if address and address != done:
            try:
                taken = register_agentapi(channel_file, environment, replace=False)
            except AgentsError as error:
                if reported != (address, error.code):
                    reported = (address, error.code)
                    _log(f'subagents sidecar: the host did not take agentapi: {error.code}: {error.message}')
                if error.code not in ('host-unavailable', 'operation-failed'):
                    done = address  # Refused: this host instance is not asked again.
            else:
                done = address
                _log('subagents sidecar: ' + ('registered agentapi with the host' if taken
                                              else 'the host already holds agentapi'))
        stop.wait(interval)
    return 0


# ---------------------------------------------------------------- the managed Sidecar's configuration


def default_gemini_config_dir() -> Path:
    """Antigravity's user configuration directory, ``~/.gemini/config``, read when called."""
    return Path.home() / '.gemini' / 'config'


def sidecar_id(name: str, project: Path) -> str:
    """A Sidecar id stable for ``project`` and distinct between projects: ``<name>-<16 hex digits>``."""
    digest = hashlib.sha256(os.path.abspath(project).encode('utf-8', 'surrogateescape')).hexdigest()
    return f'{name}-{digest[:16]}'


def sidecar_material(gemini_config_dir: Path, identifier: str, command: list[str], cwd: Path) -> dict[str, object]:
    """Return the managed Sidecar's two files keyed by absolute path, for ``write_adoption``; nothing is written.

    ``<gemini_config_dir>/sidecars/<identifier>/sidecar.json`` runs ``command``
    in ``cwd`` with ``restart_policy`` ``on-failure``;
    ``<gemini_config_dir>/config.json`` gets ``sidecars.<identifier>.enabled``
    ``true``, merged so every other key and Sidecar stays.

    Raises
    ------
    ValueError
        An existing ``config.json`` is not a JSON object, or its ``sidecars``
        is not one; the message names the file.
    """
    directory = Path(os.path.abspath(gemini_config_dir))
    config = directory / 'config.json'
    existing = _existing_document(config) or {}
    if not isinstance(existing.get('sidecars', {}), dict):
        raise ValueError(f'{config}: "sidecars" is not a JSON object, so it was left unchanged.')
    return {
        str(directory / 'sidecars' / identifier / 'sidecar.json'): {
            'command': command[0], 'args': command[1:], 'cwd': str(cwd), 'restart_policy': 'on-failure'},
        str(config): {'sidecars': {identifier: {'enabled': True}}},
    }


def remove_sidecar(gemini_config_dir: Path, identifier: str) -> list[str]:
    """Remove the managed Sidecar ``identifier`` and its ``config.json`` entry; return the paths changed.

    Nothing else changes: other keys and Sidecars stay, and the Sidecar's
    directory is removed only when nothing else is in it. Running it again
    changes nothing.

    Raises
    ------
    ValueError
        An existing ``config.json`` is not a JSON object; nothing is removed.
    """
    directory = Path(os.path.abspath(gemini_config_dir))
    config = directory / 'config.json'
    document = _existing_document(config)
    changed = []
    if document is not None and isinstance(document.get('sidecars'), dict) and identifier in document['sidecars']:
        del document['sidecars'][identifier]
        config.write_text(json.dumps(document, indent=2) + '\n', encoding='utf-8')
        changed.append(str(config))
    folder = directory / 'sidecars' / identifier
    if (folder / 'sidecar.json').is_file():
        (folder / 'sidecar.json').unlink()
        changed.append(str(folder / 'sidecar.json'))
    try:
        folder.rmdir()
    except OSError:
        pass
    return changed
