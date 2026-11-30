"""Hand this shell's Antigravity ``agentapi`` to the project's live subagents host (standard library only).

``python3 -I register_agentapi.py --config <host configuration>``. This file is
the caller side of the agentapi handshake for graftling and for every host built
on it: :func:`graftling.antigravity.register_agentapi` runs :func:`register`
from here, and ``configuration --write`` copies this file unchanged into the
host's workspace plugin as ``register_agentapi.py``. That copy imports nothing
but the standard library (Python 3.9 or later), so macOS Seatbelt's standard
sandbox can run it with the system ``/usr/bin/python3`` even where it refuses
the host's own virtual environment.

It reads the host configuration's ``channel_file``, then hands the
``ANTIGRAVITY_*`` variables of its environment (but ``ANTIGRAVITY_CONVERSATION_ID``
and ``ANTIGRAVITY_SOURCE_METADATA``) and ``PATH`` to the live host over the
0600 FIFOs beside that file: it locks byte 0 of ``<channel_file>.agentapi-lock``
and byte :func:`lock_byte` of its request, checks each opened entry (kind, owner,
mode 0600), writes a newline and one JSON line ``{"nonce", "host",
"conversation", "replace", "variables"}`` to ``<channel_file>.agentapi-in`` and
reads the line with its nonce from ``<channel_file>.agentapi-out``. It prints
one line and exits 0 when the host took them or already held them, or prints
``register-agentapi failed: <code>: <message>`` to stderr and exits 1; no
output ever holds a variable's value.
"""
from __future__ import annotations

import argparse
import errno
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import sys
import time

try:
    import fcntl
except ImportError:  # Windows: no handshake
    fcntl = None

# The suffixes of the handshake's lock file, request FIFO and reply FIFO beside the channel file.
SUFFIXES = ('.agentapi-lock', '.agentapi-in', '.agentapi-out')
# The caller's step, not the transport: these variables are never registered.
CALLER_ONLY = frozenset({'ANTIGRAVITY_CONVERSATION_ID', 'ANTIGRAVITY_SOURCE_METADATA'})
CONVERSATION = 'ANTIGRAVITY_CONVERSATION_ID'
AGENTAPI_EXE, LS_ADDRESS, CSRF_TOKEN = 'ANTIGRAVITY_AGENTAPI_EXE', 'ANTIGRAVITY_LS_ADDRESS', 'ANTIGRAVITY_CSRF_TOKEN'
# The range of a request's lock byte: byte 0 is the exchange lock.
NONCE_LOW, NONCE_HIGH = 1 << 32, 1 << 62
EXCHANGE_TIMEOUT = 10.0
CONTENT_KEYS = ('host', 'conversation', 'replace', 'variables')
TOOK = 'register-agentapi: the subagents host took agentapi; it pushes notices into the served conversation now.'
KEPT = 'register-agentapi: the subagents host already holds agentapi.'


class HandshakeError(Exception):
    """A failed exchange: a ``code`` and a ``message`` that hold no variable value."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f'{code}: {message}')
        self.code, self.message = code, message


def handshake_paths(channel_file) -> tuple:
    """Return the lock file, request FIFO and reply FIFO of the host that publishes ``channel_file``."""
    channel_file = Path(channel_file)
    return tuple(channel_file.with_name(channel_file.name + suffix) for suffix in SUFFIXES)


def handshake_variables(environment) -> dict:
    """The variables a registration passes: ``ANTIGRAVITY_*`` but the caller's own step, and ``PATH``."""
    return {name: value for name, value in environment.items()
            if name.upper().startswith('ANTIGRAVITY_') and name.upper() not in CALLER_ONLY or name.upper() == 'PATH'}


def lock_byte(request) -> int:
    """``2**32`` plus the first 8 bytes of SHA-256 of the canonical JSON of the request's content, modulo ``2**62 - 2**32``."""
    canonical = json.dumps({key: request[key] for key in CONTENT_KEYS}, sort_keys=True, separators=(',', ':'),
                           ensure_ascii=True)
    digest = hashlib.sha256(canonical.encode('ascii')).digest()
    return NONCE_LOW + int.from_bytes(digest[:8], 'big') % (NONCE_HIGH - NONCE_LOW)


def missing(variables) -> list:
    """Name what a registration needs and ``variables`` lack: ``agentapi`` and the two ``ANTIGRAVITY_*`` names."""
    values = {name.upper(): value for name, value in variables.items()}
    named = values.get(AGENTAPI_EXE)
    found = named if named and os.path.isfile(named) else shutil.which('agentapi', path=values.get('PATH'))
    return ([] if found else ['agentapi']) + [name for name in (LS_ADDRESS, CSRF_TOKEN) if not values.get(name)]


def live_channel(channel_file):
    """The channel record while its host holds the lock on its control directory, else ``None``."""
    try:
        endpoint = json.loads(Path(channel_file).read_text(encoding='utf-8'))
        address = endpoint['address']
    except (OSError, ValueError, KeyError, TypeError):
        return None
    try:
        descriptor = os.open(address, os.O_RDONLY | os.O_DIRECTORY)
    except (FileNotFoundError, NotADirectoryError):
        return None
    except OSError:
        return endpoint  # Unobservable here: never take a live host for a dead one.
    try:
        fcntl.flock(descriptor, fcntl.LOCK_SH | fcntl.LOCK_NB)
    except OSError:
        return endpoint  # Held by the host (or unobservable).
    else:
        fcntl.flock(descriptor, fcntl.LOCK_UN)
        return None
    finally:
        os.close(descriptor)


def _errno_name(error: OSError) -> str:
    """The symbolic ``errno`` of ``error`` (``EPERM``), else its type name."""
    return errno.errorcode.get(error.errno or 0, type(error).__name__)


def _open_private(path, flags: int, kind: int) -> int:
    """Open ``path`` without following a link; refuse the descriptor unless it is of ``kind``, ours and 0600."""
    try:
        descriptor = os.open(path, flags | os.O_NOFOLLOW)
    except FileNotFoundError:
        raise HandshakeError('host-unavailable', f'{path} is missing: the subagents host of this project is not '
                                                 'running, or it does not take an agentapi handshake.') from None
    except OSError as error:
        if error.errno == errno.ENXIO:
            raise HandshakeError('host-unavailable', 'The subagents host does not read its handshake; it is not '
                                                     'running.') from None
        if error.errno == errno.ELOOP:
            raise HandshakeError('authority-denied', f'{path} is a link, so nothing was written to it.') from None
        raise
    metadata = os.fstat(descriptor)
    if stat.S_IFMT(metadata.st_mode) != kind or metadata.st_uid != os.getuid() or metadata.st_mode & 0o077:
        os.close(descriptor)
        raise HandshakeError('authority-denied', f'{path} is not a mode 0600 entry of this user that the '
                                                 'subagents host made, so nothing was written to it.')
    return descriptor


def _lock(descriptor: int, start: int, deadline: float) -> None:
    """Take the record lock on byte ``start``, waiting until ``deadline`` while another exchange holds it."""
    while True:
        try:
            fcntl.lockf(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB, 1, start)
            return
        except OSError as error:
            if error.errno not in (errno.EACCES, errno.EAGAIN):
                raise HandshakeError('operation-failed', "The system refused a record lock on the handshake's "
                                                         f'lock file ({_errno_name(error)}); the agentapi handshake '
                                                         'needs one, and this environment (a sandbox?) does not '
                                                         'allow it.') from None
            if time.monotonic() >= deadline:
                raise HandshakeError('operation-failed', 'Another agentapi handshake holds the host; try '
                                                         'again.') from None
            time.sleep(0.05)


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
    raise HandshakeError('operation-failed', 'The subagents host did not answer the agentapi handshake in time.')


def register(channel_file, environment=None, *, replace: bool = True, timeout: float = EXCHANGE_TIMEOUT) -> bool:
    """Register the ``agentapi`` variables of ``environment`` (``os.environ``) with the live host of ``channel_file``.

    Returns whether the host took them (``False``: it kept a usable one).
    Raises :class:`HandshakeError` for every failure, never another exception.
    """
    if fcntl is None:
        raise HandshakeError('unsupported-platform', 'The agentapi handshake uses POSIX FIFOs; Windows has none.')
    environment = os.environ if environment is None else environment
    variables = handshake_variables(environment)
    lacking = missing(variables)
    if lacking:
        raise HandshakeError('invalid-input', f"This environment lacks {', '.join(lacking)}: run the command where "
                                              "Antigravity gives them (a conversation's run_command or a Sidecar).")
    endpoint = live_channel(channel_file)
    if endpoint is None:
        raise HandshakeError('host-unavailable', f'No live subagents host publishes {channel_file}: open the '
                                                 'project in Antigravity first.')
    lock, request, reply = handshake_paths(channel_file)
    conversation = next((value for name, value in environment.items() if name.upper() == CONVERSATION), None)
    document = {'host': endpoint['address'], 'conversation': conversation, 'replace': replace,
                'variables': variables}
    nonce = lock_byte(document)
    deadline = time.monotonic() + timeout
    descriptors = []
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
        raise HandshakeError('operation-failed', f'The agentapi handshake failed while {step}: '
                                                 f'{_errno_name(error)}.') from None
    finally:
        for descriptor in reversed(descriptors):
            os.close(descriptor)
    if 'error' in answer:
        failure = answer['error'] if isinstance(answer['error'], dict) else {}
        raise HandshakeError(str(failure.get('code', 'operation-failed')), str(failure.get('message', '')))
    return answer.get('registered') is True


def main(argv=None) -> int:
    """``--config <host configuration>``: register, print one line, return the exit code."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--config', required=True, help='the host configuration holding channel_file')
    options = parser.parse_args(argv)
    try:
        try:
            configuration = json.loads(Path(options.config).read_text(encoding='utf-8'))
            channel_file = configuration['channel_file']
            if not isinstance(channel_file, str) or not os.path.isabs(channel_file):
                raise ValueError('channel_file is not an absolute path')
        except (OSError, ValueError, KeyError, TypeError) as error:
            raise HandshakeError('invalid-config', f'{options.config}: {type(error).__name__}') from None
        taken = register(channel_file)
    except HandshakeError as error:
        print(f'register-agentapi failed: {error.code}: {error.message}', file=sys.stderr)
        return 1
    except Exception as error:  # noqa: BLE001 - one clear line, never a traceback that might hold a value
        print(f'register-agentapi failed: operation-failed: {type(error).__name__}', file=sys.stderr)
        return 1
    print(TOOK if taken else KEPT)
    return 0


if __name__ == '__main__':
    sys.exit(main())
