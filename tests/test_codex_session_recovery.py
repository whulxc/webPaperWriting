"""Restart recovery consumes only existing signed project requests."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
import threading

import pytest

from paper_studio.codex_sessions import recovery, service
from paper_studio.codex_sessions.client import SessionError

TARGET = "11111111-1111-4111-8111-111111111111"


@pytest.fixture
def setup(tmp_path, monkeypatch):
    root = tmp_path / "requests"
    root.mkdir()
    source = tmp_path / "connection.json"
    binding = {"schema": service.SCHEMA, "project_id": "study", "host": "windows-app",
               "app_project_id": "33333333-3333-4333-8333-333333333333",
               "cwd": r"C:\research\study", "codex_home": r"E:\codex-home",
               "executable": r"C:\App\codex.exe", "host_python": r"E:\runtime\python.exe",
               "state_root": r"E:\private\study", "default_thread_id": TARGET,
               "sandbox": "read-only", "allow_new": False}
    raw = json.dumps({"project_id": "study", "codex_sessions": binding}).encode()
    source.write_bytes(raw)
    cfg = {"project_id": "study", "codex_sessions": binding,
           "_config_path": str(source), "_config_revision": hashlib.sha256(raw).hexdigest()}
    launches = []
    monkeypatch.setattr(service, "_on_windows", lambda: True)
    monkeypatch.setattr(service, "_check_program", lambda _: None)
    monkeypatch.setattr(service, "_state_root", lambda _: root)
    monkeypatch.setattr(service, "_launch", lambda path: launches.append(path))
    return cfg, root, source, launches


def ticket(setup, request_id="request1", state="queued", **changes):
    cfg, root, source, launches = setup
    service.send_message(cfg, thread_id=TARGET, message="Original authorized plan", request_id=request_id)
    path = root / (request_id + ".state.json")
    value = service._read(path)
    value.update(state=state, **changes)
    service._save(path, value)
    os.utime(path, (0, 0))
    launches.clear()
    return path


def advance(setup, monkeypatch, seconds=31):
    gate = setup[1] / ".codex-recovery.json"
    if gate.exists():
        value = service._read(gate)
        value["last_attempt_at"] -= seconds
        service._save(gate, value)


def resign(root, request_id, payload):
    signature = service.hmac.new(service._signing_key(root), service.encoded(payload), hashlib.sha256).hexdigest()
    service._save(root / (request_id + ".request.json"), {"payload": payload, "signature": signature})


@pytest.mark.parametrize("state", ["prepared", "queued", "waiting_for_writer"])
def test_restart_recovers_original_request_and_target_without_new_user_message(setup, state):
    cfg, root, source, launches = setup
    path = ticket(setup, state=state, queue_reason="APP_WRITER_OWNED" if state == "waiting_for_writer" else None)
    before = service._read(root / "request1.request.json")
    result = recovery.recover_pending(cfg)
    assert result["launch_requested"] == 1 and launches == [root / "request1.request.json"]
    assert service._read(root / "request1.request.json") == before
    assert service._read(path)["state"] == state
    assert recovery.recover_pending(cfg)["status"] == "throttled"
    assert len(launches) == 1


def test_old_signed_pending_without_queue_marker_recovers_after_startup_grace(setup, monkeypatch):
    cfg, root, source, launches = setup
    path = ticket(setup, state="prepared")
    value = service._read(path)
    del value["queue_supported"]
    service._save(path, value)
    first = recovery.recover_pending(cfg)
    assert first["already_running_or_recent"] == 1 and not launches
    os.utime(path, (0, 0))
    advance(setup, monkeypatch)
    assert recovery.recover_pending(cfg)["launch_requested"] == 1


@pytest.mark.parametrize("state,changes", [
    ("blocked", {"error_code": "THREAD_BUSY"}),
    ("blocked", {"error_code": "PROJECT_DENIED"}),
    ("delivery_uncertain", {}),
    ("submitted", {"turn_id": "accepted"}),
    ("completed", {"turn_id": "finished"}),
    ("waiting_for_platform_confirmation", {"turn_id": "accepted"}),
    ("queued", {"new_thread": True}),
    ("queued", {"turn_id": "accepted"}),
])
def test_historical_denials_new_chats_and_any_possible_delivery_are_never_replayed(setup, state, changes):
    cfg, root, source, launches = setup
    ticket(setup, state=state, **changes)
    result = recovery.recover_pending(cfg)
    assert result["ineligible"] == 1 and not launches


def test_running_worker_is_not_restarted(setup):
    cfg, root, source, launches = setup
    ticket(setup)
    with service._lock(root / "request1.worker.lock"):
        result = recovery.recover_pending(cfg)
    assert result["already_running_or_recent"] == 1 and not launches


@pytest.mark.parametrize("mutation", ["signature", "fingerprint", "target", "source", "project"])
def test_changed_signed_identity_is_rejected_without_creating_a_worker(setup, mutation):
    cfg, root, source, launches = setup
    ticket(setup)
    request_path = root / "request1.request.json"
    value = service._read(request_path)
    payload = value["payload"]
    if mutation == "signature":
        value["signature"] = "0" * 64
        service._save(request_path, value)
    else:
        if mutation == "fingerprint":
            payload["fingerprint"] = "0" * 64
        elif mutation == "target":
            payload["selection"]["thread_id"] = "22222222-2222-4222-8222-222222222222"
        elif mutation == "source":
            payload["binding_file"] = str(root / "other.json")
        else:
            payload["selection"]["project_id"] = "other"
        resign(root, "request1", payload)
    result = recovery.recover_pending(cfg)
    assert result["rejected"] == 1 and not launches


def test_current_configuration_revision_and_authorization_are_required(setup):
    cfg, root, source, launches = setup
    ticket(setup)
    data = json.loads(source.read_bytes())
    data["admitted_tools"] = []
    source.write_bytes(json.dumps(data).encode())
    with pytest.raises(SessionError) as changed:
        recovery.recover_pending(cfg)
    assert changed.value.code == "CONFIG_CHANGED"
    cfg["_config_revision"] = hashlib.sha256(source.read_bytes()).hexdigest()
    with pytest.raises(SessionError) as denied:
        recovery.recover_pending(cfg)
    assert denied.value.code == "PROJECT_BINDING_CHANGED" and not launches


def test_unbound_lifecycle_cannot_restore_old_authorization(setup):
    cfg, root, source, launches = setup
    ticket(setup)
    data = json.loads(source.read_bytes())
    data["binding_lifecycle"] = {"state": "unbound"}
    source.write_bytes(json.dumps(data).encode())
    cfg["_config_revision"] = hashlib.sha256(source.read_bytes()).hexdigest()
    with pytest.raises(SessionError) as denied:
        recovery.recover_pending(cfg)
    assert denied.value.code == "PROJECT_BINDING_CHANGED" and not launches


def test_concurrent_recovery_and_normal_same_request_send_launch_once(setup, monkeypatch):
    cfg, root, source, launches = setup
    ticket(setup)
    entered, release = threading.Event(), threading.Event()
    def launch(path):
        launches.append(path)
        entered.set()
        assert release.wait(2)
    monkeypatch.setattr(service, "_launch", launch)
    with ThreadPoolExecutor(max_workers=2) as pool:
        recovering = pool.submit(recovery.recover_pending, cfg)
        assert entered.wait(2)
        other = recovery.recover_pending(cfg)
        assert other["status"] == "already_checking"
        try:
            with pytest.raises(SessionError) as conflict:
                service.send_message(cfg, thread_id=TARGET, message="Original authorized plan", request_id="request1")
            assert conflict.value.code == "REQUEST_IN_PROGRESS"
        finally:
            release.set()
        assert recovering.result(timeout=2)["launch_requested"] == 1
    assert len(launches) == 1


def test_turn_acceptance_between_initial_check_and_worker_lock_is_never_overwritten(setup, monkeypatch):
    cfg, root, source, launches = setup
    path = ticket(setup)
    def accepted(*args, **kwargs):
        value = service._read(path)
        service._commit_state(path, value, state="submitted", turn_id="real-turn")
        return True
    monkeypatch.setattr(service, "_worker_missing", accepted)
    result = recovery.recover_pending(cfg)
    assert not launches and result["already_running_or_recent"] == 1
    assert service._read(path)["state"] == "submitted"


def test_signed_body_is_revalidated_inside_worker_lock(setup, monkeypatch):
    cfg, root, source, launches = setup
    ticket(setup)
    def change_before_lock(*args, **kwargs):
        value = service._read(root / "request1.request.json")
        value["payload"]["selection"]["message"] = "Another plan"
        resign(root, "request1", value["payload"])
        return True
    monkeypatch.setattr(service, "_worker_missing", change_before_lock)
    assert recovery.recover_pending(cfg)["rejected"] == 1 and not launches


def test_durable_snapshot_drains_before_newer_names_can_replace_older_requests(setup, monkeypatch):
    cfg, root, source, launches = setup
    ticket(setup, "older-z")
    ticket(setup, "older-y")
    assert recovery.recover_pending(cfg, max_requests=1)["launch_requested"] == 1
    assert launches[-1].name == "older-y.request.json"
    ticket(setup, "newer-a")
    advance(setup, monkeypatch)
    assert recovery.recover_pending(cfg, max_requests=1)["launch_requested"] == 1
    assert launches[-1].name == "older-z.request.json"


def test_symlinks_and_external_state_paths_are_never_followed(setup):
    cfg, root, source, launches = setup
    external = root.parent / "external.json"
    external.write_text("{}")
    (root / "outside.state.json").symlink_to(external)
    (root / "nested").mkdir()
    (root / "nested" / "hidden.state.json").write_text("{}")
    result = recovery.recover_pending(cfg)
    assert result["checked"] == 0 and not launches
    assert external.read_text() == "{}"


def test_wsl_recovery_uses_only_fixed_host_call_and_current_config_identity(setup, monkeypatch):
    cfg, root, source, launches = setup
    cfg["_config_path"] = "/home/user/private/connection.json"
    monkeypatch.setattr(service, "_on_windows", lambda: False)
    monkeypatch.setattr(recovery, "windows_path", lambda path: r"\\\\wsl.localhost\\Ubuntu\\home\\user\\private\\connection.json")
    calls = []
    monkeypatch.setattr(recovery, "host_call", lambda binding, op, args: calls.append((binding, op, args)) or {"status": "checked"})
    assert recovery.recover_pending(cfg) == {"status": "checked"}
    assert calls[0][1] == "recover"
    assert calls[0][2] == {"max_requests": 32, "_binding_file": r"\\\\wsl.localhost\\Ubuntu\\home\\user\\private\\connection.json",
                            "_expected_config_revision": cfg["_config_revision"]}
    assert not launches


def test_config_revision_is_rechecked_under_final_worker_lock(setup, monkeypatch):
    cfg, root, source, launches = setup
    ticket(setup)
    original = service._check_current_binding
    def change_after_binding_check(payload):
        original(payload)
        data = json.loads(source.read_bytes())
        data["maintenance_note"] = "config revision changed"
        source.write_bytes(json.dumps(data).encode())
    monkeypatch.setattr(service, "_check_current_binding", change_after_binding_check)
    assert recovery.recover_pending(cfg)["rejected"] == 1
    assert not launches


def test_malformed_state_cannot_select_a_lock_outside_private_root(setup):
    cfg, root, source, launches = setup
    path = ticket(setup)
    value = service._read(path)
    value["request_id"] = "../other"
    service._save(path, value)
    result = recovery.recover_pending(cfg)
    assert result["rejected"] == 1 and not launches
    assert not (root.parent / "other.worker.lock").exists()


def test_missing_original_signing_key_is_never_recreated_by_recovery(setup):
    cfg, root, source, launches = setup
    ticket(setup)
    (root / "signing.key").unlink()
    result = recovery.recover_pending(cfg)
    assert result["rejected"] == 1 and not launches
    assert not (root / "signing.key").exists()


def test_scanning_limit_is_explicit_and_never_descends_into_arbitrary_directories(setup, monkeypatch):
    cfg, root, source, launches = setup
    for number in range(4):
        (root / ("unrelated" + str(number))).write_text("")
    monkeypatch.setattr(recovery, "MAX_DIRECTORY_ENTRIES", 2)
    result = recovery.recover_pending(cfg)
    assert result["scan_incomplete"] and not launches and result["checked"] == 0


@pytest.mark.parametrize("value", [
    {"schema": recovery.RECOVERY_SCHEMA, "last_attempt_at": float("nan"), "remaining": []},
    {"schema": recovery.RECOVERY_SCHEMA, "last_attempt_at": 0, "remaining": ["../external"]},
])
def test_corrupt_recovery_cursor_cannot_select_external_requests_or_disable_throttle(setup, value):
    cfg, root, source, launches = setup
    (root / ".codex-recovery.json").write_text(json.dumps(value))
    with pytest.raises(SessionError) as fault:
        recovery.recover_pending(cfg)
    assert fault.value.code == "PRIVATE_STATE_INVALID" and not launches
