"""Manage a project's private, read-only server scope from the local CLI."""
from __future__ import annotations

from copy import deepcopy
import json
import os
from pathlib import Path
import stat

from paper_studio.research.server_binding import describe, validate
from paper_studio.security.policy import (
    atomic_json, encoded, fail, load_config, locked, no_links, select_project, sha,
)

MAX_GRANT_BYTES = 128 * 1024


def _private_source(path, projects, *, directory=False):
    path = no_links(Path(path))
    # Project files are user material, so they cannot grant themselves new access.
    for cfg in projects:
        roots = [Path(cfg["project_root"])]
        if cfg.get("research_project"):
            roots.append(Path(cfg["research_project"]["root"]))
        for root in roots:
            if path.is_relative_to(root):
                fail("SERVER_GRANT_NOT_PRIVATE", "Keep server authorization outside Chat-readable project material")
    if path.exists():
        info = path.stat()
        if directory:
            if not stat.S_ISDIR(info.st_mode):
                fail("SERVER_GRANT_NOT_PRIVATE", "The registered control path must be a private directory")
        elif not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            fail("SERVER_GRANT_NOT_PRIVATE", "Server authorization must use an ordinary single-link private file")
        if os.name == "posix" and (info.st_uid != os.getuid() or info.st_mode & 0o022):
            fail("SERVER_GRANT_NOT_PRIVATE", "Server authorization must be owned by this user without shared write access")
    return path


def read_grant(path, project_id, projects=()):
    """Read a local permission source without exposing its SSH parameters."""
    path = _private_source(path, projects)
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    with os.fdopen(os.open(path, flags), "rb") as stream:
        before = os.fstat(stream.fileno())
        raw = stream.read(MAX_GRANT_BYTES + 1)
        after = os.fstat(stream.fileno())
    current = no_links(path).stat()
    identity = lambda s: (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns)
    if (len(raw) > MAX_GRANT_BYTES or not stat.S_ISREG(before.st_mode) or before.st_nlink != 1
            or identity(before) != identity(after) or identity(after) != identity(current)):
        fail("SERVER_GRANT_CHANGED", "The private server grant changed during reading")
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                fail("SERVER_GRANT_INVALID", "The server grant has duplicate JSON keys")
            result[key] = value
        return result
    try:
        value = json.loads(raw, object_pairs_hook=unique)
    except (UnicodeError, json.JSONDecodeError):
        fail("SERVER_GRANT_INVALID", "The private server grant must be a UTF-8 JSON object")
    result = validate(value, project_id)
    if result is None:
        fail("SERVER_GRANT_INVALID", "The private server grant cannot be null")
    for key in ("ssh_config", "control_root"):
        if key in result:
            _private_source(result[key], projects, directory=key == "control_root")
    return result, sha(raw)


def _project_rows(cfg):
    return [cfg, *cfg.get("_projects", [])]


def _candidate(cfg, project_id, value):
    candidate = {key: deepcopy(item) for key, item in cfg.items() if not key.startswith("_")}
    if candidate["project_id"] == project_id:
        selected = candidate
    else:
        selected = next((entry for entry in candidate.get("projects", [])
                         if entry.get("project_id") == project_id), None)
        if selected is None:
            fail("PROJECT_DENIED", "The project is not registered by this connection")
    if value is None:
        selected.pop("server_read", None)
    else:
        selected["server_read"] = value
    return candidate


def server_bind(*, connection_config, project_id, grant=None, clear=False,
                expected_config_revision=None):
    """Show, replace, or remove one selected project's server read grant."""
    if grant and clear:
        fail("INVALID_ARGUMENT", "Choose --grant or --clear")
    if os.name != "posix":
        return {"status": "server_binding_needs_posix_gateway", "project_id": project_id,
                "configuration_written": False, "next_action": {
                    "code": "RUN_ON_REGISTERED_GATEWAY_HOST",
                    "instruction": "请让项目 Codex 在原 WSL 或 Linux Gateway 宿主登记服务器范围。",
                    "connection_config": str(connection_config), "grant": str(grant) if grant else None,
                    "clear": bool(clear), "expected_config_revision": expected_config_revision}}
    path = no_links(Path(connection_config))
    cfg = load_config(path)
    selected = select_project(cfg, project_id)
    result = {"project_id": project_id, "config_revision": cfg["_config_revision"],
              "server_read": describe(selected), "live_connection_checked": False}
    if grant is None and not clear:
        return {"status": "server_binding_current", **result}
    proposed, grant_sha = (read_grant(grant, project_id, _project_rows(cfg)) if grant else (None, None))
    if expected_config_revision is not None and expected_config_revision != cfg["_config_revision"]:
        fail("CONFIG_CHANGED", "Connection differs from the expected configuration revision")
    # This uses the same routing lock as the gateway and other local managers.
    with locked(cfg, "routing"):
        current = load_config(path)
        if current["_config_revision"] != cfg["_config_revision"]:
            fail("CONFIG_CHANGED", "Connection changed while acquiring its routing lock")
        selected = select_project(current, project_id)
        if selected.get("server_read") == proposed or proposed is None and "server_read" not in selected:
            return {"status": "server_binding_unchanged", **result}
        if grant:
            observed, current_grant_sha = read_grant(grant, project_id, _project_rows(current))
            if current_grant_sha != grant_sha or observed != proposed:
                fail("SERVER_GRANT_CHANGED", "The private grant changed before registration")
        candidate = _candidate(current, project_id, proposed)
        from paper_studio.security.policy import resolve_projects
        resolve_projects({**candidate, "_config_path": str(path)})
        before = path.read_bytes()
        if sha(before) != current["_config_revision"]:
            fail("CONFIG_CHANGED", "Connection changed before the server registration")
        after = encoded(candidate)
        from management import paper_deploy as dep
        records = no_links(Path(current["state_root"])) / "server-read-operations"
        records.mkdir(mode=0o700, parents=True, exist_ok=True)
        name = sha(encoded({"project_id": project_id, "before": sha(before), "after": sha(after)}))[:32]
        backup, receipt = records / (name + ".before"), records / (name + ".json")
        if backup.exists():
            if no_links(backup).read_bytes() != before:
                fail("SERVER_BACKUP_CHANGED", "The server registration backup differs")
        else:
            dep._private_write(backup, before)
        record = {"schema": "paper-studio.server-read-registration.v1", "project_id": project_id,
                  "action": "clear" if clear else "bind", "before_sha256": sha(before),
                  "after_sha256": sha(after), "grant_sha256": grant_sha,
                  "backup": str(backup), "status": "prepared"}
        atomic_json(receipt, record)
        try:
            if path.read_bytes() != before:
                fail("CONFIG_CHANGED", "Connection changed before the atomic registration write")
            dep._write(path, after, path.stat().st_mode & 0o777)
            verified = load_config(path)
            scoped = select_project(verified, project_id)
            if verified["_config_revision"] != sha(after) or scoped.get("server_read") != proposed:
                fail("SERVER_BINDING_READBACK_FAILED", "The server registration readback differs")
            record["status"] = "applied"
            atomic_json(receipt, record)
        except Exception:
            if path.read_bytes() == after:
                dep._write(path, before, path.stat().st_mode & 0o777)
            record["status"] = "failed"
            atomic_json(receipt, record)
            raise
    return {"status": "server_binding_cleared" if clear else "server_binding_registered",
            "project_id": project_id, "config_revision": verified["_config_revision"],
            "server_read": describe(scoped), "record": str(receipt),
            "live_connection_checked": False}
