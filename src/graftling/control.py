"""Task-free Agent control: identity records, executions and actions.

:class:`AgentControl` is the ``subagents`` :class:`~graftling.Backend`. It owns
one data root chosen by the caller and keeps, per Agent, a JSON record::

    <root>/control/agents/<agent>.json   identity, Session and executions
    <root>/live/agents/<agent>.lock      per-Agent cross-process lock
    <root>/native/<agent>/               files the Runtime driver keeps
    <root>/config.yml                    the tool's own settings (config.py)

A record holds the stable Agent reference, readable name, verified host,
true control parent (from the host's :class:`~graftling.Caller`, never a
model argument), Runtime, native Session references, retained continuation
settings and every execution with its process facts and receipts. It holds
no Task, Team, Round, Worldline, budget, report or Worktree field.

Lifecycle
---------
The visible state is ``active`` while an execution runs and ``standby``
otherwise. A finished or interrupted execution leaves the Agent in standby
with its native Session kept; ``send`` or ``resume`` continues that Session.
``retire`` hides the Agent from hierarchy listings and refuses further work,
keeping the record. Diagnostics and the last result are extra fields, never
further states.

Concurrency
-----------
Every state change happens under the Agent's lock, so repeated ``send``,
``resume`` or ``interrupt`` calls observe the same current execution: a
second start can never begin while one runs. A delivery whose result is
unknown is recorded as such and never resent automatically.

Runtime drivers
---------------
A :class:`RuntimeDriver` performs the native work. ``start`` must return
once native work is under way, reporting facts through the
:class:`ExecutionEvents` of the :class:`Run`. The driver that started an
execution controls it; another process gets ``not-owned`` instead of a
second channel.

Connections, presets and models
-------------------------------
One control may register drivers for several Runtimes. ``create`` resolves
its Runtime, optional ``preset``, ``model`` and ``reasoning_effort`` against
the connections and presets in ``config.yml`` (see :meth:`AgentControl.select`)
and passes the result to the driver as ``prepare(..., selection=...)``. A
create that selects nothing calls ``prepare`` exactly as before, so a Runtime
without a declared connection keeps the host's own settings and native login.
A connection that names a reviewer gets the review plugin (``review.py``): the
driver must support it and the reviewer must answer before anything is recorded.
"""

from __future__ import annotations

from copy import deepcopy
import json
import os
import threading
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Callable, Iterator, Mapping, Protocol

from graftling.approval import DECISION_METHOD, check_reply
from graftling.calls import pause
from graftling.config import CONFIG_FILE, read_config, read_connections
from graftling.durable import read_published, replace_durably
from graftling.locks import exclusive, ignore_in_git
from graftling.notices import needs_parent, notice_id
from graftling.review import check_reviewer
from graftling.tool import AgentsError, AgentsResult, Binding, Caller, Outcome, SessionArchive, bind, unavailable


ACTIVE  = "active"
STANDBY = "standby"

# Polling interval of a finite wait; records are replaced atomically.
WAIT_INTERVAL_SECONDS = 0.05
INPUT_CLOSED_WAIT_SECONDS = 60.0
# How long one interrupt_owned call waits for its attempts before answering.
INTERRUPT_SECONDS = 1.0


@dataclass(frozen=True)
class Run:
    """One execution as the driver sees it.

    ``session`` is the native Session to continue, or ``None`` for the first
    execution. ``settings`` are the driver's own retained continuation
    settings from :meth:`RuntimeDriver.prepare`. ``archive`` is bound only
    when the tool's ``save_normalized_sessions`` setting is on.
    ``call`` is the owning core's execution-scoped business callback. Drivers
    expose it only after authenticating their actual native child process;
    request JSON cannot choose its caller. It expires with this execution.
    ``extra_fields`` is the Agent's ``create`` header container: drivers pass
    it to the collector, which writes it on a Session's first archived header.
    """

    agent: str
    execution: str
    runtime: str
    settings: Mapping[str, Any]
    message: str
    session: str | None
    directory: Path
    archive: SessionArchive | None
    events: "ExecutionEvents"
    call: Callable[[dict], AgentsResult] | None = None
    extra_fields: Mapping[str, Any] | None = None


class RuntimeDriver(Protocol):
    """Native execution for one or more Runtimes.

    Failures raise :class:`AgentsError` carrying the native code and message.
    """

    def prepare(self, runtime: str, caller: Caller, *, configuration: str | None = None) -> dict:
        """Resolve an optional driver-owned reference into retained JSON settings.

        A driver that runs selected connections, models or efforts also
        accepts ``selection`` (see :meth:`AgentControl.select`); it is passed
        only when ``create`` selected something. A driver may also define
        ``require_available(connection)``, raising ``runtime-unavailable`` when
        the Runtime is not installed or not logged in on this machine.
        """

    def start(self, run: Run) -> None:
        """Begin native work and return without waiting for it to finish."""

    def deliver(self, run: Run, message: str) -> None:
        """Send input into the running execution."""

    def interrupt(self, run: Run) -> bool:
        """Request a native stop; return whether it was scheduled."""

    def requests(self, run: Run) -> list[dict]:
        """Return pending native approval or input requests."""

    def reply(self, run: Run, request: Mapping[str, Any], response: Mapping[str, Any]) -> dict:
        """Answer one pending native request exactly once."""


def _stop_escaped(execution: dict) -> None:
    """Stop and record the tools a reconciled execution left behind (457, 459).

    Tool shells run in their own sessions, outside the Runtime's group, and
    only the owner stopped them on its way out. Two sources name them: the
    descendants the owner recorded while the Runtime lived (``tool_descendants``,
    a sidecar file; only those still alive with the same uid and start time,
    plus their current descendants, so a reused pid is never signalled), and
    same-user processes with exactly this execution's marker (``tool_marker``).
    macOS hides the environment of platform binaries such as ``/bin/zsh``, so
    only the first reaches them. The caller and its ancestors are skipped.
    One SIGTERM, up to 3 s, one SIGKILL, up to 2 s for all of them: the record
    lock is held about 5 s at most beyond the scan. A record with neither fact
    (older, or another Runtime) is left as it was; an unreadable sidecar is
    reported in ``escaped_processes.error``.

    Windows (637): for a record with either fact, the job named by
    ``runtime_job``, else the one named after ``tool_marker``, is opened by
    name and its processes except the caller and its ancestors are ended; the
    sidecar is not read. A job no longer open under that name is reported in
    ``escaped_processes.error``. A record with neither fact is left as it was
    there too, even with ``runtime_job``: its tree's surviving members still
    keep the end unconfirmed (635).
    """
    marker = execution["process"].get("tool_marker")
    sidecar = execution["process"].get("tool_descendants")
    job = execution["process"].get("runtime_job")
    marker = marker if isinstance(marker, str) and marker else None
    sidecar = sidecar if isinstance(sidecar, str) and sidecar else None
    job = job if isinstance(job, str) and job else None
    from graftling.member_processes import ancestor_pids
    from graftling.process_tree import job_name, windows
    from graftling.review import redact
    from graftling.tool_descendants import read_sidecar, stop_job_tools, stop_tool_processes

    if marker is None and sidecar is None:
        return
    if windows():
        name = job or (job_name(marker) if marker else None)
        execution["escaped_processes"] = redact(stop_job_tools(name, ancestor_pids()))
        return
    if os.name == "nt":
        return

    entries, error = None, None
    if sidecar is not None:
        try:
            entries = read_sidecar(sidecar)
        except (OSError, ValueError) as failure:
            error = f"tool descendants record unreadable: {type(failure).__name__}: {failure}"
    execution["escaped_processes"] = redact(
        stop_tool_processes(entries, marker, ancestor_pids(), error=error))


def _now() -> float:
    """Return wall-clock seconds; records keep their own event times."""
    return time.time()


def _waited(execution: Mapping[str, Any]) -> bool:
    """Whether a live process still waits on this execution for the Agent's parent."""
    return any(_alive(pid) for pid in (execution.get("waiters") or {}).values())


def _release_reserved(execution: dict) -> None:
    """Return an end reserved for a wait that is gone to the ordinary delivery, as ``held``.

    Without ``hold_notices`` a control with a receiver claims it at once
    (``_claim_lost``); with it, the held-notice machinery delivers it.
    """
    execution.pop("waiters", None)
    execution.update(notification="held", wait_released=True)


def _alive(pid: object) -> bool:
    """Return whether a process with ``pid`` still exists and is not exiting or exited.

    A process the kernel is tearing down, or one its parent has not reaped yet
    (a zombie), still answers ``kill(pid, 0)`` but runs nothing, so it is not
    alive (496). A dead owner's Runtime is reparented, and its new parent may
    reap it late.

    :func:`graftling.process.process_alive` answers on every platform; it
    never uses ``os.kill(pid, 0)`` on Windows, where that terminates the
    target (M12).

    ponytail: PID reuse is not distinguished; the owned_at fact is kept for a
    consumer that needs to compare process start times (``process_alive``'s
    ``started``).
    """
    from graftling.process import process_alive

    return process_alive(pid, None)


def _group_alive(process: Mapping[str, Any]) -> bool:
    """Return whether the Runtime's process tree, from an execution's ``process`` facts, has a member.

    The Runtime leads its tree, so its children may outlive it. POSIX: the
    process group led by ``runtime_pid``. Windows: the job named by
    ``runtime_job``, opened by name (635); when no job is recorded or none is
    open under that name, the recorded Runtime itself (``process_alive``).
    """
    from graftling.process_tree import OwnedTree, windows

    if not windows():
        try:
            return not OwnedTree.open(pid=process["runtime_pid"]).gone()
        except PermissionError:
            return True
    job = process.get("runtime_job")
    if isinstance(job, str) and job:
        try:
            with OwnedTree.open(pid=process.get("runtime_pid"), name=job) as tree:
                return not tree.gone()
        except OSError:
            pass
    return _alive(process.get("runtime_pid"))


def _runtime_alive(process: Mapping[str, Any]) -> bool:
    """Return whether the recorded Runtime process lives, from an execution's ``process`` facts.

    POSIX, or no recorded ``runtime_job``: ``_alive(runtime_pid)``. Windows with
    a job open under the recorded name: the PID must also be in that job, so a
    reused PID is not taken for the Runtime (635).
    """
    from graftling.process_tree import OwnedTree, windows

    pid = process.get("runtime_pid")
    job = process.get("runtime_job")
    alive = _alive(pid)
    if not alive or not windows() or not isinstance(job, str) or not job:
        return alive
    try:
        with OwnedTree.open(pid=pid, name=job) as tree:
            return tree.contains(pid)
    except OSError:
        return True


def _discover_models(connection: Mapping[str, Any]) -> dict:
    """Return the connection's native model candidates (``graftling.models``)."""
    from graftling.models import discover_models

    return discover_models(connection)


def _for_discovery(connection: Mapping[str, Any], driver: object) -> Mapping[str, Any]:
    """``connection`` plus what the driver's own launch uses, so models come from the Runtime the child runs.

    Only a driver with ``discovery_settings()`` adds anything (the antigravity
    driver: the host's configured ``agy``).
    """
    extra = getattr(driver, "discovery_settings", None)
    return {**connection, **extra()} if extra is not None else connection


def _with_provider(
    connections: Mapping[str, Mapping[str, Any]],
    runtime: str,
    provider: str | None,
    source: Path,
) -> list[str]:
    """Return the sorted names of ``runtime``'s declared connections, narrowed to ``provider`` when given.

    A provider only chooses among what ``config.yml`` declares: when no
    connection of the Runtime declares it, the request is refused with
    ``invalid-provider`` naming the providers that are declared (609).
    """
    matches = sorted(name for name, entry in connections.items() if entry["runtime"] == runtime)
    if provider is None:
        return matches

    declared = sorted({connections[name]["provider"] for name in matches if "provider" in connections[name]})
    matches  = [name for name in matches if connections[name].get("provider") == provider]
    if not matches:
        raise AgentsError("invalid-provider",
                          f"Provider {provider!r} is not declared by any {runtime} connection in {source}; "
                          f"declared providers: {declared or 'none'}. A request cannot name a key or "
                          f"endpoint: declare a {runtime} connection with this provider there.")
    return matches


def _named_key(runtime: str, settings: Mapping[str, Any]) -> str | None:
    """Return the variable an Agent's settings name as its key, or ``None`` for a native login.

    GraphTraj nests the Runtime's settings in ``adapter_request``. DSH with no name reads
    ``DEEPSEEK_API_KEY``; an unauthenticated endpoint's placeholder is not a key.
    """
    request = settings.get("adapter_request", settings)
    if request.get("unauthenticated"):
        return None
    return request.get("api_key_env") or ("DEEPSEEK_API_KEY" if runtime == "dsh" else None)


def _held_keys(record: Mapping[str, Any]) -> set[str]:
    """Return the keys ``child_environment`` gives this Agent: its own and the declared ones.

    A reviewer's key is withheld even when declared, unless the Agent's own connection names it.
    """
    settings = record.get("settings") or {}
    request  = settings.get("adapter_request", settings)
    own      = _named_key(record["runtime"], settings)
    declared = {*settings.get("pass_env", ()), *request.get("pass_env", ())}
    review   = (request.get("review") or {}).get("api_key_env")
    if review and review != own:
        declared.discard(review)
    return declared | ({own} if own else set())


def require_available(
    connection: Mapping[str, Any],
    *,
    executable: str | None,
    home: Path,
    logins: tuple[str, ...] | None,
) -> None:
    """Raise ``runtime-unavailable`` unless the connection's Runtime can run here.

    ``executable`` is the resolved native command, or ``None`` when it is not
    installed. The Runtime counts as logged in when the connection's
    ``api_key_env`` variable is set, or one of ``logins`` (native login files
    relative to ``home``) exists; ``None`` means the Runtime's login state is
    not inspectable and its own start reports it. Only existence is checked:
    no credential is read, copied or returned.
    """
    runtime, name = connection["runtime"], connection.get("name")
    where = f"Runtime {runtime!r}" + (f" (connection {name!r})" if name else "")
    if executable is None:
        raise AgentsError("runtime-unavailable", f"{where} is not installed on this machine: "
                                                 f"no {runtime} executable was found.")
    variable = connection.get("api_key_env")
    if variable is not None:
        if not os.environ.get(variable):
            raise AgentsError("runtime-unavailable", f"{where} is not logged in: the environment "
                                                     f"variable {variable} is unset or empty.")
        return
    if logins is not None and not any((home / login).is_file() for login in logins):
        raise AgentsError("runtime-unavailable", f"{where} is not logged in: no native login was found "
                                                 f"in {home}. Log in with the {runtime} client first.")


def within_workspace(workspace: str | Path, boundary: str | Path) -> Path:
    """Return ``workspace`` resolved, refusing a directory outside ``boundary``.

    A child's workspace (layer 1) is its working directory and, where the
    Runtime sandboxes by working directory, its sandbox root. It may only
    narrow the parent's: it never adds a writable root, network or approval.
    Links are resolved first, so a link inside ``boundary`` cannot point out.
    """
    path = Path(workspace)
    if not path.is_absolute() or not path.is_dir():
        raise AgentsError("invalid-input", f"request.workspace: {workspace} is not an existing absolute directory")
    resolved, limit = path.resolve(), Path(boundary).resolve()
    if not resolved.is_relative_to(limit):
        raise AgentsError("workspace-denied", f"Workspace {resolved} lies outside the parent's workspace {limit}.")
    return resolved


def tool_selection(
    preset: Mapping[str, Any] | None, tools: list[str] | None, disallowed_tools: list[str] | None,
) -> dict | None:
    """Combine a preset's and a create's tool choices (551); ``None`` keeps the host's.

    ``tools`` (the available set) given at create replaces the preset's;
    ``disallowed_tools`` is the union of both, since a deny only narrows.
    Returns ``{"tools": [...] or None, "disallowed_tools": [...]}``.
    """
    preset = preset or {}
    chosen = tools if tools is not None else preset.get("tools")
    denied = list(dict.fromkeys([*(preset.get("disallowed_tools") or ()), *(disallowed_tools or ())]))
    for name, value in (("tools", chosen), ("disallowed_tools", denied)):
        if value is not None and (not isinstance(value, list)
                                  or not all(isinstance(item, str) and item.strip() for item in value)):
            raise AgentsError("invalid-input", f"request.{name}: expected a list of tool names")
    if chosen is None and not denied:
        return None
    return {"tools": list(dict.fromkeys(chosen)) if chosen is not None else None, "disallowed_tools": denied}


def _accepts(method: Callable, name: str) -> bool:
    """Whether ``method`` takes keyword ``name``; older drivers do not."""
    import inspect

    try:
        parameters = inspect.signature(method).parameters
    except (TypeError, ValueError):
        return False
    return name in parameters or any(item.kind is inspect.Parameter.VAR_KEYWORD
                                     for item in parameters.values())


def _scope(caller: Caller) -> dict[str, str | None]:
    """Return the verified identity a root record keeps as its creator."""
    return {"host": caller.host, "agent": caller.agent, "session": caller.session}


class ExecutionEvents:
    """Facts a driver reports for one execution, each applied under the lock.

    A report for an execution that is no longer current is ignored, so a late
    or repeated report never changes another execution.
    """

    def __init__(self, control: "AgentControl", agent: str, execution: str) -> None:
        """Bind the control, Agent and execution the reports belong to."""
        self._control   = control
        self._agent     = agent
        self._execution = execution

    def session(self, session: str) -> None:
        """Record the native Session this execution runs in."""
        def apply(record: dict, current: dict) -> None:
            """Keep every native Session the Agent was bound to, in order."""
            current["session"] = session
            if session not in record["sessions"]:
                record["sessions"].append(session)
            record["session"] = session

        self._apply(apply)

    def process(self, **facts: Any) -> None:
        """Record process facts such as ``runtime_pid`` and ``owned_at``.

        ``runtime_job`` names the Windows job holding the Runtime's process tree
        (``graftling.process_tree``, 635); a later host opens it by name to probe
        or stop a Runtime its owner left running. POSIX records have no such
        field: the group is named by ``runtime_pid``.
        ``tool_marker`` is the execution's ``GRAFTLING_MEMBER_RUN`` value; tool
        processes that left the Runtime's group carry it (457).
        ``tool_descendants`` is the absolute path of the owner's record of the
        Runtime's descendants (459). ``tool_check`` lists create tool entries
        the native Runtime did not apply as asked (551); ``status`` shows it.
        ``resolved_model`` is the full model a Runtime started for a requested
        catalog alias (574); ``status`` shows it beside ``model``.
        ``permission_mode`` records a narrower permission mode the Runtime
        reported than requested, which the run went on under (578); ``status``
        shows it only while it is the latest execution's report.
        """
        allowed = {"worker_pid", "runtime_pid", "runtime_job", "owned_at", "runtime_exit", "tool_marker",
                   "tool_descendants", "tool_check", "resolved_model", "permission_mode"}
        if set(facts) - allowed:
            raise ValueError("unknown process fact")
        self._apply(lambda record, current: current["process"].update(facts))

    def request(self, details: Mapping[str, Any]) -> None:
        """Retain that a native request now waits for a reply, and notify the parent once.

        A repeated report of the same request (same token or native ID) is
        ignored. With ``request_notices`` the parent's receiver (a parent
        Agent's native receiver, else the host's ``event_receiver``) gets one
        ``request`` notice; the parent still answers with ``requests`` and
        ``reply``, and polling keeps working.
        """
        key = _reply_key(details)
        with self._control._locked(self._agent) as record:
            current = _running(record)
            if (current is None or current["id"] != self._execution
                    or any(_reply_key(item) == key for item in current["requests"])):
                return
            current["requests"].append(dict(details))
            notice = self._control._request_notice(record, current, details)
        self._control._send_request_notice(notice)

    def receive_children(self, receiver: Callable[[dict], bool]) -> None:
        """Bind a host reply receiver to this actual active parent execution."""
        with self._control._locked(self._agent) as record:
            current = _running(record)
            if current is None or current['id'] != self._execution:
                raise AgentsError('stale-execution', 'The reply receiver belongs to an ended execution.')
            self._control._receivers[self._agent] = (self._execution, receiver)

    def return_notice(self, notice: Mapping[str, Any]) -> None:
        """Hold again a child's notice this parent's Runtime acknowledged and then dropped.

        Its next run takes it. For a receiver that returned ``True`` on an
        acknowledgement alone; without ``hold_notices`` this does nothing.
        """
        if self._control.hold_notices:
            self._control.settle_notice(notice, "held", reopen=True)

    def continue_from_child(self, notice: dict, archive: SessionArchive | None) -> bool:
        """Resume the retained parent with one trusted native child reply.

        The owning Runtime receiver calls this after its native service has
        closed. Identity comes from the child's persisted completion, never
        from a model argument. Launch happens outside both Agent locks.
        """
        control = self._control
        if control._closing:
            return False
        # Under hold_notices a held end can continue its parent too, but only
        # with a real reply: an end without a body waits for the parent's next run.
        states = ('pending', 'held') if control.hold_notices else ('pending',)
        with control._locked(notice['agent']) as child:
            ended = next((item for item in child['executions']
                          if item['id'] == notice['execution']), None)
            if (child['parent'] != self._agent or ended is None
                    or ended['state'] != 'ended' or ended.get('notification') not in states
                    or ended['session'] != notice['session']
                    or ended['last_message'] != notice['body']
                    or (control.hold_notices and not ended['last_message'])):
                return False
        with control._locked(self._agent) as parent:
            if (_running(parent) is not None or parent['retired_at'] is not None
                    or not parent['session']):
                return False
            binding = Binding(Caller('runtime-completion', self._agent), archive)
            run = control._begin(parent, 'receive', '', binding)
            run = replace(run, settings={**run.settings, 'completion_message': dict(notice)})
        return not control._launch(run).failed

    def finished(
        self,
        outcome: str,
        *,
        last_message: str | None = None,
        error: Mapping[str, str] | None = None,
        terminal_confirmed: bool = True,
    ) -> None:
        """End the execution; the Agent enters standby with its Session kept.

        ``outcome`` is ``completed``, ``interrupted`` or ``failed``; ``error``
        keeps the native ``code`` and ``message`` unchanged.
        """
        control = self._control
        with control._locked(self._agent) as record:
            current = _running(record)
            if current is None or current['id'] != self._execution:
                return
            parent = record['parent']
            native = control._receivers.get(parent)
            receiver = native[1] if native is not None else control.event_receiver
            notice = {'parent': record['parent'], 'agent': record['agent'],
                      'session': current['session'], 'execution': current['id'],
                      'body': last_message, 'outcome': outcome}
            if native is None:
                # A host receiver addresses the creating Main and may announce
                # an end without a body.
                notice.update(creator=dict(record['creator']), error=dict(error) if error else None)
            current.update(
                state="ended", ended_at=_now(), outcome=outcome,
                last_message=last_message, terminal_confirmed=terminal_confirmed,
                error=dict(error) if error else None,
            )
            if control.hold_notices:
                # Held in one write with the end, so the process can exit at any
                # moment after it. A parent Agent reads a body-less end as its error.
                notify = needs_parent(outcome, active_members=control._active_children(self._agent))
                if notify and parent is not None:
                    notice['body'] = last_message or (error or {}).get('message') or outcome
                if notify and (control._closing or receiver is None or (parent is not None and native is None)):
                    current['notification'], notify = 'held', False
            else:
                # A native parent continues with the child's reply, so it needs a
                # body; a host receiver also announces ends without one.
                notify = (receiver is not None and (bool(last_message) or native is None)
                          and needs_parent(outcome, active_members=control._active_children(self._agent)))
            if notify and _waited(current):
                # The parent is waiting on this execution: its wait returns the
                # reply and settles it delivered, so nothing is pushed (477).
                current['notification'], notify = 'waiting', False
            if notify:
                current['notification'] = 'pending' if native is not None else 'queueing'
                # Not sent yet: until the push is taken (take_push), the parent's
                # wait may take the end instead, in this same write's terms (477).
                current['push_deferred'] = True
                # Who holds it: if this process dies before taking it, a read with a
                # receiver gives it back as held and pushes it once (_reconcile).
                current['push_holder'] = os.getpid()
                identity = notice_id(self._execution, outcome)
                control._delivering.add(identity)
            # Keep the native receiver while this Agent is in standby so its
            # children can continue the retained Session after this turn ends.

        # A receiver that defers its push (``defers_push``) takes it itself
        # right before sending; any other is taken here, before it is called.
        if notify and not getattr(receiver, 'defers_push', False) and not control.take_push(notice):
            control._delivering.discard(identity)
            notify = False  # the parent's wait took it meanwhile
        # Durable completion precedes delivery. No Agent lock spans native I/O,
        # and repeated finished() cannot invoke the receiver a second time.
        if notify:
            failure = None
            try:
                # A receiver that only queued the notice for its host returns
                # 'queued': wait/status showing it acknowledges the queued notice.
                # A receiver that submitted the body natively but lost the
                # acknowledgement returns 'unconfirmed', so it is not pushed again.
                # A receiver that could not reach a stopped parent returns 'held'.
                accepted = receiver(notice)
                # 'deferred': a defers_push receiver holds it on its own thread and
                # settles it there (finish_push); the end stays on its way (477).
                delivery = (None if accepted == 'deferred'
                            else 'held' if accepted == 'held'
                            else 'queued' if accepted == 'queued'
                            else 'unconfirmed' if accepted == 'unconfirmed'
                            else 'delivered' if accepted is True
                            else 'held' if control.hold_notices else 'unavailable')
            except Exception as error:
                # A native parent may have received the body before its transport
                # failed: do not push it again. A host queue that failed is
                # left to wait/status, or held for the next run.
                delivery = ('unconfirmed' if native is not None
                            else 'held' if control.hold_notices else 'unavailable')
                failure  = _push_error(error)
            with control._locked(self._agent) as record:
                for ended in record['executions']:
                    if ended['id'] == self._execution:
                        # A wait, or the host's acknowledgement, may have settled it meanwhile.
                        if delivery is not None and ended.get('notification') in ('pending', 'queueing'):
                            ended['notification'] = delivery
                            # A defers_push receiver that answered settled it: no push is left to take.
                            ended.pop('push_deferred', None)
                            ended.pop('push_holder', None)
                            # Status shows why a push that will not be retried
                            # failed, not only its state (a held end is retried).
                            if failure is not None and delivery in ('unavailable', 'unconfirmed'):
                                ended['notification_error'] = failure
                        break
            control._delivering.discard(identity)
            # The parent may have started or ended while this one waited.
            if delivery == 'held' and parent is not None:
                control._flush_children(parent)
        # A child's end may be held for this very stop: this parent is next in line.
        if outcome == 'completed':
            control._flush_children(self._agent)

    def _apply(self, change: Callable[[dict, dict], None]) -> None:
        """Apply ``change`` only while this execution is still the running one."""
        with self._control._locked(self._agent) as record:
            current = _running(record)
            if current is not None and current["id"] == self._execution:
                change(record, current)


def _reply_key(request: Mapping[str, Any]) -> str:
    """Identify one native request by its token, else by its native request ID."""
    return request.get("request_token") or json.dumps(request.get("request_id"))


def _request_message(details: Mapping[str, Any]) -> str:
    """Name a native request without its input, which may hold credentials."""
    method = details.get("method") if isinstance(details.get("method"), str) else "a native request"
    params = details.get("params")
    tool = params.get("tool_name") or params.get("tool") if isinstance(params, Mapping) else None
    named = f"{method} for {tool}" if isinstance(tool, str) and tool else method
    return (f"Permission request {named} waits for your reply. Read it with requests "
            "and answer once with reply.")


def _push_error(error: Exception) -> dict[str, str]:
    """Name why a receiver's push raised: the error's ``code`` (else its type) and its text."""
    return {"code": str(getattr(error, "code", None) or type(error).__name__),
            "message": str(error) or type(error).__name__}


def _delivery(accepted: object) -> str:
    """Name what a parent's receiver did with a notice under ``hold_notices``."""
    return "delivered" if accepted is True else "unconfirmed" if accepted == "unconfirmed" else "held"


def _unanswered(current: Mapping[str, Any]) -> int:
    """Count retained native requests of an execution that have no reply yet.

    ponytail: a request the Runtime cancels by itself stays counted until the
    execution ends; no cancellation fact is reported to the core yet.
    """
    return sum(_reply_key(request) not in current["replies"] for request in current["requests"])


def _unconfirmed(execution: Mapping[str, Any]) -> bool:
    """Whether an ended execution's end is neither native nor confirmed later."""
    return (execution["state"] == "ended" and execution.get("terminal_confirmed") is False
            and "termination_confirmation" not in execution)


def _running(record: Mapping[str, Any]) -> dict | None:
    """Return the record's running execution, or ``None`` in standby."""
    executions = record["executions"]
    if executions and executions[-1]["state"] == "running":
        return executions[-1]
    return None


class AgentControl:
    """The Task-free ``subagents`` backend over one tool data root.

    Parameters
    ----------
    root
        Data root chosen by the caller; created on first use.
    drivers
        Runtime name to the driver that executes it. A Runtime without a
        driver is rejected at ``create``.
    roots
        Optional host policy for callers without an Agent reference:
        ``roots.owns(caller, creator)`` says whether a root created by
        ``creator`` belongs to the verified ``caller`` (for example a later
        Session continuing the same project Main), and
        ``roots.require_control(caller)`` raises :class:`AgentsError` when that
        caller may view but not control. Without it a root caller sees only
        roots it created with the same host and Session.
    request_notices
        Whether a child's permission request (native or ``ask_parent``) also
        notifies its parent once (event ``request``). ``"decisions"`` notifies
        only for ``ask_parent``. Off by default, so existing hosts see only ends.
    hold_notices
        Whether a notice its parent cannot receive now is kept durably
        (``held``) and delivered when that parent next runs, including across
        host processes. Off by default: records and behaviour stay as they were.
    session_reads
        Optional host policy for ``session_read``: ``session_reads(caller,
        header)`` returns whether the verified ``caller`` may read the archived
        Session with ``header``, and raises :class:`AgentsError`
        ``authority-denied`` for a caller it does not recognize. It is called
        first with ``header`` ``None``, before any lookup, so the caller is
        checked first. Without it a caller reads its own Session and those of
        its ancestors and descendants (:meth:`may_read`).
    """

    def __init__(
        self, root: Path, drivers: Mapping[str, RuntimeDriver], *,
        event_receiver: Callable[[dict], bool] | None = None,
        roots: Any = None,
        request_notices: bool | str = False,
        hold_notices: bool = False,
        session_reads: Callable[[Caller, dict | None], bool] | None = None,
    ) -> None:
        """Bind the data root and the available Runtime drivers."""
        # How long a send refused at a turn end waits for that end (546).
        self.input_closed_wait_seconds = INPUT_CLOSED_WAIT_SECONDS
        self.root    = Path(root)
        self.drivers = dict(drivers)
        self._held   = threading.local()
        # Reconciled ends this thread claimed, delivered once its last record lock is released.
        self._lost   = threading.local()
        self.event_receiver = event_receiver
        self.roots   = roots
        self.request_notices = request_notices
        self.hold_notices = hold_notices
        self.session_reads = session_reads or self.may_read
        self._receivers: dict[str, tuple[str, Callable[[dict], bool]]] = {}
        # Notices a receiver in this process is handling now, by notice_id.
        self._delivering: set[str] = set()
        # True once this host is shutting down: nothing more is delivered.
        self._closing = False
        # Each Agent's latest interrupt_owned attempt, which may still be blocked.
        self._interrupting: dict[str, threading.Thread] = {}
        # Parents with a flush running; True asks that flush to look again.
        self._flushing: dict[str, bool] = {}
        self._flushing_lock = threading.Lock()

    # -- Backend --------------------------------------------------------

    def operate(self, action: str, arguments: Mapping[str, Any], binding: Binding) -> Outcome:
        """Perform one validated ``subagents`` action for the bound caller."""
        if action == "create":
            return self.create(arguments["runtime"], arguments["instruction"],
                               binding, name=arguments.get("name"),
                               configuration=arguments.get("configuration"),
                               preset=arguments.get("preset"), model=arguments.get("model"),
                               reasoning_effort=arguments.get("reasoning_effort"),
                               provider=arguments.get("provider"),
                               extra_fields=arguments.get("extra_fields"),
                               workspace=arguments.get("workspace"),
                               tools=arguments.get("tools"),
                               disallowed_tools=arguments.get("disallowed_tools"))
        if action == "ask_parent":
            return self.ask_parent(binding.caller, arguments["kind"], arguments["question"],
                                   arguments["timeout_seconds"])
        if action == "status" and "agent" not in arguments:
            return Outcome({"agents": self.hierarchy(binding.caller)})
        if action == "models":
            return self.models(arguments["runtime"], binding, provider=arguments.get("provider"))
        if action == "session_read":
            return self.session_read(arguments, binding.caller)
        try:
            return self._operate_agent(action, arguments, binding)
        except AgentsError as error:
            if error.code != "not-found":
                raise
            raise AgentsError("not-found", error.message + " " + self.reference_hint(
                arguments["agent"], binding.caller)) from None

    def _operate_agent(self, action: str, arguments: Mapping[str, Any], binding: Binding) -> Outcome:
        """Perform one action on the Agent ``arguments`` names."""
        agent = arguments["agent"]
        if action == "status":
            return self._outcome(self._authorized(agent, binding.caller))
        if action == "send":
            if arguments.get("reports_only") is True:
                # This backend cannot keep an Agent to results it already holds.
                raise unavailable("reports_only", "this backend cannot deliver a message without starting new work")
            return self.send(agent, arguments["message"], binding)
        if action == "resume":
            return self.resume(agent, binding, arguments.get("message"))
        if action == "wait":
            return self.wait(agent, binding.caller, arguments["timeout_seconds"])
        if action == "interrupt":
            # In standby the public stop confirms an end that was never
            # confirmed, as confirm_ended describes; otherwise it interrupts.
            with self._locked(agent) as record:
                if _running(record) is None and any(map(_unconfirmed, record["executions"])):
                    return self._confirm_ended(record, binding.caller)
            return self.interrupt(agent, binding.caller)
        if action == "requests":
            return self.requests(agent, binding.caller, arguments.get("execution"))
        if action == "reply":
            return self.reply(agent, binding.caller, arguments["request"], arguments["response"])
        if action == "retire":
            return self.retire(agent, binding.caller)
        raise AgentsError("invalid-input", f"request.action: {action} is not supported")

    # -- Actions ----------------------------------------------------------

    def create(
        self,
        runtime: str,
        instruction: str,
        binding: Binding,
        *,
        name: str | None = None,
        configuration: str | None = None,
        preset: str | None = None,
        model: str | None = None,
        reasoning_effort: str | None = None,
        extra_fields: Mapping[str, Any] | None = None,
        workspace: str | None = None,
        tools: list[str] | None = None,
        disallowed_tools: list[str] | None = None,
        provider: str | None = None,
    ) -> Outcome:
        """Register a new Agent under the caller and start its first execution.

        ``tools`` (the available set) and ``disallowed_tools`` (551) are
        combined with the preset's by :func:`tool_selection` and passed to the
        driver as ``prepare(tools=)``; omitted, the child keeps the host's own
        tool settings. A driver that cannot apply them refuses the create.

        Returns once the driver has started native work; it never waits for
        the Agent's result. ``preset``, ``model``, ``reasoning_effort`` and
        ``provider`` are resolved by :meth:`select`. ``extra_fields`` is a normalized Session
        header container keyed by namespace (``{"<namespace>": <JSON>}``); it
        is kept with the Agent and written when its Session is first archived.
        ``workspace`` (layer 1) must lie inside the calling Agent's own
        workspace, which a child without one inherits; the driver checks it
        against the host's cwd as ``prepare(workspace=)``.
        """
        if extra_fields is not None:
            from graftling.sessions.protocol import validate_extra_fields

            try:
                validate_extra_fields(extra_fields)
            except ValueError:
                raise AgentsError("invalid-input", "request.extra_fields: expected an object keyed by "
                                                   "nonempty namespace names with JSON values") from None
        driver = self.drivers.get(runtime)
        if driver is None:
            raise AgentsError("unsupported-runtime", f"No driver is available for Runtime {runtime!r}.")
        # A driver refuses here a child this platform cannot run, before selection or launch (648).
        if hasattr(driver, "require_platform"):
            driver.require_platform()
        caller   = binding.caller
        self._require_root_control(caller)
        selection = self.select(runtime, preset=preset, model=model, reasoning_effort=reasoning_effort,
                                provider=provider)
        options: dict[str, Any] = {}
        if configuration is not None:
            options["configuration"] = configuration
        if selection is not None:
            if not _accepts(driver.prepare, "selection"):
                raise AgentsError("invalid-config", f"This host's {runtime} driver cannot run a selected "
                                                    "connection, preset, model or reasoning effort.")
            options["selection"] = selection
        inherited = (self._load(caller.agent) or {}).get("workspace") if caller.agent else None
        if workspace is not None and inherited is not None:
            workspace = str(within_workspace(workspace, inherited))
        workspace = workspace if workspace is not None else inherited
        if workspace is not None:
            # A driver that cannot narrow the cwd must not run the child wider.
            if not _accepts(driver.prepare, "workspace"):
                raise unavailable("create", f"this host's {runtime} driver cannot assign a workspace")
            options["workspace"] = Path(workspace)
        chosen_tools = tool_selection(self._preset_tools(preset), tools, disallowed_tools)
        if chosen_tools is not None:
            # A driver that cannot apply them must not run the child with other tools.
            if not _accepts(driver.prepare, "tools"):
                raise unavailable("create", f"this host's {runtime} driver cannot set a child's tools")
            options["tools"] = chosen_tools
        review = (selection or {}).get("review")
        if review is not None:
            if getattr(driver, "supports_review", False) is not True:
                raise AgentsError("invalid-config", f"The review plugin is not available for Runtime {runtime!r} "
                                                    f"in this host, so connection {selection['connection']!r} "
                                                    "cannot run unreviewed.")
            check_reviewer(review)
        # Keep the original call shape for drivers whose users select defaults.
        settings = dict(driver.prepare(runtime, caller, **options))
        # What a driver-resolved configuration chose; recorded, never launched.
        applied = settings.pop("applied", None) or {}
        # Only the user's file declares this; no create argument can ask for a key.
        passed = self._pass_env(selection)
        if passed:
            settings = {**settings, "pass_env": passed}
        json.dumps(settings)
        self._require_held_key(caller, runtime, settings)

        agent  = "agent-" + uuid.uuid4().hex
        record = {
            "agent":      agent,
            "name":       name or agent,
            "runtime":    runtime,
            "host":       caller.host,
            "parent":     caller.agent,
            "creator":    _scope(caller),
            "session":    None,
            "sessions":   [],
            "settings":   settings,
            "selection":  {**{name: (selection or {}).get(name) for name in
                              ("preset", "connection", "model", "reasoning_effort")},
                           "review": review["name"] if review is not None else None,
                           "configuration": applied.get("configuration"),
                           **({"tools": chosen_tools} if chosen_tools is not None else {})},
            "workspace":  str(Path(workspace).resolve()) if workspace is not None else None,
            "created_at": _now(),
            "retired_at": None,
            "executions": [],
        }
        # An explicit config.yml selection always wins over the driver's.
        for name in ("model", "reasoning_effort"):
            if record["selection"][name] is None:
                record["selection"][name] = applied.get(name)
        if extra_fields is not None:
            record["extra_fields"] = json.loads(json.dumps(extra_fields))
        with self._locked(agent, record) as current:
            run = self._begin(current, "create", instruction, binding)
        return self._launch(run)

    def select(
        self,
        runtime: str,
        *,
        preset: str | None = None,
        model: str | None = None,
        reasoning_effort: str | None = None,
        provider: str | None = None,
    ) -> dict | None:
        """Resolve ``create``'s choices against ``config.yml``; never substitute.

        ``runtime`` is always given. A preset must use that Runtime; it fills
        ``model`` and ``reasoning_effort`` when they are omitted, and an
        explicit value that differs from the preset's is an error. The
        connection is the preset's, else the only one declared for the
        Runtime; several without a preset are ambiguous. A ``provider`` (609)
        narrows that choice to the Runtime's connections declaring exactly
        this ``provider``: one is selected, several are ambiguous, none is
        ``invalid-provider``, so a request never reaches a key or endpoint
        the file does not declare. With a preset, its connection must declare
        that provider, else ``invalid-provider``. A ``model`` must be
        a candidate ``id`` from :func:`graftling.models.discover_models` (the
        connection's declared ``models``, else the native catalog); a model
        that cannot be verified is an error.
        A ``reasoning_effort`` must be among the model's ``supported_efforts``
        when those are known; otherwise the driver checks it natively.

        Returns ``None`` when nothing is selected (no preset, model, effort or
        declared connection for the Runtime), else ``{"preset", "connection"
        (its name), "model", "reasoning_effort", "provider", "settings" (the
        declared connection entry or None), "review" (the reviewer entry the
        connection names, or None)}``, plus ``"expected_model"`` (the full id
        the native catalog resolves ``model`` to) when ``model`` is an alias
        such as Claude's ``haiku`` (574).
        """
        try:
            declared = read_connections(self.root)
        except ValueError as error:
            raise AgentsError("invalid-config", str(error)) from None
        connections = declared["connections"]
        source      = self.root / CONFIG_FILE
        chosen      = {"model": model, "reasoning_effort": reasoning_effort}
        connection  = None
        if preset is not None:
            entry = declared["presets"].get(preset)
            if entry is None:
                raise AgentsError("invalid-preset", f"Preset {preset!r} is not declared in {source}; "
                                                    f"declared: {sorted(declared['presets']) or 'none'}.")
            connection = entry.get("connection")
            uses = connections[connection]["runtime"] if connection else entry["runtime"]
            if uses != runtime:
                raise AgentsError("invalid-preset", f"Preset {preset!r} uses Runtime {uses!r}, "
                                                    f"not the requested {runtime!r}.")
            declares = connections[connection].get("provider") if connection else None
            if connection and provider is not None and provider != declares:
                raise AgentsError("invalid-provider", f"provider {provider!r} contradicts preset {preset!r}, "
                                                      f"whose connection {connection!r} declares "
                                                      f"{declares!r}.")
            for field in chosen:
                given, configured = chosen[field], entry.get(field)
                if given is not None and configured is not None and given != configured:
                    raise AgentsError("invalid-" + field.replace("_", "-"),
                                      f"{field} {given!r} contradicts preset {preset!r}, "
                                      f"which sets {configured!r}.")
                chosen[field] = configured if given is None else given
        if connection is None:
            matches = _with_provider(connections, runtime, provider, source)
            if len(matches) > 1:
                raise AgentsError("ambiguous-connection",
                                  f"{source} declares several {runtime} connections {matches}; "
                                  "select one with a preset.")
            connection = matches[0] if matches else None
        settings = connections[connection] if connection else None
        if preset is None and settings is None and model is None and reasoning_effort is None:
            return None

        driver = self.drivers[runtime]
        if settings is not None and hasattr(driver, "require_available"):
            driver.require_available(settings)
        provider = (settings or {}).get("provider")
        alias    = {}
        if chosen["model"] is not None:
            candidate = self._candidate(runtime, settings, chosen["model"])
            provider  = provider or candidate.get("provider")
            if candidate.get("resolved_model") not in (None, chosen["model"]):
                # The native catalog resolves this alias at start; the driver accepts exactly that id (574).
                alias = {"expected_model": candidate["resolved_model"]}
            supported = candidate.get("supported_efforts")
            effort    = chosen["reasoning_effort"]
            if effort is not None and supported is not None and effort not in supported:
                raise AgentsError("invalid-reasoning-effort",
                                  f"Model {chosen['model']!r} supports reasoning_effort {supported}, "
                                  f"not {effort!r}.")
        review = declared.get("reviewers", {}).get((settings or {}).get("review"))
        return {"preset": preset, "connection": connection, "provider": provider,
                "settings": deepcopy(settings), "review": deepcopy(review), **chosen, **alias}

    def models(self, runtime: str, binding: Binding, *, provider: str | None = None) -> Outcome:
        """List a Runtime's declared connections, their providers and models; read only (609).

        The caller passes the same root control check as ``create``, whose
        choices this lists. Each connection of ``runtime`` in ``config.yml``
        (only those declaring ``provider`` when it is given, else
        ``invalid-provider`` as at ``create``) is queried with
        :func:`graftling.models.discover_models`; with none declared, the
        Runtime's native default login is listed as ``connection: null``.
        Nothing is started and no key value is read into the result: only
        the ``api_key_env`` name is shown.

        Returns
        -------
        Outcome
            ``{"runtime", "connections": [{"connection", "provider",
            "base_url"?, "api_key_env"?, "status", "message", "groups":
            [{"provider", "models": [{"id", "alias", "supported_efforts",
            "resolved_model"?}]}]}]}``.
        """
        if runtime not in self.drivers:
            raise AgentsError("unsupported-runtime", f"No driver is available for Runtime {runtime!r}.")
        self._require_root_control(binding.caller)
        try:
            connections = read_connections(self.root)["connections"]
        except ValueError as error:
            raise AgentsError("invalid-config", str(error)) from None

        names    = _with_provider(connections, runtime, provider, self.root / CONFIG_FILE)
        settings = [connections[name] for name in names] or [{"runtime": runtime}]
        listed   = []
        for entry in settings:
            try:
                found = _discover_models(_for_discovery(entry, self.drivers[runtime]))
            except ValueError as error:
                # A connection discovery refuses (608: a DSH provider it cannot route) is
                # reported as create reports it from the driver's require_available.
                raise AgentsError("invalid-config", f"Connection {entry.get('name', '')!r}: {error}") from None
            groups = [{"provider": group["provider"],
                       "models": [{name: value for name, value in model.items() if name != "provider"}
                                  for model in group["models"]]}
                      for group in found["groups"]]
            listed.append({"connection": entry.get("name"), "provider": entry.get("provider"),
                           **{name: entry[name] for name in ("base_url", "api_key_env") if name in entry},
                           "status": found["status"], "message": found["message"], "groups": groups})
        return Outcome({"runtime": runtime, "connections": listed})

    def _require_held_key(self, caller: Caller, runtime: str, settings: Mapping[str, Any]) -> None:
        """Refuse a child Agent's create whose new Agent names a key the child does not hold.

        The owner runs a child's create and holds more keys than the child, so without
        this a child could start a grandchild on a key it was never given. A host or Task
        member caller has no record here and is not checked.
        """
        parent = self._load(caller.agent) if caller.agent else None
        needed = _named_key(runtime, settings)
        if parent is None or needed is None or needed in _held_keys(parent):
            return
        raise AgentsError(
            "authority-denied",
            f"Agent {caller.agent} does not hold {needed}, the key this new {runtime} Agent's connection "
            f"uses, so it cannot start that Agent. A child Agent receives only its own connection's key. "
            f"To allow it, add {needed} to pass_env of {caller.agent}'s connection in your own "
            f"configuration; a create argument cannot name a key.",
        )

    def _preset_tools(self, preset: str | None) -> dict | None:
        """Return the named preset's declared tool choices, if any (551)."""
        if preset is None:
            return None
        try:
            entry = read_connections(self.root)["presets"].get(preset) or {}
        except ValueError as error:
            raise AgentsError("invalid-config", str(error)) from None
        return {name: entry[name] for name in ("tools", "disallowed_tools") if name in entry}

    def _pass_env(self, selection: Mapping[str, Any] | None) -> list[str]:
        """Return the declared names: the selected connection's, else the file's default."""
        settings = (selection or {}).get("settings")
        if settings is not None:
            return list(settings.get("pass_env", ()))
        try:
            return list(read_connections(self.root).get("pass_env", ()))
        except ValueError as error:
            raise AgentsError("invalid-config", str(error)) from None

    def _candidate(self, runtime: str, settings: Mapping[str, Any] | None, model: str) -> dict:
        """Return the one candidate whose ``id`` is ``model``, or raise ``invalid-model``."""
        settings = settings or {"runtime": runtime}
        where    = f"connection {settings['name']!r}" if "name" in settings else f"the native {runtime} login"
        found    = _discover_models(_for_discovery(settings, self.drivers.get(runtime)))
        if found.get("status") != "available":
            raise AgentsError("invalid-model",
                              f"Model {model!r} cannot be verified for {where}: {found.get('message')} "
                              f"Declare the connection's models in {self.root / CONFIG_FILE} to choose "
                              "without discovery.")
        matches = [item for item in found["models"] if item["id"] == model]
        if not matches:
            # The full id a native catalog entry resolves to, e.g. claude-haiku-5-5 for haiku (574).
            # Claude must then report exactly this id: the candidate keeps it as its own resolution.
            matches = [{**item, "id": model, "resolved_model": model}
                       for item in found["models"] if item.get("resolved_model") == model]
        if not matches:
            rule = (" A full id is also accepted when the native catalog resolves a listed entry to it."
                    if runtime == "claude" and settings.get("models") is None else "")
            raise AgentsError("invalid-model", f"Model {model!r} is not a candidate of {where}; candidates: "
                                               f"{sorted({item['id'] for item in found['models']}) or 'none'}."
                                               f"{rule} "
                                               f"If it serves this model, list the id under `models` of a {runtime} "
                                               f"connection in {self.root / CONFIG_FILE}.")
        if len({item.get("provider") for item in matches}) > 1:
            raise AgentsError("invalid-model", f"Model {model!r} is offered by several providers of {where}; "
                                               "set the connection's provider.")
        return matches[0]

    def require_connections(self) -> None:
        """Check, at host start, every connection ``config.yml`` declares.

        A declared Runtime without a registered driver is ``unsupported-runtime``;
        a driver's ``require_available`` raises ``runtime-unavailable`` when
        that Runtime is not installed or not logged in on this machine.
        """
        try:
            connections = read_connections(self.root)["connections"]
        except ValueError as error:
            raise AgentsError("invalid-config", str(error)) from None
        for name, settings in connections.items():
            driver = self.drivers.get(settings["runtime"])
            if driver is None:
                raise AgentsError("unsupported-runtime", f"Connection {name!r} uses Runtime "
                                                         f"{settings['runtime']!r}, which this host has no driver for.")
            if hasattr(driver, "require_available"):
                driver.require_available(settings)

    def send(self, agent: str, message: str, binding: Binding) -> Outcome:
        """Deliver to the running execution, or continue the Session in standby.

        A Runtime that already closed input at its turn end but has not
        reported the end yet refuses with ``runtime-input-closed`` (546). The
        message then waits, at most ``input_closed_wait_seconds``, for that end
        and goes to the next execution of the same Session; the result's
        ``delivery`` says so (``next-execution``, ``closed_execution``,
        ``execution``). The refused receipt on the closed execution records the
        same.
        """
        run = None
        with self._locked(agent) as record:
            self._require_control(record, binding.caller)
            current = _running(record)
            if current is None:
                run = self._begin(record, "send", message, binding)
            else:
                try:
                    return self._deliver(record, current, message)
                except AgentsError as error:
                    # Wait only with nothing unanswered, no stop requested, and a
                    # finishing fact that is not explicitly False: a Runtime that
                    # reports it (graftling drivers) says False while its turn still
                    # runs; a host that drops it (GraphTraj's AdapterDriver) leaves
                    # it unknown. Any other refusal stays prompt.
                    if (error.code != "runtime-input-closed" or current.get("stop_requested_at") is not None
                            or getattr(error, "finishing", None) is False or _unanswered(current)):
                        raise
                    closed, refusal = current["id"], error
        if run is None:
            return self._send_after_close(agent, message, binding, closed, refusal)
        return self._launch(run)

    def _send_after_close(self, agent: str, message: str, binding: Binding,
                          closed: str, refusal: AgentsError) -> Outcome:
        """Send once the execution that closed input has ended; never into that one again."""
        deadline = time.monotonic() + self.input_closed_wait_seconds
        while True:
            with self._locked(agent) as record:
                current = _running(record)
                if current is None or current["id"] != closed:
                    break
            if time.monotonic() >= deadline:
                raise AgentsError(refusal.code, f"{refusal.message} It is still finishing; "
                                                "send again once it is in standby.")
            pause(WAIT_INTERVAL_SECONDS)
        outcome = self.send(agent, message, binding)
        with self._locked(agent) as record:
            ended = next(item for item in record["executions"] if item["id"] == closed)
            receipt = next(item for item in reversed(ended["inputs"])
                           if item.get("error", {}).get("code") == refusal.code)
            receipt.update(delivery="next-execution", execution=outcome.execution)
            delivery = {"at": receipt["at"], "delivery": "next-execution", "closed_execution": closed,
                        "execution": outcome.execution}
            if "delivery" in outcome.result:  # it entered an execution another caller started meanwhile
                delivery["receipt"] = outcome.result["delivery"]
        return replace(outcome, result={**outcome.result, "delivery": delivery})

    def _deliver(self, record: dict, current: dict, message: str) -> Outcome:
        """Send input into the running execution under the held lock.

        A rejection keeps its receipt and is raised; an unknown result keeps
        its receipt and is never resent.
        """
        if current.get("stop_requested_at") is not None:
            raise AgentsError("stopping", "The Agent is stopping; wait for standby, then send again.")
        if not current["started"]:
            raise AgentsError("starting", "The execution is still starting; send again once it runs.")
        self._require_owner(current)

        receipt = {"at": _now(), "delivery": "submitted"}
        try:
            self._driver(record).deliver(self._run(record, current, message, None), message)
        except AgentsError as error:
            receipt.update(delivery="rejected", error={"code": error.code, "message": error.message})
            current["inputs"].append(receipt)
            raise
        except Exception as error:
            receipt.update(delivery="unknown", error={"code": "delivery-unknown", "message": str(error)})
            current["inputs"].append(receipt)
            return self._outcome(record, failed=True, result={"delivery": receipt})
        current["inputs"].append(receipt)
        return self._outcome(record, result={"delivery": receipt})

    def resume(self, agent: str, binding: Binding, message: str | None = None) -> Outcome:
        """Continue the retained Session; an active Agent keeps its execution."""
        with self._locked(agent) as record:
            self._require_control(record, binding.caller)
            if _running(record) is not None:
                return self._outcome(record, result={"resumed": False, "reason": "already-active"})
            if message is None:
                raise AgentsError("invalid-input", "request.message: required to resume a standby Agent")
            run = self._begin(record, "resume", message, binding)
        return self._launch(run)

    def interrupt(self, agent: str, caller: Caller) -> Outcome:
        """Request a native stop; the Agent enters standby once it ends."""
        with self._locked(agent) as record:
            self._require_control(record, caller)
            current = _running(record)
            if current is None:
                return self._outcome(record, result={"interrupt": "not-running"})
            if current.get("stop_requested_at") is not None:
                return self._outcome(record, result={"interrupt": "already-requested"})
            if not current["started"]:
                raise AgentsError("starting", "The execution is still starting; interrupt once it runs.")
            self._require_owner(current)
            scheduled = self._driver(record).interrupt(self._run(record, current, "", None))
            current.update(stop_requested_at=_now(), stop_scheduled=bool(scheduled))
            return self._outcome(record, result={"interrupt": "requested", "scheduled": bool(scheduled)})

    def wait(self, agent: str, caller: Caller, timeout_seconds: float) -> Outcome:
        """Wait at most ``timeout_seconds`` for standby or an unanswered request.

        An Agent waiting for a native approval does not reach standby by
        itself, so a retained unanswered request also ends the wait; the
        document then carries ``pending_requests``.

        The Agent's parent waiting on a running execution is recorded on it
        (``waiters``). An end that would be pushed to that parent while it
        waits is reserved for this wait instead (``waiting``), and this wait
        settles it ``delivered`` under the same lock it returns from, so the
        parent receives the reply once, in this result, not also as a notice
        (477). A wait that leaves without taking its reservation releases it
        to the ordinary push.
        """
        deadline = time.monotonic() + timeout_seconds
        token = uuid.uuid4().hex
        try:
            while True:
                with self._locked(agent) as record:
                    self._require_view(record, caller)
                    current = _running(record)
                    if current is None or _unanswered(current):
                        for execution in record["executions"]:
                            if token in (execution.get("waiters") or {}) and execution.get("notification") == "waiting":
                                execution["notification"] = "delivered"
                                del execution["waiters"]
                            elif (caller.agent == record["parent"] and execution.get("push_deferred")
                                  and execution.get("notification") in ("pending", "queueing")):
                                # A push its receiver deferred has not been sent: this wait takes it.
                                execution["notification"] = "delivered"
                                del execution["push_deferred"]
                                execution.pop("push_holder", None)
                        return self._outcome(record, result={"timed_out": False})
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        # Leave in the same write that decides the timeout: an end
                        # arriving before _release_wait would otherwise be reserved
                        # for this gone wait and released to an immediate push (487).
                        waiters = current.get("waiters") or {}
                        if waiters.pop(token, None) is not None and not waiters:
                            current.pop("waiters", None)
                        return self._outcome(record, result={"timed_out": True})
                    if caller.agent == record["parent"]:
                        current.setdefault("waiters", {})[token] = os.getpid()
                pause(min(WAIT_INTERVAL_SECONDS, remaining))
        finally:
            self._release_wait(agent, token)

    def push_deferred(self, notice: Mapping[str, Any]) -> bool:
        """Whether an end is still unsent and untaken (``push_deferred``), so its parent's wait may take it.

        ``finished`` writes ``push_deferred`` with the end. A receiver whose
        function carries ``defers_push = True`` may wait before sending
        (GraphTraj holds a running Task member's child end until the member's
        turn ends); it polls this and calls :meth:`take_push` right before it
        sends (477).
        """
        record = self._load(notice["agent"]) or {"executions": []}
        execution = next((item for item in record["executions"] if item["id"] == notice["execution"]), {})
        return bool(execution.get("push_deferred"))

    def finish_push(self, notice: Mapping[str, Any], delivery: str) -> None:
        """Record what a deferring receiver's own send did (``delivered``, ``unavailable``...), as ``finished`` would."""
        try:
            with self._locked(notice["agent"]) as record:
                for execution in record["executions"]:
                    if execution["id"] == notice["execution"] and execution.get("notification") in ("pending", "queueing"):
                        execution["notification"] = delivery
        except AgentsError:
            pass

    def take_push(self, notice: Mapping[str, Any]) -> bool:
        """Claim an end for sending under the record lock; ``False`` only when the parent's wait took it."""
        try:
            with self._locked(notice["agent"]) as record:
                execution = next((item for item in record["executions"] if item["id"] == notice["execution"]), None)
                if execution is not None:
                    execution.pop("push_holder", None)
                if execution is None or not execution.pop("push_deferred", False):
                    return execution is None or execution.get("notification") != "delivered"
                return execution.get("notification") in ("pending", "queueing")
        except AgentsError:
            return True  # no record to take it from: nothing took it either

    def _release_wait(self, agent: str, token: str) -> None:
        """Drop one wait's mark; an end still reserved only for it goes to the ordinary push."""
        released = False
        try:
            with self._locked(agent) as record:
                for execution in record["executions"]:
                    waiters = execution.get("waiters") or {}
                    if waiters.pop(token, None) is None:
                        continue
                    if not waiters:
                        execution.pop("waiters", None)
                    if execution.get("notification") == "waiting" and not _waited(execution):
                        _release_reserved(execution)
                        released = True
                parent = record["parent"]
        except AgentsError:
            return
        if released and parent is not None:
            self._flush_children(parent)

    def requests(self, agent: str, caller: Caller, execution: str | None = None) -> Outcome:
        """Return the running execution's pending native requests."""
        with self._locked(agent) as record:
            self._require_control(record, caller)
            current = self._require_execution(record, execution)
            documents = [{**request, "execution": current["id"]} for request in self._pending(record, current)]
            return self._outcome(record, result={"requests": documents})

    def _pending(self, record: dict, current: dict) -> list[dict]:
        """Return the Runtime's pending requests, then the child's own unanswered ones."""
        native = self._driver(record).requests(self._run(record, current, "", None))
        own = [request for request in current["requests"] if request.get("method") == DECISION_METHOD
               and _reply_key(request) not in current["replies"]]
        return [*native, *own]

    def reply(
        self,
        agent: str,
        caller: Caller,
        request: Mapping[str, Any],
        response: Mapping[str, Any],
    ) -> Outcome:
        """Answer one pending request once; a repeat returns the first receipt.

        The reply is checked against the request as the Runtime (or the child)
        reported it, not the caller's copy: :func:`graftling.approval.check_reply`
        refuses an approval granting more than asked before any driver sees
        it. A child's decision request is answered here and never reaches the
        driver.
        """
        with self._locked(agent) as record:
            self._require_control(record, caller)
            current = self._require_execution(record, request.get("execution"))
            key = _reply_key(request)
            if key in current["replies"]:
                return self._outcome(record, result={**current["replies"][key], "duplicate": True})
            reported = next((item for item in self._pending(record, current) if _reply_key(item) == key), None)
            if reported is None:
                raise AgentsError("invalid-input", "request.request: no such request is pending")
            check_reply(reported, response)
            if reported.get("method") == DECISION_METHOD:
                receipt = {"request_id": None, "reply_status": "answered", "answer": response["answer"]}
            else:
                native = {name: value for name, value in request.items() if name != "execution"}
                receipt = self._driver(record).reply(self._run(record, current, "", None), native, response)
            current["replies"][key] = {"at": _now(), **receipt}
            return self._outcome(record, result=current["replies"][key])

    def _request_notice(self, record: dict, current: dict,
                        details: Mapping[str, Any]) -> tuple[Callable[[dict], bool], dict] | None:
        """Build the parent's one ``request`` notice, if this host wants them.

        Under ``hold_notices`` the notice is durably ``held`` before any
        receiver sees it, and stays so when none can take it now.
        """
        native = self._receivers.get(record["parent"])
        receiver = native[1] if native is not None else self.event_receiver
        wanted = self.request_notices is True or (self.request_notices == "decisions"
                                                  and details.get("method") == DECISION_METHOD)
        if self.hold_notices and wanted:
            current.setdefault("request_notices", {})[_reply_key(details)] = "held"
            if self._closing or (record["parent"] is not None and native is None):
                return None
        if not wanted or receiver is None:
            return None
        notice = {"parent": record["parent"], "agent": record["agent"],
                  "session": current["session"], "execution": current["id"],
                  "body": _request_message(details), "outcome": "request", "request": _reply_key(details)}
        if native is None:
            notice.update(creator=dict(record["creator"]), error=None)
        if self.hold_notices:
            self._delivering.add(notice_id(current["id"], "request", notice["request"]))
        return receiver, notice

    def _send_request_notice(self, notice: tuple[Callable[[dict], bool], dict] | None) -> None:
        """Deliver a built ``request`` notice with no Agent lock held.

        As for ends, no Agent lock spans the receiver's native I/O. A failed
        delivery leaves the request readable through status and requests;
        under ``hold_notices`` it also stays held for the parent's next run.
        """
        if notice is None:
            return
        receiver, document = notice
        try:
            accepted = receiver(document)
        except Exception:
            accepted = "unconfirmed" if document["parent"] is not None else "held"
        if not self.hold_notices:
            return
        delivery = _delivery(accepted)
        self.settle_notice(document, delivery)
        self._delivering.discard(notice_id(document["execution"], "request", document["request"]))
        if delivery == "held" and document["parent"] is not None:
            self._flush_children(document["parent"])

    def ask_parent(self, caller: Caller, kind: str, question: str, timeout_seconds: float) -> Outcome:
        """Ask the calling Agent's direct parent for a decision or resources.

        This is the permission-request kind of parent-child traffic, not a
        call for attention: the request is retained on the caller's running
        execution, so the parent's ``wait`` ends early, the document shows
        ``pending_requests``, and the parent answers once through ``reply``
        with ``{"answer": ...}``. Waits at most ``timeout_seconds``; without an
        answer the result is ``answer: null, timed_out: true``, which grants
        nothing. Asking the same ``kind`` and ``question`` again in the same
        execution continues waiting for (or returns) the same request. A new
        request also notifies the parent once under ``request_notices``.
        """
        if caller.agent is None:
            raise AgentsError("authority-denied", "Only a child Agent can ask its parent; this caller has none.")
        params = {"kind": kind, "question": question}
        notice = None
        with self._locked(caller.agent) as record:
            current = _running(record)
            if current is None:
                raise AgentsError("not-running", "Ask from a running execution of this Agent.")
            request = next((item for item in current["requests"] if item.get("method") == DECISION_METHOD
                            and item["params"] == params), None)
            if request is None:
                request = {"session": current["session"], "execution_id": current["id"], "request_id": None,
                           "request_token": uuid.uuid4().hex, "method": DECISION_METHOD, "params": params}
                current["requests"].append(request)
                notice = self._request_notice(record, current, request)
        self._send_request_notice(notice)
        deadline = time.monotonic() + timeout_seconds
        while True:
            with self._locked(caller.agent) as record:
                current = _running(record)
                if current is None or current["id"] != request["execution_id"]:
                    raise AgentsError("stale-execution", "The asking execution has ended; its request was withdrawn.")
                reply = current["replies"].get(request["request_token"])
                answer = reply.get("answer") if reply is not None else None
                if reply is not None or time.monotonic() >= deadline:
                    return self._outcome(record, result={"request": dict(request), "answer": answer,
                                                         "timed_out": reply is None})
            time.sleep(min(WAIT_INTERVAL_SECONDS, max(deadline - time.monotonic(), 0)))

    def retire(self, agent: str, caller: Caller) -> Outcome:
        """Hide a standby Agent from listings, clean up its native Session storage, and keep its archive."""
        with self._locked(agent) as record:
            self._require_view(record, caller)
            if record["retired_at"] is not None:
                return self._outcome(record, result={"retired": True, "duplicate": True})
            self._require_control(record, caller)
            if _running(record) is not None:
                raise AgentsError("active", "Interrupt the Agent and wait for standby before retiring it.")
            record["retired_at"] = _now()
            record["retired_by"] = _scope(caller)
            outcome = self._outcome(record, result={"retired": True})
            target = (record["runtime"], list(record["sessions"]), deepcopy(record["settings"]),
                      self.root / "native" / record["agent"])
        # Best-effort, idempotent native cleanup runs outside the lock and never fails retire.
        self._cleanup_retired_sessions(*target)
        return outcome

    def _cleanup_retired_sessions(
        self,
        runtime: str,
        sessions: list[str],
        settings: Mapping[str, Any],
        native_dir: Path,
    ) -> None:
        """Best-effort native Runtime session cleanup for a retired Agent; keeps Session v5 archives intact."""
        from graftling.models import RUNTIMES
        from graftling.native_cleanup import cleanup_native_session

        if runtime not in RUNTIMES or not sessions:
            return
        rollout_path: str | None = None
        session_record = native_dir / "session.yml"
        if session_record.is_file():
            try:
                import yaml

                parsed = yaml.safe_load(read_published(session_record))
                if isinstance(parsed, dict) and isinstance(parsed.get("rollout_path"), str):
                    rollout_path = parsed["rollout_path"]
            except Exception:  # noqa: BLE001 - best-effort lookup only
                pass

        adapter_req = settings.get("adapter_request") if isinstance(settings.get("adapter_request"), Mapping) else {}
        executable: str | None = None
        runtime_home: str | Path | None = None
        cwd: str | None = None
        session_file: str | Path | None = rollout_path
        conversation_endpoint: tuple[str, str] | None = None

        if runtime == "antigravity":
            from graftling.antigravity.acp import (
                DEFAULT_APP_DATA_DIR, _conversation_endpoint, _flag_value, app_data_path,
            )

            source = adapter_req or settings
            executable = source.get("executable") if isinstance(source.get("executable"), str) else None
            arguments = source.get("arguments") if isinstance(source.get("arguments"), (list, tuple)) else ()
            explicit_dir = _flag_value(arguments, ("--app-data-dir", "--app_data_dir"))
            gemini_dir = _flag_value(arguments, ("--gemini-dir", "--gemini_dir"))
            effective_dir = explicit_dir or DEFAULT_APP_DATA_DIR
            if effective_dir != DEFAULT_APP_DATA_DIR or gemini_dir is not None:
                runtime_home = app_data_path(effective_dir, gemini_dir)
            driver = self.drivers.get("antigravity")
            try:
                conversation_endpoint = _conversation_endpoint(getattr(driver, "conversation_service", None))
            except Exception:  # noqa: BLE001 - best-effort lookup only
                conversation_endpoint = None
        elif runtime == "codex":
            arguments = adapter_req.get("arguments")
            if isinstance(arguments, list) and arguments and isinstance(arguments[0], str):
                executable = arguments[0]
            connection = settings.get("connection") if isinstance(settings.get("connection"), Mapping) else {}
            runtime_home = connection.get("runtime_home") if isinstance(connection.get("runtime_home"), str) else None
            cwd = adapter_req.get("worktree_path") or settings.get("cwd")
        elif runtime == "claude":
            runtime_home = settings.get("runtime_home") if isinstance(settings.get("runtime_home"), str) else None
        elif runtime == "dsh":
            runtime_home = settings.get("runtime_home") if isinstance(settings.get("runtime_home"), str) else None
            native_dsh = (Path(settings["native_directory"]) / "dsh-native"
                          if isinstance(settings.get("native_directory"), str) else native_dir / "dsh-native")
            if native_dsh.exists():
                session_file = native_dsh
        elif runtime == "pi":
            source = adapter_req or settings
            runtime_home = source.get("agent_dir") if isinstance(source.get("agent_dir"), str) else None
            if session_file is None:
                default_pi = (Path(source["native_directory"]) / "session.jsonl"
                              if isinstance(source.get("native_directory"), str)
                              else native_dir / "trace.pi" / "session.jsonl")
                if default_pi.exists():
                    session_file = default_pi

        for session_id in sessions:
            if not isinstance(session_id, str) or not session_id:
                continue
            try:
                cleanup_native_session(
                    runtime,
                    session_id,
                    executable=executable,
                    runtime_home=runtime_home,
                    cwd=cwd if isinstance(cwd, str) else None,
                    session_file=session_file,
                    conversation_endpoint=conversation_endpoint,
                )
            except Exception:  # noqa: BLE001 - never fail retirement
                pass

    def session_read(self, arguments: Mapping[str, Any], caller: Caller) -> Outcome:
        """Read or search one archived Session the host's policy lets ``caller`` read.

        ``arguments`` names exactly one of ``agent`` (that Agent's current
        native Session) or ``session`` (an archive ID or native Session ID),
        plus the optional ``start``, ``stop``, ``content`` and ``search`` of
        :func:`graftling.sessions.read_events`. The result is redacted. The
        policy first sees the caller alone (``header`` ``None``), so an
        unrecognized caller is refused before any lookup. A Session that does
        not exist, cannot be opened or may not be read gives the same
        ``not-found``.
        """
        from graftling.sessions.reading import find_session, read_events

        self.session_reads(caller, None)
        agent = arguments.get("agent")
        reference = arguments.get("session")
        if agent is not None:
            record = self._load(agent)
            reference = record and (record["session"] or (record["sessions"] or [None])[-1])
        try:
            store = find_session(self.root, reference) if reference is not None else None
        except ValueError:
            store = None
        if store is None or not self.session_reads(caller, store.header):
            raise AgentsError("not-found", f"No archived Session {agent or reference!r} is readable by "
                              "you. Archives exist only while normalized Session saving is on.")
        try:
            document = read_events(store, start=arguments.get("start"), stop=arguments.get("stop"),
                                   content=arguments.get("content", "text"), search=arguments.get("search"))
        except ValueError as error:
            raise AgentsError("invalid-input", str(error)) from None
        return Outcome(document, agent=agent, session=document["session"])

    def may_read(self, caller: Caller, header: dict | None) -> bool:
        """Default ``session_reads``: the caller's own Session, its ancestors' and its descendants'.

        An Agent caller must have a record here, and a caller without an Agent
        reference must name its Session; anyone else is ``authority-denied``.
        A Session belongs to the Agent whose recorded native Sessions include
        it. A root caller's own Session is the one its host verified, and it is
        the top ancestor of the Agents it created.
        """
        own = self._load(caller.agent) if caller.agent is not None else None
        verified = own is not None if caller.agent is not None else caller.session is not None
        if not verified:
            raise AgentsError("authority-denied", "Reading a Session needs a caller this host verified.")
        if header is None:
            return False
        native = header.get("native") or {}
        # The root Session: the caller's own, or the one that created the caller's top ancestor.
        root = (caller.runtime, caller.session) if own is None else (None, self._top(own)["creator"].get("session"))
        if root[1] is not None and root[1] == native.get("sessionId") and root[0] in (None, native.get("runtime")):
            return True
        owner = self._session_owner(native)
        if owner is None:
            return False
        if self._can_view(owner, caller) or owner["agent"] == caller.agent:
            return True
        ancestors, current = set(), own
        while current is not None and current["parent"] is not None and current["parent"] not in ancestors:
            ancestors.add(current["parent"])
            current = self._load(current["parent"])
        return owner["agent"] in ancestors

    def _session_owner(self, native: Mapping[str, Any]) -> dict | None:
        """Return the Agent record that recorded the native Session ``native`` names."""
        for path in sorted((self.root / "control" / "agents").glob("*.json")):
            record = self._load(path.stem)
            if (record is not None and record["runtime"] == native.get("runtime")
                    and native.get("sessionId") in record["sessions"]):
                return record
        return None

    def registration(self, agent: str) -> dict | None:
        """Return who registered ``agent``: its ``host``, ``parent`` and driver ``settings``.

        A host uses this for an Agent it recorded, so it checks no caller.
        A missing or unreadable record gives ``None``.
        """
        try:
            record = self._load(agent)
        except (OSError, ValueError):
            return None
        if not isinstance(record, dict):
            return None
        settings = record.get("settings")
        return {"host": record.get("host"), "parent": record.get("parent"),
                "settings": settings if isinstance(settings, dict) else {}}

    def unconfirmed_ends(self, agent: str) -> list[str]:
        """Return the ended executions of ``agent`` whose end is still unconfirmed.

        This only reads; a host uses it to refuse a confirmation it may not make.
        """
        with self._locked(agent) as record:
            return [execution["id"] for execution in record["executions"] if _unconfirmed(execution)]

    def confirm_ended(self, agent: str, caller: Caller, *, by: Mapping[str, Any] | None = None) -> Outcome:
        """Confirm the unconfirmed ends of a standby Agent's executions.

        An execution can end without a native termination event, for example
        when :meth:`_reconcile` finds its owner gone (``terminal_confirmed``
        false). Only the Agent's direct parent, or a root caller for a root
        Agent under the host's control policy, may confirm it, and only after
        the recorded ``worker_pid`` and ``runtime_pid`` are rechecked as gone
        now. A running Agent, or an execution without both process facts,
        is refused and nothing is written. Retired history may be confirmed
        too, since nothing starts. The original end, including its
        ``terminal_confirmed`` false and error, is kept; the confirmation is
        appended to the execution as ``termination_confirmation``. An Agent
        without an unconfirmed end returns an empty ``termination_confirmed``.
        A host that has verified the real caller through its own direct-parent
        check passes that caller's identity as ``by``; the receipt records it.
        """
        with self._locked(agent) as record:
            if _running(record) is not None:
                raise AgentsError("active", "The Agent is running; interrupt it and wait for standby.")
            return self._confirm_ended(record, caller, by)

    def _confirm_ended(self, record: dict, caller: Caller, by: Mapping[str, Any] | None = None) -> Outcome:
        """Implement :meth:`confirm_ended` for a standby record under the held lock."""
        self._require_view(record, caller)
        self._require_root_control(caller)
        if record["parent"] != caller.agent:
            raise AgentsError("authority-denied", "Only the direct parent can confirm an Agent's ended execution.")

        pending = [execution for execution in record["executions"] if _unconfirmed(execution)]
        evidence = {}
        for execution in pending:
            process = execution.get("process", {})
            facts   = {name: process.get(name) for name in ("worker_pid", "runtime_pid")}
            # A missing fact cannot be rechecked, and a live process (or a
            # reused PID) may still run the native Session; both are refused.
            if not all(isinstance(pid, int) and not isinstance(pid, bool) and pid > 0
                       for pid in facts.values()):
                raise AgentsError("termination-unconfirmed",
                                  f"Execution {execution['id']} lacks a recorded worker or Runtime process; "
                                  "its end cannot be verified.")
            if any(_alive(pid) for pid in facts.values()) or _group_alive(process):
                raise AgentsError("termination-unconfirmed",
                                  f"A recorded process of execution {execution['id']} is still running.")
            evidence[execution["id"]] = {**facts, "worker_alive": False, "runtime_alive": False}

        for execution in pending:
            execution["termination_confirmation"] = {
                "at": _now(), "by": dict(by) if by is not None else _scope(caller), "terminal_confirmed": True,
                "evidence": evidence[execution["id"]],
            }
        return self._outcome(record, result={"interrupt": "stopped",
                                             "termination_confirmed": list(evidence)})

    def interrupt_owned(self) -> list[str]:
        """Request a stop of every execution this process owns; host shutdown only.

        A host that is exiting stops the native work it runs itself, whoever
        created the Agent. Executions owned by other processes are untouched.
        Returns the Agents whose execution this process still owns, so a later
        call that returns nothing confirms the stops. Each Agent is tried on its
        own daemon thread: an interrupt that fails or blocks stops neither the
        others nor this call, which returns within ``INTERRUPT_SECONDS``. That
        Agent stays in the list with no stop recorded, and a later call tries it
        again unless its earlier attempt is still blocked. Under
        ``hold_notices`` the ends this causes are held (:meth:`close_notices`).
        """
        self.close_notices()
        agents = [path.stem for path in sorted((self.root / "control" / "agents").glob("*.json"))]
        owned: dict[str, bool] = {}

        def attempt(agent: str) -> None:
            """Answer whether ``agent`` is still owned; a failure leaves it counted as owned."""
            try:
                owned[agent] = self._interrupt_if_owned(agent)
            except Exception:
                owned[agent] = True

        # ponytail: one short-lived thread per record per call; only a host
        # waiting on an unconfirmed stop calls this repeatedly, for seconds.
        started = []
        for agent in agents:
            if agent not in self._interrupting or not self._interrupting[agent].is_alive():
                self._interrupting[agent] = threading.Thread(target=attempt, args=(agent,), daemon=True)
                self._interrupting[agent].start()
                started.append(self._interrupting[agent])

        deadline = time.monotonic() + INTERRUPT_SECONDS
        for thread in started:
            thread.join(max(0.0, deadline - time.monotonic()))

        # An attempt that has not answered is blocked, so it is not confirmed.
        return [agent for agent in agents if owned.get(agent, True)]

    def _interrupt_if_owned(self, agent: str) -> bool:
        """Request the stop of ``agent`` once if this process owns it; return whether it does."""
        with self._locked(agent) as record:
            current = _running(record)
            if current is None or current["process"].get("worker_pid") != os.getpid():
                return False
            if current.get("stop_requested_at") is None and current["started"]:
                scheduled = self._driver(record).interrupt(self._run(record, current, "", None))
                current.update(stop_requested_at=_now(), stop_scheduled=bool(scheduled))
            return True

    def runtimes_without_owner(self) -> list[str]:
        """Return the Agents whose running execution lost its owner while its Runtime lives.

        The test of ``_reconcile``, read without the record lock: a host ending
        its shutdown must not wait on a lock a blocked interrupt holds. A record
        that cannot be read is skipped, because ``interrupt_owned`` reports it.
        """
        found = []
        for path in sorted((self.root / "control" / "agents").glob("*.json")):
            try:
                current = _running(json.loads(read_published(path)))
                if (current is not None and not _alive(current["process"].get("worker_pid"))
                        and _runtime_alive(current["process"])):
                    found.append(path.stem)
            except (OSError, ValueError, KeyError, TypeError):
                continue
        return found

    def owns_running(self, agent: str) -> bool:
        """Whether this process still owns a running execution of ``agent``."""
        with self._locked(agent) as record:
            current = _running(record)
            return current is not None and current["process"].get("worker_pid") == os.getpid()

    # -- Held notices -----------------------------------------------------

    def close_notices(self) -> None:
        """Stop delivering, for a host about to stop its children and exit.

        Under ``hold_notices`` every later end or request is held in the same
        record write, with no receiver called and no parent continued. A host
        that stops children by other means than :meth:`interrupt_owned` calls
        this first.
        """
        self._closing = self.hold_notices

    def held_notices(self, caller: Caller) -> list[dict]:
        """Return every undelivered notice addressed to ``caller``, oldest first.

        A root caller gets those of the root Agents it created (the same scope
        as ``status``), an Agent caller those of its direct children, in the
        document shape receivers get. Ends that are ``held``, or left
        ``queueing``/``pending`` by a process that died, are included, as are
        ``held`` requests while their execution runs unanswered: a request whose
        execution ended is withdrawn, and the end notice covers it. Retired
        Agents and records written before ``hold_notices`` (``queued``,
        ``unavailable``) are not, so upgrading never replays old records.
        """
        return self._addressed(caller.agent, lambda record: self._can_view(record, caller))

    def notice_open(self, notice: Mapping[str, Any]) -> bool:
        """Whether one notice is still waiting to reach its parent."""
        with self._locked(notice["agent"]) as record:
            execution = next((item for item in record["executions"] if item["id"] == notice["execution"]), None)
            if execution is None or record["retired_at"] is not None:
                return False
            if notice["outcome"] == "request":
                return (execution["state"] == "running" and notice["request"] not in execution["replies"]
                        and (execution.get("request_notices") or {}).get(notice["request"]) == "held")
            return execution.get("notification") in ("held", "queueing", "pending")

    def settle_notice(self, notice: Mapping[str, Any], delivery: str, *, reopen: bool = False) -> bool:
        """Mark one notice ``delivered``, ``unconfirmed`` or ``held``.

        ``delivered`` and ``unconfirmed`` are final: settling again returns
        ``False`` and changes nothing, unless ``reopen`` (only for a tool result
        that carried it and was discarded). Returns whether the state changed.
        """
        if delivery not in ("delivered", "unconfirmed", "held"):
            raise ValueError(f"Unknown notice delivery {delivery!r}.")
        with self._locked(notice["agent"]) as record:
            execution = next((item for item in record["executions"] if item["id"] == notice["execution"]), None)
            if execution is None:
                return False
            if notice["outcome"] == "request":
                states, key = execution.setdefault("request_notices", {}), notice["request"]
            else:
                states, key = execution, "notification"
            if not reopen and states.get(key) in ("delivered", "unconfirmed"):
                return False
            states[key] = delivery
            return True

    def settle_shown(self, request: Mapping[str, Any], document: Mapping[str, Any], *,
                     reader: str | None = None) -> list[dict]:
        """Settle ``delivered`` the held ends one ``wait`` or ``status`` result showed.

        A body the parent has read is not pushed again. ``request`` and
        ``document`` are one successful call, in either request form; the
        hierarchy form of ``status`` and its nested ``children`` count. Only an
        end addressed to ``reader`` (the root caller by default) is settled: an
        ancestor reading a grandchild does not consume its parent's notice,
        which ``delivered`` would keep from that parent. Runs only where a host
        calls it, so a host's own internal ``wait`` settles nothing. Returns
        what it settled, for :meth:`settle_notice` ``reopen``.
        """
        feature = request.get("feature") if request.get("action") == "execute" else request.get("action")
        result = document.get("result")
        if feature not in ("wait", "status") or not isinstance(result, Mapping):
            return []
        pending = list(result["agents"]) if isinstance(result.get("agents"), list) else [result]
        settled = []
        while pending:
            node = pending.pop()
            pending.extend(node.get("children") or [])
            last = node.get("last_result")
            if node.get("parent") != reader or not isinstance(last, Mapping):
                continue
            if last.get("notification") not in ("held", "queueing"):
                continue
            with self._locked(node["agent"]) as record:
                execution = next(item for item in record["executions"] if item["id"] == last["id"])
                # The body is always in the result (477). An end a host shows
                # ``queueing`` while it pushes it, live or from a held flush, is
                # not settled as read: its push delivers it.
                pushing = last.get("notification") == "queueing" and (
                    execution.get("notification") != "queueing" or self._in_flight(execution))
                if execution.get("notification") in ("held", "queueing") and not pushing:
                    execution["notification"] = "delivered"
                    settled.append(self._notice_document(record, execution))
        return settled

    def _notice_document(self, record: Mapping[str, Any], execution: Mapping[str, Any],
                         details: Mapping[str, Any] | None = None) -> dict:
        """Build one held notice in the shape its parent's receiver takes."""
        error = execution.get("error")
        notice = {"parent": record["parent"], "agent": record["agent"], "session": execution.get("session"),
                  "execution": execution["id"], "body": execution.get("last_message"),
                  "outcome": execution.get("outcome")}
        if details is not None:
            notice.update(body=_request_message(details), outcome="request", request=_reply_key(details))
        if record["parent"] is None:
            notice.update(creator=dict(record["creator"]), error=dict(error) if error and not details else None)
        elif details is None and not notice["body"]:
            notice["body"] = (error or {}).get("message") or notice["outcome"]
        return notice

    def _in_flight(self, execution: Mapping[str, Any]) -> bool:
        """Whether a live process is still delivering this ``queueing`` or ``pending`` end."""
        owner = execution.get("process", {}).get("worker_pid")
        if owner == os.getpid():
            return notice_id(execution["id"], execution.get("outcome")) in self._delivering
        return _alive(owner)

    def _addressed(self, parent: str | None, visible: Callable[[Mapping[str, Any]], bool]) -> list[dict]:
        """Return the undelivered notices of ``parent``'s direct children, oldest first."""
        found = []
        for path in (self.root / "control" / "agents").glob("*.json"):
            try:
                summary = json.loads(read_published(path))
            except (OSError, ValueError):
                continue
            if summary.get("parent") != parent:
                continue
            with self._locked(path.stem) as record:
                if record["retired_at"] is not None or not visible(record):
                    continue
                for execution in record["executions"]:
                    state = execution.get("notification")
                    if state == "held" or (state in ("queueing", "pending") and not self._in_flight(execution)):
                        found.append((execution.get("ended_at") or 0, self._notice_document(record, execution)))
                current = _running(record)
                for details in current["requests"] if current is not None else ():
                    key = _reply_key(details)
                    if ((current.get("request_notices") or {}).get(key) == "held" and key not in current["replies"]
                            and notice_id(current["id"], "request", key) not in self._delivering):
                        found.append((current.get("started_at") or 0, self._notice_document(record, current, details)))
        return [notice for _, notice in sorted(found, key=lambda item: item[0])]

    def _flush_children(self, parent: str) -> None:
        """Hand a parent Agent's held notices to its bound receiver, each once.

        Called whenever the parent starts or ends, and after a notice is held,
        so one of them always sees it. A notice the receiver cannot take stays
        held. One flush runs per parent; another caller only asks it to look
        again, because a receiver may start the parent's next turn on this very
        thread, and no lock can span that. A failure leaves the notices held.
        """
        if not self.hold_notices or self._closing:
            return
        with self._flushing_lock:
            if parent in self._flushing:
                self._flushing[parent] = True
                return
            self._flushing[parent] = False
        try:
            again = True
            while again:
                for notice in self._addressed(parent, lambda record: True):
                    bound = self._receivers.get(parent)
                    if bound is None or self._closing or not self.notice_open(notice):
                        continue
                    try:
                        delivery = _delivery(bound[1](notice))
                    except Exception:
                        delivery = "unconfirmed"
                    if delivery != "held":
                        self.settle_notice(notice, delivery)
                with self._flushing_lock:
                    again, self._flushing[parent] = self._flushing[parent], False
        except Exception:
            pass
        finally:
            with self._flushing_lock:
                del self._flushing[parent]

    def reference_hint(self, name: str, caller: Caller) -> str:
        """Explain that ``agent`` is a reference, listing visible Agents with that name.

        The text does not depend on whether a hidden Agent has that reference.
        """
        named = sorted(record["agent"] for record in map(self._load, (
            path.stem for path in (self.root / "control" / "agents").glob("*.json")))
            if record is not None and record["name"] == name and record["retired_at"] is None
            and self._can_view(record, caller))
        hint = "`agent` takes the reference returned by create or status, not the readable name."
        return hint + (f" Agents named {name!r}: {', '.join(named)}." if named else "")

    def visible_agents(self, caller: Caller) -> list[str]:
        """Name the Agents :meth:`hierarchy` would show, deepest first, without any record lock.

        For a host stopping its children: a held lock blocks ``hierarchy`` but
        not this. The answer says who exists, never what state they are in.
        """
        records = map(self._load, (path.stem for path in sorted((self.root / "control" / "agents").glob("*.json"))))
        visible = [record for record in records
                   if record is not None and record["retired_at"] is None and self._can_view(record, caller)]

        def depth(record: Mapping[str, Any]) -> int:
            """Count the recorded ancestors of ``record``."""
            seen = {record["agent"]}
            while record["parent"] is not None and record["parent"] not in seen:
                record = self._load(record["parent"]) or {"agent": record["parent"], "parent": None}
                seen.add(record["agent"])
            return len(seen)

        return [record["agent"] for record in sorted(visible, key=depth, reverse=True)]

    def hierarchy(self, caller: Caller) -> list[dict]:
        """Return the caller's visible descendants nested by true control parent.

        Retired Agents are omitted; a visible child of a retired Agent is
        listed under the nearest visible ancestor and keeps its own
        ``parent`` field.
        """
        records = {}
        for path in sorted((self.root / "control" / "agents").glob("*.json")):
            with self._locked(path.stem) as record:
                if record["retired_at"] is None and self._can_view(record, caller):
                    records[record["agent"]] = record

        nodes = {agent: {**self._document(record), "children": []}
                 for agent, record in records.items()}
        roots = []
        for agent, record in records.items():
            ancestor = record["parent"]
            while ancestor is not None and ancestor not in records:
                parent_record = self._load(ancestor)
                ancestor      = parent_record["parent"] if parent_record else None
            (nodes[ancestor]["children"] if ancestor else roots).append(nodes[agent])
        return roots

    # -- Records ----------------------------------------------------------

    def _path(self, agent: str) -> Path:
        """Return the record path; the reference cannot leave the data root."""
        if (not isinstance(agent, str) or not agent or agent in {'.', '..'}
                or any(character in agent for character in ('/', '\\', '\x00'))):
            raise AgentsError("not-found", f"No Agent {agent!r} exists.")
        return self.root / "control" / "agents" / f"{agent}.json"

    def _ignore_in_git(self) -> None:
        """Keep the runtime directories this control writes out of git (526)."""
        ignore_in_git(*(self.root / name for name in ("control", "live", "native")))

    def import_agent(self, record: Mapping[str, Any]) -> dict:
        """Import one stopped, host-verified identity without launching a Runtime.

        Offline migration supplies the existing identity, true parent, native
        references and settings. Retired history stays retired. A running
        execution is refused rather than converted into an idle one. Replays
        must be identical; this API never replaces an existing control record.
        """
        required = {'agent', 'name', 'runtime', 'host', 'parent', 'creator',
                    'session', 'sessions', 'settings', 'created_at', 'retired_at', 'executions'}
        if not required <= record.keys():
            raise AgentsError('invalid-input', 'An imported Agent needs its complete retained identity.')
        if not isinstance(record['settings'], dict) or not isinstance(record['creator'], dict):
            raise AgentsError('invalid-input', 'Imported settings and creator must be mappings.')
        if any(execution.get('state') != 'ended' for execution in record['executions']):
            raise AgentsError('turn-running', 'Only stopped native executions may be imported.')
        agent = record['agent']
        self._path(agent)
        with exclusive(self.root / 'live' / 'agents' / f'{agent}.lock'):
            previous = self._load(agent)
            if previous is not None:
                if previous != record:
                    raise AgentsError('invalid-input', 'Imported Agent conflicts with retained control data.')
                return self._document(previous)
            path = self._path(agent)
            path.parent.mkdir(parents=True, exist_ok=True)
            self._ignore_in_git()
            text = json.dumps(dict(record), ensure_ascii=False, indent=2, sort_keys=True)
            replace_durably(path, text.encode('utf-8'), sync_file=False, sync_directory=False)
        return self._document(record)

    def configure_stopped(self, agent: str, settings: Mapping[str, Any], caller: Caller) -> dict:
        """Replace host-owned continuation settings while retaining identity and memory.

        Migration may relocate a stopped Agent's resources, including retained
        retired history. The verified owning host and original parent must
        match; a live or unconfirmed execution cannot be reconfigured.
        """
        if not isinstance(settings, Mapping):
            raise AgentsError('invalid-input', 'Continuation settings must be a mapping.')
        with self._locked(agent) as record:
            if record['host'] != caller.host or record['parent'] != caller.agent:
                raise AgentsError('not-found', 'Only the owning host and parent can configure this Agent.')
            if any(item.get('state') != 'ended' or _unconfirmed(item)
                   for item in record['executions']):
                raise AgentsError('turn-running', 'Only confirmed stopped Agents may be configured.')
            record['settings'] = deepcopy(dict(settings))
            return self._document(record)

    def _active_children(self, agent: str) -> int:
        """Count this Agent's direct children that still have a running execution."""
        count = 0
        for path in (self.root / 'control' / 'agents').glob('*.json'):
            try:
                record = json.loads(read_published(path))
            except (OSError, ValueError):
                continue
            if record.get('parent') == agent and _running(record) is not None:
                count += 1
        return count

    def _load(self, agent: str) -> dict | None:
        """Read one record without the lock, or ``None`` when absent."""
        try:
            return json.loads(read_published(self._path(agent)))
        except (AgentsError, FileNotFoundError):
            return None

    @contextmanager
    def _locked(self, agent: str, new: dict | None = None) -> Iterator[dict]:
        """Hold the Agent lock, yield its reconciled record and save changes.

        ``new`` creates the record; otherwise a missing Agent is ``not-found``.
        The record is saved even when the block raises, so a rejected or
        failed control keeps its receipt. A thread that already holds the
        lock, such as a driver reporting from inside ``start``, receives the
        same in-memory record, which the outer holder saves.
        """
        held = self._held.__dict__
        if agent in held:
            yield held[agent]
            return

        # Only the outermost lock of this thread delivers what was claimed under it.
        outermost = not held
        path = self._path(agent)
        try:
            with exclusive(self.root / "live" / "agents" / f"{agent}.lock"):
                if new is not None:
                    record, before = new, None
                else:
                    try:
                        before = path.read_text(encoding="utf-8")
                    except FileNotFoundError:
                        raise AgentsError("not-found", f"No Agent {agent!r} exists.") from None
                    record = json.loads(before)
                self._reconcile(record)
                held[agent] = record
                try:
                    yield record
                finally:
                    del held[agent]
                    self._claim_lost(record)
                    text = json.dumps(record, indent=2, sort_keys=True)
                    if text != before:
                        path.parent.mkdir(parents=True, exist_ok=True)
                        self._ignore_in_git()
                        replace_durably(path, text.encode("utf-8"), sync_file=False, sync_directory=False)
        finally:
            if outermost:
                self._deliver_lost()

    def _reconcile(self, record: dict) -> None:
        """End a running execution whose owning process and Runtime are gone.

        If the Runtime process still lives, the execution stays running with
        a diagnostic, so no second execution can start in the same Session.
        Otherwise its recorded ``tool_descendants`` still alive and the tool
        processes still carrying its ``tool_marker`` are stopped, since the
        dead owner's own reclaim never ran (457, 459).
        """
        for execution in record["executions"]:
            # A wait whose process died before taking its reserved end (477).
            if execution.get("notification") == "waiting" and not _waited(execution):
                _release_reserved(execution)
            # A holder that died before taking its deferred push (477): held again,
            # claimed once below (_claim_lost) or by the held-notice machinery.
            if (execution.get("push_deferred") and execution.get("notification") in ("pending", "queueing")
                    and "push_holder" in execution and not _alive(execution["push_holder"])):
                execution.pop("push_deferred", None)
                execution.pop("push_holder", None)
                execution.update(notification="held", wait_released=True)
        current = _running(record)
        if current is None or _alive(current["process"].get("worker_pid")):
            return
        if _runtime_alive(current["process"]):
            current["diagnostic"] = "owner-exited; the Runtime process is still running"
            return
        current.update(
            state="ended", ended_at=_now(), outcome="failed", terminal_confirmed=False,
            error={"code": "owner-exited",
                   "message": "The process owning this execution exited before reporting its end."},
        )
        _stop_escaped(current)
        # Its owner died before notifying anyone, so nobody else will. Held in the
        # same write, so a control without a receiver that finds it first loses
        # nothing: without hold_notices, a control with one delivers it once
        # (_claim_lost); with hold_notices, the held-notice machinery does.
        # A parent waiting on it takes it in its wait instead (477).
        current["notification"] = "waiting" if _waited(current) else "held"

    def _claim_lost(self, record: dict) -> None:
        """Claim, under the lock, the held ``owner-exited`` ends this control can deliver.

        Only without ``hold_notices``, and only ends :meth:`_reconcile` wrote,
        so no other end changes. The claim (``held`` to ``pending`` or
        ``queueing``) is made in the record write, so exactly one control
        delivers each; the receiver runs after the lock (:meth:`_deliver_lost`).
        """
        if (self.hold_notices or self._closing or record["retired_at"] is not None
                or self._lost.__dict__.get("settling")):
            return
        native = self._receivers.get(record["parent"])
        receiver = native[1] if native is not None else self.event_receiver
        if receiver is None:
            return
        for execution in record["executions"]:
            # Also an end a wait reserved and released untaken, or one whose push
            # holder died untaken (477); a deferring receiver then sends at once.
            if (execution.get("notification") != "held"
                    or ((execution.get("error") or {}).get("code") != "owner-exited"
                        and not execution.get("wait_released"))):
                continue
            # A parent Agent reads a body-less end as its error, as under hold_notices.
            notice = self._notice_document(record, execution)
            if native is None:
                # As finished() gives a host receiver: it names the end's error,
                # which tells a reconciled end (owner-exited) from a reported one.
                notice["error"] = dict(execution["error"]) if execution.get("error") else None
            execution["notification"] = "pending" if native is not None else "queueing"
            self._delivering.add(notice_id(execution["id"], execution.get("outcome")))
            self._lost.__dict__.setdefault("claimed", []).append((receiver, notice, native is not None))

    def _deliver_lost(self) -> None:
        """Hand each claimed reconciled end to its receiver once, with no Agent lock held.

        Settled as :meth:`ExecutionEvents.finished` settles an end without
        ``hold_notices``.
        """
        claimed = self._lost.__dict__.pop("claimed", [])
        for receiver, notice, native in claimed:
            failure = None
            try:
                accepted = receiver(notice)
                delivery = ("held" if accepted == "held" else "queued" if accepted == "queued"
                            else "unconfirmed" if accepted == "unconfirmed"
                            else "delivered" if accepted is True else "unavailable")
            except Exception as error:
                delivery = "unconfirmed" if native else "unavailable"
                failure  = _push_error(error)
            # An end the receiver answered held is not claimed again in this
            # pass, or a receiver that keeps answering held recurses; the next
            # ordinary read may claim it again.
            self._lost.__dict__["settling"] = True
            try:
                with self._locked(notice["agent"]) as record:
                    for execution in record["executions"]:
                        if (execution["id"] == notice["execution"]
                                and execution.get("notification") in ("pending", "queueing")):
                            execution["notification"] = delivery
                            if failure is not None:  # unavailable or unconfirmed: final
                                execution["notification_error"] = failure
            except AgentsError:
                # The record is gone: there is nothing left to settle.
                pass
            finally:
                self._lost.__dict__["settling"] = False
                self._delivering.discard(notice_id(notice["execution"], notice["outcome"]))

    # -- Authority --------------------------------------------------------

    def _top(self, record: Mapping[str, Any]) -> Mapping[str, Any]:
        """Return the highest recorded ancestor of ``record``, itself included."""
        seen = {record["agent"]}
        while record["parent"] is not None and record["parent"] not in seen:
            parent = self._load(record["parent"])
            if parent is None:
                break
            seen.add(parent["agent"])
            record = parent
        return record

    def _can_view(self, record: Mapping[str, Any], caller: Caller) -> bool:
        """Return whether ``record`` descends from the caller's verified identity.

        An Agent caller sees Agents whose parent chain reaches it. A caller
        without an Agent reference sees only roots it created itself with the
        same host and Session; having no parent grants no wider authority.
        """
        if caller.agent is not None:
            seen, current = set(), record
            while current is not None and current["agent"] not in seen:
                if current["parent"] == caller.agent:
                    return True
                seen.add(current["agent"])
                current = self._load(current["parent"]) if current["parent"] else None
            return False
        top = self._top(record)
        if top["parent"] is not None:
            return False
        if top["creator"] == _scope(caller):
            return True
        return self.roots is not None and bool(self.roots.owns(caller, top["creator"]))

    def _require_view(self, record: Mapping[str, Any], caller: Caller) -> None:
        """Reject a caller outside the Agent's true hierarchy as ``not-found``."""
        if not self._can_view(record, caller):
            raise AgentsError("not-found", f"No Agent {record['agent']!r} exists.")

    def _require_control(self, record: Mapping[str, Any], caller: Caller) -> None:
        """Require visibility, the host's control policy and a record that is not retired."""
        self._require_view(record, caller)
        self._require_root_control(caller)
        if record["retired_at"] is not None:
            raise AgentsError("retired", "The Agent is retired; its record is kept as history.")

    def _require_root_control(self, caller: Caller) -> None:
        """Apply the host's control policy to a caller without an Agent reference."""
        if caller.agent is None and self.roots is not None:
            self.roots.require_control(caller)

    def _authorized(self, agent: str, caller: Caller) -> dict:
        """Return the record for a caller allowed to view it."""
        with self._locked(agent) as record:
            self._require_view(record, caller)
            return record

    @staticmethod
    def _require_owner(current: Mapping[str, Any]) -> None:
        """Control a running execution only from the process that owns it."""
        owner = current["process"].get("worker_pid")
        if owner != os.getpid():
            raise AgentsError("not-owned", f"The execution is owned by process {owner}; "
                                           "control it from that host.")

    def _require_execution(self, record: Mapping[str, Any], execution: str | None) -> dict:
        """Return the running execution, rejecting a named stale one."""
        current = _running(record)
        if current is None:
            raise AgentsError("not-running", "The Agent is in standby; no native request is pending.")
        if execution is not None and execution != current["id"]:
            raise AgentsError("stale-execution", "The request belongs to an execution that has ended.")
        if not current["started"]:
            raise AgentsError("starting", "The execution is still starting.")
        self._require_owner(current)
        return current

    # -- Executions -------------------------------------------------------

    def _driver(self, record: Mapping[str, Any]) -> RuntimeDriver:
        """Return the driver of the record's Runtime."""
        driver = self.drivers.get(record["runtime"])
        if driver is None:
            raise AgentsError("unsupported-runtime", f"No driver is available for Runtime {record['runtime']!r}.")
        return driver

    def _run(
        self,
        record: Mapping[str, Any],
        current: Mapping[str, Any],
        message: str,
        archive: SessionArchive | None,
    ) -> Run:
        """Describe one execution of ``record`` for its driver."""
        directory = self.root / "native" / record["agent"]
        directory.mkdir(parents=True, exist_ok=True)
        self._ignore_in_git()
        agent, execution = record['agent'], current['id']

        def call(request: dict) -> AgentsResult:
            """Bind this existing execution after the Runtime verifies transport ownership."""
            try:
                with self._locked(agent) as owner:
                    active = _running(owner)
                    if active is None or active['id'] != execution:
                        raise AgentsError('stale-execution', 'This native execution no longer owns its callback.')
                    self._require_owner(active)
                    caller = Caller('runtime-mcp', agent, session=owner['session'], runtime=owner['runtime'])
                # Do not hold the caller's record lock over a finite wait or
                # child launch; native completion must be able to report.
                result = bind(self, caller, archive=archive)(request)
                if self.hold_notices and not result.failed:
                    self.settle_shown(request, result.document, reader=agent)
                return result
            except AgentsError as error:
                return AgentsResult({'error': {'code': error.code, 'message': error.message}}, failed=True)

        return Run(
            agent=record["agent"], execution=current["id"], runtime=record["runtime"],
            settings=record["settings"], message=message, session=current["resumed_session"],
            directory=directory, archive=archive,
            events=ExecutionEvents(self, record["agent"], current["id"]),
            call=call, extra_fields=record.get("extra_fields"),
        )

    def _begin(self, record: dict, operation: str, message: str, binding: Binding) -> Run:
        """Record a new running execution of a standby Agent under the held lock.

        The execution is current, and therefore blocks any second start,
        before the lock is released and :meth:`_launch` calls the driver.
        """
        if record["retired_at"] is not None:
            raise AgentsError("retired", "The Agent is retired; its record is kept as history.")
        if record["executions"] and record["session"] is None:
            last = record["executions"][-1]
            evidence = last.get("process", {}).get("runtime_exit") or {}
            # Retry only a proven pre-prompt startup failure. Keep the original
            # execution and its terminal uncertainty; this is not reconciliation.
            retryable = (last["state"] == "ended" and last.get("outcome") == "failed"
                         and evidence.get("prompt_started") is False
                         and evidence.get("native_session_bound") is False
                         and evidence.get("wrapper_exited") is True
                         and evidence.get("owned_process_group_exited") is True)
            if not retryable:
                raise AgentsError("no-session", "No native Session was established; "
                                                "safe startup retry evidence is unavailable.")

        # Archiving follows the tool's own setting; an unbound archive is reported.
        from graftling.sessions.archive import ConfiguredSessionArchive

        archive = None
        if read_config(self.root)["save_normalized_sessions"]:
            archive = binding.archive or ConfiguredSessionArchive(self.root, **read_config(self.root))
        current = {
            "id":              uuid.uuid4().hex,
            "operation":       operation,
            "state":           "running",
            "started_at":      _now(),
            "resumed_session": record["session"],
            "session":         None,
            "process":         {"worker_pid": os.getpid(), "owned_at": _now()},
            "inputs":          [],
            "requests":        [],
            "replies":         {},
            "started":         False,
            "archive":         ("bound" if archive is not None else
                                "unbound" if read_config(self.root)["save_normalized_sessions"] else "off"),
        }
        self._driver(record)
        record["executions"].append(current)
        return self._run(record, current, message, archive)

    def _launch(self, run: Run) -> Outcome:
        """Call the driver outside the lock, so its own reports can proceed.

        A start failure ends the execution with the driver's native code and
        message; the Agent stays in standby.
        """
        failure = None
        try:
            self.drivers[run.runtime].start(run)
        except Exception as error:
            failure = ({"code": error.code, "message": error.message} if isinstance(error, AgentsError)
                       else {"code": "start-failed", "message": str(error)})
        if failure is not None:
            run.events.finished("failed", error=failure)
        else:
            run.events._apply(lambda record, current: current.update(started=True))
            # The turn takes input now; registering its receiver was too early.
            self._flush_children(run.agent)
        with self._locked(run.agent) as record:
            return self._outcome(record, failed=failure is not None)

    # -- Documents --------------------------------------------------------

    @staticmethod
    def _document(record: Mapping[str, Any]) -> dict:
        """Return the readable state of one Agent; diagnostics are extra fields."""
        current = _running(record)
        ended   = [execution for execution in record["executions"] if execution["state"] == "ended"]
        last    = ended[-1] if ended else None
        document = {
            "agent":   record["agent"],
            "name":    record["name"],
            "runtime": record["runtime"],
            **{name: (record.get("selection") or {}).get(name)
               for name in ("preset", "configuration", "connection", "model", "reasoning_effort", "review")},
            "workspace": record.get("workspace"),
            "state":   ACTIVE if current is not None else STANDBY,
            "parent":  record["parent"],
            "creator": dict(record["creator"]),
            "host":    record["host"],
            "session": record["session"],
        }
        # The latest execution's report of tool entries its Runtime did not apply (551).
        checked = [execution["process"]["tool_check"] for execution in record["executions"]
                   if execution.get("process", {}).get("tool_check")]
        if checked:
            document["tool_check"] = deepcopy(checked[-1])
        # The full model the Runtime started for a requested alias, latest first (574).
        resolved = [execution["process"]["resolved_model"] for execution in record["executions"]
                    if execution.get("process", {}).get("resolved_model")]
        if resolved:
            document["resolved_model"] = resolved[-1]
        # The latest execution's narrower permission mode than requested (578); an
        # earlier execution's report never stands for the current one.
        mode = (record["executions"][-1].get("process") or {}).get("permission_mode") if record["executions"] else None
        if mode:
            document["permission_mode"] = deepcopy(mode)
        if current is not None:
            document["execution"] = current["id"]
            if current.get("stop_requested_at") is not None:
                document["stopping"] = True
            if current.get("diagnostic"):
                document["diagnostic"] = current["diagnostic"]
            if _unanswered(current):
                document["pending_requests"] = _unanswered(current)
        if last is not None:
            document["last_result"] = {name: last.get(name) for name in (
                "id", "outcome", "last_message", "error", "terminal_confirmed", "ended_at")}
            if "termination_confirmation" in last:
                document["last_result"]["termination_confirmation"] = deepcopy(last["termination_confirmation"])
            runtime_exit = last.get("process", {}).get("runtime_exit")
            if runtime_exit is not None:
                document["last_result"]["runtime_exit"] = deepcopy(runtime_exit)
            # The stored last message is always shown (477); notification alone
            # says whether, and how, the end reached the parent.
            if last.get('notification'):
                document['last_result']['notification'] = last['notification']
            if last.get('notification_error'):
                document['last_result']['notification_error'] = dict(last['notification_error'])
        if record["retired_at"] is not None:
            document["retired_at"] = record["retired_at"]
        return document

    def _outcome(
        self,
        record: Mapping[str, Any],
        *,
        failed: bool = False,
        result: Mapping[str, Any] | None = None,
    ) -> Outcome:
        """Shape the contract outcome with the Agent's current references."""
        executions = record["executions"]
        return Outcome(
            {**self._document(record), **(result or {})},
            agent=record["agent"], session=record["session"],
            execution=executions[-1]["id"] if executions else None, failed=failed,
        )
