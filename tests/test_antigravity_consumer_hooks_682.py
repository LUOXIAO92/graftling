"""A consumer extends the ``antigravity`` child Runtime through public names only (PUBLIC_API.md 1.3, 1.9).

Everything runs against tests/agy_acp_standin.py; no real agy runs. The consumer imports
``AntigravityExecution``, ``AntigravityDriver`` and ``antigravity_child_driver`` from
``graftling.antigravity`` and nothing private.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

import graftling
import graftling.antigravity
from graftling import AgentsError, AgentsResult, Caller
from graftling.antigravity import AntigravityDriver, AntigravityExecution, antigravity_child_driver
from graftling.sessions import JsonlSessionStore
from test_antigravity_acp_678 import Main, agy, requests_of, until  # noqa: F401 - agy is a fixture

ECHO = {'name': 'echo', 'description': 'Echo the text back.',
        'inputSchema': {'type': 'object', 'properties': {'text': {'type': 'string'}}}}


class ConsumerExecution(AntigravityExecution):
    """A consumer's member: its own server name, channel variable, header fields and process log."""

    mcp_server = 'consumer'
    processes: list = []

    def connection_environment(self, address: str) -> dict:
        return {**super().connection_environment(address), 'CONSUMER_CONNECTION': address}

    def archive_collector(self):
        self.extra_fields = {**(self.extra_fields or {}), 'consumer': {'role': 'tester'}}
        return super().archive_collector()

    def record_process(self, pid: int, outcome: dict | None = None) -> None:
        type(self).processes.append((pid, outcome))


def tool_calls(run) -> list:
    """The consumer's own tool for this Agent's child, bound to that Agent."""
    return [(ECHO, lambda arguments: AgentsResult({'echoed': arguments['text'], 'agent': run.agent}))]


def test_the_execution_is_published() -> None:
    contract = Path(graftling.__file__).with_name('PUBLIC_API.md').read_text(encoding='utf-8')
    row = next(line for line in contract.splitlines() if line.startswith('| `graftling.antigravity` |'))
    assert 'AntigravityExecution' in graftling.antigravity.__all__
    assert graftling.antigravity.AntigravityExecution is AntigravityExecution
    assert '`AntigravityExecution`' in row
    assert AntigravityExecution.mcp_server == 'graftling'


def test_a_consumer_execution_serves_its_channel_and_extra_tool_beside_subagents(tmp_path: Path, agy: dict) -> None:
    """execution= and extra_tools= reach agy's session/new; the tool call is routed to the callback."""
    ConsumerExecution.processes = []
    made = Main(tmp_path, config='save_normalized_sessions: true\n')
    made.host.control.drivers['antigravity'] = antigravity_child_driver(
        {}, made.cwd, execution=ConsumerExecution, extra_tools=tool_calls)
    try:
        agent = made('create', runtime='antigravity', instruction='MCP call consumer echo {"text": "hi"}',
                     extra_fields={'host': {'note': 'kept'}})['agent']
        [pending] = until(lambda: made('requests', agent=agent)['result']['requests'])
        assert pending['params']['toolCall']['name'] == 'mcp_consumer_echo'
        [created] = requests_of(agy['state'], 'session/new')
        [server] = created['params']['mcpServers']
        env = {item['name']: item['value'] for item in server['env']}
        assert server['name'] == 'consumer' and server['args'] == ['-I', '-m', 'graftling.mcp']
        assert env['CONSUMER_CONNECTION'] == env['GRAFTLING_CONNECTION']
        assert env['GRAFTLING_NATIVE_RUNTIME'] == 'antigravity' and env['GRAFTLING_MEMBER_RUN']
        assert [tool['name'] for tool in json.loads(env['GRAFTLING_EXTRA_TOOLS'])] == ['echo']
        made('reply', agent=agent, request=pending, response={'optionId': 'allow'})
        done = made.ended(agent)
        assert done['outcome'] == 'completed'
        assert '"echoed": "hi"' in done['last_message'] and agent in done['last_message'], done['last_message']
        [path] = list((made.root / 'sessions').glob('*/session.jsonl'))
        header = JsonlSessionStore(path).header
        assert header['extra_fields'] == {'host': {'note': 'kept'}, 'consumer': {'role': 'tester'}}
        pids = [pid for pid, outcome in ConsumerExecution.processes if outcome is None]
        ends = [outcome for _, outcome in ConsumerExecution.processes if outcome is not None]
        assert pids and len(ends) == 1 and ends[0]['terminal_confirmed'] is True
        # The driver still records the process for the Run besides the consumer's hook.
        assert done['runtime_exit'] == ends[0]
    finally:
        made.stop()


def test_the_default_execution_lists_no_extra_tools(tmp_path: Path, agy: dict) -> None:
    made = Main(tmp_path)
    try:
        agent = made('create', runtime='antigravity', instruction='first task')['agent']
        assert made.ended(agent)['outcome'] == 'completed'
        [created] = requests_of(agy['state'], 'session/new')
        [server] = created['params']['mcpServers']
        assert server['name'] == 'graftling'
        assert [item['name'] for item in server['env']] == [
            'GRAFTLING_CONNECTION', 'GRAFTLING_NATIVE_RUNTIME', 'GRAFTLING_MEMBER_RUN']
    finally:
        made.stop()


class RoleDriver(AntigravityDriver):
    """A consumer's driver that runs each create with its role's launch settings."""

    roles: dict = {}

    def prepare(self, runtime, caller, *, configuration=None, selection=None, workspace=None):
        return super().prepare(runtime, caller, selection=selection, workspace=workspace,
                               settings=self.roles.get(configuration))


def test_role_settings_reach_agys_argv_and_session_mode(tmp_path: Path, agy: dict) -> None:
    """One host driver; each launch gets its own role's sandbox, add_dirs and mode."""
    shared, own = tmp_path / 'shared', tmp_path / 'own'
    made = Main(tmp_path)
    host = antigravity_child_driver({'sandbox': True, 'add_dirs': [str(shared)]}, made.cwd)
    driver = RoleDriver(host.request)
    driver.roles = {'planner': {'mode': 'plan', 'sandbox': False, 'add_dirs': [str(own)]}}
    made.host.control.drivers['antigravity'] = driver
    try:
        planner = made('create', runtime='antigravity', instruction='plan it', configuration='planner')['agent']
        assert made.ended(planner)['outcome'] == 'completed'
        plain = made('create', runtime='antigravity', instruction='do it')['agent']
        assert made.ended(plain)['outcome'] == 'completed'
        calls = [json.loads(line)['argv'] for line in (agy['state'] / 'calls.jsonl').read_text().splitlines()]
        launches = [argv for argv in calls if argv[:2] == ['acp', '--stdio']]
        assert launches == [['acp', '--stdio', '--app-data-dir', 'graftling-children', '--add-dir', str(own)],
                            ['acp', '--stdio', '--app-data-dir', 'graftling-children', '--sandbox', '--add-dir', str(shared)]]
        assert [row['params']['modeId'] for row in requests_of(agy['state'], 'session/set_mode')] == ['plan']
    finally:
        made.stop()


@pytest.mark.parametrize('settings', [{'model': 'x'}, {'mode': ''}, {'sandbox': 'yes'}, {'add_dirs': ['relative']},
                                      ['mode']])
def test_role_settings_are_checked_as_host_settings(tmp_path: Path, agy: dict, settings) -> None:
    driver = antigravity_child_driver({}, tmp_path)
    with pytest.raises(AgentsError) as refused:
        driver.prepare('antigravity', Caller('test', None, None, 'claude'), settings=settings)
    assert refused.value.code == 'invalid-config'


def test_role_settings_keep_the_hosts_other_arguments(tmp_path: Path, agy: dict) -> None:
    """Only the keys a role gives replace the host's; the host's request is untouched."""
    a, b, c = (str(tmp_path / name) for name in 'abc')
    driver = antigravity_child_driver({'sandbox': True, 'add_dirs': [a], 'mode': 'auto'}, tmp_path)
    caller = Caller('test', None, None, 'claude')
    request = driver.prepare('antigravity', caller, settings={'add_dirs': [b, c]})['adapter_request']
    assert request['arguments'] == ['--sandbox', '--add-dir', b, '--add-dir', c] and request['mode'] == 'auto'
    assert driver.prepare('antigravity', caller)['adapter_request']['arguments'] == ['--sandbox', '--add-dir', a]
