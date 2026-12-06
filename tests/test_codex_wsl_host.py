"""Synthetic native WSL host checks; never contacts or writes a real App thread."""
import hashlib
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from paper_studio.codex_sessions import client, desktop_grant, service, wsl_host
from paper_studio.codex_sessions.client import SessionError


@pytest.fixture
def binding():
    return {"schema": service.SCHEMA, "project_id": "study", "host": "wsl-app",
            "distribution": "Ubuntu", "app_project_id": "33333333-3333-4333-8333-333333333333",
            "cwd": "/srv/research/code/Study", "codex_home": "/srv/research/.codex",
            "executable": "/srv/research/releases/174/bin/codex", "executable_sha256": "a" * 64,
            "host_python": "/opt/env/bin/python3.12", "state_root": "/srv/research/private/study",
            "default_thread_id": "11111111-1111-4111-8111-111111111111", "sandbox": "read-only"}


def test_explicit_native_config_and_case_sensitive_scope(binding):
    assert service.validate_config({"project_id": "study", "codex_sessions": binding}) == binding
    thread = {"id": binding["default_thread_id"], "cwd": binding["cwd"], "projectId": None}
    assert service._matches_thread(binding, thread)
    assert not service._matches_thread(binding, dict(thread, cwd=binding["cwd"].lower()))
    assert not service._matches_thread(binding, dict(thread, projectId="other-project"))
    assert not service._same_host_path(binding, "/Study", "/study")
    assert service._same_host_path({"host": "windows-app"}, r"C:\Study", r"c:\study")
    assert not desktop_grant._same_source("/Study/config.json", "/study/config.json")


@pytest.mark.parametrize("key,value", [
    ("distribution", "Ubuntu;other"), ("distribution", ""), ("executable_sha256", None),
    ("cwd", "/srv/research/../research/Study"), ("cwd", "//srv/research/Study"),
    ("cwd", r"C:\Study"), ("codex_home", "/srv/research/.codex/"),
    ("state_root", "/srv/research/code/Study/private"), ("state_root", "/srv/research"),
    ("host_python", "/opt/env/bin/sh"), ("executable", "/opt/codex.exe"),
])
def test_registration_rejects_ambiguous_host_or_private_scope(binding, key, value):
    binding[key] = value
    with pytest.raises(SessionError):
        service.validate_config({"project_id": "study", "codex_sessions": binding})


def native_environment(monkeypatch, binding, tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    binding["codex_home"] = str(home)
    monkeypatch.setattr(wsl_host.platform, "system", lambda: "Linux")
    monkeypatch.setattr(wsl_host.platform, "release", lambda: "6.6.87.2-microsoft-standard-WSL2")
    monkeypatch.setenv("WSL_DISTRO_NAME", "Ubuntu")
    monkeypatch.delenv("CODEX_SQLITE_HOME", raising=False)


@pytest.mark.skipif(os.name != "posix", reason="Native WSL user/file checks run on the POSIX host")
def test_only_same_wsl_distribution_and_user_home(binding, tmp_path, monkeypatch):
    native_environment(monkeypatch, binding, tmp_path)
    wsl_host.require_local(binding)
    assert service._uses_local_host(binding)
    monkeypatch.setenv("WSL_DISTRO_NAME", "Ubuntu-Other")
    with pytest.raises(SessionError, match="distribution"):
        wsl_host.require_local(binding)
    monkeypatch.setenv("WSL_DISTRO_NAME", "Ubuntu")
    monkeypatch.setenv("CODEX_SQLITE_HOME", "/srv/other/.codex")
    with pytest.raises(SessionError, match="SQLite"):
        wsl_host.require_local(binding)
    monkeypatch.delenv("CODEX_SQLITE_HOME")
    monkeypatch.setattr(wsl_host.os, "geteuid", lambda: Path(binding["codex_home"]).stat().st_uid + 1)
    with pytest.raises(SessionError, match="user"):
        wsl_host.require_local(binding)


@pytest.mark.parametrize("system,release", [("Linux", "generic"), ("Darwin", "microsoft")])
def test_linux_paths_do_not_imply_wsl(binding, monkeypatch, system, release):
    monkeypatch.setattr(wsl_host.platform, "system", lambda: system)
    monkeypatch.setattr(wsl_host.platform, "release", lambda: release)
    with pytest.raises(SessionError) as fault:
        wsl_host.require_local(binding)
    assert fault.value.code == "WSL_HOST_REQUIRED"


def test_systemd_distribution_fallback_uses_official_translator(binding, monkeypatch):
    monkeypatch.delenv("WSL_DISTRO_NAME", raising=False)
    calls = []
    def run(args, **kwargs):
        calls.append((args, kwargs))
        return SimpleNamespace(stdout="\\\\wsl.localhost\\Ubuntu\\srv\\research\\.codex\n")
    monkeypatch.setattr(wsl_host.subprocess, "run", run)
    assert wsl_host._distribution(binding) == "Ubuntu"
    assert calls[0][0] == ["/usr/bin/wslpath", "-w", binding["codex_home"]]
    monkeypatch.setattr(wsl_host.subprocess, "run", lambda *a, **k: SimpleNamespace(stdout="C:\\srv\\research"))
    with pytest.raises(SessionError):
        wsl_host._distribution(binding)


@pytest.mark.skipif(os.name != "posix", reason="Native executable permissions require the POSIX host")
def test_exact_native_program_hash_and_no_symlinks(binding, tmp_path, monkeypatch):
    native_environment(monkeypatch, binding, tmp_path)
    executable, python = tmp_path / "codex", tmp_path / "python3"
    executable.write_bytes(b"synthetic codex binary")
    python.write_bytes(b"synthetic python binary")
    executable.chmod(0o700)
    python.chmod(0o700)
    binding.update(executable=str(executable), host_python=str(python),
                   executable_sha256=hashlib.sha256(executable.read_bytes()).hexdigest())
    wsl_host.check_program(binding)
    binding["executable_sha256"] = "f" * 64
    with pytest.raises(SessionError) as fault:
        wsl_host.check_program(binding)
    assert fault.value.code == "APP_BINARY_CHANGED"
    link = tmp_path / "link"
    link.symlink_to(executable)
    binding["executable"] = str(link)
    with pytest.raises(SessionError, match="symbolic"):
        wsl_host.check_program(binding)


@pytest.mark.parametrize("response", [
    {"platformFamily": "windows", "codexHome": "/srv/research/.codex"},
    {"platformFamily": "unix", "platformOs": "macos", "codexHome": "/srv/research/.codex"},
    {"platformFamily": "unix", "codexHome": "/srv/Research/.codex"},
])
def test_initialize_requires_same_linux_home(binding, response):
    with pytest.raises(SessionError):
        wsl_host.verify_initialized(binding, response)


@pytest.mark.skipif(os.name != "posix", reason="Native WSL RPC process launch runs on the POSIX host")
def test_rpc_uses_native_executable_and_never_windows_bridge(binding, monkeypatch):
    guarded, spawned, calls = [], [], []
    monkeypatch.setattr(wsl_host, "require_local", lambda b: guarded.append(b))
    monkeypatch.setattr(client.threading, "Thread", lambda **k: SimpleNamespace(start=lambda: None))
    monkeypatch.setattr(client.subprocess, "Popen", lambda args, **kw: spawned.append((args, kw)) or object())
    def rpc(self, method, params, **kwargs):
        calls.append(method)
        return {"platformFamily": "unix", "codexHome": binding["codex_home"]}
    monkeypatch.setattr(client.RpcClient, "call", rpc)
    monkeypatch.setattr(client.RpcClient, "notify", lambda *a: None)
    obj = client.RpcClient(binding)
    assert obj.binding == binding and guarded == [binding]
    assert spawned[0][0] == [binding["executable"], "app-server", "--stdio"]
    assert spawned[0][1]["env"]["CODEX_HOME"] == binding["codex_home"]
    assert calls == ["initialize"] and "creationflags" not in spawned[0][1]


@pytest.mark.skipif(os.name != "posix", reason="Native WSL worker options run on the POSIX host")
def test_native_worker_runs_only_fixed_python_and_script(binding, tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(service, "_read", lambda p: {})
    monkeypatch.setattr(service, "_verify_envelope", lambda *a: {"binding": binding})
    monkeypatch.setattr(service.subprocess, "Popen", lambda args, **kw: calls.append((args, kw)))
    path = tmp_path / "request.json"
    service._launch(path)
    args, options = calls[0]
    assert args[0] == binding["host_python"] and args[1] == "-B"
    assert Path(args[2]).name == "service.py" and args[3:] == ["--worker", str(path)]
    assert options["start_new_session"] is True and "creationflags" not in options


def test_native_readonly_delivery_uses_original_exact_turn_algorithm(binding, tmp_path, monkeypatch):
    from test_codex_session_service import FakeClient
    cfg = {"project_id": "study", "codex_sessions": binding}
    fake, launched = FakeClient(binding), []
    monkeypatch.setattr(wsl_host, "require_local", lambda b: None)
    monkeypatch.setattr(service, "_check_program", lambda b: None)
    monkeypatch.setattr(service, "_state_root", lambda b: tmp_path)
    monkeypatch.setattr(service, "_client", lambda b: fake)
    monkeypatch.setattr(service, "_launch", lambda p: launched.append(p))
    assert service.list_threads(cfg)["host"] == "wsl-app"
    service.send_message(cfg, message="hi", request_id="native-r1")
    service._worker(launched[0])
    result = service.read_reply(cfg, request_id="native-r1")
    assert result["state"] == "completed" and result["assistant_text"] == "hello"
    turn = next(params for method, params in fake.calls if method == "turn/start")
    resumed = next(params for method, params in fake.calls if method == "thread/resume")
    assert resumed["sandbox"] == "read-only"
    assert turn["model"] == service.MODEL and turn["effort"] == "max"
    assert not {"approvalPolicy", "sandboxPolicy", "config"} & turn.keys()
