"""Explicit local desktop permission stays bound to the original signed ticket."""
from contextlib import contextmanager
import hashlib
import hmac
import json
import os

import pytest

from paper_studio.codex_sessions import desktop_grant as grants, service
from paper_studio.codex_sessions.client import SessionError

TARGET = "11111111-1111-4111-8111-111111111111"
OTHER = "22222222-2222-4222-8222-222222222222"


@pytest.fixture
def setup(tmp_path, monkeypatch):
    root = tmp_path / "requests"
    root.mkdir()
    source = tmp_path / "connection.json"
    binding = {"schema": service.SCHEMA, "project_id": "study", "host": "windows-app",
               "app_project_id": "33333333-3333-4333-8333-333333333333",
               "cwd": "C:/research/study".replace("/", chr(92)),
               "codex_home": "E:/codex-home".replace("/", chr(92)),
               "executable": "C:/App/codex.exe".replace("/", chr(92)),
               "host_python": "E:/runtime/python.exe".replace("/", chr(92)),
               "state_root": "E:/private/study".replace("/", chr(92)),
               "default_thread_id": TARGET, "sandbox": "read-only", "allow_new": False}
    raw = json.dumps({"project_id": "study", "codex_sessions": binding}).encode()
    source.write_bytes(raw)
    cfg = {"project_id": "study", "codex_sessions": binding,
           "_config_path": str(source), "_config_revision": hashlib.sha256(raw).hexdigest()}
    monkeypatch.setattr(service, "_on_windows", lambda: True)
    monkeypatch.setattr(service, "_check_program", lambda _: None)
    monkeypatch.setattr(service, "_state_root", lambda _: root)
    monkeypatch.setattr(service, "_launch", lambda _: None)
    service.send_message(cfg, thread_id=TARGET, message="Private original research plan", request_id="r1")
    payload = service._verify_envelope(root, service._read(root / "r1.request.json"))
    return cfg, root, source, payload


def authorize(setup, **kwargs):
    cfg, root, source, payload = setup
    return grants.authorize_ticket(cfg, request_id="r1", expected_config_revision=cfg["_config_revision"],
                                   use_current_desktop_permissions=True, **kwargs)


def signed(root, value):
    signature = hmac.new(service._signing_key(root, create=False), service.encoded(value), hashlib.sha256).hexdigest()
    return {"payload": value, "signature": signature}


def update_config(setup, update):
    cfg, root, source, payload = setup
    value = json.loads(source.read_bytes())
    update(value)
    raw = json.dumps(value).encode()
    source.write_bytes(raw)
    cfg["_config_revision"] = hashlib.sha256(raw).hexdigest()


def test_no_grant_has_no_desktop_permission(setup):
    assert not grants.allows_native_desktop(setup[3])


@pytest.mark.parametrize("value", [False, None, 1, "yes"])
def test_local_consent_requires_exact_true_before_any_authorization(setup, value):
    cfg, root, source, payload = setup
    with pytest.raises(SessionError) as fault:
        grants.authorize_ticket(cfg, request_id="r1", expected_config_revision=cfg["_config_revision"],
                                use_current_desktop_permissions=value)
    assert fault.value.code == "LOCAL_CONSENT_REQUIRED"
    assert not (root / "r1.desktop-grant.json").exists()


def test_grant_is_idempotent_and_preserves_original_ticket_state_and_content(setup):
    cfg, root, source, payload = setup
    paths = [root / "r1.request.json", root / "r1.state.json", source]
    before = [p.read_bytes() for p in paths]
    result = authorize(setup)
    grant_path = root / "r1.desktop-grant.json"
    original_grant = grant_path.read_bytes()
    assert result["authorized"] and result["thread_id"] == TARGET
    assert grants.allows_native_desktop(payload)
    assert authorize(setup) == result
    assert grant_path.read_bytes() == original_grant
    assert [p.read_bytes() for p in paths] == before
    assert payload["selection"]["message"].encode() not in original_grant
    assert service._signing_key(root, create=False) not in original_grant
    value = service._read(grant_path)["payload"]
    assert value["request_fingerprint"] == payload["fingerprint"]
    assert value["client_message_id"] == payload["client_message_id"]
    assert value["permission_scope"]["approval_policy"] == "preserve_current_desktop"
    assert value["config_revision"] == cfg["_config_revision"]


@pytest.mark.parametrize("state,changes", [
    ("delivery_uncertain", {}),
    ("submitted", {"turn_id": "real-turn"}),
    ("platform_queued", {"queued_submission_id": "native1"}),
    ("queued", {"queued_submission_id": "native1"}),
    ("waiting_for_writer", {"delivery_transport": "desktop_queue"}),
    ("blocked", {}),
    ("prepared", {"new_thread": True}),
])
def test_only_definitely_unsent_original_tickets_can_receive_a_permission(setup, state, changes):
    cfg, root, source, payload = setup
    path = root / "r1.state.json"
    value = service._read(path)
    value.update(state=state, **changes)
    service._save(path, value)
    with pytest.raises(SessionError) as fault:
        authorize(setup)
    assert fault.value.code == "DELIVERY_NOT_UNSENT"
    assert not (root / "r1.desktop-grant.json").exists()


def test_grant_can_be_added_while_original_worker_is_waiting(setup):
    cfg, root, source, payload = setup
    with service._lock(root / "r1.worker.lock"):
        assert authorize(setup)["authorized"]


@pytest.mark.parametrize("name", ["r1.lock", TARGET])
def test_in_flight_recording_or_transport_prevents_local_grant(setup, name):
    cfg, root, source, payload = setup
    with service._lock(root / name):
        with pytest.raises(SessionError) as fault:
            authorize(setup)
    assert fault.value.code == "REQUEST_IN_PROGRESS"
    assert not (root / "r1.desktop-grant.json").exists()


def test_non_primary_original_target_cannot_get_native_desktop_permission(setup):
    cfg, root, source, payload = setup
    payload["selection"]["thread_id"] = OTHER
    payload["fingerprint"] = hashlib.sha256(service.encoded(payload["selection"])).hexdigest()
    service._save(root / "r1.request.json", signed(root, payload))
    assert not grants.allows_native_desktop(payload)
    with pytest.raises(SessionError) as fault:
        authorize(setup)
    assert fault.value.code == "PROJECT_DENIED"


@pytest.mark.parametrize("mutation", ["signature", "fingerprint", "client", "target", "scope", "flag"])
def test_bad_existing_sidecar_is_never_resigned_or_replaced(setup, mutation):
    cfg, root, source, payload = setup
    authorize(setup)
    path = root / "r1.desktop-grant.json"
    envelope = service._read(path)
    value = envelope["payload"]
    if mutation == "signature":
        envelope["signature"] = "0" * 64
    else:
        if mutation == "fingerprint":
            value["request_fingerprint"] = "0" * 64
        elif mutation == "client":
            value["client_message_id"] = OTHER
        elif mutation == "target":
            value["thread_id"] = OTHER
        elif mutation == "scope":
            value["permission_scope"]["cwd"] = "C:/another"
        elif mutation == "flag":
            value["use_current_desktop_permissions"] = 1
        envelope = signed(root, value)
    service._save(path, envelope)
    before = path.read_bytes()
    assert not grants.allows_native_desktop(payload)
    with pytest.raises(SessionError) as fault:
        authorize(setup)
    assert fault.value.code == "DESKTOP_GRANT_INVALID" and path.read_bytes() == before


def test_new_revision_invalidates_old_permission_and_cannot_implicitly_renew_it(setup):
    cfg, root, source, payload = setup
    authorize(setup)
    path = root / "r1.desktop-grant.json"
    before = path.read_bytes()
    update_config(setup, lambda value: value.update(note="current config changed"))
    assert not grants.allows_native_desktop(payload)
    with pytest.raises(SessionError) as fault:
        authorize(setup)
    assert fault.value.code == "DESKTOP_GRANT_INVALID" and path.read_bytes() == before


def test_revoked_current_scope_invalidates_prior_signed_permission(setup):
    cfg, root, source, payload = setup
    authorize(setup)
    update_config(setup, lambda value: value.update(admitted_tools=[]))
    assert not grants.allows_native_desktop(payload)
    with pytest.raises(SessionError) as fault:
        authorize(setup)
    assert fault.value.code == "PROJECT_BINDING_CHANGED"


def test_source_symlink_cannot_authorize_an_external_configuration(setup):
    cfg, root, source, payload = setup
    original = source.read_bytes()
    external = root.parent / "external.json"
    external.write_bytes(original)
    source.unlink()
    source.symlink_to(external)
    assert not grants.allows_native_desktop(payload)
    with pytest.raises(SessionError) as fault:
        authorize(setup)
    assert fault.value.code == "BINDING_UNAVAILABLE"


def test_delivery_acceptance_inside_transport_lock_is_rechecked(setup, monkeypatch):
    cfg, root, source, payload = setup
    original_lock = service._try_lock
    @contextmanager
    def accepting(path):
        with original_lock(path) as acquired:
            if path == root / TARGET and acquired:
                state = service._read(root / "r1.state.json")
                service._commit_state(root / "r1.state.json", state, state="submitted", turn_id="accepted")
            yield acquired
    monkeypatch.setattr(service, "_try_lock", accepting)
    with pytest.raises(SessionError) as fault:
        authorize(setup)
    assert fault.value.code == "DELIVERY_NOT_UNSENT"
    assert not (root / "r1.desktop-grant.json").exists()


def test_wsl_local_authorization_uses_fixed_host_operation_and_expected_revision(setup, monkeypatch):
    cfg, root, source, payload = setup
    monkeypatch.setattr(service, "_on_windows", lambda: False)
    monkeypatch.setattr(grants, "windows_path", lambda _: "registered-windows-config")
    calls = []
    monkeypatch.setattr(grants, "host_call",
                        lambda binding, operation, arguments: calls.append((binding, operation, arguments)) or {"authorized": True})
    assert authorize(setup) == {"authorized": True}
    assert calls[0][1] == "authorize_desktop_ticket"
    assert calls[0][2] == {"request_id": "r1", "expected_config_revision": cfg["_config_revision"],
                           "use_current_desktop_permissions": True, "_binding_file": "registered-windows-config"}
    assert not (root / "r1.desktop-grant.json").exists()


def policy_ticket(setup, *, target=TARGET, request_id="policy1"):
    cfg, root, source, original = setup
    cfg["codex_sessions"]["desktop_queue"] = grants.POLICY
    update_config(setup, lambda value: value["codex_sessions"].update(desktop_queue=grants.POLICY))
    service.send_message(cfg, thread_id=target, message="Explicit authorized research request", request_id=request_id)
    payload = service._verify_envelope(root, service._read(root / (request_id + ".request.json")))
    return payload


@pytest.mark.parametrize("target", [TARGET, OTHER])
def test_explicit_registered_policy_permits_signed_existing_project_targets_without_sidecar(setup, target):
    cfg, root, source, original = setup
    payload = policy_ticket(setup, target=target)
    assert grants.allows_native_desktop(payload)
    assert not (root / "policy1.desktop-grant.json").exists()
    assert not grants.allows_native_desktop(original)


def test_registered_policy_does_not_allow_new_chat_requests(setup):
    cfg, root, source, original = setup
    payload = policy_ticket(setup)
    payload["selection"]["new"] = True
    payload["fingerprint"] = hashlib.sha256(service.encoded(payload["selection"])).hexdigest()
    service._save(root / "policy1.request.json", signed(root, payload))
    assert not grants.allows_native_desktop(payload)


def test_policy_ticket_requires_unchanged_current_project_binding(setup):
    cfg, root, source, original = setup
    payload = policy_ticket(setup, target=OTHER)
    update_config(setup, lambda value: value["codex_sessions"].update(cwd="C:/different".replace("/", chr(92))))
    assert not grants.allows_native_desktop(payload)


def test_policy_requires_original_signed_envelope_even_for_registered_target(setup):
    cfg, root, source, original = setup
    payload = policy_ticket(setup, target=OTHER)
    envelope = service._read(root / "policy1.request.json")
    envelope["signature"] = "0" * 64
    service._save(root / "policy1.request.json", envelope)
    assert not grants.allows_native_desktop(payload)


def test_explicit_policy_still_cannot_write_a_non_primary_per_ticket_grant(setup):
    cfg, root, source, original = setup
    payload = policy_ticket(setup, target=OTHER)
    with pytest.raises(SessionError) as fault:
        grants.authorize_ticket(cfg, request_id="policy1", expected_config_revision=cfg["_config_revision"],
                                use_current_desktop_permissions=True)
    assert fault.value.code == "PROJECT_DENIED"
    assert not (root / "policy1.desktop-grant.json").exists()


def test_registered_policy_preserves_current_config_permission_ceiling(setup):
    cfg, root, source, original = setup
    payload = policy_ticket(setup, target=OTHER)
    update_config(setup, lambda value: value.update(admitted_tools=[]))
    assert not grants.allows_native_desktop(payload)


def test_later_registered_policy_does_not_implicitly_authorize_older_ticket(setup):
    cfg, root, source, original = setup
    cfg["codex_sessions"]["desktop_queue"] = grants.POLICY
    update_config(setup, lambda value: value["codex_sessions"].update(desktop_queue=grants.POLICY))
    assert not grants.allows_native_desktop(original)
    assert authorize(setup)["authorized"]
    assert grants.allows_native_desktop(original)
    assert service._read(root / "r1.request.json")["payload"] == original


def test_removing_registered_policy_revokes_its_original_policy_ticket(setup):
    cfg, root, source, original = setup
    payload = policy_ticket(setup, target=OTHER)
    assert grants.allows_native_desktop(payload)
    del cfg["codex_sessions"]["desktop_queue"]
    update_config(setup, lambda value: value["codex_sessions"].pop("desktop_queue"))
    assert not grants.allows_native_desktop(payload)


def registered_project_policy(setup, generation="a" * 32):
    cfg, root, source, original = setup
    update_config(setup, lambda value: value.update(
        codex_desktop_queue={"policy": grants.POLICY, "generation": generation}))
    return generation


def test_profile_rejected_before_turn_can_extend_only_on_an_explicit_identical_send(setup, monkeypatch):
    cfg, root, source, original = setup
    registered_project_policy(setup)
    request_path, state_path = root / "r1.request.json", root / "r1.state.json"
    original_bytes = request_path.read_bytes()
    blocked = dict(service._read(state_path), state="blocked", error_code="UNSAFE_SESSION_PROFILE",
                   last_error_kind="UNSAFE_SESSION_PROFILE", last_delivery_stage="thread/resume")
    service._save(state_path, blocked)
    launches = []
    monkeypatch.setattr(service, "_launch", launches.append)
    assert service.read_reply(cfg, request_id="r1")["state"] == "blocked"
    result = service._resume_unsent(cfg["codex_sessions"], source, request_path, state_path, blocked,
                                    original, automatic=True, expected_config_revision=cfg["_config_revision"])
    assert result["state"] == "blocked" and not launches and not grants.allows_native_desktop(original)
    args = dict(thread_id=TARGET, request_id="r1", message=original["selection"]["message"])
    first = service.send_message(cfg, **args)
    assert first["state"] == "queued" and first["queue_reason"] == "DESKTOP_PROFILE_REQUESTED"
    assert grants.allows_native_desktop(original) and request_path.read_bytes() == original_bytes
    service.send_message(cfg, **args)
    assert launches == [request_path]


@pytest.mark.parametrize("overrides", [
    {"last_delivery_stage": "turn/start"}, {"last_error_kind": None}, {"turn_id": "existing"},
    {"queued_submission_id": "known"}, {"delivery_transport": "desktop_queue"},
    {"state": "delivery_uncertain"}, {"error_code": "PROJECT_DENIED"}, {"new_thread": True},
])
def test_unproven_profile_refusal_stays_ineligible_for_renewal(setup, overrides):
    cfg, root, source, original = setup
    registered_project_policy(setup)
    state_path = root / "r1.state.json"
    blocked = dict(service._read(state_path), state="blocked", error_code="UNSAFE_SESSION_PROFILE",
                   last_error_kind="UNSAFE_SESSION_PROFILE", last_delivery_stage="thread/resume")
    blocked.update(overrides)
    service._save(state_path, blocked)
    result = service.send_message(cfg, thread_id=TARGET, request_id="r1", message=original["selection"]["message"])
    assert result["state"] == blocked["state"] and not (root / "r1.desktop-renewal.json").exists()


def test_registered_grant_uses_desktop_before_resuming_with_obsolete_read_only_profile(setup, monkeypatch):
    cfg, root, source, original = setup
    registered_project_policy(setup)
    service.send_message(cfg, request_id="r1", thread_id=TARGET, message=original["selection"]["message"])
    state = service._read(root / "r1.state.json")
    calls = []
    def native(payload, state, update):
        calls.append(payload["client_message_id"])
        update(state="platform_queued", queued_submission_id="test-entry")
        return True
    monkeypatch.setattr(service, "_native_desktop_delivery", native)
    monkeypatch.setattr(service, "_client", lambda binding: pytest.fail("Original read-only resume was attempted"))
    assert service._attempt_delivery(root, original, state, state.update)
    assert calls == [original["client_message_id"]] and state["state"] == "platform_queued"


def extend_ticket(setup, payload=None, state=None):
    cfg, root, source, original = setup
    payload = payload or original
    request_id = payload["selection"]["request_id"]
    if state is None:
        state = service._read(root / (request_id + ".state.json"))
    with service._lock(root / (request_id + ".lock")):
        return grants.extend_from_registered_project(payload, state, source=str(source))


def test_explicit_same_request_extension_uses_registered_policy_without_rewriting_original(setup):
    cfg, root, source, payload = setup
    registered_project_policy(setup)
    paths = [root / "r1.request.json", root / "r1.state.json", source]
    before = [path.read_bytes() for path in paths]
    assert not grants.allows_native_desktop(payload)
    assert extend_ticket(setup) is True
    assert grants.allows_native_desktop(payload)
    renewal_path = root / "r1.desktop-renewal.json"
    renewal_bytes = renewal_path.read_bytes()
    assert [path.read_bytes() for path in paths] == before
    assert payload["selection"]["message"].encode() not in renewal_bytes
    assert extend_ticket(setup) is False and renewal_path.read_bytes() == renewal_bytes
    assert service._read(renewal_path)["payload"]["generation"] == "a" * 32


def test_old_explicit_non_primary_ticket_can_extend_only_after_project_policy_is_registered(setup):
    cfg, root, source, original = setup
    service.send_message(cfg, thread_id=OTHER, message="Original explicit target", request_id="other1")
    payload = service._verify_envelope(root, service._read(root / "other1.request.json"))
    assert extend_ticket(setup, payload) is False
    registered_project_policy(setup)
    assert extend_ticket(setup, payload) is True
    assert grants.allows_native_desktop(payload)
    assert service._read(root / "other1.desktop-renewal.json")["payload"]["thread_id"] == OTHER


def test_no_registered_long_term_policy_never_adds_permission(setup):
    cfg, root, source, payload = setup
    assert extend_ticket(setup) is False
    assert not (root / "r1.desktop-renewal.json").exists()
    assert not grants.allows_native_desktop(payload)


@pytest.mark.parametrize("state,changes", [
    ("blocked", {"error_code": "THREAD_BUSY"}),
    ("blocked", {"error_code": "UNSAFE_SESSION_PROFILE"}),
    ("delivery_uncertain", {}),
    ("platform_queued", {"queued_submission_id": "queued1"}),
    ("submitted", {"turn_id": "real-turn"}),
    ("queued", {"queued_submission_id": "queued1"}),
    ("waiting_for_writer", {"delivery_transport": "desktop_queue"}),
    ("prepared", {"new_thread": True}),
])
def test_extension_never_promotes_historical_denials_or_possible_deliveries(setup, state, changes):
    cfg, root, source, payload = setup
    registered_project_policy(setup)
    path = root / "r1.state.json"
    value = service._read(path)
    value.update(state=state, **changes)
    service._save(path, value)
    before = path.read_bytes()
    assert extend_ticket(setup) is False
    assert not (root / "r1.desktop-renewal.json").exists() and path.read_bytes() == before


def test_extension_requires_original_same_request_state(setup):
    cfg, root, source, payload = setup
    registered_project_policy(setup)
    state = service._read(root / "r1.state.json")
    state["request_id"] = "another"
    with pytest.raises(SessionError) as fault:
        extend_ticket(setup, state=state)
    assert fault.value.code == "REQUEST_CONFLICT"
    assert not (root / "r1.desktop-renewal.json").exists()


def test_extension_refuses_to_change_policy_when_a_delivery_is_in_flight(setup):
    cfg, root, source, payload = setup
    registered_project_policy(setup)
    with service._lock(root / TARGET):
        with pytest.raises(SessionError) as fault:
            extend_ticket(setup)
    assert fault.value.code == "REQUEST_IN_PROGRESS" and not (root / "r1.desktop-renewal.json").exists()


def test_extension_rechecks_delivery_status_after_taking_transport_lock(setup, monkeypatch):
    cfg, root, source, payload = setup
    registered_project_policy(setup)
    initial = service._read(root / "r1.state.json")
    lock = service._try_lock
    @contextmanager
    def accepted(path):
        with lock(path) as acquired:
            if path == root / TARGET and acquired:
                state = service._read(root / "r1.state.json")
                service._commit_state(root / "r1.state.json", state, state="submitted", turn_id="accepted")
            yield acquired
    monkeypatch.setattr(service, "_try_lock", accepted)
    assert extend_ticket(setup, state=initial) is False
    assert not (root / "r1.desktop-renewal.json").exists()


def test_policy_disable_and_generation_rotation_invalidate_prior_renewal(setup):
    cfg, root, source, payload = setup
    registered_project_policy(setup)
    assert extend_ticket(setup) is True
    assert grants.allows_native_desktop(payload)
    registered_project_policy(setup, "b" * 32)
    assert not grants.allows_native_desktop(payload)
    assert extend_ticket(setup) is True
    assert grants.allows_native_desktop(payload)
    update_config(setup, lambda value: value.pop("codex_desktop_queue"))
    before = (root / "r1.desktop-renewal.json").read_bytes()
    assert not grants.allows_native_desktop(payload)
    assert extend_ticket(setup) is False
    assert (root / "r1.desktop-renewal.json").read_bytes() == before


def test_generation_scoped_renewal_survives_unrelated_config_metadata_changes(setup):
    cfg, root, source, payload = setup
    registered_project_policy(setup)
    assert extend_ticket(setup) is True
    update_config(setup, lambda value: value.update(note="unrelated metadata"))
    assert grants.allows_native_desktop(payload)
    assert extend_ticket(setup) is False


def test_current_generation_in_original_signed_ticket_needs_no_renewal(setup):
    cfg, root, source, original = setup
    registered_project_policy(setup)
    service.send_message(cfg, thread_id=OTHER, message="Current authorized policy", request_id="current1")
    payload = service._verify_envelope(root, service._read(root / "current1.request.json"))
    assert payload["desktop_queue_generation"] == "a" * 32
    assert grants.allows_native_desktop(payload)
    assert extend_ticket(setup, payload) is False
    assert not (root / "current1.desktop-renewal.json").exists()


def test_corrupt_renewal_is_not_resigned_or_overwritten(setup):
    cfg, root, source, payload = setup
    registered_project_policy(setup)
    assert extend_ticket(setup) is True
    path = root / "r1.desktop-renewal.json"
    value = service._read(path)
    value["signature"] = "0" * 64
    service._save(path, value)
    before = path.read_bytes()
    assert not grants.allows_native_desktop(payload)
    with pytest.raises(SessionError) as fault:
        extend_ticket(setup)
    assert fault.value.code == "DESKTOP_GRANT_INVALID"
    assert path.read_bytes() == before


def test_read_only_permission_checks_never_create_or_renew_a_sidecar(setup):
    cfg, root, source, payload = setup
    registered_project_policy(setup)
    assert not grants.allows_native_desktop(payload)
    assert not (root / "r1.desktop-renewal.json").exists()
    assert extend_ticket(setup) is True
    path = root / "r1.desktop-renewal.json"
    before = path.read_bytes()
    modified = path.stat().st_mtime_ns
    registered_project_policy(setup, "b" * 32)
    assert not grants.allows_native_desktop(payload)
    assert path.read_bytes() == before and path.stat().st_mtime_ns == modified


def test_extension_does_not_follow_a_different_configuration_source(setup):
    cfg, root, source, payload = setup
    registered_project_policy(setup)
    clone = root.parent / "another.json"
    clone.write_bytes(source.read_bytes())
    state = service._read(root / "r1.state.json")
    with service._lock(root / "r1.lock"):
        with pytest.raises(SessionError) as fault:
            grants.extend_from_registered_project(payload, state, source=str(clone))
    assert fault.value.code == "PROJECT_BINDING_CHANGED"
    assert not (root / "r1.desktop-renewal.json").exists()


def test_extension_refuses_a_changed_original_signature(setup):
    cfg, root, source, payload = setup
    registered_project_policy(setup)
    envelope = service._read(root / "r1.request.json")
    envelope["signature"] = "0" * 64
    service._save(root / "r1.request.json", envelope)
    with pytest.raises(SessionError) as fault:
        extend_ticket(setup)
    assert fault.value.code == "REQUEST_SIGNATURE_INVALID"
    assert not (root / "r1.desktop-renewal.json").exists()
