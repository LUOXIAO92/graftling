"""Push pending notices into the idle served Antigravity conversation with ``agentapi send-message``.

Antigravity gives the processes it starts a command, ``agentapi``, and the
``ANTIGRAVITY_*`` variables it needs. The host keeps them in an
:class:`AgentapiEnvironment` before it removes every ``ANTIGRAVITY_*`` variable
from its own environment, so no child Agent, child MCP server or tool shell gets
one. :class:`NoticePush` then runs exactly ``agentapi send-message
[--title=<title>] <served conversation> <content>`` and nothing else: no other
recipient and never a command that creates a conversation.
"""
from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import sys
import threading
import time
from typing import TYPE_CHECKING, Callable, Mapping

from graftling.child_env import is_antigravity_name

if TYPE_CHECKING:
    from .host import AntigravityCalls

# The variable naming the agentapi executable, where Antigravity sets it.
AGENTAPI_EXE = 'ANTIGRAVITY_AGENTAPI_EXE'
# How long one send-message may run before it counts as failed.
SEND_TIMEOUT = 30.0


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
        are removed (usually ``os.environ``).
    """

    def __init__(self, environment: Mapping[str, str]) -> None:
        """Copy the ``ANTIGRAVITY_*`` variables and ``PATH`` of ``environment``."""
        self._variables = {name: value for name, value in environment.items()
                           if is_antigravity_name(name) or name.upper() == 'PATH'}

    def __repr__(self) -> str:
        """Name the kept variables, never their values."""
        return f'AgentapiEnvironment(variables={sorted(self._variables)})'

    def executable(self) -> str | None:
        """Return the ``agentapi`` to run: ``ANTIGRAVITY_AGENTAPI_EXE`` when it names a file, else ``PATH``'s.

        On Windows a ``.bat`` or ``.cmd`` file counts as none: ``cmd.exe`` would
        parse the notice text passed as an argument.
        """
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

        The process gets this host's current environment plus the kept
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
            return 'agentapi was not found (no usable ANTIGRAVITY_AGENTAPI_EXE file and none on PATH)'
        command = [executable, 'send-message', *([f'--title={title}'] if title else []), recipient, content]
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
        The environment kept at the host's start.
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
        agentapi: AgentapiEnvironment,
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
            reason = 'the host is stopping' if closed else self.agentapi.send_message(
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
