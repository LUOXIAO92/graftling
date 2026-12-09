"""The Claude Code host module prepares at tool.run; the host accepts several Claude Code executables.

Node runs the module with a stand-in host object; fake executables live under
tmp_path. No real Claude Code, model or user path is used.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from uuid import uuid4

import pytest

import graftling
from graftling import AgentsError, AgentsResult
from graftling.claude import NativeCalls, claude_executables, claude_parent, configured_claude
from graftling.claude import executables
from graftling.claude.plugin import MARKETPLACE_DIRECTORY, claude_host_plugin, marketplace_module
from posix_only import SH_SCRIPT, require_posix

SOURCE = Path(graftling.__file__).resolve().parents[1]
TOOL = 'mcp__graftling__subagents'

# Drives the module: session.start, then each step of argv[3] (a JSON list); prints
# what every step returned and the context documents the module sent.
MOD = r'''
const {register} = await import(process.argv[1]);
const session = process.argv[2];
const steps = JSON.parse(process.argv[3]);
const handlers = new Map();
register((name, matcher, fn) => { handlers.set(fn && matcher.tool ? `${name}:${matcher.tool}` : name, fn ?? matcher);
  return {catch() {}}; });
const env = {GRAFTLING_CLAUDE_HOST_PYTHON: '/venv/python', GRAFTLING_CLAUDE_HOST_CONFIG: '/project/.agents-control/claude-host.json'};
const sent = [];
const host = {
 session: {id: async () => session, cwd: async () => '/project'},
 command: {register: async () => {}}, tool: {list: async () => []}, env: {get: async key => env[key]},
 process: {run: async (argv, options) => { sent.push(JSON.parse(options.stdin)); return {exitCode: 0, stdout: '{}', stderr: ''}; }},
 clock: {setTimeout: () => {}}, ui: {log: () => {}, place: async () => ({isPlaced: true})},
};
await handlers.get('session.start')(host, {}, async () => 'started');
const tool = 'mcp__graftling__subagents';
const results = [];
for (const step of steps) {
  if (step.hook === 'tool.check') {
    results.push(await handlers.get(`tool.check:${tool}`)(host, step.event, async () => step.decision));
  } else {
    // Claude Code's order: tool.call wraps the run, whose next() sends the MCP request.
    const run = (event) => handlers.get(`tool.run:${tool}`)(host, event, async () => {
      results.push({mcp: sent.length});
      return {result: '{}'};
    });
    results.push(step.hook === 'tool.run' ? await run(step.event)
      : await handlers.get(`tool.call:${tool}`)(host, step.event, run));
  }
}
console.log(JSON.stringify({results, sent}));
'''


def drive(tmp_path: Path, session: str, steps: list[dict]) -> dict:
    """Run ``steps`` through the module configuration --write generates; return results and sent documents."""
    if not shutil.which('node'):
        pytest.skip('Node is required')
    module = tmp_path / 'host_context.mjs'
    module.write_text(claude_host_plugin(tmp_path, 'host', 'Host.')[str(tmp_path / 'hooks/host_context.mjs')],
                      encoding='utf-8')
    result = subprocess.run(['node', '--input-type=module', '-e', MOD, module.as_uri(), session, json.dumps(steps)],
                            capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


# The envelope Claude Code puts around a tool's own arguments on tool.run and tool.call.
ENVELOPE = {'tool': TOOL, 'tool_use_id': 'toolu_1', 'requestMeta': {'turn': 3}, 'consent': 'granted', '$shadowed': []}
# A request with several words of text and arguments_file, as the model sends it.
REQUEST = {'action': 'execute', 'feature': 'notes.append', 'query': 'find the open notes',
           'arguments': {'text': 'several words of text'}, 'arguments_file': 'notes/args.json'}


def test_tool_check_starts_no_process_and_keeps_its_decision(tmp_path: Path) -> None:
    """allow/ask pass unchanged and deny stays; a native subagent is refused; no context document is sent."""
    steps = [{'hook': 'tool.check', 'event': {'input': REQUEST}, 'decision': {'decision': 'allow'}},
             {'hook': 'tool.check', 'event': {'input': REQUEST},
              'decision': {'decision': 'ask', 'reason': 'confirm', 'ceiling': 'ask'}},
             {'hook': 'tool.check', 'event': {'input': REQUEST}, 'decision': {'decision': 'deny', 'reason': 'no'}},
             {'hook': 'tool.check', 'event': {'input': REQUEST, 'agentId': 'child'}, 'decision': {'decision': 'allow'}},
             {'hook': 'tool.run', 'event': {**REQUEST, **ENVELOPE, 'agentId': 'child'}}]
    found = drive(tmp_path, str(uuid4()), steps)
    assert found['results'] == [
        {'decision': 'allow'}, {'decision': 'ask', 'reason': 'confirm', 'ceiling': 'ask'},
        {'decision': 'deny', 'reason': 'no'},
        {'decision': 'deny', 'reason': 'This MCP owner is bound to the Main conversation.'},
        {'deny': 'This MCP owner is bound to the Main conversation.'}]
    assert found['sent'] == []


def test_tool_run_prepares_the_exact_request_that_the_mcp_call_and_end_name(tmp_path: Path) -> None:
    """prepare (tool.run) -> MCP request -> end (tool.call) name one request; the host keeps nothing after."""
    session = str(uuid4())
    found = drive(tmp_path, session, [{'hook': 'tool.call', 'event': {**REQUEST, **ENVELOPE}}])
    prepare, end = found['sent']
    assert found['results'][0] == {'mcp': 1}, 'prepare was sent before the MCP request'
    assert prepare == {'operation': 'prepare', 'tool': 'subagents', 'session': session, 'cwd': '/project',
                       'agent': None, 'request': REQUEST}
    assert end == {'operation': 'end', 'tool': 'subagents', 'session': session, 'request': REQUEST}

    # The host consumes the association the MCP request names, and end leaves nothing behind.
    served = []
    calls = NativeCalls(lambda session, cwd: lambda tool, request: served.append(request) or AgentsResult({}),
                        tmp_path)
    assert calls.context({**prepare, 'cwd': str(tmp_path)}) == {'prepared': True}
    assert calls.call(dict(REQUEST)).failed is False
    assert calls.context(end) == {'ended': True}
    assert served == [REQUEST]
    assert (calls.prepared, calls.queued, calls.running) == ([], [], [])


def test_both_module_copies_are_current_and_parse() -> None:
    """The marketplace copy is the template's output, and Node parses both."""
    if not shutil.which('node'):
        pytest.skip('Node is required')
    template = Path(executables.__file__).with_name('host_context.mjs')
    copy = MARKETPLACE_DIRECTORY / 'hooks' / 'host_context.mjs'
    assert copy.read_text(encoding='utf-8') == marketplace_module()
    for module in (template, copy):
        checked = subprocess.run(['node', '--check', str(module)], capture_output=True, text=True, timeout=30)
        assert checked.returncode == 0, checked.stderr
        text = module.read_text(encoding='utf-8')
        check = text[text.index("on('tool.check'"):text.index("on('tool.run'")]
        assert 'context(' not in check and 'process.run' not in check


def executable(path: Path) -> Path:
    """Create an executable stand-in at ``path``."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('#!/bin/sh\n')
    path.chmod(0o755)
    return path


def desktop(home: Path, slot: str) -> Path:
    """The Claude Desktop App's Claude Code in ``slot`` under ``home``."""
    return (home / 'Library' / 'Application Support' / 'Claude' / 'claude-code-fixed' / slot
            / 'claude.app' / 'Contents' / 'MacOS' / 'claude')


@pytest.fixture
def machine(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict:
    """A home with a CLI on PATH, ~/.local/bin/claude and two Desktop App slots; one more name for the CLI."""
    require_posix(SH_SCRIPT)
    home = tmp_path / 'home'
    cli = executable(tmp_path / 'bin' / 'claude')
    local = executable(home / '.local' / 'bin' / 'claude')
    slots = [executable(desktop(home, 'a1')), executable(desktop(home, 'b2'))]
    desktop(home, 'c3').parent.mkdir(parents=True)
    desktop(home, 'c3').write_text('not executable')
    alias = tmp_path / 'alias'
    alias.mkdir()
    (alias / 'claude').symlink_to(cli)
    monkeypatch.setenv('HOME', str(home))
    monkeypatch.setenv('PATH', os.pathsep.join([str(cli.parent), str(alias), os.environ['PATH']]))
    return {'home': home, 'cli': cli, 'local': local, 'slots': slots}


def test_discovery_finds_the_cli_and_each_desktop_slot_once(machine: dict) -> None:
    """PATH, ~/.local/bin and each executable Desktop slot; a second name for one file is not listed again."""
    assert claude_executables() == [machine['cli'], machine['local'], *machine['slots']]


def run_host(*arguments: str, cwd: Path) -> subprocess.CompletedProcess:
    """Run the host module from this checkout with this test's environment."""
    return subprocess.run([sys.executable, '-m', 'graftling.claude.host', *arguments], cwd=cwd,
                          env={**os.environ, 'PYTHONPATH': str(SOURCE)}, capture_output=True, text=True,
                          timeout=60, input='')


def recorded(project: Path) -> object:
    """The ``claude`` value of the project's host configuration."""
    return json.loads((project / '.agents-control' / 'claude-host.json').read_text(encoding='utf-8'))['claude']


def test_configuration_records_what_it_finds_or_what_is_named(tmp_path: Path, machine: dict) -> None:
    """No --claude: every one found, as a list; one --claude: that path as before; several: a list."""
    project = tmp_path / 'project'
    project.mkdir()
    assert run_host('configuration', '--project', str(project), '--write', cwd=project).returncode == 0
    assert recorded(project) == [str(path) for path in (machine['cli'], machine['local'], *machine['slots'])]
    one = run_host('configuration', '--project', str(project), '--claude', str(machine['cli']), '--write', cwd=project)
    assert one.returncode == 0, one.stderr
    assert recorded(project) == str(machine['cli'])
    several = run_host('configuration', '--project', str(project), '--claude', str(machine['cli']),
                       '--claude', str(machine['slots'][0]), '--write', cwd=project)
    assert several.returncode == 0, several.stderr
    assert recorded(project) == [str(machine['cli']), str(machine['slots'][0])]


def test_configuration_without_any_claude_says_to_name_one(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Nothing found and no --claude: a usage error naming --claude; nothing written."""
    require_posix(SH_SCRIPT)
    project = tmp_path / 'project'
    project.mkdir()
    monkeypatch.setenv('HOME', str(tmp_path / 'home'))
    monkeypatch.setenv('PATH', str(tmp_path / 'empty'))
    result = run_host('configuration', '--project', str(project), '--write', cwd=project)
    assert result.returncode == 2
    assert 'no Claude Code executable was found' in result.stderr and '--claude <path>' in result.stderr
    assert not (project / '.agents-control').exists()


def test_configured_claude_takes_one_path_or_a_list() -> None:
    """The legacy string and a list are allowed; anything else is refused."""
    assert configured_claude('/opt/claude') == [Path('/opt/claude')]
    assert configured_claude(['/opt/claude', '/usr/bin/claude']) == [Path('/opt/claude'), Path('/usr/bin/claude')]
    for value in ([], 'claude', ['/opt/claude', 'relative'], [''], 3, None, {'path': '/opt/claude'}):
        with pytest.raises(ValueError):
            configured_claude(value)


def parent_is(monkeypatch: pytest.MonkeyPatch, path: Path | None, pid: int = 4321) -> None:
    """Make ``path`` the direct parent's executable."""
    monkeypatch.setattr(executables, 'parent_pid', lambda: pid)
    monkeypatch.setattr(executables, 'process_executable', lambda value: path if value == pid else None)


def test_a_new_desktop_slot_is_accepted_and_pinned(machine: dict, monkeypatch: pytest.MonkeyPatch) -> None:
    """The recorded slot is gone after an App update; the same binary in the new slot is the parent."""
    old, new = machine['slots']
    shutil.rmtree(old.parents[3])
    parent_is(monkeypatch, new)
    assert claude_parent([machine['cli'], old]) == (4321, new.resolve())
    # Exactly one allowed executable, such as the CLI, still accepts only itself.
    parent_is(monkeypatch, machine['cli'])
    assert claude_parent([machine['cli']]) == (4321, machine['cli'].resolve())


def test_other_parents_are_refused_naming_what_ran_and_what_is_allowed(
        tmp_path: Path, machine: dict, monkeypatch: pytest.MonkeyPatch) -> None:
    """Another user's Desktop slot, a CLI not allowed and an unreadable parent are refused, readable first."""
    allowed = [machine['slots'][0]]
    other_home = executable(desktop(tmp_path / 'other-home', 'b2'))
    for observed in (other_home, machine['cli'], machine['local']):
        parent_is(monkeypatch, observed)
        with pytest.raises(AgentsError) as refused:
            claude_parent(allowed, hint='Run the configuration again.')
        assert refused.value.code == 'authority-denied'
        message = str(refused.value)
        assert message.startswith(f'This host was started by {observed} (pid 4321), but it accepts only a direct '
                                  f'parent that is one of these Claude Code executables: {allowed[0]}. '
                                  'Run the configuration again. {')
        facts = json.loads(message[message.index('{'):])
        assert facts == {'stage': 'serve', 'parent_pid': 4321, 'observed_executable': str(observed),
                         'allowed_executables': [str(allowed[0])]}
    parent_is(monkeypatch, None)
    with pytest.raises(AgentsError, match='could not be read'):
        claude_parent(allowed)


def test_serve_refusal_leads_with_the_parent_the_list_and_the_command(tmp_path: Path, machine: dict) -> None:
    """A host started by this test, not an allowed Claude Code, logs the readable refusal; no channel."""
    project = tmp_path / 'project'
    project.mkdir()
    assert run_host('configuration', '--project', str(project), '--write', cwd=project).returncode == 0
    run_host('serve', '--config', str(project / '.agents-control' / 'claude-host.json'), cwd=project)
    log = (project / '.agents-control' / 'host.log').read_text(encoding='utf-8')
    allowed = ', '.join(str(path) for path in (machine['cli'], machine['local'], *machine['slots']))
    assert 'authority-denied' in log and 'This host was started by ' in log
    assert f'one of these Claude Code executables: {allowed}.' in log
    assert f'configuration --project {project.resolve()} --write' in log
    assert not (project / '.agents-control' / 'live' / 'channel.json').exists()


def test_every_graftling_claude_name_is_in_the_contract_row() -> None:
    """PUBLIC_API.md 1.3 lists each name graftling.claude exports, and each resolves."""
    import graftling.claude as package

    contract = Path(graftling.__file__).with_name('PUBLIC_API.md').read_text(encoding='utf-8')
    row = next(line for line in contract.splitlines() if line.startswith('| `graftling.claude` |'))
    for name in package.__all__:
        assert f'`{name}`' in row, name
        assert getattr(package, name) is not None
