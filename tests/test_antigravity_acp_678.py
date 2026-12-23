"""The ``antigravity`` child Runtime (678): managed ``agy acp`` members, against a stand-in agy only.

tests/agy_acp_standin.py serves ACP over stdio in the shapes the real ``agy acp`` 1.5.20
answered in the 678 probes; no real Antigravity runs and no quota is used. Each test drives the Claude Code host's backend (``IndependentCalls``)
with ``runtimes.antigravity`` through the public ``subagents`` features.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import time
from typing import Any, Callable
from uuid import uuid4

import pytest

from graftling import AgentsError
from graftling.approval import check_reply
from graftling.antigravity.driver import AntigravityDriver, antigravity_child_driver
from graftling.claude.host import IndependentCalls
from graftling.connection import connection_operation
from graftling.sessions.archive import JsonlSessionStore
from graftling.sessions.protocol import validate_session
from posix_only import posix_only
from test_windows_emulation_619 import emulated

STANDIN = Path(__file__).with_name('agy_acp_standin.py')


def install_agy(folder: Path, state: Path) -> Path:
    """A launcher named agy that runs the stand-in (a ``.cmd`` on Windows, a shell script elsewhere)."""
    folder.mkdir(parents=True, exist_ok=True)
    if os.name == 'nt':
        launcher = folder / 'agy.cmd'
        launcher.write_text(f'@"{sys.executable}" "{STANDIN}" --state "{state}" %*\r\n', encoding='utf-8')
    else:
        launcher = folder / 'agy'
        launcher.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{STANDIN}" --state "{state}" "$@"\n',
                            encoding='utf-8')
        launcher.chmod(0o755)
    return launcher


@pytest.fixture
def agy(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict:
    state = tmp_path / 'agy-state'
    launcher = install_agy(tmp_path / 'bin', state)
    monkeypatch.setenv('PATH', str(launcher.parent) + os.pathsep + os.environ.get('PATH', ''))
    # A host running inside Antigravity has these; no child may receive one.
    monkeypatch.setenv('ANTIGRAVITY_LS_ADDRESS', '127.0.0.1:1')
    monkeypatch.setenv('ANTIGRAVITY_CSRF_TOKEN', 'secret-csrf')
    # An inherited channel (this host's own, were it a child) never reaches agy.
    monkeypatch.setenv('GRAFTLING_CONNECTION', str(tmp_path / 'inherited-channel'))
    return {'state': state, 'launcher': launcher}


def requests_of(state: Path, method: str) -> list[dict]:
    path = state / 'requests.jsonl'
    if not path.exists():
        return []
    rows = [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines()]
    return [row for row in rows if row['method'] == method]


def until(check: Callable[[], Any], timeout: float = 20.0) -> Any:
    """``check()``'s first truthy value within ``timeout`` seconds."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = check()
        if value:
            return value
        time.sleep(0.05)
    raise AssertionError('timed out')


class Main:
    """The Claude Code host's backend with an antigravity child Runtime, called as its Main."""

    def __init__(self, tmp_path: Path, settings: dict | None = None, config: str | None = None) -> None:
        self.root = tmp_path / 'agents'
        self.root.mkdir(exist_ok=True)
        if config is not None:
            (self.root / 'config.yml').write_text(config, encoding='utf-8')
        self.cwd = tmp_path / 'project'
        self.cwd.mkdir(exist_ok=True)
        self.host = IndependentCalls(self.root, self.cwd, {}, {'antigravity': settings or {}})
        self.call = self.host.make_call(str(uuid4()), self.cwd)

    def __call__(self, feature: str, **arguments) -> dict:
        result = self.call('subagents', {'action': 'execute', 'feature': feature, 'arguments': arguments})
        assert not result.failed, result.document
        return result.document

    def failing(self, feature: str, **arguments) -> dict:
        result = self.call('subagents', {'action': 'execute', 'feature': feature, 'arguments': arguments})
        assert result.failed, result.document
        return result.document['error']

    def ended(self, agent: str) -> dict:
        """The Agent's next end; a wait that returns for a request it still lists is repeated."""
        deadline = time.monotonic() + 20
        while True:
            result = self('wait', agent=agent, timeout_seconds=20)['result']
            if 'last_result' in result or time.monotonic() > deadline:
                assert 'last_result' in result, result
                return result['last_result']
            time.sleep(0.05)

    def stop(self) -> None:
        for owned in self.host.control.interrupt_owned():
            deadline = time.monotonic() + 15
            while self.host.control.owns_running(owned) and time.monotonic() < deadline:
                time.sleep(0.05)


@pytest.fixture
def main(tmp_path: Path, agy: dict):
    made = Main(tmp_path)
    yield made
    made.stop()


def test_create_runs_agy_acp_and_continues_the_same_session(main: Main, agy: dict) -> None:
    """create, a second turn by send and resume all run one native Session; the last two load it."""
    agent = main('create', runtime='antigravity', instruction='first task')['agent']
    first = main.ended(agent)
    assert (first['outcome'], first['last_message']) == ('completed', 'standin: first task')
    main('send', agent=agent, message='second task')
    assert main.ended(agent)['last_message'] == 'standin: second task'
    main('resume', agent=agent, message='third task')
    assert main.ended(agent)['last_message'] == 'standin: third task'
    [created] = requests_of(agy['state'], 'session/new')
    loads = requests_of(agy['state'], 'session/load')
    session = until(lambda: [row for row in requests_of(agy['state'], 'session/prompt')])[0]['params']['sessionId']
    assert [row['params']['sessionId'] for row in loads] == [session, session]
    assert Path(created['params']['cwd']).resolve() == main.cwd.resolve()
    [node] = main('status')['result']['agents']
    assert (node['runtime'], node['state']) == ('antigravity', 'standby')
    # Only the unmodified agy acp entry ran, with no ANTIGRAVITY_* variable and with the member marker.
    calls = [json.loads(line) for line in (agy['state'] / 'calls.jsonl').read_text().splitlines()]
    assert {tuple(call['argv']) for call in calls} == {('acp', '--stdio', '--app-data-dir', 'graftling-children')}
    for call in calls:
        assert not [name for name in call['env_names'] if name.upper().startswith('ANTIGRAVITY_')]
        assert 'GRAFTLING_MEMBER_RUN' in call['env_names']
        assert 'GRAFTLING_CONNECTION' not in call['env_names']
    main('retire', agent=agent)
    assert main('status')['result']['agents'] == [] or all(
        item['agent'] != agent or item.get('retired_at') for item in main('status')['result']['agents'])


def test_models_come_from_agy_and_a_requested_model_runs_exactly(main: Main, agy: dict) -> None:
    """models asks agy itself; create runs the named model via session/set_model and never another one."""
    [listed] = main('models', runtime='antigravity')['result']['connections']
    assert listed['status'] == 'available'
    assert [model['id'] for group in listed['groups'] for model in group['models']] == [
        'gemini-4-neon-high', 'gemini-4-neon-low', 'gemini-4-neon-medium',
        'claude-sonnet-5-5-high', 'claude-sonnet-5-5-low', 'claude-sonnet-5-5-medium']
    assert {group['provider'] for group in listed['groups']} == {'antigravity'}
    agent = main('create', runtime='antigravity', instruction='hello', model='claude-sonnet-5-5-low')['agent']
    assert main.ended(agent)['outcome'] == 'completed'
    assert [row['params']['modelId'] for row in requests_of(agy['state'], 'session/set_model')] == [
        'claude-sonnet-5-5-low']
    error = main.failing('create', runtime='antigravity', instruction='hello', model='gemini-0-imaginary')
    assert error['code'] == 'invalid-model'


def test_reasoning_effort_is_agys_thought_level(main: Main, agy: dict) -> None:
    """An effort sets agy's thought_level option; a model id naming another level contradicts it."""
    agent = main('create', runtime='antigravity', instruction='hello', reasoning_effort='low')['agent']
    assert main.ended(agent)['outcome'] == 'completed'
    [option] = requests_of(agy['state'], 'session/set_config_option')
    assert (option['params']['configId'], option['params']['value']) == ('thought_level', 'low')
    assert main('status', agent=agent)['result']['resolved_model'] == 'gemini-4-neon-low'
    error = main.failing('create', runtime='antigravity', instruction='hello', model='gemini-4-neon-high',
                         reasoning_effort='low')
    assert error['code'] == 'invalid-reasoning-effort'


def test_the_member_mcp_server_carries_its_own_authenticated_connection(main: Main, agy: dict) -> None:
    """agy starts this member's graftling MCP server in its own tree; only that tree may use the channel."""
    request = json.dumps({'action': 'execute', 'feature': 'status', 'arguments': {}})
    agent = main('create', runtime='antigravity', instruction=f'MCP call graftling subagents {request}')['agent']
    # agy asks before every MCP tool call too.
    [pending] = until(lambda: main('requests', agent=agent)['result']['requests'])
    assert pending['params']['toolCall']['name'] == 'mcp_graftling_subagents'
    [created] = requests_of(agy['state'], 'session/new')
    [server] = created['params']['mcpServers']
    env = {item['name']: item['value'] for item in server['env']}
    assert server['name'] == 'graftling' and server['args'] == ['-I', '-m', 'graftling.mcp']
    assert env['GRAFTLING_NATIVE_RUNTIME'] == 'antigravity'
    # While the execution and its channel live, the address alone grants nothing to a process
    # outside the member's agy tree, such as this test.
    with pytest.raises(AgentsError) as refused:
        connection_operation(env['GRAFTLING_CONNECTION'], {'tool': 'subagents', 'arguments': json.loads(request)},
                             authenticate=True, await_accepted=True)
    assert refused.value.code == 'authority-denied', refused.value
    main('reply', agent=agent, request=pending, response={'optionId': 'allow'})
    done = main.ended(agent)
    assert done['outcome'] == 'completed'
    assert '"agents"' in done['last_message'] and 'error' not in done['last_message'], done['last_message']


def shell(command: str) -> str:
    return f'Use your shell/terminal tool to run exactly: {command}  Then reply done.'


def test_a_permission_request_waits_for_the_parent_and_is_answered_once(main: Main, agy: dict) -> None:
    """request_permission is held as a request; only allow_once may approve it; the reply reaches agy."""
    target = main.cwd / 'made.txt'
    agent = main('create', runtime='antigravity', instruction=shell(f'echo made > {target.name}'))['agent']
    [pending] = until(lambda: main('requests', agent=agent)['result']['requests'])
    assert pending['method'] == 'session/request_permission'
    assert [(option['optionId'], option['kind']) for option in pending['params']['options']] == [
        ('allow', 'allow_once'), ('deny', 'reject_once')]
    assert pending['params']['toolCall']['rawInput']['CommandLine'] == f'echo made > {target.name}'
    assert not target.exists()
    error = main.failing('reply', agent=agent, request=pending, response={'optionId': 'not-offered'})
    assert error['code'] == 'invalid-input'
    receipt = main('reply', agent=agent, request=pending, response={'optionId': 'allow'})['result']
    assert receipt['reply_status'] == 'answered'
    assert main.ended(agent)['last_message'] == 'done'
    assert target.read_text().strip() == 'made'


def test_a_parent_may_not_approve_more_than_one_request() -> None:
    """ACP's allow_always is never a parent's reply; allow_once and a reject option are."""
    request = {'method': 'session/request_permission', 'params': {'options': [
        {'optionId': 'once', 'kind': 'allow_once'}, {'optionId': 'always', 'kind': 'allow_always'},
        {'optionId': 'no', 'kind': 'reject_once'}]}}
    with pytest.raises(AgentsError) as refused:
        check_reply(request, {'optionId': 'always'})
    assert refused.value.code == 'authority-denied'
    check_reply(request, {'optionId': 'once'})
    check_reply(request, {'optionId': 'no'})


def test_a_declined_permission_runs_nothing(main: Main, agy: dict) -> None:
    target = main.cwd / 'never.txt'
    agent = main('create', runtime='antigravity', instruction=shell(f'echo x > {target.name}'))['agent']
    [pending] = until(lambda: main('requests', agent=agent)['result']['requests'])
    main('reply', agent=agent, request=pending, response={'outcome': 'cancelled'})
    assert main.ended(agent)['last_message'] == 'rejected'
    assert not target.exists()


def test_interrupt_cancels_the_turn_and_keeps_control_until_agy_ended(main: Main, agy: dict) -> None:
    agent = main('create', runtime='antigravity', instruction='Count from 1 to 300')['agent']
    until(lambda: requests_of(agy['state'], 'session/prompt'))
    time.sleep(0.3)
    main('interrupt', agent=agent)
    ended = main.ended(agent)
    assert ended['outcome'] == 'interrupted'
    assert ended.get('terminal_confirmed', True) is not False
    assert requests_of(agy['state'], 'session/cancel')


def test_interrupt_with_a_pending_permission_answers_it_cancelled(main: Main, agy: dict) -> None:
    agent = main('create', runtime='antigravity', instruction=shell('sleep 30'))['agent']
    until(lambda: main('requests', agent=agent)['result']['requests'])
    main('interrupt', agent=agent)
    assert main.ended(agent)['outcome'] == 'interrupted'
    # The next run of the same Session works.
    main('send', agent=agent, message='after')
    assert main.ended(agent)['last_message'] == 'standin: after'


def test_a_connection_naming_a_key_or_endpoint_is_refused(tmp_path: Path, agy: dict) -> None:
    made = Main(tmp_path, config='connections:\n  ag:\n    runtime: antigravity\n    api_key_env: SOME_KEY\n')
    try:
        error = made.failing('create', runtime='antigravity', instruction='hello')
        assert error['code'] == 'invalid-config' and 'own login' in error['message']
    finally:
        made.stop()


def test_session_v5_archive_keeps_conversation_thinking_tools_model_and_split_usage(tmp_path: Path,
                                                                                     agy: dict) -> None:
    made = Main(tmp_path, config='save_normalized_sessions: true\n')
    try:
        agent = made('create', runtime='antigravity', instruction=shell('echo hi'),
                     model='claude-sonnet-5-5-low')['agent']
        [pending] = until(lambda: made('requests', agent=agent)['result']['requests'])
        made('reply', agent=agent, request=pending, response={'optionId': 'allow'})
        assert made.ended(agent)['outcome'] == 'completed'
        made('send', agent=agent, message='second')
        assert made.ended(agent)['last_message'] == 'standin: second'
        read = made('session_read', agent=agent, content='all', start=0)['result']
        kinds = [item['event']['type'] for item in read['events']]
        assert kinds.count('turn/start') == 2 and 'tool/call' in kinds and 'tool/result' in kinds
        paths = list((made.root / 'sessions').glob('*/session.jsonl'))
        [path] = paths
        store = JsonlSessionStore(path)
        validate_session(store.header, store.events())
        assert store.header['native']['runtime'] == 'antigravity' and store.header['origin'] == 'subagent'
        assistants = [event for event in store.events() if event['type'] == 'assistant/message']
        assert {event['data']['message']['source']['model'] for event in assistants} == {'claude-sonnet-5-5-low'}
        [call] = [event for event in store.events() if event['type'] == 'tool/call']
        assert (call['data']['name'], json.loads(call['data']['arguments'])['CommandLine']) == ('run_command', 'echo hi')
        assert any(block['type'] == 'reasoning' for event in assistants for block in event['data']['message']['content'])
        usage = [event['data']['usage'] for event in assistants if 'usage' in event['data']]
        prompt = shell('echo hi')
        # agy's input and cached reads are disjoint already (their sum with output is the total).
        assert usage[0] == {'inputTokens': 100 + len(prompt), 'outputTokens': 7, 'cacheReadTokens': 40,
                            'cacheWriteTokens': 0, 'reasoningTokens': 3, 'totalTokens': 147 + len(prompt)}
        users = [event['data']['content'][0]['text'] for event in store.events() if event['type'] == 'user/message']
        assert users == [prompt, 'second']
    finally:
        made.stop()


REVIEWER = 'import json, sys\nsys.stdin.read()\nprint(json.dumps({"decision": "allow", "reason": "fine"}))\n'


def reviewed_config(tmp_path: Path) -> str:
    (tmp_path / 'reviewer.py').write_text(REVIEWER, encoding='utf-8')
    return (f'reviewers:\n  checker:\n    command: [{sys.executable}, {tmp_path}/reviewer.py]\n'
            'connections:\n  ag:\n    runtime: antigravity\n    review: checker\n')


def test_a_reviewer_allows_a_call_but_never_running_it_outside_agys_sandbox(tmp_path: Path, agy: dict) -> None:
    """Under --sandbox agy asks for the sandboxed run, then again with BypassSandbox.

    The reviewer's allow answers the first itself; the second is held for the parent.
    """
    made = Main(tmp_path, {'sandbox': True}, config=reviewed_config(tmp_path))
    try:
        agent = made('create', runtime='antigravity', instruction=shell('echo x > out.txt'))['agent']
        [pending] = until(lambda: made('requests', agent=agent)['result']['requests'])
        assert pending['params']['toolCall']['rawInput']['BypassSandbox'] is True
        assert pending['params']['review']['decision'] == 'allow'
        reviewed = [json.loads(line)['decision'] for path in made.root.rglob('review.jsonl')
                    for line in path.read_text().splitlines()]
        assert reviewed == ['allow', 'allow']
        made('reply', agent=agent, request=pending, response={'optionId': 'deny'})
        assert made.ended(agent)['last_message'] == 'rejected'
        assert not (made.cwd / 'out.txt').exists()
        calls = [json.loads(line) for line in (agy['state'] / 'calls.jsonl').read_text().splitlines()]
        assert {tuple(call['argv']) for call in calls if call['argv'][:1] == ['acp']
                and '--help' not in call['argv']} == {('acp', '--stdio', '--app-data-dir', 'graftling-children', '--sandbox')}
    finally:
        made.stop()


def test_a_reviewer_allow_answers_agy_without_the_parent(tmp_path: Path, agy: dict) -> None:
    made = Main(tmp_path, config=reviewed_config(tmp_path))
    try:
        agent = made('create', runtime='antigravity', instruction=shell('echo reviewed > r.txt'))['agent']
        assert made.ended(agent)['last_message'] == 'done'
        assert (made.cwd / 'r.txt').read_text().strip() == 'reviewed'
    finally:
        made.stop()


def test_models_ask_the_hosts_configured_agy(tmp_path: Path, agy: dict, monkeypatch: pytest.MonkeyPatch) -> None:
    """With runtimes.antigravity.executable set, models and create's model check ask that agy, not PATH's."""
    monkeypatch.setenv('PATH', os.pathsep.join(part for part in os.environ['PATH'].split(os.pathsep)
                                               if Path(part) != agy['launcher'].parent))
    made = Main(tmp_path, {'executable': str(agy['launcher'])})
    try:
        [listed] = made('models', runtime='antigravity')['result']['connections']
        assert listed['status'] == 'available' and listed['groups']
        agent = made('create', runtime='antigravity', instruction='hello', model='gemini-4-neon-low')['agent']
        assert made.ended(agent)['outcome'] == 'completed'
    finally:
        made.stop()


def test_host_settings_are_checked_at_start(tmp_path: Path, agy: dict) -> None:
    with pytest.raises(AgentsError) as refused:
        antigravity_child_driver({'unknown': 1}, tmp_path)
    assert refused.value.code == 'invalid-config'
    with pytest.raises(AgentsError) as refused:
        antigravity_child_driver({'executable': str(tmp_path / 'missing-agy')}, tmp_path)
    assert refused.value.code == 'runtime-unavailable'
    driver = antigravity_child_driver({'sandbox': True, 'add_dirs': [str(tmp_path)]}, tmp_path)
    assert isinstance(driver, AntigravityDriver)


@posix_only('emulates Windows on a POSIX host; the Windows runner starts the .cmd launcher for real')
def test_windows_runs_a_cmd_launcher_through_cmd_with_fixed_arguments(tmp_path: Path) -> None:
    """Under the per-module Windows emulation an agy.cmd runs through cmd.exe with graftling's fixed arguments.

    No public seam shows the command line without starting a Windows job, so this reads it from
    the launch helper; on Windows the stand-in tests above start agy.cmd through the driver itself.
    """
    report = emulated(
        'os.environ["COMSPEC"] = r"C:\\Windows\\System32\\cmd.exe"\n'
        'from graftling.antigravity.acp import agy_argv\n'
        'print(json.dumps({"cmd": agy_argv(r"C:\\npm\\agy.cmd", ["--sandbox"]),\n'
        '                  "exe": agy_argv(r"C:\\agy\\agy.exe")}))\n',
        tmp_path,
    )
    assert report == {'cmd': ['C:\\Windows\\System32\\cmd.exe', '/d', '/s', '/c', 'C:\\npm\\agy.cmd', 'acp',
                              '--stdio', '--sandbox'],
                      'exe': ['C:\\agy\\agy.exe', 'acp', '--stdio']}
