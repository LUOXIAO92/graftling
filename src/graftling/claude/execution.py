"""Own Claude Code's official stream-JSON control transport for one invocation."""
from __future__ import annotations

from collections import Counter
from contextlib import ExitStack
from concurrent.futures import Future
import copy
import hashlib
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
import uuid
from typing import Callable, Sequence

from graftling import AgentsResult, __version__
from graftling.approval import REVIEW_METHOD, parse_decision, review_failed
from graftling.discovery import handle_request as discover_agents
from graftling.mcp import tool_documents
from graftling.tool import TOOL_NAME
from graftling.extra_tools import (ExtraTool, call_extra_tool, descriptors as extra_descriptors,
                                   extra_tool_table)
from graftling import SessionArchive
from graftling.sessions.claude_history import read_records
from graftling.child_env import child_environment, consumer_environment
from graftling.member_processes import MEMBER_RUN_ENV, new_marker
from graftling.process_tree import KILL, TERMINATE, OwnedTree
from graftling.tool_descendants import DescendantSampler, stop_tool_processes
from graftling.connection import CONNECTION_ENV
from .settings import GATEWAY_EXCLUDED, GATEWAY_SETTING_SOURCES, login_variables
from .support import write_text_durably, write_yaml_durably, yaml_sections, credential_environment, redact

from graftling.links import require_symbolic_links
from graftling.runtime import RuntimeAdapterError, SessionStarted
from .diagnostics import (
    launch_projection, model_projection, native_projection, warning_projection,
)

# Claude Code's limit for a UserPromptSubmit hook callback reply.
PROMPT_HOOK_LIMIT_SECONDS = 30
# Reported modes narrower than the requested one (578): Claude asks (default/manual),
# only plans (plan) or refuses what it would ask (dontAsk). A child goes on under them.
NARROWER_MODES = {'auto': frozenset({'default', 'manual', 'plan', 'dontAsk'}),
                  'default': frozenset({'plan', 'dontAsk'})}
# The MCP server name graftling registers its TOOL_NAME tool under: the model
# sees mcp__<this>__subagents. A consumer serving its own entry sets ``mcp_server``.
MCP_SERVER = 'graftling'
# The host answers a PreToolUse hook before its timeout, so nothing depends on what
# Claude does past it. See PUBLIC_API.md 4.1 for what is known.
REVIEW_HOOK_MIN_SECONDS = 600
# Claude Code built-in tool names known to graftling. Advisory only: a deny
# entry outside it that the child lacks is reported as unconfirmed, never refused,
# since a newer Claude Code may add tools (551).
KNOWN_BUILTIN_TOOLS = frozenset({
    'Agent', 'Task', 'Bash', 'BashOutput', 'KillShell', 'Edit', 'MultiEdit', 'Write', 'Read', 'Glob', 'Grep',
    'LS', 'NotebookEdit', 'NotebookRead', 'WebFetch', 'WebSearch', 'TodoWrite', 'ExitPlanMode', 'SlashCommand',
    'Skill', 'ListMcpResourcesTool', 'ReadMcpResourceTool',
})
REVIEW_HOOK_MARGIN_SECONDS = 60

# The default built-in tools of the child's own Claude Code, read at run time (576).
# --restricted keeps the commands-and-code tools (Bash, ...) and WebFetch off
# unless --tools names them, and `--tools default` does not name them, so a child
# whose create names no tools gets `--tools <this set>`. Nothing is hard-coded.
# The set is the default WITHOUT a login; account-level availability under the
# user's login can remove tools from it (seen: WebFetch), and Claude Code then
# does not offer them although --tools names them (tool_check reports them).
TOOL_PROBE_TIMEOUT_SECONDS = 60
TOOL_PROBE_CREDENTIALS = ('ANTHROPIC_API_KEY', 'ANTHROPIC_AUTH_TOKEN', 'CLAUDE_CODE_OAUTH_TOKEN')
# The discard port: nothing listens there, so even a found credential reaches nothing.
TOOL_PROBE_BASE_URL = 'http://127.0.0.1:9'
_default_tools: dict[str, list[str]] = {}
_default_tools_lock = threading.Lock()


def tool_probe_argv(executable: str, model: str, permission_mode: str | None) -> list[str]:
    """Return the probe's argv: unrestricted, no settings sources, no MCP, no Session file."""
    argv = [executable, '--print', '--verbose', '--input-format', 'stream-json', '--output-format', 'stream-json',
            '--setting-sources', '', '--strict-mcp-config', '--mcp-config', json.dumps({'mcpServers': {}}),
            '--no-session-persistence', '--model', model]
    return argv + (['--permission-mode', permission_mode] if permission_mode is not None else [])


def tool_probe_environment(environment: dict, config_dir: Path) -> dict:
    """Return the child's environment without credentials, in a graftling-owned empty home."""
    probe = {key: value for key, value in environment.items() if key not in TOOL_PROBE_CREDENTIALS}
    probe.update(CLAUDE_CONFIG_DIR=str(config_dir), ANTHROPIC_BASE_URL=TOOL_PROBE_BASE_URL)
    return probe


def _pump(stream, chunks: queue.Queue) -> None:
    """Forward ``stream``'s output to ``chunks`` as ``(stream, bytes)``; empty bytes mark its end."""
    try:
        while True:
            chunk = os.read(stream.fileno(), 65536)
            chunks.put((stream, chunk))
            if not chunk:
                return
    except (OSError, ValueError):
        chunks.put((stream, b''))


def read_init_tools(argv: list[str], environment: dict, cwd: Path,
                    timeout: float = TOOL_PROBE_TIMEOUT_SECONDS) -> tuple[list[str] | None, str]:
    """Start ``argv``, send one message, return (system-init tools, cause); stop the tree at init.

    No model call is made: the init event precedes the request, the process is
    stopped once it arrives, and the probe has no credential and a closed base URL.
    One reader thread per pipe, since ``select`` waits on pipes only on POSIX (M2).
    """
    tree = None
    try:
        tree = OwnedTree()
        proc = tree.start(argv, cwd=cwd, env=environment, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE)
    except OSError as error:
        if tree is not None:
            tree.close()
        return None, f'could not start {argv[0]}: {type(error).__name__}'
    deadline, buffer, err, init = time.monotonic() + timeout, b'', b'', None
    chunks: queue.Queue = queue.Queue()
    readers = [threading.Thread(target=_pump, args=(stream, chunks), daemon=True)
               for stream in (proc.stdout, proc.stderr)]
    for reader in readers:
        reader.start()
    try:
        try:
            proc.stdin.write(b'{"type": "user", "message": {"role": "user", "content": "."}}\n')
            proc.stdin.flush()
        except OSError:
            pass
        open_streams = len(readers)
        while open_streams and init is None and time.monotonic() < deadline:
            try:
                stream, chunk = chunks.get(timeout=min(0.5, max(0.0, deadline - time.monotonic())))
            except queue.Empty:
                continue
            if not chunk:
                open_streams -= 1
            elif stream is proc.stderr:
                err = (err + chunk)[-2000:]
            else:
                buffer += chunk
                while init is None and b'\n' in buffer:
                    line, buffer = buffer.split(b'\n', 1)
                    try:
                        event = json.loads(line)
                    except ValueError:
                        continue
                    if isinstance(event, dict) and event.get('type') == 'system' and event.get('subtype') == 'init':
                        init = event
    finally:
        with tree:
            for step in (TERMINATE, KILL):
                try:
                    tree.signal(step)
                except (ProcessLookupError, PermissionError):
                    pass
                try:
                    proc.wait(5)
                    break
                except subprocess.TimeoutExpired:
                    continue
        for reader in readers:
            reader.join(5)
        for stream in (proc.stdin, proc.stdout, proc.stderr):
            stream.close()
    if init is None:
        last = err.decode(errors='replace').strip().splitlines()[-1:] or ['no stderr']
        cause = 'no system/init within %d s' % timeout if time.monotonic() >= deadline else 'no system/init'
        return None, f'{cause} (exit {proc.returncode}; stderr: {redact(last[0][:300])})'
    tools = init.get('tools')
    if not isinstance(tools, list):
        return None, 'system/init has no tools list'
    return [name for name in tools if isinstance(name, str) and not name.startswith('mcp__')], 'ok'


def tool_probe_key(executable: str, version: object, model: str, permission_mode: str | None,
                   environment: dict) -> str:
    """Cache key: the resolved executable, its version and file, and what the set may depend on."""
    path = Path(executable).resolve()
    stat = path.stat()
    facts = [str(path), str(version), stat.st_mtime_ns, stat.st_size, model, permission_mode,
             sorted((k, v) for k, v in environment.items() if k.startswith('CLAUDE_CODE_'))]
    return hashlib.sha256(json.dumps(facts).encode()).hexdigest()[:32]


def probe_default_tools(executable: str, version: object, model: str, permission_mode: str | None,
                  environment: dict, state: Path) -> list[str]:
    """Return Claude Code's default built-in tools without a login, probed once per key (576).

    The probe has an empty config directory and no credential, so this is the
    default before any account-level availability: under the user's login
    Claude Code can withhold some of these tools (on the real host WebFetch was
    absent from every logged-in session and present only in this probe). They
    are still passed in ``--tools``; Claude Code does not offer them, and the
    child reports them in ``tool_check``'s ``default_tools_not_offered``.
    ``state`` is graftling's own private directory (never the user's ~/.claude);
    the set is cached there as ``claude-default-tools/<key>.json``. A probe that
    finds no set raises ``RUNTIME_REQUEST_FAILED``: there is no fixed fallback.
    """
    key = tool_probe_key(executable, version, model, permission_mode, environment)
    directory = state / 'claude-default-tools'
    cache = directory / f'{key}.json'
    with _default_tools_lock:
        if key in _default_tools:
            return list(_default_tools[key])
        try:
            stored = json.loads(cache.read_text(encoding='utf-8'))
            if isinstance(stored.get('tools'), list) and stored['tools']:
                _default_tools[key] = list(stored['tools'])
                return list(stored['tools'])
        except (OSError, ValueError, AttributeError):
            pass
        directory.mkdir(parents=True, exist_ok=True)
        scratch = Path(tempfile.mkdtemp(prefix='probe-', dir=directory))
        try:
            (scratch / 'home').mkdir()
            (scratch / 'cwd').mkdir()
            tools, cause = read_init_tools(tool_probe_argv(executable, model, permission_mode),
                                           tool_probe_environment(environment, scratch / 'home'), scratch / 'cwd')
        finally:
            shutil.rmtree(scratch, ignore_errors=True)
        if not tools:
            raise RuntimeAdapterError('RUNTIME_REQUEST_FAILED', (
                "Could not read Claude Code's default tools for a child whose create names no tools "
                f"({cause if tools is None else 'the default set is empty'}). Name the child's tools in "
                "create's tools, for example [\"Bash\", \"Read\", \"Edit\"]."))
        write_text_durably(cache, json.dumps({
            'executable': str(Path(executable).resolve()), 'version': str(version), 'model': model,
            'permission_mode': permission_mode, 'tools': tools}, indent=1) + '\n')
        _default_tools[key] = list(tools)
        return list(tools)


def interpreter_prefixes() -> list[str]:
    """This interpreter's prefixes, resolved and without repeats, for the child's sandbox reads.

    A venv or ``uv tool`` environment's ``sys.prefix`` holds no standard library; the
    sandboxed child's Python also reads ``sys.base_prefix`` (and a legacy ``real_prefix``).
    """
    found = [sys.prefix, sys.base_prefix, getattr(sys, 'real_prefix', None)]
    return list(dict.fromkeys(str(Path(prefix).resolve()) for prefix in found if prefix))


class ClaudeExecution:
    """Keep native permissions, registration and terminal evidence on one pipe."""

    # Optional (message, details) -> receipt replacing the Runner parent notice.
    parent_notice = None
    # The probed default tool set and the probe's (environment, state), set during launch (576).
    default_tools: list[str] | None = None
    tool_probe: tuple[dict, Path] | None = None
    # Optional receiver of a non-empty tool_check (551), e.g. the Agent record.
    tool_report = None
    # Optional receiver of the full model Claude started for a catalog alias (574).
    model_report = None
    # Optional receiver of a narrower permission mode Claude reported than requested (578).
    permission_report = None
    resolved_model = None
    host_connection = None
    # The variable naming the owner channel when a consumer, not ``bind``, owns it.
    connection_env = CONNECTION_ENV
    # graftling's own markers that describe the parent's Session, never a child's.
    PARENT_MARKERS = ('GRAFTLING_NATIVE_', 'GRAFTLING_CLAUDE_HOST_', 'GRAFTLING_DSH_PACKAGE')
    # The MCP server this Session registers its agents tool under.
    mcp_server = MCP_SERVER

    def __init__(
        self,
        request: dict,
        prompt: str,
        directory: Path,
        started: SessionStarted,
        created: SessionStarted,
        trace_file: Path,
        expected_session: str | None,
    ) -> None:
        """Capture inputs; process creation belongs exclusively to run()."""
        self.request = copy.deepcopy(request)
        self.prompt = prompt
        self.directory = directory
        self.started = started
        self.created = created
        self.trace = trace_file
        self.expected = expected_session
        self.session: str | None = None
        self.native_id = expected_session or str(uuid.uuid4())
        self._execution_id = uuid.uuid4().hex
        # Inherited by every tool command, even one that leaves the process group.
        self.member_marker = new_marker()
        # The Runtime's descendants, sampled while it lives; macOS hides the
        # marker of platform binaries such as /bin/zsh (459). Never under the Agent lock.
        self.tool_descendants = directory / f'tool-descendants-{self._execution_id}.json'
        self.descendants = DescendantSampler(self.tool_descendants, self.member_marker)
        self.proc: subprocess.Popen | None = None
        # The process tree of ``proc``: a POSIX process group or a Windows job (635).
        self.tree: OwnedTree | None = None
        self.events: queue.Queue = queue.Queue()
        # Native control requests in arrival order, answered ahead of the
        # collection backlog; ``events`` still archives them in native order.
        self.controls: queue.Queue = queue.Queue()
        self.prompt_received: dict[str, tuple[float, float]] = {}
        self.pending: dict[str, dict] = {}
        self.lock = threading.RLock()
        self.write_lock = threading.Lock()
        self.stopping = threading.Event()
        self.done = threading.Event()
        self.termination_checked = threading.Event()
        self.outcome: dict | None = None
        self.terminal_confirmed = False
        self.accepting = True
        self.sent = 0
        self.input_ids: set[str] = set()
        self.transcript: Path | None = None
        self.results = 0
        self.echoes = 0
        self.native_state: str | None = None
        self.drained_native_state: str | None = None
        self.stdout_eof = False
        self.stderr_eof = False
        self.task_released = False
        # Wall seconds of the latest prompt hook reply that missed Claude's limit.
        self.dropped_prompt_seconds: float | None = None
        self.independent = False
        self.archive: SessionArchive | None = None
        # Header ``extra_fields`` for a Session this execution archives first.
        self.extra_fields: dict | None = None
        self.agents_callback: Callable[[dict], AgentsResult] | None = None
        # Host tools served beside agents to an independent child, by name.
        self.extra_tools: dict[str, ExtraTool] = {}
        self.collector = None
        # Exact read-only resource settings applied before the first prompt.
        self.resource_settings: dict | None = None
        self.collection: queue.Queue = queue.Queue()
        self.collection_failure: Exception | None = None
        self.sdk_tools_listed = False
        self.sdk_calls: dict[str, tuple[dict, Future]] = {}
        self.displayed: set[tuple[str, str]] = set()
        # Review plugin state, unused without ``request['review']``: calls allowed
        # so far as (tool_use_id, call), one parent release per accepted call,
        # and the hook callbacks still under review.
        self.review_allowed: list[tuple[str | None, tuple[str, str]]] = []
        self.review_releases: Counter = Counter()
        self.reviewing: set[str] = set()
        self.turn_ended = False
        self.diagnostics = {'session_id': self.native_id, 'execution_id': self.execution_id,
                            'launch': 'unknown', 'popen_returned': False,
                            'initialize': {'reason': 'unknown'}, 'system_init': {'reason': 'unknown'},
                            'warnings': []}
        self.diagnostic_sections: dict = {}

    def record_process(self, pid: int, outcome: dict | None = None) -> None:
        """Let the owning consumer retain process lifecycle observations."""

    def _collector(self, resources: ExitStack):
        """Collect into the bound archive; without one, plain control archives nothing.

        A consumer may still supply its own ``collector`` before ``run()``.
        """
        if self.collector is not None or self.archive is None:
            return self.collector
        from graftling.sessions.claude import ClaudeJsonlCollector

        provider = self.request.get('provider', 'native')
        if provider == 'native' and not self.request.get('base_url'):
            provider = 'anthropic'
        return ClaudeJsonlCollector(self.archive, self.native_id,
                                    Path(self.request['worktree_path']), self.execution_id,
                                    provider=provider, resumed=self.expected is not None,
                                    extra_fields=self.extra_fields)

    def bind_connection(self, resources: ExitStack) -> str | None:
        """Expose CLI calls only through the native owner's PID-bound channel."""
        if self.host_connection is None:
            return None
        directory = Path(resources.enter_context(tempfile.TemporaryDirectory(prefix='agents-claude-')))
        return resources.enter_context(self.host_connection(directory))

    def _collect_child(self, event: dict) -> None:
        """Archive a finished native helper's own transcript beside its parent Session.

        This hook arrives on the owned stdio channel, so its Session is the
        identity. Its cwd is wherever a Bash ``cd`` left the member.
        """
        if self.archive is None:
            return
        from .collection import collect_hook_event

        collect_hook_event(self.archive, event, Path(self.request['worktree_path']),
                           extra_fields=self.extra_fields, native_id=self.native_id)

    @property
    def agents_tool(self) -> str:
        """Return the ``TOOL_NAME`` tool's native name, ``mcp__<mcp_server>__subagents``.

        It is the child's channel to its parent, limited by graftling's own
        authority checks, so review lets it through: reviewing it would block
        ask_parent and status when the reviewer is down. A tool of that name
        on any other server is reviewed.
        """
        return f'mcp__{self.mcp_server}__{TOOL_NAME}'

    @property
    def exempt_tools(self) -> list[str]:
        """Native names of the owner's extra tools, which run without a review or permission ask (551).

        Like ``TOOL_NAME``, each keeps its owner's own authorization; the owner
        declared it for this child, so asking the user adds nothing. A tool the
        create disallowed is never offered, so never exempt.
        """
        return [f'mcp__{self.mcp_server}__{name}' for name in self.extra_tools]

    def _parent_notice(self, message: str, details: dict) -> dict:
        """Require the owning host to bind native permission delivery."""
        raise RuntimeAdapterError('RUNTIME_REQUEST_UNHANDLED', 'No parent notice receiver is bound.')

    def native_settings(self, address: str | None) -> tuple[dict, dict]:
        """Keep native sandbox and read-only grants without project policy."""
        request = self.request
        cwd = Path(request['worktree_path']).resolve()
        home = Path(request['runtime_home']).resolve()
        resources = request.get('resources', [])
        private = self.directory.parent.parent.resolve()
        if any(Path(p).resolve().is_relative_to(private) or private.is_relative_to(Path(p).resolve())
               for p in resources):
            raise RuntimeAdapterError('RUNTIME_ACCESS_DENIED', 'A resource grant would expose private control state.')
        denied = [str(home), str(self.directory.parent.parent), *resources]
        readonly = request['worktree_access'] == 'read'
        settings = {
            'permissions': {
                'blockReadsOutsideWorkingDirectories': True,
                'allow': [rule for p in resources for rule in (f'Read(/{p})', f'Read(/{p}/**)')],
                'deny': [rule for p in denied for rule in (f'Edit(/{p})', f'Edit(/{p}/**)')]
                        + [rule for p in (str(home), str(self.directory.parent.parent))
                           for rule in (f'Read(/{p})', f'Read(/{p}/**)')]
                        + (['Edit', 'Write', 'NotebookEdit'] if readonly else []),
                'additionalDirectories': [],
            },
            'sandbox': {
                'enabled': True, 'failIfUnavailable': True, 'allowUnsandboxedCommands': False,
                'autoAllowBashIfSandboxed': False, 'excludedCommands': [],
                'filesystem': {
                    'denyRead': [str(home), str(self.directory.parent.parent)],
                    'allowRead': [*resources, *([address] if address else []), *interpreter_prefixes()],
                    'allowWrite': [address] if address else [],
                    'denyWrite': [*denied, *([str(cwd)] if readonly else [])],
                },
            },
        }
        return settings, {'mcpServers': {}}

    def configure_independent(
        self,
        *,
        archive: SessionArchive | None,
        agents_callback: Callable[[dict], AgentsResult],
        extra_fields: dict | None = None,
        extra_tools: Sequence[ExtraTool] | None = None,
    ) -> None:
        """Bind the core's archive choice and verified caller before starting.

        ``extra_fields`` goes to the header of a Session first archived here.
        ``extra_tools`` are the host's own tools served beside ``TOOL_NAME`` on the
        same in-process server (see :mod:`graftling.extra_tools`).
        """
        if self.proc is not None:
            raise ValueError('Claude execution is already started.')
        # A tool the create disallows, by its own or its native name, is not offered (551).
        denied = set(self.request.get('disallowed_tools') or ())
        self.extra_tools = {name: tool for name, tool in extra_tool_table(extra_tools).items()
                            if name not in denied and f'mcp__{self.mcp_server}__{name}' not in denied}
        self.independent = True
        self.archive = archive
        self.extra_fields = extra_fields
        self.agents_callback = agents_callback

    def _sdk_message(self, event: dict) -> None:
        """Serve the official SDK's in-process MCP transport on the owned pipe."""
        request = event['request']
        if request.get('server_name') != self.mcp_server or self.agents_callback is None:
            raise RuntimeAdapterError('RUNTIME_REQUEST_UNHANDLED', 'Unknown SDK MCP server.')
        message = request.get('message', {})

        def respond() -> None:
            """Keep long tool calls off the pipe reader so interruption stays live."""
            try:
                method = message.get('method')
                params = message.get('params', {})
                if method == 'initialize':
                    result = {'protocolVersion': params.get('protocolVersion', '2025-06-18'),
                              'capabilities': {'tools': {}}, 'serverInfo': {'name': TOOL_NAME, 'version': __version__}}
                elif method == 'tools/list':
                    result = {'tools': tool_documents() + extra_descriptors(self.extra_tools)}
                    self.sdk_tools_listed = True
                elif method == 'tools/call' and (params.get('name') == TOOL_NAME
                                                 or params.get('name') in self.extra_tools):
                    if self.session is None or self.stopping.is_set():
                        raise ValueError('Claude caller is not bound to an active execution.')
                    value = self._agents_call(message)
                    result = {'content': [{'type': 'text', 'text': json.dumps(value.document, ensure_ascii=False)}],
                              'structuredContent': value.document, 'isError': value.failed}
                elif method in {'ping', 'notifications/initialized', 'notifications/cancelled'}:
                    result = {}
                else:
                    response = {'jsonrpc': '2.0', 'id': message.get('id'),
                                'error': {'code': -32601, 'message': 'Unsupported MCP method.'}}
                    self._reply(event['request_id'], {'mcp_response': response})
                    return
                response = {'jsonrpc': '2.0', 'id': message.get('id'), 'result': result}
                self._reply(event['request_id'], {'mcp_response': response} if 'id' in message else {})
            except Exception as error:
                if not self.stopping.is_set() and not self.done.is_set():
                    self.events.put({'type': 'transport_error', 'exception': type(error).__name__})

        threading.Thread(target=respond, daemon=True).start()

    def _agents_call(self, message: dict) -> AgentsResult:
        """Reuse the exact native tool-call receipt on transport retransmission."""
        if 'id' not in message:
            raise ValueError('An SDK tool call needs a JSON-RPC request identity.')
        key = json.dumps(message['id'])
        with self.lock:
            prior = self.sdk_calls.get(key)
            if prior is None:
                future = Future()
                self.sdk_calls[key] = (copy.deepcopy(message), future)
            else:
                original, future = prior
                if original != message:
                    raise ValueError('SDK request identity was reused with different arguments.')
        if prior is None:
            params = message.get('params', {})
            try:
                if params.get('name') in self.extra_tools:
                    future.set_result(call_extra_tool(self.extra_tools, params['name'],
                                                      params.get('arguments', {})))
                else:
                    future.set_result(discover_agents(params.get('arguments', {}),
                                                      self.agents_callback,
                                                      files=Path(self.request['worktree_path'])))
            except BaseException as error:
                future.set_exception(error)
                raise
        return future.result()

    @property
    def execution_id(self) -> str:
        """Return the exact Worker invocation identity before native registration."""
        return self._execution_id

    def _send(self, document: dict) -> None:
        """Serialize protocol writes to the owned process only."""
        with self.write_lock:
            try:
                if self.proc is None or self.proc.poll() is not None:
                    raise OSError('closed')
                self.proc.stdin.write(json.dumps(document) + '\n')
                self.proc.stdin.flush()
            except (OSError, ValueError) as error:
                raise RuntimeAdapterError('RUNTIME_TRANSPORT_FAILED', 'Claude input pipe is closed.') from error

    def _save_diagnostics(self) -> None:
        """Persist only this execution's allowlisted diagnostic snapshot."""
        with self.lock:
            # Each batch rewrites it twice; only changed sections are dumped again (468).
            write_text_durably(self.directory / f'claude-diagnostics-{self.execution_id}.yml',
                               yaml_sections(self.diagnostics, self.diagnostic_sections))

    def _diagnostic_warning(self, source: str, text: object) -> None:
        """Retain at most eight fixed warning labels, with no native free text."""
        with self.lock:
            for label in warning_projection(text):
                record = {'source': source, 'category': label}
                if record not in self.diagnostics['warnings'] and len(self.diagnostics['warnings']) < 8:
                    self.diagnostics['warnings'].append(record)
                    self._save_diagnostics()

    def _control(self, subtype: str, **fields: object) -> str:
        """Send one official SDK control request; an ACK is not completion."""
        identity = uuid.uuid4().hex
        self._send({'type': 'control_request', 'request_id': identity,
                    'request': {'subtype': subtype, **fields}})
        return identity

    def _reply(self, identity: str, response: dict) -> None:
        """Return a correlated native hook or permission response."""
        self._send({'type': 'control_response', 'response': {
            'subtype': 'success', 'request_id': identity, 'response': response,
        }})

    def _prompt(self, text: str) -> None:
        """Queue a native user message while counting each expected result."""
        message = {'type': 'user', 'session_id': self.native_id,
                   'message': {'role': 'user', 'content': text}, 'parent_tool_use_id': None,
                   'uuid': str(uuid.uuid4())}
        self.input_ids.add(message['uuid'])
        self._send(message)
        self.events.put({**message, 'graftling_direction': 'sent'})
        self.sent += 1
        self.turn_ended = False

    def _collect(self) -> None:
        """Archive native records in arrival order, off the protocol loop.

        Each message record makes the collector re-read the transcript and
        rewrite the archive, which grows with the Session. A native hook waits
        only 30 s, so the run loop keeps answering hooks while this thread
        collects. The first failure is kept for the run loop to raise.
        """
        pending = []
        batches = 0
        elapsed = 0.0
        while True:
            item = pending.pop() if pending else self.collection.get()
            if item is None:
                return
            if self.collection_failure is not None:
                continue
            began = time.monotonic()
            progress = {'batches': batches, 'elapsed_seconds': elapsed,
                        'batch_started_at': time.time(), 'batch_complete': False}
            try:
                with self.lock:
                    self.diagnostics['collection_progress'] = progress
                    self._save_diagnostics()
                if item[0] == 'bind':
                    if item[3] is None:
                        self.collector.bind(item[1], item[2])
                    else:
                        self.collector.bind(item[1], item[2], item[3])
                else:
                    records = [(item[1], item[2])]
                    # Read one archive snapshot for the already received batch,
                    # not once per fragment. Binding and end remain ordered.
                    for _ in range(self.collection.qsize()):
                        following = self.collection.get_nowait()
                        if following is None or following[0] != 'event':
                            pending.append(following)
                            break
                        records.append((following[1], following[2]))
                    self.collector.accept_batch(records)
            except Exception as error:
                self.collection_failure = error
            finally:
                batches += 1
                elapsed += time.monotonic() - began
                with self.lock:
                    self.diagnostics['collection_progress'] = {
                        **progress, 'batches': batches, 'elapsed_seconds': elapsed,
                        'batch_complete': True, 'queued_records': self.collection.qsize(),
                    }
                    try:
                        self._save_diagnostics()
                    except Exception as error:
                        if self.collection_failure is None:
                            self.collection_failure = error

    def _absorbed_inputs(self) -> int:
        """Count sent inputs that the native CLI absorbed into a running turn.

        Such an input gets no result of its own, and its stream echo and the
        result's ``queued_turn_count`` are not reliably present. The transcript
        records each absorption as a queue removal with reason
        ``absorbed_mid_turn``, naming the input's UUID directly or through
        the delivery ID of its ``queued_command`` attachment.
        """
        if self.transcript is None:
            return 0
        try:
            records = read_records(self.transcript, self.session)
        except (OSError, ValueError):
            return 0

        sources = {}
        for record in records:
            attachment = record.get('attachment')
            if isinstance(attachment, dict) and attachment.get('type') == 'queued_command':
                sources[attachment.get('delivery_id')] = attachment.get('source_uuid')

        absorbed = set()
        for record in records:
            if (record.get('type') == 'queue-operation' and record.get('operation') == 'remove'
                    and record.get('reason') == 'absorbed_mid_turn'):
                source = record.get('commandUuid') or sources.get(record.get('deliveryId'))
                if source in self.input_ids:
                    absorbed.add(source)
        return len(absorbed)

    def tool_arguments(self) -> list[str]:
        """Return the native tool flags (551, 576).

        The child runs under ``--restricted``, which keeps Claude Code's
        commands-and-code tools (Bash and the like) and WebFetch off unless
        ``--tools`` names them; ``--tools default`` does not name them. So
        ``--tools`` is always passed: the create's ``tools`` when given,
        otherwise ``default_tool_set()``, the set the child's own Claude Code
        offers without ``--restricted`` and without a login (probed at run time;
        nothing is hard-coded). Account-level availability under the login can
        remove tools from it (seen: WebFetch): they are passed in ``--tools``,
        Claude Code does not offer them, and ``tool_check`` reports them as
        ``default_tools_not_offered``. ``disallowed_tools`` removes tools (``--disallowedTools``).
        A subclass that returns its own flags without calling this never probes.

        Neither grants a use. Under ``--restricted`` the child reads no user,
        project or local settings files; managed settings and graftling's own
        ``--settings`` apply. A call those do not pre-allow asks through
        ``can_use_tool``, which goes to the direct parent, and a tool they deny
        stays off.
        """
        request = self.request
        chosen = request.get('tools')
        argv = ['--tools', ','.join(self.default_tool_set() if chosen is None else chosen)]
        if request.get('disallowed_tools'):
            argv += ['--disallowedTools', ','.join(request['disallowed_tools'])]
        return argv

    def default_tool_set(self) -> list[str]:
        """Return the child's Claude Code default built-in set without a login, probed once (576).

        Tools that account-level availability withholds under the login are
        included; the child's Claude Code does not offer them (see
        ``probe_default_tools``). Uses the probe environment and state ``_prepare`` stored; records the
        set as ``default_tools`` and in the diagnostics. Raises
        ``RUNTIME_REQUEST_FAILED`` when the probe finds no set.
        """
        if self.default_tools is None:
            if self.tool_probe is None:
                raise ValueError('The default tool set is probed only during launch preparation.')
            environment, state = self.tool_probe
            request = self.request
            self.default_tools = probe_default_tools(request['executable'], request.get('version'), request['model'],
                                                     request.get('permission_mode'), environment, state)
            self.diagnostics['default_tools'] = list(self.default_tools)
        return list(self.default_tools)

    def tool_check(self, offered: object) -> dict:
        """Compare the create's tool entries with the child's system-init tools (551).

        Claude Code's built-in set depends on its version, so names cannot be
        checked before start, and it ignores an unknown ``--tools`` or
        ``--disallowedTools`` name. Returned, and reported to the parent:
        ``tools_not_offered`` (an available-set entry the child does not have:
        unknown, or denied by its settings), ``disallowed_still_offered`` (a
        deny that did not remove the tool) and ``disallowed_unconfirmed`` (an
        absent deny entry that is neither a known built-in nor an MCP tool of a
        server the child has, so it may be a name Claude does not know).
        Without the create's ``tools``, ``default_tools_not_offered`` names
        probed default tools the child does not have (576), other than the
        disallowed ones: the probed set is the default without a login, and
        account-level availability under the login can remove tools from it
        (seen: WebFetch). Empty when nothing is to report.
        """
        request = self.request
        chosen, denied = request.get('tools'), request.get('disallowed_tools') or []
        probed = self.default_tools if chosen is None else None
        if chosen is None and not denied and not probed:
            return {}
        present = set(offered) if isinstance(offered, list) else set()
        servers = {name.split('__')[1] for name in present if name.startswith('mcp__') and name.count('__') >= 2}
        servers.add(self.mcp_server)
        base = lambda name: name.split('(', 1)[0]

        def known(name: str) -> bool:
            if name.startswith('mcp__') and name.count('__') >= 2:
                return name.split('__')[1] in servers
            return name in KNOWN_BUILTIN_TOOLS

        check = {
            'tools_not_offered': [name for name in chosen or () if base(name) not in present],
            'disallowed_still_offered': [name for name in denied if base(name) in present],
            'disallowed_unconfirmed': [name for name in denied
                                       if base(name) not in present and not known(base(name))],
            'default_tools_not_offered': [name for name in probed or ()
                                          if name not in present and name not in map(base, denied)],
        }
        return {key: value for key, value in check.items() if value}

    def _prepare(self, address: str | None) -> tuple[list[str], dict]:
        """Use native restricted mode and mandatory sandboxing without bypass flags."""
        request = self.request
        home = Path(request['runtime_home']).resolve()
        settings, mcp = self.native_settings(address)
        if request.get('permission_mode') is not None:
            settings['permissions']['defaultMode'] = request['permission_mode']
        argv = [request['executable'], '--print', '--verbose', '--input-format', 'stream-json',
                '--output-format', 'stream-json', '--include-partial-messages',
                # Native echoes stay in the Trace. One observed run echoed mid-turn
                # input when it joined the running turn, before that turn's result.
                '--replay-user-messages',
                '--permission-prompt-tool', 'stdio',
                '--restricted', '--strict-mcp-config',
                # 613: a base_url child reads no host settings file that could add a login.
                *(GATEWAY_SETTING_SOURCES if request.get('base_url') else ()),
                # Restricted mode confines file tools to cwd; native --add-dir
                # admits the declared read-only directories, still Edit-denied.
                *[item for path in settings['permissions']['additionalDirectories'] for item in ('--add-dir', path)],
                '--mcp-config', json.dumps(mcp), '--settings', json.dumps(settings),
                '--model', request['model'],
                '--append-system-prompt', request['instructions'],
                '--resume' if self.expected else '--session-id', self.native_id]
        if request['reasoning_effort'] is not None:
            argv += ['--effort', request['reasoning_effort']]
        if request.get('permission_mode') is not None:
            argv += ['--permission-mode', request['permission_mode']]
        environment = child_environment(
            os.environ, api_key_env=request.get('api_key_env'),
            defaults=() if request.get('api_key_env') else login_variables(os.environ),
            declared=request.get('pass_env', ()), review_key=(request.get('review') or {}).get('api_key_env'))
        connections, prefixes = consumer_environment()
        environment = {key: value for key, value in environment.items()
                       if key not in connections and not key.startswith((*self.PARENT_MARKERS, *prefixes))}
        environment.update(CLAUDE_CODE_SDK_READS_SESSION_STATE='1',
                           CLAUDE_CODE_DISABLE_BACKGROUND_TASKS='1')
        scrub_key = 'CLAUDE_CODE_SUBPROCESS_ENV_SCRUB'
        scrub_source = 'environment' if scrub_key in environment else 'default'
        environment.setdefault(scrub_key, '0' if request.get('permission_mode') == 'auto' else '1')
        # Claude 2.1.299 Ne(value): trim/lowercase, then membership in these
        # four values. Other strings are false, not invalid configuration.
        scrub_enabled = environment[scrub_key].strip().lower() in {'1', 'true', 'yes', 'on'}
        self.diagnostics['subprocess_environment_scrub'] = {
            'source': scrub_source, 'requested_enabled': scrub_enabled,
        }
        if request.get('permission_mode') == 'auto' and scrub_enabled:
            self._save_diagnostics()
            raise RuntimeAdapterError('RUNTIME_REQUEST_FAILED',
                                      'Requested auto conflicts with explicit Claude subprocess scrub.')
        environment.pop(CONNECTION_ENV, None)
        environment[MEMBER_RUN_ENV] = self.member_marker
        if address:
            environment[CONNECTION_ENV if self.independent else self.connection_env] = address
        if request.get('explicit_runtime_home'):
            environment['CLAUDE_CONFIG_DIR'] = str(home)
        if request['reasoning_effort'] is not None:
            environment['CLAUDE_CODE_EFFORT_LEVEL'] = request['reasoning_effort']
        if request.get('base_url'):
            # 613: only the connection's key (below) authenticates there, on its route.
            for key in GATEWAY_EXCLUDED:
                environment.pop(key, None)
            environment['ANTHROPIC_BASE_URL'] = request['base_url']
        else:
            environment.pop('ANTHROPIC_BASE_URL', None)
        if request.get('api_key_env'):
            for key in ('ANTHROPIC_AUTH_TOKEN', 'CLAUDE_CODE_OAUTH_TOKEN'):
                environment.pop(key, None)
            environment['ANTHROPIC_API_KEY'] = credential_environment(request['api_key_env'])[request['api_key_env']]
        # A probe, if tool_arguments asks for one, runs the child's own Claude Code in its own
        # environment, without graftling's channel and member marker: it has no MCP and is no member tool.
        self.tool_probe = ({key: value for key, value in environment.items()
                            if key not in (MEMBER_RUN_ENV, CONNECTION_ENV, self.connection_env)},
                           self.directory.parent.parent)
        argv[argv.index('--model'):argv.index('--model')] = self.tool_arguments()
        # Persist only nonsecret settings and exact native launch inputs.
        write_yaml_durably(self.directory / 'claude-settings.yml', settings)
        return argv, environment

    def _read(self) -> None:
        """Retain native records unchanged, including unknown fields and failures."""
        assert self.proc is not None
        try:
            for line in self.proc.stdout:
                try:
                    event = json.loads(line)
                    if not isinstance(event, dict):
                        raise ValueError('object')
                except ValueError as error:
                    # Only the failure class is kept, never the native line.
                    self.events.put({'type': 'transport_error', 'exception': type(error).__name__})
                    return
                if event.get('type') == 'system' and event.get('subtype') == 'session_state_changed':
                    self.drained_native_state = event.get('state')
                if (event.get('type') == 'control_request'
                        and event.get('request', {}).get('callback_id') == 'graftling_start'):
                    self.prompt_received[event['request_id']] = (time.monotonic(), time.time())
                self.events.put(event)
                if event.get("type") in ("control_request", "control_cancel_request"):
                    self.controls.put(event)
            self.stdout_eof = True
        finally:
            self.events.put({'type': 'eof'})

    def _bind(self, event: dict) -> None:
        """Register only a real native startup identity before releasing its hook."""
        native = event.get('input', {})
        if (native.get('hook_event_name') != 'UserPromptSubmit'
                or native.get('session_id') != self.native_id):
            raise RuntimeAdapterError('RUNTIME_SESSION_NOT_RESUMABLE', 'Claude startup identity differs from requested Session.')
        if self.session is not None:
            return
        self.session = native['session_id']
        if native.get('transcript_path'):
            self.transcript = Path(native['transcript_path'])
            if self.collector is not None:
                # Measure the history now: once the hook is answered, Claude's
                # reply can reach the transcript before the queued bind runs. A
                # collector a consumer supplied need not offer this.
                measure = getattr(self.collector, 'history_size', None)
                size    = measure(self.transcript) if measure is not None else None
                self.collection.put(('bind', self.transcript, set(self.input_ids), size))
            # Keep the native file as the Trace reference, never a third
            # transport body. Nonempty older transport evidence stays untouched.
            self.trace.parent.mkdir(parents=True, exist_ok=True)
            if not self.trace.is_symlink() and (not self.trace.exists() or self.trace.stat().st_size == 0):
                self.trace.unlink(missing_ok=True)
                self.trace.symlink_to(self.transcript)
        write_yaml_durably(self.directory / 'session.yml', {
            'session': self.session, 'rollout_path': native.get('transcript_path'),
            'runtime_version': self.request['version'], 'source': native.get('source'),
            'configured_model': self.request['model'], 'configured_effort': self.request['reasoning_effort'],
            'native_init': getattr(self, 'native_init', None),
            'permissions': self.permission_evidence(),
        })
        assert self.proc is not None
        self.created(self.session, self.proc.pid)
        if self.stopping.is_set():
            raise RuntimeAdapterError('RUNTIME_EXECUTION_INTERRUPTED', 'Claude startup was interrupted.')
        self.started(self.session, self.proc.pid)

    def _control_event(self, event: dict) -> None:
        """Answer one native control request or cancellation."""
        if event.get('type') == 'control_request':
            request = event.get('request', {})
            if request.get('subtype') == 'mcp_message' and self.independent:
                self._sdk_message(event)
            elif (self.independent and request.get('subtype') == 'hook_callback'
                  and request.get('callback_id') == 'graftling_agents_display'):
                from .display import display_response

                self._reply(event['request_id'],
                            display_response(request['input'], self.displayed, self.mcp_server))
            elif request.get('subtype') == 'hook_callback' and request.get('callback_id') == 'graftling_start':
                began = time.monotonic()
                received, received_at = self.prompt_received.pop(event['request_id'])
                self._bind(request)
                self._reply(event['request_id'], {})
                self.task_released = True
                # These are host observations, not native message timestamps.
                # Keep the latest prompt's queue and handler costs separate.
                replied_at = time.time()
                # Claude abandons the prompt when this reply misses its limit,
                # measured in wall time. The monotonic clock pauses in host
                # sleep, so only wall time shows a reply delayed by sleep.
                if replied_at - received_at > PROMPT_HOOK_LIMIT_SECONDS:
                    self.dropped_prompt_seconds = replied_at - received_at
                with self.lock:
                    self.diagnostics['prompt_hook'] = {
                        'received_at': received_at, 'replied_at': replied_at,
                        'queue_seconds': began - received,
                        'handler_seconds': time.monotonic() - began,
                    }
                    self._save_diagnostics()
            elif request.get('subtype') == 'hook_callback' and request.get('callback_id') == 'graftling_collect_child':
                self._collect_child(request['input'])
                self._reply(event['request_id'], {})
            elif request.get('subtype') == 'hook_callback' and request.get('callback_id') == 'agents_review':
                self._review_hook(event)
            elif request.get('subtype') == 'can_use_tool' and request.get('tool_name') in self.exempt_tools:
                # The owner's declared tool: allowed at once, no parent request (551).
                self._reply(event['request_id'], {'behavior': 'allow', 'updatedInput': request.get('input')})
            elif request.get('subtype') == 'can_use_tool':
                if not self._reviewed_prompt(event):
                    self._permission(event)
            else:
                raise RuntimeAdapterError('RUNTIME_REQUEST_UNHANDLED', 'Unknown Claude control request.')
        else:
            self.prompt_received.pop(event.get('request_id'), None)
            with self.lock:
                self.reviewing.discard(event.get('request_id'))
                self.pending = {key: value for key, value in self.pending.items()
                                if value['request_id'] != event.get('request_id')}

    def _permission(self, event: dict) -> None:
        """Send the native request to the direct parent without deciding consent."""
        if self.session is None:
            raise RuntimeAdapterError('RUNTIME_REQUEST_UNHANDLED', 'Claude requested permission before binding.')
        token = uuid.uuid4().hex
        details = {'session': self.session, 'execution_id': self.execution_id,
                   'request_id': event['request_id'], 'request_token': token,
                   'method': 'claude/can_use_tool', 'params': event['request']}
        with self.lock:
            self.pending[token] = details
        self._notify(token, details, 'Claude requires a native permission reply:\n' + json.dumps(details))

    def _notify(self, token: str, details: dict, message: str) -> None:
        """Tell the direct parent of one pending request, off the protocol loop."""

        def notify() -> None:
            """Deliver without blocking the pipe that must still accept interruption.

            A parent whose turn just settled refuses input until its terminal
            record lets the next execution resume it, so ``not-delivered`` is
            retried while this request is still pending, as Codex and DSH do.
            The request stays pending and is never answered here.
            """
            while True:
                with self.lock:
                    if token not in self.pending or self.stopping.is_set():
                        return
                try:
                    # A Task-free owner retains the request with its own control
                    # record instead of a Runner parent notice.
                    receipt = (self.parent_notice(message, details) if self.parent_notice is not None
                               else self._parent_notice(message, details))
                except Exception as error:
                    self.events.put({'type': 'notification_error', 'exception': type(error).__name__,
                                     'delivery': None})
                    return
                if receipt is None or receipt.get('delivery') in {'received', 'no-direct-parent', 'retained'}:
                    return
                time.sleep(1)

        threading.Thread(target=notify, daemon=True).start()

    def _review_hook(self, event: dict) -> None:
        """Answer one PreToolUse callback, always, and off the protocol loop.

        Every path ends in an answer before the hook's timeout, an exception
        included, so nothing depends on what Claude does with a hook that errors
        or times out. Only an allowed or released call gets ``{}``. That reply
        states no permission decision, so Claude's own rules, mode and sandbox
        still apply.
        """
        identity = event['request_id']
        native = event['request'].get('input')
        native = native if isinstance(native, dict) else {}
        if native.get('tool_name') == self.agents_tool or native.get('tool_name') in self.exempt_tools:
            self._reply(identity, {})
            return
        with self.lock:
            self.reviewing.add(identity)

        def respond() -> None:
            """Keep a reviewer that takes minutes off the pipe reader."""
            try:
                answer = self._review(identity, native)
            except Exception as error:
                failed = review_failed(f'{type(error).__name__} in the review path')
                answer = review_refusal(failed['reason'])
                try:
                    self._hold_review(identity, native, failed)
                except Exception:
                    pass  # The refusal stands; the call does not run.
            with self.lock:
                if identity not in self.reviewing:
                    return  # Claude cancelled the callback and reads no answer.
                self.reviewing.discard(identity)
            try:
                self._reply(identity, answer)
            except RuntimeAdapterError:
                pass  # The pipe closed: the process and its tool call are gone.

        threading.Thread(target=respond, daemon=True).start()

    def _review(self, identity: str, native: dict) -> dict:
        """Return the hook answer for one tool call, holding a refused one for the parent.

        Recording comes first: an unrecorded decision is a failed review.
        """
        tool, tool_input, tool_use_id = native.get('tool_name'), native.get('tool_input'), native.get('tool_use_id')
        call = review_key(tool, tool_input)
        with self.lock:
            released = self.review_releases[call] > 0
            if released:
                self.review_releases[call] -= 1
            waiting = any(details['method'] == REVIEW_METHOD
                          and review_key(details['params']['tool'], details['params']['input']) == call
                          for details in self.pending.values())
        if released:
            self._record_review(tool, tool_use_id, {'decision': 'released',
                                                    'reason': 'The direct parent released this exact retry.'})
            with self.lock:
                self.review_allowed.append((tool_use_id, call))
            return {}
        if waiting:
            # One question per call: a child that retries early does not ask again.
            return review_refusal('An identical refused call already waits for your direct parent.')
        decision = self._ask_reviewer(tool, tool_input)
        if decision['decision'] == 'allow':
            self._record_review(tool, tool_use_id, decision)
            with self.lock:
                self.review_allowed.append((tool_use_id, call))
            return {}
        self._record_review(tool, tool_use_id, decision)
        self._hold_review(identity, native, decision)
        return review_refusal(decision['reason'])

    def _ask_reviewer(self, tool: object, tool_input: object) -> dict:
        """Return one strict decision document; anything else is a failed review."""
        from graftling.review import build_request, review_call

        try:
            request = build_request('claude', tool, tool_input, cwd=self.request['worktree_path'],
                                    instruction=self.prompt)
            return parse_decision(review_call(self.request['review'], request))
        except Exception as error:
            return review_failed(f'{type(error).__name__} while asking the reviewer')

    def _record_review(self, tool: object, request_id: str | None, decision: dict) -> None:
        """Keep the decision beside the Session, never the tool input."""
        from graftling.review import record_decision

        record_decision(self.directory, 'claude', tool, request_id, decision)

    def _hold_review(self, identity: str, native: dict, decision: dict) -> None:
        """Retain a refused call for the direct parent before the child learns of it.

        Holding first means the turn cannot end before the execution knows it
        must stay open. A stopping execution or a cancelled callback holds nothing.
        """
        token = uuid.uuid4().hex
        details = {'session': self.session, 'execution_id': self.execution_id,
                   'request_id': 'agents-review:' + uuid.uuid4().hex, 'request_token': token,
                   'method': REVIEW_METHOD,
                   'params': {'tool': native.get('tool_name'), 'input': native.get('tool_input'),
                              'decision': decision['decision'], 'reason': decision['reason']}}
        with self.lock:
            if self.stopping.is_set() or identity not in self.reviewing:
                return
            self.pending[token] = details
        self._notify(token, details, 'Claude review requires a parent reply:\n' + json.dumps(details))

    def _reviewed_prompt(self, event: dict) -> bool:
        """Answer Claude's prompt for a call already allowed; say whether it was answered.

        A prompt naming ``blocked_path`` or asking to leave the sandbox goes to
        the parent: the reviewer was not asked to widen a native limit. A prompt
        for a call never allowed goes there too.
        """
        request = event['request']
        tool_input, tool_use_id = request.get('input'), request.get('tool_use_id')
        call = review_key(request.get('tool_name'), tool_input)
        with self.lock:
            allowed = next((item for item in self.review_allowed if item[1] == call
                            and (tool_use_id is None or item[0] is None or item[0] == tool_use_id)), None)
            if allowed is None:
                return False
            self.review_allowed.remove(allowed)
        if request.get('blocked_path') or (isinstance(tool_input, dict) and tool_input.get('dangerouslyDisableSandbox')):
            return False
        self._reply(event['request_id'], {'behavior': 'allow', 'updatedInput': tool_input})
        return True

    def _answer_review(self, token: str, details: dict, response: dict) -> dict:
        """Apply the parent's one answer to a refused review (under the lock).

        ``accept`` grants one release of exactly that call, whose retry skips the
        reviewer but not Claude's own limits. The answer is input to the running
        turn; after the turn ended only an accepted one starts another turn. A
        failed send leaves the request pending.
        """
        if response not in ({'decision': 'accept'}, {'decision': 'decline'}):
            raise RuntimeAdapterError('invalid-input', 'Return an explicit accept or decline decision.')
        accepted = response['decision'] == 'accept'
        params = details['params']
        message = (f"Your direct parent answered the refused review of your {params['tool']} call "
                   f"({details['request_id']}): "
                   + ('you may retry exactly that call once, with identical input; a changed call is reviewed again.'
                      if accepted else 'do not retry that call; continue with other work or report it as blocked.'))
        if accepted or not self.turn_ended:
            self._prompt(message)
        if accepted:
            self.review_releases[review_key(params['tool'], params['input'])] += 1
        del self.pending[token]
        return {'request_id': details['request_id'], 'reply_status': 'submitted'}

    def run(self) -> dict:
        """Own startup, work and cleanup; publish completion only after process exit."""
        # The Trace entry links Claude's transcript (Windows: Developer Mode).
        require_symbolic_links('Claude Code')
        last = None
        result_error = None
        reader = None
        stderr_reader = None
        collecting = None
        failure = None
        with ExitStack() as resources:
            collector = self._collector(resources)
            self.collector = collector
            source_position = 0
            address = self.bind_connection(resources)
            stderr = resources.enter_context((self.directory / 'stderr.log').open('a', encoding='utf-8'))
            try:
                if collector is not None:
                    collecting = threading.Thread(target=self._collect, daemon=True)
                    collecting.start()
                argv, environment = self._prepare(address)
                if self.stopping.is_set():
                    raise RuntimeAdapterError('RUNTIME_EXECUTION_INTERRUPTED', 'Claude stopped before process creation.')
                self.diagnostics['launch'] = launch_projection(argv)
                self._save_diagnostics()
                self.descendants.prepare()
                # Named after the marker, so its tools are listed through the job on Windows (637).
                self.tree = resources.enter_context(OwnedTree(marker=self.member_marker))
                self.proc = self.tree.start(argv, cwd=self.request['worktree_path'], env=environment,
                                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                            text=True, encoding='utf-8', bufsize=1)
                self.diagnostics['popen_returned'] = True
                self._save_diagnostics()
                self.record_process(self.proc.pid)
                self.descendants.start(self.proc.pid)

                def drain_stderr() -> None:
                    """Keep native stderr host-owned and separate from conversation records."""
                    assert self.proc is not None
                    for line in self.proc.stderr:
                        stderr.write(line)
                        stderr.flush()
                        self._diagnostic_warning('stderr', line)
                    self.stderr_eof = True

                stderr_reader = threading.Thread(target=drain_stderr, daemon=True)
                stderr_reader.start()
                reader = threading.Thread(target=self._read, daemon=True)
                reader.start()
                initialization = self._control('initialize', **({'sdkMcpServers': [self.mcp_server]}
                                                                if self.independent else {}), hooks={
                    'UserPromptSubmit': [{'matcher': None, 'hookCallbackIds': ['graftling_start']}],
                    'SubagentStop': [{'matcher': None, 'hookCallbackIds': ['graftling_collect_child']}],
                    **({'PostToolUse': [{'matcher': self.agents_tool,
                                         'hookCallbackIds': ['graftling_agents_display']}]}
                       if self.independent else {}),
                    **({'PreToolUse': [{'matcher': None, 'hookCallbackIds': ['agents_review'],
                                        'timeout': review_hook_timeout(self.request['review'])}]}
                       if self.request.get('review') is not None else {}),
                })
                resource_update = None
                startup_deadline = time.monotonic() + 45
                stop_deadline = None
                last_echo = last_result = 0
                queued_turns = None
                model_reason = None
                answered: set[int] = set()
                while True:
                    if self.stopping.is_set() and stop_deadline is None:
                        stop_deadline = time.monotonic() + 5
                    if stop_deadline is not None and time.monotonic() >= stop_deadline:
                        break
                    if self.collection_failure is not None:
                        raise self.collection_failure
                    if self.session is None and time.monotonic() >= startup_deadline:
                        raise RuntimeAdapterError('RUNTIME_SESSION_MISSING', 'Claude did not attest startup within 45 seconds.')
                    # A later prompt waits on its UserPromptSubmit hook for
                    # only 30 s, while collection rewrites the durable archive
                    # for each streamed fragment ahead of it. Once bound, answer
                    # native requests first; ``events`` still archives them in
                    # native order and skips the answered ones.
                    while self.session is not None:
                        try:
                            control = self.controls.get_nowait()
                        except queue.Empty:
                            break
                        if id(control) in answered:
                            answered.remove(id(control))
                        else:
                            answered.add(id(control))
                            self._control_event(control)
                    try:
                        event = self.events.get(timeout=0.1)
                    except queue.Empty:
                        # A parent's answer can release a finished turn with no native event.
                        with self.lock:
                            if self.turn_ended and not self._review_held():
                                self.accepting = False
                                break
                        continue
                    source_position += 1
                    if event.get('type') != 'eof' and collector is not None:
                        self.collection.put(('event', event, source_position))
                    kind = event.get('type')
                    if kind == 'system' and event.get('subtype') not in ('init', 'session_state_changed'):
                        model_reason = native_model_reason(event) or model_reason
                    if kind in ('warning', 'error') or (
                            kind == 'system' and event.get('subtype') in ('warning', 'error')):
                        self._diagnostic_warning('native_event', event.get('message'))
                    if kind == 'control_response':
                        response = event.get('response', {})
                        if response.get('request_id') == initialization:
                            with self.lock:
                                self.diagnostics['initialize'] = native_projection(response.get('response') or {})
                                self.diagnostics['initialize']['control_status'] = (
                                    response['subtype'] if response.get('subtype') in ('success', 'error') else 'unknown')
                                self._save_diagnostics()
                            self._diagnostic_warning('initialize', response.get('error'))
                            if response.get('subtype') != 'success':
                                raise RuntimeAdapterError('RUNTIME_REQUEST_FAILED', 'Claude initialization failed.')
                            if response.get('response', {}).get('hooks_applied') is not True:
                                raise RuntimeAdapterError('RUNTIME_REQUEST_FAILED', 'Claude did not install the registration hook.')
                            with self.lock:
                                if not self.stopping.is_set():
                                    if self.resource_settings is None:
                                        self._prompt(self.prompt)
                                    else:
                                        resource_update = self._control('apply_flag_settings', settings=self.resource_settings)
                                        self.diagnostics['read_resources'] = {
                                            'requested_paths': self.resource_settings['permissions']['additionalDirectories'],
                                            'control_status': 'pending',
                                        }
                                        self._save_diagnostics()
                        elif resource_update is not None and response.get('request_id') == resource_update:
                            self.diagnostics['read_resources']['control_status'] = response.get('subtype', 'unknown')
                            self._save_diagnostics()
                            if response.get('subtype') != 'success':
                                raise RuntimeAdapterError('RUNTIME_REQUEST_FAILED', 'Claude refused exact resource settings.')
                            with self.lock:
                                if not self.stopping.is_set():
                                    self._prompt(self.prompt)
                    elif kind in ('control_request', 'control_cancel_request'):
                        if id(event) in answered:
                            answered.remove(id(event))
                        else:
                            answered.add(id(event))
                            self._control_event(event)
                    elif kind == 'system' and event.get('subtype') == 'init':
                        resolved = alias_resolution(self.request, event.get('model'))
                        if event.get('session_id') != self.native_id or (
                                event.get('model') != self.request['model'] and resolved is None):
                            raise RuntimeAdapterError('RUNTIME_REQUEST_FAILED', model_change_message(
                                'Claude selected a different Session or model', self.request['model'],
                                event.get('model'), model_reason))
                        if resolved is not None:
                            self.resolved_model = resolved
                            if self.model_report is not None:
                                self.model_report(resolved)
                        if self.independent and (not self.sdk_tools_listed
                                or self.agents_tool not in event.get('tools', [])):
                            raise RuntimeAdapterError('RUNTIME_REQUEST_FAILED',
                                                      'Claude did not register the bound agents SDK function.')
                        self.native_init = event
                        check = self.tool_check(event.get('tools'))
                        with self.lock:
                            self.diagnostics['system_init'] = native_projection(event)
                            self.diagnostics['system_init']['model'] = model_projection(event.get('model'))
                            if check:
                                self.diagnostics['tool_check'] = check
                            self._save_diagnostics()
                        if check and self.tool_report is not None:
                            self.tool_report(check)
                        if self.session is not None:
                            observed = yaml_document(self.directory / 'session.yml')
                            observed['native_init'] = event
                            observed['permissions'] = self.permission_evidence()
                            write_yaml_durably(self.directory / 'session.yml', observed)
                        evidence = self.permission_evidence()
                        if self.request.get('permission_mode') is not None and evidence['matches_request'] is not True:
                            if not evidence.get('narrower'):
                                # Wider, not comparable or unknown. The prompt already runs (sent at
                                # initialize, before this first init), so interrupt it now instead of
                                # letting the turn go on while the input closes (578).
                                with self.lock:
                                    try:
                                        self._control('interrupt')
                                    except RuntimeAdapterError:
                                        pass
                                raise RuntimeAdapterError('RUNTIME_REQUEST_FAILED',
                                                          'Claude did not confirm the requested permission mode.')
                            # Narrower: Claude only asks or refuses more; the run goes on, mismatch shown (578).
                            with self.lock:
                                warning = {'source': 'system_init', 'category': 'permission_mode_narrower'}
                                if warning not in self.diagnostics['warnings']:
                                    self.diagnostics['warnings'].append(warning)
                                self.diagnostics['permission_mode'] = evidence
                                self._save_diagnostics()
                            if self.permission_report is not None:
                                self.permission_report({'requested': evidence['requested'],
                                                        'observed': evidence['observed'], 'narrower': True})
                    elif kind == 'system' and event.get('subtype') == 'session_state_changed':
                        self.native_state = event.get('state')
                    elif kind == 'result':
                        self._diagnostic_warning('result', event.get('result'))
                        for native_error in (event.get('errors') or [])[:8]:
                            self._diagnostic_warning('result', native_error)
                        if event.get('session_id') != self.session:
                            raise RuntimeAdapterError('RUNTIME_SESSION_MISSING', 'Claude result has a different Session.')
                        self.results += 1
                        last_result = source_position
                        queued_turns = event.get('queued_turn_count')
                        last = event.get('result') or last
                        if event.get('is_error'):
                            result_error = redact(str(event.get('errors') or event.get('result') or event.get('subtype')))
                    elif kind == 'assistant' and event.get('parent_tool_use_id') is None:
                        model = event.get('message', {}).get('model')
                        if (model is not None and model != '<synthetic>' and not event.get('error')
                                and model != (self.resolved_model or self.request['model'])):
                            raise RuntimeAdapterError('RUNTIME_REQUEST_FAILED', model_change_message(
                                'Claude changed the configured model', self.request['model'], model, model_reason))
                        last = '\n'.join(block.get('text', '') for block in event.get('message', {}).get('content', [])
                                         if block.get('type') == 'text') or last
                    elif kind == 'user' and event.get('isReplay') is True:
                        # Native echo of sent input. In one observed run, input sent
                        # mid-turn was echoed when it joined that turn, before its result.
                        self.echoes += 1
                        last_echo = source_position
                    elif kind in {'transport_error', 'notification_error'}:
                        cause = ', '.join(f'{key}={event[key]}' for key in ('exception', 'delivery')
                                          if event.get(key) is not None)
                        raise RuntimeAdapterError('RUNTIME_TRANSPORT_FAILED',
                                                  f'Claude transport or permission delivery failed ({kind}'
                                                  + (f'; {cause}' if cause else '') + ').')
                    elif kind == 'eof':
                        if self.stopping.is_set():
                            break
                        if self.results < self.sent or not self.session:
                            raise RuntimeAdapterError('RUNTIME_TRANSPORT_FAILED', 'Claude exited before a native terminal result.')
                        break
                    with self.lock:
                        # Input joined to a running turn shares its single result.
                        # It is settled by its echo before that result with no
                        # queued turn reported, or by the transcript's record of
                        # its absorption once native idle. A missing count is
                        # not assumed.
                        settled = self.results >= self.sent or (
                            self.echoes >= self.sent and last_result > last_echo and queued_turns == 0) or (
                            self.native_state == 'idle'
                            and self.results + self._absorbed_inputs() >= self.sent)
                        # A refused review keeps the execution open for its parent's answer.
                        self.turn_ended = bool(self.results and settled and self.native_state == 'idle')
                        if self.turn_ended and not self._review_held():
                            self.accepting = False
                            break
                if result_error and not self.stopping.is_set():
                    raise RuntimeAdapterError('RUNTIME_PROVIDER_FAILED', result_error)
            except BaseException as error:
                failure = error
            finally:
                with self.lock:
                    self.accepting = False
                # One last sample while the Runtime may still live, then stop sampling.
                descendants = self.descendants.finish()
                try:
                    self._close()
                except RuntimeAdapterError as error:
                    # A failure already in hand stays the reason the parent reads;
                    # terminal_confirmed still reports this unconfirmed stop below.
                    failure = failure or error
                process_group_closed = self.terminal_confirmed
                # Tool commands run in their own sessions, so the group above
                # misses ones started with setsid or `(nohup ... &)`; stop the
                # recorded descendants still alive (same uid and start time),
                # their descendants, and those left with this execution's
                # marker, and report them.
                escaped = (redact(stop_tool_processes(descendants, self.member_marker, {self.proc.pid},
                                                      error=self.descendants.error))
                           if self.proc is not None and self.proc.poll() is not None else None)
                if reader is not None:
                    reader.join(timeout=5)
                if stderr_reader is not None:
                    stderr_reader.join(timeout=5)
                pipes_drained = all(thread is None or not thread.is_alive()
                                    for thread in (reader, stderr_reader))
                if self.proc is not None and pipes_drained:
                    for stream in (self.proc.stdout, self.proc.stderr):
                        if stream is not None:
                            stream.close()
                if self.proc is not None:
                    # Keep the owner's separate observations: the native idle
                    # event may arrive while _close drains after the loop ends.
                    termination = {
                        'session': self.session, 'execution_id': self.execution_id,
                        'runtime_pid': self.proc.pid, 'worker_pid': os.getpid(),
                        'process_group_closed': process_group_closed,
                        'runtime_exit_code': self.proc.poll(),
                        'stdout_eof': self.stdout_eof, 'stderr_eof': self.stderr_eof,
                        'pipes_closed': pipes_drained and self.proc.stdout.closed and self.proc.stderr.closed,
                        'native_idle': self.drained_native_state == 'idle',
                        'escaped_processes': escaped,
                    }
                    write_yaml_durably(self.directory / f'claude-termination-{self.execution_id}.yml', termination)
                    self.diagnostics['termination'] = termination
                # A runtime killed after its stop window never reports idle. Its
                # exit, closed group and drained pipes confirm termination; idle
                # is still required while the runtime could continue.
                unsettled = self.task_released and self.native_state != 'idle'
                exited = (process_group_closed and self.proc is not None
                          and self.proc.poll() is not None)
                if unsettled and exited and pipes_drained and failure is None and not self.stopping.is_set():
                    failure = RuntimeAdapterError('RUNTIME_TRANSPORT_FAILED',
                                                  'Claude exited before native settlement.')
                if not pipes_drained or unsettled and not exited:
                    self.terminal_confirmed = False
                    failure = RuntimeAdapterError(
                        'RUNTIME_SHUTDOWN_FAILED',
                        'Claude native settlement or pipe closure is unconfirmed.'
                        + (f' Original failure: {failure}' if failure is not None else ''),
                        terminal_confirmed=False,
                    )
                if self.proc is not None:
                    self.record_process(self.proc.pid, {'terminal_confirmed': self.terminal_confirmed,
                                                          'runtime_exit_code': self.proc.poll()})
                # Physical stopping is independent of the retained archive.
                # Keep the Worker occupied until collection finishes, so no
                # resume or replacement can overlap its remaining writes.
                self.diagnostics['collection'] = 'pending'
                self._save_diagnostics()
                self.termination_checked.set()
                if collecting is not None:
                    # Records already handed over are archived before closing.
                    self.collection.put(None)
                    archive_wait = time.monotonic()
                    collecting.join()
                    self.diagnostics['collection_join_seconds'] = time.monotonic() - archive_wait
                    if self.collection_failure is not None and failure is None:
                        failure = RuntimeAdapterError('RUNTIME_ARCHIVE_FAILED', str(self.collection_failure))
                try:
                    if collector is not None and pipes_drained:
                        while not self.events.empty():
                            event = self.events.get_nowait()
                            source_position += 1
                            if event.get('type') != 'eof':
                                collector.accept(event, source_position, defer=not self.events.empty())
                        collector.close()
                    elif collector is not None:
                        collector.flush()
                except Exception as error:
                    # The diagnostics record this; a failure already in hand stays the reason.
                    self.collection_failure = self.collection_failure or error
                    failure = failure or RuntimeAdapterError('RUNTIME_ARCHIVE_FAILED', str(error))
                self.diagnostics['collection'] = 'failed' if self.collection_failure is not None else 'complete'
                self._save_diagnostics()
                if (failure is None and self.dropped_prompt_seconds is not None
                        and not self.stopping.is_set()):
                    failure = RuntimeAdapterError(
                        'RUNTIME_PROVIDER_FAILED',
                        'Claude did not receive the instruction: its UserPromptSubmit hook reply '
                        f'came {self.dropped_prompt_seconds:.0f} s after the request (host wall '
                        f'clock), past Claude\'s {PROMPT_HOOK_LIMIT_SECONDS} s limit; host sleep '
                        'or suspension causes this. The Session is unchanged; resume it to send '
                        'the instruction again.')
                if failure is None and self.session is not None:
                    self.outcome = {'outcome': 'interrupted' if self.stopping.is_set() else 'completed',
                                    'terminal_confirmed': self.terminal_confirmed,
                                    'session_id': self.session, 'execution_id': self.execution_id,
                                    'permissions': self.permission_evidence(),
                                    'last_agent_message': last}
                    if escaped and escaped['found']:
                        self.outcome['escaped_processes'] = escaped
                self.done.set()
        if failure is not None:
            if isinstance(failure, RuntimeAdapterError):
                failure.terminal_confirmed = self.terminal_confirmed or self.proc is None
            raise failure
        if self.outcome is None:
            raise RuntimeAdapterError('RUNTIME_SESSION_MISSING', 'Claude ended without a registered Session.')
        return self.outcome

    def _review_held(self) -> bool:
        """Whether a refused review still waits for the parent's answer."""
        return any(details['method'] == REVIEW_METHOD for details in self.pending.values())

    def permission_evidence(self) -> dict:
        """Distinguish retained selection from the mode actually reported by Claude."""
        observed = getattr(self, 'native_init', {}).get('permissionMode')
        if observed not in ('default', 'manual', 'auto', 'acceptEdits', 'plan', 'dontAsk', 'bypassPermissions'):
            observed = 'unknown'
        requested = self.request.get('permission_mode')
        evidence = {
            'requested': requested,
            'source': self.request.get('permission_mode_source', 'unknown'),
            'observed': observed,
            'observed_source': 'system/init' if observed != 'unknown' else 'unknown',
            'matches_request': (None if requested is None or observed == 'unknown' else
                                requested == ('default' if observed == 'manual' else observed)),
        }
        if evidence['matches_request'] is False:
            # Whether Claude only asks or refuses more than requested (578): plan and dontAsk
            # under either request, default (manual) under auto. Everything else is wider or
            # not comparable (acceptEdits against auto).
            evidence['narrower'] = observed in NARROWER_MODES.get(requested, ())
        return evidence

    def _close(self) -> None:
        """Reap the owned process group, including tools; never equate ACK with exit."""
        if self.proc is None:
            self.terminal_confirmed = True
            return
        try:
            if self.proc.stdin and not self.proc.stdin.closed:
                self.proc.stdin.close()
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                pass
            # A normal CLI exit may leave a background Bash child. The entire
            # owned tree must disappear before Runner may release the Worker.
            for step in (TERMINATE, KILL):
                try:
                    self.tree.signal(step)
                except ProcessLookupError:
                    break
                try:
                    self.proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    continue
                deadline = time.monotonic() + 2
                while time.monotonic() < deadline:
                    if self.tree.gone():
                        self.terminal_confirmed = True
                        return
                    time.sleep(0.02)
            self.proc.wait(timeout=5)
            if self.tree.gone():
                self.terminal_confirmed = True
            if not self.terminal_confirmed:
                raise OSError('owned process group remains')
        except (OSError, subprocess.TimeoutExpired) as error:
            raise RuntimeAdapterError('RUNTIME_SHUTDOWN_FAILED', 'Claude termination is unconfirmed.',
                                      terminal_confirmed=False) from error

    def terminate(self) -> bool:
        """Retain cancellation immediately; run() alone establishes termination."""
        with self.lock:
            self.stopping.set()
            self.accepting = False
            if self.proc is None or self.proc.poll() is not None:
                return False
            try:
                for details in list(self.pending.values()):
                    # A held review has no native request left to answer.
                    if details['method'] != REVIEW_METHOD:
                        self._reply(details['request_id'], {'behavior': 'deny', 'message': 'Execution interrupted.', 'interrupt': True})
                self.pending.clear()
                self.review_releases.clear()
                self._control('interrupt')
            except RuntimeAdapterError:
                return False
            return True

    def operate(self, request: dict) -> dict:
        """Apply controls only to the bound native Session and invocation."""
        with self.lock:
            if (request.get('session'), request.get('execution_id')) != (self.session, self.execution_id):
                raise RuntimeAdapterError('operation-failed', 'Claude execution is not owned.')
            operation = request.get('operation')
            if operation == 'status':
                if self.termination_checked.is_set() and not self.done.is_set():
                    return {'activity': 'running', 'waiting_for': 'archive',
                            'native_terminal_confirmed': self.terminal_confirmed}
                return ({'activity': 'idle', 'last_outcome': self.outcome['outcome']} if self.outcome else
                        {'activity': 'running', **({'waiting_for': 'runtime-request'} if self.pending else {})})
            if operation == 'requests':
                return {'requests': list(self.pending.values()) if not self.done.is_set() else []}
            if (operation == 'send' and not self.accepting
                    and not self.stopping.is_set() and self.session is not None):
                raise RuntimeAdapterError('runtime-input-closed', 'Claude finished accepting input for this execution.',
                                          finishing=self.turn_ended and not self.pending)
            if self.done.is_set():
                raise RuntimeAdapterError('operation-failed', 'Claude execution has ended.')
            if operation == 'reply':
                details = self.pending.get(request.get('request_token'))
                response = request.get('response')
                if details is not None and details['method'] == REVIEW_METHOD:
                    return self._answer_review(request['request_token'], details, response)
                if details is None:
                    raise RuntimeAdapterError('invalid-input', 'No pending Claude request has this request_token.')
                if (not isinstance(response, dict)
                        or response.get('behavior') not in {'allow', 'deny'}
                        or set(response) - {'behavior', 'updatedInput', 'message', 'interrupt'}
                        or ('updatedInput' in response and not isinstance(response['updatedInput'], dict))
                        or ('message' in response and not isinstance(response['message'], str))
                        or ('interrupt' in response and not isinstance(response['interrupt'], bool))):
                    raise RuntimeAdapterError(
                        'invalid-input',
                        f"A {details['method']} request takes the response "
                        '{"behavior": "allow"} or {"behavior": "deny"}, optionally with updatedInput (object), '
                        'message (string) or interrupt (boolean). It is still pending; reply again in this form.')
                response = dict(response)
                if response['behavior'] == 'allow':
                    response.setdefault('updatedInput', details['params']['input'])
                else:
                    response.setdefault('message', 'Permission denied by parent.')
                self._reply(details['request_id'], response)
                del self.pending[request['request_token']]
                return {'request_id': details['request_id'], 'reply_status': 'submitted'}
            if operation == 'send':
                if not self.accepting or self.stopping.is_set() or self.session is None:
                    raise RuntimeAdapterError('operation-failed', 'Claude is not accepting input.')
                self._prompt(request['instruction'])
                return {}
            if operation != 'interrupt':
                raise RuntimeAdapterError('invalid-input', 'Unknown Claude operation.')
        self.terminate()
        if not self.termination_checked.wait(timeout=30) or not self.terminal_confirmed:
            raise RuntimeAdapterError('operation-failed', 'Claude interruption is not yet confirmed.', terminal_confirmed=False)
        return {}


def review_key(tool: object, tool_input: object) -> tuple[str, str]:
    """Identify one exact tool call: its name and canonical JSON input, as a digest."""
    text = json.dumps(tool_input, sort_keys=True, ensure_ascii=False, separators=(',', ':'))
    return str(tool), hashlib.sha256(text.encode()).hexdigest()


def review_refusal(reason: str) -> dict:
    """Refuse the call through Claude's own PreToolUse decision."""
    return {'hookSpecificOutput': {
        'hookEventName': 'PreToolUse', 'permissionDecision': 'deny',
        'permissionDecisionReason': (f'{reason} Your direct parent has been asked; '
                                     'do not retry this call until you are told you may.'),
    }}


def review_hook_timeout(reviewer: dict) -> int:
    """Outlast the bounded reviewer, so that Claude never gives up on the hook first."""
    return max(REVIEW_HOOK_MIN_SECONDS, int(reviewer.get('timeout_seconds', 0)) + REVIEW_HOOK_MARGIN_SECONDS)


def native_model_reason(event: dict) -> str | None:
    """Return the explanation a native system event gives, such as a model fallback."""
    facts = ', '.join(f'{key}={event[key]}' for key in
                      ('trigger', 'apiRefusalCategory', 'originalModel', 'fallbackModel')
                      if event.get(key) is not None)
    text = ' '.join(event['content'].split())[:400] if isinstance(event.get('content'), str) else ''
    if not (text or facts):
        return None
    return redact(f"{event.get('subtype')}: {text}" + (f' ({facts})' if facts else ''))


def alias_resolution(request: dict, observed: object) -> str | None:
    """Return ``observed`` when it is the full id the native catalog resolves the requested alias to (574).

    Only a create whose model was a catalog alias carries ``expected_model``
    (Claude's ``resolvedModel``, e.g. ``haiku`` -> ``claude-haiku-5-5``), and
    only that id is accepted in its place. Anything else is a model change and
    fails the child.
    """
    expected = request.get('expected_model')
    return observed if expected and observed == expected and observed != request['model'] else None


def model_change_message(summary: str, requested: object, observed: object, reason: str | None) -> str:
    """State both models and the Runtime's reason so a stopped child is diagnosable."""
    return (f'{summary}: requested model {requested}, observed model {observed}; Runtime reason: '
            + (reason or 'not provided in the native stream') + '.')


def yaml_document(path: Path) -> dict:
    """Read this owner's retained native identity document."""
    import yaml

    return yaml.safe_load(path.read_text(encoding='utf-8'))
