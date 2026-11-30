"""The independent Antigravity host with the hook input a real agy CLI session sent (659), stand-ins only.

Task 659's real agy CLI session showed fields 657 took from documentation differently: every tool call's
``toolCall`` is ``{args, id, name}`` and agy adds a ``toolSummary`` string to ``args`` that the MCP
``tools/call`` arguments do not carry, so the exact match refused every call. The hook input also has
``cwd``, ``hookEventName``, ``modelName`` and more, ``PostToolUse`` an ``error`` field, and ``Stop`` comes
after every turn. No test starts Antigravity; ``antigravity_standin.py`` plays it.
"""
from __future__ import annotations

from pathlib import Path
import uuid

from graftling.antigravity import tool_target
from test_antigravity_host_657 import configuration, error_of, guided, standin  # noqa: F401 - fixture

TOOL = 'mcp_graftling_graftling_subagents'


def agy_event(event: str, session: str, project: Path, arguments: dict | None = None, **extra: object) -> dict:
    """A hook input with the keys a real agy CLI session sent (values are stand-ins)."""
    document = {'artifactDirectoryPath': str(project / '.artifacts'), 'conversationId': session,
                'cwd': str(project), 'hookEventName': event, 'lastUserInput': 'stand-in prompt',
                'modelName': 'stand-in-model', 'transcriptPath': str(project / 'transcript.jsonl'),
                'workspacePaths': [str(project)], **extra}
    if arguments is not None:
        document.update(stepIdx=4, toolCall={'args': {**arguments, 'toolSummary': 'Discover subagent features'},
                                             'id': 'call_16700980577336286098', 'name': TOOL})
    return document


def stop_event(session: str, project: Path) -> dict:
    """agy's Stop after a turn without a further tool call."""
    return agy_event('Stop', session, project, continuationActive=False, error='', executionNum=0, fullyIdle=True,
                     terminationReason='NO_TOOL_CALL')


def test_tool_summary_is_antigravitys_own_field() -> None:
    """toolSummary is dropped from the arguments the MCP call carries; every other field still counts."""
    call = {'args': {'action': 'discover', 'toolSummary': 'Discover subagent features'}, 'id': 'call_1', 'name': TOOL}
    assert tool_target(call, 'graftling', 'graftling') == ('subagents', {'action': 'discover'})
    wrapped = {'name': 'call_mcp_tool', 'args': {'ServerName': 'graftling_graftling', 'ToolName': 'subagents',
                                                 'Arguments': '{"action": "discover"}', 'toolSummary': 'Call it'}}
    assert tool_target(wrapped, 'graftling', 'graftling') == ('subagents', {'action': 'discover'})


def test_a_real_agy_call_is_associated_and_served(standin) -> None:
    """agy's PreToolUse (toolSummary in args) prepares the call the MCP request without it consumes."""
    host = standin()
    project, session = host.project, str(uuid.uuid4())
    assert host.hook('SessionStart', agy_event('SessionStart', session, project)) == guided(project)
    assert host.hook('Stop', stop_event(session, project)) == {}          # agy: Stop after the first turn
    request = {'action': 'discover'}
    assert host.hook('PreToolUse', agy_event('PreToolUse', session, project, request)) == {'decision': 'allow'}
    result = host.call(request)
    assert not result['isError'], result
    assert [item['feature'] for item in result['structuredContent']['features']][0] == 'create'
    assert host.hook('PostToolUse', agy_event('PostToolUse', session, project, request, error='')) == {}
    assert host.hook('Stop', stop_event(session, project)) == {}
    # The association was used once, and any other difference in the arguments still refuses.
    assert error_of(host.call(request))['code'] == 'authority-denied'
    assert host.hook('PreToolUse', agy_event('PreToolUse', session, project, request)) == {'decision': 'allow'}
    assert error_of(host.call({'action': 'discover', 'query': 'create'}))['code'] == 'authority-denied'


def test_tool_summary_in_the_mcp_arguments_never_reaches_the_feature(standin) -> None:
    """Should a client pass toolSummary on to MCP as well, it still matches and is not dispatched."""
    host = standin()
    project, session = host.project, str(uuid.uuid4())
    request = {'action': 'execute', 'feature': 'models', 'arguments': {'runtime': 'claude'}}
    assert host.hook('SessionStart', agy_event('SessionStart', session, project)) == guided(project)
    assert host.hook('PreToolUse', agy_event('PreToolUse', session, project, request)) == {'decision': 'allow'}
    result = host.call({**request, 'toolSummary': 'List models'})
    assert 'toolSummary' not in str(result['structuredContent']), result
    assert (result['structuredContent'].get('error') or {}).get('code') != 'authority-denied', result


# ---------------------------------------------------------------- the native subagent, as real agy runs it


def test_a_native_subagent_without_any_parent_marker_is_denied_and_never_served(standin) -> None:
    """agy's invoke_subagent: its own conversation in the same agy process, the same keys, no root or parent
    field, an empty lastUserInput (659's real records). Its call is denied at PreToolUse and nothing runs."""
    host = standin()
    project, top, sub = host.project, str(uuid.uuid4()), str(uuid.uuid4())
    assert host.hook('SessionStart', agy_event('SessionStart', top, project)) == guided(project)
    assert host.hook('SessionStart', agy_event('SessionStart', sub, project, lastUserInput='')) == {}
    request = {'action': 'execute', 'feature': 'create',
               'arguments': {'runtime': 'claude', 'instruction': 'Reply with exactly: 659-sub'}}
    decision = host.hook('PreToolUse', agy_event('PreToolUse', sub, project, request, lastUserInput=''))
    assert decision['decision'] == 'deny' and 'not the top-level conversation' in decision['reason'], decision
    assert error_of(host.call(request))['code'] == 'authority-denied'
    assert host.hook('Stop', stop_event(top, project) | {'fullyIdle': False}) == {}
    assert host.hook('Stop', stop_event(sub, project) | {'lastUserInput': ''}) == {}
    assert not list((project / '.agents-control' / 'control' / 'agents').glob('*.json'))
    # The top-level conversation is still served afterwards.
    discover = {'action': 'discover'}
    assert host.hook('PreToolUse', agy_event('PreToolUse', top, project, discover)) == {'decision': 'allow'}
    assert not host.call(discover)['isError']


def test_only_the_first_conversation_of_the_agy_session_is_served(standin) -> None:
    """Fail closed: an unprompted call binds nothing and is denied; a later conversation in the same agy process
    is denied even with a prompt (the documented limit: start agy again)."""
    host = standin()
    project, first, later = host.project, str(uuid.uuid4()), str(uuid.uuid4())
    discover = {'action': 'discover'}
    # A subagent-like conversation (empty lastUserInput in every hook) never becomes the served one.
    assert host.hook('SessionStart', agy_event('SessionStart', first, project, lastUserInput='')) == {}
    decision = host.hook('PreToolUse', agy_event('PreToolUse', first, project, discover, lastUserInput=''))
    assert decision['decision'] == 'deny' and 'start it again' in decision['reason'], decision
    assert host.hook('SessionStart', agy_event('SessionStart', later, project)) == guided(project)
    assert host.hook('PreToolUse', agy_event('PreToolUse', later, project, discover)) == {'decision': 'allow'}
    assert not host.call(discover)['isError']
    other = str(uuid.uuid4())
    assert host.hook('SessionStart', agy_event('SessionStart', other, project)) == {}
    decision = host.hook('PreToolUse', agy_event('PreToolUse', other, project, discover))
    assert decision['decision'] == 'deny' and 'exit agy and start it again' in decision['reason'], decision


def test_a_sessionstart_before_the_host_listens_still_lets_the_top_level_conversation_in(standin) -> None:
    """659 r2 (GraphTraj's host): agy ran the top-level SessionStart before the host listened, so it never reached
    the host. Its first PreToolUse carries the user's prompt and binds the conversation; the native subagent that
    follows (empty lastUserInput, its start reaching the host) is still denied, and nothing runs for it."""
    host = standin()
    project, top, sub = host.project, str(uuid.uuid4()), str(uuid.uuid4())
    # No SessionStart of the top-level conversation reaches the host.
    discover = {'action': 'discover'}
    assert host.hook('PreToolUse', agy_event('PreToolUse', top, project, discover)) == {'decision': 'allow'}
    assert not host.call(discover)['isError']
    assert host.hook('PostToolUse', agy_event('PostToolUse', top, project, discover, error='')) == {}
    assert host.hook('Stop', stop_event(top, project)) == {}
    assert 'conversation-prepare serving=this-conversation' in (project / '.agents-control' / 'host.log').read_text()
    assert host.hook('SessionStart', agy_event('SessionStart', sub, project, lastUserInput='')) == {}
    request = {'action': 'execute', 'feature': 'create',
               'arguments': {'runtime': 'claude', 'instruction': 'Reply with exactly: 659-sub'}}
    decision = host.hook('PreToolUse', agy_event('PreToolUse', sub, project, request, lastUserInput=''))
    assert decision['decision'] == 'deny' and 'not the top-level conversation' in decision['reason'], decision
    assert error_of(host.call(request))['code'] == 'authority-denied'
    assert not list((project / '.agents-control' / 'control' / 'agents').glob('*.json'))


def test_a_subagent_calling_before_its_parent_reached_the_host_binds_nothing(standin) -> None:
    """Neither the parent's SessionStart nor any of its calls reached the host yet: the subagent's unprompted call
    is denied and binds nothing, and the parent's later prompted call is still served."""
    host = standin()
    project, top, sub = host.project, str(uuid.uuid4()), str(uuid.uuid4())
    request = {'action': 'execute', 'feature': 'create',
               'arguments': {'runtime': 'claude', 'instruction': 'Reply with exactly: 659-sub'}}
    assert host.hook('SessionStart', agy_event('SessionStart', sub, project, lastUserInput='')) == {}
    decision = host.hook('PreToolUse', agy_event('PreToolUse', sub, project, request, lastUserInput=''))
    assert decision['decision'] == 'deny', decision
    discover = {'action': 'discover'}
    assert host.hook('PreToolUse', agy_event('PreToolUse', top, project, discover)) == {'decision': 'allow'}
    assert not host.call(discover)['isError']
    decision = host.hook('PreToolUse', agy_event('PreToolUse', sub, project, request, lastUserInput=''))
    assert decision['decision'] == 'deny' and 'not the top-level conversation' in decision['reason'], decision
