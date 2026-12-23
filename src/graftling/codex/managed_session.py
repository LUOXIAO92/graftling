"""Connect the background Runner owner to the production native Session Adapter."""

from __future__ import annotations

import asyncio
import contextvars
import copy
import os
import json
import re
import sys
import threading
import uuid
from concurrent.futures import CancelledError
from contextlib import ExitStack
from dataclasses import replace
from pathlib import Path
from typing import Callable, Mapping, Sequence

import yaml

from graftling.approval import review_failed
from graftling.review import build_request, record_decision, review_call
from graftling.links import require_symbolic_links
from graftling.runtime import RuntimeAdapterError
from .app_server import CodexAppServer, CodexExecution, CodexServerRequest
from graftling.child_env import child_environment, consumer_environment, is_credential_name
from graftling.connection import CONNECTION_ENV
from graftling.durable import replace_durably
from graftling.extra_tools import ExtraTool, descriptor_environment, extra_tool_table
from graftling.member_processes import MEMBER_RUN_ENV, new_marker
from graftling.tool_descendants import DescendantSampler, stop_tool_processes
from .context import exclude_credentials, native_key_names, restore_codex_context, recovery_environment


def model_change_message(summary: str, requested: object, observed: object, reason: str | None) -> str:
    """State both models and the Runtime's reason so a stopped child is diagnosable (369)."""
    return (f'{summary}: requested model {requested}, observed model {observed}; Runtime reason: '
            + (reason or 'not provided in the native stream') + '.')


async def in_thread(function: Callable, *args: object) -> object:
    """Run a blocking call on a new thread and return its result to the awaiting loop.

    Use this instead of ``asyncio.to_thread`` on the Codex owner's loop (473).
    The owner runs on a non-daemon thread that can outlive the owning
    process's main thread. Once that main thread has ended,
    ``threading._shutdown`` sets ``concurrent.futures``' global shutdown flag
    before it joins the non-daemon threads, so every executor, including
    ``asyncio.to_thread``, refuses work ("cannot schedule new futures after
    interpreter shutdown"). New threads still start then, and the interpreter
    joins them too. Like ``asyncio.to_thread``, the call keeps the caller's
    context variables, and its exception is raised to the awaiting caller.
    """
    loop    = asyncio.get_running_loop()
    result  = loop.create_future()
    context = contextvars.copy_context()

    def settle(value: object, error: BaseException | None) -> None:
        """Hand the outcome to an awaiting caller that has not given up."""
        if result.cancelled():
            return
        if error is not None:
            result.set_exception(error)
        else:
            result.set_result(value)

    def call() -> None:
        """Run the call and report its outcome on the loop's own thread."""
        try:
            outcome = (context.run(function, *args), None)
        except BaseException as error:
            outcome = (None, error)
        try:
            loop.call_soon_threadsafe(settle, *outcome)
        except RuntimeError:
            # The loop has closed: its caller has stopped waiting for the result.
            pass

    threading.Thread(target=call, name=f'codex-owner-{getattr(function, "__name__", "call")}',
                     daemon=False).start()
    return await result


# Auto-review outcomes Codex reports only as notifications (Codex 0.164
# app-server: item/autoApprovalReview/completed, GuardianApprovalReviewStatus).
REVIEW_COMPLETED = 'item/autoApprovalReview/completed'
RELAYED_REVIEWS = {'denied', 'timedOut', 'aborted'}
# The name Codex's model sees the tool under: mcp__<this>__subagents.
MCP_SERVER = 'graftling'


def _channels_withheld() -> dict[str, None]:
    """Remove every owner channel, graftling's and an installed consumer's, from a child."""
    return {name: None for name in (CONNECTION_ENV, *consumer_environment()[0])}


def _accepted(request: CodexServerRequest) -> dict | None:
    """Return the native answer accepting exactly this request, if Codex offers one."""
    if request.method == 'mcpServer/elicitation/request':
        # The exact native tool call, without persistent server trust.
        return {'action': 'accept'}
    if request.method == 'item/permissions/requestApproval':
        # The exact requested profile; omitted scope is Codex's default, the turn.
        permissions = request.params.get('permissions')
        return {'permissions': permissions} if permissions else None
    if request.method in {'item/commandExecution/requestApproval', 'item/fileChange/requestApproval'}:
        available = request.params.get('availableDecisions')
        return {'decision': 'accept'} if available is None or 'accept' in available else None
    return None


def _snake(value: object) -> object:
    """Rename camelCase mapping keys to snake_case, recursively."""
    if isinstance(value, dict):
        return {re.sub(r'(?<!^)(?=[A-Z])', '_', key).lower(): _snake(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_snake(item) for item in value]
    return value


def _assessment_event(params: dict) -> dict:
    """Serialize a review notification as Codex's native assessment event.

    ponytail: the app-server publishes only the camelCase notification while
    ``thread/approveGuardianDeniedAction`` takes the core GuardianAssessmentEvent.
    The snake_case names follow the 0.164 binary's field strings; a real host
    has not yet accepted this shape, and a refusal reaches the parent's reply.
    """
    review = params['review']
    return {
        'id': params['reviewId'], 'target_item_id': params.get('targetItemId'),
        'turn_id': params['turnId'], 'started_at_ms': params.get('startedAtMs'),
        'completed_at_ms': params.get('completedAtMs'), 'status': 'denied',
        'risk_level': review.get('riskLevel'), 'user_authorization': review.get('userAuthorization'),
        'rationale': review.get('rationale'), 'decision_source': params.get('decisionSource'),
        'action': _snake(params.get('action')),
    }


class CodexManagedExecution:
    """Hold a connection until its execution and final Trace drain finish."""

    # A child Agent's environment follows the child rule; a host the user started
    # directly (CodexHost) keeps the user's own environment and tool shell.
    user_environment = False
    # The MCP server name of the owner entry; a consumer serving its own entry may keep its own.
    mcp_server = MCP_SERVER

    def __init__(
        self,
        request: dict,
        prompt: str,
        session_directory: Path,
        session_started: Callable[[str, int], None],
        context_evidence: dict,
        trace_file: Path,
        expected_session: str | None = None,
        session_created: Callable[[str, int], None] | None = None,
        *,
        connection: dict[str, str] | None = None,
        agent_call: Callable | None = None,
        archive: object | None = None,
        extra_fields: dict | None = None,
        review: Mapping | None = None,
        extra_tools: Sequence[ExtraTool] | None = None,
    ) -> None:
        """Capture immutable task configuration for one Worker execution.

        ``archive`` is the bound :class:`SessionArchive`, or ``None`` to archive
        nothing; ``extra_fields`` goes to the header of a Session first archived here.
        ``review`` is the reviewer judging this execution's native approvals, or
        ``None`` to keep Codex's own. ``extra_tools`` are the host's own tools
        served beside ``subagents`` on the child's channel (:mod:`graftling.extra_tools`).
        """
        self.context = restore_codex_context(request, context_evidence)
        self.connection_environment = recovery_environment(connection or {})
        request = self.context.launch_document()['adapter_request']
        request['session_parameters'].pop('dynamicTools', None)
        self.context = restore_codex_context(request, context_evidence)
        self.approval_items: dict[str, dict] = {}
        self.command = (request['arguments'][0], 'app-server', '--listen', 'stdio://')
        if request['session_parameters']['config'].get('features', {}).get('network_proxy'):
            # The owning service must enable the proxy before creating or
            # resuming the thread that selects its scoped socket permissions.
            self.command += ('-c', 'features.network_proxy=true')
        self.prompt = prompt
        self.directory = session_directory
        self.trace_file = trace_file
        # A child's tool shells run in their own sessions and outlive a killed
        # service (462). Its owned service and tools carry this execution's own
        # marker, never the parent's (450), and the service's descendants are
        # recorded while it lives (459). A user-started host keeps its own
        # environment and tools.
        self.member_marker = None if self.user_environment else new_marker()
        self.tool_descendants = (None if self.member_marker is None else
                                 session_directory / f'tool-descendants-{uuid.uuid4().hex}.json')
        # Windows: the service's job, held open for the reclaim (_hold_job).
        self._job = None
        self.descendants = (None if self.tool_descendants is None
                            else DescendantSampler(self.tool_descendants, self.member_marker))
        self.escaped_processes: dict | None = None
        self.started = session_started
        self.created = session_created
        self.agent_call = agent_call
        self.extra_tools = extra_tool_table(extra_tools)
        self.archive = archive
        self.extra_fields = extra_fields
        self.review = review
        self.parent_notice: Callable[[str, dict], dict] | None = None
        self.expected_session = expected_session
        self.termination_requested = False
        self.execution: CodexExecution | None = None
        self.native_session: str | None = None
        self.loop: asyncio.AbstractEventLoop | None = None
        self.adapter: CodexAppServer | None = None
        self.result: asyncio.Task | None = None
        self.startup: asyncio.Task | None = None
        self.operations: set[asyncio.Task] = set()
        self.outcome: dict | None = None
        self.requests: dict[str, tuple[CodexServerRequest, asyncio.Future[dict]]] = {}
        self.recovery_requests: dict[str, tuple[dict, asyncio.Future[dict]]] = {}
        # Auto-review outcomes relayed to the direct parent, and the answers
        # that still need a native turn after the reviewed turn has ended.
        self.relays: dict[str, tuple[CodexServerRequest, asyncio.Future[dict]]] = {}
        self.followups: list[str] = []
        self.relay_notices: set[asyncio.Task] = set()

    @property
    def session(self) -> str | None:
        """Expose the native Session through the shared RuntimeTurn interface."""
        return self.native_session

    @property
    def execution_id(self) -> str | None:
        """Expose native execution identity without leaking the Codex handle."""
        return self.execution.turn_id if self.execution is not None else None

    def host_overrides(self) -> dict[str, str | None]:
        """Return a user-started host's environment: the user's own, as before 433."""
        review_key = (self.review or {}).get('api_key_env')
        withheld = {review_key: None} if review_key and review_key not in self.connection_environment else {}
        return {**self.context.runtime_environment(), **self.connection_environment,
                **_channels_withheld(), **withheld}

    def child_overrides(self, request: Mapping, config: Mapping) -> dict[str, str | None]:
        """Return the service environment as overrides of this host's; ``None`` removes a name.

        The connection's values are applied after the rule, so a connection that names
        the reviewer's key keeps it and one with an endpoint still clears the default key.
        """
        connection = {**self.context.runtime_environment(), **self.connection_environment}
        named = connection.keys() - {'CODEX_HOME', 'OPENAI_BASE_URL'}
        kept = child_environment(
            os.environ, defaults=() if named else native_key_names(connection.get('CODEX_HOME'), config),
            declared=request.get('pass_env', ()), review_key=(self.review or {}).get('api_key_env'))
        return {**{name: None for name in os.environ if name not in kept}, **kept, **connection,
                **_channels_withheld()}

    def declared_context(self, request: Mapping, environment: Mapping[str, str | None]) -> object:
        """Return the context the native Session starts from, with declared credentials added.

        The exclude globs cannot spare one name, so a declared credential-class name
        reaches the tool shell through ``set``. Its value goes only into this transient
        copy, sent to Codex once: ``self.context``, which the rest of the owner reads, and
        anything written from it never hold a value.
        """
        values = {name: environment[name] for name in request.get('pass_env', ())
                  if is_credential_name(name) and environment.get(name) is not None}
        if not values:
            return self.context
        transient = copy.deepcopy(dict(request))
        policy = transient['session_parameters']['config'].setdefault('shell_environment_policy', {})
        policy['set'] = {**policy.get('set', {}), **values}
        return restore_codex_context(transient, self.context.evidence_document())

    def run(self) -> dict:
        """Run native control on one loop while the Worker accepts local calls."""
        # The Trace entry links Codex's rollout (Windows: Developer Mode).
        require_symbolic_links('Codex')
        return asyncio.run(self._run())

    async def _run(self) -> dict:
        """Retain identity from the Session handle and outcomes from native turns."""
        self.loop = asyncio.get_running_loop()
        connections = ExitStack()
        request = self.context.launch_document()['adapter_request']
        cwd = Path(request['worktree_path'])
        config = request['session_parameters']['config']
        address, connection_env, entry = self.bind_connection(connections, request, cwd)
        if address is not None:
            profile = config['permissions'][config['default_permissions']]
            profile['filesystem'][address] = 'write'
            shell = config.setdefault('shell_environment_policy', {}).setdefault('set', {})
            shell[connection_env] = address
            shell['GRAFTLING_NATIVE_RUNTIME'] = 'codex'
            # A Task host serves agents and tasks itself; an independent one serves
            # agents and the owner's extra tools, which graftling.mcp lists from its env.
            config.setdefault('mcp_servers', {})[self.mcp_server] = {
                'command': sys.executable, 'args': ['-m', entry], 'cwd': str(cwd),
                'env': {connection_env: address, 'GRAFTLING_NATIVE_RUNTIME': 'codex',
                        **(descriptor_environment(self.extra_tools) if entry == 'graftling.mcp' else {})},
                # The owner's declared tools run without an approval ask, as its
                # authorization stays the owner's (551; Codex per-tool approval_mode).
                **({'tools': {name: {'approval_mode': 'approve'} for name in self.extra_tools}}
                   if entry == 'graftling.mcp' and self.extra_tools else {}),
            }
            self.context = restore_codex_context(request, self.context.evidence_document())
        if self.user_environment:
            environment = self.host_overrides()
        else:
            environment = self.child_overrides(request, config)
            exclude_credentials(config, environment.get('CODEX_HOME'))
        if self.descendants is not None:
            environment[MEMBER_RUN_ENV] = self.member_marker
            config.setdefault('shell_environment_policy', {}).setdefault('set', {})[MEMBER_RUN_ENV] = \
                self.member_marker
            self.descendants.prepare()
        self.context = restore_codex_context(request, self.context.evidence_document())
        session_context = self.declared_context(request, environment)
        adapter = CodexAppServer(cwd=Path(self.context.session_document()['adapter_request']['cwd']),
                                 command=self.command, request_timeout=5,
                                 environment=environment,
                                 on_request=self._request, request_handler_timeout=None,
                                 experimental_api=True)
        self.adapter = adapter
        observer = None
        phase = 'initialize'
        try:
            async with adapter:
                if self.descendants is not None and adapter._process is not None:
                    # Only an owned service (never a proxy or an existing WebSocket).
                    self.descendants.start(adapter._process.pid)
                    self._hold_job()
                phase = 'thread/resume' if self.expected_session else 'thread/start'
                observer = asyncio.create_task(self._observe())
                if self.termination_requested:
                    raise RuntimeAdapterError(
                        'RUNTIME_EXECUTION_INTERRUPTED', 'Stopped before native Session creation.',
                    )
                # Resume itself can append settings. Capture the owned source
                # boundary before that operation, not after its response.
                resume_source = None
                retained = self.directory / 'session.yml'
                if self.expected_session and retained.is_file():
                    previous = yaml.safe_load(retained.read_text(encoding='utf-8'))
                    if previous.get('session') == self.expected_session and previous.get('rollout_path'):
                        path = Path(previous['rollout_path'])
                        try:
                            resume_source = (path, path.stat().st_size)
                        except FileNotFoundError:
                            pass
                self.startup = asyncio.create_task(
                    adapter.resume_session(session_context, self.expected_session)
                    if self.expected_session
                    else adapter.create_session(
                        session_context,
                        thread_source=None if self.user_environment else 'subAgent',
                    )
                )
                try:
                    session = await self.startup
                except asyncio.CancelledError:
                    if not self.termination_requested:
                        raise
                    raise RuntimeAdapterError(
                        'RUNTIME_EXECUTION_INTERRUPTED', 'Stopped during native Session creation.',
                        terminal_confirmed=False,
                    ) from None
                finally:
                    self.startup = None
                self.native_session = session.thread_id
                permissions = self.permission_evidence(session.configuration)
                self._write_session({
                    'session': session.thread_id,
                    'rollout_path': str(session.rollout_path) if session.rollout_path else None,
                    'permissions': permissions,
                })
                if self.created is not None:
                    self.created(session.thread_id, adapter.service_pid)
                if permissions['matches_request'] is False:
                    raise RuntimeAdapterError('RUNTIME_REQUEST_FAILED',
                                              'Codex did not confirm the requested approvals reviewer.')
                if self.review is not None and permissions['approval_policy'] == 'never':
                    # A setting outside what agents supplied, such as the native home's.
                    raise RuntimeAdapterError('RUNTIME_REQUEST_FAILED', "Codex runs this Session with approval_policy "
                                                                        "'never', so the review plugin would never run.")
                requested = request['session_parameters'].get('model')
                observed = session.configuration.get('model', requested)
                if requested is not None and observed != requested:
                    raise RuntimeAdapterError('RUNTIME_REQUEST_FAILED', model_change_message(
                        f'Codex {phase} selected a different model', requested, observed, None))
                archive = self.session_archive(session)
                if archive is not None and resume_source is not None:
                    if session.rollout_path == resume_source[0]:
                        archive.activation = resume_source[1]
                adapter.retain_native_trace(session, self.trace_file, archive=archive)
                if self.termination_requested:
                    raise RuntimeAdapterError(
                        "RUNTIME_EXECUTION_INTERRUPTED", "Stopped before native execution started.",
                        terminal_confirmed=True,
                    )
                self.execution = await adapter.start_execution(session, self.prompt)
                if self.termination_requested:
                    self.terminate()
                self.result = asyncio.create_task(adapter.wait(self.execution))
                self.started(session.thread_id, adapter.service_pid)
                try:
                    result = await self.result
                    result = await self._settle_relays(session, result)
                    self.outcome = result
                except RuntimeAdapterError as error:
                    with (self.directory / 'stderr.log').open('a', encoding='utf-8') as stream:
                        stream.write(error.code + ': ' + error.message + '\n')
                    result = {
                        'outcome': 'runtime-error', 'session_id': session.thread_id,
                        'execution_id': self.execution.turn_id,
                        'error': {'code': error.code, 'message': error.message},
                    }
                    if error.terminal_confirmed:
                        self.outcome = result
                finally:
                    while self.operations:
                        await asyncio.sleep(0.01)
                reroute = adapter.reroutes.get((session.thread_id, self.execution.turn_id))
                if reroute is not None:
                    raise RuntimeAdapterError('RUNTIME_REQUEST_FAILED', model_change_message(
                        'Codex rerouted the turn to a different model', requested or reroute.get('fromModel'),
                        reroute.get('toModel'), reroute.get('reason')))
            self.outcome = result
            return result
        except RuntimeAdapterError as error:
            # The context manager has reaped this Worker's service even when a
            # startup RPC failed. Keep a shutdown failure explicitly unconfirmed.
            if error.code == 'RUNTIME_SHUTDOWN_FAILED':
                raise
            message = error.message
            if self.native_session is None:
                # Match Pi's startup-only diagnostic boundary and redaction;
                # never publish task output or earlier executions' stderr.
                diagnostic = adapter.stderr_tail
                for name, value in os.environ.items():
                    if value and any(part in name.upper() for part in (
                        'KEY', 'TOKEN', 'SECRET', 'PASSWORD', 'CREDENTIAL',
                    )):
                        diagnostic = diagnostic.replace(value, '[REDACTED]')
                diagnostic = re.sub(r'(?i)(bearer\s+)[^\s"\']+', r'\1[REDACTED]', diagnostic)
                diagnostic = re.sub(r'(https?://)[^\s/@]+:[^\s/@]+@', r'\1[REDACTED]@', diagnostic)
                diagnostic = re.sub(r'(https?://[^\s?]+)\?[^\s]+', r'\1?[REDACTED]', diagnostic)
                message = f'Codex {phase}: {message}'
                if diagnostic.strip():
                    message += '\nStartup stderr: ' + diagnostic.strip()[-4096:]
            raise RuntimeAdapterError(error.code, message) from error
        finally:
            if self.descendants is not None:
                # Off the path that ends the execution: a stop's caller reads the
                # end record as soon as the native turn is interrupted, so it must
                # not wait for the scans (sampler join, process table, every
                # process's environment, one TERM/KILL cycle). A non-daemon thread
                # keeps the process until it finishes; it still starts after the
                # main thread has ended, while this non-daemon owner runs (473).
                # Should the interpreter refuse a new thread, it runs here.
                try:
                    threading.Thread(target=self._reclaim_tools, args=(adapter,),
                                     name='codex-tool-reclaim', daemon=False).start()
                except RuntimeError:
                    self._reclaim_tools(adapter)
            await in_thread(connections.close)
            if observer is not None:
                observer.cancel()
                await asyncio.gather(observer, return_exceptions=True)
            with (self.directory / 'stderr.log').open('a', encoding='utf-8') as stream:
                stream.write(adapter.stderr_tail)

    def _hold_job(self) -> None:
        """Windows: keep a handle to the service's job until the reclaim has listed it (637).

        A job's name lives only while a handle to it is open. The service's
        owner closes its own when the service exits, and a tool need not hold
        one, so without this the reclaim could not open the job by name.
        """
        from graftling.process_tree import OwnedTree, job_name, windows

        if windows() and self.member_marker:
            try:
                self._job = OwnedTree.open(name=job_name(self.member_marker))
            except OSError:
                pass  # the reclaim reports the missing job

    def _reclaim_tools(self, adapter: CodexAppServer) -> None:
        """Stop the tools the service left behind once it has exited, and record them.

        Codex stops its tool shells when its stdin closes, but not when the
        service itself is killed. Only recorded descendants still alive with the
        same uid and start time, their descendants, and processes with this
        execution's marker are stopped; the service pid is skipped. On Windows
        the service's job is the list (637); the held job handle is released here.
        """
        try:
            self._reclaim(adapter)
        finally:
            job, self._job = self._job, None
            if job is not None:
                job.close()

    def _reclaim(self, adapter: CodexAppServer) -> None:
        """The body of :meth:`_reclaim_tools`."""
        from .diagnostics import redact

        entries = self.descendants.finish()
        process = adapter._process
        if process is None or process.returncode is None:
            return  # not an owned service, or not confirmed gone: reconciliation covers it
        self.escaped_processes = redact(stop_tool_processes(
            entries, self.member_marker, {process.pid}, error=self.descendants.error))
        execution = self.execution.turn_id if self.execution is not None else 'none'
        # Written whole and then renamed: a reader never sees a partial record. The
        # outcome is not changed, since it may already have been returned and read.
        target = self.directory / f'codex-termination-{execution}.yml'
        partial = target.with_name(target.name + '.partial')
        partial.write_text(yaml.safe_dump(
            {'runtime_pid': process.pid, 'runtime_exit_code': process.returncode,
             'escaped_processes': self.escaped_processes}, sort_keys=False), encoding='utf-8')
        os.replace(partial, target)

    async def _observe(self) -> None:
        """Drain control notifications for diagnostics separately from native records."""
        assert self.adapter is not None
        try:
            while True:
                notification = await self.adapter.next_notification()
                if notification['method'] in {'item/started', 'item/completed'}:
                    item = notification.get('params', {}).get('item', {})
                    if isinstance(item.get('id'), str):
                        self.approval_items[item['id']] = item
                    self._native_item(item)
                if (notification['method'] == 'model/rerouted' and self.execution is not None
                        and notification['params'].get('turnId') == self.execution.turn_id):
                    # Stop work on a model nobody requested; the result names both.
                    self.terminate()
                if notification['method'] == 'item/autoApprovalReview/completed':
                    self._relay_review(notification.get('params', {}))
                if notification['method'] == 'error':
                    with (self.directory / 'stderr.log').open('a', encoding='utf-8') as stream:
                        stream.write(json.dumps(notification, ensure_ascii=False) + '\n')
        except RuntimeAdapterError:
            return

    def _native_item(self, item: dict) -> None:
        """See one native item as it starts or completes; a host may watch for some."""

    def operate(self, request: dict) -> dict:
        """Schedule a targeted control request from the Worker's local server."""
        execution = self.execution
        if execution is None or (
            request.get('session'), request.get('execution_id')
        ) != (execution.thread_id, execution.turn_id):
            raise RuntimeAdapterError('operation-failed', 'The requested native execution is not owned.')
        if request.get('operation') == 'status' and self.outcome is not None:
            return {'activity': 'idle', 'last_outcome': self.outcome['outcome']}
        if request.get('operation') == 'requests' and self.outcome is not None:
            return {'requests': []}
        if request.get('operation') == 'send' and self.outcome is not None:
            # The outcome is set: the turn ended and only its end report remains (546).
            raise RuntimeAdapterError('runtime-input-closed', 'The execution has stopped accepting input.', finishing=True)
        if self.outcome is not None or self.loop is None or self.loop.is_closed():
            raise RuntimeAdapterError('operation-failed', 'The execution is no longer active.')
        try:
            return asyncio.run_coroutine_threadsafe(self._control(request), self.loop).result(timeout=10)
        except (CancelledError, RuntimeError) as error:
            raise RuntimeAdapterError('operation-failed', 'The execution owner has closed.') from error

    async def _control(self, request: dict) -> dict:
        """Keep acknowledged operations owned through a native completion race."""
        task = asyncio.current_task()
        self.operations.add(task)
        try:
            return await self._operate(request)
        finally:
            self.operations.remove(task)

    async def _operate(self, request: dict) -> dict:
        """Use the retained execution handle; never steer or cancel by service PID."""
        execution = self.execution
        if execution is None or (
            request.get('session'), request.get('execution_id')
        ) != (execution.thread_id, execution.turn_id):
            raise RuntimeAdapterError('operation-failed', 'The requested native execution is not owned.')
        assert self.adapter is not None and self.result is not None
        if request['operation'] == 'status':
            if self.outcome is not None:
                return {'activity': 'idle', 'last_outcome': self.outcome['outcome']}
            return {'activity': 'running', **(
                {'waiting_for': 'runtime-request'} if self._pending_requests() else {}
            )}
        if request['operation'] == 'requests':
            pending = self._pending_requests()
            return {'requests': pending if not self.result.done() else [
                details for details in pending if details['request_token'] in self.relays]}
        if request['operation'] == 'reply':
            if request['request_token'] in self.relays:
                return await self._answer_relay(request['request_token'], request['response'])
            pending = self.recovery_requests.get(request['request_token'])
            if pending is not None:
                details, response = pending
                if response.done() or self.result.done():
                    raise RuntimeAdapterError('operation-failed', 'Recovery review is no longer pending.')
                decision = request['response']
                if decision not in ({'decision': 'accept'}, {'decision': 'decline'}):
                    raise RuntimeAdapterError('invalid-input', 'Return an explicit accept or decline decision.')
                response.set_result(decision)
                return {'request_id': details['request_id'], 'reply_status': 'submitted'}
            pending = self.requests.get(request['request_token'])
            if pending is None or pending[1].done() or self.result.done():
                raise RuntimeAdapterError('operation-failed', 'The native request is no longer pending.')
            native, response = pending
            response.set_result(request['response'])
            return {'request_id': native.request_id, 'reply_status': 'submitted'}
        if request['operation'] == 'send':
            await self.adapter.send_input(execution, request['instruction'])
        elif request['operation'] == 'interrupt':
            await self.adapter.interrupt(execution)
            result = await self.adapter.wait(execution)
            if result['outcome'] != 'interrupted':
                raise RuntimeAdapterError('operation-failed', 'Interruption was not confirmed.')
        else:
            raise RuntimeAdapterError('invalid-input', 'Unknown Session operation.')
        return {}

    async def _request(self, request: CodexServerRequest) -> dict:
        """Hold one native callback until an explicit reply or native cancellation."""
        if request.method == 'item/tool/call':
            # No dynamic tool is registered (see __init__); a retained Session may
            # still advertise an old set. Do not execute it or turn it into a human prompt.
            return {'success': False, 'contentItems': [{'type': 'inputText',
                    'text': 'This dynamic tool registration was removed. Use the MCP tools this Session lists.'}]}
        mcp_approval = (
            request.method == 'mcpServer/elicitation/request'
            and request.params.get('mode') == 'form'
            and isinstance(request.params.get('_meta'), dict)
            and request.params['_meta'].get('codex_approval_kind') == 'mcp_tool_call'
        )
        if self.uses_review() and (request.method.endswith("/requestApproval") or mcp_approval):
            return await self.review_approval(request)
        return await self._hold(request)

    async def _hold(self, request: CodexServerRequest) -> dict:
        """Keep one native request pending for the direct parent's reply."""
        token = uuid.uuid4().hex
        response = asyncio.get_running_loop().create_future()
        self.requests[token] = (request, response)
        try:
            notification = asyncio.create_task(self._notify_direct_parent(request, token))
            return await response
        finally:
            notification.cancel()
            await asyncio.gather(notification, return_exceptions=True)
            self.requests.pop(token, None)

    def _authenticate_mcp(self, pid: int) -> None:
        """Reject calls before the native service owns the process connection."""
        from graftling import AgentsError

        if self.adapter is None:
            raise AgentsError('authority-denied', 'The Codex service has not started.')
        self.adapter.authenticate_caller(pid)


    async def _notify_direct_parent(self, request: CodexServerRequest, token: str) -> None:
        """Tell the recorded direct parent about this request before the turn waits.

        The notice reaches the parent's own execution through the parent's
        control channel; a parent that is busy or waiting receives it as input
        in the Session and execution it already holds. The notice announces the
        request for the parent's native approval reply and never answers it, so
        this execution keeps waiting for the response either way.
        """
        # The request names its own native execution: it can arrive before
        # start_execution returns this Worker the handle it retains.
        session = request.params.get("threadId")
        execution_id = request.params.get("turnId")
        notice = (
            "Direct child notice: Session {0} waits for your decision on native "
            "request {1} ({2}) in execution {3}. Reply through the existing "
            "reply entry for that request when you decide; receiving this "
            "notice neither approves nor declines it.".format(
                session, request.request_id, request.method, execution_id,
            )
        )
        identity = {
            "request_id": request.request_id, "method": request.method,
            "request_token": token, "session": session,
            "execution_id": execution_id,
        }
        if request.method == REVIEW_COMPLETED:
            notice += (" Codex automatic approval review did not allow this action;"
                       " reply accept to let the child retry it once under auto review"
                       " again, or decline to keep it refused.")
        notice += "\n" + json.dumps({**identity, "params": request.params}, ensure_ascii=False)
        while self._waiting(token):
            receipt = await in_thread(
                self.parent_notice, notice, identity,
            ) if self.parent_notice is not None else {"delivery": "no-direct-parent"}
            if receipt["delivery"] in {"received", "retained", "no-direct-parent"}:
                return
            # Retry only while the original native request is still pending.
            await asyncio.sleep(1)


    def _waiting(self, token: str) -> bool:
        """Whether a held native request or relayed review still awaits its reply."""
        entry = self.requests.get(token) or self.relays.get(token)
        return entry is not None and not entry[1].done()

    def _relay_review(self, params: dict) -> None:
        """Hold a refused or failed auto review for the direct parent's answer.

        Codex resolves approvals itself under ``approvals_reviewer = auto_review``
        and only reports the outcome as a notification. A denial (``denied``)
        or a reviewer failure (``timedOut``, ``aborted``) becomes a
        parent-visible request; approvals and reviews in progress do not.
        """
        review = params.get('review') if isinstance(params.get('review'), dict) else {}
        if review.get('status') not in RELAYED_REVIEWS or not isinstance(params.get('reviewId'), str):
            return
        token = uuid.uuid4().hex
        relay = CodexServerRequest('auto-review:' + params['reviewId'], REVIEW_COMPLETED, params)
        self.relays[token] = (relay, asyncio.get_running_loop().create_future())
        notice = asyncio.create_task(self._notify_direct_parent(relay, token))
        self.relay_notices.add(notice)
        notice.add_done_callback(self.relay_notices.discard)

    async def _answer_relay(self, token: str, response: dict) -> dict:
        """Apply the parent's one answer to a relayed auto-review outcome.

        ``accept`` after a denial records Codex's own one-retry approval
        (``thread/approveGuardianDeniedAction``); after a reviewer failure no
        native record exists, so the child is only told it may retry. Either
        way the retry goes through auto review again, so the parent cannot
        approve the action itself. ``decline`` keeps the refusal. The answer
        reaches the child as input to its active turn, or an accepted answer
        starts one follow-up turn once the reviewed turn has ended.
        """
        relay, answered = self.relays[token]
        if answered.done():
            raise RuntimeAdapterError('operation-failed', 'The relayed review is no longer pending.')
        if response not in ({'decision': 'accept'}, {'decision': 'decline'}):
            raise RuntimeAdapterError('invalid-input', 'Return an explicit accept or decline decision.')
        assert self.adapter is not None and self.execution is not None
        params = relay.params
        denied = params['review']['status'] == 'denied'
        accepted = response['decision'] == 'accept'
        if accepted and denied:
            await self.adapter.approve_denied_action(params['threadId'], _assessment_event(params))
        outcome = 'denied' if denied else 'could not complete'
        message = (
            f"Your direct parent answered the automatic approval review that {outcome} "
            f"(review {params['reviewId']}): "
            + ("you may retry that action once; the retry still goes through automatic approval review."
               if accepted else "do not retry that action; continue with other work or report it as blocked.")
        )
        answered.set_result(response)
        if not self.result.done():
            try:
                await self.adapter.send_input(self.execution, message)
                message = None
            except RuntimeAdapterError:
                pass  # The turn ended meanwhile; an accepted answer gets a follow-up turn.
        if message is not None and accepted:
            self.followups.append(message)
        return {'request_id': relay.request_id, 'reply_status': 'submitted'}

    async def _settle_relays(self, session: object, result: dict) -> dict:
        """Keep the execution open until every relayed review is answered.

        Returns the last native turn's result: an accepted answer that arrives
        after the reviewed turn has ended starts one follow-up turn.
        """
        assert self.adapter is not None
        while True:
            # A review reported just before turn/completed may still be queued
            # for the observer; let it register before deciding nothing waits.
            for _ in range(100):
                if not self.adapter.notifications_pending:
                    break
                await asyncio.sleep(0.01)
            waiting = [answered for _, answered in self.relays.values() if not answered.done()]
            if waiting:
                await asyncio.wait(waiting)
                continue
            if not self.followups or self.termination_requested:
                return result
            prompt = '\n'.join(self.followups)
            self.followups.clear()
            self.execution = await self.adapter.start_execution(session, prompt)
            self.result = asyncio.create_task(self.adapter.wait(self.execution))
            result = await self.result

    def permission_evidence(self, observed: dict) -> dict:
        """Distinguish the requested reviewer and its source from Codex's startup report."""
        params = self.context.session_document()['adapter_request']
        requested = params.get('approvalsReviewer', params.get('config', {}).get('approvals_reviewer'))
        selection = self.context.evidence_document().get('approvals_reviewer') or {}
        actual = observed.get('approvalsReviewer')
        return {
            'requested': requested,
            'source': ('review-plugin' if self.review is not None else
                       'role' if self.uses_review() else selection.get('source', 'unknown')),
            'observed': actual if isinstance(actual, str) else 'unknown',
            'observed_source': 'thread/start' if isinstance(actual, str) else 'unknown',
            'approval_policy': observed.get('approvalPolicy'),
            'matches_request': None if requested is None or not isinstance(actual, str) else requested == actual,
        }

    def _pending_requests(self) -> list[dict]:
        """Snapshot native contents with the identity of this execution's owner."""
        assert self.execution is not None
        return [
            {
                'session': self.execution.thread_id, 'execution_id': self.execution.turn_id,
                'request_token': token, 'request_id': native.request_id,
                'method': native.method, 'params': native.params,
            }
            for token, (native, response) in [*self.requests.items(), *self.relays.items()]
            if not response.done()
        ] + [details for details, response in self.recovery_requests.values() if not response.done()]

    def terminate(self) -> bool:
        """Schedule native interruption for a Worker termination/budget signal."""
        self.termination_requested = True
        if self.loop is None or self.loop.is_closed():
            return False
        def drop_relays() -> None:
            """Stop holding relayed reviews; termination ends the execution."""
            for _, answered in self.relays.values():
                answered.cancel()
        self.loop.call_soon_threadsafe(drop_relays)
        if self.execution is None:
            def cancel_startup() -> None:
                """Cancel only pending Session loading, leaving shutdown owned."""
                if self.startup is not None:
                    self.startup.cancel()
            self.loop.call_soon_threadsafe(cancel_startup)
            return True
        async def interrupt() -> None:
            """Observe signal-driven cancellation errors without inferring an outcome."""
            try:
                assert self.adapter is not None and self.execution is not None
                await self.adapter.interrupt(self.execution)
            except RuntimeAdapterError:
                pass
        self.loop.call_soon_threadsafe(lambda: asyncio.create_task(interrupt()))
        return True

    def uses_review(self) -> bool:
        """Native approval is handled by Codex unless a reviewer is selected or a consumer provides one."""
        return self.review is not None

    async def review_approval(self, request: CodexServerRequest) -> dict:
        """Judge one native approval with the review plugin before the call runs.

        ``allow`` accepts exactly this request. Anything else, including a
        failed review, holds the same native request for the direct parent with
        ``params.review`` added, so ``requests``, the notice and ``reply`` work as
        for any held request. There is no retry and no second review.
        """
        parameters = self.context.session_document()['adapter_request']
        item = self.approval_items.get(request.params.get('itemId'))
        accepted = _accepted(request)
        if accepted is None:
            decision = review_failed('Codex offers no answer accepting this request')
        elif request.method == 'item/fileChange/requestApproval' and not item:
            decision = review_failed('the file changes are not available for review')
        else:
            decision = await in_thread(review_call, self.review, build_request(
                'codex', request.method, request.params, cwd=parameters['cwd'], instruction=self.prompt,
                native={'item': item, 'permissions': parameters['config'].get('permissions'),
                        'default_permissions': parameters['config'].get('default_permissions')},
            ))
        try:
            await in_thread(record_decision, self.directory, 'codex', request.method,
                            str(request.request_id), decision)
        except OSError as error:
            decision = review_failed(f'the decision could not be recorded ({type(error).__name__})')
        if decision['decision'] == 'allow':
            return accepted
        return await self._hold(replace(request, params={**request.params, 'review': decision}))

    def _write_session(self, document: dict) -> None:
        """Atomically retain native identity before reporting Session creation."""
        replace_durably(self.directory / 'session.yml', yaml.safe_dump(document).encode(),
                        sync_file=True, sync_directory=True)

    def session_archive(self, session: object) -> object | None:
        """Collect the native rollout into the bound archive, if any."""
        if self.archive is None:
            return None
        from graftling.sessions.codex import CodexJsonlArchive

        return CodexJsonlArchive(self.archive, session.thread_id, session.rollout_path,
                                 new_session=self.expected_session is None,
                                 extra_fields=self.extra_fields)

    def bind_connection(self, connections: ExitStack, request: dict, cwd: Path) -> tuple:
        """Expose agents only to the owned native process and Session."""
        from graftling.connection import CONNECTION_ENV, agents_connection

        if self.agent_call is None:
            return None, None, None
        native_context = lambda: {'runtime': 'codex', 'session': self.native_session, 'cwd': str(cwd)}
        address = connections.enter_context(agents_connection(
            self.directory / 'mcp', self.agent_call, self._authenticate_mcp,
            native_context=native_context, extra_tools=list(self.extra_tools.values()),
        ))
        return address, CONNECTION_ENV, 'graftling.mcp'
