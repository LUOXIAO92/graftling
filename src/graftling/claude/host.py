"""Independent Claude Main entry using native mod identity and agents MCP."""
from __future__ import annotations
import argparse
from contextlib import contextmanager
import faulthandler
import json
import os
from pathlib import Path
import shutil
import sys
import threading
import time
from typing import TextIO
from uuid import UUID

from graftling import AgentControl, AgentsError, AgentsResult, Caller, __version__, bind
from graftling.tool import TOOL_NAME
from graftling.connection import connection_operation, host_alive, worker_connection
from graftling.discovery import handle_request
from graftling.locks import exclusive
from graftling.process import process_ancestors, process_executable
from graftling.calls import on_discard, stop_requested
from graftling.config import data_root_override
from graftling.mcp import serve, serve_concurrent, respond, tool_documents, result_response, error_response
from graftling.notices import notice_id, notice_text
from graftling.shutdown import exit_if_owned_unconfirmed, stop_owned
from .executables import claude_executables, claude_parent, configured_claude, parent_pid
from .native_host import NativeCalls
from .driver import ClaudeDriver
from .execution import MCP_SERVER
from .plugin import _existing_document, claude_host_plugin, kept_host_paths, write_adoption
from graftling.stdio import use_utf8_stdio

if os.name != 'nt':
    import fcntl


def native_parent(executable: Path, *, stage: str = 'serve') -> int:
    """Verify the actual native parent is the pinned ``executable``, not an environment assertion or PID flag."""
    return claude_parent([executable], stage=stage)[0]


def reconfigure_hint(config: Path, project: Path, plugin: bool) -> str:
    """How to change the Claude Code executables the host at ``config`` accepts."""
    if plugin:
        return (f'Set "claude" in {config} to one path or a list of paths, or remove it to record every '
                'Claude Code found on this machine at the next start; then restart Claude Code.')
    return (f'Run python -m graftling.claude.host configuration --project {project} --write to record every '
            'Claude Code found on this machine (or name each with --claude <path>); then restart Claude Code.')


def isolate_stdio(log: Path) -> tuple[TextIO, TextIO]:
    """Reserve the MCP stdio for this host and send everything else to ``log``.

    Returns private streams over the original stdin/stdout. File descriptors
    0, 1 and 2 then point at /dev/null and the log, so stray output of any
    Task operation or subprocess can neither corrupt nor consume the MCP
    channel, and tracebacks are kept for diagnosis.
    """
    log.parent.mkdir(parents=True, exist_ok=True)
    mcp_in  = os.fdopen(os.dup(0), 'r', encoding='utf-8')
    # MCP stdio is newline-delimited JSON: '\n' on every platform, never Windows' '\r\n'.
    mcp_out = os.fdopen(os.dup(1), 'w', encoding='utf-8', newline='\n')
    sink = open(log, 'a', encoding='utf-8', buffering=1)
    null = os.open(os.devnull, os.O_RDONLY)
    os.dup2(null, 0)
    os.close(null)
    os.dup2(sink.fileno(), 1)
    os.dup2(sink.fileno(), 2)
    sys.stdout = sys.stderr = sink
    faulthandler.enable(sink)
    return mcp_in, mcp_out


REFUSAL_FILE = 'host-refusal.json'


@contextmanager
def ended_by_claude():
    """Log Claude Code ending the session (SIGINT) as one stop line, not a crash."""
    try:
        yield
    except KeyboardInterrupt:
        print(time.strftime('%Y-%m-%dT%H:%M:%S%z'),
              'subagents host stopped: Claude Code ended the session (SIGINT).', flush=True)


def serve_until_ended(mcp_in: TextIO, mcp_out: TextIO, responder) -> None:
    """Serve MCP; Claude Code ending the session (SIGINT) is a stop, not a crash."""
    with ended_by_claude():
        serve(mcp_in, mcp_out, responder)


def report_missing_host(channel_file: Path, owner: dict | None = None) -> None:
    """Exit the mod's context step with the refusal reason in one line, never a traceback.

    ``owner`` is the live channel of a host whose Claude Code is not this
    process's parent: this project's host is then running, not missing. When
    that Claude Code is a further ancestor, this process was started by a
    shell or tool inside the same session, and the refusal says so (652).
    """
    record = channel_file.parent.parent / REFUSAL_FILE
    try:
        reason = json.loads(record.read_text(encoding='utf-8'))
        print(f"{reason['code']}: {reason['message']}", file=sys.stderr)
    except (OSError, ValueError, KeyError, TypeError):
        chain = process_ancestors(os.getpid()) if owner is not None else []
        if owner is not None and owner.get('parent') in chain[2:]:
            parent = chain[1]
            print(f"This context step was not started by Claude Code itself: its parent is pid {parent} "
                  f"({process_executable(parent) or 'unknown executable'}), a process under the Claude Code "
                  f"session (Claude Code pid {owner.get('parent')}) whose subagents host owns this project. "
                  "The host accepts only the context step that Claude Code starts directly for graftling's "
                  "plugin; a command run from a shell or a tool, such as Claude Code's Bash tool, is refused. "
                  "Call the subagents tool instead.", file=sys.stderr)
        elif owner is not None:
            print("The subagents host of another Claude Code session (Claude Code pid "
                  f"{owner.get('parent')}) owns this project.", file=sys.stderr)
        else:
            print('The subagents host for this project is not running; see '
                  f"{channel_file.parent.parent / 'host.log'}.", file=sys.stderr)
    raise SystemExit(1)


def live_channel(channel_file: Path) -> dict | None:
    """Return the channel's record while its host is alive; anything else is stale.

    A host holds the lock on its address for its whole life and the kernel
    releases it when the host dies, so unlike a PID this stays right for a host
    killed alone and for a PID reused after a reboot.
    """
    try:
        endpoint = json.loads(channel_file.read_text(encoding='utf-8'))
        return endpoint if host_alive(endpoint['address']) else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def context_endpoint(channel_file: Path) -> dict:
    """Return the channel of this Claude process's live host, or exit reporting why there is none."""
    endpoint = live_channel(channel_file)
    if endpoint is None or endpoint.get('parent') != parent_pid():
        report_missing_host(channel_file, endpoint)
    return endpoint


def require_free_channel(channel_file: Path) -> None:
    """Refuse while another live host serves this channel; a stale file does not count."""
    owner = live_channel(channel_file)
    if owner is not None:
        raise AgentsError('host-busy', f'{channel_file}: another subagents host is serving this project for '
                          f"Claude Code pid {owner.get('parent')}. Close that Claude Code session.")


def remove_stale_channel(channel_file: Path) -> None:
    """Remove a dead host's channel file and the control directory it names beside it."""
    try:
        address = Path(json.loads(channel_file.read_text(encoding='utf-8'))['address'])
        beside = (address.name.startswith('control-')
                  and address.parent.resolve() == channel_file.parent.resolve())
    except (OSError, ValueError, KeyError, TypeError):
        beside = False
    channel_file.unlink()
    if beside:
        shutil.rmtree(address, ignore_errors=True)


def claim_channel(channel_file: Path, endpoint: dict) -> bool:
    """Publish this host's channel; return whether it replaced a dead host's file.

    The directory lock makes check, removal and creation one step, so two hosts
    starting over one stale file cannot both serve. Only starting hosts take it,
    each for this one step. The loser sees the winner's live channel.
    """
    with claim_lock(channel_file.parent):
        require_free_channel(channel_file)
        replaced = os.path.lexists(channel_file)
        if replaced:
            remove_stale_channel(channel_file)
        # Exclusive creation still stops a host that does not take this lock.
        with channel_file.open('x', encoding='utf-8') as stream:
            json.dump(endpoint, stream)
        return replaced


CLAIM_LOCK = 'claim.lock'


@contextmanager
def claim_lock(directory: Path):
    """Hold the lock of ``directory``'s channel claim for the block.

    POSIX locks the directory itself. Windows cannot lock a directory, so
    there it is the lock file ``CLAIM_LOCK`` inside it (``locks.exclusive``).
    """
    if os.name == 'nt':
        with exclusive(directory / CLAIM_LOCK):
            yield
        return
    lock = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield
    finally:
        os.close(lock)


def log_replaced_channel(channel_file: Path) -> None:
    """Keep one line in host.log saying this start replaced a dead host's channel."""
    print(time.strftime('%Y-%m-%dT%H:%M:%S%z'),
          f'subagents host replaced a stale channel of a dead host: {channel_file}', flush=True)


def serve_refusal(error: Exception, log: Path, descriptors=tool_documents,
                  server: dict | None = None) -> None:
    """Keep a refused start readable instead of exiting before the MCP handshake.

    Claude Code reports only CONNECTION_CLOSED for a server that exits before
    it answers. The reason goes to ``log`` and to stderr, and the server then
    answers every call of the ``descriptors`` tools with it. No control,
    channel or Agent is created, so every startup check remains in force.
    """
    reason = {'code': getattr(error, 'code', 'host-unavailable'),
              'message': f'The subagents host did not start: {error}'}
    print(reason['message'], file=sys.stderr, flush=True)
    mcp_in, mcp_out = isolate_stdio(log)
    print(time.strftime('%Y-%m-%dT%H:%M:%S%z'), json.dumps(reason, ensure_ascii=False), flush=True)
    # The native mod's context step reads this instead of a missing channel.
    record = log.with_name(REFUSAL_FILE)
    record.write_text(json.dumps(reason, ensure_ascii=False), encoding='utf-8')

    def call(identity: object, params: dict) -> dict:
        """Answer each call with the startup reason; nothing is executed."""
        document = {'error': reason}
        return result_response(identity, {'content': [{'type': 'text', 'text': json.dumps(document, ensure_ascii=False)}],
                                          'structuredContent': document, 'isError': True})

    try:
        serve_until_ended(mcp_in, mcp_out, lambda message: respond(
            message, descriptors, call, server or {'name': TOOL_NAME, 'version': __version__}))
    finally:
        record.unlink(missing_ok=True)


def codex_driver(settings: dict, cwd: Path, root: Path):
    """Build a Codex driver from a ``codex.host --settings`` document; refuse it now if invalid."""
    from graftling.codex.driver import CodexDriver

    driver = CodexDriver(settings)
    driver.prepare('codex', Caller('claude-native', None))
    return driver


def dsh_driver(settings: dict, cwd: Path, root: Path):
    """Build a DSH driver for children in ``cwd``; refuse missing or unsupported DSH now."""
    from graftling.dsh.driver import DshDriver

    driver = DshDriver(cwd, settings)
    driver.prepare('dsh', Caller('claude-native', None))
    return driver


def pi_driver(settings: dict, cwd: Path, root: Path):
    """Build a Pi driver for children in ``cwd``; refuse settings or dependencies no child could run with."""
    from graftling.pi.host import pi_child_driver

    return pi_child_driver(settings, cwd, root)


def antigravity_driver(settings: dict, cwd: Path, root: Path):
    """Build the driver of managed ``agy acp`` children in ``cwd``; refuse settings no child could run with."""
    from graftling.antigravity.driver import antigravity_child_driver

    return antigravity_child_driver(settings, cwd, root)


# Runtime name -> driver factory taking that Runtime's ``runtimes`` entry, the
# host's working directory and its data root.
RUNTIME_DRIVERS = {'codex': codex_driver, 'dsh': dsh_driver, 'pi': pi_driver, 'antigravity': antigravity_driver}


def runtime_drivers(cwd: Path, settings: dict, runtimes: object, root: Path) -> dict:
    """Return the host's own Claude driver plus one driver per ``runtimes`` entry."""
    if not isinstance(runtimes, dict) or not all(isinstance(entry, dict) for entry in runtimes.values()):
        raise AgentsError('invalid-config', 'runtimes must map each Runtime name to its driver settings object.')
    drivers = {'claude': ClaudeDriver(cwd, settings)}
    for name, entry in runtimes.items():
        if name == 'claude':
            raise AgentsError('invalid-config', 'Claude children take the host settings, not runtimes.claude.')
        if name not in RUNTIME_DRIVERS:
            raise AgentsError('unsupported-runtime',
                              f'The Claude Code host does not support Runtime {name!r} yet.')
        drivers[name] = RUNTIME_DRIVERS[name](entry, cwd, root)
    return drivers


class IndependentCalls(NativeCalls):
    """Bind the verified native Main and hold its execution notices until one reader claims them."""

    def __init__(self, root: Path, cwd: Path, settings: dict, runtimes: dict | None = None) -> None:
        """Own one independent backend; no project configuration is discovered."""
        self.queue: dict[str, list[dict]] = {}
        self.claimed: dict[str, dict[str, dict]] = {}
        # Each queued notice as the core knows it, for settling it by id.
        self.documents: dict[str, dict] = {}
        self.callers: dict[str, object] = {}
        self.control = AgentControl(root, runtime_drivers(cwd, settings, {} if runtimes is None else runtimes, root),
                                    event_receiver=self.receive, request_notices=True, hold_notices=True)
        super().__init__(self.make_call, cwd)

    def attach(self, session: str) -> None:
        """Bind a Session once and queue what was held for it while it was stopped. Hold the lock."""
        if session in self.callers:
            return
        caller = Caller('claude-native', None, session, 'claude')
        self.callers[session] = bind(self.control, caller)
        for notice in self.control.held_notices(caller):
            self.enqueue(session, notice)

    def enqueue(self, session: str, event: dict) -> None:
        """Queue one notice for the Main's mod, once per id. Hold the lock."""
        identity = notice_id(event['execution'], event['outcome'], event.get('request'))
        self.documents[identity] = event
        queue = self.queue.setdefault(session, [])
        if all(notice['id'] != identity for notice in queue):
            message = event['body'] or (event.get('error') or {}).get('message') or event['outcome']
            body = {'alias': event['agent'], 'event': event['outcome'],
                    'message': message, 'execution': event['execution']}
            # ``text`` is what the mod submits and draws: the shared notice Markdown (533).
            queue.append({'id': identity, 'event': body,
                          'text': notice_text({**body, 'request': event.get('request')})})

    def make_call(self, session: str, cwd: Path):
        """Bind only a Session already verified by NativeCalls.context."""
        with self.lock:
            self.attach(session)
        def call(tool: str, request: dict) -> AgentsResult:
            """Expose ``TOOL_NAME`` only through the verified native association."""
            if tool != TOOL_NAME:
                raise AgentsError('invalid-input', f'The independent host exposes {TOOL_NAME} only.')
            result = handle_request(request, self.callers[session], files=cwd)
            # Reuse the native host's next-result delivery when prompt push is
            # unavailable (notably print mode); the mod renders this same fact.
            # A cancelled call's result is never shown, so it hands over nothing.
            if stop_requested():
                return result
            seen = [] if result.failed else self.control.settle_shown(request, result.document)
            with self.lock:
                notices = self.claim(session)
            for notice in notices:
                self.control.settle_notice(self.documents[notice['id']], 'delivered')
            on_discard(lambda: self.restore(session, notices, seen))
            if not notices:
                return result
            return AgentsResult({**result.document, 'main_notices': notices}, failed=result.failed)
        return call

    def receive(self, event: dict) -> bool | str:
        """Queue an end or native request its creating Main must handle for that Main's mod to submit.

        It stays held in the core until the mod acknowledges it or a result carries
        it, so a Session that is stopped now, or stops first, gets it on its next run.
        """
        if event['parent'] is not None:
            return False
        session = (event.get('creator') or {}).get('session')
        with self.lock:
            if session in self.callers:
                self.enqueue(session, event)
        return 'held'

    # Queuing sends nothing: a result or the mod hands the notice over later, and
    # only while it is open. So the core leaves the push untaken here, and the
    # Main's wait takes the end in the meantime: it is not handed over again (494).
    receive.defers_push = True

    def claim(self, session: str) -> list[dict]:
        """Take this Session's queued notices once, skipping any settled or withdrawn meanwhile. Hold the lock."""
        taken, self.queue[session] = self.queue.get(session, []), []
        taken = [notice for notice in taken if self.control.notice_open(self.documents[notice['id']])]
        self.claimed.setdefault(session, {}).update((notice['id'], notice) for notice in taken)
        return taken

    def restore(self, session: str, notices: list[dict], seen: list[dict]) -> None:
        """Undo one result's hand-over when its caller cancelled before reading it."""
        documents = [self.documents[notice['id']] for notice in notices] + seen
        with self.lock:
            for document in documents:
                self.control.settle_notice(document, 'held', reopen=True)
                self.enqueue(session, document)

    def notices(self, document: dict) -> dict:
        """Serve the mod's claim, requeue and acknowledge protocol; the caller holds the lock.

        The mod acknowledges after a submission. A crash between the two
        delivers that notice once more on the next run, never loses it.
        """
        session = document.get('session')
        if (not isinstance(session, str) or str(UUID(session)) != session
                or set(document) - {'operation', 'session', 'position', 'ids'}):
            raise AgentsError('invalid-input', 'Expected one native notice operation.')
        if document['operation'] == 'notices':
            self.attach(session)
            return {'notices': self.claim(session), 'position': 0}
        if document['operation'] == 'requeue':
            ids = document.get('ids')
            if not isinstance(ids, list) or not all(isinstance(item, str) for item in ids):
                raise AgentsError('invalid-input', 'Expected the notice ids to queue again.')
            claimed = self.claimed.get(session, {})
            waiting = {notice['id'] for notice in self.queue.get(session, [])}
            again = [claimed[item] for item in ids if item in claimed and item not in waiting]
            self.queue.setdefault(session, []).extend(again)
            return {'requeued': len(again)}
        if type(document.get('position')) is not int:
            raise AgentsError('invalid-input', 'Expected the position returned by notices.')
        ids = document.get('ids', [])
        if not isinstance(ids, list) or not all(isinstance(item, str) for item in ids):
            raise AgentsError('invalid-input', 'Expected the submitted notice ids.')
        for item in ids:
            if item in self.claimed.get(session, {}):
                self.control.settle_notice(self.documents[item], 'delivered')
        return {'acknowledged': True}


def server_command() -> dict[str, object]:
    """Return the ``.mcp.json`` ``command`` (and ``env``) that start this Python as the host.

    POSIX, and Windows outside a venv: ``{'command': sys.executable}``.
    Windows inside a venv: a venv's ``Scripts\\python.exe`` is CPython's venv
    launcher, which starts the base ``python.exe`` as its child, so the host's
    parent would be the launcher and ``native_parent`` would refuse it. Claude
    Code starts the base interpreter itself instead, with
    ``__PYVENV_LAUNCHER__`` naming the venv's python, as CPython's own
    multiprocessing does on Windows (bpo-35797). Raises ``ValueError`` when
    the base interpreter is missing.
    """
    if sys.platform != 'win32' or sys.prefix == sys.base_prefix:
        return {'command': sys.executable}
    base = Path(sys._base_executable)
    if not base.is_file():
        raise ValueError(f'The base interpreter {base} of the venv {sys.prefix} is missing.')
    return {'command': str(base), 'env': {VENV_LAUNCHER: sys.executable}}


# The variable a venv launcher sets for the base interpreter it starts (Windows).
VENV_LAUNCHER = '__PYVENV_LAUNCHER__'


def claude_value(executables: list[Path]) -> str | list[str]:
    """The configuration's ``claude``: one absolute path as a string, several as a list."""
    paths = [os.path.abspath(path) for path in executables]
    return paths[0] if len(paths) == 1 else paths


def adoption_material(root: Path, claude: Path | list[Path]) -> dict[str, object]:
    """Return native plugin/MCP configuration without modifying trust or credentials.

    ``claude`` is the Claude Code executable the host accepts as its parent, or a list of them.
    """
    root = root.resolve()
    config = root / '.agents-control' / 'claude-host.json'
    plugin = root / '.claude' / 'skills' / 'agents-claude-host'
    kept = kept_host_paths(config, root, {'root': str(config.parent),
                                          'channel_file': str(config.parent / 'live' / 'channel.json')})
    return {
        str(config): {'root': kept['root'], 'cwd': str(root),
                      'claude': claude_value(claude if isinstance(claude, list) else [claude]),
                      'channel_file': kept['channel_file'], 'settings': {}},
        str(root / '.mcp.json'): {'mcpServers': {MCP_SERVER: {
            **server_command(),
            'args': ['-m', 'graftling.claude.host', 'serve', '--config', str(config)],
        }}},
        str(root / '.claude/settings.local.json'): {'env': {
            'GRAFTLING_CLAUDE_HOST_PYTHON': sys.executable,
            'GRAFTLING_CLAUDE_HOST_CONFIG': str(config),
        }},
        **claude_host_plugin(plugin, 'agents-claude-host', 'Native Claude context for independent agents MCP.'),
    }


# The server key configuration --write used before 0.6.0.
OLD_SERVER = 'agents'


def _host_entry(document: dict, server: str) -> bool:
    """Return whether ``.mcp.json``'s ``server`` entry starts this host."""
    try:
        return 'graftling.claude.host' in document['mcpServers'][server]['args']
    except (KeyError, TypeError):
        return False


def drop_old_entry(project: Path) -> None:
    """Remove the ``agents`` entry an earlier configuration --write left in ``.mcp.json``.

    Kept beside the ``graftling`` entry, it would start a second host and show
    the model a second set of tools. Any other ``agents`` entry stays.
    """
    path = Path(project).resolve() / '.mcp.json'
    document = _existing_document(path)
    if document is None or not _host_entry(document, OLD_SERVER):
        return
    del document['mcpServers'][OLD_SERVER]
    path.write_text(json.dumps(document, indent=2) + '\n', encoding='utf-8')


# Where a project's host configuration lives, for configuration --write and the plugin alike.
HOST_CONFIG = Path('.agents-control') / 'claude-host.json'


def project_material(project: Path) -> Path | None:
    """Return the project's ``.mcp.json`` when configuration --write material starts a subagents host there.

    The entry is ``graftling``, or ``agents`` as written before 0.6.0.
    """
    path = project / '.mcp.json'
    try:
        document = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    return path if any(_host_entry(document, server) for server in (MCP_SERVER, OLD_SERVER)) else None


def plugin_directory(project: Path) -> Path:
    """Return where the plugin host keeps ``claude-host.json`` and ``host.log`` (577).

    GRAFTLING_DATA_ROOT when set, which is then also the data root; else
    ``<project>/.agents-control``. Raises ``ValueError`` naming the variable
    when its value is unusable.
    """
    return data_root_override() or project.resolve() / HOST_CONFIG.parent


def plugin_configuration(project: Path) -> Path:
    """Create or update the marketplace plugin host's configuration for ``project``; return its path.

    The plugin's MCP server passes Claude Code's project directory. Without
    GRAFTLING_DATA_ROOT the configuration is the one configuration --write
    uses, so either path keeps the other's choices: ``cwd`` is set to
    ``project``; ``root`` and ``channel_file`` are kept as configuration
    --write keeps them; an existing ``claude`` stays, else every Claude Code
    executable found here is recorded (``claude_executables``); every other key stays. With GRAFTLING_DATA_ROOT the
    configuration is ``claude-host.json`` in that directory, whose ``root``
    and ``channel_file`` are always that directory's (577). A project whose
    ``.mcp.json`` starts configuration --write material is refused: that
    material serves it, and one host serves a project.
    """
    project = project.resolve()
    material = project_material(project)
    if material is not None:
        raise AgentsError('host-busy', f'{material} starts this project\'s subagents host (configuration --write), '
                          'so the graftling plugin host stands aside. Keep one: disable the plugin for this '
                          'project (claude plugin disable graftling@graftling --scope local), or remove the '
                          'graftling server (agents before 0.6.0) from .mcp.json, the GRAFTLING_CLAUDE_HOST_* '
                          'entries from '
                          '.claude/settings.local.json and .claude/skills/agents-claude-host.')
    override = data_root_override()
    config = (override or project / HOST_CONFIG.parent) / HOST_CONFIG.name
    existing = _existing_document(config) or {}
    claude = existing.get('claude')
    if not (isinstance(claude, str) or isinstance(claude, list) and claude):
        found = claude_executables()
        if not found:
            raise AgentsError('invalid-config', 'No Claude Code executable was found (claude on the PATH Claude '
                              'Code gave this host, ~/.local/bin/claude or the Claude Desktop App); set "claude" '
                              f'in {config} to the Claude Code executable you start, or a list of them.')
        claude = claude_value(found)
    defaults = {'root': str(config.parent), 'channel_file': str(config.parent / 'live' / 'channel.json')}
    kept = defaults if override else kept_host_paths(config, project, defaults)
    write_adoption({str(config): {'root': kept['root'], 'cwd': str(project), 'claude': claude,
                                  'channel_file': kept['channel_file'], 'settings': {}}})
    return config


def found_configuration(start: Path, data_root: str | None = None) -> Path:
    """Return the plugin host's configuration for the plugin mod's Session cwd ``start``.

    ``data_root`` is GRAFTLING_DATA_ROOT as the mod read it: when given, its
    ``claude-host.json``; else the nearest one at or above ``start`` (577).
    """
    if data_root:
        config = Path(data_root) / HOST_CONFIG.name
        if config.is_file():
            return config
        print(f'graftling plugin: no {config} (GRAFTLING_DATA_ROOT), so the subagents host has not started '
              f'for this project. See /mcp and {config.with_name("host.log")}.', file=sys.stderr)
        raise SystemExit(1)
    for directory in (start.resolve(), *start.resolve().parents):
        if (directory / HOST_CONFIG).is_file():
            return directory / HOST_CONFIG
    print(f'graftling plugin: no {HOST_CONFIG} at or above {start}, so the subagents host has not started '
          'for this project. See /mcp and .agents-control/host.log in the directory Claude Code started in.',
          file=sys.stderr)
    raise SystemExit(1)


def main() -> None:
    """Serve the native-owned MCP entry or install/forward its existing mod binding."""
    use_utf8_stdio()
    if sys.platform == 'win32':
        # Read once at interpreter start (server_command); a child must not inherit it, or
        # any Python it starts would take this venv as its own.
        os.environ.pop(VENV_LAUNCHER, None)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('operation', choices=['serve', 'context', 'configuration'])
    parser.add_argument('--config', type=Path)
    parser.add_argument('--project', type=Path)
    parser.add_argument('--claude', type=Path, action='append',
                        help='configuration: a Claude Code executable to accept; repeat for several. '
                             'Without it, every one found on this machine')
    parser.add_argument('--write', action='store_true')
    parser.add_argument('--project-from', type=Path, help='context: find the configuration at or above this directory')
    parser.add_argument('--data-root', help='context with --project-from: GRAFTLING_DATA_ROOT as the plugin mod read it')
    options = parser.parse_args()
    if options.operation == 'configuration':
        if options.project is None:
            parser.error('configuration requires --project')
        claude = options.claude or claude_executables()
        if not claude:
            parser.error('no Claude Code executable was found (claude on PATH, ~/.local/bin/claude or the '
                         'Claude Desktop App); name the one you start with --claude <path>')
        material = adoption_material(options.project, claude)
        if options.write:
            write_adoption(material)
            drop_old_entry(options.project)
        print(json.dumps(sorted(material) if options.write else material, ensure_ascii=False, indent=2))
        return
    plugin = options.operation == 'serve' and options.config is None and options.project is not None
    if plugin:
        # The marketplace plugin: no configuration --write ran, Claude Code names the project.
        project_log = options.project.absolute() / HOST_CONFIG.parent / 'host.log'
        # A bound child writes no configuration, not even with an inherited
        # GRAFTLING_DATA_ROOT naming its parent's root (577).
        if 'GRAFTLING_CONNECTION' in os.environ:
            serve_refusal(AgentsError('authority-denied', 'A bound child must use its existing owner.'), project_log)
            return
        try:
            options.config = plugin_configuration(options.project)
        except Exception as error:
            try:
                log = plugin_directory(options.project) / 'host.log'
            except ValueError:
                log = project_log
            serve_refusal(error, log)
            return
    if options.operation == 'context' and options.config is None and options.project_from is not None:
        options.config = found_configuration(options.project_from, options.data_root)
    if options.config is None:
        parser.error('serve requires --config or --project; context requires --config or --project-from')
    # Until the configuration names the channel, a refusal is logged beside it.
    log = options.config.absolute().parent / 'host.log'
    try:
        configuration = json.loads(options.config.read_text(encoding='utf-8'))
        if set(configuration) - {'root', 'cwd', 'claude', 'channel_file', 'settings', 'runtimes'}:
            raise ValueError('Unknown native host configuration fields.')
        root, cwd, channel_file = (Path(configuration[key]) for key in ('root', 'cwd', 'channel_file'))
        if not all(p.is_absolute() for p in (root, cwd, channel_file)):
            raise ValueError('Native host paths must be absolute.')
        allowed = configured_claude(configuration['claude'])
    except Exception as error:
        if options.operation == 'context':
            raise
        serve_refusal(ValueError(f'{options.config}: {error}'), log)
        return
    if options.operation == 'context':
        endpoint = context_endpoint(channel_file)
        native_parent(Path(endpoint['executable']), stage='context')
        print(json.dumps(connection_operation(endpoint['address'], json.load(sys.stdin), authenticate=True)))
        return
    directory = channel_file.parent
    try:
        # The verified parent's real executable is pinned for its context steps.
        parent, executable = claude_parent(allowed, hint=reconfigure_hint(options.config, cwd, plugin))
        if 'GRAFTLING_CONNECTION' in os.environ:
            raise AgentsError('authority-denied', 'A bound child must use its existing owner.')
        if Path.cwd().resolve() != cwd.resolve():
            raise ValueError(f'Claude Code was started in {Path.cwd().resolve()}, but this host is configured '
                             f'for {cwd.resolve()}. Start or resume Claude Code from {cwd.resolve()}.')
        require_free_channel(channel_file)
        calls = IndependentCalls(root, cwd, configuration.get('settings', {}), configuration.get('runtimes'))
        calls.control.require_connections()
    except Exception as error:
        serve_refusal(error, directory.parent / 'host.log')
        return

    def authenticate(pid: int) -> None:
        """Accept context only from the direct child of this same native process."""
        chain = process_ancestors(pid)
        actual = process_executable(parent)
        if (parent_pid() != parent or len(chain) < 2 or chain[1] != parent
                or actual is None or actual.resolve() != executable):
            raise AgentsError('authority-denied', 'The sender is not owned by this native Claude host.')

    def call(identity: object, params: dict) -> dict:
        """Return one progressive tool result after native caller verification."""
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
    refused = None
    try:
        with worker_connection(directory, calls.context, authenticate=authenticate) as address:
            try:
                replaced = claim_channel(channel_file, {'parent': parent, 'executable': str(executable),
                                                        'address': address})
            except (AgentsError, OSError) as error:
                refused = error
            else:
                try:
                    mcp_in, mcp_out = isolate_stdio(directory.parent / 'host.log')
                    if replaced:
                        log_replaced_channel(channel_file)
                    with ended_by_claude():
                        serve_concurrent(mcp_in, mcp_out, lambda message: respond(
                            message, tool_documents, call, {'name': TOOL_NAME, 'version': __version__}))
                finally:
                    channel_file.unlink()
    finally:
        # A refused start has no children, and its stdout is still the MCP channel.
        if refused is None:
            unconfirmed = stop_owned(calls.control)
            without_owner = calls.control.runtimes_without_owner()
            # The line speaks for every child, so a Runtime an earlier host left
            # running rules it out as well. Its absence from the log means a stop
            # was unconfirmed or such a Runtime lives (each has its own line), or
            # the process was killed before this point.
            if without_owner:
                print(time.strftime('%Y-%m-%dT%H:%M:%S%z'),
                      f"subagents host found Agents started by an earlier host that still have a running Runtime: "
                      f"{', '.join(without_owner)}.", flush=True)
            elif not unconfirmed:
                print(time.strftime('%Y-%m-%dT%H:%M:%S%z'), 'subagents host recorded its children stopped.', flush=True)
            exit_if_owned_unconfirmed(unconfirmed)
    if refused is not None:
        serve_refusal(refused, directory.parent / 'host.log')


if __name__ == '__main__':
    main()
