"""Hand a running Antigravity host the ``agentapi`` environment it was not started with (674).

Real ``agy`` starts a workspace plugin's MCP server with no ``ANTIGRAVITY_*``
variable and no ``agentapi`` on ``PATH``. Two processes Antigravity starts are
expected to have them: a managed Sidecar (``<gemini config>/sidecars/<id>/sidecar.json``,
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
``run_command`` runs, refuses sockets but allows FIFOs in the workspace and
``/tmp``. A FIFO passes data through a kernel buffer only, so the token never
reaches a regular file; neither side logs a value.

One exchange:

1. the caller locks byte 0 of the lock file (one exchange at a time) and byte
   ``nonce`` = :func:`lock_byte` of its request: ``2**32`` plus the first 8
   bytes of the SHA-256 of the request's other four fields (canonical JSON),
   modulo ``2**62 - 2**32``, so ``2**32 <= nonce < 2**62``; it keeps both until the reply;
2. it opens the reply FIFO for reading and writes one JSON line
   ``{"nonce", "host", "conversation", "replace", "variables"}``, after a newline
   that ends any line a killed caller left unfinished, to the request FIFO;
3. the host answers ``{"nonce", "registered"}`` or ``{"nonce", "error"}`` on the
   reply FIFO, and the caller keeps only the line with its own nonce.

The host recomputes ``nonce`` from the content it received and takes the
caller's PID from the kernel: the owner of the record lock on that byte. A
process that learns another caller's byte cannot have different content
attributed to it, since that content names another byte; locking a byte itself
makes it the owner. The host accepts the request only when ``host`` names this
host's channel address (this host instance), the Antigravity process that
started the host is alive, the owner descends from that process and not from
the host itself (no child Agent or tool the host started), a ``conversation``
(the caller's ``ANTIGRAVITY_CONVERSATION_ID``) is the served one once one is
bound, and the ``agentapi`` executable is safe to run outside the sandbox
(:func:`graftling.antigravity.push.executable_problem`). The conversation check
guards honest callers only: a caller may leave the variable out. No other
process's memory or environment is read.
"""
from __future__ import annotations

import errno
import hashlib
import json
import os
from pathlib import Path
import select
import stat
import sys
import threading
import time
from typing import TYPE_CHECKING, Iterable, Mapping
from uuid import UUID

from graftling.child_env import is_antigravity_name
from graftling.claude.host import live_channel
from graftling.claude.plugin import _existing_document, write_text_atomically
from graftling.process import process_alive, process_ancestors
from graftling.tool import AgentsError
from . import push as _push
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
# A request line longer than this is dropped, up to its newline.
REQUEST_LIMIT = 1 << 16
# The range of a request's lock byte: byte 0 is the exchange lock.
NONCE_LOW, NONCE_HIGH = 1 << 32, 1 << 62
EXCHANGE_TIMEOUT = 10.0
CONTENT_KEYS = ('host', 'conversation', 'replace', 'variables')
REQUEST_KEYS = frozenset({'nonce', *CONTENT_KEYS})


def handshake_paths(channel_file: Path) -> tuple[Path, Path, Path]:
    """Return the lock file, request FIFO and reply FIFO of the host that publishes ``channel_file``."""
    channel_file = Path(channel_file)
    return tuple(channel_file.with_name(channel_file.name + suffix) for suffix in SUFFIXES)


def handshake_variables(environment: Mapping[str, str]) -> dict[str, str]:
    """The variables a registration passes: ``ANTIGRAVITY_*`` but the caller's own step, and ``PATH``."""
    return {name: value for name, value in environment.items()
            if is_antigravity_name(name) and name.upper() not in CALLER_ONLY or name.upper() == 'PATH'}


def lock_byte(request: Mapping[str, object]) -> int:
    """The byte a request's caller locks: derived from ``host``, ``conversation``, ``replace`` and ``variables``."""
    canonical = json.dumps({key: request[key] for key in CONTENT_KEYS}, sort_keys=True, separators=(',', ':'),
                           ensure_ascii=True)
    digest = hashlib.sha256(canonical.encode('ascii')).digest()
    return NONCE_LOW + int.from_bytes(digest[:8], 'big') % (NONCE_HIGH - NONCE_LOW)


def _log(line: str) -> None:
    """Write one time-stamped line, without values, to stderr (the host's ``host.log``)."""
    print(time.strftime('%Y-%m-%dT%H:%M:%S%z'), line, file=sys.stderr, flush=True)


def _errno_name(error: OSError) -> str:
    """The symbolic ``errno`` of ``error`` (``EPERM``), else its type name."""
    return errno.errorcode.get(error.errno or 0, type(error).__name__)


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
    untrusted
        Directories a sandboxed process may write, such as the project; an
        ``agentapi`` there is refused. The temporary directories
        (:func:`graftling.antigravity.push.temporary_directories`) are always added.

    POSIX only. Existing entries of the same names (left by a host that was
    killed) are replaced. Every request writes one ``host.log`` line naming
    the outcome, never a value; so does the answering thread if it ends on an error.
    """

    def __init__(self, channel_file: Path, push: NoticePush, *, address: str, parent: int,
                 started: float | None, untrusted: Iterable[Path] = ()) -> None:
        """Create the entries and start answering."""
        self.paths = handshake_paths(channel_file)
        self.push, self.address, self.parent, self.started = push, address, parent, started
        self.untrusted = [Path(path) for path in untrusted] + _push.temporary_directories()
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
        """Answer each request line until :meth:`close`; an oversized line is dropped up to its newline."""
        pending, dropping = b'', False
        while not self._stop.is_set():
            try:
                if not select.select([self._request], [], [], 0.2)[0]:
                    continue
                chunk = os.read(self._request, REQUEST_LIMIT)
            except (BlockingIOError, InterruptedError):
                continue
            except OSError as error:
                if not self._stop.is_set():
                    _log(f'subagents-notice agentapi handshake stopped: {_errno_name(error)}; register-agentapi '
                         'cannot reach this host until it restarts')
                return
            pending += chunk
            while b'\n' in pending:
                line, pending = pending.split(b'\n', 1)
                if dropping:
                    dropping = False
                elif line.strip():
                    self._answer(line)
            if len(pending) > REQUEST_LIMIT:
                pending, dropping = b'', True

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
        if request['nonce'] != lock_byte(request):
            raise AgentsError('authority-denied', "The request names a lock byte its content does not give, so it "
                                                  "is not attributed to that lock's owner.")
        from graftling.connection import record_lock_owner
        try:
            pid = record_lock_owner(self._lock, request['nonce'], 1)
        except AgentsError:
            raise AgentsError('authority-denied', "No live process holds the lock this request's content names: "
                                                  'its caller is gone, or another process wrote it.') from None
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
        agentapi = AgentapiEnvironment(handshake_variables(request['variables']), untrusted=self.untrusted)
        problem = agentapi.unsafe()
        if problem is not None:
            raise AgentsError('authority-denied', 'The agentapi executable is refused, since this host would run '
                                                  f'it outside any sandbox: {problem}.')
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


def _open_private(path: Path, flags: int, kind: int) -> int:
    """Open ``path`` without following a link; refuse the descriptor unless it is of ``kind``, ours and 0600."""
    try:
        descriptor = os.open(path, flags | os.O_NOFOLLOW)
    except FileNotFoundError:
        raise AgentsError('host-unavailable', f'{path} is missing: the subagents host of this project is not '
                                              'running, or it does not take an agentapi handshake.') from None
    except OSError as error:
        if error.errno == errno.ENXIO:
            raise AgentsError('host-unavailable', 'The subagents host does not read its handshake; it is not '
                                                  'running.') from None
        if error.errno == errno.ELOOP:
            raise AgentsError('authority-denied', f'{path} is a link, so nothing was written to it.') from None
        raise
    metadata = os.fstat(descriptor)
    if (stat.S_IFMT(metadata.st_mode) != kind or metadata.st_uid != os.getuid()
            or metadata.st_mode & 0o077):
        os.close(descriptor)
        raise AgentsError('authority-denied', f'{path} is not a mode 0600 entry of this user that the subagents '
                                              'host made, so nothing was written to it.')
    return descriptor


def _lock(descriptor: int, start: int, deadline: float) -> None:
    """Take the record lock on byte ``start``, waiting until ``deadline`` while another exchange holds it."""
    while True:
        try:
            fcntl.lockf(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB, 1, start)
            return
        except OSError as error:
            if error.errno not in (errno.EACCES, errno.EAGAIN):
                raise AgentsError('operation-failed', "The system refused a record lock on the handshake's lock "
                                                      f'file ({_errno_name(error)}); the agentapi handshake needs '
                                                      'one, and this environment (a sandbox?) does not allow '
                                                      'it.') from None
            if time.monotonic() >= deadline:
                raise AgentsError('operation-failed', 'Another agentapi handshake holds the host; try '
                                                      'again.') from None
            time.sleep(0.05)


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
        Whether a usable environment the host already holds is replaced (the
        ``register-agentapi`` command does, so a fresh shell's values refresh it).
    timeout
        Seconds to wait for the exchange lock and for the reply, each.

    Returns
    -------
    bool
        Whether the host took the environment (``False``: it kept a usable one).

    Raises
    ------
    AgentsError
        For every failure of the exchange, never another exception:
        ``invalid-input`` naming what the environment lacks (never a value),
        ``host-unavailable`` when no live host takes a handshake,
        ``authority-denied`` for an entry that is not this user's 0600 one of
        its kind (nothing is written to it), ``unsupported-platform`` on
        Windows, the host's refusal, or ``operation-failed`` for a refused
        record lock, any other system error (named by its ``errno``) or no
        answer in time.
    """
    if os.name == 'nt':
        raise AgentsError('unsupported-platform', 'The agentapi handshake uses POSIX FIFOs; Windows has none.')
    environment = os.environ if environment is None else environment
    variables = handshake_variables(environment)
    missing = AgentapiEnvironment(variables).missing()
    if missing:
        raise AgentsError('invalid-input', f"This environment lacks {', '.join(missing)}: run the command where "
                                           "Antigravity gives them (a conversation's run_command or a Sidecar).")
    endpoint = live_channel(Path(channel_file))
    if endpoint is None:
        raise AgentsError('host-unavailable', f'No live subagents host publishes {channel_file}: open the project '
                                              'in Antigravity first.')
    lock, request, reply = handshake_paths(channel_file)
    conversation = next((value for name, value in environment.items() if name.upper() == CONVERSATION), None)
    document = {'host': endpoint['address'], 'conversation': conversation, 'replace': replace,
                'variables': variables}
    nonce = lock_byte(document)
    deadline = time.monotonic() + timeout
    descriptors: list[int] = []
    step = 'opening its lock file'
    try:
        descriptors.append(_open_private(lock, os.O_RDWR, stat.S_IFREG))
        step = 'locking'
        _lock(descriptors[0], 0, deadline)
        _lock(descriptors[0], nonce, deadline)
        step = 'opening its reply FIFO'
        descriptors.append(_open_private(reply, os.O_RDONLY | os.O_NONBLOCK, stat.S_IFIFO))
        step = 'opening its request FIFO'
        writer = _open_private(request, os.O_WRONLY | os.O_NONBLOCK, stat.S_IFIFO)
        step = 'writing the request'
        try:
            os.set_blocking(writer, True)
            data = b'\n' + json.dumps({'nonce': nonce, **document}).encode() + b'\n'
            while data:
                data = data[os.write(writer, data):]
        finally:
            os.close(writer)
        step = 'reading the reply'
        answer = _reply(descriptors[1], nonce, deadline)
    except OSError as error:
        raise AgentsError('operation-failed', f'The agentapi handshake failed while {step}: '
                                              f'{_errno_name(error)}.') from None
    finally:
        for descriptor in reversed(descriptors):
            os.close(descriptor)
    if 'error' in answer:
        raise AgentsError(answer['error'].get('code', 'operation-failed'), answer['error'].get('message', ''))
    return answer['registered'] is True


def _reply(descriptor: int, nonce: int, deadline: float) -> dict:
    """Read reply lines until the one for ``nonce``; raise when ``deadline`` passes first.

    A FIFO whose writer is closed reads as ended at once (``select`` would not
    wait), so an empty read sleeps briefly instead.
    """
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

    Says on stderr that it watches, then checks ``channel_file`` every
    ``interval`` seconds; for each host instance (channel address) it registers
    once with ``replace`` false, so a host that holds a usable environment
    keeps it. A host that is not ready yet, does not answer or fails the
    exchange in any other way is tried again; one that refuses is not. It
    returns 0 when ``stop`` is set or its parent process ends; at once when the
    environment lacks a variable, after saying which on stderr. It starts no
    process, never creates a conversation and opens no socket. Lines on stderr
    never hold a value.
    """
    environment = os.environ if environment is None else environment
    missing = AgentapiEnvironment(handshake_variables(environment)).missing()
    if missing:
        _log(f"subagents sidecar: this environment lacks {', '.join(missing)}; nothing to register.")
        return 0
    stop = stop or threading.Event()
    parent = os.getppid()
    done, reported = None, None
    _log('subagents sidecar: watching for the subagents host of this project')
    while not stop.is_set() and os.getppid() == parent:
        endpoint = live_channel(Path(channel_file))
        address = endpoint.get('address') if endpoint else None
        if address and address != done:
            try:
                taken = register_agentapi(channel_file, environment, replace=False)
            except Exception as error:  # noqa: BLE001 - a Sidecar keeps watching; one host never ends it
                code = error.code if isinstance(error, AgentsError) else type(error).__name__
                if reported != (address, code):
                    reported = (address, code)
                    message = error.message if isinstance(error, AgentsError) else 'unexpected failure'
                    _log(f'subagents sidecar: the host did not take agentapi: {code}: {message}')
                if isinstance(error, AgentsError) and code not in ('host-unavailable', 'operation-failed'):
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
        write_text_atomically(config, json.dumps(document, indent=2) + '\n')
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
