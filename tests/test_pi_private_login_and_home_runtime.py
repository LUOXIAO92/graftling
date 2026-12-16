"""A Pi child's stored login, its Pi and Node under the Home, and the destination diagnosis.

The login is never a link into the native Home: each run writes a private 0600
file with only the selected provider's entry and removes it when the run ends.
A Pi package and Node runtime under the Home are readable and write-protected,
the Home and general user-data directories never as a whole.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import stat
import sys
import threading

import pytest

from graftling.models import discover_models, pi_destination
from graftling.pi.execution import PiExecution
from graftling.runtime import RuntimeAdapterError
from posix_only import SHEBANG, require_posix


LOGIN = {'p': {'type': 'oauth', 'access': 'access-p', 'refresh': 'refresh-p'},
         'other': {'type': 'api_key', 'key': 'other-provider-secret'}}


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """An empty host Home whose native Pi directory stores logins for two providers."""
    home = tmp_path.resolve() / 'home'
    (home / '.pi/agent').mkdir(parents=True)
    (home / '.pi/agent/auth.json').write_text(json.dumps(LOGIN), encoding='utf-8')
    monkeypatch.setenv('HOME', str(home))
    return home


def execution(tmp_path: Path, home: Path, **fields: object) -> PiExecution:
    """A read-only Pi child of provider ``p`` whose launch reads the Home's native directory."""
    root = tmp_path.resolve()
    (root / 'worktree').mkdir(parents=True, exist_ok=True)
    directory = root / 'data/native/member'
    directory.mkdir(parents=True, exist_ok=True)
    request = {'executable': '/bin/pi', 'provider': 'p', 'model': 'm', 'worktree_path': str(root / 'worktree'),
               'agent_dir': str(home / '.pi/agent'), 'instructions': '', 'sandbox_python': sys.executable,
               'sandbox_path': '/usr/bin:/bin', 'worktree_access': 'read', 'provider_domain': 'p.example',
               **fields}
    return PiExecution(request, 'task', directory, lambda *a: None, lambda *a: None,
                       directory / 'trace.jsonl', None)


def policy_document(turn: PiExecution) -> dict:
    """Return the full sandbox policy document the launch wrote."""
    return json.loads((turn.directory / 'pi-policy.json').read_text(encoding='utf-8'))


def policy(turn: PiExecution) -> dict:
    """Return the filesystem rules of the sandbox policy the launch wrote."""
    return policy_document(turn)['filesystem']


def private_login(turn: PiExecution) -> Path:
    """Return where this execution keeps its private ``auth.json``."""
    return turn.trace.with_suffix('.pi') / 'agent/auth.json'


def custom_models(turn: PiExecution) -> dict:
    """Return the generated ``models.json`` document for a routed launch."""
    return json.loads((turn.trace.with_suffix('.pi') / 'agent/models.json').read_text(encoding='utf-8'))


def covered(paths: list[str], target: Path) -> bool:
    """Whether any listed path is ``target`` or a directory containing it."""
    return any(target.resolve().is_relative_to(Path(path).resolve()) for path in paths)


# -- the private login file ---------------------------------------------------------

def test_the_login_is_a_private_file_with_only_the_selected_provider(tmp_path: Path, home: Path) -> None:
    turn = execution(tmp_path, home)
    turn.prepare_launch(None)
    login = private_login(turn)
    mode = os.lstat(login).st_mode
    assert stat.S_ISREG(mode) and not login.is_symlink()
    assert stat.S_IMODE(mode) == 0o600
    assert json.loads(login.read_text(encoding='utf-8')) == {'p': LOGIN['p']}
    filesystem = policy(turn)
    source = home / '.pi/agent'
    # The native login is never granted; its directory stays denied for reading and writing.
    assert not covered(filesystem['allowRead'], source / 'auth.json')
    assert str(source) in filesystem['denyRead'] and str(source) in filesystem['denyWrite']


def test_a_link_left_by_an_older_version_is_replaced_and_never_written_through(tmp_path: Path, home: Path) -> None:
    turn = execution(tmp_path, home)
    agent = turn.trace.with_suffix('.pi') / 'agent'
    agent.mkdir(parents=True)
    (agent / 'auth.json').symlink_to(home / '.pi/agent/auth.json')
    (agent / 'auth.json.lock').mkdir()
    before = (home / '.pi/agent/auth.json').read_bytes()
    turn.prepare_launch(None)
    assert not (agent / 'auth.json').is_symlink()
    assert json.loads((agent / 'auth.json').read_text(encoding='utf-8')) == {'p': LOGIN['p']}
    assert not (agent / 'auth.json.lock').exists()
    assert (home / '.pi/agent/auth.json').read_bytes() == before
    assert sorted(path.name for path in (home / '.pi/agent').iterdir()) == ['auth.json']


@pytest.mark.parametrize('stored', [None, {'other': LOGIN['other']}, ['p'], 'not json'])
def test_no_login_file_without_a_stored_entry_for_the_provider(tmp_path: Path, home: Path, stored: object) -> None:
    auth = home / '.pi/agent/auth.json'
    if stored is None:
        auth.unlink()
    else:
        auth.write_text(stored if isinstance(stored, str) else json.dumps(stored), encoding='utf-8')
    turn = execution(tmp_path, home)
    turn.prepare_launch(None)
    assert not os.path.lexists(private_login(turn))


def test_a_named_key_takes_precedence_over_stored_login_with_or_without_base_url(
    tmp_path: Path, home: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv('P_TEST_VARIABLE', 'value')
    keyed = execution(tmp_path / 'keyed', home, api_key_env='P_TEST_VARIABLE')
    keyed.prepare_launch(None)
    assert json.loads(private_login(keyed).read_text(encoding='utf-8')) == {
        'p': {'type': 'api_key', 'key': '$P_TEST_VARIABLE'}}
    routed = execution(tmp_path / 'routed', home, base_url='https://gateway.example/v1',
                       provider_api='openai-completions', api_key_env='P_TEST_VARIABLE')
    routed.prepare_launch(None)
    login = private_login(routed)
    mode = os.lstat(login).st_mode
    assert stat.S_ISREG(mode) and not login.is_symlink() and stat.S_IMODE(mode) == 0o600
    assert json.loads(login.read_text(encoding='utf-8')) == {
        'p': {'type': 'api_key', 'key': '$P_TEST_VARIABLE'}}
    assert custom_models(routed)['providers']['p']['apiKey'] == '$P_TEST_VARIABLE'


@pytest.mark.parametrize('entry', [
    {'type': 'api_key', 'key': 'stored-provider-key'},
    {'type': 'oauth', 'access': 'access-p', 'refresh': 'refresh-p'},
], ids=['api-key', 'oauth'])
def test_a_routed_launch_without_api_key_env_projects_stored_login_and_omits_local_key(
    tmp_path: Path, home: Path, entry: dict,
) -> None:
    (home / '.pi/agent/auth.json').write_text(json.dumps({'p': entry, 'other': LOGIN['other']}), encoding='utf-8')
    log = tmp_path / 'seen.json'
    fake_pi(tmp_path / 'fake-pi', log, 'stop')
    turn = execution(tmp_path, home, base_url='https://gateway.example/v1',
                     provider_api='openai-completions', sandbox_python=str(tmp_path / 'fake-pi'))
    turn.prepare_launch(None)
    login = private_login(turn)
    mode = os.lstat(login).st_mode
    assert stat.S_ISREG(mode) and not login.is_symlink() and stat.S_IMODE(mode) == 0o600
    assert json.loads(login.read_text(encoding='utf-8')) == {'p': entry}
    provider_config = custom_models(turn)['providers']['p']
    assert provider_config['baseUrl'] == 'https://gateway.example/v1'
    assert provider_config['api'] == 'openai-completions'
    assert 'apiKey' not in provider_config
    full_policy = policy_document(turn)
    filesystem = full_policy['filesystem']
    source = home / '.pi/agent'
    assert not covered(filesystem['allowRead'], source / 'auth.json')
    assert str(source) in filesystem['denyRead'] and str(source) in filesystem['denyWrite']
    assert full_policy['network']['allowedDomains'] == ['gateway.example']
    # Running the launch exposes the private 0600 login and removes it and its lock on exit.
    assert turn.run()['outcome'] == 'completed'
    assert json.loads(log.read_text()) == {'link': False, 'mode': 0o600, 'content': {'p': entry}}
    agent = login.parent
    assert not os.path.lexists(agent / 'auth.json') and not os.path.lexists(agent / 'auth.json.lock')
    assert json.loads((source / 'auth.json').read_text(encoding='utf-8')) == {'p': entry, 'other': LOGIN['other']}


@pytest.mark.parametrize('stored', [None, {'other': LOGIN['other']}, 'not json'],
                         ids=['missing', 'other-provider', 'invalid-json'])
def test_a_routed_launch_without_stored_login_keeps_local_placeholder_key(
    tmp_path: Path, home: Path, stored: object,
) -> None:
    auth = home / '.pi/agent/auth.json'
    if stored is None:
        auth.unlink()
    else:
        auth.write_text(stored if isinstance(stored, str) else json.dumps(stored), encoding='utf-8')
    turn = execution(tmp_path, home, base_url='http://127.0.0.1:9/v1', provider_api='openai-completions')
    turn.prepare_launch(None)
    assert not os.path.lexists(private_login(turn))
    assert custom_models(turn)['providers']['p']['apiKey'] == 'local'


def fake_pi(path: Path, log: Path, ending: str) -> None:
    """Write a Pi RPC stand-in that records the login it sees and locks it as Pi 1.9.0 does.

    ``ending`` is the assistant's stop reason: ``stop`` and ``error`` settle at
    once; ``aborted`` keeps the prompt running until Pi is told to abort.
    """
    require_posix(SHEBANG)
    path.write_text(f'''#!{sys.executable}
import json, os, stat, sys
auth = os.path.join(os.environ['PI_CODING_AGENT_DIR'], 'auth.json')
seen = None
if os.path.lexists(auth):
    mode = os.lstat(auth).st_mode
    seen = {{'link': stat.S_ISLNK(mode), 'mode': stat.S_IMODE(mode), 'content': json.load(open(auth))}}
    os.mkdir(auth + '.lock')
json.dump(seen, open({str(log)!r}, 'w'))
spec = json.load(open(sys.argv[2]))
session = spec['argv'][spec['argv'].index('--session') + 1]
for line in sys.stdin:
    request = json.loads(line)
    if request.get('type') == 'extension_ui_response':
        continue
    def reply(data):
        print(json.dumps({{'id': request['id'], 'type': 'response', 'success': True, 'data': data}}), flush=True)
    kind = request['type']
    if kind == 'get_state':
        reply({{'sessionId': 's1', 'sessionFile': session, 'model': {{'provider': 'p', 'id': 'm'}}}})
    elif kind == 'get_entries':
        reply({{'entries': [], 'leafId': None}})
    elif kind == 'prompt':
        reply({{'disposition': 'started'}})
    else:
        reply({{}})
    # The turn settles at once, or only when Pi is told to abort.
    if kind == {'abort' if ending == 'aborted' else 'prompt'!r}:
        message = {{'role': 'assistant', 'content': [{{'type': 'text', 'text': 'done'}}],
                   'stopReason': {ending!r}, 'errorMessage': 'provider refused'}}
        print(json.dumps({{'type': 'message_end', 'message': message}}), flush=True)
        print(json.dumps({{'type': 'agent_settled'}}), flush=True)
''', encoding='utf-8')
    path.chmod(0o755)


@pytest.mark.parametrize('ending', ['stop', 'error', 'aborted'], ids=['completed', 'provider-failed', 'interrupted'])
def test_each_run_removes_its_login_and_lock_when_it_ends(tmp_path: Path, home: Path, ending: str) -> None:
    log = tmp_path / 'seen.json'
    fake_pi(tmp_path / 'fake-pi', log, ending)
    turn = execution(tmp_path, home, sandbox_python=str(tmp_path / 'fake-pi'))
    if ending == 'error':
        with pytest.raises(RuntimeAdapterError) as failed:
            turn.run()
        assert failed.value.code == 'RUNTIME_PROVIDER_FAILED'
    elif ending == 'aborted':
        # The parent stops the run once Pi has accepted the prompt.
        threading.Thread(target=lambda: turn.accepted.wait(30) and turn.terminate(), daemon=True).start()
        assert turn.run()['outcome'] == 'interrupted'
    else:
        assert turn.run()['outcome'] == 'completed'
    # The running Pi read a private regular file of only its provider.
    assert json.loads(log.read_text()) == {'link': False, 'mode': 0o600, 'content': {'p': LOGIN['p']}}
    agent = private_login(turn).parent
    assert not os.path.lexists(agent / 'auth.json') and not os.path.lexists(agent / 'auth.json.lock')
    assert json.loads((home / '.pi/agent/auth.json').read_text()) == LOGIN
    # A later send or resume projects it again.
    again = execution(tmp_path, home)
    again.prepare_launch(None)
    assert json.loads(private_login(again).read_text(encoding='utf-8')) == {'p': LOGIN['p']}


def test_a_launch_that_fails_after_preparing_leaves_no_login(tmp_path: Path, home: Path) -> None:
    turn = execution(tmp_path, home, sandbox_python=str(tmp_path / 'missing-python'))
    with pytest.raises(OSError):
        turn.run()
    assert not os.path.lexists(private_login(turn))


# -- listings ---------------------------------------------------------------------

def fake_listing(directory: Path, log: Path, models: list[dict]) -> None:
    """A ``pi`` answering get_available_models; records the auth.json it was given."""
    require_posix(SHEBANG)
    directory.mkdir(parents=True, exist_ok=True)
    (directory / 'pi').write_text(f'''#!{sys.executable}
import json, os, stat, sys
sys.stdin.readline()
auth = os.path.join(os.environ['PI_CODING_AGENT_DIR'], 'auth.json')
seen = None
if os.path.lexists(auth):
    mode = os.lstat(auth).st_mode
    seen = {{'link': stat.S_ISLNK(mode), 'mode': stat.S_IMODE(mode), 'content': json.load(open(auth))}}
    os.mkdir(auth + '.lock')
with open({str(log)!r}, 'a') as stream:
    stream.write(json.dumps(seen) + '\\n')
print(json.dumps({{'id': 'models', 'type': 'response', 'success': True, 'data': {{'models': {models!r}}}}}))
''', encoding='utf-8')
    (directory / 'pi').chmod(0o755)


def test_listings_get_a_private_copy_of_the_login_beside_a_read_only_home(tmp_path: Path, home: Path,
                                                                          monkeypatch: pytest.MonkeyPatch) -> None:
    log = tmp_path / 'listings.jsonl'
    fake_listing(tmp_path / 'bin', log, [{'provider': 'p', 'id': 'm', 'baseUrl': 'https://api.p.example/v1'}])
    monkeypatch.setenv('PATH', f"{tmp_path / 'bin'}:/usr/bin:/bin")
    native = home / '.pi/agent'
    native.chmod(0o500)
    try:
        assert pi_destination(str(tmp_path / 'bin/pi'), str(native), 'p', 'm') == 'api.p.example'
        assert discover_models({'runtime': 'pi', 'home': str(native)})['status'] == 'available'
    finally:
        native.chmod(0o700)
    destination, catalog = (json.loads(line) for line in log.read_text().splitlines())
    assert destination == {'link': False, 'mode': 0o600, 'content': {'p': LOGIN['p']}}
    assert catalog == {'link': False, 'mode': 0o600, 'content': LOGIN}
    assert sorted(path.name for path in native.iterdir()) == ['auth.json']


MISSING_MESSAGE = (
    "Pi lists no available model '{provider}/{model}' in the host environment "
    '(check stored Pi login or the api_key_env environment variable; if a Pi extension '
    'provides this provider, it is not visible under --no-extensions, so declare base_url '
    'and api on the connection, using stored Pi login or api_key_env).'
)
UNSUPPORTED_MESSAGE = 'Pi did not expose a supported native destination for the selected provider/model.'


@pytest.mark.parametrize('models, message', [
    ([{'provider': 'other', 'id': 'm', 'baseUrl': 'https://api.other.example'}],
     MISSING_MESSAGE.format(provider='p', model='m')),
    ([{'provider': 'p', 'id': 'm', 'baseUrl': 'file:///etc/passwd'}], UNSUPPORTED_MESSAGE),
    ([{'provider': 'p', 'id': 'm', 'baseUrl': 'https://user:pw@api.p.example'}], UNSUPPORTED_MESSAGE),
    ([{'provider': 'p', 'id': 'm', 'baseUrl': 'https:///v1'}], UNSUPPORTED_MESSAGE),
], ids=['not-listed', 'not-http', 'userinfo', 'missing-host'])
def test_pi_destination_tells_an_unlisted_model_from_an_unsupported_destination(
    tmp_path: Path, home: Path, models: list[dict], message: str,
) -> None:
    fake_listing(tmp_path / 'bin', tmp_path / 'log.jsonl', models)
    with pytest.raises(RuntimeAdapterError) as refused:
        pi_destination(str(tmp_path / 'bin/pi'), str(home / '.pi/agent'), 'p', 'm')
    assert (refused.value.code, refused.value.message) == ('ROLE_CONFIG_UNSUPPORTED', message)
    assert 'access-p' not in refused.value.message and 'secret' not in refused.value.message


def test_pi_destination_diagnoses_extension_provider_rejected_under_no_extensions(
    tmp_path: Path, home: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    require_posix(SHEBANG)
    monkeypatch.setenv('EXT_API_KEY', 'ext-top-secret-value')
    binary = tmp_path / 'bin/pi'
    binary.parent.mkdir(parents=True)
    binary.write_text(f'''#!{sys.executable}
import json, sys
if '--provider' in sys.argv:
    sys.stderr.write('Unknown provider ext-provider secret=ext-top-secret-value access-p\\n')
    sys.exit(1)
sys.stdin.readline()
print(json.dumps({{'id': 'models', 'type': 'response', 'success': True,
                   'data': {{'models': [{{'provider': 'other', 'id': 'm', 'baseUrl': 'https://api.other.example'}}]}}}}))
''', encoding='utf-8')
    binary.chmod(0o755)
    with pytest.raises(RuntimeAdapterError) as refused:
        pi_destination(str(binary), str(home / '.pi/agent'), 'ext-provider', 'ext-model', 'EXT_API_KEY')
    assert refused.value.code == 'ROLE_CONFIG_UNSUPPORTED'
    assert refused.value.message == MISSING_MESSAGE.format(provider='ext-provider', model='ext-model')
    for secret in ('access-p', 'refresh-p', 'other-provider-secret', 'ext-top-secret-value'):
        assert secret not in refused.value.message


def test_a_failed_listing_keeps_the_unsupported_destination_message(tmp_path: Path, home: Path) -> None:
    require_posix(SHEBANG)
    with pytest.raises(RuntimeAdapterError) as missing:
        pi_destination(str(tmp_path / 'missing-pi'), str(home / '.pi/agent'), 'p', 'm')
    assert (missing.value.code, missing.value.message) == ('ROLE_CONFIG_UNSUPPORTED', UNSUPPORTED_MESSAGE)
    broken = tmp_path / 'broken-pi'
    broken.write_text(f'#!{sys.executable}\nimport sys\nsys.stderr.write("crash access-p\\n")\nsys.exit(2)\n',
                      encoding='utf-8')
    broken.chmod(0o755)
    with pytest.raises(RuntimeAdapterError) as crashed:
        pi_destination(str(broken), str(home / '.pi/agent'), 'p', 'm')
    assert (crashed.value.code, crashed.value.message) == ('ROLE_CONFIG_UNSUPPORTED', UNSUPPORTED_MESSAGE)
    assert 'access-p' not in crashed.value.message


# -- Pi and Node installed under the Home -------------------------------------------

def install_under_home(home: Path, prefix: Path) -> tuple[Path, Path]:
    """Lay out an nvm-like Node prefix with a scoped Pi package and its bin link."""
    (prefix / 'bin').mkdir(parents=True)
    (prefix / 'include/node').mkdir(parents=True)
    (prefix / 'share/man').mkdir(parents=True)
    package = prefix / 'lib/node_modules/@scope/pi-coding-agent'
    (package / 'dist').mkdir(parents=True)
    cli = package / 'dist/cli.js'
    cli.write_text('#!/usr/bin/env node\n', encoding='utf-8')
    (prefix / 'bin/node').write_text('', encoding='utf-8')
    (prefix / 'bin/node').chmod(0o755)
    entry = prefix / 'bin/pi'
    entry.symlink_to(Path('../lib/node_modules/@scope/pi-coding-agent/dist/cli.js'))
    return entry, package


def test_pi_and_node_under_the_home_are_readable_and_write_protected(tmp_path: Path, home: Path) -> None:
    prefix = home / '.nvm/versions/node/v22.1.0'
    entry, package = install_under_home(home, prefix)
    turn = execution(tmp_path, home, executable=str(entry), sandbox_path=f'{prefix / "bin"}:/usr/bin:/bin')
    turn.prepare_launch(None)
    filesystem = policy(turn)
    expected = [entry, package / 'dist/cli.js', package, prefix / 'bin/node',
                prefix / 'lib', prefix / 'share', prefix / 'include']
    for path in expected:
        assert str(path) in filesystem['allowRead'], path
        assert str(path) in filesystem['denyWrite'], path
    assert len(filesystem['allowRead']) == len(set(filesystem['allowRead']))
    # Nothing that holds the Home's other data is granted as a whole.
    for broad in (home, *home.parents, home / '.nvm', home / '.local', home / '.config'):
        assert str(broad) not in filesystem['allowRead']


def test_a_user_prefix_never_grants_the_general_user_data_directories(tmp_path: Path, home: Path) -> None:
    local = home / '.local'
    (local / 'share').mkdir(parents=True)
    (home / '.config').mkdir()
    entry, package = install_under_home(home, local)
    # An unscoped package and a node found through an absolute shebang.
    node = home / 'tools/node-v22/bin/node'
    node.parent.mkdir(parents=True)
    node.write_text('', encoding='utf-8')
    node.chmod(0o755)
    (node.parent.parent / 'lib').mkdir()
    flat = local / 'lib/node_modules/pi/cli.js'
    flat.parent.mkdir(parents=True)
    flat.write_text(f'#!{node}\n', encoding='utf-8')
    entry.unlink()
    entry.symlink_to(flat)
    turn = execution(tmp_path, home, executable=str(entry), sandbox_path='/usr/bin:/bin')
    turn.prepare_launch(None)
    filesystem = policy(turn)
    for path in (entry, flat, flat.parent, node, node.parent.parent / 'lib'):
        assert str(path) in filesystem['allowRead'] and str(path) in filesystem['denyWrite'], path
    for broad in (home, *home.parents, local, local / 'share', local / 'lib', local / 'bin', home / '.config'):
        assert str(broad) not in filesystem['allowRead'], broad


@pytest.mark.parametrize('prefix', ['', '.local'], ids=['home', 'local'])
def test_a_node_whose_prefix_is_the_home_or_user_data_grants_only_itself(tmp_path: Path, home: Path,
                                                                        prefix: str) -> None:
    root = home / prefix
    node = root / 'bin/node'
    node.parent.mkdir(parents=True)
    node.write_text('', encoding='utf-8')
    node.chmod(0o755)
    for name in ('lib', 'share', 'include'):
        (root / name).mkdir()
    turn = execution(tmp_path, home, sandbox_path=f'{node.parent}:/usr/bin:/bin')
    turn.prepare_launch(None)
    filesystem = policy(turn)
    assert str(node) in filesystem['allowRead'] and str(node) in filesystem['denyWrite']
    for name in ('lib', 'share', 'include'):
        assert str(root / name) not in filesystem['allowRead'], name
        assert str(root / name) not in filesystem['denyWrite'], name
