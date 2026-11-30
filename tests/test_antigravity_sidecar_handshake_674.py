"""A host started without agentapi gets it from a managed Sidecar or a FIFO handshake (674).

Real ``agy`` starts the plugin's MCP server with no ``ANTIGRAVITY_*`` variable and
no ``agentapi`` on ``PATH`` (Task 672). Stand-ins only: ``antigravity_standin.py``
plays the Antigravity process (it starts the server, runs hooks and commands, and
starts the Sidecar as its own child) and ``agentapi_standin.py`` plays ``agentapi``.
No test starts Antigravity, ``agy`` or the real ``agentapi``, and none touches the
real ``~/.gemini``: ``HOME`` and ``--gemini-config-dir`` point into the test's
temporary directory.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import signal
import stat
import subprocess
import sys
import threading
import time
import uuid

import pytest

import graftling
import graftling.antigravity
from graftling import AgentsError
from graftling.antigravity import AgentapiHandshake, handshake_paths, register_agentapi, sidecar_id
from graftling.antigravity.host import StandaloneCalls, host_command
from graftling.antigravity.plugin import shell_command
from graftling.connection import worker_connection
from graftling.process import process_alive
from posix_only import require_posix
from test_antigravity_host_657 import (  # noqa: F401 - standin is a fixture
    Driver, associated, configuration, environment, guided, host_log, plugin_dir, read_json, standin, tool_event,
)
from test_antigravity_notice_push_670 import SERVER, STANDIN as AGENTAPI_STANDIN, sent, until

TOKEN = 'csrf-stand-in-674-not-a-real-token'
LS = '127.0.0.1:9'
CREATE = {'action': 'execute', 'feature': 'create', 'arguments': {'runtime': 'claude', 'instruction': 'work'}}
DISCOVER = {'action': 'discover'}


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


@pytest.fixture
def agentapi(tmp_path: Path) -> Path:
    """The stand-in ``agentapi``, recording digests of the values it gets rather than the values."""
    require_posix('FIFOs and a #! stand-in agentapi')
    directory = tmp_path / 'agentapi-bin'
    directory.mkdir()
    executable = directory / 'agentapi'
    executable.write_text(f'#!{sys.executable}\n' + AGENTAPI_STANDIN.read_text(encoding='utf-8'), encoding='utf-8')
    executable.chmod(0o755)
    (directory / 'digest').touch()
    return directory


def variables(directory: Path, **extra: str) -> dict[str, str]:
    """What Antigravity gives a Sidecar or a conversation's run_command, with the stand-in as agentapi."""
    return {'ANTIGRAVITY_AGENTAPI_EXE': str(directory / 'agentapi'), 'ANTIGRAVITY_LS_ADDRESS': LS,
            'ANTIGRAVITY_CSRF_TOKEN': TOKEN, **extra}


def received(directory: Path) -> dict[str, str]:
    """The digests of the three variables a send-message must get."""
    return {name: digest(value) for name, value in variables(directory).items()}


def no_token_anywhere(*roots: Path) -> None:
    """No regular file below ``roots`` holds the token (FIFOs and other entries are not files)."""
    for root in roots:
        for path in root.rglob('*'):
            if path.is_file() and not path.is_symlink():
                assert TOKEN.encode() not in path.read_bytes(), path


def served_host(standin, tmp_path: Path, project: Path, home: Path):  # noqa: F811
    """The real serve under the stand-in Antigravity, started with no ANTIGRAVITY_* and no agentapi on PATH."""
    script = tmp_path / 'serve.py'
    script.write_text(SERVER, encoding='utf-8')
    servers = read_json(plugin_dir(project) / 'mcp_config.json')
    entry = servers['mcpServers']['graftling']
    entry['args'] = ['-P', str(script), str(tmp_path), *entry['args'][entry['args'].index('serve'):]]
    (plugin_dir(project) / 'mcp_config.json').write_text(json.dumps(servers), encoding='utf-8')
    env = environment(HOME=str(home))
    assert not [name for name in env if name.upper().startswith('ANTIGRAVITY_')]
    assert shutil.which('agentapi', path=env.get('PATH')) is None
    return standin(env)


def run_under(host, command: str, env: dict) -> dict:
    """Run ``command`` through the shell as a child of the stand-in Antigravity (a run_command); its result."""
    identity = uuid.uuid4().hex
    host.send({'hook': 'Stop', 'id': identity, 'input': {}, 'env': env, 'command': command})
    return host._wait(host.hooks, identity)


def hooked_call(host, project: Path, session: str, request: dict) -> dict:
    """One hooked call of the served conversation."""
    assert host.hook('PreToolUse', tool_event(session, request, workspace=str(project))) == {'decision': 'allow'}
    result = host.call(request)
    assert not result['isError'], result
    assert host.hook('PostToolUse', tool_event(session, request, workspace=str(project))) == {}
    return result['structuredContent']


def event(session: str, project: Path, **extra) -> dict:
    return {'conversationId': session, 'workspacePaths': [str(project)], 'lastUserInput': 'go', **extra}


def fifo_mode(path: Path) -> int:
    metadata = os.lstat(path)
    assert stat.S_ISFIFO(metadata.st_mode) or stat.S_ISREG(metadata.st_mode)
    return stat.S_IMODE(metadata.st_mode)


# ---------------------------------------------------------------- A1 (a): the managed Sidecar


def test_the_managed_sidecar_registers_and_an_idle_conversation_is_woken(
    standin, tmp_path: Path, agentapi: Path,  # noqa: F811
) -> None:
    """configuration writes the Sidecar; started as Antigravity would, it registers; hooks stay quiet; a push wakes."""
    project, home, gemini = tmp_path / 'project', tmp_path / 'home', tmp_path / 'gemini'
    home.mkdir()
    done = configuration(project, env=environment(HOME=str(home)), options=('--gemini-config-dir', str(gemini)))
    assert done.returncode == 0, done.stderr
    assert not (home / '.gemini').exists()
    identifier = sidecar_id('graftling', project)
    declared = read_json(gemini / 'sidecars' / identifier / 'sidecar.json')
    assert read_json(gemini / 'config.json') == {'sidecars': {identifier: {'enabled': True}}}

    host = served_host(standin, tmp_path, project, home)
    channel = project / '.agents-control' / 'live' / 'channel.json'
    for path in handshake_paths(channel):
        assert fifo_mode(path) == 0o600
    sidecar_log = tmp_path / 'sidecar.log'
    pid = host.spawn([declared['command'], *declared['args']], variables(agentapi), sidecar_log)
    until(lambda: 'subagents-notice agentapi registered' in host_log(project))
    until(lambda: 'registered agentapi with the host' in sidecar_log.read_text(encoding='utf-8'))

    session = str(uuid.uuid4())
    assert host.hook('SessionStart', event(session, project)) == {}
    assert host.hook('PreInvocation', event(session, project)) == {}
    agent = hooked_call(host, project, session, CREATE)['result']['agent']
    assert host.hook('Stop', event(session, project)) == {}
    (tmp_path / f'{agent}.release').touch()
    until(lambda: sent(agentapi))
    [push] = sent(agentapi)
    assert push['argv'][:2] == ['send-message', session]
    assert push['argv'][2].startswith(f'[Graftling notice from {agent} ')
    assert push['env'] == received(agentapi)
    inherited = json.loads((tmp_path / f'{agent}.env.json').read_text(encoding='utf-8'))
    assert [name for name in inherited if name.upper().startswith('ANTIGRAVITY_')] == []
    assert host.hook('PreInvocation', event(session, project)) == {}

    assert host.close() == 0
    assert [path for path in handshake_paths(channel) if os.path.lexists(path)] == []
    # Its parent (the stand-in Antigravity) ended, so the Sidecar ends too.
    until(lambda: not process_alive(pid), 20)
    no_token_anywhere(tmp_path)
    assert TOKEN not in host_log(project)


# ---------------------------------------------------------------- A1 (b): --no-sidecar and the handshake


def test_without_a_sidecar_the_conversation_is_guided_once_and_its_handshake_drains_the_queue(
    standin, tmp_path: Path, agentapi: Path,  # noqa: F811
) -> None:
    """SessionStart guides once; register-agentapi over the FIFO makes the host ready and pushes what waited."""
    project, home = tmp_path / 'project', tmp_path / 'home'
    home.mkdir()
    host = served_host(standin, tmp_path, project, home)
    session = str(uuid.uuid4())

    reply = host.hook('SessionStart', event(session, project))
    assert reply == guided(project)
    command = shell_command(host_command('register-agentapi', project))
    assert command in reply['injectSteps'][0]['systemMessage']
    assert host.hook('PreInvocation', event(session, project)) == {}
    assert host.hook('SessionStart', event(session, project)) == {}

    # Two children end while nothing can push: they wait, and no push is even tried.
    first = hooked_call(host, project, session, CREATE)['result']['agent']
    second = hooked_call(host, project, session, {**CREATE, 'arguments': {**CREATE['arguments'],
                                                                          'instruction': 'more'}})['result']['agent']
    assert host.hook('Stop', event(session, project)) == {}
    (tmp_path / f'{first}.release').touch()
    (tmp_path / f'{second}.release').touch()
    time.sleep(1.5)
    assert sent(agentapi) == [] and 'push failed' not in host_log(project)

    done = run_under(host, command, variables(agentapi, ANTIGRAVITY_CONVERSATION_ID=session,
                                              ANTIGRAVITY_SOURCE_METADATA='{"tool": "run_command"}'))
    assert done['code'] == 0, done
    assert 'took agentapi' in done['stdout'] and TOKEN not in done['stdout'] + done['stderr']
    until(lambda: sent(agentapi))
    [push] = sent(agentapi)
    assert push['argv'][:2] == ['send-message', session]
    texts = push['argv'][2].split('\n\n[Graftling notice from ')
    assert len(texts) == 2 and {texts[0].split()[3], texts[1].split()[0]} == {first, second}
    # Only the transport: the caller's own conversation and step are not passed on.
    assert push['env'] == received(agentapi)
    assert host.hook('PreInvocation', event(session, project)) == {}
    assert host.hook('SessionStart', event(session, project)) == {}
    assert 'main_notices' not in hooked_call(host, project, session, DISCOVER)

    # A later child's end is pushed too.
    third = hooked_call(host, project, session, {**CREATE, 'arguments': {**CREATE['arguments'],
                                                                         'instruction': 'last'}})['result']['agent']
    assert host.hook('Stop', event(session, project)) == {}
    (tmp_path / f'{third}.release').touch()
    until(lambda: len(sent(agentapi)) == 2)
    assert sent(agentapi)[1]['argv'][2].startswith(f'[Graftling notice from {third} ')
    for name in (first, second, third):
        inherited = json.loads((tmp_path / f'{name}.env.json').read_text(encoding='utf-8'))
        assert [each for each in inherited if each.upper().startswith('ANTIGRAVITY_')] == []

    channel = project / '.agents-control' / 'live' / 'channel.json'
    assert host.close() == 0
    assert [path for path in handshake_paths(channel) if os.path.lexists(path)] == []
    assert not (home / '.gemini').exists()
    no_token_anywhere(tmp_path)


# ---------------------------------------------------------------- A2: refusals


def test_register_agentapi_refuses_without_values_a_live_host_or_the_binding(
    standin, tmp_path: Path, agentapi: Path,  # noqa: F811
) -> None:
    """Missing variables, no live host, a caller outside Antigravity or another conversation: non-zero, no value."""
    project, home = tmp_path / 'project', tmp_path / 'home'
    home.mkdir()
    command = host_command('register-agentapi', project)

    def direct(env: dict) -> subprocess.CompletedProcess:
        return subprocess.run(command, capture_output=True, text=True, encoding='utf-8', timeout=60,
                              env=environment(HOME=str(home), **env))

    lacking = direct({'ANTIGRAVITY_LS_ADDRESS': LS})
    assert lacking.returncode == 1
    assert 'agentapi, ANTIGRAVITY_CSRF_TOKEN' in lacking.stderr and LS not in lacking.stderr + lacking.stdout
    unhosted = direct(variables(agentapi))
    assert unhosted.returncode == 1 and 'host-unavailable' in unhosted.stderr
    assert TOKEN not in unhosted.stderr + unhosted.stdout

    host = served_host(standin, tmp_path, project, home)
    session, other = str(uuid.uuid4()), str(uuid.uuid4())
    assert host.hook('SessionStart', event(session, project)) == guided(project)
    # Not started by the Antigravity process that started the host.
    outside = direct(variables(agentapi))
    assert outside.returncode == 1 and 'authority-denied' in outside.stderr and TOKEN not in outside.stderr
    assert 'was not started by the Antigravity process' in outside.stderr
    # Under Antigravity, but in a conversation the host does not serve.
    foreign = run_under(host, shell_command(command), variables(agentapi, ANTIGRAVITY_CONVERSATION_ID=other))
    assert foreign['code'] == 1 and 'does not serve' in foreign['stderr'] and TOKEN not in foreign['stderr']
    # Under Antigravity without the variables.
    bare = run_under(host, shell_command(command), {})
    assert bare['code'] == 1 and 'lacks agentapi' in bare['stderr']
    assert host.hook('PreInvocation', event(other, project)) == {}
    log = host_log(project)
    assert log.count('subagents-notice agentapi handshake refused') == 2 and 'agentapi registered' not in log
    assert host.close() == 0
    no_token_anywhere(tmp_path)


def test_the_handshake_refuses_a_caller_under_the_host_and_a_fifo_open_to_others(tmp_path: Path, agentapi: Path) -> None:
    """A process the host started (a child Agent or its tool) cannot register; a widened FIFO gets nothing."""
    calls = StandaloneCalls(tmp_path / 'data', tmp_path, {}, {}, None)
    channel = tmp_path / 'live' / 'channel.json'
    channel.parent.mkdir()
    try:
        with worker_connection(channel.parent, lambda document: {}) as address:
            channel.write_text(json.dumps({'address': address}), encoding='utf-8')
            # This test process plays the host; Antigravity is its parent.
            with AgentapiHandshake(channel, calls.push, address=address, parent=os.getppid(), started=None):
                child = subprocess.run(
                    [sys.executable, '-c', 'import sys; from graftling.antigravity import register_agentapi\n'
                     'try:\n register_agentapi(sys.argv[1])\nexcept Exception as e:\n print(e.code, e.message)',
                     str(channel)], capture_output=True, text=True, encoding='utf-8', timeout=60,
                    env=environment(**variables(agentapi)))
                assert child.stdout.startswith('authority-denied The caller runs under this subagents host'), child
                assert not calls.push.ready()
                os.chmod(handshake_paths(channel)[1], 0o644)
                with pytest.raises(AgentsError) as refused:
                    register_agentapi(channel, variables(agentapi))
                assert refused.value.code == 'authority-denied' and not calls.push.ready()
    finally:
        calls.push.close()
    assert [path for path in handshake_paths(channel) if os.path.lexists(path)] == []


# ---------------------------------------------------------------- the push and the guide, in process


@pytest.fixture
def unregistered(tmp_path: Path):
    """The independent backend started without agentapi, guiding to its register command."""
    calls = StandaloneCalls(tmp_path / 'data', tmp_path, {}, {}, None)
    calls.register_command = host_command('register-agentapi', tmp_path)
    driver = calls.control.drivers['claude'] = Driver()
    yield calls, driver
    calls.push.close()


def test_registering_pushes_what_waited_at_once_and_replace_false_keeps_it(
    unregistered, agentapi: Path, capsys: pytest.CaptureFixture,
) -> None:
    """Notices wait unclaimed while nothing is registered; register drains them; a Sidecar keeps a usable one."""
    from graftling.antigravity import AgentapiEnvironment
    calls, driver = unregistered
    session = str(uuid.uuid4())
    calls.context({'operation': 'start', 'session': session})
    agent = associated(calls, session, CREATE)['result']['agent']
    calls.context({'operation': 'stop', 'session': session})
    driver.end(agent)
    until(lambda: calls.queue.get(session))
    calls.push.poke()
    time.sleep(0.5)
    assert sent(agentapi) == [] and calls.queue.get(session) and not calls.push.ready()
    assert 'push failed' not in capsys.readouterr().err

    assert calls.push.register(AgentapiEnvironment(variables(agentapi))) is True
    until(lambda: sent(agentapi))
    assert [call['argv'][1] for call in sent(agentapi)] == [session] and calls.push.ready()
    other = AgentapiEnvironment({'ANTIGRAVITY_CSRF_TOKEN': 'another'})
    assert calls.push.register(other, replace=False) is False and calls.push.agentapi is not other
    assert TOKEN not in capsys.readouterr().err


def test_the_guide_goes_once_to_the_served_conversation_only_while_nothing_is_registered(
    unregistered, agentapi: Path,
) -> None:
    """Once per conversation; never to an unprompted or another conversation; never once agentapi is usable."""
    from graftling.antigravity import AgentapiEnvironment
    calls, _ = unregistered

    def guide(session: str, prompted: bool = True) -> object:
        return calls.context({'operation': 'guide', 'session': session, 'prompted': prompted})['guide']

    subagent, served, later = (str(uuid.uuid4()) for _ in range(3))
    assert guide(subagent, prompted=False) is None
    calls.context({'operation': 'start', 'session': served})
    text = guide(served)
    assert 'register-agentapi' in text and shell_command(calls.register_command) in text
    assert guide(served) is None and guide(later) is None
    calls.push.register(AgentapiEnvironment(variables(agentapi)))
    calls.guided.clear()
    assert guide(served) is None
    with pytest.raises(AgentsError):
        calls.context({'operation': 'guide', 'session': 'not-a-uuid'})


def test_the_sidecar_ends_on_a_stop_signal_and_says_what_it_lacks(tmp_path: Path, agentapi: Path) -> None:
    """SIGTERM ends a waiting Sidecar with 0; without the variables it names them and ends at once."""
    project = tmp_path / 'project'
    project.mkdir()
    assert configuration(project).returncode == 0
    command = host_command('sidecar', project)
    process = subprocess.Popen(command, env=environment(HOME=str(tmp_path), **variables(agentapi)),
                               stderr=subprocess.PIPE, text=True, encoding='utf-8')
    time.sleep(1.5)
    assert process.poll() is None
    process.send_signal(signal.SIGTERM)
    assert process.wait(20) == 0
    assert TOKEN not in process.stderr.read()
    process.stderr.close()
    lacking = subprocess.run(command, capture_output=True, text=True, encoding='utf-8', timeout=60,
                             env=environment(HOME=str(tmp_path)))
    assert lacking.returncode == 0 and 'lacks agentapi, ANTIGRAVITY_LS_ADDRESS, ANTIGRAVITY_CSRF_TOKEN' in lacking.stderr


# ---------------------------------------------------------------- A3: the Sidecar's configuration


def test_configuration_adds_and_uninstall_removes_only_this_projects_sidecar(tmp_path: Path) -> None:
    """Idempotent add and remove; other keys, other Sidecars and other projects stay; --no-sidecar writes none."""
    require_posix('the Sidecar is configured where the FIFO handshake exists')
    home, gemini = tmp_path / 'home', tmp_path / 'gemini'
    home.mkdir()
    (gemini / 'sidecars' / 'other').mkdir(parents=True)
    (gemini / 'sidecars' / 'other' / 'sidecar.json').write_text('{"command": "other"}', encoding='utf-8')
    mine = {'theme': 'dark', 'sidecars': {'other': {'enabled': True, 'note': 'kept'}}}
    (gemini / 'config.json').write_text(json.dumps(mine), encoding='utf-8')
    env = environment(HOME=str(home))
    first, second = tmp_path / 'first', tmp_path / 'second'
    first.mkdir()
    second.mkdir()
    one, two = sidecar_id('graftling', first), sidecar_id('graftling', second)
    assert one != two and one == sidecar_id('graftling', first)
    option = ('--gemini-config-dir', str(gemini))

    preview = configuration(first, write=False, env=env, options=option)
    assert preview.returncode == 0, preview.stderr
    declared = json.loads(preview.stdout)[str(gemini / 'sidecars' / one / 'sidecar.json')]
    assert declared == {'command': sys.executable, 'args': ['-P', '-m', 'graftling.antigravity.host', 'sidecar',
                                                            '--project', str(first)],
                        'cwd': str(first), 'restart_policy': 'on-failure'}
    assert not (gemini / 'sidecars' / one).exists() and json.loads((gemini / 'config.json').read_text()) == mine

    for _ in range(2):
        assert configuration(first, env=env, options=option).returncode == 0
        assert configuration(second, env=env, options=option).returncode == 0
    assert read_json(gemini / 'sidecars' / one / 'sidecar.json') == declared
    assert read_json(gemini / 'config.json') == {
        'theme': 'dark', 'sidecars': {'other': {'enabled': True, 'note': 'kept'}, one: {'enabled': True},
                                      two: {'enabled': True}}}
    hooks = read_json(plugin_dir(first) / 'hooks.json')['graftling']
    assert hooks['PreInvocation'][0]['command'].endswith(' PreInvocation')

    uninstall = [sys.executable, '-m', 'graftling.antigravity.host', 'uninstall', '--project', str(first), *option]
    removed = subprocess.run(uninstall, capture_output=True, text=True, encoding='utf-8', env=env, timeout=60)
    assert removed.returncode == 0, removed.stderr
    assert sorted(json.loads(removed.stdout)) == sorted([str(gemini / 'config.json'),
                                                         str(gemini / 'sidecars' / one / 'sidecar.json')])
    again = subprocess.run(uninstall, capture_output=True, text=True, encoding='utf-8', env=env, timeout=60)
    assert again.returncode == 0 and json.loads(again.stdout) == []
    assert not (gemini / 'sidecars' / one).exists()
    assert (gemini / 'sidecars' / 'other' / 'sidecar.json').read_text() == '{"command": "other"}'
    assert read_json(gemini / 'config.json') == {
        'theme': 'dark', 'sidecars': {'other': {'enabled': True, 'note': 'kept'}, two: {'enabled': True}}}

    # --no-sidecar: nothing in Antigravity's configuration; no option: HOME's, resolved when run.
    third = tmp_path / 'third'
    third.mkdir()
    before = {str(path): path.read_bytes() for path in gemini.rglob('*') if path.is_file()}
    assert configuration(third, env=env, options=('--no-sidecar', *option)).returncode == 0
    assert {str(path): path.read_bytes() for path in gemini.rglob('*') if path.is_file()} == before
    assert configuration(third, env=env, options=()).returncode == 0
    assert read_json(home / '.gemini' / 'config' / 'config.json') == {
        'sidecars': {sidecar_id('graftling', third): {'enabled': True}}}

    # A config.json whose sidecars is not an object stops --write before anything is written.
    (gemini / 'config.json').write_text('{"sidecars": []}', encoding='utf-8')
    fourth = tmp_path / 'fourth'
    fourth.mkdir()
    refused = configuration(fourth, env=env, options=option)
    assert refused.returncode != 0 and 'config.json' in refused.stderr
    assert not (plugin_dir(fourth)).exists() and not (gemini / 'sidecars' / sidecar_id('graftling', fourth)).exists()


@pytest.mark.parametrize('name', ['AgentapiHandshake', 'register_agentapi', 'run_sidecar', 'handshake_paths',
                                  'sidecar_id', 'sidecar_material', 'remove_sidecar', 'default_gemini_config_dir'])
def test_the_handshake_parts_are_published(name: str) -> None:
    """Each name is exported, resolves, and the contract's graftling.antigravity row lists it."""
    contract = Path(graftling.__file__).with_name('PUBLIC_API.md').read_text(encoding='utf-8')
    row = next(line for line in contract.splitlines() if line.startswith('| `graftling.antigravity` |'))
    assert name in graftling.antigravity.__all__ and getattr(graftling.antigravity, name)
    assert f'`{name}`' in row
