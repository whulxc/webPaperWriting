"""Project catalog discovery for the existing zero-argument Chat status tool."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from unittest.mock import Mock

import pytest

from paper_studio.codex_sessions import catalog, service
from paper_studio.codex_sessions.client import SessionError
from paper_studio.gateway.main import Gateway
from paper_studio.security.policy import StudioError


def project(tmp_path, name="fixture"):
    return {"project_id": name, "state_root": str(tmp_path / name), "_config_revision": "a"*64,
            "codex_sessions": {"project_id": name, "chat_app_id": "asdk_app_fixture"}}


def listing(names, app="asdk_app_fixture"):
    return {"apps": [{"id": app, "toolSummaries": [{"name": n, "isEnabled": True} for n in names]}]}


def runtime_catalog(names, app="asdk_app_fixture"):
    return {"data": [{"name": "codex_apps", "tools": {
        "fixture." + n: {"_meta": {"connector_id": app}} for n in names}}]}


def install(*apps):
    return {"apps": [{"id": name, "enabled": True, "callable": True} for name in apps]}


def rpc(monkeypatch, responses):
    client = Mock()
    client.call.side_effect = responses
    monkeypatch.setattr(service, "_binding", lambda cfg: cfg["codex_sessions"])
    monkeypatch.setattr(service, "_on_windows", lambda: True)
    monkeypatch.setattr(catalog, "_directory_client", lambda _: nullcontext(client))
    return client


def test_old_catalog_refetches_by_identity_and_only_reads_metadata(monkeypatch, tmp_path):
    other_names = listing(catalog.TOOLS, "other")["apps"]
    missing = listing(["paper_codex_threads"])
    missing["apps"].extend(other_names)
    client = rpc(monkeypatch, [install("other", "asdk_app_fixture"), missing, runtime_catalog(catalog.TOOLS)])
    row = catalog.refresh_host(project(tmp_path))
    assert row["available_tools"] == list(catalog.TOOLS) and row["status"] == "catalog_ready"
    assert row["source"] == catalog.RUNTIME_SOURCE and row["observed_at"]
    calls = [entry.args for entry in client.call.call_args_list]
    assert calls == [("app/installed", {"forceRefresh": True}),
                     ("app/read", {"appIds": ["asdk_app_fixture"], "includeTools": True}),
                     ("mcpServerStatus/list", {"detail": "toolsAndAuthOnly", "limit": 50})]


@pytest.mark.parametrize("value", [install("other"), {"apps": [{"id": "asdk_app_fixture", "enabled": True,
                                                                 "callable": False}]},
                                    install("asdk_app_fixture", "asdk_app_fixture")])
def test_no_mistaken_identity_or_permissions(monkeypatch, tmp_path, value):
    client = rpc(monkeypatch, [value])
    row = catalog.refresh_host(project(tmp_path))
    assert row["status"] == "app_unavailable" and row["available_tools"] == []
    assert client.call.call_count == 1


def test_missing_tool_stays_pending_after_catalog_refresh(monkeypatch, tmp_path):
    available = listing(["paper_codex_threads", "paper_codex_reply", "unrelated"])
    rpc(monkeypatch, [install("asdk_app_fixture"), available, runtime_catalog(catalog.TOOLS, "other")])
    row = catalog.refresh_host(project(tmp_path))
    assert row["status"] == "tools_pending"
    assert row["available_tools"] == ["paper_codex_threads", "paper_codex_reply"]


def test_cache_cross_process_lock_revision_and_project_scope(monkeypatch, tmp_path):
    a, b = project(tmp_path, "a"), project(tmp_path, "b")
    def receive(binding, operation, args):
        assert (operation, args) == ("catalog", {})
        return catalog._row(binding, "catalog_ready", catalog.SOURCE, catalog.TOOLS)
    host = Mock(side_effect=receive)
    monkeypatch.setattr(service, "_on_windows", lambda: False)
    monkeypatch.setattr(catalog, "host_call", host)
    with ThreadPoolExecutor(max_workers=5) as pool:
        rows = list(pool.map(catalog._project, [a]*5))
    assert all(row == rows[0] for row in rows) and host.call_count == 1
    state = catalog.for_instance({**a, "_projects": [b]}, {"binding": {"state": "bound"}})
    assert [row["project_id"] for row in state["projects"]] == ["a", "b"] and host.call_count == 2
    a["_config_revision"] = "b"*64
    catalog._project(a)
    assert host.call_count == 3
    a["codex_sessions"]["chat_app_id"] = "asdk_app_changed"
    catalog._project(a)
    assert host.call_count == 4


def test_unbound_restricted_and_unavailable(monkeypatch, tmp_path):
    cfg = project(tmp_path)
    host = Mock(side_effect=SessionError("APP_HOST_UNAVAILABLE", "offline"))
    monkeypatch.setattr(service, "_on_windows", lambda: False)
    monkeypatch.setattr(catalog, "host_call", host)
    assert catalog.for_instance(cfg, {"binding": {"state": "unbound"}})["projects"] == []
    assert catalog._project({**cfg, "codex_sessions": {}})["status"] == "not_configured"
    assert catalog._project({**cfg, "admitted_tools": ["paper_codex_reply"]})["status"] == "tools_restricted"
    host.assert_not_called()
    a = catalog._project(cfg)
    assert a["status"] == "app_unavailable" and a["error_code"] == "APP_HOST_UNAVAILABLE"
    assert a["available_tools"] == []
    assert catalog._project(cfg) == a and host.call_count == 1


def test_legacy_status_no_args_rejects_mid_refresh_rebinding(monkeypatch, tmp_path):
    cfg = project(tmp_path)
    g = Gateway(None)
    monkeypatch.setattr(g, "cfg", lambda: cfg.copy())
    monkeypatch.setattr(g, "_call_locked", lambda cfg, name, args: {"binding": {"state": "bound"}})
    def racing(cfg0, value):
        cfg["_config_revision"] = "changed"
        return {"projects": []}
    monkeypatch.setattr(catalog, "for_instance", racing)
    with pytest.raises(StudioError) as error:
        g.call("paper_runtime_status", {})
    assert error.value.code == "CONFIG_CHANGED"
    monkeypatch.setattr(catalog, "for_instance", lambda *_: {"projects": []})
    assert g.call("paper_runtime_status", {})["codex_tool_catalog"]["projects"] == []


def test_existing_project_context_teaches_recovery_even_with_old_chat_instructions(monkeypatch, tmp_path):
    cfg = project(tmp_path)
    gateway = Gateway(None)
    monkeypatch.setattr(gateway, "cfg", lambda: cfg)
    monkeypatch.setattr(gateway, "_call_locked", lambda cfg, name, args: {"project_id": args["project_id"]})
    info = gateway.call("paper_project_context", {"project_id": "fixture"})["codex_sessions"]
    assert info["catalog_recovery"] == {"tool": "paper_runtime_status", "arguments": {},
        "projects_field": "codex_tool_catalog.projects", "project_id": "fixture"}
    assert "让本工程的 Codex 帮我查一下" in info["guidance"]
    assert info["send"] == "paper_codex_send" and info["reply"] == "paper_codex_reply"


def test_disabled_tool_cannot_be_reported_ready_from_runtime(monkeypatch, tmp_path):
    listing_row = listing(catalog.TOOLS)
    listing_row["apps"][0]["toolSummaries"][1]["isEnabled"] = False
    rpc(monkeypatch, [install("asdk_app_fixture"), listing_row, runtime_catalog(catalog.TOOLS)])
    row = catalog.refresh_host(project(tmp_path))
    assert row["status"] == "tools_pending" and "paper_codex_send" not in row["available_tools"]


def test_runtime_directory_timeout_keeps_exact_app_observation(monkeypatch, tmp_path):
    rpc(monkeypatch, [install("asdk_app_fixture"), listing(["paper_codex_threads"]),
                      SessionError("APP_REQUEST_UNCERTAIN", "directory temporarily unavailable")])
    row = catalog.refresh_host(project(tmp_path))
    assert row["status"] == "tools_pending" and row["available_tools"] == ["paper_codex_threads"]
    assert row["detail_error"] == "APP_REQUEST_UNCERTAIN"
