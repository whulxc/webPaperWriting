"""Recover only this project's signed, definitely unsent, existing-thread requests."""
from __future__ import annotations

import hashlib
import json
import math
import ntpath
import os
from pathlib import Path

from paper_studio.codex_sessions import service
from paper_studio.codex_sessions.client import SessionError, host_call, windows_path

RECOVERY_SCHEMA = "paper-studio.codex-recovery.v1"
RECOVERY_INTERVAL = 30
MAX_DIRECTORY_ENTRIES = 8192
MAX_SNAPSHOT_REQUESTS = 2048


def _current_config(binding, project_id, source, revision):
    if not isinstance(source, str) or not source or not isinstance(revision, str) or len(revision) != 64:
        raise SessionError("BINDING_REVISION_REQUIRED", "Automatic recovery requires the current project configuration")
    path = Path(source)
    if (not path.is_absolute() or any(part.is_symlink() for part in (path, *path.parents))
            or not path.is_file() or path.stat().st_size > 1048576):
        raise SessionError("BINDING_UNAVAILABLE", "The current project configuration is unavailable")
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != revision:
        raise SessionError("CONFIG_CHANGED", "The configuration changed before automatic recovery")
    config = json.loads(raw)
    if not isinstance(config, dict) or not isinstance(config.get("projects", []), list):
        raise SessionError("CONFIG_INVALID", "Invalid project configuration")
    projects = [config, *config.get("projects", [])]
    selected = [item for item in projects if isinstance(item, dict) and item.get("project_id") == project_id]
    if len(selected) != 1 or not service.covers_original_binding(selected[0].get("codex_sessions"), binding):
        raise SessionError("PROJECT_BINDING_CHANGED", "The current configuration does not grant this Codex binding")
    lifecycle = config.get("binding_lifecycle")
    if lifecycle is not None and (not isinstance(lifecycle, dict) or lifecycle.get("state") != "bound"):
        raise SessionError("PROJECT_BINDING_CHANGED", "This connection is no longer bound")
    for owner in (config, selected[0]):
        admitted = owner.get("admitted_tools")
        if admitted is not None and (not isinstance(admitted, list) or "paper_codex_send" not in admitted):
            raise SessionError("PROJECT_BINDING_CHANGED", "The current connection does not admit Codex delivery")


def _snapshot(root):
    names = []
    scanned = 0
    incomplete = False
    with os.scandir(root) as entries:
        for entry in entries:
            scanned += 1
            if scanned > MAX_DIRECTORY_ENTRIES:
                incomplete = True
                break
            suffix = ".state.json"
            if not entry.name.endswith(suffix) or not entry.is_file(follow_symlinks=False):
                continue
            request_id = entry.name[:-len(suffix)]
            if service.ID.fullmatch(request_id):
                names.append(request_id)
    if len(names) > MAX_SNAPSHOT_REQUESTS:
        incomplete = True
        names = names[:MAX_SNAPSHOT_REQUESTS]
    return sorted(names), incomplete


def _gate(root):
    path = root / ".codex-recovery.json"
    if not path.exists():
        return {"schema": RECOVERY_SCHEMA, "remaining": [], "last_attempt_at": 0}
    value = service._read(path)
    if (not isinstance(value, dict) or value.get("schema") != RECOVERY_SCHEMA
            or not isinstance(value.get("last_attempt_at"), (int, float))
            or not math.isfinite(value["last_attempt_at"])
            or not isinstance(value.get("remaining"), list)
            or len(value["remaining"]) > MAX_SNAPSHOT_REQUESTS
            or any(not isinstance(name, str) or service.ID.fullmatch(name) is None for name in value["remaining"])):
        raise SessionError("PRIVATE_STATE_INVALID", "Invalid project recovery cursor")
    return value


def _recover_one(binding, project_id, root, request_id, source, revision):
    request_path = root / (request_id + ".request.json")
    state_path = root / (request_id + ".state.json")
    with service._try_lock(root / (request_id + ".lock")) as acquired:
        if not acquired:
            return "request_locked"
        state = service._read(state_path)
        if not isinstance(state, dict) or state.get("request_id") != request_id:
            raise SessionError("REQUEST_CONFLICT", "The request state does not identify this signed ticket")
        if (state.get("project_id") != project_id or state.get("state") not in service.UNSENT_STATES
                or state.get("new_thread") or service._has_platform_delivery(state)):
            return "ineligible"
        payload = service._verify_envelope(root, service._read(request_path))
        selection = payload["selection"]
        if (not isinstance(selection, dict)
                or set(selection) != {"project_id", "thread_id", "message", "request_id", "new"}
                or selection.get("project_id") != project_id or selection.get("request_id") != request_id
                or selection.get("new") is not False or not isinstance(selection.get("thread_id"), str)
                or service.THREAD.fullmatch(selection["thread_id"]) is None
                or not isinstance(selection.get("message"), str) or not selection["message"].strip()
                or len(selection["message"].encode()) > 16384
                or not service.covers_original_binding(binding, payload.get("binding"))
                or state.get("thread_id") != selection["thread_id"]):
            raise SessionError("REQUEST_CONFLICT", "The pending request no longer matches its original project target")
        fingerprint = hashlib.sha256(service.encoded(selection)).hexdigest()
        if fingerprint != payload.get("fingerprint") or fingerprint != state.get("fingerprint"):
            raise SessionError("REQUEST_CONFLICT", "The pending request identity does not match its signed selection")
        original_source = payload.get("binding_file")
        if original_source is not None and not service._same_host_path(binding, original_source, source):
            raise SessionError("PROJECT_BINDING_CHANGED", "The original request uses another configuration source")
        result = service._resume_unsent(binding, source, request_path, state_path, state, payload,
                                        automatic=True, expected_config_revision=revision)
        return "launch_requested" if result.get("recovery_launch_requested") else "already_running_or_recent"


def recover_pending(cfg, *, max_requests=32, _binding_file=None, _expected_config_revision=None):
    """Called by the gateway's local recovery loop, never by untrusted Chat arguments.

    A durable snapshot is drained before accepting a new one. New files therefore
    cannot continually replace older tickets in a bounded scan. The caller must
    retry after retry_after_seconds, including after its first startup grace period.
    """
    binding = service._binding(cfg)
    if type(max_requests) is not int or not 1 <= max_requests <= 128:
        raise SessionError("REQUEST_INVALID", "Recovery checks from 1 through 128 requests per tick")
    source = _binding_file or cfg.get("_config_path")
    revision = _expected_config_revision or cfg.get("_config_revision")
    if not source or not revision:
        raise SessionError("BINDING_REVISION_REQUIRED", "Read the current project configuration before recovery")
    if not service._uses_local_host(binding):
        return host_call(binding, "recover", {"max_requests": max_requests,
                         "_binding_file": windows_path(source), "_expected_config_revision": revision})
    service._check_program(binding)
    _current_config(binding, cfg["project_id"], source, revision)
    root = service._state_root(binding)
    result = {"schema": RECOVERY_SCHEMA, "project_id": cfg["project_id"], "status": "checked",
              "checked": 0, "launch_requested": 0, "already_running_or_recent": 0,
              "ineligible": 0, "request_locked": 0, "rejected": 0,
              "retry_after_seconds": RECOVERY_INTERVAL, "scan_incomplete": False}
    with service._try_lock(root / ".codex-recovery.lock") as acquired:
        if not acquired:
            return {**result, "status": "already_checking"}
        gate = _gate(root)
        now = service.time.time()
        if 0 <= now - gate["last_attempt_at"] < RECOVERY_INTERVAL:
            return {**result, "status": "throttled"}
        remaining = gate["remaining"]
        incomplete = gate.get("scan_incomplete", False)
        if not remaining:
            remaining, incomplete = _snapshot(root)
        selected, remaining = remaining[:max_requests], remaining[max_requests:]
        service._save(root / ".codex-recovery.json",
                      {"schema": RECOVERY_SCHEMA, "remaining": remaining,
                       "last_attempt_at": now, "scan_incomplete": incomplete})
        result["scan_incomplete"] = incomplete
        for request_id in selected:
            _current_config(binding, cfg["project_id"], source, revision)
            result["checked"] += 1
            try:
                outcome = _recover_one(binding, cfg["project_id"], root, request_id, source, revision)
            except (SessionError, OSError, ValueError, KeyError, TypeError):
                result["rejected"] += 1
                continue
            result[outcome] += 1
    return result
