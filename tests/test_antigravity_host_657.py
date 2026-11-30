"""The independent Google Antigravity host (657), driven only by stand-ins.

No test starts Antigravity or any of its commands. ``antigravity_standin.py``
plays the Antigravity process: it starts the plugin's MCP server and runs the
plugin's hook commands, as Antigravity's plugin documentation describes. The
facts taken from that documentation without a real run are listed in
``docs/install/antigravity.md``.
"""
from __future__ import annotations

import fnmatch
import json
import os
from pathlib import Path
import queue
import re
import subprocess
import sys
import threading
import time
import uuid

import pytest

from graftling import CODEX_SHELL_EXCLUDE, AgentControl, AgentsError, Caller, bind, child_environment, discover_models
from graftling.antigravity import AntigravityCalls, tool_target
from graftling.antigravity.host import GUIDE, StandaloneCalls, guided_command
from graftling.antigravity.plugin import shell_command
from graftling.calls import Call, current_call
from posix_only import require_posix

SOURCE = Path(__file__).resolve().parents[1] / 'src'
STANDIN = Path(__file__).with_name('antigravity_standin.py')
HOST_ONLY = 'supported only as an interactive host'


def environment(**extra: str) -> dict[str, str]:
    """This test's environment without any channel, data root or Antigravity variable, plus ``extra``."""
    kept = {name: value for name, value in os.environ.items()
            if name not in ('GRAFTLING_CONNECTION', 'GRAPHTRAJ_CLI_CONNECTION', 'GRAFTLING_DATA_ROOT',
                            'GRAFTLING_MEMBER_RUN') and not name.upper().startswith('ANTIGRAVITY_')}
    return {**kept, 'PYTHONPATH': str(SOURCE), **extra}


def configuration(project: Path, *, write: bool = True, env: dict | None = None,
                  options: tuple[str, ...] = ('--no-sidecar',)) -> subprocess.CompletedProcess:
    """Run the public configuration command; by default without the managed Sidecar (674), so no ~/.gemini."""
    return subprocess.run([sys.executable, '-m', 'graftling.antigravity.host', 'configuration',
                           '--project', str(project), *(['--write'] if write else []), *options],
                          capture_output=True, text=True, encoding='utf-8', env=env or environment(), timeout=60)


def files(project: Path) -> dict[str, bytes]:
    """Every file under ``project``, by relative path."""
    return {str(path.relative_to(project)): path.read_bytes() for path in sorted(project.rglob('*')) if path.is_file()}


def plugin_dir(project: Path) -> Path:
    return project / '.agents' / 'plugins' / 'graftling'


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding='utf-8'))


# ---------------------------------------------------------------- configuration


def test_preview_writes_nothing_and_write_is_idempotent(tmp_path: Path) -> None:
    """The preview prints the files and writes none; --write writes them once and again unchanged."""
    project = tmp_path / 'project'
    project.mkdir()
    preview = configuration(project, write=False)
    assert preview.returncode == 0, preview.stderr
    material = json.loads(preview.stdout)
    assert files(project) == {}
    plugin = plugin_dir(project)
    assert sorted(material) == sorted(str(path) for path in (
        project / '.agents-control' / 'antigravity-host.json', plugin / 'plugin.json',
        plugin / 'mcp_config.json', plugin / 'hooks.json', *([plugin / 'register_agentapi.py'] if os.name != 'nt' else [])))

    first = configuration(project)
    assert first.returncode == 0, first.stderr
    written = files(project)
    for path, value in material.items():
        assert (Path(path).read_text(encoding='utf-8') if isinstance(value, str) else read_json(Path(path))) == value
    assert configuration(project).returncode == 0
    assert files(project) == written

    entry = read_json(plugin / 'mcp_config.json')['mcpServers']['graftling']
    assert entry['args'][-3:] == ['serve', '--config', str(project / '.agents-control' / 'antigravity-host.json')]
    assert entry['cwd'] == str(project) and entry['tools'] == {'subagents': {'eager': True}}
    host = read_json(project / '.agents-control' / 'antigravity-host.json')
    assert host == {'root': str(project / '.agents-control'), 'cwd': str(project),
                    'channel_file': str(project / '.agents-control' / 'live' / 'channel.json'), 'settings': {}}


def test_write_keeps_the_users_configuration(tmp_path: Path) -> None:
    """A re-run updates only what it owns: root, channel_file, settings, runtimes and other keys stay."""
    project = tmp_path / 'project'
    project.mkdir()
    assert configuration(project).returncode == 0
    config = project / '.agents-control' / 'antigravity-host.json'
    plugin = plugin_dir(project)
    mine = {**read_json(config), 'root': str(tmp_path / 'data'), 'channel_file': str(tmp_path / 'live.json'),
            'settings': {'worktree_access': 'read'}, 'runtimes': {'dsh': {'sandbox': 'read-only'}}}
    config.write_text(json.dumps(mine), encoding='utf-8')
    servers = read_json(plugin / 'mcp_config.json')
    servers['mcpServers']['other'] = {'command': 'other-server'}
    servers['mcpServers']['graftling']['disabledTools'] = []
    (plugin / 'mcp_config.json').write_text(json.dumps(servers), encoding='utf-8')
    hooks = {**read_json(plugin / 'hooks.json'), 'mine': {'Stop': [{'command': 'true'}]}}
    (plugin / 'hooks.json').write_text(json.dumps(hooks), encoding='utf-8')

    assert configuration(project).returncode == 0
    assert read_json(config) == mine
    servers_after = read_json(plugin / 'mcp_config.json')['mcpServers']
    assert servers_after['other'] == {'command': 'other-server'} and servers_after['graftling']['disabledTools'] == []
    assert read_json(plugin / 'hooks.json')['mine'] == {'Stop': [{'command': 'true'}]}


def test_invalid_json_is_refused_and_nothing_is_written(tmp_path: Path) -> None:
    """An existing file that is not a JSON object stops --write before any file changes."""
    project = tmp_path / 'project'
    plugin = plugin_dir(project)
    plugin.mkdir(parents=True)
    (plugin / 'hooks.json').write_text('{not json', encoding='utf-8')
    done = configuration(project)
    assert done.returncode != 0
    assert str(plugin / 'hooks.json') in done.stderr
    assert files(project) == {str(Path('.agents/plugins/graftling/hooks.json')): b'{not json'}


def test_the_data_root_variable_chooses_where_the_host_keeps_its_files(tmp_path: Path) -> None:
    """GRAFTLING_DATA_ROOT holds the configuration, root and channel; the preview does not create it."""
    project, data = tmp_path / 'project', tmp_path / 'data'
    project.mkdir()
    preview = configuration(project, write=False, env=environment(GRAFTLING_DATA_ROOT=str(data)))
    assert preview.returncode == 0 and not data.exists()
    assert configuration(project, env=environment(GRAFTLING_DATA_ROOT=str(data))).returncode == 0
    host = read_json(data / 'antigravity-host.json')
    assert host['root'] == str(data) and host['channel_file'] == str(data / 'live' / 'channel.json')
    assert not (project / '.agents-control').exists()
    refused = configuration(project, env=environment(GRAFTLING_DATA_ROOT='relative/dir'))
    assert refused.returncode != 0 and 'GRAFTLING_DATA_ROOT' in refused.stderr


# ---------------------------------------------------------------- tool names


@pytest.mark.parametrize('call, expected', [
    ({'name': 'mcp_graftling_graftling_subagents', 'args': {'action': 'discover'}}, ('subagents', {'action': 'discover'})),
    ({'name': 'mcp_graftling_subagents', 'args': {'action': 'discover'}}, ('subagents', {'action': 'discover'})),
    ({'name': 'call_mcp_tool', 'args': {'ServerName': 'graftling_graftling', 'ToolName': 'subagents',
                                        'Arguments': '{"action": "discover"}'}}, ('subagents', {'action': 'discover'})),
    ({'name': 'mcp_graphtraj_subagents', 'args': {}}, None),
    ({'name': 'mcp_other_graftling_subagents', 'args': {}}, None),
    ({'name': 'mcp_graftling_graftling_subagents_x', 'args': {}}, None),
    ({'name': 'call_mcp_tool', 'args': {'ServerName': 'other', 'ToolName': 'subagents', 'Arguments': {}}}, None),
    ({'name': 'run_command', 'args': {'CommandLine': 'mcp_graftling_graftling_subagents'}}, None),
])
def test_only_this_plugins_server_tool_is_associated(call: dict, expected: object) -> None:
    """The namespaced, plain and call_mcp_tool forms of this server's tool match; another server's never does."""
    assert tool_target(call, 'graftling', 'graftling') == expected


def test_the_hook_matcher_covers_every_associated_name(tmp_path: Path) -> None:
    """The matcher (a regular expression) names each form tool_target accepts, and run_command not."""
    project = tmp_path / 'project'
    project.mkdir()
    assert configuration(project).returncode == 0
    hooks = read_json(plugin_dir(project) / 'hooks.json')['graftling']
    for event in ('PreToolUse', 'PostToolUse'):
        matcher = hooks[event][0]['matcher']
        for name in ('mcp_graftling_graftling_subagents', 'mcp_graftling_subagents', 'call_mcp_tool'):
            assert re.fullmatch(matcher, name)
        assert not re.fullmatch(matcher, 'run_command')
    assert all(isinstance(hooks[event], list) and 'command' in hooks[event][0] for event in ('SessionStart', 'Stop'))


# ---------------------------------------------------------------- the stand-in Antigravity


class StandIn:
    """The test's handle on ``antigravity_standin.py`` and the host it started."""

    def __init__(self, project: Path, env: dict | None = None) -> None:
        self.project = project
        self.process = subprocess.Popen([sys.executable, '-P', str(STANDIN), str(plugin_dir(project))],
                                        stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding='utf-8',
                                        env=env or environment())
        self.replies: dict[object, dict] = {}
        self.hooks: dict[str, dict] = {}
        self.closed: queue.Queue = queue.Queue()
        self.changed = threading.Condition()
        threading.Thread(target=self._read, daemon=True).start()
        self.next_id = 0
        self.mcp({'jsonrpc': '2.0', 'id': 'init', 'method': 'initialize', 'params': {'protocolVersion': '2025-06-18'}})

    def _read(self) -> None:
        for line in self.process.stdout:
            document = json.loads(line)
            with self.changed:
                if 'mcp' in document and 'id' in document['mcp']:
                    self.replies[document['mcp']['id']] = document['mcp']
                elif 'hook_result' in document:
                    self.hooks[document['hook_result']] = document
                elif 'spawned' in document:
                    self.hooks[document['spawned']] = document
                elif 'server_closed' in document:
                    self.closed.put(document['server_closed'])
                self.changed.notify_all()

    def send(self, document: dict) -> None:
        self.process.stdin.write(json.dumps(document) + '\n')
        self.process.stdin.flush()

    def _wait(self, table: dict, key: object, seconds: float = 60) -> dict:
        with self.changed:
            assert self.changed.wait_for(lambda: key in table, seconds), f'no answer for {key!r}'
            return table.pop(key)

    def mcp(self, message: dict) -> dict:
        self.send({'mcp': message})
        return self._wait(self.replies, message['id'])

    def start_call(self, arguments: dict) -> object:
        self.next_id += 1
        self.send({'mcp': {'jsonrpc': '2.0', 'id': self.next_id, 'method': 'tools/call',
                           'params': {'name': 'subagents', 'arguments': arguments}}})
        return self.next_id

    def result(self, identity: object) -> dict:
        return self._wait(self.replies, identity)['result']

    def call(self, arguments: dict) -> dict:
        return self.result(self.start_call(arguments))

    def hook(self, event: str, payload: dict, env: dict | None = None, command: str | None = None) -> dict:
        identity = uuid.uuid4().hex
        self.send({'hook': event, 'id': identity, 'input': payload, 'env': env or {},
                   **({'command': command} if command else {})})
        answer = self._wait(self.hooks, identity)
        assert answer['code'] == 0, answer
        return json.loads(answer['stdout'])

    def spawn(self, argv: list[str], env: dict, stderr: Path, cwd: Path | None = None) -> int:
        """Start ``argv`` as the stand-in's own child (a managed Sidecar, 674), in ``cwd``; return its PID."""
        identity = uuid.uuid4().hex
        self.send({'spawn': argv, 'id': identity, 'env': env, 'stderr': str(stderr),
                   **({'cwd': str(cwd)} if cwd else {})})
        return self._wait(self.hooks, identity)['pid']

    def close(self) -> int:
        self.send({'close': True})
        code = self.closed.get(timeout=60)
        self.process.stdin.close()
        self.process.wait(60)
        return code


def tool_event(session: str, arguments: dict, **extra: object) -> dict:
    """A PreToolUse or PostToolUse input for this plugin's tool, as Antigravity documents it."""
    return {'toolCall': {'name': 'mcp_graftling_graftling_subagents', 'args': arguments}, 'stepIdx': 3,
            'conversationId': session, 'workspacePaths': [extra.pop('workspace')], **extra}


@pytest.fixture
def standin(tmp_path: Path):
    """A configured project with its host started by the stand-in; closed at the end."""
    project = tmp_path / 'project'
    project.mkdir()
    assert configuration(project).returncode == 0
    started = []

    def start(env: dict | None = None) -> StandIn:
        host = StandIn(project, env)
        started.append(host)
        return host

    yield start
    for host in started:
        if host.process.poll() is None:
            try:
                host.close()
            except Exception:  # noqa: BLE001 - cleanup only
                host.process.kill()


def host_log(project: Path) -> str:
    path = project / '.agents-control' / 'host.log'
    return path.read_text(encoding='utf-8') if path.exists() else ''


def guided(project: Path) -> dict:
    """What the served conversation's first SessionStart answers while the host has no agentapi (674)."""
    command = shell_command(guided_command(project, project / '.agents-control' / 'antigravity-host.json'))
    return {'injectSteps': [{'systemMessage': {'systemMessage': GUIDE.format(command=command)}}]}


def error_of(result: dict) -> dict:
    assert result['isError'], result
    return result['structuredContent']['error']


def test_a_hooked_conversation_calls_once_and_cleans_up(standin) -> None:
    """SessionStart, PreToolUse, the MCP call, PostToolUse and Stop; the association is used once."""
    host = standin()
    project, session = host.project, str(uuid.uuid4())
    listed = host.mcp({'jsonrpc': '2.0', 'id': 'list', 'method': 'tools/list'})
    assert [tool['name'] for tool in listed['result']['tools']] == ['subagents']
    assert host.hook('SessionStart', {'conversationId': session, 'workspacePaths': [str(project)]}) == guided(project)
    request = {'action': 'discover'}
    # Allow, not auto_approve: the user's own approval rules still decide.
    assert host.hook('PreToolUse', tool_event(session, request, workspace=str(project))) == {'decision': 'allow'}
    result = host.call(request)
    assert not result['isError'], result
    assert host.hook('PostToolUse', tool_event(session, request, workspace=str(project))) == {}
    again = error_of(host.call(request))
    assert again['code'] == 'authority-denied' and 'trustedWorkspaces' not in again['message']
    assert host.hook('Stop', {'conversationId': session, 'workspacePaths': [str(project)], 'fullyIdle': True}) == {}
    assert host.close() == 0
    assert not (project / '.agents-control' / 'live' / 'channel.json').exists()
    assert 'subagents host recorded its children stopped.' in host_log(project)


def test_overlapping_calls_each_end_their_own_and_stop_drops_the_rest(standin) -> None:
    """Two prepared calls are served in any order; an unconsumed one ends with the conversation's Stop."""
    host = standin()
    project, session = host.project, str(uuid.uuid4())
    first, second, third = ({'action': 'discover', 'query': word} for word in ('create', 'wait', 'status'))
    # The host serves only a conversation whose SessionStart reached it (659).
    assert host.hook('SessionStart', {'conversationId': session, 'workspacePaths': [str(project)]}) == guided(project)
    for request in (first, second, third):
        assert host.hook('PreToolUse', tool_event(session, request, workspace=str(project))) == {'decision': 'allow'}
    later, earlier = host.start_call(second), host.start_call(first)
    assert not host.result(later)['isError'] and not host.result(earlier)['isError']
    for request in (first, second):
        assert host.hook('PostToolUse', tool_event(session, request, workspace=str(project))) == {}
        assert error_of(host.call(request))['code'] == 'authority-denied'
    assert host.hook('Stop', {'conversationId': session, 'workspacePaths': [str(project)]}) == {}
    assert error_of(host.call(third))['code'] == 'authority-denied'


def test_a_call_before_any_hook_names_trust_and_the_plugin_once_in_host_log(standin) -> None:
    """Without a hook (an untrusted workspace or a disabled plugin) the call is refused and logged once."""
    host = standin()
    for _ in range(2):
        error = error_of(host.call({'action': 'discover'}))
        assert error['code'] == 'authority-denied'
        assert 'trustedWorkspaces' in error['message'] and 'enabled' in error['message']
    assert host_log(host.project).count('trustedWorkspaces') == 1


def test_an_antigravity_subagent_is_denied_before_its_call(standin) -> None:
    """A conversation whose root (or parent) is another conversation gets deny and no association."""
    host = standin()
    project, session, request = host.project, str(uuid.uuid4()), {'action': 'discover'}
    assert host.hook('SessionStart', {'conversationId': session, 'workspacePaths': [str(project)]}) == guided(project)
    for extra in ({'rootConversationId': str(uuid.uuid4())}, {'parentConversationId': str(uuid.uuid4())}):
        decision = host.hook('PreToolUse', tool_event(session, request, workspace=str(project), **extra))
        assert decision['decision'] == 'deny' and 'subagent' in decision['reason']
        assert error_of(host.call(request))['code'] == 'authority-denied'
    same = host.hook('PreToolUse', tool_event(session, request, workspace=str(project), rootConversationId=session))
    assert same == {'decision': 'allow'}


def test_a_hook_outside_the_hosts_antigravity_process_is_denied(standin) -> None:
    """The same hook command run by another process (here the test itself) cannot associate a call."""
    host = standin()
    project, session, request = host.project, str(uuid.uuid4()), {'action': 'discover'}
    assert host.hook('SessionStart', {'conversationId': session, 'workspacePaths': [str(project)]}) == guided(project)
    command = read_json(plugin_dir(project) / 'hooks.json')['graftling']['PreToolUse'][0]['hooks'][0]['command']
    done = subprocess.run(command, shell=True, cwd=plugin_dir(project), capture_output=True, text=True,
                          encoding='utf-8', env=environment(),
                          input=json.dumps(tool_event(session, request, workspace=str(project))), timeout=60)
    decision = json.loads(done.stdout)
    assert done.returncode == 0 and decision['decision'] == 'deny'
    assert 'was not started by the Antigravity process' in decision['reason']
    assert error_of(host.call(request))['code'] == 'authority-denied'


TOOL_CALL = {'ANTIGRAVITY_SOURCE_METADATA': json.dumps({'tool': 'run_command', 'stepIdx': 7})}


def test_a_hook_run_from_a_tool_call_is_denied(standin) -> None:
    """The hook command run inside a model's tool call (its source metadata names a tool) denies itself."""
    host = standin()
    project, session, request = host.project, str(uuid.uuid4()), {'action': 'discover'}
    decision = host.hook('PreToolUse', tool_event(session, request, workspace=str(project)), env=TOOL_CALL)
    assert decision['decision'] == 'deny' and 'tool call' in decision['reason']
    assert error_of(host.call(request))['code'] == 'authority-denied'


def test_the_host_refuses_a_tool_call_process_that_skips_the_hooks_own_check(standin) -> None:
    """A forged channel call from a tool-call process is refused by the host, which reads its environment."""
    require_posix('the host reads another process environment through KERN_PROCARGS2 or /proc; '
                  'graftling reads none on Windows, where only the hook refuses itself')
    host = standin()
    project, session, request = host.project, str(uuid.uuid4()), {'action': 'discover'}
    assert host.hook('SessionStart', {'conversationId': session, 'workspacePaths': [str(project)]}) == guided(project)
    channel = read_json(project / '.agents-control' / 'live' / 'channel.json')
    forged = {'operation': 'prepare', 'tool': 'subagents', 'session': session, 'cwd': str(project),
              'agent': None, 'request': request}
    code = ('import json, sys\nfrom graftling import AgentsError, connection_operation\n'
            'try:\n    connection_operation(sys.argv[1], json.loads(sys.argv[2]), authenticate=True)\n'
            '    print(json.dumps({"decision": "allow"}))\n'
            'except AgentsError as error:\n    print(json.dumps({"decision": "deny", "reason": error.message}))\n')
    forger = subprocess.list2cmdline if sys.platform == 'win32' else __import__('shlex').join
    command = forger([sys.executable, '-c', code, channel['address'], json.dumps(forged)])
    decision = host.hook('PreToolUse', {}, env=TOOL_CALL, command=command)
    assert decision['decision'] == 'deny' and 'names a tool call' in decision['reason']
    assert error_of(host.call(request))['code'] == 'authority-denied'


@pytest.mark.parametrize('variable', ['GRAFTLING_CONNECTION', 'GRAPHTRAJ_CLI_CONNECTION'])
def test_a_managed_child_cannot_start_the_host(standin, variable: str) -> None:
    """Started with a managed child's owner channel, the host serves only its refusal and logs it."""
    host = standin(environment(**{variable: 'owner-channel'}))
    error = error_of(host.call({'action': 'discover'}))
    assert error['code'] == 'authority-denied' and variable in error['message']
    assert variable in host_log(host.project)
    assert not (host.project / '.agents-control' / 'live' / 'channel.json').exists()


def test_a_second_host_for_the_project_is_busy(standin) -> None:
    """While one host serves the project, another start answers host-busy."""
    first = standin()
    second = standin()
    assert error_of(second.call({'action': 'discover'}))['code'] == 'host-busy'
    session = str(uuid.uuid4())
    assert first.hook('SessionStart', {'conversationId': session, 'workspacePaths': [str(first.project)]}) == guided(first.project)
    assert first.hook('PreToolUse', tool_event(session, {'action': 'discover'}, workspace=str(first.project))) \
        == {'decision': 'allow'}


# ---------------------------------------------------------------- notices


class Driver:
    """A child that runs until the test ends it; its end is the notice under test."""

    def __init__(self) -> None:
        self.runs: dict[str, object] = {}

    def end(self, agent: str) -> None:
        self.runs[agent].events.finished('completed', last_message='done')

    def prepare(self, runtime, caller, **options):
        return {'runtime': runtime}

    def require_available(self, connection) -> None:
        """Nothing to check."""

    def start(self, run) -> None:
        run.events.session('native-' + run.agent[-6:])
        self.runs[run.agent] = run

    def interrupt(self, run) -> bool:
        return True

    def requests(self, run) -> list:
        return []

    def reply(self, run, request, response) -> dict:
        return {}


def associated(calls: AntigravityCalls, session: str, request: dict, cancelled: bool = False) -> dict:
    """One hooked call; ``cancelled`` drops the result as the MCP server does for a cancelled call."""
    calls.context({'operation': 'prepare', 'tool': 'subagents', 'session': session, 'cwd': str(calls.cwd),
                   'agent': None, 'request': request})
    call = Call()
    with current_call(call):
        result = calls.call(request)
    if cancelled:
        for discard in call.discards:
            discard()
    return result.document


def test_a_cancelled_result_returns_its_notice_to_the_next_result_once(tmp_path: Path) -> None:
    """main_notices goes back to pending when its call is cancelled, then arrives once."""
    calls = StandaloneCalls(tmp_path / 'data', tmp_path, {}, {})
    driver = calls.control.drivers['claude'] = Driver()
    session = str(uuid.uuid4())
    calls.context({'operation': 'start', 'session': session})
    created = associated(calls, session, {'action': 'execute', 'feature': 'create',
                                          'arguments': {'runtime': 'claude', 'instruction': 'work'}})
    agent = created['result']['agent']
    assert 'main_notices' not in created
    driver.end(agent)
    deadline = time.monotonic() + 10
    while not calls.queue.get(session) and time.monotonic() < deadline:
        time.sleep(0.02)
    discover = {'action': 'discover'}
    lost = associated(calls, session, discover, cancelled=True)
    assert [notice['event']['alias'] for notice in lost['main_notices']] == [agent]
    shown = associated(calls, session, discover)
    assert [notice['id'] for notice in shown['main_notices']] == [notice['id'] for notice in lost['main_notices']]
    assert 'main_notices' not in associated(calls, session, discover)


def test_wait_takes_the_end_and_it_is_not_queued_again(tmp_path: Path) -> None:
    """A Main waiting on its child receives the end there, not again as main_notices."""
    calls = StandaloneCalls(tmp_path / 'data', tmp_path, {}, {})
    driver = calls.control.drivers['claude'] = Driver()
    session = str(uuid.uuid4())
    calls.context({'operation': 'start', 'session': session})
    created = associated(calls, session, {'action': 'execute', 'feature': 'create',
                                          'arguments': {'runtime': 'claude', 'instruction': 'work'}})
    agent = created['result']['agent']
    threading.Timer(0.3, driver.end, args=(agent,)).start()
    waited = associated(calls, session, {'action': 'execute', 'feature': 'wait',
                                         'arguments': {'agent': agent, 'timeout_seconds': 10}})
    assert not waited.get('error'), waited
    assert 'main_notices' not in associated(calls, session, {'action': 'discover'})


# ---------------------------------------------------------------- Antigravity is never a child


class Untouched:
    """A driver that must never prepare or start anything."""

    def prepare(self, *arguments, **options):
        raise AssertionError('driver.prepare was used')

    def start(self, run) -> None:
        raise AssertionError('driver.start was used')


@pytest.mark.parametrize('runtime', ['antigravity', 'Antigravity'])
def test_create_and_models_refuse_antigravity_before_anything_starts(tmp_path: Path, runtime: str) -> None:
    root = tmp_path / 'data'
    control = AgentControl(root, {'claude': Untouched()})
    call = bind(control, Caller('test', None, str(uuid.uuid4())))
    for request in ({'action': 'create', 'runtime': runtime, 'instruction': 'work'},
                    {'action': 'models', 'runtime': runtime}):
        result = call(request)
        assert result.failed and result.document['error']['code'] == 'unsupported-runtime'
        assert HOST_ONLY in result.document['error']['message']
    assert not root.exists() or not any(root.rglob('*'))


def test_no_driver_may_be_registered_for_antigravity(tmp_path: Path) -> None:
    with pytest.raises(AgentsError) as refused:
        AgentControl(tmp_path, {'antigravity': Untouched()})
    assert refused.value.code == 'unsupported-runtime' and HOST_ONLY in refused.value.message


@pytest.mark.parametrize('text', [
    'connections:\n  ag:\n    runtime: antigravity\n',
    'presets:\n  ag:\n    runtime: antigravity\n',
])
def test_connections_and_presets_naming_antigravity_are_invalid(tmp_path: Path, text: str) -> None:
    root = tmp_path / 'data'
    root.mkdir()
    (root / 'config.yml').write_text(text, encoding='utf-8')
    control = AgentControl(root, {'claude': Untouched()})
    result = bind(control, Caller('test', None, str(uuid.uuid4())))(
        {'action': 'create', 'runtime': 'claude', 'instruction': 'work'})
    assert result.failed and result.document['error']['code'] == 'invalid-config'
    assert HOST_ONLY in result.document['error']['message']
    with pytest.raises(AgentsError) as refused:
        control.require_connections()
    assert refused.value.code == 'invalid-config'


def test_every_hosts_child_runtimes_refuse_antigravity(tmp_path: Path) -> None:
    from graftling.claude.host import runtime_drivers as claude_runtimes
    from graftling.codex.host import runtime_drivers as codex_runtimes
    from graftling.dsh.host import read_configuration as dsh_configuration
    from graftling.pi.host import read_configuration as pi_configuration

    for build in (lambda: claude_runtimes(tmp_path, {}, {'antigravity': {}}, tmp_path),
                  lambda: codex_runtimes({'runtimes': {'antigravity': {}}}, tmp_path),
                  lambda: StandaloneCalls(tmp_path / 'data', tmp_path, {}, {'antigravity': {}})):
        with pytest.raises(AgentsError) as refused:
            build()
        assert refused.value.code == 'unsupported-runtime' and HOST_ONLY in refused.value.message
    for read in (dsh_configuration, pi_configuration):
        with pytest.raises(ValueError, match=HOST_ONLY):
            read({'root': str(tmp_path), 'antigravity': {}})
    with pytest.raises(ValueError, match=HOST_ONLY):
        discover_models({'runtime': 'antigravity'})


# ---------------------------------------------------------------- environment


ANTIGRAVITY_NAMES = ('ANTIGRAVITY_LS_ADDRESS', 'ANTIGRAVITY_CSRF_TOKEN', 'ANTIGRAVITY_AGENT',
                     'ANTIGRAVITY_AGENTAPI_EXE', 'ANTIGRAVITY_SOURCE_METADATA')


def test_children_never_receive_antigravity_variables() -> None:
    """Every launch path's environment rule drops ANTIGRAVITY_*, even a declared or keyed name."""
    parent = {'PATH': '/bin', **{name: 'x' for name in ANTIGRAVITY_NAMES}, 'antigravity_lower': 'x'}
    child = child_environment(parent, api_key_env='ANTIGRAVITY_CSRF_TOKEN', declared=list(ANTIGRAVITY_NAMES))
    assert child == {'PATH': '/bin'}


def test_codex_tool_shells_exclude_antigravity_variables() -> None:
    """Codex's exclude globs, which ignore case, match every ANTIGRAVITY_* name."""
    for name in ANTIGRAVITY_NAMES:
        assert any(fnmatch.fnmatchcase(name.upper(), pattern.upper()) for pattern in CODEX_SHELL_EXCLUDE), name
    assert 'ANTIGRAVITY_*' in CODEX_SHELL_EXCLUDE
