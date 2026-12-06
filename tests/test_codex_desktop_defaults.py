"""New-binding choices are current-user scoped, explicit and independently verifiable."""
import json
import os
from pathlib import Path
import stat
import subprocess
from types import SimpleNamespace

import pytest

from management import paper_codex_defaults as defaults
from paper_studio.security.policy import StudioError

pytestmark = pytest.mark.skipif(os.name != "posix", reason="current WSL user configuration")


@pytest.fixture
def preferences(tmp_path, monkeypatch):
    base = tmp_path / "current-user-config"
    monkeypatch.setenv("XDG_CONFIG_HOME", str(base))
    monkeypatch.setattr(defaults.subprocess, "run", lambda *args, **kwargs: pytest.fail("Preferences must not run external commands"))
    return base / "webPaperWriting/codex-desktop-defaults.json"


def test_unconfigured_install_stays_read_only_and_discovery_creates_nothing(preferences):
    result = defaults.set_defaults()
    assert result["status"] == "not_configured" and result["enabled"] is False
    assert defaults.enabled_for_new_bindings() is False
    assert not preferences.exists() and not preferences.parent.exists()


def test_explicit_enable_is_current_user_private_and_byte_idempotent(preferences):
    result = defaults.set_defaults(True)
    raw = preferences.read_bytes()
    assert result["status"] == "configured" and defaults.enabled_for_new_bindings()
    assert result["scope"] == "current_wsl_user" and result["desktop_queue"] == defaults.POLICY
    assert json.loads(raw) == {"schema": defaults.SCHEMA, "enabled": True, "desktop_queue": defaults.POLICY}
    assert stat.S_IMODE(preferences.stat().st_mode) == 0o600
    modified = preferences.stat().st_mtime_ns
    assert defaults.set_defaults(True) == result
    assert preferences.read_bytes() == raw and preferences.stat().st_mtime_ns == modified


def test_manual_disable_is_never_reenabled_by_discovery(preferences):
    defaults.set_defaults(True)
    result = defaults.set_defaults(False)
    raw = preferences.read_bytes()
    assert result["desktop_queue"] == "off" and not defaults.enabled_for_new_bindings()
    assert defaults.set_defaults()["enabled"] is False
    assert not defaults.enabled_for_new_bindings()
    assert preferences.read_bytes() == raw


@pytest.mark.parametrize("enabled", [1, "yes", [], {}])
def test_only_explicit_boolean_can_write_defaults(preferences, enabled):
    with pytest.raises(StudioError) as fault:
        defaults.set_defaults(enabled)
    assert fault.value.code == "INVALID_ARGUMENT" and not preferences.exists()


def test_other_user_config_root_cannot_inherit_or_modify_current_user_choice(preferences, monkeypatch, tmp_path):
    defaults.set_defaults(True)
    original = preferences.read_bytes()
    other = tmp_path / "another-user-config"
    monkeypatch.setenv("XDG_CONFIG_HOME", str(other))
    assert defaults.enabled_for_new_bindings() is False
    defaults.set_defaults(False)
    assert preferences.read_bytes() == original
    assert json.loads((other / "webPaperWriting/codex-desktop-defaults.json").read_bytes())["enabled"] is False


def test_missing_xdg_uses_current_home_only(tmp_path, monkeypatch):
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    monkeypatch.setattr(defaults.Path, "home", lambda: tmp_path / "current-home")
    result = defaults.set_defaults(True)
    assert Path(result["path"]) == tmp_path / "current-home/.config/webPaperWriting/codex-desktop-defaults.json"


def test_invalid_relative_xdg_never_uses_working_directory(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("XDG_CONFIG_HOME", "relative-config")
    assert defaults.enabled_for_new_bindings() is False
    with pytest.raises(StudioError):
        defaults.set_defaults(True)
    assert not (tmp_path / "relative-config").exists()


def test_corrupt_or_permissive_defaults_fail_closed_until_explicit_selection(preferences):
    defaults.set_defaults(True)
    preferences.write_text('{"enabled": true}')
    assert not defaults.enabled_for_new_bindings()
    with pytest.raises(StudioError):
        defaults.set_defaults()
    defaults.set_defaults(True)
    preferences.chmod(0o666)
    assert not defaults.enabled_for_new_bindings()
    defaults.set_defaults(True)
    assert defaults.enabled_for_new_bindings() and stat.S_IMODE(preferences.stat().st_mode) == 0o600


def test_symlink_default_cannot_redirect_writes_to_another_file(preferences, tmp_path):
    preferences.parent.mkdir(parents=True)
    external = tmp_path / "external"
    external.write_text("preserve")
    preferences.symlink_to(external)
    assert not defaults.enabled_for_new_bindings()
    with pytest.raises(StudioError):
        defaults.set_defaults(True)
    assert external.read_text() == "preserve"


@pytest.fixture
def registration(tmp_path, monkeypatch):
    config = tmp_path / "private project" / "connection.json"
    config.parent.mkdir()
    config.write_text(json.dumps({"project_id": "study", "codex_sessions": {
        "default_thread_id": "11111111-1111-4111-8111-111111111111"}}))
    script = tmp_path / "distributed scripts/install-codex-recovery.ps1"
    cli = tmp_path / "installed cli/paper-project"
    powershell = tmp_path / "trusted-windows/powershell.exe"
    monkeypatch.setenv("WSL_DISTRO_NAME", "Ubuntu-Study")
    monkeypatch.setattr(defaults, "_powershell", lambda: powershell)
    monkeypatch.setattr(defaults, "_recovery_script", lambda: script)
    monkeypatch.setattr(defaults, "_paper_project", lambda: cli)
    monkeypatch.setattr(defaults, "windows_path", lambda value: "verified-windows-installer.ps1")
    receipt = {"schema": defaults.TASK_SCHEMA, "action": "install", "status": "installed",
               "task_name": "webPaperWriting-CodexRecovery-" + "a" * 32,
               "binding": {"schema": defaults.TASK_SCHEMA, "distribution": "Ubuntu-Study",
                           "connection_config": str(config), "project_id": "study", "paper_project": str(cli)},
               "schedule": {"at_current_user_logon": True, "run_level": "Limited",
                            "logon_type": "Interactive", "multiple_instances": "IgnoreNew"}}
    calls = []
    def run(command, **kwargs):
        calls.append((command, kwargs))
        return SimpleNamespace(returncode=0, stdout=json.dumps(receipt), stderr="")
    monkeypatch.setattr(defaults.subprocess, "run", run)
    return config, powershell, script, cli, receipt, calls


@pytest.mark.parametrize("status", ["installed", "already_installed", "updated"])
def test_task_registration_requires_completed_verified_installer_receipt(registration, status):
    config, powershell, script, cli, receipt, calls = registration
    receipt["status"] = status
    result = defaults.register_recovery_task(config, "study")
    assert result["status"] == status and result["registered"] is True
    assert result["verification"] == "installer_readback" and not result["retryable"]
    command, options = calls[0]
    assert command == [str(powershell), "-NoProfile", "-NonInteractive", "-File", "verified-windows-installer.ps1",
                       "-Action", "Install", "-Distribution", "Ubuntu-Study", "-ConnectionConfig", str(config),
                       "-ProjectId", "study", "-PaperProjectPath", str(cli)]
    assert options["timeout"] == 45 and options["check"] is False
    assert not options.get("shell") and "-Command" not in command and "-Verb" not in command


@pytest.mark.parametrize("part", ["status", "project", "source", "cli", "admin"])
def test_receipt_mismatch_never_claims_task_installed(registration, part):
    config, powershell, script, cli, receipt, calls = registration
    if part == "status":
        receipt["status"] = "planned"
    elif part == "project":
        receipt["binding"]["project_id"] = "another"
    elif part == "source":
        receipt["binding"]["connection_config"] = "/another/connection.json"
    elif part == "cli":
        receipt["binding"]["paper_project"] = "/another/paper-project"
    else:
        receipt["schedule"]["run_level"] = "Highest"
    result = defaults.register_recovery_task(config, "study")
    assert result["status"] == "pending" and not result["registered"] and result["retryable"]


@pytest.mark.parametrize("component,reason", [
    ("_powershell", "trusted_windows_powershell_unavailable"),
    ("_recovery_script", "distributed_recovery_installer_unavailable"),
    ("_paper_project", "installed_paper_project_unavailable"),
])
def test_missing_prerequisite_is_honest_retryable_pending(registration, monkeypatch, component, reason):
    config, powershell, script, cli, receipt, calls = registration
    monkeypatch.setattr(defaults, component, lambda: None)
    result = defaults.register_recovery_task(config, "study")
    assert result["status"] == "pending" and result["reason"] == reason and not calls


def test_registration_timeout_is_pending_and_keeps_bound_materials(registration, monkeypatch):
    config, powershell, script, cli, receipt, calls = registration
    original = config.read_bytes()
    def timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired(args[0], 45)
    monkeypatch.setattr(defaults.subprocess, "run", timeout)
    result = defaults.register_recovery_task(config, "study")
    assert result["status"] == "pending" and result["reason"] == "task_registration_unavailable"
    assert config.read_bytes() == original


def test_registration_rejects_another_project_before_any_windows_action(registration):
    config, powershell, script, cli, receipt, calls = registration
    result = defaults.register_recovery_task(config, "another")
    assert result["status"] == "pending" and result["reason"] == "project_codex_binding_unavailable" and not calls


def test_distribution_and_control_characters_cannot_form_an_install_command(registration, monkeypatch):
    config, powershell, script, cli, receipt, calls = registration
    monkeypatch.setenv("WSL_DISTRO_NAME", "Ubuntu\nmalformed")
    assert defaults.register_recovery_task(config, "study")["status"] == "pending"
    assert not calls
    with pytest.raises(StudioError):
        defaults.register_recovery_task(str(config) + "\n", "study")
    with pytest.raises(StudioError):
        defaults.register_recovery_task(config, "-Unexpected")
    assert not calls


def test_installed_recovery_asset_has_priority_over_checkout(tmp_path, monkeypatch):
    data = tmp_path / "installed"
    script = data / "share/webPaperWriting/scripts/install-codex-recovery.ps1"
    script.parent.mkdir(parents=True)
    script.write_text("installer")
    monkeypatch.setattr(defaults.sysconfig, "get_path", lambda name: str(data))
    assert defaults._recovery_script() == script


def test_current_absolute_cli_is_used_before_path_guesses(tmp_path, monkeypatch):
    cli = tmp_path / "verified-cli/paper-project"
    cli.parent.mkdir()
    cli.write_text("#!/bin/sh\n")
    cli.chmod(0o700)
    monkeypatch.setattr(defaults.sys, "argv", [str(cli)])
    monkeypatch.setattr(defaults.sysconfig, "get_path", lambda name: str(tmp_path / "missing"))
    monkeypatch.setattr(defaults.shutil, "which", lambda name: None)
    assert defaults._paper_project() == cli


def test_powershell_prefers_fixed_official_install_without_path_lookup(monkeypatch):
    standard = Path('/mnt/c/Program Files/PowerShell/7/pwsh.exe')
    monkeypatch.setattr(Path, 'is_file', lambda path: path == standard)
    monkeypatch.setattr(defaults.shutil, 'which', lambda *args: pytest.fail('PATH is not a trust source'))
    monkeypatch.setattr(defaults.subprocess, 'run', lambda *args, **kwargs: pytest.fail('No discovery probe needed'))
    assert defaults._powershell() == standard


def test_powershell_absent_windows_host_is_honest_none(monkeypatch):
    monkeypatch.setattr(Path, 'is_file', lambda path: False)
    monkeypatch.setattr(defaults.subprocess, 'run', lambda *args, **kwargs: pytest.fail('Missing system host'))
    assert defaults._powershell() is None


@pytest.fixture
def managed_powershell(tmp_path, monkeypatch):
    standard = Path('/mnt/c/Program Files/PowerShell/7/pwsh.exe')
    system = Path('/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe')
    managed = tmp_path / 'signed-runtime/pwsh.exe'
    managed.parent.mkdir()
    managed.write_bytes(b'synthetic signed executable bytes')
    original_is_file = Path.is_file
    monkeypatch.setattr(Path, 'is_file', lambda path: path == system or (
        path != standard and original_is_file(path)))
    monkeypatch.setattr(defaults.shutil, 'which', lambda *args: pytest.fail('PATH is not a trust source'))
    value = {
        'profile': r'C:\Users\user',
        'path': r'C:\Users\user\.cache\codex-runtimes\codex-primary-runtime\dependencies\native\powershell\pwsh.exe',
        'present': True, 'signature': 'Valid', 'signer': 'Microsoft Corporation',
        'sha256': defaults.hashlib.sha256(managed.read_bytes()).hexdigest(),
    }
    calls = []
    def probe(command, **options):
        calls.append((command, options))
        return SimpleNamespace(returncode=0, stdout=json.dumps(value))
    monkeypatch.setattr(defaults.subprocess, 'run', probe)
    def windows_path(value_path):
        assert value_path == value['path']
        return str(managed)
    monkeypatch.setattr(defaults, 'windows_executable', windows_path)
    return system, managed, value, calls


def test_fixed_codex_runtime_requires_valid_publisher_and_same_bytes(managed_powershell):
    system, managed, value, calls = managed_powershell
    assert defaults._powershell() == managed
    command, options = calls[0]
    assert command[:4] == [str(system), '-NoProfile', '-NonInteractive', '-Command']
    assert "GetFolderPath('UserProfile')" in command[4]
    assert 'Get-AuthenticodeSignature' in command[4]
    assert 'Get-FileHash' in command[4]
    assert "$PSHOME 'Modules\\Microsoft.PowerShell.Security\\Microsoft.PowerShell.Security.psd1'" in command[4]
    assert '$userProfilePath' in command[4] and '$profile =' not in command[4]
    assert '-ExecutionPolicy' not in command and '-Verb' not in command
    assert not options.get('shell')


@pytest.mark.parametrize('field,value', [
    ('signature', 'NotSigned'), ('signer', 'Another Publisher'),
    ('path', r'C:\Users\user\Downloads\pwsh.exe'),
    ('profile', r'\\another-host\profile'), ('sha256', '0' * 64),
])
def test_unverified_managed_runtime_uses_system_host_without_weakening_policy(
        managed_powershell, field, value):
    system, managed, probe_value, calls = managed_powershell
    probe_value[field] = value
    assert defaults._powershell() == system


def test_powershell_probe_failure_falls_back_to_system_host(managed_powershell, monkeypatch):
    system, managed, value, calls = managed_powershell
    monkeypatch.setattr(defaults.subprocess, 'run', lambda *args, **kwargs:
                        SimpleNamespace(returncode=1, stdout=''))
    assert defaults._powershell() == system
