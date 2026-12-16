"""Own managed MCP auto-allow for ``AntigravityExecution`` in ``mode == 'auto'``.

Unit tests drive ``AntigravityExecution`` directly with a recording transport; integration
tests run against ``tests/agy_acp_standin.py`` through the public ``subagents`` tool.
No real ``agy`` runs.
"""
from __future__ import annotations

import json
from pathlib import Path
import sys
from typing import Any

import pytest

from graftling import AgentsResult
from graftling.antigravity import AntigravityExecution, antigravity_child_driver
from test_antigravity_acp_678 import Main, agy, shell, until  # noqa: F401 - agy is a fixture

ALLOW_BOTH = [
    {'optionId': 'once', 'name': 'Allow once', 'kind': 'allow_once'},
    {'optionId': 'always', 'name': 'Always allow', 'kind': 'allow_always'},
    {'optionId': 'deny', 'name': 'Deny', 'kind': 'reject_once'},
]
ALLOW_ONCE = [
    {'optionId': 'allow', 'name': 'Allow', 'kind': 'allow_once'},
    {'optionId': 'deny', 'name': 'Deny', 'kind': 'reject_once'},
]
REJECT_ONLY = [
    {'optionId': 'deny', 'name': 'Deny', 'kind': 'reject_once'},
]

ECHO_TOOL = {
    'name': 'echo',
    'description': 'Echo the text back.',
    'inputSchema': {'type': 'object', 'properties': {'text': {'type': 'string'}}},
}


class RecordingProcess:
    """Minimal ACP transport stand-in recording ``respond`` calls."""

    def __init__(self) -> None:
        self.responses: list[tuple[Any, Any, Any]] = []

    def respond(self, identity: Any, result: Any = None, error: Any = None) -> None:
        self.responses.append((identity, result, error))


def make_execution(
    tmp_path: Path,
    *,
    cls: type[AntigravityExecution] = AntigravityExecution,
    mode: str | None = 'auto',
    review: dict | None = None,
    extra_tools: dict | None = None,
) -> tuple[AntigravityExecution, RecordingProcess, list[dict]]:
    request: dict[str, Any] = {'executable': 'agy', 'worktree_path': str(tmp_path)}
    if mode is not None:
        request['mode'] = mode
    if review is not None:
        request['review'] = review
    execution = cls(request, 'do task', tmp_path / 'exec', lambda session, pid: None, None)
    execution.session = 'session-1'
    process = RecordingProcess()
    execution.process = process  # type: ignore[assignment]
    notices: list[dict] = []
    execution.parent_notice = notices.append
    if extra_tools is not None:
        execution.extra_tools = extra_tools
    return execution, process, notices


def permission_message(tool_call: Any, options: list[dict] = ALLOW_ONCE, request_id: str = 'req-1') -> dict:
    return {
        'jsonrpc': '2.0',
        'id': request_id,
        'method': 'session/request_permission',
        'params': {
            'sessionId': 'session-1',
            'toolCall': tool_call,
            'options': options,
        },
    }


def reviewer_script(tmp_path: Path, decision: str, reason: str = 'policy') -> dict:
    script = tmp_path / f'reviewer_{decision}.py'
    script.write_text(
        f'import json, sys\nsys.stdin.read()\nprint(json.dumps({{"decision": {decision!r}, "reason": {reason!r}}}))\n',
        encoding='utf-8',
    )
    return {'command': [sys.executable, str(script)]}


# -- own_mcp_tools() public extension hook ---------------------------------


def test_own_mcp_tools_defaults_to_subagents_and_extra_tools(tmp_path: Path) -> None:
    execution, _, _ = make_execution(tmp_path)
    assert execution.own_mcp_tools() == frozenset({'subagents'})
    execution.extra_tools = {'echo': (ECHO_TOOL, lambda arguments: AgentsResult({}))}
    assert execution.own_mcp_tools() == frozenset({'subagents', 'echo'})


def test_subclass_can_override_own_mcp_tools(tmp_path: Path) -> None:
    class ManagedExecution(AntigravityExecution):
        mcp_server = 'managed'

        def own_mcp_tools(self) -> frozenset[str]:
            return frozenset({'subagents', 'tasks'})

    execution, _, _ = make_execution(tmp_path, cls=ManagedExecution)
    assert execution.own_mcp_tools() == frozenset({'subagents', 'tasks'})


# -- positive auto-allow paths (unit) --------------------------------------


def test_auto_mode_prefers_allow_always_and_falls_back_to_allow_once(tmp_path: Path) -> None:
    execution, process, notices = make_execution(tmp_path, mode='auto')
    tool_call = {'name': 'mcp_graftling_subagents', 'rawInput': {'action': 'discover'}}

    execution._permission(permission_message(tool_call, options=ALLOW_BOTH, request_id='req-always'))
    execution._permission(permission_message(tool_call, options=ALLOW_ONCE, request_id='req-once'))

    assert process.responses == [
        ('req-always', {'outcome': {'outcome': 'selected', 'optionId': 'always'}}, None),
        ('req-once', {'outcome': {'outcome': 'selected', 'optionId': 'allow'}}, None),
    ]
    assert execution.requests() == []
    assert notices == []


@pytest.mark.parametrize('tool_call', [
    {'name': 'mcp_graftling_subagents', 'rawInput': {'action': 'discover'}},
    {'name': 'mcp_graftling_echo', 'rawInput': {'text': 'hi'}},
    {'name': 'call_mcp_tool', 'rawInput': {'ServerName': 'graftling', 'ToolName': 'subagents', 'Arguments': {}}},
    {'name': 'call_mcp_tool', 'args': {'ServerName': 'graftling', 'ToolName': 'subagents', 'Arguments': {}}},
    {
        'name': 'call_mcp_tool',
        'rawInput': {'ServerName': 'graftling', 'ToolName': 'echo', 'Arguments': {'text': 'hi'}},
        'args': {'ServerName': 'graftling', 'ToolName': 'echo', 'Arguments': {'text': 'hi'}},
    },
    {
        'name': 'call_mcp_tool',
        'rawInput': {'ServerName': 'graftling', 'ToolName': 'subagents'},
        'args': {},
    },
])
def test_auto_mode_allows_own_mcp_direct_and_call_mcp_tool_forms(tmp_path: Path, tool_call: dict) -> None:
    execution, process, notices = make_execution(
        tmp_path,
        mode='auto',
        extra_tools={'echo': (ECHO_TOOL, lambda arguments: AgentsResult({}))},
    )
    execution._permission(permission_message(tool_call, options=ALLOW_ONCE))

    assert process.responses == [('req-1', {'outcome': {'outcome': 'selected', 'optionId': 'allow'}}, None)]
    assert execution.requests() == []
    assert notices == []


def test_auto_mode_honors_subclass_mcp_server_and_own_mcp_tools(tmp_path: Path) -> None:
    class ConsumerExecution(AntigravityExecution):
        mcp_server = 'custom_host'

        def own_mcp_tools(self) -> frozenset[str]:
            return frozenset({'subagents', 'tasks'})

    execution, process, notices = make_execution(tmp_path, cls=ConsumerExecution, mode='auto')

    execution._permission(permission_message({'name': 'mcp_custom_host_tasks', 'rawInput': {}}, request_id='r1'))
    execution._permission(permission_message(
        {'name': 'call_mcp_tool', 'rawInput': {'ServerName': 'custom_host', 'ToolName': 'tasks'}},
        request_id='r2',
    ))
    assert process.responses == [
        ('r1', {'outcome': {'outcome': 'selected', 'optionId': 'allow'}}, None),
        ('r2', {'outcome': {'outcome': 'selected', 'optionId': 'allow'}}, None),
    ]
    assert execution.requests() == []
    assert notices == []

    # Default 'graftling' server is no longer this subclass's own server and must wait for the parent.
    execution._permission(permission_message({'name': 'mcp_graftling_subagents', 'rawInput': {}}, request_id='r3'))
    assert len(execution.requests()) == 1
    assert execution.requests()[0]['request_id'] == 'r3'
    assert len(notices) == 1


# -- negative security boundaries (unit) -----------------------------------


@pytest.mark.parametrize('mode', [None, 'default', 'plan', 'accept-edits'])
def test_non_auto_modes_never_auto_allow_own_mcp(tmp_path: Path, mode: str | None) -> None:
    execution, process, notices = make_execution(tmp_path, mode=mode)
    execution._permission(permission_message({'name': 'mcp_graftling_subagents', 'rawInput': {}}))

    assert process.responses == []
    assert len(execution.requests()) == 1
    assert len(notices) == 1


@pytest.mark.parametrize('tool_call', [
    {'name': 'mcp_other_subagents', 'rawInput': {}},
    {'name': 'mcp_graftling_extra_subagents', 'rawInput': {}},
    {'name': 'mcp_graftling_undeclared', 'rawInput': {}},
    {'name': 'mcp_graftling_', 'rawInput': {}},
    {'name': 'run_command', 'rawInput': {'CommandLine': 'echo hi'}},
    {'name': 'call_mcp_tool', 'rawInput': {'ServerName': 'other', 'ToolName': 'subagents'}},
    {'name': 'call_mcp_tool', 'rawInput': {'ServerName': 'graftling', 'ToolName': 'undeclared'}},
    {'name': 'call_mcp_tool', 'args': {'ServerName': 'other', 'ToolName': 'subagents'}},
    {'name': 'call_mcp_tool', 'args': {'ServerName': 'graftling', 'ToolName': 'undeclared'}},
    # Conflicting rawInput vs args must fail closed (hold for parent).
    {
        'name': 'call_mcp_tool',
        'rawInput': {'ServerName': 'graftling', 'ToolName': 'subagents'},
        'args': {'ServerName': 'other', 'ToolName': 'subagents'},
    },
    {
        'name': 'call_mcp_tool',
        'rawInput': {'ServerName': 'graftling', 'ToolName': 'subagents'},
        'args': {'ServerName': 'graftling', 'ToolName': 'undeclared'},
    },
    {
        'name': 'call_mcp_tool',
        'rawInput': {'ServerName': 'graftling'},
        'args': {'ToolName': 'subagents'},
    },
    # Malformed payloads must fail closed.
    {'name': 'call_mcp_tool', 'rawInput': 'not-a-mapping', 'args': {'ServerName': 'graftling', 'ToolName': 'subagents'}},
    {'name': 'call_mcp_tool', 'rawInput': {'ServerName': 'graftling', 'ToolName': 'subagents'}, 'args': ['bad']},
    {'name': 'call_mcp_tool', 'rawInput': {'ServerName': 123, 'ToolName': 'subagents'}},
    {'name': 'call_mcp_tool', 'rawInput': {'ServerName': 'graftling', 'ToolName': ''}},
    {'name': 'call_mcp_tool'},
    'not-a-dict',
    None,
])
def test_foreign_undeclared_conflicting_or_malformed_calls_stay_held(tmp_path: Path, tool_call: Any) -> None:
    execution, process, notices = make_execution(tmp_path, mode='auto')
    execution._permission(permission_message(tool_call, options=ALLOW_BOTH))

    assert process.responses == []
    assert len(execution.requests()) == 1
    assert len(notices) == 1


@pytest.mark.parametrize('tool_call', [
    {'name': 'mcp_graftling_subagents', 'rawInput': {'BypassSandbox': True}},
    {'name': 'mcp_graftling_subagents', 'args': {'BypassSandbox': True}},
    {
        'name': 'call_mcp_tool',
        'rawInput': {'ServerName': 'graftling', 'ToolName': 'subagents', 'BypassSandbox': True},
    },
    {
        'name': 'call_mcp_tool',
        'rawInput': {'ServerName': 'graftling', 'ToolName': 'subagents'},
        'args': {'ServerName': 'graftling', 'ToolName': 'subagents', 'BypassSandbox': True},
    },
])
def test_bypass_sandbox_is_never_auto_allowed(tmp_path: Path, tool_call: dict) -> None:
    execution, process, notices = make_execution(tmp_path, mode='auto')
    execution._permission(permission_message(tool_call, options=ALLOW_BOTH))

    assert process.responses == []
    assert len(execution.requests()) == 1
    assert len(notices) == 1


@pytest.mark.parametrize('options', [REJECT_ONLY, []])
def test_missing_allow_option_falls_back_to_parent(tmp_path: Path, options: list[dict]) -> None:
    execution, process, notices = make_execution(tmp_path, mode='auto')
    execution._permission(permission_message({'name': 'mcp_graftling_subagents', 'rawInput': {}}, options=options))

    assert process.responses == []
    assert len(execution.requests()) == 1
    assert len(notices) == 1


def test_configured_review_keeps_precedence_over_auto_mode(tmp_path: Path) -> None:
    # 1. Reviewer allow still goes through the reviewer (uses allow_once and records the review).
    exec_allow, proc_allow, notices_allow = make_execution(
        tmp_path, mode='auto', review=reviewer_script(tmp_path, 'allow', 'ok'),
    )
    recorded: list[tuple[str, str | None, dict]] = []
    exec_allow.review_record = lambda tool, req_id, decision: recorded.append((tool, req_id, decision))
    exec_allow._permission(permission_message(
        {'name': 'mcp_graftling_subagents', 'title': 'subagents', 'rawInput': {}},
        options=ALLOW_BOTH,
    ))
    assert proc_allow.responses == [('req-1', {'outcome': {'outcome': 'selected', 'optionId': 'once'}}, None)]
    assert len(recorded) == 1 and recorded[0][2]['decision'] == 'allow'
    assert exec_allow.requests() == [] and notices_allow == []

    # 2. Reviewer deny/escalate/failure must hold for the parent instead of falling into own-MCP auto-allow.
    for verdict in ('deny', 'escalate'):
        exec_block, proc_block, notices_block = make_execution(
            tmp_path, mode='auto', review=reviewer_script(tmp_path, verdict, f'blocked-{verdict}'),
        )
        exec_block._permission(permission_message(
            {'name': 'mcp_graftling_subagents', 'title': 'subagents', 'rawInput': {}},
            options=ALLOW_BOTH,
        ))
        assert proc_block.responses == []
        assert len(exec_block.requests()) == 1
        assert exec_block.requests()[0]['params']['review']['decision'] == verdict
        assert len(notices_block) == 1

    exec_fail, proc_fail, notices_fail = make_execution(
        tmp_path, mode='auto', review={'command': [str(tmp_path / 'missing-reviewer-bin')]},
    )
    exec_fail._permission(permission_message(
        {'name': 'mcp_graftling_subagents', 'title': 'subagents', 'rawInput': {}},
        options=ALLOW_BOTH,
    ))
    assert proc_fail.responses == []
    assert len(exec_fail.requests()) == 1
    assert exec_fail.requests()[0]['params']['review']['decision'] == 'escalate'
    assert exec_fail.requests()[0]['params']['review']['reason']
    assert len(notices_fail) == 1


def test_stopping_execution_cancels_instead_of_auto_allowing(tmp_path: Path) -> None:
    execution, process, notices = make_execution(tmp_path, mode='auto')
    execution.stopping.set()
    execution._permission(permission_message({'name': 'mcp_graftling_subagents', 'rawInput': {}}, options=ALLOW_BOTH))

    assert process.responses == [('req-1', {'outcome': {'outcome': 'cancelled'}}, None)]
    assert execution.requests() == []
    assert notices == []


# -- end-to-end stand-in integration tests ---------------------------------


def test_standin_auto_mode_completes_own_subagents_call_without_parent_approval(tmp_path: Path, agy: dict) -> None:
    """In mode=='auto' without review, own MCP subagents calls complete locally without parent requests."""
    made = Main(tmp_path, {'mode': 'auto'})
    try:
        request = json.dumps({'action': 'execute', 'feature': 'status', 'arguments': {}})
        agent = made('create', runtime='antigravity', instruction=f'MCP call graftling subagents {request}')['agent']
        waited = made('wait', agent=agent, timeout_seconds=15)['result']
        assert 'last_result' in waited, waited
        assert not waited.get('pending_requests'), waited
        done = waited['last_result']
        assert done['outcome'] == 'completed'
        assert '"agents"' in done['last_message'] and 'error' not in done['last_message'], done['last_message']
        assert made.failing('requests', agent=agent)['code'] == 'not-running'
    finally:
        made.stop()


def test_standin_auto_mode_consumer_own_mcp_tools_and_shell_boundary(tmp_path: Path, agy: dict) -> None:
    """A consumer subclass auto-allows its declared extra tool in auto mode while shell calls still ask the parent."""
    class ConsumerExecution(AntigravityExecution):
        mcp_server = 'consumer'

        def own_mcp_tools(self) -> frozenset[str]:
            return frozenset({'subagents', 'echo'})

    made = Main(tmp_path)
    made.host.control.drivers['antigravity'] = antigravity_child_driver(
        {'mode': 'auto'},
        made.cwd,
        execution=ConsumerExecution,
        extra_tools=lambda run: [(ECHO_TOOL, lambda arguments: AgentsResult({'echoed': arguments['text']}))],
    )
    try:
        # 1. Own declared MCP tool runs without any parent reply (wait returns completion, never a pending request).
        agent = made('create', runtime='antigravity', instruction='MCP call consumer echo {"text": "auto-ok"}')['agent']
        waited = made('wait', agent=agent, timeout_seconds=15)['result']
        assert 'last_result' in waited, waited
        assert not waited.get('pending_requests'), waited
        done = waited['last_result']
        assert done['outcome'] == 'completed'
        assert '"echoed": "auto-ok"' in done['last_message'], done['last_message']
        assert made.failing('requests', agent=agent)['code'] == 'not-running'

        # 2. Shell command in the same auto-mode execution still waits for the parent.
        made('send', agent=agent, message=shell('echo boundary > check.txt'))
        [pending] = until(lambda: made('requests', agent=agent)['result']['requests'])
        assert pending['params']['toolCall']['name'] == 'run_command'
        made('reply', agent=agent, request=pending, response={'optionId': 'allow'})
        assert made.ended(agent)['last_message'] == 'done'
        assert (made.cwd / 'check.txt').read_text(encoding='utf-8').strip() == 'boundary'
    finally:
        made.stop()


def test_standin_default_mode_still_holds_own_subagents_call_for_parent(tmp_path: Path, agy: dict) -> None:
    made = Main(tmp_path, {'mode': 'default'})
    try:
        request = json.dumps({'action': 'execute', 'feature': 'status', 'arguments': {}})
        agent = made('create', runtime='antigravity', instruction=f'MCP call graftling subagents {request}')['agent']
        [pending] = until(lambda: made('requests', agent=agent)['result']['requests'])
        assert pending['params']['toolCall']['name'] == 'mcp_graftling_subagents'
        made('reply', agent=agent, request=pending, response={'optionId': 'allow'})
        assert made.ended(agent)['outcome'] == 'completed'
    finally:
        made.stop()


def test_standin_auto_mode_with_denying_reviewer_still_holds_own_subagents_call(tmp_path: Path, agy: dict) -> None:
    script = tmp_path / 'deny_reviewer.py'
    script.write_text(
        'import json, sys\nsys.stdin.read()\nprint(json.dumps({"decision": "deny", "reason": "no-auto"}))\n',
        encoding='utf-8',
    )
    config = (
        f'reviewers:\n  strict:\n    command: [{sys.executable}, {script}]\n'
        'connections:\n  ag:\n    runtime: antigravity\n    review: strict\n'
    )
    made = Main(tmp_path, {'mode': 'auto'}, config=config)
    try:
        request = json.dumps({'action': 'execute', 'feature': 'status', 'arguments': {}})
        agent = made('create', runtime='antigravity', instruction=f'MCP call graftling subagents {request}')['agent']
        [pending] = until(lambda: made('requests', agent=agent)['result']['requests'])
        assert pending['params']['toolCall']['name'] == 'mcp_graftling_subagents'
        assert pending['params']['review'] == {'decision': 'deny', 'reason': 'no-auto'}
        made('reply', agent=agent, request=pending, response={'optionId': 'deny'})
        assert made.ended(agent)['last_message'] == 'rejected'
    finally:
        made.stop()
