"""Google Antigravity as a child Runtime: the official, unmodified ``agy acp`` over ACP stdio.

graftling starts ``agy acp --stdio`` (Agent Client Protocol, newline-delimited JSON-RPC 2.0
on stdin/stdout) as one owned process per execution and speaks only the protocol's public
methods: ``initialize``, ``session/new`` or ``session/load``, ``session/set_model``,
``session/set_config_option`` (``thought_level``), ``session/set_mode``, ``session/prompt``
and ``session/cancel``; it answers ``session/request_permission`` and refuses every other
client method (no file system or terminal is offered). agy keeps its own login: nothing
here reads, copies or forwards a credential, and nothing exposes a model endpoint.
"""
from __future__ import annotations

from contextlib import ExitStack, nullcontext
import json
import os
from pathlib import Path
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from typing import Any, Callable, Mapping, Sequence
import urllib.error
import urllib.request
import uuid

from graftling.child_env import child_environment, consumer_environment
from graftling.member_processes import MEMBER_RUN_ENV, new_marker
from graftling.process_tree import KILL, TERMINATE, OwnedTree
from graftling.runtime import RuntimeAdapterError

RUNTIME = 'antigravity'
PROVIDER = 'antigravity'
MCP_SERVER = 'graftling'
PROTOCOL_VERSION = 1
PERMISSION_METHOD = 'session/request_permission'
DEFAULT_APP_DATA_DIR = 'antigravity-cli'
DEFAULT_GEMINI_DIR = '.gemini'
# Legacy isolated relative --app-data-dir under ~/.gemini used by 0.14.5/0.14.6 child sessions,
# kept for standby session/load compatibility and retirement cleanup.
CHILD_APP_DATA_DIR = 'graftling-children'
# How long one control request (initialize, session/new, a model switch) may take.
RPC_SECONDS = 120.0
# After session/cancel, how long agy has to end the turn before its process tree is stopped.
CANCEL_SECONDS = 30.0
# How long closing waits for agy to exit after its input closed, per stop step.
EXIT_SECONDS = 5.0
# How long a best-effort local ConversationService HTTP call may take.
CONVERSATION_SERVICE_TIMEOUT = 5.0
METHOD_NOT_FOUND = -32601


def _flag_value(arguments: Sequence[str], names: tuple[str, ...]) -> str | None:
    """Return the last value passed for any flag in ``names`` (``--flag val`` or ``--flag=val``)."""
    found: str | None = None
    iterator = iter(arguments)
    for part in iterator:
        if part in names:
            value = next(iterator, None)
            if isinstance(value, str) and value:
                found = value
        else:
            for name in names:
                prefix = name + '='
                if part.startswith(prefix) and len(part) > len(prefix):
                    found = part[len(prefix):]
    return found


def app_data_path(app_data_dir: str, gemini_dir: str | None = None) -> Path:
    """Return the on-disk Antigravity app-data directory ``~/.gemini/<app_data_dir>``."""
    base = Path(gemini_dir) if gemini_dir else Path(DEFAULT_GEMINI_DIR)
    if not base.is_absolute():
        base = Path.home() / base
    return base / app_data_dir


def _has_native_session(app_data: Path, session_id: str) -> bool:
    """Whether ``app_data`` holds native per-session storage for ``session_id``."""
    if (not isinstance(session_id, str) or not session_id or session_id in {'.', '..'}
            or any(character in session_id for character in ('/', '\\', '\x00'))):
        return False
    return ((app_data / 'conversations' / f'{session_id}.pb').exists()
            or (app_data / 'brain' / session_id).exists())


def _launch_app_data(
    arguments: Sequence[str],
    expected_session: str | None,
) -> tuple[list[str], str]:
    """Return ``(launch_arguments, effective_app_data_dir)`` for a child execution.

    Preserves any explicit caller ``--app-data-dir`` / ``--app_data_dir``.
    Otherwise new child sessions and resumed sessions present in
    :data:`DEFAULT_APP_DATA_DIR` (or absent from both stores) run against
    :data:`DEFAULT_APP_DATA_DIR` without injecting ``--app-data-dir``, so
    file-backed native logins on Linux/WSL2 work alongside macOS Keychain
    logins. Injects ``--app-data-dir graftling-children`` only when resuming an
    existing session absent from :data:`DEFAULT_APP_DATA_DIR` and present in
    :data:`CHILD_APP_DATA_DIR` (0.14.5/0.14.6 standby child sessions).
    """
    launch_args = list(arguments)
    explicit_dir = _flag_value(launch_args, ('--app-data-dir', '--app_data_dir'))
    if explicit_dir is not None:
        return launch_args, explicit_dir
    if expected_session:
        gemini_dir = _flag_value(launch_args, ('--gemini-dir', '--gemini_dir'))
        if (not _has_native_session(app_data_path(DEFAULT_APP_DATA_DIR, gemini_dir), expected_session)
                and _has_native_session(app_data_path(CHILD_APP_DATA_DIR, gemini_dir), expected_session)):
            return ['--app-data-dir', CHILD_APP_DATA_DIR, *launch_args], CHILD_APP_DATA_DIR
    return launch_args, DEFAULT_APP_DATA_DIR


def _conversation_endpoint(
    conversation_service: Callable[[], tuple[str, str] | None] | None = None,
) -> tuple[str, str] | None:
    """Return ``(ls_address, csrf_token)`` from ``conversation_service`` or host env, else ``None``."""
    endpoint = conversation_service() if callable(conversation_service) else None
    if endpoint is not None:
        return endpoint
    address = os.environ.get('ANTIGRAVITY_LS_ADDRESS')
    token = os.environ.get('ANTIGRAVITY_CSRF_TOKEN')
    return (address, token) if address and token else None


def _conversation_service_post(
    method: str,
    payload: Mapping[str, Any],
    *,
    address: str,
    csrf_token: str,
    timeout: float = CONVERSATION_SERVICE_TIMEOUT,
) -> bool:
    """Call one local Antigravity ``ConversationService`` Connect endpoint, best-effort."""
    url = f'http://{address}/product.v1.ConversationService/{method}'
    data = json.dumps(dict(payload)).encode('utf-8')
    request = urllib.request.Request(
        url,
        data=data,
        method='POST',
        headers={
            'Content-Type': 'application/json',
            'Connect-Protocol-Version': '1',
            'x-antigravity-csrf-token': csrf_token,
        },
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(request, timeout=timeout) as response:
            return 200 <= getattr(response, 'status', 200) < 300
    except (OSError, ValueError, urllib.error.URLError):
        return False


def archive_conversation(
    session_id: str,
    *,
    address: str,
    csrf_token: str,
    timeout: float = CONVERSATION_SERVICE_TIMEOUT,
) -> bool:
    """Hide ``session_id`` from Antigravity's default conversation list (``annotations.archived = true``)."""
    return _conversation_service_post(
        'UpdateConversation',
        {'conversationId': session_id, 'annotations': {'archived': True}},
        address=address,
        csrf_token=csrf_token,
        timeout=timeout,
    )


def delete_conversation(
    session_id: str,
    *,
    address: str,
    csrf_token: str,
    timeout: float = CONVERSATION_SERVICE_TIMEOUT,
) -> bool:
    """Delete ``session_id`` through Antigravity's local ``ConversationService``, best-effort."""
    return _conversation_service_post(
        'DeleteConversation',
        {'conversationId': session_id},
        address=address,
        csrf_token=csrf_token,
        timeout=timeout,
    )


def agy_executable(configured: str | None = None) -> str | None:
    """The ``agy`` to run: ``configured`` when given (must exist), else ``agy`` on PATH."""
    if configured:
        return configured if Path(configured).is_file() else None
    return shutil.which('agy')


def agy_argv(executable: str, arguments: list[str] | tuple[str, ...] = ()) -> list[str]:
    """The command line of ``agy acp --stdio``; a Windows ``.cmd``/``.bat`` launcher runs through ``cmd.exe``.

    The arguments are graftling's own fixed flags, never model text, so the
    command interpreter sees nothing a model chose.
    """
    command = [executable, 'acp', '--stdio', *arguments]
    if os.name == 'nt' and Path(executable).suffix.lower() in ('.cmd', '.bat'):
        return [os.environ.get('COMSPEC') or 'cmd.exe', '/d', '/s', '/c', *command]
    return command


def offered_models(result: Mapping[str, Any]) -> tuple[list[dict], str | None]:
    """``(models, current id)`` from a ``session/new``/``session/load`` result's ``models``.

    ``models`` is ``[{"id", "name"}]`` from ACP ``models.availableModels``.
    """
    block = result.get('models') if isinstance(result.get('models'), Mapping) else {}
    models = [{'id': item['modelId'], 'name': item.get('name') or item['modelId']}
              for item in block.get('availableModels') or [] if isinstance(item, Mapping) and item.get('modelId')]
    return models, block.get('currentModelId')


class AcpProcess:
    """One owned ``agy acp`` process and its JSON-RPC traffic in both directions.

    ``on_notification(message)`` and ``on_request(message)`` run on the reader
    thread; a request handler answers later with :meth:`respond`.
    """

    def __init__(
        self,
        argv: list[str],
        cwd: Path,
        env: Mapping[str, str],
        stderr: Path,
        *,
        marker: str | None = None,
        on_notification: Callable[[dict], None] = lambda message: None,
        on_request: Callable[[dict], None] | None = None,
    ) -> None:
        """Keep the launch; nothing starts before :meth:`start`."""
        self.argv, self.cwd, self.env, self.stderr_path = argv, cwd, dict(env), stderr
        self.marker = marker
        self.on_notification = on_notification
        self.on_request = on_request
        self.tree: OwnedTree | None = None
        self.proc: subprocess.Popen | None = None
        self.write_lock = threading.Lock()
        self.pending: dict[int, queue.Queue] = {}
        self.pending_lock = threading.Lock()
        self.counter = 0
        self.closed = threading.Event()
        self.readers: list[threading.Thread] = []

    def start(self, resources: ExitStack) -> int:
        """Start agy in its own process tree (POSIX group, Windows job); return its PID."""
        stderr = resources.enter_context(self.stderr_path.open('a', encoding='utf-8'))
        self.tree = resources.enter_context(OwnedTree(marker=self.marker))
        try:
            self.proc = self.tree.start(self.argv, cwd=str(self.cwd), env=self.env, stdin=subprocess.PIPE,
                                        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                        encoding='utf-8', bufsize=1)
        except OSError as error:
            raise RuntimeAdapterError('RUNTIME_START_FAILED', f'agy acp could not start: {error}') from None

        def drain_stderr() -> None:
            """Keep agy's stderr in the execution's log file."""
            for line in self.proc.stderr:
                stderr.write(line)
                stderr.flush()

        for target in (self._read, drain_stderr):
            thread = threading.Thread(target=target, daemon=True)
            thread.start()
            self.readers.append(thread)
        return self.proc.pid

    def _read(self) -> None:
        """Dispatch agy's requests, notifications and responses until its output closes."""
        assert self.proc is not None
        try:
            for line in self.proc.stdout:
                if not line.strip():
                    continue
                try:
                    message = json.loads(line)
                except ValueError:
                    continue  # agy writes only JSON-RPC here; anything else is not protocol.
                if not isinstance(message, dict):
                    continue
                if 'method' in message and 'id' in message:
                    if self.on_request is not None:
                        self.on_request(message)
                    else:
                        self.respond(message['id'], error={'code': METHOD_NOT_FOUND, 'message': 'Not supported.'})
                elif 'method' in message:
                    self.on_notification(message)
                elif 'id' in message:
                    with self.pending_lock:
                        slot = self.pending.pop(message['id'], None)
                    if slot is not None:
                        slot.put(message)
        finally:
            self.closed.set()
            with self.pending_lock:
                slots, self.pending = list(self.pending.values()), {}
            for slot in slots:
                slot.put({'error': {'code': 'closed', 'message': 'agy acp closed its output.'}})

    def _send(self, document: dict) -> None:
        """Write one JSON-RPC message; a closed transport raises without confirming the end."""
        with self.write_lock:
            if self.proc is None or self.proc.poll() is not None or self.closed.is_set():
                raise RuntimeAdapterError('RUNTIME_TRANSPORT_FAILED', 'agy acp transport is closed.',
                                          terminal_confirmed=False)
            try:
                self.proc.stdin.write(json.dumps(document) + '\n')
                self.proc.stdin.flush()
            except (OSError, ValueError) as error:
                raise RuntimeAdapterError('RUNTIME_TRANSPORT_FAILED', 'agy acp input pipe failed.',
                                          terminal_confirmed=False) from error

    def begin(self, method: str, params: Mapping[str, Any]) -> queue.Queue:
        """Send one request; its response arrives on the returned queue."""
        slot: queue.Queue = queue.Queue()
        with self.pending_lock:
            self.counter += 1
            identity = self.counter
            self.pending[identity] = slot
        try:
            self._send({'jsonrpc': '2.0', 'id': identity, 'method': method, 'params': dict(params)})
        except RuntimeAdapterError:
            with self.pending_lock:
                self.pending.pop(identity, None)
            raise
        return slot

    def call(self, method: str, params: Mapping[str, Any], timeout: float = RPC_SECONDS) -> dict:
        """One request's full response (``result`` or ``error``)."""
        slot = self.begin(method, params)
        try:
            return slot.get(timeout=timeout)
        except queue.Empty:
            raise RuntimeAdapterError('RUNTIME_REQUEST_FAILED', f'agy acp did not answer {method}.',
                                      terminal_confirmed=False) from None

    def result(self, method: str, params: Mapping[str, Any], timeout: float = RPC_SECONDS) -> dict:
        """One request's ``result``; an error response raises with agy's own message."""
        response = self.call(method, params, timeout)
        if 'error' in response:
            error = response['error'] if isinstance(response['error'], Mapping) else {}
            raise RuntimeAdapterError('RUNTIME_REQUEST_FAILED',
                                      f"agy acp {method} failed: {error.get('message', 'unknown error')}")
        result = response.get('result')
        return result if isinstance(result, dict) else {}

    def notify(self, method: str, params: Mapping[str, Any]) -> None:
        """Send one notification (no response)."""
        self._send({'jsonrpc': '2.0', 'method': method, 'params': dict(params)})

    def respond(self, identity: Any, result: Any = None, error: Mapping[str, Any] | None = None) -> None:
        """Answer agy's request ``identity`` with ``result`` or ``error``."""
        document = {'jsonrpc': '2.0', 'id': identity}
        document.update({'error': dict(error)} if error is not None else {'result': result})
        self._send(document)

    def close(self) -> bool:
        """Close agy's input and reap it, stopping its tree if it lingers; whether it exited."""
        if self.proc is None:
            return True
        try:
            self.proc.stdin.close()
        except OSError:
            pass
        for step in (None, TERMINATE, KILL):
            if step is not None and self.tree is not None:
                try:
                    self.tree.signal(step)
                except OSError:
                    pass
            try:
                self.proc.wait(timeout=EXIT_SECONDS)
                break
            except subprocess.TimeoutExpired:
                continue
        for thread in self.readers:
            thread.join(timeout=EXIT_SECONDS)
        return self.proc.poll() is not None


def child_launch_environment(request: Mapping[str, Any], marker: str) -> dict:
    """agy's environment: the host's without credential-class names or ``ANTIGRAVITY_*``, plus the marker.

    The member run marker also tells a graftling Antigravity host plugin that a
    workspace might load into this child that it runs under a managed child, so it
    never adopts the host's identity there.
    """
    from graftling.connection import CONNECTION_ENV

    environment = child_environment(os.environ, declared=request.get('pass_env') or ())
    # No inherited channel reaches agy, a consumer's included (PUBLIC_API 1.4).
    for name in ('AGENTS_CONNECTION', CONNECTION_ENV, *consumer_environment()[0]):
        environment.pop(name, None)
    environment[MEMBER_RUN_ENV] = marker
    return environment


def initialize(process: AcpProcess) -> dict:
    """The ACP handshake; graftling offers no file system and no terminal."""
    return process.result('initialize', {
        'protocolVersion': PROTOCOL_VERSION,
        'clientCapabilities': {'fs': {'readTextFile': False, 'writeTextFile': False}, 'terminal': False},
        'clientInfo': {'name': 'graftling', 'version': _version()},
    })


def _version() -> str:
    """graftling's installed version, for ``clientInfo``."""
    try:
        from importlib.metadata import version

        return version('graftling')
    except Exception:  # noqa: BLE001 - informational only
        return 'unknown'


def list_models(executable: str, *, arguments: tuple[str, ...] = (), timeout: float = RPC_SECONDS) -> dict:
    """Ask a fresh ``agy acp`` for this login's models: ``initialize`` and ``session/new`` only.

    No prompt is sent, so no model quota is used. The query runs in an empty
    temporary directory with no MCP server and without injecting a custom
    ``--app-data-dir`` (so native file-backed logins in ``antigravity-cli`` work
    on Linux/WSL2 as well as macOS/Windows), then closes ``agy acp`` and removes
    the empty probe session best-effort in ``finally:`` via
    :func:`graftling.cleanup_native_session`. Returns
    ``{"models": [{"id", "name"}], "current": id}``; raises
    :class:`RuntimeAdapterError` when agy cannot answer (for example when it is
    not logged in).
    """
    from graftling.native_cleanup import CLEANUP_TIMEOUT, cleanup_native_session

    explicit_dir = _flag_value(arguments, ('--app-data-dir', '--app_data_dir'))
    gemini_dir = _flag_value(arguments, ('--gemini-dir', '--gemini_dir'))
    effective_dir = explicit_dir or DEFAULT_APP_DATA_DIR
    launch_args = tuple(arguments)

    session_id: str | None = None
    with tempfile.TemporaryDirectory(prefix='graftling-agy-models-') as folder, ExitStack() as resources:
        process = AcpProcess(agy_argv(executable, launch_args), Path(folder),
                             child_launch_environment({}, new_marker()), Path(folder) / 'stderr.log')
        process.start(resources)
        try:
            initialize(process)
            result = process.result('session/new', {'cwd': folder, 'mcpServers': []}, timeout)
            raw_id = result.get('sessionId')
            if isinstance(raw_id, str) and raw_id:
                session_id = raw_id
            models, current = offered_models(result)
            return {'models': models, 'current': current}
        finally:
            process.close()
            if session_id is not None:
                runtime_home = (None if effective_dir == DEFAULT_APP_DATA_DIR and gemini_dir is None
                                else app_data_path(effective_dir, gemini_dir))
                try:
                    cleanup_native_session(RUNTIME, session_id, executable=executable,
                                           runtime_home=runtime_home,
                                           timeout=min(timeout, CLEANUP_TIMEOUT))
                except Exception:  # noqa: BLE001 - best-effort probe cleanup
                    pass


class AntigravityExecution:
    """One managed execution: one ``agy acp`` process, its native Session and its turns.

    The first turn is ``prompt``; input sent while a turn runs is queued and sent as the
    next ``session/prompt`` of the same Session when that turn ends (ACP has no input
    into a running turn). ``terminate`` sends ``session/cancel``, answers every pending
    permission ``cancelled`` and keeps ownership until agy ends the turn and its process.

    A consumer may subclass it (PUBLIC_API.md 1.3) and replace ``bind_connection``,
    ``connection_environment``, ``mcp_servers``, ``own_mcp_tools``,
    ``archive_collector`` and ``record_process``, and set ``mcp_server`` and
    ``extra_tools``.
    """

    # The name of the member's MCP server in ``mcpServers``: agy names its tools
    # ``mcp_<this>_<tool>``. A consumer serving its own entry sets ``mcp_server``.
    mcp_server = MCP_SERVER

    def __init__(
        self,
        request: Mapping[str, Any],
        prompt: str,
        directory: Path,
        created: Callable[[str, int], None],
        expected_session: str | None,
    ) -> None:
        """Keep the launch request and first prompt; nothing starts before :meth:`run`."""
        self.request = dict(request)
        self.prompt = prompt
        self.directory = Path(directory)
        self.created = created
        self.expected = expected_session
        self.session: str | None = None
        self._execution_id = uuid.uuid4().hex
        self.member_marker = new_marker()
        self.process: AcpProcess | None = None
        self.lock = threading.RLock()
        self.stopping = threading.Event()
        self.accepted = threading.Event()
        # Input for the next turns, each with the child notice it carries, if any.
        self.inputs: list[tuple[str, dict | None]] = []
        self.pending: dict[str, dict] = {}
        self.turn_open = False
        self.loading = False
        self.last_text: list[str] = []
        self.model: str | None = None
        self.collector = None
        # Bound by the driver.
        self.archive = None
        self.extra_fields = None
        self.agent_call = None
        self.parent_notice: Callable[[dict], None] | None = None
        self.review_record: Callable[[str, str | None, dict], None] | None = None
        self.conversation_service: Callable[[], tuple[str, str] | None] | None = None
        self._app_data_dir: str = DEFAULT_APP_DATA_DIR
        # The host's own tools served beside subagents on this member's channel, by
        # name (graftling.extra_tools.extra_tool_table); none by default.
        self.extra_tools: dict = {}

    @property
    def execution_id(self) -> str:
        """This execution's own id, known before agy starts."""
        return self._execution_id

    def record_process(self, pid: int, outcome: dict | None = None) -> None:
        """Receive owned process facts; the driver adds its own recording."""

    # -- launch ---------------------------------------------------------

    def bind_connection(self):
        """Serve the existing agents connection, with any extra tools, to MCP servers inside this agy tree."""
        if self.agent_call is None:
            return nullcontext(None)
        from graftling.connection import agents_connection
        from graftling.process import authenticate_process

        return agents_connection(
            self.directory / 'mcp', self.agent_call,
            lambda pid: authenticate_process(self.process.proc if self.process else None, pid,
                                             self.process.tree if self.process else None),
            files=Path(self.request['worktree_path']),
            extra_tools=list(self.extra_tools.values()))

    def connection_environment(self, address: str) -> dict:
        """The variables that name the connection ``address`` to the member's MCP server, and any extra tools."""
        from graftling.connection import CONNECTION_ENV
        from graftling.extra_tools import descriptor_environment

        return {CONNECTION_ENV: address, **descriptor_environment(self.extra_tools)}

    def mcp_servers(self, address: str | None) -> list[dict]:
        """This member's own MCP server ``mcp_server`` (stdio ``graftling.mcp``), carrying its own connection."""
        if address is None:
            return []
        environment = {**self.connection_environment(address), 'GRAFTLING_NATIVE_RUNTIME': RUNTIME,
                       MEMBER_RUN_ENV: self.member_marker}
        return [{'name': self.mcp_server, 'command': str(Path(sys.executable).absolute()),
                 'args': ['-I', '-m', 'graftling.mcp'],
                 'env': [{'name': name, 'value': value} for name, value in environment.items()]}]

    def own_mcp_tools(self) -> frozenset[str]:
        """Tool names exposed on this execution's own managed MCP server ``mcp_server``."""
        return frozenset({'subagents', *self.extra_tools})

    def _choose_model(self, result: Mapping[str, Any]) -> None:
        """Run exactly the requested model (never another), else agy's current one."""
        models, current = offered_models(result)
        wanted = self.request.get('model')
        if wanted and wanted != current:
            if wanted not in [model['id'] for model in models]:
                raise RuntimeAdapterError('RUNTIME_MODEL_UNAVAILABLE',
                                          f"agy does not offer model {wanted!r} to this login; it offers "
                                          f"{[model['id'] for model in models]}.")
            response = self.process.call('session/set_model', {'sessionId': self.session, 'modelId': wanted})
            if 'error' in response:
                raise RuntimeAdapterError('RUNTIME_MODEL_UNAVAILABLE',
                                          f"agy did not switch to model {wanted!r}: "
                                          f"{(response['error'] or {}).get('message')}")
            current = wanted
        effort = self.request.get('reasoning_effort')
        if effort:
            levels = _config_values(result, 'thought_level')
            if effort not in levels:
                raise RuntimeAdapterError('RUNTIME_REQUEST_FAILED', f'agy offers thought_level {levels}, '
                                                                    f'not reasoning_effort {effort!r}.')
            self.process.result('session/set_config_option', {'sessionId': self.session,
                                                                 'configId': 'thought_level', 'value': effort})
            # agy names the model with its thinking level; keep the id that now runs.
            current = _effort_model(current, effort, levels, models)
        self.model = current
        mode = self.request.get('mode')
        if mode:
            self.process.result('session/set_mode', {'sessionId': self.session, 'modeId': mode})

    # -- native traffic -------------------------------------------------

    def _notification(self, message: dict) -> None:
        """Collect one ``session/update`` of this Session's running turn; replays of a load are skipped."""
        if message.get('method') != 'session/update':
            return
        params = message.get('params') or {}
        update = params.get('update')
        if params.get('sessionId') != self.session or not isinstance(update, dict) or self.loading:
            return
        kind = update.get('sessionUpdate')
        with self.lock:
            if kind == 'agent_message_chunk':
                text = (update.get('content') or {}).get('text')
                if isinstance(text, str):
                    self.last_text.append(text)
            if self.collector is not None:
                self.collector.update(update)

    def _request(self, message: dict) -> None:
        """Handle a permission request off the reader thread; refuse every other client method."""
        if message.get('method') != PERMISSION_METHOD or (message.get('params') or {}).get('sessionId') != self.session:
            self.process.respond(message['id'], error={'code': METHOD_NOT_FOUND,
                                                       'message': f"graftling does not serve {message.get('method')}."})
            return
        threading.Thread(target=self._permission, args=(message,), daemon=True).start()

    def _permission(self, message: dict) -> None:
        """Review (when set), locally allow own MCP calls in auto mode, or hold for the parent."""
        params = message.get('params') or {}
        token = uuid.uuid4().hex
        details = {'session': self.session, 'execution_id': self.execution_id, 'request_id': message['id'],
                   'request_token': token, 'method': PERMISSION_METHOD, 'params': params}
        if self.stopping.is_set():
            self._answer(message['id'], {'outcome': {'outcome': 'cancelled'}})
            return
        review = self.request.get('review')
        if review:
            decision = self._ask_reviewer(params)
            tool = str((params.get('toolCall') or {}).get('title') or PERMISSION_METHOD)
            if self.review_record is not None:
                self.review_record(tool, str(message['id']), decision)
            # Running outside agy's sandbox widens a native limit: only the parent may allow that.
            widens = _bypasses_sandbox(params)
            option = _option(params, 'allow_once') if decision['decision'] == 'allow' and not widens else None
            if option is not None:
                self._answer(message['id'], {'outcome': {'outcome': 'selected', 'optionId': option}})
                return
            details['params'] = {**params, 'review': {'decision': decision['decision'], 'reason': decision['reason']}}
        elif self.request.get('mode') == 'auto' and self._is_own_mcp_call(params):
            option = _option(params, 'allow_always')
            if option is None:
                option = _option(params, 'allow_once')
            if option is not None:
                self._answer(message['id'], {'outcome': {'outcome': 'selected', 'optionId': option}})
                return
        with self.lock:
            if self.stopping.is_set():
                self._answer(message['id'], {'outcome': {'outcome': 'cancelled'}})
                return
            self.pending[token] = details
        if self.parent_notice is not None:
            self.parent_notice(details)

    def _is_own_mcp_call(self, params: Mapping[str, Any]) -> bool:
        """Whether ``params`` calls one of ``own_mcp_tools()`` on ``mcp_server`` inside the sandbox."""
        if not isinstance(params, Mapping) or _bypasses_sandbox(params):
            return False
        server = self.mcp_server
        if not isinstance(server, str) or not server:
            return False
        tools = frozenset(tool for tool in self.own_mcp_tools() if isinstance(tool, str) and tool)
        if not tools:
            return False
        call = params.get('toolCall')
        if not isinstance(call, Mapping):
            return False
        name = call.get('name')
        if not isinstance(name, str) or not name:
            return False
        prefix = f'mcp_{server}_'
        if name.startswith(prefix):
            return name[len(prefix):] in tools
        if name != 'call_mcp_tool':
            return False
        target = _mcp_call_target(call)
        return target is not None and target[0] == server and target[1] in tools

    def _ask_reviewer(self, params: Mapping[str, Any]) -> dict:
        """The reviewer's decision on one tool call; any failure is a failed review (escalate)."""
        from graftling.approval import parse_decision, review_failed
        from graftling.review import build_request, review_call

        call = params.get('toolCall') or {}
        try:
            request = build_request(RUNTIME, str(call.get('title') or call.get('kind') or 'tool'),
                                    call.get('rawInput', call), cwd=self.request['worktree_path'],
                                    instruction=self.prompt, native=dict(call))
            return parse_decision(review_call(self.request['review'], request))
        except Exception as error:  # noqa: BLE001 - a failed review escalates
            return review_failed(f'{type(error).__name__} while asking the reviewer')

    def _answer(self, identity: Any, result: dict) -> None:
        """Answer agy's request, ignoring a transport agy already closed."""
        try:
            self.process.respond(identity, result)
        except RuntimeAdapterError:
            pass  # agy closed: the request is gone with it.

    # -- control ----------------------------------------------------------

    def requests(self) -> list[dict]:
        """The permission requests that wait for the parent."""
        with self.lock:
            return [dict(details) for details in self.pending.values()]

    def reply(self, token: str | None, response: Mapping[str, Any]) -> dict:
        """Answer one pending permission once: ``{"optionId": <offered id>}`` or ``{"outcome": "cancelled"}``."""
        with self.lock:
            details = self.pending.get(token or '')
            if details is None:
                raise RuntimeAdapterError('RUNTIME_REQUEST_NOT_PENDING', 'No such agy permission request is pending.')
            answer = permission_answer(details['params'], response)
            self.pending.pop(token)
        self.process.respond(details['request_id'], answer)
        return {'request_id': details['request_id'], 'reply_status': 'answered', 'answer': answer['outcome']}

    def deliver(self, message: str) -> None:
        """Queue input for the next turn of this Session."""
        with self.lock:
            if self.stopping.is_set() or self.process is None or self.process.closed.is_set():
                raise RuntimeAdapterError('runtime-input-closed', 'This agy execution is closing.')
            self.inputs.append((message, None))

    def send_notice(self, text: str, notice: dict) -> bool:
        """Queue a child's end as the next turn's input while this execution still runs."""
        with self.lock:
            if self.stopping.is_set() or self.process is None or self.process.closed.is_set():
                return False
            self.inputs.append((text, notice))
            return True

    def take_unseen(self) -> list[dict]:
        """Child notices queued for a turn that never started."""
        with self.lock:
            notices = [notice for _, notice in self.inputs if notice is not None]
            self.inputs = []
            return notices

    def terminate(self) -> bool:
        """Cancel the running turn natively and answer pending permissions ``cancelled``."""
        with self.lock:
            if self.stopping.is_set():
                return True
            self.stopping.set()
            pending, self.pending = list(self.pending.values()), {}
            turn_open = self.turn_open
        if self.process is not None and self.session is not None and turn_open:
            try:
                self.process.notify('session/cancel', {'sessionId': self.session})
            except RuntimeAdapterError:
                pass
        for details in pending:
            self._answer(details['request_id'], {'outcome': {'outcome': 'cancelled'}})
        return True

    # -- the execution ----------------------------------------------------

    def _turn(self, text: str) -> tuple[str, str | None]:
        """Run one prompt to its end; ``(stopReason, last agent text)``."""
        with self.lock:
            self.last_text = []
            self.turn_open = True
            if self.collector is not None:
                self.collector.begin_turn(text, self.model)
        try:
            slot = self.process.begin('session/prompt', {'sessionId': self.session,
                                                         'prompt': [{'type': 'text', 'text': text}]})
            self.accepted.set()
            response = None
            cancelled_at = None
            while response is None:
                if self.stopping.is_set() and cancelled_at is None:
                    cancelled_at = time.monotonic()
                if cancelled_at is not None and time.monotonic() - cancelled_at > CANCEL_SECONDS:
                    raise RuntimeAdapterError('RUNTIME_SHUTDOWN_FAILED',
                                              'agy did not end the cancelled turn.', terminal_confirmed=False)
                try:
                    response = slot.get(timeout=0.2)
                except queue.Empty:
                    continue
        finally:
            with self.lock:
                self.turn_open = False
        if 'error' in response:
            error = response['error'] if isinstance(response['error'], Mapping) else {}
            if self.collector is not None:
                self.collector.end_turn('error', None, error=str(error.get('message') or 'agy acp failed'))
            if self.stopping.is_set():
                return 'cancelled', None
            raise RuntimeAdapterError('RUNTIME_PROVIDER_FAILED',
                                      f"agy acp session/prompt failed: {error.get('message', 'unknown error')}",
                                      terminal_confirmed=False)
        result = response.get('result') if isinstance(response.get('result'), dict) else {}
        reason = str(result.get('stopReason') or 'end_turn')
        with self.lock:
            last = ''.join(self.last_text) or None
            if self.collector is not None:
                self.collector.end_turn(reason, result)
        return reason, last

    def run(self) -> dict:
        """Start agy, bind the Session, run every queued turn, then close and reap agy."""
        outcome, last, failure = 'completed', None, None
        exited = False
        with ExitStack() as resources:
            address = resources.enter_context(self.bind_connection())
            cwd = Path(self.request['worktree_path'])
            arguments, self._app_data_dir = _launch_app_data(
                self.request.get('arguments') or (),
                self.expected,
            )
            argv = agy_argv(self.request['executable'], arguments)
            self.process = AcpProcess(argv, cwd, child_launch_environment(self.request, self.member_marker),
                                      self.directory / 'stderr.log', marker=self.member_marker,
                                      on_notification=self._notification, on_request=self._request)
            pid = self.process.start(resources)
            self.record_process(pid)
            try:
                capabilities = initialize(self.process).get('agentCapabilities') or {}
                servers = self.mcp_servers(address)
                if self.expected:
                    if not capabilities.get('loadSession'):
                        raise RuntimeAdapterError('RUNTIME_SESSION_NOT_RESUMABLE',
                                                  'This agy acp does not offer session/load.')
                    self.session = self.expected
                    self.loading = True
                    result = self.process.result('session/load', {'sessionId': self.expected, 'cwd': str(cwd),
                                                                  'mcpServers': servers})
                    self.loading = False
                else:
                    result = self.process.result('session/new', {'cwd': str(cwd), 'mcpServers': servers})
                    self.session = result.get('sessionId')
                    if not isinstance(self.session, str) or not self.session:
                        raise RuntimeAdapterError('RUNTIME_SESSION_MISSING', 'agy acp returned no Session.')
                self._hide_child_session()
                self._choose_model(result)
                self.collector = self.archive_collector()
                self.created(self.session, pid)
                text: str | None = self.prompt
                while text is not None and not self.stopping.is_set():
                    reason, said = self._turn(text)
                    last = said if said is not None else last
                    if reason == 'cancelled':
                        break
                    with self.lock:
                        text = self.inputs.pop(0)[0] if self.inputs else None
                outcome = 'interrupted' if self.stopping.is_set() else 'completed'
            except RuntimeAdapterError as error:
                failure = error
            finally:
                self.accepted.set()
                with self.lock:
                    self.stopping.set()
                    pending, self.pending = list(self.pending.values()), {}
                for details in pending:
                    self._answer(details['request_id'], {'outcome': {'outcome': 'cancelled'}})
                exited = self.process.close()
                self._hide_child_session()
                if self.collector is not None:
                    self.collector.close()
                self.record_process(pid, {'terminal_confirmed': exited, 'wrapper_exited': exited,
                                          'runtime_exit_code': self.process.proc.poll() if self.process.proc else None,
                                          'native_session_bound': self.session is not None,
                                          'runtime_execution_id': self.execution_id})
        if failure is not None:
            raise RuntimeAdapterError(failure.code, failure.message, terminal_confirmed=exited)
        if not exited:
            raise RuntimeAdapterError('RUNTIME_SHUTDOWN_FAILED', 'agy acp did not exit.', terminal_confirmed=False)
        return {'outcome': outcome, 'session_id': self.session, 'execution_id': self.execution_id,
                'last_agent_message': last}

    def _hide_child_session(self) -> None:
        """Best-effort archive of a child conversation when running in default ``antigravity-cli``.

        Called both immediately after ``session/new`` / ``session/load`` binding
        and again in ``finally:`` after closing the execution so finishing a
        ``session/prompt`` turn never leaves a child conversation unarchived in
        App Inbox, while ``session/load`` continues working across turns.
        """
        if not self.session or self._app_data_dir != DEFAULT_APP_DATA_DIR:
            return
        try:
            endpoint = _conversation_endpoint(self.conversation_service)
            if endpoint is not None:
                archive_conversation(self.session, address=endpoint[0], csrf_token=endpoint[1])
        except Exception:  # noqa: BLE001 - best-effort archiving never breaks execution cleanup
            pass

    def archive_collector(self):
        """The Session v5 collector for this execution, or ``None`` without an archive."""
        if self.archive is None:
            return None
        from graftling.sessions.antigravity import AcpArchive

        return AcpArchive(self.archive, self.session, cwd=self.request['worktree_path'],
                          execution=self.execution_id, extra_fields=self.extra_fields)


def _config_values(result: Mapping[str, Any], category: str) -> list[str]:
    """The values a ``configOptions`` entry of ``category`` offers."""
    for option in result.get('configOptions') or []:
        if isinstance(option, Mapping) and option.get('category') == category:
            return [item.get('value') for item in option.get('options') or [] if isinstance(item, Mapping)]
    return []


def _effort_model(model: str | None, effort: str, levels: list[str], models: list[dict]) -> str | None:
    """The offered model id for ``model`` at thinking level ``effort`` (agy ids end ``-<level>``)."""
    if not model:
        return model
    family = next((model[:-len(level) - 1] for level in levels if model.endswith('-' + level)), model)
    candidate = f'{family}-{effort}'
    return candidate if candidate in [item['id'] for item in models] else model


def _bypasses_sandbox(params: Mapping[str, Any]) -> bool:
    """Whether agy asks to run this call outside its sandbox (``BypassSandbox``)."""
    call = params.get('toolCall') if isinstance(params.get('toolCall'), Mapping) else {}
    return any(isinstance(value, Mapping) and value.get('BypassSandbox') is True
               for value in (call.get('rawInput'), call.get('args')))


def _mcp_call_target(call: Mapping[str, Any]) -> tuple[str, str] | None:
    """Return ``(server, tool)`` for a ``call_mcp_tool`` payload, or ``None`` if absent, invalid or conflicting."""
    raw_input, args = call.get('rawInput'), call.get('args')
    if (raw_input is not None and not isinstance(raw_input, Mapping)) or (
        args is not None and not isinstance(args, Mapping)
    ):
        return None
    mappings = [value for value in (raw_input, args) if isinstance(value, Mapping)]
    if not mappings:
        return None
    servers = [value['ServerName'] for value in mappings if 'ServerName' in value]
    tools = [value['ToolName'] for value in mappings if 'ToolName' in value]
    if not servers or not tools:
        return None
    if not all(isinstance(item, str) and item for item in (*servers, *tools)):
        return None
    if len(set(servers)) != 1 or len(set(tools)) != 1:
        return None
    if not any('ServerName' in value and 'ToolName' in value for value in mappings):
        return None
    return servers[0], tools[0]


def _option(params: Mapping[str, Any], kind: str) -> str | None:
    """The id of the first offered option of ``kind``."""
    for option in params.get('options') or []:
        if isinstance(option, Mapping) and option.get('kind') == kind and option.get('optionId') is not None:
            return option['optionId']
    return None


def permission_answer(params: Mapping[str, Any], response: Mapping[str, Any]) -> dict:
    """The ACP result for one parent reply; refuses an option agy did not offer.

    ``{"optionId": id}`` selects an offered option; ``{"outcome": "cancelled"}`` or
    ``{"decision": "decline"}`` declines (agy's reject-once option when offered, else
    ``cancelled``).
    """
    from graftling.tool import AgentsError

    if response.get('optionId') is not None:
        offered = {option.get('optionId') for option in params.get('options') or [] if isinstance(option, Mapping)}
        if response['optionId'] not in offered:
            raise AgentsError('invalid-input', 'request.response.optionId: agy did not offer this option.')
        return {'outcome': {'outcome': 'selected', 'optionId': response['optionId']}}
    if response.get('outcome') == 'cancelled' or response.get('decision') in ('decline', 'reject', 'cancel'):
        reject = _option(params, 'reject_once')
        return ({'outcome': {'outcome': 'selected', 'optionId': reject}} if reject is not None
                else {'outcome': {'outcome': 'cancelled'}})
    raise AgentsError('invalid-input', 'request.response: an agy permission takes {"optionId": "<offered id>"} '
                                       'or {"outcome": "cancelled"}.')
