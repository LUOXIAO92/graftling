"""Push pending notices into the idle served Antigravity conversation with ``agentapi send-message``.

Antigravity gives the processes it starts a command, ``agentapi``, and the
``ANTIGRAVITY_*`` variables it needs. The host keeps them in an
:class:`AgentapiEnvironment` before it removes every ``ANTIGRAVITY_*`` variable
from its own environment, so no child Agent, child MCP server or tool shell gets
one. :class:`NoticePush` then runs exactly ``agentapi send-message
[--title=<title>] <served conversation> <content>`` and nothing else: no other
recipient and never a command that creates a conversation. When
``ANTIGRAVITY_AGENTAPI_EXE`` names the ``agy`` CLI itself, that is ``agy
agentapi send-message ...``.

Real ``agy`` starts a plugin's MCP server with no ``ANTIGRAVITY_*`` variable
(Task 672), so the push may start without an environment and get one later
through :meth:`NoticePush.register`, which
:class:`graftling.antigravity.AgentapiHandshake` calls for a managed Sidecar or
a ``register-agentapi`` command run by the served conversation.
"""
from __future__ import annotations

import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
from typing import TYPE_CHECKING, Callable, Iterable, Mapping

from graftling.child_env import is_antigravity_name

if TYPE_CHECKING:
    from .host import AntigravityCalls

# The variable naming the agentapi executable, where Antigravity sets it.
AGENTAPI_EXE = 'ANTIGRAVITY_AGENTAPI_EXE'
# How long one send-message may run before it counts as failed.
SEND_TIMEOUT = 30.0
# The variables a usable environment names besides an agentapi executable.
LS_ADDRESS = 'ANTIGRAVITY_LS_ADDRESS'
CSRF_TOKEN = 'ANTIGRAVITY_CSRF_TOKEN'


def temporary_directories() -> list[Path]:
    """The system and user temporary directories a sandboxed process may write.

    ``tempfile.gettempdir()``, ``TMPDIR`` and ``/tmp``, ``/var/tmp`` with their
    ``/private`` forms (macOS), as far as they exist.
    """
    names = [tempfile.gettempdir(), os.environ.get('TMPDIR') or '', '/tmp', '/var/tmp', '/private/tmp',
             '/private/var/tmp']
    return [Path(name) for name in dict.fromkeys(names) if name and os.path.isdir(name)]


def executable_problem(path: str, untrusted: Iterable[Path]) -> str | None:
    """Why ``path`` is no ``agentapi`` to run outside a sandbox, or ``None`` when it may run.

    Refused, after resolving links: not a regular file; the file or its
    directory owned by another user than this one or root, or writable by group
    or others; or the file inside one of ``untrusted`` (the workspace and the
    temporary directories, where a sandboxed process can plant or change it).
    The reason names no path. Always ``None`` on Windows, which has no handshake.
    """
    if os.name == 'nt':
        return None
    real = os.path.realpath(path)
    try:
        if not stat.S_ISREG(os.stat(real).st_mode):
            return 'it is not a regular file'
        for each in (real, os.path.dirname(real)):
            metadata = os.stat(each)
            if metadata.st_uid not in (os.getuid(), 0):
                return 'it or its directory belongs to another user'
            if metadata.st_mode & 0o022:
                return 'it or its directory is writable by group or others'
    except OSError:
        return 'it cannot be read'
    for root in untrusted:
        root = os.path.realpath(root)
        if real == root or real.startswith(root.rstrip(os.sep) + os.sep):
            return 'it lies in the workspace or a temporary directory, where a sandboxed process can write'
    return None


class AgentapiEnvironment:
    """The start environment ``agentapi send-message`` needs, kept for the host's notice push only.

    Holds every ``ANTIGRAVITY_*`` variable (any letter case) and ``PATH`` of
    ``environment``. The values never appear in ``repr``, a log line or a
    returned reason; only :meth:`send_message` passes them, to the one
    ``agentapi`` process it starts.

    Parameters
    ----------
    environment
        The host's environment at start, before its ``ANTIGRAVITY_*`` variables
        are removed (usually ``os.environ``), or the variables a registration
        handed over.
    untrusted
        For variables a possibly sandboxed process handed over: the directories
        it may write. The ``agentapi`` found is then used only while
        :func:`executable_problem` finds nothing, checked again at every send.
        ``None`` (Antigravity's own start environment) checks nothing.
    """

    def __init__(self, environment: Mapping[str, str], *, untrusted: Iterable[Path] | None = None) -> None:
        """Copy the ``ANTIGRAVITY_*`` variables and ``PATH`` of ``environment``."""
        self._variables = {name: value for name, value in environment.items()
                           if is_antigravity_name(name) or name.upper() == 'PATH'}
        self._untrusted = None if untrusted is None else list(untrusted)

    def __repr__(self) -> str:
        """Name the kept variables, never their values."""
        return f'AgentapiEnvironment(variables={sorted(self._variables)})'

    def missing(self) -> list[str]:
        """Name what a ``send-message`` needs and this environment lacks; empty when it is usable.

        The names are ``agentapi`` (no usable ``ANTIGRAVITY_AGENTAPI_EXE`` file
        and none on ``PATH``), ``ANTIGRAVITY_LS_ADDRESS`` and
        ``ANTIGRAVITY_CSRF_TOKEN``; never a value.
        """
        values = {name.upper(): value for name, value in self._variables.items()}
        return ([] if self.executable() else ['agentapi']) + [name for name in (LS_ADDRESS, CSRF_TOKEN)
                                                              if not values.get(name)]

    def conversation_service(self) -> tuple[str, str] | None:
        """Return ``(ls_address, csrf_token)`` when both are present in memory, else ``None``."""
        values = {name.upper(): value for name, value in self._variables.items()}
        address, token = values.get(LS_ADDRESS), values.get(CSRF_TOKEN)
        return (address, token) if address and token else None

    def unsafe(self) -> str | None:
        """Why the ``agentapi`` found may not run (:func:`executable_problem`); ``None`` when it may or none is found."""
        found = self._found()
        if found is None or self._untrusted is None:
            return None
        return executable_problem(found, self._untrusted)

    def executable(self) -> str | None:
        """Return the ``agentapi`` to run: ``ANTIGRAVITY_AGENTAPI_EXE`` when it names a file, else ``PATH``'s.

        On Windows a ``.bat`` or ``.cmd`` file counts as none: ``cmd.exe`` would
        parse the notice text passed as an argument. With ``untrusted`` an
        unsafe one (:meth:`unsafe`) counts as none too.
        """
        found = self._found()
        if found is not None and self._untrusted is not None and executable_problem(found, self._untrusted):
            return None
        return found

    def _found(self) -> str | None:
        """The ``agentapi`` the variables name, before any safety check."""
        named = next((value for name, value in self._variables.items() if name.upper() == AGENTAPI_EXE), None)
        if named and Path(named).is_file():
            found = named
        else:
            path  = next((value for name, value in self._variables.items() if name.upper() == 'PATH'), None)
            found = shutil.which('agentapi', path=path)
        if found and os.name == 'nt' and Path(found).suffix.lower() in ('.bat', '.cmd'):
            return None
        return found

    def send_message(
        self,
        recipient: str,
        content: str,
        *,
        title: str | None = None,
        timeout: float = SEND_TIMEOUT,
    ) -> str | None:
        """Run ``agentapi send-message [--title=<title>] <recipient> <content>`` once.

        When the executable found is the ``agy`` CLI itself (name ``agy``, any
        suffix or letter case), it runs ``agy agentapi send-message ...``. The
        process gets this host's current environment plus the kept
        variables, and no standard stream of the host (stdout is the MCP
        channel).

        Returns
        -------
        str or None
            ``None`` when it exited with code 0; otherwise a short reason
            (``agentapi`` not found, timed out, not startable, or its exit code)
            that holds no variable value and no output of the command.
        """
        executable = self.executable()
        if executable is None:
            problem = self.unsafe()
            return (f'agentapi was refused ({problem})' if problem else
                    'agentapi was not found (no usable ANTIGRAVITY_AGENTAPI_EXE file and none on PATH)')
        # The agy CLI may name its own program in ANTIGRAVITY_AGENTAPI_EXE; that program takes
        # send-message only after its agentapi subcommand.
        subcommand = ['agentapi'] if Path(executable).stem.lower() == 'agy' else []
        command    = [executable, *subcommand, 'send-message', *([f'--title={title}'] if title else []),
                      recipient, content]
        try:
            done = subprocess.run(command, env={**os.environ, **self._variables}, stdin=subprocess.DEVNULL,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=timeout)
        except subprocess.TimeoutExpired:
            return f'agentapi send-message did not finish within {timeout:g} seconds'
        except (OSError, ValueError) as error:
            # ValueError: an argument the system cannot pass, such as notice text with a NUL character.
            return f'agentapi could not be started ({type(error).__name__})'
        return None if done.returncode == 0 else f'agentapi send-message exited with code {done.returncode}'


class NoticePush:
    """Push the served conversation's pending notices into it, merged into one message, while it is idle.

    Each :meth:`poke` asks for one attempt on the push's own thread. An attempt
    runs only while ``calls`` serves a conversation that is idle
    (:meth:`AntigravityCalls.idle`): its turn has ended (``Stop``) and none of
    its calls is prepared or running, so a running ``wait`` or a result's
    ``main_notices`` takes the notices first. Under ``calls.lock`` it then takes
    them with ``claim(session)``; when there are any, it sends all their
    ``text`` values, joined by blank lines, as one ``send-message`` to that
    conversation, and to no other.

    While no environment is registered (``agentapi`` is ``None``) no attempt
    claims anything: the notices stay pending for ``wait``, ``status``,
    ``main_notices`` or the push that :meth:`register` starts.

    Exit code 0 settles them with ``settle(session, notices)`` and counts the
    conversation's turn as running until its next ``Stop``. A missing
    ``agentapi``, a timeout or another exit code gives them back with
    ``requeue(session, notices)`` and writes one line without values to stderr
    (the host's ``host.log``); they come later with ``wait``, ``status``,
    ``main_notices`` or the next push. Any exception after the claim, from
    ``settle`` too, takes that same path, and the push goes on serving pokes.
    Nothing is retried on its own.

    Parameters
    ----------
    calls
        The host's associations. The push registers itself as ``calls.push``,
        so the served conversation's ``Stop`` pokes it; the consumer pokes it
        when it queues a notice for that conversation.
    agentapi
        The environment kept at the host's start, or ``None`` until
        :meth:`register` gives one.
    claim
        ``claim(session) -> notices``: take the conversation's pending notices,
        each a dict with ``id`` and ``text``, so no result carries them
        meanwhile. Called with ``calls.lock`` held.
    settle
        ``settle(session, notices)``: record them delivered.
    requeue
        ``requeue(session, notices)``: make them pending again, in their order.
    title
        Passed as ``--title=<title>`` when given.
    timeout
        Seconds one ``send-message`` may run.
    """

    def __init__(
        self,
        calls: AntigravityCalls,
        agentapi: AgentapiEnvironment | None,
        claim: Callable[[str], list[dict]],
        settle: Callable[[str, list[dict]], None],
        requeue: Callable[[str, list[dict]], None],
        *,
        title: str | None = None,
        timeout: float = SEND_TIMEOUT,
    ) -> None:
        """Register on ``calls`` and start the push thread."""
        self.calls    = calls
        self.agentapi = agentapi
        self.claim    = claim
        self.settle   = settle
        self.requeue  = requeue
        self.title    = title
        self.timeout  = timeout
        self.changed  = threading.Condition()
        self.poked    = False
        self.closed   = False
        calls.push = self
        threading.Thread(target=self._run, name='antigravity-notice-push', daemon=True).start()

    def poke(self) -> None:
        """Ask for one attempt; several pokes before it starts make one."""
        with self.changed:
            self.poked = True
            self.changed.notify_all()

    def ready(self) -> bool:
        """Whether an environment is registered and usable (:meth:`AgentapiEnvironment.missing` is empty)."""
        with self.changed:
            agentapi = self.agentapi
        return agentapi is not None and not agentapi.missing()

    def register(self, agentapi: AgentapiEnvironment, *, replace: bool = True) -> bool:
        """Use ``agentapi`` from now on and ask for one attempt, which pushes what is pending at once.

        Safe from any thread. With ``replace`` false a usable registered
        environment is kept. Returns whether ``agentapi`` was taken; after
        :meth:`close` it never is. Writes one line without values to stderr.
        """
        with self.changed:
            kept = self.agentapi
            if self.closed or not replace and kept is not None and not kept.missing():
                return False
            self.agentapi = agentapi
            self.poked = True
            self.changed.notify_all()
        self._log('subagents-notice agentapi registered')
        return True

    def close(self) -> None:
        """Stop pushing: no new attempt starts from now on (one already sending finishes on its own)."""
        with self.changed:
            self.closed = True
            self.changed.notify_all()

    def _run(self) -> None:
        """Serve pokes until :meth:`close`; an attempt that raises is logged and the next poke is served."""
        while True:
            with self.changed:
                self.changed.wait_for(lambda: self.poked or self.closed)
                if self.closed:
                    return
                self.poked = False
            try:
                self._attempt()
            except Exception as error:  # noqa: BLE001 - claim raised; the push keeps serving
                self._log(f'subagents-notice push failed: {type(error).__name__} before sending')

    def _attempt(self) -> None:
        """Claim the idle served conversation's notices, send them as one message and settle or requeue them."""
        calls = self.calls
        with self.changed:
            agentapi = self.agentapi
        if agentapi is None:
            return
        with calls.lock:
            if not calls.idle():
                return
            session = calls.served
            notices = self.claim(session)
            if not notices:
                return
            # The message starts a turn whose Stop may come before send-message returns: count it as
            # running now, and undo that on failure unless a hook changed the turn meanwhile.
            calls.turn_open = True
            changes = calls.turn_changes
        # Claimed notices must reach settle or requeue whatever is raised from here on.
        try:
            with self.changed:
                closed = self.closed
            reason = 'the host is stopping' if closed else agentapi.send_message(
                session, '\n\n'.join(notice['text'] for notice in notices), title=self.title, timeout=self.timeout)
            if reason is None:
                self.settle(session, notices)
                self._log(f'subagents-notice pushed={len(notices)}')
                return
        except Exception as error:  # noqa: BLE001 - the notices go back instead of being lost
            reason = f'{type(error).__name__} while pushing'
        with calls.lock:
            if calls.turn_changes == changes:
                calls.turn_open = False
        try:
            self.requeue(session, notices)
            kept = f'{len(notices)} kept for wait, status or main_notices'
        except Exception as error:  # noqa: BLE001 - logged; the push keeps serving
            kept = f'requeue failed ({type(error).__name__})'
        self._log(f'subagents-notice push failed: {reason}; {kept}')

    @staticmethod
    def _log(line: str) -> None:
        """Write one time-stamped line, without values, to stderr (the host's ``host.log``)."""
        print(time.strftime('%Y-%m-%dT%H:%M:%S%z'), line, file=sys.stderr, flush=True)
