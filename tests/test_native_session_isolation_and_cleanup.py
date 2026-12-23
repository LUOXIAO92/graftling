"""Cross-runtime child session isolation, ephemeral probe cleanup and native retirement cleanup (0.14.5)."""
from __future__ import annotations

from contextlib import contextmanager
import json
import os
from pathlib import Path
import shutil
import sqlite3
import sys
from typing import Any, Iterator
import urllib.request

import pytest

import graftling
from graftling import AgentControl, Caller, bind, cleanup_native_session, discover_models
from graftling.antigravity.acp import (
    CHILD_APP_DATA_DIR, DEFAULT_APP_DATA_DIR, _launch_app_data, list_models,
)
from graftling.antigravity.driver import AntigravityDriver
from graftling.antigravity.push import AgentapiEnvironment
from graftling.codex.driver import CodexDriver
from graftling.codex.host import CodexHost
from graftling.runtime import RuntimeAdapterError
from graftling.sessions.archive import JsonlSessionStore, archive_path
from test_antigravity_acp_678 import Main as AntigravityMain, install_agy, requests_of


CONTRACT = Path(graftling.__file__).with_name('PUBLIC_API.md').read_text(encoding='utf-8')


def _v5_archive_header(runtime: str, session_id: str, cwd: Path) -> dict[str, Any]:
    return {
        'version': 5,
        'id': f'archive-{session_id}',
        'createdAt': 1000,
        'isSeeded': False,
        'cwd': str(cwd),
        'origin': 'subagent',
        'native': {'runtime': runtime, 'sessionId': session_id, 'locator': 'header'},
    }


def _write_v5_archive(root: Path, runtime: str, session_id: str, cwd: Path, text: str = 'archived reply') -> Path:
    path = archive_path(root, f'archive-{session_id}')
    store = JsonlSessionStore.create(path, _v5_archive_header(runtime, session_id, cwd))
    store.publish([
        {
            'seq': 0,
            'type': 'user/message',
            'time': 1001,
            'surfaceOp': 'append',
            'data': {'id': 'u-0', 'role': 'user', 'source': {'kind': 'user'},
                     'content': [{'type': 'text', 'text': 'hello'}]},
            'native': {'runtime': runtime, 'sessionId': session_id, 'locator': 'u-0'},
        },
        {
            'seq': 1,
            'type': 'assistant/message',
            'time': 1002,
            'surfaceOp': 'append',
            'data': {'turn': 1, 'step': 1, 'stream': [], 'message': {'id': 'm-1', 'role': 'assistant',
                     'source': {'kind': 'model', 'provider': runtime, 'model': 'test-model'},
                     'content': [{'type': 'text', 'text': text}]}},
            'native': {'runtime': runtime, 'sessionId': session_id, 'locator': 'a-1'},
        },
    ], source='test', position=1)
    return path


class _FakeHttpResponse:
    """Minimal context-manager HTTP response for local ConversationService request verification."""

    def __init__(self, status: int = 200) -> None:
        self.status = status

    def __enter__(self) -> '_FakeHttpResponse':
        return self

    def __exit__(self, *_: object) -> None:
        return None


@contextmanager
def _capture_conversation_service(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[dict[str, Any]]]:
    """Capture real urllib requests to local ConversationService without needing sandbox sockets."""
    calls: list[dict[str, Any]] = []

    def fake_open(self: object, request: urllib.request.Request, timeout: float | None = None) -> _FakeHttpResponse:
        headers = {key.lower(): value for key, value in request.header_items()}
        body = json.loads(request.data.decode('utf-8')) if request.data else {}
        calls.append({
            'url': request.full_url,
            'method': request.get_method(),
            'token': headers.get('x-antigravity-csrf-token'),
            'protocol': headers.get('connect-protocol-version'),
            'content_type': headers.get('content-type'),
            'body': body,
        })
        return _FakeHttpResponse(200)

    monkeypatch.setattr(urllib.request.OpenerDirector, 'open', fake_open)
    yield calls


def test_public_api_exports_cleanup_and_version_0_14_6() -> None:
    """cleanup_native_session is exported, listed in PUBLIC_API.md 1.3, and manifests match 0.14.6."""
    assert graftling.__version__ == '0.14.6'
    assert 'cleanup_native_session' in graftling.__all__
    assert callable(graftling.cleanup_native_session)
    assert '`cleanup_native_session(' in CONTRACT

    root = Path(graftling.__file__).parent
    for manifest in (
        root / 'dsh' / 'package.json',
        root / 'pi' / 'package.json',
        root / 'claude-plugin' / '.claude-plugin' / 'plugin.json',
    ):
        assert json.loads(manifest.read_text(encoding='utf-8'))['version'] == graftling.__version__


@pytest.mark.parametrize('runtime, session_id', [
    ('unknown', 'abc'),
    ('claude', ''),
    ('claude', '..'),
    ('codex', '../escape'),
    ('antigravity', 'a/b'),
    ('dsh', 'a\\b'),
    ('pi', 'bad\x00id'),
])
def test_cleanup_native_session_rejects_invalid_inputs(runtime: str, session_id: str) -> None:
    with pytest.raises(ValueError):
        cleanup_native_session(runtime, session_id)


def test_cleanup_never_deletes_session_v5_archive(tmp_path: Path) -> None:
    archive = _write_v5_archive(tmp_path / 'agents', 'pi', 'sess-v5', tmp_path)
    result = cleanup_native_session('pi', 'sess-v5', runtime_home=tmp_path / 'pi-home', session_file=archive)
    assert result['status'] == 'already_absent'
    assert archive.is_file()


def test_antigravity_list_models_uses_isolated_temp_dir_and_cleans_in_finally(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_home = tmp_path / 'home'
    fake_home.mkdir()
    monkeypatch.setenv('HOME', str(fake_home))
    monkeypatch.setenv('AGY_STANDIN_MIRROR_HOME', '1')
    state = tmp_path / 'agy-state'
    launcher = install_agy(tmp_path / 'bin', state)

    found = list_models(str(launcher))
    assert found['models']
    [created] = requests_of(state, 'session/new')
    assert created is not None
    calls = [json.loads(line)['argv'] for line in (state / 'calls.jsonl').read_text(encoding='utf-8').splitlines()]
    assert calls[0][:3] == ['acp', '--stdio', '--app-data-dir']
    assert calls[0][3].startswith('graftling-models-')
    # Temp app-data directory under ~/.gemini was deleted in finally:, and antigravity-cli was never touched.
    gemini = fake_home / '.gemini'
    assert not list(gemini.glob('graftling-models-*'))
    assert not (gemini / DEFAULT_APP_DATA_DIR).exists()

    # Even when session/new fails before returning sessionId, finally: still deletes the temp dir.
    monkeypatch.setenv('AGY_STANDIN_LOGGED_OUT', '1')
    with pytest.raises(RuntimeAdapterError):
        list_models(str(launcher))
    assert not list(gemini.glob('graftling-models-*'))
    monkeypatch.delenv('AGY_STANDIN_LOGGED_OUT')

    # Respects explicit --gemini-dir and cleans up under it.
    custom_gemini = tmp_path / 'custom-gemini'
    found_custom = list_models(str(launcher), arguments=('--gemini-dir', str(custom_gemini)))
    assert found_custom['models']
    assert not list(custom_gemini.glob('graftling-models-*'))

    # Respects explicit --app-data-dir override and cleans that session via cleanup_native_session.
    found_override = list_models(str(launcher), arguments=('--app-data-dir', 'custom-probe-dir'))
    assert found_override['models']
    custom_brain = gemini / 'custom-probe-dir' / 'brain'
    assert not custom_brain.exists() or list(custom_brain.iterdir()) == []


def test_antigravity_child_uses_isolated_app_data_dir_resumes_and_cleans_on_retire(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_home = tmp_path / 'home'
    fake_home.mkdir()
    monkeypatch.setenv('HOME', str(fake_home))
    monkeypatch.setenv('AGY_STANDIN_MIRROR_HOME', '1')
    state = tmp_path / 'agy-state'
    launcher = install_agy(tmp_path / 'bin', state)
    monkeypatch.setenv('PATH', str(launcher.parent) + os.pathsep + os.environ.get('PATH', ''))

    with _capture_conversation_service(monkeypatch) as http_calls:
        monkeypatch.setenv('ANTIGRAVITY_LS_ADDRESS', '127.0.0.1:43210')
        monkeypatch.setenv('ANTIGRAVITY_CSRF_TOKEN', 'csrf-secret-token')
        made = AntigravityMain(tmp_path, config='save_normalized_sessions: true\n')
        try:
            created = made('create', runtime='antigravity', instruction='first turn')
            agent = created['agent']
            assert made.ended(agent)['last_message'] == 'standin: first turn'
            session_id = made('status', agent=agent)['result']['session']

            # Default child launches with --app-data-dir graftling-children and skips unnecessary HTTP archive.
            calls = [json.loads(line) for line in (state / 'calls.jsonl').read_text(encoding='utf-8').splitlines()]
            assert calls[0]['argv'] == ['acp', '--stdio', '--app-data-dir', CHILD_APP_DATA_DIR]
            for entry in calls:
                assert not [name for name in entry['env_names'] if name.upper().startswith('ANTIGRAVITY_')]
            assert http_calls == []
            assert (fake_home / '.gemini' / CHILD_APP_DATA_DIR / 'brain' / session_id).is_dir()
            assert not (fake_home / '.gemini' / DEFAULT_APP_DATA_DIR).exists()

            # Multi-turn resume via session/load works inside graftling-children.
            made('resume', agent=agent, message='second turn')
            assert made.ended(agent)['last_message'] == 'standin: second turn'

            # Retire cleans ~/.gemini/graftling-children without calling default-store DeleteConversation.
            retired = made('retire', agent=agent)
            assert retired['result']['retired'] is True
            assert not (fake_home / '.gemini' / CHILD_APP_DATA_DIR / 'brain' / session_id).exists()
            assert not (fake_home / '.gemini' / CHILD_APP_DATA_DIR / 'conversations' / f'{session_id}.pb').exists()
            assert http_calls == []

            # Session v5 archive remains completely readable after retirement.
            read = made('session_read', agent=agent, content='text', start=0)['result']
            assert any('second turn' in item.get('text', '') for item in read['events'])
        finally:
            made.stop()


def test_antigravity_explicit_default_app_data_override_archives_and_cleans(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """When a caller explicitly overrides --app-data-dir antigravity-cli, archive & DeleteConversation run."""
    fake_home = tmp_path / 'home'
    fake_home.mkdir()
    monkeypatch.setenv('HOME', str(fake_home))
    monkeypatch.setenv('AGY_STANDIN_MIRROR_HOME', '1')
    state = tmp_path / 'agy-state'
    launcher = install_agy(tmp_path / 'bin', state)
    root = tmp_path / 'agents'
    root.mkdir()
    (root / 'config.yml').write_text('save_normalized_sessions: true\n', encoding='utf-8')
    cwd = tmp_path / 'project'
    cwd.mkdir()

    with _capture_conversation_service(monkeypatch) as http_calls:
        monkeypatch.setenv('ANTIGRAVITY_LS_ADDRESS', '127.0.0.1:43210')
        monkeypatch.setenv('ANTIGRAVITY_CSRF_TOKEN', 'csrf-secret-token')
        driver = AntigravityDriver({
            'executable': str(launcher),
            'worktree_path': str(cwd),
            'arguments': ['--app-data-dir', DEFAULT_APP_DATA_DIR],
        })
        control = AgentControl(root, {'antigravity': driver})
        call = bind(control, Caller('host', None, 'main-session', 'antigravity'))

        created = call({'action': 'create', 'runtime': 'antigravity', 'instruction': 'default store turn'}).document
        agent = created['agent']
        done = call({'action': 'wait', 'agent': agent, 'timeout_seconds': 15}).document
        assert done['result']['last_result']['last_message'] == 'standin: default store turn'
        session_id = done['result']['session']

        # Explicitly overridden default store archives via UpdateConversation on creation.
        updates = [c for c in http_calls if c['url'].endswith('/UpdateConversation')]
        assert len(updates) == 1
        assert updates[0]['body'] == {'conversationId': session_id, 'annotations': {'archived': True}}
        assert updates[0]['token'] == 'csrf-secret-token'

        # Retire calls DeleteConversation + agy conversations clean --yes + removes residual brain/<id>.
        default_brain = fake_home / '.gemini' / DEFAULT_APP_DATA_DIR / 'brain' / session_id
        assert default_brain.is_dir()
        retired = call({'action': 'retire', 'agent': agent}).document
        assert retired['result']['retired'] is True
        assert not default_brain.exists()
        assert not (fake_home / '.gemini' / DEFAULT_APP_DATA_DIR / 'conversations' / f'{session_id}.pb').exists()
        deletes = [c for c in http_calls if c['url'].endswith('/DeleteConversation')]
        assert [c['body'] for c in deletes] == [{'conversationId': session_id}]


def test_antigravity_launch_app_data_selection_rules(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """_launch_app_data keeps graftling-children except for legacy default-only standby resumes."""
    fake_home = tmp_path / 'home'
    monkeypatch.setenv('HOME', str(fake_home))
    child_store = fake_home / '.gemini' / CHILD_APP_DATA_DIR
    default_store = fake_home / '.gemini' / DEFAULT_APP_DATA_DIR

    # New child sessions always inject graftling-children.
    assert _launch_app_data(['--sandbox'], None) == (
        ['--app-data-dir', CHILD_APP_DATA_DIR, '--sandbox'], CHILD_APP_DATA_DIR,
    )

    # Absent in both stores -> stays in graftling-children.
    assert _launch_app_data([], 'missing-session') == (
        ['--app-data-dir', CHILD_APP_DATA_DIR], CHILD_APP_DATA_DIR,
    )

    # Present in default store only (conversations/<id>.pb) -> falls back to default without injecting flag.
    (default_store / 'conversations').mkdir(parents=True)
    (default_store / 'conversations' / 'legacy-pb.pb').write_bytes(b'pb')
    assert _launch_app_data(['--sandbox'], 'legacy-pb') == (['--sandbox'], DEFAULT_APP_DATA_DIR)

    # Present in default store only (brain/<id>) -> falls back to default without injecting flag.
    (default_store / 'brain' / 'legacy-brain').mkdir(parents=True)
    assert _launch_app_data([], 'legacy-brain') == ([], DEFAULT_APP_DATA_DIR)

    # Present in both stores -> prefers graftling-children.
    (child_store / 'conversations').mkdir(parents=True)
    (child_store / 'conversations' / 'legacy-pb.pb').write_bytes(b'pb')
    assert _launch_app_data([], 'legacy-pb') == (
        ['--app-data-dir', CHILD_APP_DATA_DIR], CHILD_APP_DATA_DIR,
    )

    # Explicit --app-data-dir / --app_data_dir always wins unchanged.
    assert _launch_app_data(['--app-data-dir', 'custom-store'], 'legacy-brain') == (
        ['--app-data-dir', 'custom-store'], 'custom-store',
    )
    assert _launch_app_data(['--app_data_dir=graftling-children'], 'legacy-brain') == (
        ['--app_data_dir=graftling-children'], CHILD_APP_DATA_DIR,
    )

    # Respects explicit --gemini-dir / --gemini_dir when inspecting legacy default storage.
    custom_gemini = tmp_path / 'custom-gemini'
    (custom_gemini / DEFAULT_APP_DATA_DIR / 'conversations').mkdir(parents=True)
    (custom_gemini / DEFAULT_APP_DATA_DIR / 'conversations' / 'custom-legacy.pb').write_bytes(b'pb')
    assert _launch_app_data(['--gemini-dir', str(custom_gemini)], 'custom-legacy') == (
        ['--gemini-dir', str(custom_gemini)], DEFAULT_APP_DATA_DIR,
    )
    assert _launch_app_data([f'--gemini_dir={custom_gemini}'], 'custom-legacy') == (
        [f'--gemini_dir={custom_gemini}'], DEFAULT_APP_DATA_DIR,
    )
    assert _launch_app_data([], 'custom-legacy') == (
        ['--app-data-dir', CHILD_APP_DATA_DIR], CHILD_APP_DATA_DIR,
    )

    # Unsafe session IDs never traverse paths or trigger default-store fallback.
    for unsafe_id in ('', '.', '..', '../escape', 'a/b', 'a\\b', 'bad\x00id'):
        assert _launch_app_data([], unsafe_id) == (
            ['--app-data-dir', CHILD_APP_DATA_DIR], CHILD_APP_DATA_DIR,
        )


def test_antigravity_legacy_standby_session_resumes_in_default_store_and_cleans_on_retire(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A pre-0.14.5 standby session stored only in antigravity-cli resumes, archives, and cleans on retire."""
    fake_home = tmp_path / 'home'
    fake_home.mkdir()
    monkeypatch.setenv('HOME', str(fake_home))
    monkeypatch.setenv('AGY_STANDIN_MIRROR_HOME', '1')
    state = tmp_path / 'agy-state'
    launcher = install_agy(tmp_path / 'bin', state)
    monkeypatch.setenv('PATH', str(launcher.parent) + os.pathsep + os.environ.get('PATH', ''))

    with _capture_conversation_service(monkeypatch) as http_calls:
        monkeypatch.setenv('ANTIGRAVITY_LS_ADDRESS', '127.0.0.1:43210')
        monkeypatch.setenv('ANTIGRAVITY_CSRF_TOKEN', 'csrf-legacy-token')
        made = AntigravityMain(tmp_path, config='save_normalized_sessions: true\n')
        try:
            created = made('create', runtime='antigravity', instruction='pre-upgrade turn')
            agent = created['agent']
            assert made.ended(agent)['last_message'] == 'standin: pre-upgrade turn'
            session_id = made('status', agent=agent)['result']['session']

            # Relocate the session exclusively to the pre-0.14.5 default store (antigravity-cli).
            child_store = fake_home / '.gemini' / CHILD_APP_DATA_DIR
            default_store = fake_home / '.gemini' / DEFAULT_APP_DATA_DIR
            (state / 'brain').mkdir(parents=True, exist_ok=True)
            shutil.move(str(state / CHILD_APP_DATA_DIR / 'brain' / session_id), str(state / 'brain' / session_id))
            (default_store / 'brain').mkdir(parents=True, exist_ok=True)
            (default_store / 'conversations').mkdir(parents=True, exist_ok=True)
            shutil.move(str(child_store / 'brain' / session_id), str(default_store / 'brain' / session_id))
            shutil.move(
                str(child_store / 'conversations' / f'{session_id}.pb'),
                str(default_store / 'conversations' / f'{session_id}.pb'),
            )
            shutil.rmtree(child_store)
            assert http_calls == []

            # Resume detects conversations/<id>.pb + brain/<id> in antigravity-cli and omits --app-data-dir.
            made('resume', agent=agent, message='resumed after upgrade')
            assert made.ended(agent)['last_message'] == 'standin: resumed after upgrade'

            # Resume also falls back when only conversations/<id>.pb is present in antigravity-cli.
            shutil.rmtree(default_store / 'brain' / session_id)
            assert (default_store / 'conversations' / f'{session_id}.pb').is_file()
            made('resume', agent=agent, message='resumed from pb only')
            assert made.ended(agent)['last_message'] == 'standin: resumed from pb only'

            # Resume also falls back when only brain/<id> is present in antigravity-cli.
            (default_store / 'conversations' / f'{session_id}.pb').unlink()
            assert (default_store / 'brain' / session_id).is_dir()
            made('resume', agent=agent, message='resumed from brain only')
            assert made.ended(agent)['last_message'] == 'standin: resumed from brain only'

            calls = [json.loads(line) for line in (state / 'calls.jsonl').read_text(encoding='utf-8').splitlines()]
            assert calls[0]['argv'] == ['acp', '--stdio', '--app-data-dir', CHILD_APP_DATA_DIR]
            assert [entry['argv'] for entry in calls[1:]] == [['acp', '--stdio']] * 3
            for entry in calls:
                assert not [name for name in entry['env_names'] if name.upper().startswith('ANTIGRAVITY_')]

            # Each fallback session/load archived best-effort via local ConversationService.
            updates = [c for c in http_calls if c['url'].endswith('/UpdateConversation')]
            assert len(updates) == 3
            assert all(c['body'] == {'conversationId': session_id, 'annotations': {'archived': True}} for c in updates)
            assert all(c['token'] == 'csrf-legacy-token' for c in updates)

            # Retire cleans antigravity-cli completely while preserving the Session v5 archive.
            retired = made('retire', agent=agent)
            assert retired['result']['retired'] is True
            assert not (default_store / 'brain' / session_id).exists()
            assert not (default_store / 'conversations' / f'{session_id}.pb').exists()
            assert not child_store.exists()
            deletes = [c for c in http_calls if c['url'].endswith('/DeleteConversation')]
            assert [c['body'] for c in deletes] == [{'conversationId': session_id}]

            read = made('session_read', agent=agent, content='text', start=0)['result']
            texts = [item.get('text', '') for item in read['events']]
            assert any('resumed after upgrade' in text for text in texts)
            assert any('resumed from pb only' in text for text in texts)
            assert any('resumed from brain only' in text for text in texts)
        finally:
            made.stop()


def test_antigravity_cleanup_dual_store_and_default_delete_conversation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """cleanup_native_session('antigravity', ...) cleans graftling-children and legacy antigravity-cli."""
    fake_home = tmp_path / 'home'
    monkeypatch.setenv('HOME', str(fake_home))
    monkeypatch.setenv('AGY_STANDIN_MIRROR_HOME', '1')
    state = tmp_path / 'agy-state'
    launcher = install_agy(tmp_path / 'bin', state)

    child_brain = fake_home / '.gemini' / CHILD_APP_DATA_DIR / 'brain' / 'child-iso'
    child_brain.mkdir(parents=True)
    (child_brain / 'session.json').write_text('{}', encoding='utf-8')
    default_brain = fake_home / '.gemini' / DEFAULT_APP_DATA_DIR / 'brain' / 'legacy-1'
    default_brain.mkdir(parents=True)
    (default_brain / 'session.json').write_text('{}', encoding='utf-8')
    default_conv = fake_home / '.gemini' / DEFAULT_APP_DATA_DIR / 'conversations'
    default_conv.mkdir(parents=True)
    (default_conv / 'legacy-1.pb').write_bytes(b'pb')

    with _capture_conversation_service(monkeypatch) as http_calls:
        monkeypatch.setenv('ANTIGRAVITY_LS_ADDRESS', '127.0.0.1:43210')
        monkeypatch.setenv('ANTIGRAVITY_CSRF_TOKEN', 'csrf-tok')
        # Managed child in graftling-children cleans directly via filesystem without touching default LS.
        res_child = cleanup_native_session('antigravity', 'child-iso', executable=str(launcher))
        assert res_child['status'] == 'cleaned'
        assert not child_brain.exists()
        assert http_calls == []

        # Legacy session in antigravity-cli runs DeleteConversation + agy conversations clean + residual brain removal.
        res_legacy = cleanup_native_session('antigravity', 'legacy-1', executable=str(launcher))
        assert res_legacy['status'] == 'cleaned'
        assert not default_brain.exists()
        assert not (default_conv / 'legacy-1.pb').exists()
        assert [c['body'] for c in http_calls if c['url'].endswith('/DeleteConversation')] == [
            {'conversationId': 'legacy-1'}
        ]
        # Second call is idempotent (already_absent when LS is unreachable).
        monkeypatch.delenv('ANTIGRAVITY_LS_ADDRESS')
        monkeypatch.delenv('ANTIGRAVITY_CSRF_TOKEN')
        assert cleanup_native_session('antigravity', 'legacy-1', executable=str(launcher))['status'] == 'already_absent'


def test_antigravity_cleanup_filesystem_isolated_and_idempotent(tmp_path: Path) -> None:
    app_data = tmp_path / 'antigravity-cli'
    for folder in ('brain/child-1', 'brain/user-keep', 'conversations', 'annotations'):
        (app_data / folder).mkdir(parents=True, exist_ok=True)
    (app_data / 'brain/child-1/session.json').write_text('{}', encoding='utf-8')
    (app_data / 'brain/user-keep/session.json').write_text('{}', encoding='utf-8')
    (app_data / 'conversations/child-1.pb').write_bytes(b'x')
    (app_data / 'conversations/user-keep.pb').write_bytes(b'y')
    (app_data / 'annotations/child-1.pbtxt').write_text('archived: true', encoding='utf-8')

    first = cleanup_native_session('antigravity', 'child-1', runtime_home=app_data)
    assert first['status'] == 'cleaned'
    assert not (app_data / 'brain/child-1').exists()
    assert not (app_data / 'conversations/child-1.pb').exists()
    assert not (app_data / 'annotations/child-1.pbtxt').exists()
    # Unrelated user conversation stays untouched.
    assert (app_data / 'brain/user-keep/session.json').is_file()
    assert (app_data / 'conversations/user-keep.pb').is_file()

    second = cleanup_native_session('antigravity', 'child-1', runtime_home=app_data)
    assert second['status'] == 'already_absent'


def test_agentapi_environment_exposes_conversation_service_in_memory() -> None:
    env = AgentapiEnvironment({'ANTIGRAVITY_LS_ADDRESS': '127.0.0.1:9999', 'ANTIGRAVITY_CSRF_TOKEN': 'tok'})
    assert env.conversation_service() == ('127.0.0.1:9999', 'tok')
    assert 'tok' not in repr(env)
    assert AgentapiEnvironment({'ANTIGRAVITY_LS_ADDRESS': '127.0.0.1:9999'}).conversation_service() is None


def _make_codex_peer(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, dict]:
    source = Path(__file__).with_name('codex_stdio_peer.py').read_text(encoding='utf-8')
    if sys.platform == 'win32':
        (tmp_path / 'codex_peer.py').write_text(source, encoding='utf-8')
        peer = tmp_path / 'codex.cmd'
        peer.write_text('@"%PEER_PYTHON%" "%~dp0codex_peer.py" %*\r\n', encoding='ascii')
        monkeypatch.setenv('PEER_PYTHON', sys.executable)
    else:
        peer = tmp_path / 'codex'
        peer.write_text('#!' + sys.executable + '\n' + source, encoding='utf-8')
        peer.chmod(0o755)
    monkeypatch.setenv('PYTHONPATH', str(Path(__file__).resolve().parents[1] / 'src'))
    return peer, {'adapter_request': {
        'arguments': [str(peer)], 'worktree_path': str(tmp_path),
        'session_parameters': {
            'cwd': str(tmp_path), 'model': 'chosen-model',
            'developerInstructions': 'Retain native settings.',
            'config': {'default_permissions': 'chosen', 'permissions': {
                'chosen': {'extends': ':workspace', 'filesystem': {str(tmp_path): 'write'}},
            }},
        },
    }}


def test_codex_child_thread_source_resume_unarchive_and_retire_cleanup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    peer, settings = _make_codex_peer(tmp_path, monkeypatch)
    codex_home = tmp_path / 'codex-home'
    (codex_home / 'sessions' / '2026' / '12' / '23').mkdir(parents=True)
    monkeypatch.setenv('CODEX_HOME', str(codex_home))
    monkeypatch.setenv('PEER_NATIVE_ROLLOUT', str(codex_home / 'sessions' / '2026' / '12' / '23'))
    unrelated = codex_home / 'sessions' / '2026' / '12' / '23' / 'rollout-user-main.jsonl'
    unrelated.write_text('{"keep": true}\n', encoding='utf-8')
    auth = codex_home / 'auth.json'
    auth.write_text('{"token": "keep"}', encoding='utf-8')

    root = tmp_path / 'agents'
    root.mkdir()
    (root / 'config.yml').write_text('save_normalized_sessions: true\n', encoding='utf-8')
    control = AgentControl(root, {'codex': CodexDriver(settings)})
    call = bind(control, Caller('controlled-host', None, 'parent-session', 'codex'))

    created = call({'action': 'create', 'runtime': 'codex', 'instruction': 'configuration'}).document
    agent, session_id = created['agent'], created['session']
    done = call({'action': 'wait', 'agent': agent, 'timeout_seconds': 10}).document
    started_params = json.loads(done['result']['last_result']['last_message'])
    # Managed Codex child passes threadSource=subAgent on thread/start.
    assert started_params.get('threadSource') == 'subAgent'

    # Simulate the thread being archived while in standby; resume unarchives and succeeds.
    monkeypatch.setenv('PEER_ARCHIVED_THREAD', session_id)
    call({'action': 'resume', 'agent': agent, 'message': 'resumed body'})
    resumed = call({'action': 'wait', 'agent': agent, 'timeout_seconds': 10}).document
    assert resumed['result']['last_result']['last_message'] == 'resumed body'
    rollout = codex_home / 'sessions' / '2026' / '12' / '23' / f'rollout-{session_id}.jsonl'
    assert rollout.is_file()

    # Retire cleans the native rollout via thread/delete while keeping the real Codex v5 archive and user files intact.
    retired = call({'action': 'retire', 'agent': agent}).document
    assert retired['result']['retired'] is True
    assert not rollout.exists()
    assert unrelated.is_file()
    assert auth.is_file()
    read = call({'action': 'session_read', 'agent': agent, 'content': 'all', 'start': 0}).document
    assert 'result' in read and read['result']['total'] > 0, read

    # Top-level CodexHost does NOT set threadSource=subAgent.
    host_log = tmp_path / 'host-protocol.jsonl'
    monkeypatch.setenv('PEER_PROTOCOL_LOG', str(host_log))
    CodexHost(settings, tmp_path / 'host-state', 'hello host').run()
    starts = [json.loads(line)['params'] for line in host_log.read_text(encoding='utf-8').splitlines()
              if json.loads(line).get('method') == 'thread/start']
    assert starts and 'threadSource' not in starts[0]


def test_codex_cleanup_fallback_archive_and_idempotency(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    peer, _ = _make_codex_peer(tmp_path, monkeypatch)
    codex_home = tmp_path / 'codex-home'
    sessions = codex_home / 'sessions' / '2026' / '12' / '23'
    sessions.mkdir(parents=True)
    rollout = sessions / 'rollout-2026-12-23-thread-99.jsonl'
    rollout.write_text('{"type":"session_meta"}\n', encoding='utf-8')
    monkeypatch.setenv('PEER_REJECT_DELETE', '1')

    # When thread/delete is unsupported, falls back to thread/archive and removes the rollout file.
    first = cleanup_native_session('codex', 'thread-99', executable=str(peer), runtime_home=codex_home, cwd=tmp_path)
    assert first['status'] == 'cleaned'
    assert first['method'] == 'codex-thread-archive'
    assert not rollout.exists()

    # Second call sees nothing on disk or sqlite and returns already_absent without spawning codex.
    second = cleanup_native_session('codex', 'thread-99', executable=str(peer), runtime_home=codex_home, cwd=tmp_path)
    assert second['status'] == 'already_absent'
    assert second['method'] == 'none'


def test_codex_cleanup_with_sqlite_row_only_and_archive_idempotency(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    peer, _ = _make_codex_peer(tmp_path, monkeypatch)
    codex_home = tmp_path / 'codex-home'
    codex_home.mkdir()
    db = sqlite3.connect(codex_home / 'state_5.sqlite')
    db.execute('CREATE TABLE threads (id TEXT PRIMARY KEY, archived INTEGER)')
    db.execute('INSERT INTO threads (id, archived) VALUES (?, 0)', ('thread-db-only',))
    db.execute('INSERT INTO threads (id, archived) VALUES (?, 1)', ('thread-already-archived',))
    db.commit()
    db.close()

    # Missing executable with non-archived SQLite row returns status='error' (never already_absent).
    monkeypatch.setenv('PATH', '/nonexistent-bin')
    err = cleanup_native_session('codex', 'thread-db-only', runtime_home=codex_home, cwd=tmp_path)
    assert err['status'] == 'error'
    assert err['error'] and 'codex executable not found' in err['error']

    # Already-archived SQLite row with no rollout file returns already_absent without spawning codex.
    archived = cleanup_native_session('codex', 'thread-already-archived', runtime_home=codex_home, cwd=tmp_path)
    assert archived['status'] == 'already_absent'
    assert archived['method'] == 'none'

    # With executable present, thread/delete cleans SQLite-only row and scrubs ambient credentials.
    monkeypatch.setenv('OPENAI_API_KEY', 'sk-ambient-must-not-reach-cleanup')
    monkeypatch.setenv('ANTHROPIC_API_KEY', 'sk-ant-must-not-reach-cleanup')
    from graftling.native_cleanup import _codex_cleanup_environment

    scrubbed = _codex_cleanup_environment(codex_home)
    assert scrubbed['OPENAI_API_KEY'] is None
    assert scrubbed['ANTHROPIC_API_KEY'] is None
    assert scrubbed['CODEX_HOME'] == str(codex_home)

    res = cleanup_native_session('codex', 'thread-db-only', executable=str(peer), runtime_home=codex_home, cwd=tmp_path)
    assert res['status'] == 'cleaned'
    assert res['method'] == 'codex-thread-delete'


def test_claude_probe_uses_no_session_persistence_and_cleanup_is_exact(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    argv_log = tmp_path / 'claude-argv.json'
    fake_bin = tmp_path / 'bin'
    fake_bin.mkdir()
    reply = {'type': 'control_response', 'response': {
        'request_id': 'catalog', 'subtype': 'success',
        'response': {'models': [{'value': 'claude-sonnet-test'}]},
    }}
    script = (
        f'#!{sys.executable}\n'
        'import json, sys\n'
        'sys.stdin.readline()\n'
        f'open({str(argv_log)!r}, "w").write(json.dumps(sys.argv[1:]))\n'
        f'print(json.dumps({reply!r}))\n'
    )
    exe = fake_bin / 'claude'
    exe.write_text(script, encoding='utf-8')
    exe.chmod(0o755)
    monkeypatch.setenv('PATH', str(fake_bin) + os.pathsep + '/usr/bin:/bin')

    found = discover_models({'runtime': 'claude'})
    assert found['status'] == 'available'
    assert '--no-session-persistence' in json.loads(argv_log.read_text(encoding='utf-8'))

    claude_home = tmp_path / 'claude-home'
    project_dir = claude_home / 'projects' / '-tmp-work'
    project_dir.mkdir(parents=True)
    child_file = project_dir / 'child-uuid.jsonl'
    child_sub = project_dir / 'child-uuid' / 'subagents'
    child_sub.mkdir(parents=True)
    (child_sub / 'helper.jsonl').write_text('{}\n', encoding='utf-8')
    child_file.write_text('{}\n', encoding='utf-8')
    main_file = project_dir / 'main-uuid.jsonl'
    main_file.write_text('{"main": true}\n', encoding='utf-8')
    creds = claude_home / '.credentials.json'
    creds.write_text('{"keep": true}', encoding='utf-8')

    first = cleanup_native_session('claude', 'child-uuid', runtime_home=claude_home)
    assert first['status'] == 'cleaned'
    assert not child_file.exists()
    assert not (project_dir / 'child-uuid').exists()
    assert main_file.is_file()
    assert creds.is_file()

    second = cleanup_native_session('claude', 'child-uuid', runtime_home=claude_home)
    assert second['status'] == 'already_absent'


def test_dsh_and_pi_cleanup_isolated_and_preserve_user_state(tmp_path: Path) -> None:
    # DSH cleanup removes only matching session folder/files under DSH_HOME and dsh-native.
    dsh_home = tmp_path / 'dsh-home'
    (dsh_home / 'sessions' / 'dsh-child-1').mkdir(parents=True)
    (dsh_home / 'sessions' / 'dsh-child-1' / 'events.jsonl').write_text('{}\n', encoding='utf-8')
    (dsh_home / 'sessions' / 'dsh-user-keep').mkdir(parents=True)
    (dsh_home / 'sessions' / 'dsh-user-keep' / 'events.jsonl').write_text('{}\n', encoding='utf-8')
    (dsh_home / 'config.yml').write_text('keep: true\n', encoding='utf-8')
    dsh_native = tmp_path / 'native-agent' / 'dsh-native'
    (dsh_native / '2026' / 'dsh-child-1').mkdir(parents=True)
    (dsh_native / '2026' / 'dsh-child-1' / 'log.jsonl').write_text('{}\n', encoding='utf-8')

    dsh_res = cleanup_native_session('dsh', 'dsh-child-1', runtime_home=dsh_home, session_file=dsh_native)
    assert dsh_res['status'] == 'cleaned'
    assert not (dsh_home / 'sessions' / 'dsh-child-1').exists()
    assert not (dsh_native / '2026' / 'dsh-child-1').exists()
    assert (dsh_home / 'sessions' / 'dsh-user-keep' / 'events.jsonl').is_file()
    assert (dsh_home / 'config.yml').is_file()
    assert cleanup_native_session('dsh', 'dsh-child-1', runtime_home=dsh_home, session_file=dsh_native)['status'] == 'already_absent'

    # Pi cleanup removes external PI_CODING_AGENT_DIR/sessions/*_<id>.jsonl and matching isolated session.jsonl.
    pi_home = tmp_path / 'pi-home'
    ext_dir = pi_home / 'sessions' / '--tmp-work--'
    ext_dir.mkdir(parents=True)
    ext_child = ext_dir / '2026-12-23T00-00-00_pi-child-1.jsonl'
    ext_child.write_text('{"type":"session","id":"pi-child-1"}\n', encoding='utf-8')
    ext_user = ext_dir / '2026-12-23T00-00-00_pi-user-keep.jsonl'
    ext_user.write_text('{"type":"session","id":"pi-user-keep"}\n', encoding='utf-8')
    (pi_home / 'auth.json').write_text('{"keep": true}', encoding='utf-8')

    isolated = tmp_path / 'trace.pi' / 'session.jsonl'
    isolated.parent.mkdir(parents=True)
    isolated.write_text('{"type":"session","id":"pi-child-1"}\n', encoding='utf-8')
    wrong_isolated = tmp_path / 'other.pi' / 'session.jsonl'
    wrong_isolated.parent.mkdir(parents=True)
    wrong_isolated.write_text('{"type":"session","id":"different-id"}\n', encoding='utf-8')

    pi_res = cleanup_native_session('pi', 'pi-child-1', runtime_home=pi_home, session_file=isolated)
    assert pi_res['status'] == 'cleaned'
    assert not ext_child.exists()
    assert not isolated.exists()
    assert ext_user.is_file()
    assert (pi_home / 'auth.json').is_file()
    # A session.jsonl whose JSON header ID does not match is never deleted.
    assert cleanup_native_session('pi', 'pi-child-1', runtime_home=pi_home, session_file=wrong_isolated)['status'] == 'already_absent'
    assert wrong_isolated.is_file()


@pytest.mark.parametrize('runtime', ['claude', 'dsh', 'pi'])
def test_agent_control_retire_cleans_native_and_keeps_session_read(tmp_path: Path, runtime: str) -> None:
    """AgentControl.retire cleans native child storage for claude/dsh/pi while session_read stays intact."""
    root = tmp_path / 'agents'
    root.mkdir()
    (root / 'config.yml').write_text('save_normalized_sessions: true\n', encoding='utf-8')
    runtime_home = tmp_path / f'{runtime}-home'
    session_id = f'{runtime}-session-1'

    if runtime == 'claude':
        native_file = runtime_home / 'projects' / '-work' / f'{session_id}.jsonl'
        native_file.parent.mkdir(parents=True)
        native_file.write_text('{"type":"user"}\n', encoding='utf-8')
        driver_settings = {'runtime_home': str(runtime_home), 'worktree_path': str(tmp_path)}
    elif runtime == 'dsh':
        native_file = runtime_home / 'sessions' / session_id / 'events.jsonl'
        native_file.parent.mkdir(parents=True)
        native_file.write_text('{}\n', encoding='utf-8')
        driver_settings = {'runtime_home': str(runtime_home)}
    else:
        native_file = runtime_home / 'sessions' / '--work--' / f'2026-12-23_{session_id}.jsonl'
        native_file.parent.mkdir(parents=True)
        native_file.write_text(json.dumps({'type': 'session', 'id': session_id}) + '\n', encoding='utf-8')
        driver_settings = {'adapter_request': {'agent_dir': str(runtime_home)}}

    class StubDriver:
        def prepare(self, rt: str, caller: Caller, **kwargs: object) -> dict:
            return dict(driver_settings)

        def start(self, run: Any) -> None:
            run.events.session(session_id)
            _write_v5_archive(root, runtime, session_id, tmp_path, text=f'{runtime} archived body')
            run.events.finished('completed', last_message='done')

    control = AgentControl(root, {runtime: StubDriver()})
    call = bind(control, Caller('host', None, 'main-session', runtime))
    created = call({'action': 'create', 'runtime': runtime, 'instruction': 'work'}).document
    agent = created['agent']
    assert native_file.is_file()

    retired = call({'action': 'retire', 'agent': agent}).document
    assert retired['result']['retired'] is True
    assert not native_file.exists()

    # Calling retire a second time is idempotent.
    repeat = call({'action': 'retire', 'agent': agent}).document
    assert repeat['result']['duplicate'] is True

    # Normalized Session v5 archive remains readable via session_read after retirement.
    read = call({'action': 'session_read', 'agent': agent, 'content': 'text', 'start': 0}).document
    assert any(f'{runtime} archived body' in item.get('text', '') for item in read['result']['events'])
