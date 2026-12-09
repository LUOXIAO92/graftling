"""A Claude child's sandbox reads every prefix of the host interpreter, once each.

A venv or ``uv tool`` interpreter keeps its standard library under ``sys.base_prefix``,
outside ``sys.prefix``; a Python started in the child's sandbox needs both.
"""
from __future__ import annotations

from pathlib import Path
import sys

import pytest

from graftling.claude.execution import ClaudeExecution


def _filesystem(tmp_path: Path) -> dict:
    directory = tmp_path / 'state' / 'agent' / 'one'
    directory.mkdir(parents=True, exist_ok=True)
    execution = ClaudeExecution({'worktree_path': str(tmp_path / 'work'), 'runtime_home': str(tmp_path / 'home'),
                                 'worktree_access': 'write'},
                                'prompt', directory, lambda *_: None, lambda *_: None, directory / 't.jsonl', None)
    settings, _ = execution.native_settings('/control/address')
    return settings['sandbox']['filesystem']


def _prefixes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *names: str) -> list[Path]:
    paths = []
    for name in names:
        path = tmp_path / name
        path.mkdir(exist_ok=True)
        paths.append(path)
    monkeypatch.delattr(sys, 'real_prefix', raising=False)
    return paths


def test_separate_base_prefix_is_readable_after_prefix(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    prefix, base = _prefixes(tmp_path, monkeypatch, 'venv', 'python')
    monkeypatch.setattr(sys, 'prefix', str(prefix))
    monkeypatch.setattr(sys, 'base_prefix', str(base))
    filesystem = _filesystem(tmp_path)
    read = filesystem['allowRead']
    assert read == ['/control/address', str(prefix.resolve()), str(base.resolve())]
    assert filesystem['denyRead'] == [str((tmp_path / 'home').resolve()), str(tmp_path / 'state')]


def test_same_prefix_is_listed_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (prefix,) = _prefixes(tmp_path, monkeypatch, 'python')
    monkeypatch.setattr(sys, 'prefix', str(prefix))
    # The same directory spelled differently still resolves to one entry.
    monkeypatch.setattr(sys, 'base_prefix', str(prefix / '.'))
    assert _filesystem(tmp_path)['allowRead'] == ['/control/address', str(prefix.resolve())]


def test_real_prefix_is_listed_once_when_set(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    prefix, base, real = _prefixes(tmp_path, monkeypatch, 'venv', 'python', 'legacy')
    monkeypatch.setattr(sys, 'prefix', str(prefix))
    monkeypatch.setattr(sys, 'base_prefix', str(base))
    monkeypatch.setattr(sys, 'real_prefix', str(real), raising=False)
    assert _filesystem(tmp_path)['allowRead'] == [
        '/control/address', str(prefix.resolve()), str(base.resolve()), str(real.resolve())]
    monkeypatch.setattr(sys, 'real_prefix', str(base), raising=False)
    assert _filesystem(tmp_path)['allowRead'] == ['/control/address', str(prefix.resolve()), str(base.resolve())]
