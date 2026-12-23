"""Independent Google Antigravity Main entry: the subagents MCP server of an Antigravity workspace plugin.

``configuration`` writes ``<project>/.agents/plugins/graftling/`` (``plugin.json``,
``mcp_config.json``, ``hooks.json``) and the host configuration. Antigravity (the
``agy`` CLI, the 2.0 desktop app or the IDE) then starts ``serve`` as the
plugin's stdio MCP server and runs the plugin's hook command
(:mod:`graftling.antigravity.hook`) through a system shell. No front-end
executable is bound: the hook's channel call must come from a descendant of
the very process that started this server, outside this server's own tree and
outside a model's tool call. Each MCP ``tools/call`` is served only for the
conversation whose ``PreToolUse`` hook prepared that exact call.

Real ``agy`` starts ``serve`` without ``agentapi`` or any ``ANTIGRAVITY_*``
variable (Task 672). ``configuration --write`` therefore also enables a managed
Sidecar in Antigravity's user configuration (``--gemini-config-dir``, default
``~/.gemini/config``; ``--no-sidecar`` leaves it alone) that runs ``sidecar``,
and the plugin's ``SessionStart`` and ``PreInvocation`` hooks ask the served
conversation, once, to run ``register-agentapi`` while the host still has no
usable ``agentapi`` (:mod:`graftling.antigravity.handshake`). ``uninstall``
removes the Sidecar again.

Antigravity is never started here, and never as a child Runtime.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import signal
import sys
import threading
import time
from typing import Callable, Iterable, Mapping
from uuid import UUID

from graftling import AgentsError, AgentsResult, Caller, __version__, bind
from graftling.child_env import consumer_environment, is_antigravity_name
from graftling.claude.host import (
    REFUSAL_FILE, VENV_LAUNCHER, IndependentCalls, claim_channel, isolate_stdio, live_channel,
    log_replaced_channel, parent_pid, serve_refusal, server_command,
)
from graftling.claude.native_host import NativeCalls
from graftling.claude.plugin import kept_host_paths, write_adoption
from graftling.config import DATA_ROOT_VARIABLE, data_root_override
from graftling.connection import CONNECTION_ENV, worker_connection
from graftling.mcp import error_response, respond, result_response, serve_concurrent, tool_documents
from graftling.member_processes import MEMBER_RUN_ENV, _process_view
from graftling.process import process_alive, process_ancestors
from graftling.shutdown import exit_if_owned_unconfirmed, stop_owned
from graftling.stdio import use_utf8_stdio
from graftling.tool import TOOL_NAME
from .handshake import (
    SCRIPT_NAME, AgentapiHandshake, default_gemini_config_dir, register_agentapi, registration_command,
    remove_registration_script, remove_sidecar, run_sidecar, sidecar_id, sidecar_material,
)
from .plugin import antigravity_plugin, shell_command, without_summary
from .push import AgentapiEnvironment, NoticePush
from .register_script import KEPT, TOOK

# The plugin's name and its mcp_config.json server key: Antigravity names the
# server graftling_graftling and the tool mcp_graftling_graftling_subagents.
PLUGIN = 'graftling'
SERVER = 'graftling'
# Where configuration --write keeps the host configuration, beside host.log.
HOST_CONFIG = Path('.agents-control') / 'antigravity-host.json'
CONFIG_KEYS = frozenset({'root', 'cwd', 'channel_file', 'settings', 'runtimes'})
# Antigravity's metadata of the step that started a process (spec D3): a ``tool``
# field marks a model's tool call, such as run_command.
SOURCE_METADATA = 'ANTIGRAVITY_SOURCE_METADATA'
# GraphTraj's hosted CLI channel, named even where GraphTraj is not installed.
GRAPHTRAJ_CONNECTION = 'GRAPHTRAJ_CLI_CONNECTION'
HOST_MODULE = 'graftling.antigravity.host'

# The one-time guidance SessionStart or PreInvocation gives the served conversation while the host has no
# usable agentapi (:meth:`AntigravityCalls.context`, operation guide).
GUIDE = ("The subagents host of this workspace cannot push child Agent notices into this conversation yet: "
         "Antigravity started it without agentapi. Run this command once now with run_command, in the standard "
         "sandbox (it needs no network and no approval; it hands the agentapi variables of that shell to the host "
         "in memory only and writes none of them to a file):\n\n{command}\n\nIt prints whether the host took "
         "them. Then go on with the user's request; this conversation is not asked again.")

NO_HOOK = ("No Antigravity hook of graftling's plugin has reached this host, so this call has no verified "
           "conversation and is not executed. Antigravity runs a workspace plugin's hooks only in a trusted "
           "workspace with the plugin enabled: trust {cwd} (trustedWorkspaces in Antigravity's settings; the CLI "
           "asks when it opens the folder), check that the plugin {plugin} in {cwd}/.agents/plugins is enabled, "
           "then start a new conversation. See {cwd}/.agents-control/host.log (or the GRAFTLING_DATA_ROOT "
           "directory).")


# Real agy (Task 659) gives a native subagent (invoke_subagent) the same hook input as a top-level
# conversation, with no parent marker, in the same agy process. So the host serves exactly one
# conversation: the first whose SessionStart or PreToolUse reached it with the user's prompt (a
# subagent's lastUserInput is empty in every hook). agy may run SessionStart before the host listens
# (659 r2), so a PreToolUse binds as well. Every other conversation is denied at PreToolUse, and so is an
# unprompted call while nothing is bound (fail closed).
NOT_TOP_LEVEL = ("This conversation is not the top-level conversation this subagents host serves, so its call is "
                 "not executed. Antigravity marks no native subagent (invoke_subagent), so the host serves only "
                 "the first conversation of this agy session and denies every other one, a subagent included. If "
                 "this is a new conversation of your own, exit agy and start it again.")
NOT_SERVED = ("No top-level conversation has reached this subagents host yet, and this call carries no user prompt "
              "(lastUserInput is empty, as for a native subagent), so it is not executed. Call the tool from your "
              "own conversation; if this is your own conversation, exit agy and start it again in this folder.")


def managed_reason(environment: Mapping[str, str]) -> str | None:
    """Why ``environment`` belongs to a managed child or to a model's tool call; ``None`` when neither.

    A managed child carries an owner channel (``GRAFTLING_CONNECTION``,
    ``GRAPHTRAJ_CLI_CONNECTION``, an installed consumer's) or graftling's member
    run marker. A tool call carries ``ANTIGRAVITY_SOURCE_METADATA`` whose JSON
    object has a non-empty ``tool`` field.
    """
    for name in (CONNECTION_ENV, GRAPHTRAJ_CONNECTION, MEMBER_RUN_ENV, *sorted(consumer_environment()[0])):
        if environment.get(name):
            return f'{name} is set, so it runs under a managed child Agent'
    try:
        metadata = json.loads(environment.get(SOURCE_METADATA) or 'null')
    except ValueError:
        metadata = None
    if isinstance(metadata, dict) and metadata.get('tool'):
        return f'{SOURCE_METADATA} names a tool call, so a model started it'
    return None


def verify_hook_caller(pid: int, parent: int, started: float | None) -> None:
    """Accept a hook's channel call only from the Antigravity process tree that started this host.

    Parameters
    ----------
    pid
        The calling process, as the channel read it from the kernel.
    parent
        The process that started this MCP server (its parent at start).
    started
        A time at or after ``parent`` was known alive, so a reused PID is refused.

    Raises
    ------
    AgentsError
        ``authority-denied`` when ``parent`` is gone or replaced, when the caller
        descends from this server (a child Agent or one of its tools), when it does
        not descend from ``parent``, or when it or an ancestor below ``parent``
        whose environment is readable is a managed child's or a model tool call's
        (:func:`managed_reason`). Environments are read on macOS and Linux only;
        an unreadable one (an Apple platform binary such as ``/bin/zsh``, or any
        process on Windows) is not judged.
    """
    if not process_alive(parent, started):
        raise AgentsError('authority-denied', f'The Antigravity process (pid {parent}) that started this host '
                                              'has ended; this host serves nobody else.')
    chain = process_ancestors(pid)
    if os.getpid() in chain:
        raise AgentsError('authority-denied', 'The hook command was started under this host, by a child Agent or '
                                              'one of its tools; only Antigravity itself runs the hook.')
    if parent not in chain[1:]:
        raise AgentsError('authority-denied', f'The hook command (pid {pid}) was not started by the Antigravity '
                                              f'process (pid {parent}) that started this host.')
    for each in chain[:chain.index(parent)]:
        view = _process_view(each)
        if view is None:
            continue
        environment = dict(item.split('=', 1) for item in view[1] if '=' in item)
        reason = managed_reason(environment)
        if reason is not None:
            raise AgentsError('authority-denied', f'The hook command was refused: process {each} {reason}. '
                                                  'Only Antigravity itself runs the hook, never a tool or a model.')


def _session(value: object) -> bool:
    """Whether ``value`` is a conversation id in canonical UUID form."""
    try:
        return isinstance(value, str) and str(UUID(value)) == value
    except ValueError:
        return False


class AntigravityCalls(NativeCalls):
    """Associate each Antigravity MCP call with the conversation whose ``PreToolUse`` hook prepared it.

    The hook (:mod:`graftling.antigravity.hook`) sends these operations over the
    host's authenticated channel, the receiver of which is :meth:`context`:

    - ``{"operation": "start", "session", "prompted"}`` at ``SessionStart`` and
      ``{"operation": "stop", "session"}`` at ``Stop``: drop the conversation's associations
      that no MCP request consumed;
    - ``{"operation": "prepare", "tool", "session", "cwd", "agent", "request", "prompted"}`` at
      ``PreToolUse``; refused unless ``session`` is the served conversation, since real agy
      marks no native subagent (659), and refused when ``agent`` names the root or parent
      conversation of an Antigravity subagent;
    - the first ``start`` or ``prepare`` with ``prompted`` (an absent key counts as true)
      makes its conversation the one this host serves (:attr:`served`), for the life of
      the host. ``prompted`` is false when the hook input's ``lastUserInput`` is empty, as
      in every hook of a native subagent;
    - ``{"operation": "end", "tool", "session", "request"}`` at ``PostToolUse``.

    - ``{"operation": "guide", "session", "prompted"}`` at ``SessionStart`` and
      ``PreInvocation``: answers ``{"guide": <text>}`` with :data:`GUIDE` naming
      :attr:`register_command` at most once per conversation, only for the served
      conversation (or a prompted one while none is bound), and only while
      :attr:`push` holds no usable ``agentapi``; else ``{"guide": null}``.

    The served conversation's turn counts as running (:attr:`turn_open`) from
    its ``start`` or ``prepare`` to its ``stop``; its ``stop`` pokes
    :attr:`push`, when one is set (:class:`graftling.antigravity.NoticePush`).

    Otherwise as :class:`graftling.claude.NativeCalls`: each MCP request consumes
    one matching association; associations of one conversation at a time;
    overlapping calls each end only their own; ``tools`` are served beside
    ``TOOL_NAME``. Before any hook has reached the host, a call fails with
    ``authority-denied`` naming workspace trust and plugin enablement, written
    once to stderr (the host's ``host.log``).
    """

    def __init__(self, make_call: Callable[[str, Path], Callable], cwd: Path, tools: Iterable[str] = (),
                 plugin: str = PLUGIN) -> None:
        """Bind the backend factory, the project directory, the added tools and the plugin's name."""
        super().__init__(make_call, cwd, tools=tools)
        self.plugin = plugin

    # The one conversation this host serves (see NOT_TOP_LEVEL); set by the first prompted start or prepare.
    served: str | None = None
    # Whether the served conversation's turn runs: set by its start and prepare (and a pushed message),
    # cleared by its Stop, which agy runs after every turn. turn_changes counts the hooks that set either.
    turn_open: bool = False
    turn_changes: int = 0
    # The notice push this host runs, if any (NoticePush registers itself).
    push = None
    # The command the guide operation names (register-agentapi of this host), or None for no guidance.
    register_command: list[str] | None = None
    # The conversations already guided (made on first use, since subclasses skip this __init__).
    guided: set[str] | None = None

    def idle(self) -> bool:
        """Whether the served conversation is bound, its turn ended and none of its calls is prepared or running.

        Hold the lock.
        """
        return (self.served is not None and not self.turn_open
                and not any(native['session'] == self.served for native in self.prepared + self.queued + self.running))

    def _turn(self, session: object, running: bool) -> None:
        """Record that the served conversation's turn runs or ended; other conversations change nothing. Hold the lock."""
        if session == self.served and self.served is not None:
            self.turn_open = running
            self.turn_changes += 1

    def context(self, document: dict) -> dict:
        """Serve one authenticated hook operation; this is not a model tool."""
        operation = document.get('operation') if isinstance(document, dict) else None
        if operation in ('start', 'stop'):
            if (not {'operation', 'session'} <= set(document) <= {'operation', 'session', 'prompted'}
                    or not _session(document['session']) or document.get('prompted', True) not in (True, False)):
                raise AgentsError('invalid-input', 'Expected one conversation start or stop.')
            with self.lock:
                self.reached = True
                bound = operation == 'start' and self.served is None and document.get('prompted', True)
                if bound:
                    self.served = document['session']
                self._turn(document['session'], operation == 'start')
                dropped = [native for native in self.prepared + self.queued if native['session'] == document['session']]
                self.prepared = [native for native in self.prepared if native['session'] != document['session']]
                self.queued = [native for native in self.queued if native['session'] != document['session']]
            print(time.strftime('%Y-%m-%dT%H:%M:%S%z'), f'subagents-call conversation-{operation}',
                  f'dropped={len(dropped)}' + (' serving=this-conversation' if bound else ''),
                  file=sys.stderr, flush=True)
            if operation == 'stop' and self.push is not None:
                self.push.poke()
            return {operation: True}
        if operation == 'guide':
            if (not {'operation', 'session'} <= set(document) <= {'operation', 'session', 'prompted'}
                    or not _session(document['session']) or document.get('prompted', True) not in (True, False)):
                raise AgentsError('invalid-input', 'Expected one conversation guide query.')
            return {'guide': self._guide(document['session'], document.get('prompted', True))}
        if operation == 'prepare' and isinstance(document, dict) and document.get('agent') is not None:
            with self.lock:
                self.reached = True
            raise AgentsError('authority-denied', f"This conversation is an Antigravity subagent of conversation "
                                                  f"{document['agent']!r}. The subagents host serves only the "
                                                  "top-level conversation, so a subagent cannot call it.")
        if operation == 'prepare' and isinstance(document, dict):
            prompted = document.pop('prompted', True)
            if prompted not in (True, False):
                raise AgentsError('invalid-input', 'Expected one native per-call context.')
            with self.lock:
                self.reached = True
                # The first prompted PreToolUse binds too: agy may run SessionStart before this host
                # listens (659 r2, GraphTraj's host), so that start never reaches it.
                bound = self.served is None and prompted and _session(document.get('session'))
                if bound:
                    self.served = document['session']
                served = self.served
                self._turn(document.get('session'), True)
            if bound:
                print(time.strftime('%Y-%m-%dT%H:%M:%S%z'), 'subagents-call conversation-prepare serving=this-conversation',
                      file=sys.stderr, flush=True)
            if document.get('session') != served:
                print(time.strftime('%Y-%m-%dT%H:%M:%S%z'), 'subagents-call refused: not the served conversation',
                      file=sys.stderr, flush=True)
                raise AgentsError('authority-denied', NOT_SERVED if served is None else NOT_TOP_LEVEL)
        if operation == 'prepare' or operation == 'end' and set(document) != {'operation'}:
            return super().context(document)
        raise AgentsError('invalid-input', 'Expected one Antigravity hook operation.')

    def _guide(self, session: str, prompted: bool) -> str | None:
        """The registration guidance for ``session``, at most once, or ``None`` (see :meth:`context`)."""
        with self.lock:
            self.reached = True
            if self.guided is None:
                self.guided = set()
            eligible = session == self.served if self.served is not None else prompted
            if (self.register_command is None or self.push is None or not eligible or session in self.guided
                    or self.push.ready()):
                return None
            self.guided.add(session)
        print(time.strftime('%Y-%m-%dT%H:%M:%S%z'), 'subagents-notice no agentapi yet: guided this conversation '
              'to register-agentapi', file=sys.stderr, flush=True)
        return GUIDE.format(command=shell_command(self.register_command))

    def call(self, request: dict, tool: str = TOOL_NAME) -> AgentsResult:
        """Consume this request's association; before any hook arrived, refuse naming trust and the plugin.

        Antigravity's own ``toolSummary``, should a client pass it on to MCP, is dropped first, as the hook
        drops it (:func:`graftling.antigravity.plugin.without_summary`): it neither breaks the match nor
        reaches the feature.
        """
        request = without_summary(request)
        with self.lock:
            reached = self.reached
            first = not reached and not self.unreached_logged
            self.unreached_logged = self.unreached_logged or not reached
        if not reached:
            message = NO_HOOK.format(cwd=self.cwd, plugin=self.plugin)
            if first:
                print(time.strftime('%Y-%m-%dT%H:%M:%S%z'), 'subagents-call refused:', message,
                      file=sys.stderr, flush=True)
            raise AgentsError('authority-denied', message)
        return super().call(request, tool)


class StandaloneCalls(AntigravityCalls, IndependentCalls):
    """The independent host's backend: the Claude host's notice holding under Antigravity's associations.

    It pushes the served conversation's notices into it while it is idle
    (:class:`NoticePush`): a notice queued for it pokes the push, and so does
    its ``Stop``. Without ``agentapi`` the push waits for one to be registered.
    """

    def __init__(self, root: Path, cwd: Path, settings: dict, runtimes: dict | None = None,
                 agentapi: AgentapiEnvironment | None = None) -> None:
        """Own one independent backend; ``settings`` are the Claude children's, ``runtimes`` the others'."""
        IndependentCalls.__init__(self, root, cwd, settings, runtimes)
        self.plugin = PLUGIN
        NoticePush(self, agentapi, self.claim, self.settle_pushed, self.requeue_pushed)
        driver = self.control.drivers.get('antigravity')
        if driver is not None and hasattr(driver, 'conversation_service'):
            driver.conversation_service = lambda: (
                self.push.agentapi.conversation_service()
                if self.push is not None and self.push.agentapi is not None else None
            )

    def receive(self, event: dict) -> bool | str:
        """Queue the notice as :meth:`IndependentCalls.receive` does, then poke the push."""
        held = IndependentCalls.receive(self, event)
        if self.push is not None and event['parent'] is None:
            self.push.poke()
        return held

    # As IndependentCalls.receive: queuing sends nothing itself, so a wait meanwhile takes the end.
    receive.defers_push = True

    def settle_pushed(self, session: str, notices: list[dict]) -> None:
        """Record pushed notices delivered."""
        for notice in notices:
            self.control.settle_notice(self.documents[notice['id']], 'delivered')

    def requeue_pushed(self, session: str, notices: list[dict]) -> None:
        """Queue notices whose push failed again, ahead of newer ones and each once."""
        with self.lock:
            waiting = self.queue.get(session, [])
            ids = {notice['id'] for notice in waiting}
            self.queue[session] = [notice for notice in notices if notice['id'] not in ids] + waiting

    def attach(self, session: str) -> None:
        """Bind a conversation once as an Antigravity root caller and queue what was held for it. Hold the lock."""
        if session in self.callers:
            return
        caller = Caller('antigravity-native', None, session, 'antigravity')
        self.callers[session] = bind(self.control, caller)
        for notice in self.control.held_notices(caller):
            self.enqueue(session, notice)


def host_parent() -> int:
    """Return the process that started this server, refusing an orphan, a managed child and a tool call."""
    reason = managed_reason(os.environ)
    if reason is not None:
        raise AgentsError('authority-denied', f'An Antigravity host does not start here: {reason}. A child Agent '
                                              'uses its existing owner.')
    parent = parent_pid()
    if parent <= 1:
        raise AgentsError('authority-denied', 'This host has no live parent. Antigravity starts it from the '
                                              "plugin's mcp_config.json; it is not started by hand.")
    return parent


def require_free_channel(channel_file: Path) -> None:
    """Refuse while another live host serves this project's channel; a stale file does not count."""
    owner = live_channel(channel_file)
    if owner is not None:
        raise AgentsError('host-busy', f'{channel_file}: another subagents host (started by pid '
                                       f"{owner.get('parent')}) is serving this project. One host serves a project: "
                                       'close the other session, or give this host its own channel_file and root.')


def host_command(operation: str, project: Path, config: Path | None = None, module: str = HOST_MODULE) -> list[str]:
    """``<python> -P -m <module> <operation> --project <project> [--config <config>]``.

    ``config`` is given only where it is not the default one of ``project``
    (:func:`project_configuration`), as with ``GRAFTLING_DATA_ROOT``.
    """
    project = Path(os.path.abspath(project))
    named = ['--config', str(config)] if config is not None and Path(config) != project / HOST_CONFIG else []
    return [sys.executable, '-P', '-m', module, operation, '--project', str(project), *named]


def plugin_directory(project: Path) -> Path:
    """``<project>/.agents/plugins/graftling``."""
    return Path(os.path.abspath(project)) / '.agents' / 'plugins' / PLUGIN


def guided_command(project: Path, config: Path) -> list[str]:
    """The command the hooks guide the served conversation to run.

    The plugin's stdlib-only ``register_agentapi.py`` under
    :func:`graftling.antigravity.registration_interpreter` (``/usr/bin/python3``
    first), which the standard sandbox runs; ``register-agentapi`` of this host
    module when the plugin has no such script (written by an older version).
    """
    plugin = plugin_directory(project)
    if (plugin / SCRIPT_NAME).is_file():
        return registration_command(plugin, config)
    return host_command('register-agentapi', project, config)


def project_configuration(project: Path, config: Path | None = None) -> Path:
    """The host configuration of ``project``: ``config`` when given, else where ``configuration --write`` puts it."""
    if config is not None:
        return Path(os.path.abspath(config))
    value = os.environ.get(DATA_ROOT_VARIABLE)
    if value and os.path.isabs(value):
        return Path(value) / HOST_CONFIG.name
    return Path(os.path.abspath(project)) / HOST_CONFIG


def configuration_material(project: Path, *, write: bool = False, gemini_config_dir: Path | None = None,
                           sidecar: bool = True) -> dict[str, object]:
    """Return the host configuration, the plugin's files and the managed Sidecar's for ``project``, by path.

    With ``GRAFTLING_DATA_ROOT`` the host configuration and ``host.log`` are in
    that directory, which is also ``root`` and holds ``channel_file``; else they
    are in ``<project>/.agents-control``, and an existing ``root`` and
    ``channel_file`` are kept. ``write`` creates the variable's directory; a
    preview only checks that the value is absolute.

    With ``sidecar`` (not on Windows, which has no handshake) it adds
    :func:`graftling.antigravity.sidecar_material` for ``gemini_config_dir``
    (default ``~/.gemini/config``): Sidecar :func:`graftling.antigravity.sidecar_id`
    of ``graftling`` and the project runs ``sidecar --project <project>``.
    """
    project = Path(os.path.abspath(project))
    value = os.environ.get(DATA_ROOT_VARIABLE)
    if value and not os.path.isabs(value):
        raise ValueError(f'{DATA_ROOT_VARIABLE} must be an absolute directory, not {value!r}.')
    override = (data_root_override() if write else Path(value)) if value else None
    config = (override or project / HOST_CONFIG.parent) / HOST_CONFIG.name
    defaults = {'root': str(config.parent), 'channel_file': str(config.parent / 'live' / 'channel.json')}
    kept = defaults if override else kept_host_paths(config, project, defaults)
    # -P: the project and the plugin directory (the hook's cwd), which a model can write, are not on sys.path.
    serve = {**server_command(), 'args': ['-P', '-m', 'graftling.antigravity.host', 'serve', '--config', str(config)],
             'cwd': str(project)}
    hook = [sys.executable, '-P', '-m', 'graftling.antigravity.hook', '--config', str(config)]
    material = {
        str(config): {'root': kept['root'], 'cwd': str(project), 'channel_file': kept['channel_file'],
                      'settings': {}},
        **antigravity_plugin(project / '.agents' / 'plugins' / PLUGIN, PLUGIN,
                             'graftling subagents host: create and control Claude, Codex, Pi and DSH children.',
                             serve, hook, server=SERVER),
    }
    if sidecar and os.name != 'nt':
        material.update(sidecar_material(gemini_config_dir or default_gemini_config_dir(),
                                         sidecar_id(PLUGIN, project), host_command('sidecar', project, config),
                                         f'graftling subagents host: hands agentapi to the host of {project}'))
    return material


def read_configuration(config: Path) -> dict:
    """Read and check the host configuration; raise ``ValueError`` naming the file."""
    try:
        document = json.loads(config.read_text(encoding='utf-8'))
        if not isinstance(document, dict) or set(document) - CONFIG_KEYS:
            raise ValueError(f'expected an object with only the keys {sorted(CONFIG_KEYS)}')
        if not all(isinstance(document.get(key), str) and os.path.isabs(document[key])
                   for key in ('root', 'cwd', 'channel_file')):
            raise ValueError('root, cwd and channel_file must be absolute paths')
    except (OSError, ValueError) as error:
        raise ValueError(f'{config}: {error}') from None
    return document


@contextmanager
def ended_by_antigravity():
    """Log Antigravity ending the server (SIGINT or SIGTERM) as one stop line, not a crash."""
    try:
        yield
    except KeyboardInterrupt:
        print(time.strftime('%Y-%m-%dT%H:%M:%S%z'),
              'subagents host stopped: Antigravity ended the session (signal).', flush=True)


def serve(config_file: Path) -> None:
    """Serve the plugin's MCP server until Antigravity closes its input or signals it."""
    log = config_file.absolute().parent / 'host.log'
    # Kept for the notice push only, before the variables leave this process's environment. Real agy gives
    # none (672): then the push waits for a Sidecar or the served conversation to register one.
    agentapi = (AgentapiEnvironment(os.environ) if any(is_antigravity_name(name) for name in os.environ)
                else None)
    try:
        parent = host_parent()
        configuration = read_configuration(config_file)
    except Exception as error:
        serve_refusal(error, log)
        return
    finally:
        # Antigravity's own variables stay with Antigravity: nothing this host starts gets one.
        for name in [name for name in os.environ if is_antigravity_name(name)]:
            del os.environ[name]
    root, cwd, channel_file = (Path(configuration[key]) for key in ('root', 'cwd', 'channel_file'))
    directory = channel_file.parent
    try:
        if Path.cwd().resolve() != cwd.resolve():
            raise ValueError(f'Antigravity started this host in {Path.cwd().resolve()}, but it is configured for '
                             f'{cwd.resolve()}. Run configuration --write for the workspace you open.')
        require_free_channel(channel_file)
        calls = StandaloneCalls(root, cwd, configuration.get('settings', {}), configuration.get('runtimes'),
                                agentapi)
        calls.control.require_connections()
    except Exception as error:
        serve_refusal(error, directory.parent / 'host.log')
        return
    started = time.time()
    if os.name != 'nt':
        calls.register_command = guided_command(cwd, config_file.absolute())

    def authenticate(pid: int) -> None:
        """Accept only a hook Antigravity ran, from the process that started this host."""
        if parent_pid() != parent:
            raise AgentsError('authority-denied', f'The Antigravity process (pid {parent}) that started this host '
                                                  'has ended; this host serves nobody else.')
        verify_hook_caller(pid, parent, started)

    def call(identity: object, params: dict) -> dict:
        """Return one tool result for the conversation its hook associated."""
        if params.get('name') != TOOL_NAME or not isinstance(params.get('arguments', {}), dict):
            return error_response(identity, -32602, f'Expected {TOOL_NAME} and object arguments.')
        try:
            result = calls.call(params.get('arguments', {}))
        except Exception as error:
            result = AgentsResult({'error': {'code': getattr(error, 'code', 'operation-failed'),
                                             'message': str(error)}}, failed=True)
        return result_response(identity, {'content': [{'type': 'text', 'text': json.dumps(result.document, ensure_ascii=False)}],
                                          'structuredContent': result.document, 'isError': result.failed})

    directory.mkdir(parents=True, exist_ok=True)
    (directory.parent / REFUSAL_FILE).unlink(missing_ok=True)
    if os.name != 'nt':
        # Antigravity may end its server with SIGTERM: stop children as for SIGINT.
        signal.signal(signal.SIGTERM, signal.default_int_handler)
    refused = None
    try:
        with worker_connection(directory, calls.context, authenticate=authenticate) as address:
            try:
                replaced = claim_channel(channel_file, {'host': 'antigravity', 'parent': parent,
                                                        'parent_started': started, 'address': address})
            except (AgentsError, OSError) as error:
                refused = error
            else:
                handshake = None
                try:
                    mcp_in, mcp_out = isolate_stdio(directory.parent / 'host.log')
                    if replaced:
                        log_replaced_channel(channel_file)
                    handshake = start_handshake(channel_file, calls.push, address, parent, started, (cwd, root))
                    with ended_by_antigravity():
                        serve_concurrent(mcp_in, mcp_out, lambda message: respond(
                            message, tool_documents, call, {'name': TOOL_NAME, 'version': __version__}))
                finally:
                    if handshake is not None:
                        handshake.close()
                    channel_file.unlink(missing_ok=True)
    finally:
        # Stopping: no agentapi is started from here on, not for the ends of the children stopped below.
        calls.push.close()
        if refused is None:
            unconfirmed = stop_owned(calls.control)
            without_owner = calls.control.runtimes_without_owner()
            if without_owner:
                print(time.strftime('%Y-%m-%dT%H:%M:%S%z'),
                      f"subagents host found Agents started by an earlier host that still have a running Runtime: "
                      f"{', '.join(without_owner)}.", flush=True)
            elif not unconfirmed:
                print(time.strftime('%Y-%m-%dT%H:%M:%S%z'), 'subagents host recorded its children stopped.', flush=True)
            exit_if_owned_unconfirmed(unconfirmed)
    if refused is not None:
        serve_refusal(refused, directory.parent / 'host.log')


def start_handshake(channel_file: Path, push: NoticePush, address: str, parent: int,
                    started: float | None, untrusted: Iterable[Path] = ()) -> AgentapiHandshake | None:
    """Start the host's agentapi handshake beside ``channel_file``; ``None`` on Windows or when it cannot start.

    ``untrusted`` names the directories a sandboxed process may write (the
    project and the data root); an ``agentapi`` there is refused.

    A failure is one ``host.log`` line: the host serves on, and its notices
    arrive by ``wait``, ``status`` and ``main_notices``.
    """
    if os.name == 'nt':
        return None
    try:
        return AgentapiHandshake(channel_file, push, address=address, parent=parent, started=started,
                                 untrusted=untrusted)
    except OSError as error:
        print(time.strftime('%Y-%m-%dT%H:%M:%S%z'), f'subagents-notice agentapi handshake not started: '
              f'{type(error).__name__}: {error}', file=sys.stderr, flush=True)
        return None


def channel_of(config_file: Path) -> Path:
    """The ``channel_file`` of the host configuration ``config_file``; ``ValueError`` names a bad file."""
    return Path(read_configuration(config_file)['channel_file'])


def register_main(channel_file: Path) -> int:
    """``register-agentapi``: hand this shell's agentapi to the live host; print the outcome, never a value."""
    try:
        taken = register_agentapi(channel_file)
    except AgentsError as error:
        print(f'register-agentapi failed: {error.code}: {error.message}', file=sys.stderr)
        return 1
    except Exception as error:  # noqa: BLE001 - a clear line, never a traceback that might hold a value
        print(f'register-agentapi failed: operation-failed: {type(error).__name__}', file=sys.stderr)
        return 1
    print(TOOK if taken else KEPT)
    return 0


def sidecar_main(channel_file: Path) -> int:
    """``sidecar``: register agentapi with each new live host until a stop signal or the parent's end."""
    stop = threading.Event()
    for name in ('SIGTERM', 'SIGINT', 'SIGHUP'):
        if hasattr(signal, name):
            signal.signal(getattr(signal, name), lambda *_: stop.set())
    return run_sidecar(channel_file, stop=stop)


def main() -> None:
    """``configuration``, ``uninstall``, ``register-agentapi``, ``sidecar`` (each ``--project <dir>``) or ``serve --config <file>``."""
    use_utf8_stdio()
    if sys.platform == 'win32':
        # Read once at interpreter start (server_command); a child must not inherit it.
        os.environ.pop(VENV_LAUNCHER, None)
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('operation', choices=['configuration', 'serve', 'uninstall', 'register-agentapi', 'sidecar'])
    parser.add_argument('--project', type=Path)
    parser.add_argument('--config', type=Path)
    parser.add_argument('--write', action='store_true')
    parser.add_argument('--gemini-config-dir', type=Path,
                        help="Antigravity's user configuration directory (default ~/.gemini/config)")
    parser.add_argument('--no-sidecar', action='store_true', help='configure no managed Sidecar')
    options = parser.parse_args()
    if options.operation == 'serve':
        if options.config is None:
            parser.error('serve requires --config')
        serve(options.config)
        return
    if options.project is None:
        parser.error(f'{options.operation} requires --project')
    if options.operation == 'configuration':
        material = configuration_material(options.project, write=options.write,
                                          gemini_config_dir=options.gemini_config_dir, sidecar=not options.no_sidecar)
        if options.write:
            write_adoption(material)
        print(json.dumps(sorted(material) if options.write else material, ensure_ascii=False, indent=2))
        return
    if options.operation == 'uninstall':
        removed = remove_sidecar(options.gemini_config_dir or default_gemini_config_dir(),
                                 sidecar_id(PLUGIN, options.project))
        removed += remove_registration_script(plugin_directory(options.project))
        print(json.dumps(removed, ensure_ascii=False, indent=2))
        return
    try:
        channel_file = channel_of(project_configuration(options.project, options.config))
    except ValueError as error:
        print(f'{options.operation} failed: {error}', file=sys.stderr)
        raise SystemExit(1) from None
    raise SystemExit(register_main(channel_file) if options.operation == 'register-agentapi'
                     else sidecar_main(channel_file))


if __name__ == '__main__':
    main()
