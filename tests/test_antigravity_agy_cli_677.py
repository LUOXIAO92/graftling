"""The notice push runs ``agy agentapi send-message`` when it is given the ``agy`` CLI itself (677).

Real ``agy`` sets ``ANTIGRAVITY_AGENTAPI_EXE`` to its own program, which takes
``send-message`` only after its ``agentapi`` subcommand, and puts a ``/bin/sh``
wrapper named ``agentapi`` on ``PATH``. Stand-ins only: a ``#!`` script named
``agy`` plays that program. No test starts ``agy`` or the real ``agentapi``.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import uuid

import pytest

from graftling.antigravity import AgentapiEnvironment
from graftling.antigravity.host import StandaloneCalls, host_command
from graftling.antigravity.plugin import shell_command
from posix_only import require_posix
from test_antigravity_host_657 import associated
from test_antigravity_notice_push_670 import (  # noqa: F401 - hosted is a fixture
    CREATE, TOKEN, hosted, open_notices, stop, until,
)

# The stand-in agy: records its arguments, then exits 2 (as agy's parser does) unless they start with agentapi.
AGY = """
import json, sys
from pathlib import Path
with (Path(__file__).resolve().parent / 'calls.jsonl').open('a', encoding='utf-8') as stream:
    stream.write(json.dumps(sys.argv[1:]) + '\\n')
sys.exit(0 if sys.argv[1:2] == ['agentapi'] else 2)
"""


@pytest.fixture
def agy(tmp_path: Path) -> Path:
    """The stand-in ``agy`` program, ``0755`` in a directory of its own."""
    require_posix('the stand-in agy is a #! script')
    directory = tmp_path / 'agy-app'
    directory.mkdir()
    program = directory / 'agy'
    program.write_text(f'#!{sys.executable}\n' + AGY, encoding='utf-8')
    program.chmod(0o755)
    return program


@pytest.fixture
def wrapper(tmp_path: Path, agy: Path) -> Path:
    """A ``bin`` directory holding agy's ``agentapi`` wrapper, as real agy lays it out; it marks each run."""
    directory = tmp_path / 'app-data' / 'bin'
    directory.mkdir(parents=True)
    script = directory / 'agentapi'
    script.write_text(f'#!/bin/sh\necho ran >> "{directory}/wrapper-ran"\nexec "{agy}" agentapi "$@"\n',
                      encoding='utf-8')
    script.chmod(0o755)
    return directory


def runs(agy: Path) -> list[list[str]]:
    """Every stand-in agy run so far: its arguments."""
    path = agy.parent / 'calls.jsonl'
    return [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines()] if path.exists() else []


def variables(path: str, executable: Path | None) -> dict:
    """agy's start variables: ``PATH`` and, when given, ``ANTIGRAVITY_AGENTAPI_EXE``."""
    named = {'ANTIGRAVITY_AGENTAPI_EXE': str(executable)} if executable else {}
    return {'PATH': path, **named, 'ANTIGRAVITY_CSRF_TOKEN': TOKEN, 'ANTIGRAVITY_LS_ADDRESS': '127.0.0.1:9'}


def test_agy_named_by_the_variable_gets_its_agentapi_subcommand(agy: Path) -> None:
    """Without any agentapi on PATH, agy runs once as ``agy agentapi send-message``, with the title before the ids."""
    environment = AgentapiEnvironment(variables('/usr/bin:/bin', agy))
    assert environment.send_message('conversation-1', 'notice text') is None
    assert environment.send_message('conversation-1', 'notice text', title='graftling') is None
    assert runs(agy) == [['agentapi', 'send-message', 'conversation-1', 'notice text'],
                         ['agentapi', 'send-message', '--title=graftling', 'conversation-1', 'notice text']]


def test_agy_beside_its_path_wrapper_runs_once_and_the_wrapper_alone_works_too(agy: Path, wrapper: Path) -> None:
    """With the variable, agy itself runs once; with only the wrapper on PATH, the wrapper runs ``send-message``."""
    path = f'{wrapper}{os.pathsep}/usr/bin{os.pathsep}/bin'
    assert AgentapiEnvironment(variables(path, agy)).send_message('conversation-1', 'one') is None
    assert runs(agy) == [['agentapi', 'send-message', 'conversation-1', 'one']]
    assert not (wrapper / 'wrapper-ran').exists()

    assert AgentapiEnvironment(variables(path, None)).send_message('conversation-1', 'two') is None
    assert runs(agy)[1:] == [['agentapi', 'send-message', 'conversation-1', 'two']]
    assert (wrapper / 'wrapper-ran').read_text(encoding='utf-8') == 'ran\n'


def test_an_agy_a_sandbox_could_write_is_refused_and_never_run(tmp_path: Path, agy: Path) -> None:
    """agy in an untrusted directory is refused like any agentapi; the reason names no path."""
    environment = AgentapiEnvironment(variables('/usr/bin:/bin', agy), untrusted=[tmp_path])
    reason = environment.send_message('conversation-1', 'notice text')
    assert reason.startswith('agentapi was refused (') and 'workspace' in reason
    assert str(tmp_path) not in reason and str(agy) not in reason and TOKEN not in reason
    assert runs(agy) == []


def test_an_idle_conversation_gets_its_notice_through_agy(hosted, agy: Path) -> None:
    """End to end: the host pushes the served conversation's notice with ``agy agentapi send-message`` and settles it."""
    calls, driver = hosted(AgentapiEnvironment(variables('/usr/bin:/bin', agy)))
    session = str(uuid.uuid4())
    calls.context({'operation': 'start', 'session': session})
    agent = associated(calls, session, CREATE)['result']['agent']
    stop(calls, session)
    driver.runs[agent].events.finished('completed', last_message='done')

    until(lambda: runs(agy))
    until(lambda: not open_notices(calls))
    [run] = runs(agy)
    assert run[:3] == ['agentapi', 'send-message', session] and len(run) == 4


def test_the_guide_leaves_nothing_after_the_register_command_on_its_line(tmp_path: Path) -> None:
    """The register command stands on its own line; the next text does not start with ``--``."""
    calls = StandaloneCalls(tmp_path / 'data', tmp_path, {}, {}, None)
    calls.register_command = host_command('register-agentapi', tmp_path)
    try:
        session = str(uuid.uuid4())
        calls.context({'operation': 'start', 'session': session})
        text = calls.context({'operation': 'guide', 'session': session, 'prompted': True})['guide']
    finally:
        calls.push.close()

    command = shell_command(calls.register_command)
    assert 'cannot push child Agent notices into this conversation yet' in text
    assert command in text.splitlines()
    assert not text.split(command, 1)[1].lstrip().startswith('--')
