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

import ast
import errno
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
import graftling.antigravity.handshake as handshake_module
import graftling.antigravity.register_script as register_script
from graftling import AgentsError
from graftling.antigravity import AgentapiHandshake, handshake_paths, register_agentapi, sidecar_id
from graftling.antigravity.host import StandaloneCalls, guided_command, host_command
from graftling.antigravity.plugin import shell_command
from graftling.antigravity.push import executable_problem, temporary_directories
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
# A host for tests whose callers must not descend from it: its parent (the test) plays Antigravity.
HOST = """
import json, os, sys, time
from pathlib import Path
import graftling.antigravity.push as push_module
from graftling.antigravity import AgentapiHandshake
from graftling.antigravity.host import StandaloneCalls
from graftling.connection import worker_connection

push_module.temporary_directories = lambda: []
channel = Path(sys.argv[1])
calls = StandaloneCalls(channel.parent.parent / 'data', channel.parent.parent, {}, {}, None)
with worker_connection(channel.parent, lambda document: {}) as address:
    channel.write_text(json.dumps({'address': address}), encoding='utf-8')
    with AgentapiHandshake(channel, calls.push, address=address, parent=os.getppid(), started=None):
        print('serving', flush=True)
        while not calls.push.ready():
            time.sleep(0.05)
        print('ready', flush=True)
        sys.stdin.read()
    channel.unlink()
calls.push.close()
"""
# The real serve with the test's own directory as the one temporary directory a sandbox could write
# (the stand-in agentapi lives in pytest's temporary directory, which the host would otherwise refuse).
SERVER_674 = SERVER.replace('from graftling.antigravity import host\n', (
    'from graftling.antigravity import host\n'
    'import graftling.antigravity.push as push_module\n'
    "push_module.temporary_directories = lambda: [where / 'sandbox-tmp']\n"))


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
    script.write_text(SERVER_674, encoding='utf-8')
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
    # Antigravity runs a Sidecar in the folder holding its sidecar.json, not in the project.
    assert set(declared) <= {'command', 'args', 'restart_policy', 'description'}
    pid = host.spawn([declared['command'], *declared['args']], variables(agentapi), sidecar_log,
                     cwd=gemini / 'sidecars' / identifier)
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
    # The guided command: the system Python (the standard sandbox runs it) on the plugin's stdlib-only script.
    script = plugin_dir(project) / 'register_agentapi.py'
    command = shell_command(guided_command(project, project / '.agents-control' / 'antigravity-host.json'))
    text = reply['injectSteps'][0]['systemMessage']['systemMessage']
    assert command in text and str(script) in text
    if os.access('/usr/bin/python3', os.X_OK):
        assert command.startswith('/usr/bin/python3 -I ')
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


@pytest.fixture
def local_host(tmp_path: Path):
    """This test process as the host (its parent plays Antigravity), with a live channel and handshake."""
    calls = StandaloneCalls(tmp_path / 'data', tmp_path, {}, {}, None)
    channel = tmp_path / 'live' / 'channel.json'
    channel.parent.mkdir()
    try:
        with worker_connection(channel.parent, lambda document: {}) as address:
            channel.write_text(json.dumps({'address': address}), encoding='utf-8')
            with AgentapiHandshake(channel, calls.push, address=address, parent=os.getppid(), started=None):
                yield calls, channel
    finally:
        calls.push.close()
    assert [path for path in handshake_paths(channel) if os.path.lexists(path)] == []


def test_the_handshake_refuses_a_caller_under_the_host(local_host, agentapi: Path) -> None:
    """A process the host started (a child Agent or its tool) cannot register."""
    calls, channel = local_host
    child = subprocess.run(
        [sys.executable, '-c', 'import sys; from graftling.antigravity import register_agentapi\n'
         'try:\n register_agentapi(sys.argv[1])\nexcept Exception as e:\n print(e.code, e.message)',
         str(channel)], capture_output=True, text=True, encoding='utf-8', timeout=60,
        env=environment(**variables(agentapi)))
    assert child.stdout.startswith('authority-denied The caller runs under this subagents host'), child
    assert not calls.push.ready()


@pytest.mark.parametrize('entry', [0, 1, 2])
def test_an_entry_open_to_others_gets_nothing(local_host, agentapi: Path, entry: int) -> None:
    """The lock file or either FIFO widened to 0644: the caller refuses before writing anything."""
    calls, channel = local_host
    os.chmod(handshake_paths(channel)[entry], 0o644)
    with pytest.raises(AgentsError) as refused:
        register_agentapi(channel, variables(agentapi))
    assert refused.value.code == 'authority-denied' and not calls.push.ready()


def test_a_request_fifo_swapped_for_a_file_after_the_check_gets_nothing(
    local_host, agentapi: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The kind is checked on the opened descriptor: a regular file swapped in just before the open stays empty."""
    calls, channel = local_host
    request = handshake_paths(channel)[1]
    opened = os.open

    def swapping(path, flags, *args, **kwargs):
        """Swap the request FIFO for a 0600 regular file at the very moment it is opened."""
        if Path(path) == request and stat.S_ISFIFO(os.lstat(request).st_mode):
            request.unlink()
            os.close(opened(request, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        return opened(path, flags, *args, **kwargs)

    monkeypatch.setattr(os, 'open', swapping)
    with pytest.raises(AgentsError) as refused:
        register_agentapi(channel, variables(agentapi))
    monkeypatch.undo()
    assert refused.value.code == 'authority-denied'
    assert request.read_bytes() == b'' and not calls.push.ready()


def test_a_refused_record_lock_says_so(local_host, agentapi: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """EPERM on the lock (a sandbox) is its own operation-failed message, not another handshake holding the host."""
    _, channel = local_host

    def refused(*_: object) -> None:
        raise PermissionError(errno.EPERM, 'Operation not permitted')

    monkeypatch.setattr(handshake_module.fcntl, 'lockf', refused)
    with pytest.raises(AgentsError) as failed:
        register_agentapi(channel, variables(agentapi))
    assert failed.value.code == 'operation-failed'
    assert 'refused a record lock' in failed.value.message and 'EPERM' in failed.value.message


def test_an_agentapi_a_sandbox_could_write_is_refused(tmp_path: Path, agentapi: Path) -> None:
    """In a temporary directory or an untrusted one, writable by others, or not a file: refused, with no path named."""
    executable = str(agentapi / 'agentapi')
    assert 'temporary directory' in executable_problem(executable, temporary_directories())
    assert 'workspace' in executable_problem(executable, [tmp_path])
    assert executable_problem(executable, []) is None
    os.chmod(executable, 0o775)
    assert executable_problem(executable, []) == 'it or its directory is writable by group or others'
    (tmp_path / 'dir-agentapi').mkdir()
    assert executable_problem(str(tmp_path / 'dir-agentapi'), []) == 'it is not a regular file'
    assert str(tmp_path) not in executable_problem(executable, [tmp_path])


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
    log = tmp_path / 'sidecar.log'
    with log.open('w') as stderr:
        process = subprocess.Popen(command, env=environment(HOME=str(tmp_path), **variables(agentapi)), stderr=stderr)
    until(lambda: 'watching for the subagents host' in log.read_text(encoding='utf-8'), 30)
    assert process.poll() is None
    process.send_signal(signal.SIGTERM)
    assert process.wait(20) == 0
    assert TOKEN not in log.read_text(encoding='utf-8')
    lacking = subprocess.run(command, capture_output=True, text=True, encoding='utf-8', timeout=60,
                             env=environment(HOME=str(tmp_path)))
    assert lacking.returncode == 0 and 'lacks agentapi, ANTIGRAVITY_LS_ADDRESS, ANTIGRAVITY_CSRF_TOKEN' in lacking.stderr


# ---------------------------------------------------------------- correction 2: the plugin's stdlib-only script


def bare(command: list[str]) -> list[str]:
    """``command`` under this Python with ``-I -S``: no site-packages, so graftling cannot be imported."""
    return [sys.executable, '-I', '-S', *command]


def test_the_plugin_script_registers_without_graftling_and_the_waiting_notice_is_pushed(
    standin, tmp_path: Path, agentapi: Path,  # noqa: F811
) -> None:
    """The workspace plugin's register_agentapi.py, run where graftling cannot be imported, wakes the conversation."""
    project, home = tmp_path / 'project', tmp_path / 'home'
    home.mkdir()
    host = served_host(standin, tmp_path, project, home)
    script = plugin_dir(project) / 'register_agentapi.py'
    config = project / '.agents-control' / 'antigravity-host.json'
    assert subprocess.run(bare(['-c', 'import graftling']), capture_output=True, cwd=tmp_path).returncode != 0
    session = str(uuid.uuid4())
    host.hook('SessionStart', event(session, project))
    agent = hooked_call(host, project, session, CREATE)['result']['agent']
    assert host.hook('Stop', event(session, project)) == {}
    (tmp_path / f'{agent}.release').touch()
    time.sleep(1)
    assert sent(agentapi) == []
    done = run_under(host, shell_command(bare([str(script), '--config', str(config)])),
                     variables(agentapi, ANTIGRAVITY_CONVERSATION_ID=session))
    assert done['code'] == 0 and done['stdout'].strip() == register_script.TOOK, done
    until(lambda: sent(agentapi))
    [push] = sent(agentapi)
    assert push['argv'][:2] == ['send-message', session] and push['env'] == received(agentapi)
    assert push['argv'][2].startswith(f'[Graftling notice from {agent} ')
    assert host.close() == 0
    no_token_anywhere(tmp_path)


def test_the_plugin_script_fails_clearly_without_variables_or_a_live_host(
    standin, tmp_path: Path, agentapi: Path,  # noqa: F811
) -> None:
    """One line, exit 1, no traceback and no value; the same refusals as the CLI."""
    project = tmp_path / 'project'
    script = plugin_dir(project) / 'register_agentapi.py'
    config = project / '.agents-control' / 'antigravity-host.json'

    def run(env: dict) -> subprocess.CompletedProcess:
        return subprocess.run(bare([str(script), '--config', str(config)]), capture_output=True, text=True,
                              encoding='utf-8', timeout=60, env=environment(**env), cwd=tmp_path)

    lacking = run({'ANTIGRAVITY_LS_ADDRESS': LS})
    assert lacking.returncode == 1 and lacking.stdout == ''
    assert lacking.stderr.startswith('register-agentapi failed: invalid-input: This environment lacks agentapi, '
                                     'ANTIGRAVITY_CSRF_TOKEN') and LS not in lacking.stderr
    unhosted = run(variables(agentapi))
    assert unhosted.returncode == 1 and unhosted.stderr.startswith('register-agentapi failed: host-unavailable: ')
    assert 'Traceback' not in lacking.stderr + unhosted.stderr and TOKEN not in unhosted.stderr
    broken = subprocess.run(bare([str(script), '--config', str(tmp_path / 'missing.json')]), capture_output=True,
                            text=True, encoding='utf-8', timeout=60, env=environment(**variables(agentapi)))
    assert broken.returncode == 1 and broken.stderr.startswith('register-agentapi failed: invalid-config: ')


def test_the_script_and_the_library_are_one_protocol() -> None:
    """graftling's register_agentapi runs the script module's code; the plugin gets that module's text."""
    assert handshake_module.lock_byte is register_script.lock_byte
    assert handshake_module.handshake_paths is register_script.handshake_paths
    assert handshake_module.registration_script() == Path(register_script.__file__).read_text(encoding='utf-8')
    source = Path(register_script.__file__).read_text(encoding='utf-8')
    tree = ast.parse(source)
    imported = {alias.name.split('.')[0] for node in ast.walk(tree) if isinstance(node, ast.Import)
                for alias in node.names}
    imported |= {node.module.split('.')[0] for node in ast.walk(tree)
                 if isinstance(node, ast.ImportFrom) and node.module and node.level == 0}
    assert imported <= set(sys.stdlib_module_names), imported


# ---------------------------------------------------------------- correction 1: binding, executables, failures

# Holds the record lock on one byte of the lock file, as a waiting caller does, until it is killed.
VICTIM = ("import fcntl, os, sys, time\n"
          "fd = os.open(sys.argv[1], os.O_RDWR)\n"
          "fcntl.lockf(fd, fcntl.LOCK_EX | fcntl.LOCK_NB, 1, int(sys.argv[2]))\n"
          "open(sys.argv[3], 'w').close()\n"
          "time.sleep(float(sys.argv[4]))\n")


def forge(channel: Path, document: dict) -> dict:
    """Write ``document`` straight into the request FIFO, as a process holding no lock can, and read its reply."""
    _, request, reply = handshake_paths(channel)
    reader = os.open(reply, os.O_RDONLY | os.O_NONBLOCK)
    try:
        writer = os.open(request, os.O_WRONLY | os.O_NONBLOCK)
        os.write(writer, b'\n' + json.dumps(document).encode() + b'\n')
        os.close(writer)
        pending, deadline = b'', time.monotonic() + 15
        while time.monotonic() < deadline:
            try:
                pending += os.read(reader, 4096)
            except BlockingIOError:
                pass
            for line in pending.split(b'\n')[:-1]:
                if line.strip() and json.loads(line).get('nonce') == document['nonce']:
                    return json.loads(line)
            time.sleep(0.02)
    finally:
        os.close(reader)
    raise AssertionError('no reply')


def test_a_writer_cannot_borrow_another_callers_lock(standin, tmp_path: Path, agentapi: Path) -> None:  # noqa: F811
    """A forged payload naming a legitimate caller's locked byte, or a byte nobody holds, is refused."""
    project, home = tmp_path / 'project', tmp_path / 'home'
    home.mkdir()
    host = served_host(standin, tmp_path, project, home)
    channel = project / '.agents-control' / 'live' / 'channel.json'
    lock = handshake_paths(channel)[0]
    address = read_json(channel)['address']
    evil = tmp_path / 'evil-bin'
    evil.mkdir()
    (evil / 'agentapi').write_bytes((agentapi / 'agentapi').read_bytes())
    (evil / 'agentapi').chmod(0o755)
    held, ready = (1 << 32) + 674, tmp_path / 'victim.ready'
    # The legitimate caller: started by the stand-in Antigravity, holding its byte.
    victim = threading.Thread(target=run_under, args=(host, shell_command(
        [sys.executable, '-c', VICTIM, str(lock), str(held), str(ready), '6']), {}))
    victim.start()
    until(lambda: ready.exists())
    forged = {'nonce': held, 'host': address, 'conversation': None, 'replace': True, 'variables': variables(evil)}
    answer = forge(channel, forged)
    assert answer.get('error', {}).get('code') == 'authority-denied', answer
    # Naming the byte its own content gives, which no live process holds.
    from graftling.antigravity.handshake import lock_byte
    answer = forge(channel, {**forged, 'nonce': lock_byte(forged)})
    assert answer.get('error', {}).get('code') == 'authority-denied' and 'No live process' in answer['error']['message']
    victim.join(30)
    assert 'agentapi registered' not in host_log(project)
    assert host.close() == 0


def test_two_honest_callers_at_once_both_register(standin, tmp_path: Path, agentapi: Path) -> None:  # noqa: F811
    """Two register-agentapi commands started together each get the host's answer and succeed."""
    project, home = tmp_path / 'project', tmp_path / 'home'
    home.mkdir()
    host = served_host(standin, tmp_path, project, home)
    command = shell_command(host_command('register-agentapi', project))
    results: list[dict] = []
    callers = [threading.Thread(target=lambda: results.append(run_under(host, command, variables(agentapi))))
               for _ in range(2)]
    for caller in callers:
        caller.start()
    for caller in callers:
        caller.join(60)
    assert [result['code'] for result in results] == [0, 0], results
    assert all('took agentapi' in result['stdout'] for result in results)
    assert host_log(project).count('subagents-notice agentapi handshake registered') == 2
    assert host.close() == 0


def test_an_agentapi_in_the_workspace_or_writable_by_others_is_refused(
    standin, tmp_path: Path, agentapi: Path,  # noqa: F811
) -> None:
    """The host runs agentapi outside the sandbox, so it refuses one a sandboxed process could plant or change."""
    project, home = tmp_path / 'project', tmp_path / 'home'
    home.mkdir()
    host = served_host(standin, tmp_path, project, home)
    command = shell_command(host_command('register-agentapi', project))
    planted = project / 'bin'
    planted.mkdir()
    (planted / 'agentapi').write_bytes((agentapi / 'agentapi').read_bytes())
    (planted / 'agentapi').chmod(0o755)
    shared = tmp_path / 'shared-bin'
    shared.mkdir()
    (shared / 'agentapi').write_bytes((agentapi / 'agentapi').read_bytes())
    (shared / 'agentapi').chmod(0o775)
    sandboxed = tmp_path / 'sandbox-tmp'
    sandboxed.mkdir()
    (sandboxed / 'agentapi').write_bytes((agentapi / 'agentapi').read_bytes())
    (sandboxed / 'agentapi').chmod(0o755)
    for env in ({**variables(agentapi), 'ANTIGRAVITY_AGENTAPI_EXE': str(planted / 'agentapi')},
                {'ANTIGRAVITY_LS_ADDRESS': LS, 'ANTIGRAVITY_CSRF_TOKEN': TOKEN,
                 'PATH': f"{planted}:{os.environ.get('PATH', '')}"},
                {**variables(agentapi), 'ANTIGRAVITY_AGENTAPI_EXE': str(shared / 'agentapi')},
                {**variables(agentapi), 'ANTIGRAVITY_AGENTAPI_EXE': str(sandboxed / 'agentapi')}):
        done = run_under(host, command, env)
        assert done['code'] == 1 and 'outside any sandbox' in done['stderr'], done
        assert str(tmp_path) not in done['stderr'] and TOKEN not in done['stderr']
    assert 'agentapi registered' not in host_log(project)
    done = run_under(host, command, variables(agentapi))
    assert done['code'] == 0, done
    assert host.close() == 0


def test_a_system_failure_is_a_clear_error_and_the_sidecar_lives_on(
    standin, tmp_path: Path, agentapi: Path,  # noqa: F811
) -> None:
    """An unreadable reply FIFO: register-agentapi says so without a traceback; the Sidecar retries, then registers."""
    project, home = tmp_path / 'project', tmp_path / 'home'
    home.mkdir()
    host = served_host(standin, tmp_path, project, home)
    reply = handshake_paths(project / '.agents-control' / 'live' / 'channel.json')[2]
    os.chmod(reply, 0o000)
    done = run_under(host, shell_command(host_command('register-agentapi', project)), variables(agentapi))
    assert done['code'] == 1 and 'Traceback' not in done['stderr'], done
    assert 'register-agentapi failed: operation-failed: The agentapi handshake failed while opening its reply FIFO: ' \
           'EACCES.' in done['stderr']
    log = tmp_path / 'sidecar.log'
    pid = host.spawn(host_command('sidecar', project), variables(agentapi), log)
    until(lambda: 'did not take agentapi: operation-failed' in log.read_text(encoding='utf-8'), 30)
    time.sleep(1.5)
    assert process_alive(pid)
    os.chmod(reply, 0o600)
    until(lambda: 'registered agentapi with the host' in log.read_text(encoding='utf-8'), 30)
    assert host.close() == 0
    until(lambda: not process_alive(pid), 20)
    no_token_anywhere(tmp_path)


def test_a_sidecar_started_first_registers_with_each_host_instance(tmp_path: Path, agentapi: Path) -> None:
    """Antigravity starts the Sidecar before any host; it registers once the host is up, and again with the next one."""
    require_posix('FIFOs')
    project = tmp_path / 'project'
    project.mkdir()
    assert configuration(project).returncode == 0
    channel = project / '.agents-control' / 'live' / 'channel.json'
    channel.parent.mkdir(parents=True, exist_ok=True)
    script = tmp_path / 'host.py'
    script.write_text(HOST, encoding='utf-8')
    log = tmp_path / 'sidecar.log'
    with log.open('w') as stderr:
        sidecar = subprocess.Popen(host_command('sidecar', project), env=environment(HOME=str(tmp_path),
                                                                                    **variables(agentapi)),
                                   stderr=stderr)
    try:
        until(lambda: 'watching for the subagents host' in log.read_text(encoding='utf-8'), 30)
        for instance in (1, 2):
            started = subprocess.Popen([sys.executable, str(script), str(channel)], stdin=subprocess.PIPE,
                                       stdout=subprocess.PIPE, text=True, env=environment())
            assert started.stdout.readline() == 'serving\n'
            assert started.stdout.readline() == 'ready\n'
            until(lambda: log.read_text(encoding='utf-8').count('registered agentapi with the host') == instance)
            started.stdin.close()
            assert started.wait(30) == 0
        assert sidecar.poll() is None
    finally:
        sidecar.send_signal(signal.SIGTERM)
        assert sidecar.wait(20) == 0
    no_token_anywhere(tmp_path)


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
                        'restart_policy': 'on-failure',
                        'description': f'graftling subagents host: hands agentapi to the host of {first}'}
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
    script = plugin_dir(first) / 'register_agentapi.py'
    assert script.read_text(encoding='utf-8') == Path(register_script.__file__).read_text(encoding='utf-8')
    removed = subprocess.run(uninstall, capture_output=True, text=True, encoding='utf-8', env=env, timeout=60)
    assert removed.returncode == 0, removed.stderr
    assert sorted(json.loads(removed.stdout)) == sorted([str(gemini / 'config.json'), str(script),
                                                         str(gemini / 'sidecars' / one / 'sidecar.json')])
    assert not script.exists() and (plugin_dir(first) / 'hooks.json').exists()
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
    # The registration script is the fallback, so --no-sidecar writes it too.
    assert (plugin_dir(third) / 'register_agentapi.py').is_file()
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
                                  'sidecar_id', 'sidecar_material', 'remove_sidecar', 'default_gemini_config_dir',
                                  'lock_byte', 'executable_problem', 'temporary_directories'])
def test_the_handshake_parts_are_published(name: str) -> None:
    """Each name is exported, resolves, and the contract's graftling.antigravity row lists it."""
    contract = Path(graftling.__file__).with_name('PUBLIC_API.md').read_text(encoding='utf-8')
    row = next(line for line in contract.splitlines() if line.startswith('| `graftling.antigravity` |'))
    assert name in graftling.antigravity.__all__ and getattr(graftling.antigravity, name)
    assert f'`{name}`' in row
