"""Observe the registered connector's official catalog when an old Chat asks for status."""
from __future__ import annotations

import json
from pathlib import Path
import time

from paper_studio import __version__
from paper_studio.codex_sessions import service
from paper_studio.codex_sessions.client import RpcClient, SessionError, host_call
from paper_studio.security.policy import StudioError, atomic_json, locked, no_links, sha

TOOLS = ("paper_codex_threads", "paper_codex_send", "paper_codex_reply")
SOURCE = "codex_app_server.app/installed+app/read"
RUNTIME_SOURCE = SOURCE + "+mcpServerStatus/list"


def _row(cfg, status, source, tools=()):
    return {"project_id": cfg["project_id"], "status": status, "available_tools": list(tools),
            "observed_at": service.now(), "source": source}


def _matches(result, app_id):
    apps = result.get("apps") if isinstance(result, dict) else None
    if not isinstance(apps, list):
        raise SessionError("APP_DIRECTORY_INCOMPLETE", "The registered app directory could not be verified")
    return [app for app in apps if isinstance(app, dict) and app.get("id") == app_id]


def _read_tools(client, app_id):
    result = client.call("app/read", {"appIds": [app_id], "includeTools": True}, timeout=7)
    matches = _matches(result, app_id)
    if len(matches) != 1 or not isinstance(matches[0].get("toolSummaries"), list):
        raise SessionError("APP_DIRECTORY_INCOMPLETE", "The registered app directory could not be verified")
    entries = [item for item in matches[0]["toolSummaries"] if isinstance(item, dict)]
    enabled = {item.get("name") for item in entries if item.get("isEnabled") is True and not item.get("disabledReason")}
    disabled = {item.get("name") for item in entries if item.get("isEnabled") is False or item.get("disabledReason")}
    return enabled.intersection(TOOLS), disabled.intersection(TOOLS)


def _directory_client(binding):
    service._check_program(binding)
    return RpcClient(binding, catalog=True)


def _runtime_tools(client, app_id):
    # Mixed native/writing apps can have a different summary and callable catalog.
    # Only an exact connector_id on the original authenticated bridge is evidence.
    result = client.call("mcpServerStatus/list", {"detail": "toolsAndAuthOnly", "limit": 50}, timeout=15)
    bridges = [v for v in result.get("data", []) if isinstance(v, dict) and v.get("name") == "codex_apps"]
    if len(bridges) != 1 or bridges[0].get("toolsError") or not isinstance(bridges[0].get("tools"), dict):
        raise SessionError("APP_DIRECTORY_INCOMPLETE", "The authenticated tool directory is incomplete")
    names = set()
    for qualified, tool in bridges[0]["tools"].items():
        meta = tool.get("_meta") if isinstance(tool, dict) else None
        if isinstance(meta, dict) and meta.get("connector_id") == app_id and isinstance(qualified, str):
            names.add(qualified.rsplit(".", 1)[-1])
    return names.intersection(TOOLS)


def refresh_host(cfg):
    """Only the registered host runs this operation. These RPCs read App metadata."""
    binding = service._binding(cfg)
    app_id = binding.get("chat_app_id")
    if not app_id:
        return _row(cfg, "not_configured", "project_binding")
    if not service._uses_local_host(binding):
        raise SessionError("APP_HOST_MISMATCH", "Use the registered native App host for the connector directory")
    with _directory_client(binding) as client:
        result = client.call("app/installed", {"forceRefresh": True}, timeout=8)
        matches = _matches(result, app_id)
        if len(matches) != 1 or not all(matches[0].get(key) is True for key in ("enabled", "callable")):
            return _row(cfg, "app_unavailable", SOURCE)
        enabled, disabled = _read_tools(client, app_id)
        source, detail_error = SOURCE, None
        if len(enabled) != len(TOOLS):
            try:
                enabled |= _runtime_tools(client, app_id) - disabled
                source = RUNTIME_SOURCE
            except SessionError as error:
                # A secondary discovery failure preserves the scoped observation.
                detail_error = error.code
    names = [name for name in TOOLS if name in enabled and name not in disabled]
    row = _row(cfg, "catalog_ready" if len(names) == len(TOOLS) else "tools_pending", source, names)
    if detail_error:
        row["detail_error"] = detail_error
    return row


def _project(cfg):
    from paper_studio.capabilities import admitted_tool_names
    binding = cfg.get("codex_sessions") or {}
    if not binding.get("chat_app_id"):
        return _row(cfg, "not_configured", "project_binding")
    if not set(TOOLS) <= admitted_tool_names(cfg):
        return _row(cfg, "tools_restricted", "project_binding")
    # Rotating either binding, executable, revision or release invalidates the
    # cached observation. Only this digest and a small metadata row go to disk.
    identity = sha(json.dumps([cfg["project_id"], cfg["_config_revision"], __version__, binding],
                              sort_keys=True, separators=(",", ":")).encode())
    try:
        with locked(cfg, "codex-tool-catalog"):
            path = no_links(Path(cfg["state_root"]) / "codex-tool-catalog.json")
            if path.is_file() and path.stat().st_size <= 8192:
                try:
                    cached = json.loads(path.read_bytes())
                    row = cached["observation"]
                    expiry = 180 if row["status"] == "catalog_ready" else 15
                    if (cached.get("identity") == identity and row["project_id"] == cfg["project_id"]
                            and 0 <= time.time() - cached["checked_at"] < expiry):
                        return row
                except (KeyError, TypeError, ValueError):
                    pass
            try:
                row = refresh_host(cfg) if service._uses_local_host(binding) else host_call(binding, "catalog", {})
                if row["project_id"] != cfg["project_id"] or row["source"] not in {SOURCE, RUNTIME_SOURCE}:
                    raise SessionError("APP_DIRECTORY_MISMATCH", "The catalog response has another identity")
            except (SessionError, OSError, TypeError, ValueError, KeyError) as error:
                row = _row(cfg, "app_unavailable", "registered_host")
                row["error_code"] = error.code if isinstance(error, SessionError) else "APP_DIRECTORY_UNAVAILABLE"
            atomic_json(path, {"identity": identity, "checked_at": time.time(), "observation": row})
            return row
    except (OSError, StudioError):
        return _row(cfg, "app_unavailable", "project_state")


def for_instance(cfg, status):
    rows = [] if status.get("binding", {}).get("state") == "unbound" else [
        _project(project) for project in [cfg, *cfg.get("_projects", [])]
    ]
    return {"projects": rows, "scope": "registered_app_directory",
            "chat_action": "Rediscover the same app's tools in this Chat. Use the callable paper_codex_send "
                           "only for the author's request and retain its request_id through the reply."}
