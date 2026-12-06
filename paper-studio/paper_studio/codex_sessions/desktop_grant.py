"""Local, signed permission for a single original ticket to use its primary desktop."""
from __future__ import annotations

import hashlib
import hmac
import ntpath
from pathlib import Path

from paper_studio.codex_sessions import recovery, service
from paper_studio.codex_sessions.client import SessionError, host_call, windows_path

SCHEMA = "paper-studio.desktop-ticket-grant.v1"
POLICY = "use_current_desktop_profile"
RENEWAL_SCHEMA = "paper-studio.desktop-ticket-renewal.v1"


def _same_source(left, right):
    if isinstance(left, str) and isinstance(right, str) and (left.startswith("/") or right.startswith("/")):
        return left == right
    return isinstance(left, str) and isinstance(right, str) and ntpath.normcase(left) == ntpath.normcase(right)


def _original_ticket(payload, *, require_primary=True):
    if not isinstance(payload, dict) or not isinstance(payload.get("selection"), dict):
        raise SessionError("REQUEST_CONFLICT", "The original request identity is invalid")
    selection = payload["selection"]
    binding = service.validate_config({"project_id": selection.get("project_id"),
                                       "codex_sessions": payload.get("binding")})
    if binding is None:
        raise SessionError("PROJECT_DENIED", "This request has no registered Codex binding")
    request_id, thread_id = selection.get("request_id"), selection.get("thread_id")
    if (not isinstance(request_id, str) or service.ID.fullmatch(request_id) is None
            or selection.get("new") is not False
            or not isinstance(thread_id, str) or service.THREAD.fullmatch(thread_id) is None
            or require_primary and thread_id != binding.get("default_thread_id")):
        raise SessionError("PROJECT_DENIED", "Desktop permission requires an authorized existing target")
    root, request_path, state_path = service._paths(binding, request_id)
    original = service._verify_envelope(root, service._read(request_path))
    if original != payload:
        raise SessionError("REQUEST_CONFLICT", "The request differs from its original signed envelope")
    fingerprint = hashlib.sha256(service.encoded(selection)).hexdigest()
    if fingerprint != payload.get("fingerprint"):
        raise SessionError("REQUEST_CONFLICT", "The signed request fingerprint is inconsistent")
    client_id = payload.get("client_message_id")
    if not isinstance(client_id, str) or service.THREAD.fullmatch(client_id) is None:
        raise SessionError("REQUEST_CONFLICT", "The original platform message identity is unavailable")
    return binding, root, state_path


def _grant_path(root, request_id):
    return root / (request_id + ".desktop-grant.json")


def _identity(payload, source, revision):
    selection, binding = payload["selection"], payload["binding"]
    return {"schema": SCHEMA, "project_id": selection["project_id"],
            "request_id": selection["request_id"], "request_fingerprint": payload["fingerprint"],
            "client_message_id": payload["client_message_id"], "thread_id": selection["thread_id"],
            "config_revision": revision, "binding_file": source,
            "use_current_desktop_permissions": True,
            "permission_scope": {"policy": POLICY, "app_project_id": binding["app_project_id"],
                                 "cwd": binding["cwd"], "thread_id": selection["thread_id"],
                                 "model": service.MODEL, "reasoning_effort": service.EFFORT,
                                 "approval_policy": "preserve_current_desktop"}}


def _signed_grant(root, path):
    try:
        envelope = service._read(path)
        if not isinstance(envelope, dict) or set(envelope) != {"payload", "signature"}:
            raise SessionError("DESKTOP_GRANT_INVALID", "The existing local permission has an invalid envelope")
        value = service._verify_envelope(root, envelope)
    except (SessionError, OSError, KeyError, TypeError, ValueError) as error:
        raise SessionError("DESKTOP_GRANT_INVALID", "The existing local permission signature is invalid") from error
    if not isinstance(value, dict):
        raise SessionError("DESKTOP_GRANT_INVALID", "The existing local permission payload is invalid")
    return value


def _matches_grant(value, payload, source, revision):
    expected = _identity(payload, source, revision)
    return (set(value) == set(expected) | {"created_at"}
            and isinstance(value.get("created_at"), str) and 1 <= len(value["created_at"]) <= 64
            and {key: value.get(key) for key in expected} == expected
            and value.get("use_current_desktop_permissions") is True)


def authorize_ticket(cfg, *, request_id, expected_config_revision,
                     use_current_desktop_permissions, _binding_file=None):
    """Record explicit local consent, without changing the ticket or desktop permissions."""
    if use_current_desktop_permissions is not True:
        raise SessionError("LOCAL_CONSENT_REQUIRED", "Explicit local desktop permission is required for this ticket")
    binding = service._binding(cfg)
    if not isinstance(request_id, str) or service.ID.fullmatch(request_id) is None:
        raise SessionError("REQUEST_INVALID", "Use the original request identifier")
    source = _binding_file or cfg.get("_config_path")
    if not source or not expected_config_revision:
        raise SessionError("BINDING_REVISION_REQUIRED", "Use the current project configuration revision")
    if not service._uses_local_host(binding):
        return host_call(binding, "authorize_desktop_ticket",
                         {"request_id": request_id, "expected_config_revision": expected_config_revision,
                          "use_current_desktop_permissions": True, "_binding_file": windows_path(source)})
    service._check_program(binding)
    recovery._current_config(binding, cfg["project_id"], source, expected_config_revision)
    root, request_path, state_path = service._paths(binding, request_id)
    with service._try_lock(root / (request_id + ".lock")) as recorded:
        if not recorded:
            raise SessionError("REQUEST_IN_PROGRESS", "This original request is being updated")
        payload = service._verify_envelope(root, service._read(request_path))
        actual, _, _ = _original_ticket(payload)
        if not service.covers_original_binding(binding, actual) or payload["selection"]["request_id"] != request_id:
            raise SessionError("PROJECT_DENIED", "The original request belongs to another project binding")
        original_source = payload.get("binding_file")
        if original_source is not None and not _same_source(original_source, source):
            raise SessionError("PROJECT_BINDING_CHANGED", "The original request uses another configuration source")
        with service._try_lock(root / payload["selection"]["thread_id"]) as transport:
            if not transport:
                raise SessionError("REQUEST_IN_PROGRESS", "The selected primary has an in-flight delivery")
            current = service._verify_envelope(root, service._read(request_path))
            if current != payload:
                raise SessionError("REQUEST_CONFLICT", "The signed request changed before local authorization")
            state = service._read(state_path)
            if (not isinstance(state, dict) or state.get("request_id") != request_id
                    or state.get("project_id") != cfg["project_id"]
                    or state.get("fingerprint") != payload["fingerprint"]
                    or state.get("thread_id") != payload["selection"]["thread_id"]):
                raise SessionError("REQUEST_CONFLICT", "The request state does not identify the original ticket")
            if (state.get("state") not in service.UNSENT_STATES or state.get("new_thread")
                    or state.get("turn_id") or state.get("queued_submission_id")
                    or state.get("delivery_transport") == "desktop_queue"):
                raise SessionError("DELIVERY_NOT_UNSENT", "Only a definitely unsent existing-thread ticket can be authorized")
            recovery._current_config(binding, cfg["project_id"], source, expected_config_revision)
            path = _grant_path(root, request_id)
            if path.exists() or path.is_symlink():
                grant = _signed_grant(root, path)
                if not _matches_grant(grant, payload, source, expected_config_revision):
                    raise SessionError("DESKTOP_GRANT_INVALID", "The existing permission does not match this ticket and revision")
            else:
                grant = {**_identity(payload, source, expected_config_revision), "created_at": service.now()}
                signature = hmac.new(service._signing_key(root, create=False),
                                     service.encoded(grant), hashlib.sha256).hexdigest()
                service._save(path, {"payload": grant, "signature": signature}, exclusive=True)
    return {"schema": SCHEMA, "project_id": cfg["project_id"], "request_id": request_id,
            "thread_id": payload["selection"]["thread_id"], "config_revision": expected_config_revision,
            "policy": POLICY, "authorized": True}


def project_queue_generation(binding, source):
    """Return only this project's current desktop grant from its trusted private file."""
    try:
        path = Path(source)
        if (not path.is_absolute() or any(part.is_symlink() for part in (path, *path.parents))
                or not path.is_file() or path.stat().st_size > 1048576):
            return None
        raw = path.read_bytes()
        import json
        import re
        config = json.loads(raw)
        matches = [item for item in [config, *config.get("projects", [])] if item.get("project_id") == binding["project_id"]]
        if len(matches) != 1 or matches[0].get("codex_sessions") != binding:
            return None
        queue = matches[0].get("codex_desktop_queue") or {}
        generation = queue.get("generation")
        if queue.get("policy") == POLICY and isinstance(generation, str) and re.fullmatch(r"[0-9a-f]{32}", generation):
            recovery._current_config(binding, binding["project_id"], str(source), hashlib.sha256(raw).hexdigest())
            return generation
    except (OSError, KeyError, TypeError, AttributeError, ValueError):
        return None
    return None


def _renewal_path(root, request_id):
    return root / (request_id + ".desktop-renewal.json")


def _renewal_identity(payload, source, generation):
    selection, binding = payload["selection"], payload["binding"]
    return {"schema": RENEWAL_SCHEMA, "project_id": selection["project_id"],
            "request_id": selection["request_id"], "request_fingerprint": payload["fingerprint"],
            "client_message_id": payload["client_message_id"], "thread_id": selection["thread_id"],
            "binding_file": source, "generation": generation,
            "authorization_source": "registered_project_policy",
            "permission_scope": {"policy": POLICY, "app_project_id": binding["app_project_id"],
                                 "cwd": binding["cwd"], "thread_id": selection["thread_id"],
                                 "model": service.MODEL, "reasoning_effort": service.EFFORT,
                                 "approval_policy": "preserve_current_desktop"}}


def _matches_renewal(value, payload, source, generation):
    expected = _renewal_identity(payload, source, generation)
    revision = value.get("authorized_config_revision")
    return (isinstance(generation, str) and len(generation) == 32
            and all(character in "0123456789abcdef" for character in generation)
            and set(value) == set(expected) | {"created_at", "authorized_config_revision"}
            and isinstance(value.get("created_at"), str) and 1 <= len(value["created_at"]) <= 64
            and isinstance(revision, str) and len(revision) == 64
            and all(character in "0123456789abcdef" for character in revision)
            and {key: value.get(key) for key in expected} == expected)


def _definitely_unsent(state, payload):
    selection = payload["selection"]
    if (not isinstance(state, dict) or state.get("request_id") != selection["request_id"]
            or state.get("project_id") != selection["project_id"]
            or state.get("thread_id") != selection["thread_id"]
            or state.get("fingerprint") != payload["fingerprint"]):
        raise SessionError("REQUEST_CONFLICT", "The request state does not identify the original signed ticket")
    return ((state.get("state") in service.UNSENT_STATES or service._refused_profile_before_turn(state))
            and not state.get("new_thread")
            and not state.get("turn_id") and not state.get("queued_submission_id")
            and state.get("delivery_transport") != "desktop_queue")


def extend_from_registered_project(payload, state, *, source):
    """Extend an explicit same-request send under its registered project policy.

    The authorized sending caller holds request.lock. Discovery, reply polling
    and restart recovery must never call this function. It creates no turn.
    """
    binding, root, state_path = _original_ticket(payload, require_primary=False)
    if not _definitely_unsent(state, payload):
        return False
    if not isinstance(source, str):
        raise SessionError("BINDING_REVISION_REQUIRED", "Use the current selected project configuration")
    if payload.get("binding_file") is not None and not _same_source(payload["binding_file"], source):
        raise SessionError("PROJECT_BINDING_CHANGED", "The original request uses another configuration source")
    thread_id = payload["selection"]["thread_id"]
    with service._try_lock(root / thread_id) as transport:
        if not transport:
            raise SessionError("REQUEST_IN_PROGRESS", "The original request has an in-flight delivery")
        actual, actual_root, _ = _original_ticket(payload, require_primary=False)
        if actual != binding or actual_root != root:
            raise SessionError("REQUEST_CONFLICT", "The signed target changed before permission extension")
        current = service._read(state_path)
        if not _definitely_unsent(current, payload):
            return False
        generation = project_queue_generation(binding, source)
        if generation is None:
            return False
        service._check_program(binding)
        if allows_native_desktop(payload):
            return False
        path = _renewal_path(root, payload["selection"]["request_id"])
        if path.exists() or path.is_symlink():
            previous = _signed_grant(root, path)
            if not _matches_renewal(previous, payload, source, previous.get("generation")):
                raise SessionError("DESKTOP_GRANT_INVALID", "The existing renewal is not a valid permission for this original ticket")
            if previous["generation"] == generation:
                return False
        source_path = Path(source)
        revision = hashlib.sha256(source_path.read_bytes()).hexdigest()
        recovery._current_config(binding, payload["selection"]["project_id"], source, revision)
        if project_queue_generation(binding, source) != generation:
            raise SessionError("CONFIG_CHANGED", "The registered project permission changed before extension")
        renewal = {**_renewal_identity(payload, source, generation),
                   "authorized_config_revision": revision, "created_at": service.now()}
        signature = hmac.new(service._signing_key(root, create=False),
                             service.encoded(renewal), hashlib.sha256).hexdigest()
        service._save(path, {"payload": renewal, "signature": signature}, exclusive=not path.exists())
        return True


def allows_native_desktop(payload):
    """Validate permission only. The caller holds delivery/state locks and enforces deduplication."""
    try:
        binding, root, _ = _original_ticket(payload, require_primary=False)
        path = _grant_path(root, payload["selection"]["request_id"])
        renewal_path = _renewal_path(root, payload["selection"]["request_id"])
        grant, renewal = None, None
        source = payload.get("binding_file")
        if source is None and (renewal_path.exists() or renewal_path.is_symlink()):
            renewal = _signed_grant(root, renewal_path)
            source = renewal.get("binding_file")
        if source is None and (path.exists() or path.is_symlink()):
            grant = _signed_grant(root, path)
            source = grant.get("binding_file")
        if not isinstance(source, str):
            return False
        source_path = Path(source)
        if (not source_path.is_absolute() or any(part.is_symlink() for part in (source_path, *source_path.parents))
                or not source_path.is_file() or source_path.stat().st_size > 1048576):
            return False
        revision = hashlib.sha256(source_path.read_bytes()).hexdigest()
        recovery._current_config(binding, payload["selection"]["project_id"], source, revision)
        signed_generation = payload.get("desktop_queue_generation")
        if signed_generation is not None and signed_generation == project_queue_generation(binding, source):
            return True
        if binding.get("desktop_queue") == POLICY:
            # The delivery adapter must still prove this exact existing thread belongs to the project.
            return True
        current_generation = project_queue_generation(binding, source)
        if renewal is None and (renewal_path.exists() or renewal_path.is_symlink()):
            renewal = _signed_grant(root, renewal_path)
        if renewal is not None and _matches_renewal(renewal, payload, source, current_generation):
            return True
        if payload["selection"]["thread_id"] != binding.get("default_thread_id"):
            return False
        if grant is None and (path.exists() or path.is_symlink()):
            grant = _signed_grant(root, path)
        return grant is not None and _matches_grant(grant, payload, source, revision)
    except (SessionError, OSError, ValueError, KeyError, TypeError):
        return False
