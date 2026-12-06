"""Public catalog availability and fail-closed platform boundaries."""
import builtins
import subprocess
import sys
from pathlib import Path

import pytest

from paper_studio.security import policy, sandbox


def test_catalog_imports_when_posix_lock_module_is_unavailable():
    source = '''
import builtins
original = builtins.__import__
def guarded_import(name, *args, **kwargs):
    if name == 'fcntl':
        raise ImportError('synthetic non-POSIX import environment')
    return original(name, *args, **kwargs)
builtins.__import__ = guarded_import
from paper_studio.gateway.main import Gateway
from paper_studio.security.policy import StudioError, require_posix_filesystem
gateway = Gateway('unused')
gateway.cfg = lambda: {'project_id': 'synthetic-paper'}
reply = gateway.handle({'jsonrpc': '2.0', 'id': 1, 'method': 'tools/list', 'params': {}})
assert reply['tools']
try:
    require_posix_filesystem()
except StudioError as error:
    assert error.code == 'PLATFORM_UNSUPPORTED'
else:
    raise AssertionError('protected filesystem unexpectedly enabled')
'''
    result = subprocess.run([sys.executable, '-B', '-c', source], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_missing_posix_primitives_refuses_operations_before_creating_state(tmp_path, monkeypatch):
    monkeypatch.setattr(policy, 'fcntl', None)
    with pytest.raises(policy.StudioError) as error:
        with policy.locked({'state_root': str(tmp_path / 'new-state')}):
            pytest.fail('Unsupported lock entered')
    assert error.value.code == 'PLATFORM_UNSUPPORTED'
    assert not (tmp_path / 'new-state').exists()
    with pytest.raises(policy.StudioError, match='POSIX'):
        policy.safe_write_new(tmp_path, 'new.txt', b'synthetic')
    assert not (tmp_path / 'new.txt').exists()


def test_builds_reject_unsupported_platform_before_touching_output(tmp_path, monkeypatch):
    monkeypatch.setattr(sandbox.sys, 'platform', 'darwin')
    with pytest.raises(RuntimeError, match='Linux or WSL 2'):
        sandbox.run_sandbox(tmp_path / 'input', tmp_path / 'output', 'latex', {}, {})
    assert not (tmp_path / 'output').exists()


def test_rebind_and_review_cli_help_load_without_posix_locking():
    source = '''
import builtins
import sys
original = builtins.__import__
def guarded_import(name, *args, **kwargs):
    if name == 'fcntl':
        raise ImportError('synthetic non-POSIX import environment')
    return original(name, *args, **kwargs)
builtins.__import__ = guarded_import
from management import paper_rebind, paper_review_display
from paper_studio.binding import transaction
from paper_studio.drive import target_display
from paper_studio.security.policy import StudioError
for command in (paper_rebind, paper_review_display):
    sys.argv = ['fixture', '--help']
    try:
        command.main()
    except SystemExit as error:
        assert error.code == 0
    else:
        raise AssertionError('help did not exit')
for operation in (
    lambda: transaction.read('/synthetic/missing.json'),
    lambda: transaction.state_locks(['/synthetic/new-state']).__enter__(),
    lambda: target_display._locked_journal('/synthetic/new-journal.json').__enter__(),
):
    try:
        operation()
    except StudioError as error:
        assert error.code == 'PLATFORM_UNSUPPORTED'
    else:
        raise AssertionError('protected operation unexpectedly available')
'''
    result = subprocess.run([sys.executable, '-B', '-c', source], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_rebind_and_delivery_refuse_missing_backend_before_creating_files(tmp_path, monkeypatch):
    from paper_studio.binding import transaction
    from paper_studio.drive import target_display
    monkeypatch.setattr(policy, 'fcntl', None)
    with pytest.raises(policy.StudioError) as caught:
        with transaction.state_locks([str(tmp_path / 'rebind-state')]):
            pytest.fail('lock unexpectedly acquired')
    assert caught.value.code == 'PLATFORM_UNSUPPORTED'
    with pytest.raises(policy.StudioError) as caught:
        with target_display._locked_journal(tmp_path / 'display-state' / 'delivery.json'):
            pytest.fail('journal unexpectedly acquired')
    assert caught.value.code == 'PLATFORM_UNSUPPORTED'
    assert list(tmp_path.iterdir()) == []


def test_runtime_release_writes_require_lock_backend_before_output(tmp_path, monkeypatch):
    from management import paper_release
    monkeypatch.setattr(paper_release, 'fcntl', None)
    output = tmp_path / 'runtime-release'
    with pytest.raises(RuntimeError, match='PLATFORM_UNSUPPORTED'):
        paper_release.build_release(tmp_path / 'source', output)
    assert not output.exists()
