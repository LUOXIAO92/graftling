"""Antigravity PreToolUse hook controlled forwarding of authenticated host prepare decisions.

Covers the direct ``handle`` seam and the public CLI ``python -m graftling.antigravity.hook``
over a real local ``worker_connection`` channel, without starting Antigravity.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import uuid

import pytest

from graftling import AgentsError, worker_connection
from graftling.antigravity import hook
from graftling.antigravity.hook import guidance, handle

SOURCE = Path(__file__).resolve().parents[1] / 'src'
TOOL = 'mcp_graftling_graftling_subagents'
SECRET = 'TOP-SECRET-RAW-VALUE-DO-NOT-ECHO'


def clean_env(**extra: str) -> dict[str, str]:
    """Environment stripped of channel, managed-child and ambient ANTIGRAVITY_* variables."""
    kept = {name: value for name, value in os.environ.items()
            if name not in ('GRAFTLING_CONNECTION', 'GRAPHTRAJ_CLI_CONNECTION', 'GRAFTLING_DATA_ROOT',
                            'GRAFTLING_MEMBER_RUN') and not name.upper().startswith('ANTIGRAVITY_')}
    return {**kept, 'PYTHONPATH': str(SOURCE), **extra}


def tool_event(project: Path, *, tool_name: str = TOOL, arguments: dict | None = None,
               session: str | None = None) -> dict:
    """Build a PreToolUse or PostToolUse hook payload."""
    return {
        'conversationId': session or str(uuid.uuid4()),
        'cwd': str(project),
        'lastUserInput': 'run tool',
        'workspacePaths': [str(project)],
        'toolCall': {'name': tool_name, 'args': arguments if arguments is not None else {'action': 'discover'}},
    }


def make_config(project: Path) -> dict:
    return {'cwd': str(project), 'channel_file': str(project / 'live' / 'channel.json')}


def patch_channel(monkeypatch: pytest.MonkeyPatch, reply_or_fn) -> list[dict]:
    """Stub ``live_channel`` and ``connection_operation`` and clear ambient caller env."""
    for name in list(os.environ):
        if name in ('GRAFTLING_CONNECTION', 'GRAPHTRAJ_CLI_CONNECTION', 'GRAFTLING_MEMBER_RUN') \
                or name.upper().startswith('ANTIGRAVITY_'):
            monkeypatch.delenv(name, raising=False)
    seen: list[dict] = []
    monkeypatch.setattr(hook, 'live_channel', lambda _path: {'address': 'fake-channel'})

    def fake_operation(address: str, document: dict, *, authenticate: bool = False):
        assert address == 'fake-channel' and authenticate is True
        seen.append(document)
        return reply_or_fn(document) if callable(reply_or_fn) else reply_or_fn

    monkeypatch.setattr(hook, 'connection_operation', fake_operation)
    return seen


def assert_single_line_non_sensitive(stderr: str, *forbidden: str) -> None:
    lines = [line for line in stderr.splitlines() if line.strip()]
    assert len(lines) == 1, f'expected exactly one stderr diagnostic line, got: {stderr!r}'
    for token in forbidden:
        assert token not in stderr, f'sensitive token leaked to stderr: {stderr!r}'


# ---------------------------------------------------------------- default & allowed decisions


def test_default_prepare_reply_without_decision_returns_allow(tmp_path: Path, monkeypatch, capsys) -> None:
    """Backward compatibility: default ``{'prepared': True}`` still answers ``{'decision': 'allow'}``."""
    patch_channel(monkeypatch, {'prepared': True})
    result = handle('PreToolUse', tool_event(tmp_path), make_config(tmp_path), 'graftling', 'graftling', ('subagents',))
    assert result == {'decision': 'allow'}
    assert capsys.readouterr().err == ''


@pytest.mark.parametrize('decision', ['allow', 'deny', 'ask', 'force_ask'])
@pytest.mark.parametrize('reason_field, expected_reason', [
    (None, None),
    (('reason', None), None),
    (('reason', ''), None),
    (('reason', 'Please confirm this action.'), 'Please confirm this action.'),
])
def test_controlled_decisions_and_reason_forwarding(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    decision: str,
    reason_field: tuple[str, object] | None,
    expected_reason: str | None,
) -> None:
    """All four allowed decisions forward accurately, adding ``reason`` only when it is a non-empty string."""
    reply: dict[str, object] = {'prepared': True, 'decision': decision}
    if reason_field is not None:
        reply[reason_field[0]] = reason_field[1]
    patch_channel(monkeypatch, reply)

    result = handle('PreToolUse', tool_event(tmp_path), make_config(tmp_path), 'graftling', 'graftling', ('subagents',))

    expected = {'decision': decision} if expected_reason is None else {'decision': decision, 'reason': expected_reason}
    assert result == expected
    assert capsys.readouterr().err == ''


# ---------------------------------------------------------------- fail-closed validation


@pytest.mark.parametrize('bad_reply', [
    {'prepared': True, 'decision': 'auto_approve'},
    {'prepared': True, 'decision': 'auto_approve', 'reason': 'skip prompt'},
    {'prepared': True, 'decision': 'permit'},
    {'prepared': True, 'decision': f'{SECRET}\nsecond-line'},
    {'prepared': True, 'decision': ''},
    {'prepared': True, 'decision': None},
    {'prepared': True, 'decision': 123},
    {'prepared': True, 'decision': True},
    {'prepared': True, 'decision': ['allow', SECRET]},
    {'prepared': True, 'decision': {'decision': 'allow', 'secret': SECRET}},
])
def test_unsupported_decision_fails_closed_without_leaking_values(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    bad_reply: dict,
) -> None:
    """``auto_approve``, unknown strings, empty/None, non-strings and unhashables fail closed with deny."""
    patch_channel(monkeypatch, bad_reply)

    result = handle('PreToolUse', tool_event(tmp_path), make_config(tmp_path), 'graftling', 'graftling', ('subagents',))
    stderr = capsys.readouterr().err

    assert result['decision'] == 'deny'
    assert isinstance(result.get('reason'), str) and result['reason']
    assert SECRET not in result['reason']
    assert_single_line_non_sensitive(stderr, SECRET)


@pytest.mark.parametrize('non_dict_reply', [
    None,
    ['allow', SECRET],
    f'allow-{SECRET}',
    42,
    True,
])
def test_non_dict_prepare_reply_fails_closed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    non_dict_reply: object,
) -> None:
    """A non-dict reply from the host fails closed with deny and a single non-sensitive diagnostic line."""
    patch_channel(monkeypatch, non_dict_reply)

    result = handle('PreToolUse', tool_event(tmp_path), make_config(tmp_path), 'graftling', 'graftling', ('subagents',))
    stderr = capsys.readouterr().err

    assert result['decision'] == 'deny'
    assert isinstance(result.get('reason'), str) and result['reason']
    assert SECRET not in result['reason']
    assert_single_line_non_sensitive(stderr, SECRET)


@pytest.mark.parametrize('base_reply', [
    {'prepared': True},
    {'prepared': True, 'decision': 'allow'},
    {'prepared': True, 'decision': 'force_ask'},
])
@pytest.mark.parametrize('bad_reason', [
    123,
    False,
    [SECRET],
    {'secret': SECRET},
])
def test_invalid_reason_type_fails_closed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    base_reply: dict,
    bad_reason: object,
) -> None:
    """Any ``reason`` that is neither None nor str fails closed, with or without ``decision``."""
    patch_channel(monkeypatch, {**base_reply, 'reason': bad_reason})

    result = handle('PreToolUse', tool_event(tmp_path), make_config(tmp_path), 'graftling', 'graftling', ('subagents',))
    stderr = capsys.readouterr().err

    assert result['decision'] == 'deny'
    assert isinstance(result.get('reason'), str) and result['reason']
    assert SECRET not in result['reason']
    assert_single_line_non_sensitive(stderr, SECRET)


# ---------------------------------------------------------------- unchanged events and refusals


def test_unchanged_events_step_aside_and_agents_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Non-associated tools, PostToolUse, Stop, SessionStart, PreInvocation, managed child and AgentsError stay intact."""
    seen = patch_channel(monkeypatch, lambda doc: (
        {'guide': 'register now'} if doc['operation'] == 'guide' else {'ok': True}
    ))
    config = make_config(tmp_path)

    # Non-associated tool: allows without calling host.
    unrelated = tool_event(tmp_path, tool_name='run_command', arguments={'CommandLine': 'echo hi'})
    assert handle('PreToolUse', unrelated, config, 'graftling', 'graftling', ('subagents',)) == {'decision': 'allow'}
    assert seen == []

    # PostToolUse and Stop: return {}.
    assert handle('PostToolUse', tool_event(tmp_path), config, 'graftling', 'graftling', ('subagents',)) == {}
    assert handle('Stop', {'conversationId': str(uuid.uuid4())}, config, 'graftling', 'graftling', ('subagents',)) == {}
    assert [doc['operation'] for doc in seen] == ['end', 'stop']

    # SessionStart and PreInvocation: return guidance.
    assert handle('SessionStart', {'conversationId': str(uuid.uuid4()), 'lastUserInput': 'hi'},
                  config, 'graftling', 'graftling', ('subagents',)) == guidance('register now')
    assert handle('PreInvocation', {'conversationId': str(uuid.uuid4()), 'lastUserInput': 'hi'},
                  config, 'graftling', 'graftling', ('subagents',)) == guidance('register now')

    # Managed child step-aside: returns allow without calling host.
    seen.clear()
    monkeypatch.setenv('GRAFTLING_MEMBER_RUN', 'member-1')
    assert handle('PreToolUse', tool_event(tmp_path), config, 'graftling', 'graftling', ('subagents',)) \
        == {'decision': 'allow'}
    assert seen == []
    monkeypatch.delenv('GRAFTLING_MEMBER_RUN')
    capsys.readouterr()

    # AgentsError refusal: prints code/message to stderr and denies PreToolUse.
    def fail_op(_address: str, _doc: dict, *, authenticate: bool = False):
        raise AgentsError('authority-denied', 'Not the served conversation.')

    monkeypatch.setattr(hook, 'connection_operation', fail_op)
    denied = handle('PreToolUse', tool_event(tmp_path), config, 'graftling', 'graftling', ('subagents',))
    assert denied == {'decision': 'deny', 'reason': 'Not the served conversation.'}
    assert 'authority-denied: Not the served conversation.' in capsys.readouterr().err


# ---------------------------------------------------------------- CLI main() over a real local channel


@pytest.mark.parametrize('host_reply, expected_decision, expected_reason, expect_stderr', [
    ({'prepared': True}, 'allow', None, False),
    ({'prepared': True, 'decision': 'force_ask', 'reason': 'Approve budget extension?'},
     'force_ask', 'Approve budget extension?', False),
    ({'prepared': True, 'decision': 'ask', 'reason': 'Confirm role change'}, 'ask', 'Confirm role change', False),
    ({'prepared': True, 'decision': 'deny', 'reason': 'Blocked by policy'}, 'deny', 'Blocked by policy', False),
    ({'prepared': True, 'decision': 'auto_approve', 'reason': SECRET}, 'deny', None, True),
    (['allow', SECRET], 'deny', None, True),
    ({'prepared': True, 'decision': 'allow', 'reason': [SECRET]}, 'deny', None, True),
])
def test_cli_main_forwards_decisions_and_fails_closed_over_real_channel(
    tmp_path: Path,
    host_reply: object,
    expected_decision: str,
    expected_reason: str | None,
    expect_stderr: bool,
) -> None:
    """``python -m graftling.antigravity.hook`` always exits 0 with one JSON object on stdout."""
    project = tmp_path / 'project'
    live = project / 'live'
    live.mkdir(parents=True)
    channel_file = live / 'channel.json'
    config_file = project / 'antigravity-host.json'
    config_file.write_text(json.dumps({'cwd': str(project), 'channel_file': str(channel_file)}), encoding='utf-8')

    def operate(document: dict) -> object:
        assert document['operation'] == 'prepare'
        return host_reply

    with worker_connection(live, operate) as address:
        channel_file.write_text(json.dumps({'address': address}), encoding='utf-8')
        done = subprocess.run(
            [sys.executable, '-P', '-m', 'graftling.antigravity.hook', '--config', str(config_file), 'PreToolUse'],
            input=json.dumps(tool_event(project)),
            capture_output=True, text=True, encoding='utf-8', env=clean_env(), timeout=30,
        )

    assert done.returncode == 0, done.stderr
    output = json.loads(done.stdout)
    assert output['decision'] == expected_decision
    if expected_reason is not None:
        assert output == {'decision': expected_decision, 'reason': expected_reason}
    elif not expect_stderr:
        assert output == {'decision': expected_decision}
    else:
        assert isinstance(output.get('reason'), str) and output['reason']
        assert SECRET not in output['reason']
        assert_single_line_non_sensitive(done.stderr, SECRET)
    if not expect_stderr:
        assert done.stderr == ''
