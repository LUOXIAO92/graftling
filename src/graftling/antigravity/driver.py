"""The ``antigravity`` child Runtime driver: managed ``agy acp`` members under AgentControl."""
from __future__ import annotations

from copy import deepcopy
from pathlib import Path
import threading
from typing import Any, Callable, Mapping, Sequence

from graftling import AgentsError, Caller, Run
from graftling.control import within_workspace
from graftling.extra_tools import ExtraTool, extra_tool_table
from graftling.process_tree import tree_facts
from graftling.runtime import RuntimeAdapterError
from .acp import RPC_SECONDS, RUNTIME, AntigravityExecution, agy_executable

# agy's thinking levels (configOption ``thought_level``), the ending of its model ids.
EFFORTS = ('low', 'medium', 'high', 'xhigh')
# The keys of a host's ``runtimes.antigravity`` entry.
SETTINGS = frozenset({'executable', 'model', 'mode', 'sandbox', 'add_dirs'})
# The keys one launch (a consumer's role) may set over the host's: ``prepare(..., settings=)``.
LAUNCH_SETTINGS = frozenset({'mode', 'sandbox', 'add_dirs'})
# What a config.yml connection may set for this Runtime; agy keeps its own login and endpoint.
REFUSED_CONNECTION_FIELDS = ('home', 'provider', 'base_url', 'api_key_env')


def _check_settings(settings: Any, allowed: frozenset, where: str) -> None:
    """Refuse (``invalid-config``) settings no child could run with."""
    if not isinstance(settings, Mapping):
        raise AgentsError('invalid-config', f'{where} must be an object.')
    unknown = sorted(set(settings) - allowed)
    if unknown:
        raise AgentsError('invalid-config', f'{where}: unknown keys {unknown}; allowed: {sorted(allowed)}.')
    for field in ('executable', 'model', 'mode'):
        if field in settings and (not isinstance(settings[field], str) or not settings[field]):
            raise AgentsError('invalid-config', f'{where}.{field} must be a non-empty string.')
    if 'sandbox' in settings and not isinstance(settings['sandbox'], bool):
        raise AgentsError('invalid-config', f'{where}.sandbox must be true or false.')
    add_dirs = settings.get('add_dirs', [])
    if not isinstance(add_dirs, list) or not all(isinstance(item, str) and Path(item).is_absolute()
                                                 for item in add_dirs):
        raise AgentsError('invalid-config', f'{where}.add_dirs must list absolute directories.')


def _arguments(sandbox: bool, add_dirs: Sequence[str]) -> list[str]:
    """agy's ``--sandbox`` and ``--add-dir`` arguments."""
    return [*(['--sandbox'] if sandbox else []), *[part for item in add_dirs for part in ('--add-dir', item)]]


def _launch_arguments(arguments: Sequence[str], settings: Mapping[str, Any]) -> list[str]:
    """``arguments`` with ``sandbox`` and ``add_dirs`` replaced by those ``settings`` gives."""
    kept, sandbox, add_dirs = [], False, []
    parts = iter(arguments)
    for part in parts:
        if part == '--sandbox':
            sandbox = True
        elif part == '--add-dir':
            folder = next(parts, None)
            if folder is not None:
                add_dirs.append(folder)
        else:
            kept.append(part)
    return [*kept, *_arguments(settings.get('sandbox', sandbox), settings.get('add_dirs', add_dirs))]


def antigravity_child_driver(
    settings: Mapping[str, Any],
    cwd: Path,
    root: Path | None = None,
    *,
    execution: Callable[..., AntigravityExecution] = AntigravityExecution,
    extra_tools: Callable[[Run], Sequence[ExtraTool]] | None = None,
) -> 'AntigravityDriver':
    """Build the driver from a host's ``runtimes.antigravity`` entry; refuse settings no child could run with.

    ``executable`` (default ``agy`` on PATH), ``model`` (a default model id agy offers),
    ``mode`` (an ACP session mode id), ``sandbox`` (boolean: ``agy acp --sandbox``) and
    ``add_dirs`` (absolute directories: ``--add-dir``). ``execution`` and ``extra_tools``
    go to :class:`AntigravityDriver`.
    """
    _check_settings(settings, SETTINGS, 'runtimes.antigravity')
    executable = agy_executable(settings.get('executable'))
    if executable is None:
        raise AgentsError('runtime-unavailable', 'agy was not found: install the Antigravity CLI or set '
                                                 'runtimes.antigravity.executable.')
    arguments = _arguments(bool(settings.get('sandbox')), settings.get('add_dirs', []))
    request = {'executable': executable, 'worktree_path': str(Path(cwd).resolve()), 'arguments': arguments}
    for field in ('model', 'mode'):
        if field in settings:
            request[field] = settings[field]
    return AntigravityDriver(request, execution=execution, extra_tools=extra_tools)


class AntigravityDriver:
    """Run managed ``agy acp`` children; one owned execution per Run."""

    supports_review = True

    def __init__(
        self,
        request: Mapping[str, Any],
        *,
        execution: Callable[..., AntigravityExecution] = AntigravityExecution,
        extra_tools: Callable[[Run], Sequence[ExtraTool]] | None = None,
    ) -> None:
        """Keep a detached copy of the host's validated launch request.

        ``execution`` is the class each Run starts (a consumer's subclass of
        :class:`AntigravityExecution`); ``extra_tools(run)`` returns the host's own
        tools for that Agent's child, served beside ``subagents`` (:mod:`graftling.extra_tools`).
        """
        self.request = deepcopy(dict(request))
        self.execution = execution
        self.extra_tools = extra_tools
        self.conversation_service: Callable[[], tuple[str, str] | None] | None = None
        self.turns: dict[str, AntigravityExecution] = {}
        self.lock = threading.Lock()

    def prepare(self, runtime: str, caller: Caller, *, selection: Mapping[str, Any] | None = None,
                workspace: Path | None = None, settings: Mapping[str, Any] | None = None) -> dict:
        """Return the launch request: the host's, narrowed by ``workspace`` and the create's selection.

        ``settings`` (a consumer's role) sets ``mode``, ``sandbox`` and ``add_dirs`` for this
        launch over the host's, checked as ``runtimes.antigravity`` is.
        """
        if runtime != RUNTIME:
            raise AgentsError('unsupported-runtime', 'AntigravityDriver only runs antigravity.')
        request = deepcopy(self.request)
        if settings is not None:
            _check_settings(settings, LAUNCH_SETTINGS, 'antigravity launch settings')
            if 'mode' in settings:
                request['mode'] = settings['mode']
            if 'sandbox' in settings or 'add_dirs' in settings:
                request['arguments'] = _launch_arguments(request.get('arguments') or (), settings)
        if selection is not None:
            connection = selection.get('settings') or {}
            given = [field for field in REFUSED_CONNECTION_FIELDS if connection.get(field)]
            if given:
                raise AgentsError('invalid-config', f"An antigravity connection takes no {', '.join(given)}: agy "
                                                    'runs with its own login and endpoint, which graftling never '
                                                    'reads or replaces.')
            if selection.get('model') is not None:
                request['model'] = selection['model']
            effort = selection.get('reasoning_effort')
            if effort is not None:
                model = request.get('model') or ''
                named = next((level for level in EFFORTS if model.endswith('-' + level)), None)
                if named not in (None, effort):
                    raise AgentsError('invalid-reasoning-effort', f'Model {model!r} already names thinking level '
                                                                  f'{named!r}, not {effort!r}.')
                request['reasoning_effort'] = effort
            if selection.get('review') is not None:
                request['review'] = deepcopy(dict(selection['review']))
        if workspace is not None:
            request['worktree_path'] = str(within_workspace(workspace, self.request['worktree_path']))
        return {'adapter_request': request, 'evidence': {}, 'cwd': request['worktree_path']}

    def discovery_settings(self) -> dict:
        """What ``models`` and ``create``'s model check add to a connection: this host's agy."""
        return {'executable': self.request['executable']}

    def require_available(self, connection: Mapping[str, Any]) -> None:
        """Refuse when agy is not installed; its login is agy's own and shows at start."""
        if agy_executable(self.request.get('executable')) is None:
            raise AgentsError('runtime-unavailable', 'Runtime \'antigravity\' is not installed on this machine: '
                                                     'no agy executable was found.')

    def start(self, run: Run) -> None:
        """Return once agy bound its native Session, keeping ownership until agy has ended."""
        ready = threading.Event()
        failure: list[BaseException] = []

        def framed(notice: Mapping[str, Any]) -> str:
            """A child's end as this parent's next input, named as the other Runtimes name it."""
            return f"[subagents · {notice['agent']} → {run.agent}]\n{notice['body']}"

        def created(session: str, pid: int) -> None:
            """Publish the bound Session, agy's process and the model that runs, then let start return."""
            run.events.session(session)
            run.events.process(runtime_pid=pid, **tree_facts(pid))
            if turn.model and turn.model != turn.request.get('model'):
                run.events.process(resolved_model=turn.model)
            ready.set()

        notice = run.settings.get('completion_message')
        prompt = framed(notice) if notice else run.message
        request = dict(run.settings['adapter_request'])
        if run.settings.get('pass_env'):
            request['pass_env'] = run.settings['pass_env']
        turn = self.execution(request, prompt, run.directory, created, run.session)
        run.events.process(tool_marker=turn.member_marker)
        turn.archive = run.archive
        turn.extra_fields = run.extra_fields
        turn.agent_call = run.call
        turn.parent_notice = run.events.request
        turn.conversation_service = self.conversation_service
        if self.extra_tools is not None:
            turn.extra_tools = extra_tool_table(self.extra_tools(run))
        own_record = turn.record_process

        def record_process(pid: int, outcome: dict | None = None) -> None:
            """Report process facts to this Run, then to the execution's own ``record_process``."""
            if outcome is None:
                run.events.process(runtime_pid=pid, **tree_facts(pid))
            else:
                run.events.process(runtime_exit=outcome)
            own_record(pid, outcome)

        turn.record_process = record_process

        def review_record(tool: str, request_id: str | None, decision: dict) -> None:
            """Keep the reviewer's decision beside the execution, without the tool input."""
            from graftling.review import record_decision

            record_decision(run.directory, RUNTIME, tool, request_id, decision)

        turn.review_record = review_record

        def receive(event: dict) -> bool | str:
            """Queue a child's end into the running execution, else continue the retained Session."""
            if event['parent'] != run.agent or not event['session']:
                return False
            turn.accepted.wait(RPC_SECONDS)
            return turn.send_notice(framed(event), event) or run.events.continue_from_child(event, run.archive)

        run.events.receive_children(receive)
        with self.lock:
            self.turns[run.execution] = turn

        def own() -> None:
            """Run the execution and report its end only after agy has ended."""
            try:
                result = turn.run()
                for dropped in turn.take_unseen():
                    run.events.return_notice(dropped)
                run.events.finished(result['outcome'], last_message=result.get('last_agent_message'))
            except Exception as error:  # noqa: BLE001 - reported as the execution's end
                failure.append(error)
                for dropped in turn.take_unseen():
                    run.events.return_notice(dropped)
                run.events.finished('failed', error={'code': getattr(error, 'code', 'RUNTIME_WORKER_FAILED'),
                                                     'message': getattr(error, 'message', None) or str(error)},
                                    terminal_confirmed=getattr(error, 'terminal_confirmed', False))
            finally:
                with self.lock:
                    self.turns.pop(run.execution, None)
                turn.accepted.set()
                ready.set()

        threading.Thread(target=own, name=f'antigravity-{run.agent}', daemon=False).start()
        ready.wait()
        if failure and turn.session is None:
            error = failure[0]
            raise AgentsError(getattr(error, 'code', 'RUNTIME_WORKER_FAILED'),
                              getattr(error, 'message', None) or str(error))

    def _turn(self, run: Run) -> AntigravityExecution:
        """This process's owner of ``run``; ``not-owned`` otherwise."""
        with self.lock:
            turn = self.turns.get(run.execution)
        if turn is None:
            raise AgentsError('not-owned', 'This host does not own the antigravity execution.')
        return turn

    def deliver(self, run: Run, message: str) -> None:
        """Queue ``message`` as the next turn of the running execution."""
        try:
            self._turn(run).deliver(message)
        except RuntimeAdapterError as error:
            raise AgentsError(error.code, error.message) from None

    def interrupt(self, run: Run) -> bool:
        """Cancel the running turn natively; the owner confirms agy's end."""
        return self._turn(run).terminate()

    def requests(self, run: Run) -> list[dict]:
        """agy's permission requests that wait for the parent."""
        with self.lock:
            turn = self.turns.get(run.execution)
        return [] if turn is None else turn.requests()

    def reply(self, run: Run, request: Mapping[str, Any], response: Mapping[str, Any]) -> dict:
        """Answer one pending permission request once."""
        try:
            return self._turn(run).reply(request.get('request_token'), response)
        except RuntimeAdapterError as error:
            raise AgentsError(error.code, error.message) from None
