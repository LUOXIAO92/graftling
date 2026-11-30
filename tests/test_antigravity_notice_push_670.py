"""The Antigravity host pushes notices into its idle served conversation with ``agentapi send-message`` (670).

Stand-ins only: ``agentapi_standin.py`` plays Antigravity's ``agentapi`` and
``antigravity_standin.py`` the Antigravity process. No test starts Antigravity,
``agy`` or the real ``agentapi``.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import threading
import time
import uuid

import pytest

import graftling
import graftling.antigravity
from graftling import AgentsError, notice_text
from graftling.antigravity import AgentapiEnvironment, NoticePush
from graftling.antigravity.host import StandaloneCalls
from posix_only import require_posix
from test_antigravity_host_657 import (  # noqa: F401 - standin is a fixture
    Driver, associated, environment, host_log, plugin_dir, read_json, standin, tool_event,
)

STANDIN = Path(__file__).with_name('agentapi_standin.py')
TOKEN = 'csrf-stand-in-670-not-a-real-token'
CREATE = {'action': 'execute', 'feature': 'create', 'arguments': {'runtime': 'claude', 'instruction': 'work'}}
DISCOVER = {'action': 'discover'}


def until(condition, seconds: float = 15) -> None:
    """Wait until ``condition()`` is true, failing after ``seconds``."""
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline, 'timed out'
        time.sleep(0.02)


@pytest.fixture
def agentapi(tmp_path: Path) -> Path:
    """A directory holding the stand-in ``agentapi`` executable; its calls go to ``calls.jsonl`` there."""
    require_posix('the stand-in agentapi is a #! script')
    directory = tmp_path / 'agentapi-bin'
    directory.mkdir()
    executable = directory / 'agentapi'
    executable.write_text(f'#!{sys.executable}\n' + STANDIN.read_text(encoding='utf-8'), encoding='utf-8')
    executable.chmod(0o755)
    return directory


def private(directory: Path) -> AgentapiEnvironment:
    """The start environment Antigravity gives its MCP server, with the stand-in as ``agentapi``."""
    return AgentapiEnvironment({'PATH': os.environ.get('PATH', ''), 'HOME': '/not-kept',
                                'ANTIGRAVITY_AGENTAPI_EXE': str(directory / 'agentapi'),
                                'ANTIGRAVITY_CSRF_TOKEN': TOKEN, 'ANTIGRAVITY_LS_ADDRESS': '127.0.0.1:9'})


def sent(directory: Path) -> list[dict]:
    """Every stand-in agentapi run so far."""
    path = directory / 'calls.jsonl'
    return [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines()] if path.exists() else []


@pytest.fixture
def hosted(tmp_path: Path):
    """Build the independent host's backend with a push; its push is closed at the end."""
    built = []

    def build(agentapi: AgentapiEnvironment) -> tuple[StandaloneCalls, Driver]:
        """One backend whose Claude children are the test's ``Driver``."""
        calls = StandaloneCalls(tmp_path / 'data', tmp_path, {}, {}, agentapi)
        driver = calls.control.drivers['claude'] = Driver()
        built.append(calls)
        return calls, driver

    yield build
    for calls in built:
        calls.push.close()


def turn(calls: StandaloneCalls, session: str, request: dict) -> dict:
    """One hooked call in the served conversation's turn."""
    return associated(calls, session, request)


def stop(calls: StandaloneCalls, session: str) -> None:
    """The conversation's Stop hook: its turn ended."""
    calls.context({'operation': 'stop', 'session': session})


def open_notices(calls: StandaloneCalls) -> list[str]:
    """The queued notices the core still holds as undelivered."""
    return [identity for identity, document in calls.documents.items() if calls.control.notice_open(document)]


def expected_text(calls: StandaloneCalls, identity: str) -> str:
    """The ``notice_text`` of one queued notice, built from its core document as the host builds it."""
    event   = calls.documents[identity]
    message = event['body'] or (event.get('error') or {}).get('message') or event['outcome']
    return notice_text({'alias': event['agent'], 'event': event['outcome'], 'message': message,
                        'execution': event['execution'], 'request': event.get('request')})


# The end outcomes the core records (ExecutionEvents.finished); a wait's timed_out is a result flag, not an end.
@pytest.mark.parametrize('outcome', ['completed', 'failed', 'interrupted'])
def test_an_idle_served_conversation_gets_its_notice_pushed_once(hosted, agentapi: Path, outcome: str) -> None:
    """A child ending after the turn's Stop is sent to the served conversation and settled; no result repeats it."""
    calls, driver = hosted(private(agentapi))
    session = str(uuid.uuid4())
    calls.context({'operation': 'start', 'session': session})
    agent = turn(calls, session, CREATE)['result']['agent']
    stop(calls, session)
    driver.runs[agent].events.finished(outcome, last_message='done',
                                       error={'code': 'stand-in', 'message': 'broke'} if outcome == 'failed' else None)

    until(lambda: sent(agentapi))
    until(lambda: not open_notices(calls))
    [call] = sent(agentapi)
    assert call['argv'][:2] == ['send-message', session] and len(call['argv']) == 3
    assert call['argv'][2].splitlines()[0].startswith(f'[Graftling notice from {agent} · {outcome}')
    assert [call['argv'][2]] == [expected_text(calls, identity) for identity in calls.documents]
    assert call['env'] == {'ANTIGRAVITY_AGENTAPI_EXE': str(agentapi / 'agentapi'), 'ANTIGRAVITY_CSRF_TOKEN': TOKEN,
                           'ANTIGRAVITY_LS_ADDRESS': '127.0.0.1:9'}

    assert 'main_notices' not in turn(calls, session, DISCOVER)
    stop(calls, session)
    time.sleep(0.5)
    assert len(sent(agentapi)) == 1


def test_a_native_request_of_an_idle_conversations_child_is_pushed_once(hosted, agentapi: Path) -> None:
    """A child's native request (request_notices) while the served conversation is idle is sent and settled."""
    calls, driver = hosted(private(agentapi))
    session = str(uuid.uuid4())
    calls.context({'operation': 'start', 'session': session})
    agent = turn(calls, session, CREATE)['result']['agent']
    stop(calls, session)
    driver.runs[agent].events.request({'request_token': 'tok-1', 'request_id': 1, 'method': 'claude/can_use_tool',
                                       'params': {'tool_name': 'Bash', 'input': {'command': 'ls'}}})

    until(lambda: sent(agentapi))
    until(lambda: not open_notices(calls))
    [identity] = calls.documents
    assert identity.endswith(':request:tok-1')
    [call] = sent(agentapi)
    assert call['argv'] == ['send-message', session, expected_text(calls, identity)]
    assert call['argv'][2].splitlines()[0].startswith(f'[Graftling notice from {agent} · request')
    assert 'main_notices' not in turn(calls, session, DISCOVER)
    stop(calls, session)
    time.sleep(0.5)
    assert len(sent(agentapi)) == 1


def test_notices_that_arrive_during_a_turn_are_pushed_together_after_its_stop(hosted, agentapi: Path) -> None:
    """Nothing is sent while the turn runs; its Stop sends every pending notice as one message."""
    calls, driver = hosted(private(agentapi))
    session = str(uuid.uuid4())
    calls.context({'operation': 'start', 'session': session})
    first = turn(calls, session, CREATE)['result']['agent']
    second = turn(calls, session, {**CREATE, 'arguments': {**CREATE['arguments'], 'instruction': 'more'}})['result']['agent']
    driver.end(first)
    driver.end(second)
    until(lambda: len(calls.queue.get(session, [])) == 2)
    time.sleep(0.5)
    assert sent(agentapi) == []

    stop(calls, session)
    until(lambda: sent(agentapi))
    time.sleep(0.5)
    [call] = sent(agentapi)
    texts = call['argv'][2].split('\n\n[Graftling notice from ')
    assert len(texts) == 2 and texts[0].startswith(f'[Graftling notice from {first} ')
    assert texts[1].startswith(f'{second} ')


def test_wait_takes_the_end_and_nothing_is_pushed(hosted, agentapi: Path) -> None:
    """An end that the conversation's own wait returns is not sent again after the turn's Stop."""
    calls, driver = hosted(private(agentapi))
    session = str(uuid.uuid4())
    calls.context({'operation': 'start', 'session': session})
    agent = turn(calls, session, CREATE)['result']['agent']
    threading.Timer(0.3, driver.end, args=(agent,)).start()
    waited = turn(calls, session, {'action': 'execute', 'feature': 'wait',
                                   'arguments': {'agent': agent, 'timeout_seconds': 10}})
    assert not waited.get('error'), waited
    stop(calls, session)
    time.sleep(0.5)
    assert sent(agentapi) == []
    assert 'main_notices' not in turn(calls, session, DISCOVER)


def test_nothing_is_pushed_unbound_or_to_another_conversation(hosted, agentapi: Path) -> None:
    """No push before a conversation is bound; a refused conversation's hooks push nothing and receive nothing."""
    calls, driver = hosted(private(agentapi))
    other = str(uuid.uuid4())
    stop(calls, other)
    calls.push.poke()
    time.sleep(0.3)
    assert sent(agentapi) == []

    served = str(uuid.uuid4())
    calls.context({'operation': 'start', 'session': served})
    agent = turn(calls, served, CREATE)['result']['agent']
    driver.end(agent)
    until(lambda: calls.queue.get(served))
    # A native subagent: unprompted, refused at PreToolUse; its Stop does not end the served turn.
    calls.context({'operation': 'start', 'session': other, 'prompted': False})
    with pytest.raises(AgentsError):
        calls.context({'operation': 'prepare', 'tool': 'subagents', 'session': other, 'cwd': str(calls.cwd),
                       'agent': None, 'request': DISCOVER, 'prompted': False})
    stop(calls, other)
    time.sleep(0.5)
    assert sent(agentapi) == []

    stop(calls, served)
    until(lambda: sent(agentapi))
    assert [call['argv'][1] for call in sent(agentapi)] == [served]


def test_nothing_is_pushed_once_the_host_stops_and_the_next_result_carries_it(hosted, agentapi: Path) -> None:
    """After close no agentapi runs; the notice stays pending for main_notices."""
    calls, driver = hosted(private(agentapi))
    session = str(uuid.uuid4())
    calls.context({'operation': 'start', 'session': session})
    agent = turn(calls, session, CREATE)['result']['agent']
    stop(calls, session)
    calls.push.close()
    driver.end(agent)
    until(lambda: calls.queue.get(session))
    time.sleep(0.5)
    assert sent(agentapi) == []
    assert [notice['event']['alias'] for notice in turn(calls, session, DISCOVER)['main_notices']] == [agent]


@pytest.mark.parametrize('failure', ['missing', 'fail', 'hang'])
def test_a_failed_push_gives_every_notice_back_to_the_next_result(
    hosted, tmp_path: Path, request: pytest.FixtureRequest, capsys: pytest.CaptureFixture, failure: str,
) -> None:
    """No agentapi, a non-zero exit or a timeout requeues the notices; the next result carries them once."""
    if failure == 'missing':
        (tmp_path / 'empty').mkdir()
        directory, agentapi = None, AgentapiEnvironment({'PATH': str(tmp_path / 'empty'),
                                                         'ANTIGRAVITY_CSRF_TOKEN': TOKEN})
    else:
        directory = request.getfixturevalue('agentapi')
        (directory / 'mode').write_text(failure, encoding='utf-8')
        agentapi = private(directory)
    calls, driver = hosted(agentapi)
    calls.push.timeout = 1
    session = str(uuid.uuid4())
    calls.context({'operation': 'start', 'session': session})
    agent = turn(calls, session, CREATE)['result']['agent']
    stop(calls, session)
    driver.end(agent)

    log: list[str] = []
    until(lambda: log.append(capsys.readouterr().err) or 'subagents-notice push failed' in ''.join(log))
    assert TOKEN not in ''.join(log)
    if directory is not None:
        assert len(sent(directory)) == 1
    with calls.lock:
        assert calls.idle() and [notice['id'] for notice in calls.queue[session]] == open_notices(calls)

    carried = turn(calls, session, DISCOVER)['main_notices']
    assert [notice['event']['alias'] for notice in carried] == [agent]
    assert 'main_notices' not in turn(calls, session, DISCOVER)
    assert open_notices(calls) == []


def failure_logged(capsys: pytest.CaptureFixture, log: list[str], text: str) -> bool:
    """Whether the captured stderr so far holds ``text``."""
    log.append(capsys.readouterr().err)
    return text in ''.join(log)


def test_notice_text_the_system_cannot_pass_is_given_back_and_the_push_goes_on(
    hosted, agentapi: Path, capsys: pytest.CaptureFixture,
) -> None:
    """A NUL in a child's message fails that push only: the next result carries it once, a later push works."""
    calls, driver = hosted(private(agentapi))
    session = str(uuid.uuid4())
    calls.context({'operation': 'start', 'session': session})
    first = turn(calls, session, CREATE)['result']['agent']
    stop(calls, session)
    driver.runs[first].events.finished('completed', last_message='half\x00done')

    log: list[str] = []
    until(lambda: failure_logged(capsys, log, 'subagents-notice push failed: agentapi could not be started (ValueError)'))
    assert sent(agentapi) == [] and TOKEN not in ''.join(log)
    carried = turn(calls, session, DISCOVER)['main_notices']
    assert [notice['event']['alias'] for notice in carried] == [first]
    assert 'main_notices' not in turn(calls, session, DISCOVER)

    second = turn(calls, session, {**CREATE, 'arguments': {**CREATE['arguments'], 'instruction': 'more'}})['result']['agent']
    stop(calls, session)
    driver.end(second)
    until(lambda: sent(agentapi))
    assert sent(agentapi)[0]['argv'][2].startswith(f'[Graftling notice from {second} ')


@pytest.mark.parametrize('raising', ['settle', 'requeue'])
def test_a_raising_settle_or_requeue_is_logged_and_the_push_goes_on(
    hosted, agentapi: Path, capsys: pytest.CaptureFixture, raising: str,
) -> None:
    """An exception from the consumer's settle requeues the notice; one from requeue is logged; later pushes work."""
    calls, driver = hosted(private(agentapi))
    push = calls.push
    kept = getattr(push, raising)

    def broken(session: str, notices: list[dict]) -> None:
        """Fail as a consumer's queue operation might."""
        raise RuntimeError('stand-in queue failure')

    setattr(push, raising, broken)
    if raising == 'requeue':
        (agentapi / 'mode').write_text('fail', encoding='utf-8')
    session = str(uuid.uuid4())
    calls.context({'operation': 'start', 'session': session})
    first = turn(calls, session, CREATE)['result']['agent']
    stop(calls, session)
    driver.end(first)

    log: list[str] = []
    expected = ('subagents-notice push failed: RuntimeError while pushing; 1 kept' if raising == 'settle' else
                'subagents-notice push failed: agentapi send-message exited with code 3; requeue failed (RuntimeError)')
    until(lambda: failure_logged(capsys, log, expected))
    with calls.lock:
        assert calls.idle()
        assert [notice['event']['alias'] for notice in calls.queue.get(session, [])] == (
            [first] if raising == 'settle' else [])

    setattr(push, raising, kept)
    (agentapi / 'mode').unlink(missing_ok=True)
    second = turn(calls, session, {**CREATE, 'arguments': {**CREATE['arguments'], 'instruction': 'more'}})['result']['agent']
    stop(calls, session)
    driver.end(second)
    until(lambda: len(sent(agentapi)) == 2)
    assert sent(agentapi)[1]['argv'][2].startswith(f'[Graftling notice from {second} ')


def test_the_kept_environment_never_shows_its_values() -> None:
    """repr names the kept variables only; other variables are not kept."""
    kept = AgentapiEnvironment({'PATH': '/bin', 'ANTIGRAVITY_CSRF_TOKEN': TOKEN, 'HOME': '/home/someone'})
    assert TOKEN not in repr(kept) and 'ANTIGRAVITY_CSRF_TOKEN' in repr(kept) and 'HOME' not in repr(kept)


@pytest.mark.parametrize('name', ['AgentapiEnvironment', 'NoticePush'])
def test_the_push_parts_are_published(name: str) -> None:
    """Both names are exported, resolve, and the contract's graftling.antigravity row lists them."""
    contract = Path(graftling.__file__).with_name('PUBLIC_API.md').read_text(encoding='utf-8')
    row = next(line for line in contract.splitlines() if line.startswith('| `graftling.antigravity` |'))
    assert name in graftling.antigravity.__all__
    assert getattr(graftling.antigravity, name) is {'AgentapiEnvironment': AgentapiEnvironment,
                                                    'NoticePush': NoticePush}[name]
    assert f'`{name}`' in row


# ---------------------------------------------------------------- the real host process

SERVER = '''
import json, os, subprocess, sys, threading, time
from pathlib import Path
import graftling.claude.host as claude_host
from graftling.antigravity import host

where = Path(sys.argv.pop(1))
DUMP = "import json, os, sys; open(sys.argv[1], 'w').write(json.dumps(sorted(os.environ)))"


class Driver:
    """A child that records the environment a Runtime would inherit, and ends when the test releases it."""

    def prepare(self, runtime, caller, **options):
        return {'runtime': runtime}

    def require_available(self, connection):
        pass

    def start(self, run):
        run.events.session('native-' + run.agent[-6:])
        subprocess.run([sys.executable, '-c', DUMP, str(where / (run.agent + '.env.json'))],
                       env=dict(os.environ), check=True)

        def finish():
            while not (where / (run.agent + '.release')).exists():
                time.sleep(0.05)
            run.events.finished('completed', last_message='done')

        threading.Thread(target=finish, daemon=True).start()

    def interrupt(self, run):
        threading.Timer(0.2, run.events.finished, args=('interrupted',), kwargs={'last_message': 'stopped'}).start()
        return True

    def requests(self, run):
        return []

    def reply(self, run, request, response):
        return {}


claude_host.runtime_drivers = lambda *_: {'claude': Driver()}
sys.argv = ['host', *sys.argv[1:]]
host.main()
'''


def test_the_host_pushes_with_its_start_environment_and_its_children_get_none(
    standin, tmp_path: Path, agentapi: Path,  # noqa: F811
) -> None:
    """The real serve: agentapi gets the ANTIGRAVITY_* values; the host's children and host.log get none."""
    project = tmp_path / 'project'
    script = tmp_path / 'serve.py'
    script.write_text(SERVER, encoding='utf-8')
    servers = read_json(plugin_dir(project) / 'mcp_config.json')
    entry = servers['mcpServers']['graftling']
    entry['args'] = ['-P', str(script), str(tmp_path), *entry['args'][entry['args'].index('serve'):]]
    (plugin_dir(project) / 'mcp_config.json').write_text(json.dumps(servers), encoding='utf-8')
    started = {'ANTIGRAVITY_LS_ADDRESS': '127.0.0.1:9', 'ANTIGRAVITY_CSRF_TOKEN': TOKEN,
               'ANTIGRAVITY_AGENTAPI_EXE': str(agentapi / 'agentapi')}
    host = standin(environment(**started))
    session = str(uuid.uuid4())

    def call(request: dict) -> dict:
        """One hooked call of the served conversation."""
        assert host.hook('PreToolUse', tool_event(session, request, workspace=str(project))) == {'decision': 'allow'}
        result = host.call(request)
        assert not result['isError'], result
        assert host.hook('PostToolUse', tool_event(session, request, workspace=str(project))) == {}
        return result['structuredContent']

    assert host.hook('SessionStart', {'conversationId': session, 'workspacePaths': [str(project)]}) == {}
    agent = call(CREATE)['result']['agent']
    assert host.hook('Stop', {'conversationId': session, 'workspacePaths': [str(project)]}) == {}
    (tmp_path / f'{agent}.release').touch()

    until(lambda: sent(agentapi))
    [push] = sent(agentapi)
    assert push['argv'][:2] == ['send-message', session]
    assert push['env'] == started
    inherited = json.loads((tmp_path / f'{agent}.env.json').read_text(encoding='utf-8'))
    assert [name for name in inherited if name.upper().startswith('ANTIGRAVITY_')] == []

    until(lambda: 'subagents-notice pushed=1' in host_log(project))
    assert 'main_notices' not in call(DISCOVER)
    # A child still running when the host stops: its interrupted end is not pushed.
    call({**CREATE, 'arguments': {**CREATE['arguments'], 'instruction': 'more'}})
    assert host.hook('Stop', {'conversationId': session, 'workspacePaths': [str(project)]}) == {}
    assert host.close() == 0
    assert len(sent(agentapi)) == 1
    log = host_log(project)
    assert 'subagents host recorded its children stopped.' in log and TOKEN not in log
