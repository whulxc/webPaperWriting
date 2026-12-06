"""Gateway entry points for a project-bound live SSH reader."""
import json
from pathlib import Path

import pytest

from management.paper_project import setup, change_binding
from paper_studio.gateway.main import Gateway
from paper_studio.research import server_surface, server_transport, server_worker
from paper_studio.security.policy import StudioError, load_config, resolve_projects


@pytest.fixture
def connected(tmp_path, monkeypatch):
    source, remote = tmp_path / "local", tmp_path / "remote"
    source.mkdir()
    remote.mkdir()
    (remote / "训练 log.txt").write_text("科研 progress 12345\n", encoding="utf-8")
    (remote / "matrix.dat").write_bytes(bytes(range(64)))
    (remote / "holdout").mkdir()
    result = setup(project_root=str(source), project_id="test-reader", state_root=str(tmp_path / "private"))
    cfg = Path(result["connection"]["config_path"])
    change_binding(cfg, "bound", operation_id="bind-test-reader", authorized=True)
    raw = json.loads(cfg.read_text())
    raw["server_read"] = {"schema": "paper-studio.server-read.v1", "project_id": raw["project_id"],
                          "ssh_host": "only-on-host", "roots": {"work": {"path": str(remote), "exclude": ["holdout"]}},
                          "scheduler": "none"}
    cfg.write_text(json.dumps(raw))
    def query(cfg, request):
        scope = server_surface.server_binding.validate(cfg["server_read"], cfg["project_id"])
        request = server_surface.server_binding.validate_request(request, scope)
        result = server_worker.execute(server_surface.server_binding.worker_binding(scope), request)
        if not result["ok"]:
            error = result["error"]
            raise StudioError(error["code"], error["message"])
        return {**result, "live": True, "cached": False}
    monkeypatch.setattr(server_transport, "query", query)
    gateway = Gateway(cfg)
    monkeypatch.setattr(gateway, "plugin", lambda cfg, name, args: {"project_id": cfg["project_id"],
                            "project_literature": {}, "continuation": {}})
    return cfg, gateway


def invoke(pair, name, **args):
    cfg, gateway = pair
    loaded = load_config(cfg)
    query = {"project_id": loaded["project_id"], "expected_config_revision": loaded["_config_revision"], **args}
    return gateway.call(name, query)


def read(pair, *paths, **kwargs):
    return invoke(pair, "paper_read_files", items=[{"path": p} for p in paths], **kwargs)["native_result"]["items"]


def test_discovery_and_directory_through_paper_tool(connected):
    context = invoke(connected, "paper_project_context")
    cap = invoke(connected, "paper_capabilities")
    assert context["server_read"] == cap["server_read"] == read(connected, "@server")[0]["output"]
    assert context["server_read"]["roots"]["work"]["path"].endswith("/remote")
    assert "only-on-host" not in json.dumps(context)
    result = read(connected, "@server/list/work?pattern=*.txt", "@server/stat/work/matrix.dat")
    assert result[0]["output"]["entries"][0]["name"] == "训练 log.txt"
    assert result[1]["output"]["bytes"] == 64
    assert result[1]["output"]["observed_at"] and not result[1]["output"]["cached"]


def test_page_with_revision_and_changed_file(connected):
    path = "@server/text/work/%E8%AE%AD%E7%BB%83%20log.txt"
    first = read(connected, path + "?limit=8")[0]["output"]
    resume = path + "?offset=" + str(first["next_offset"]) + "&revision=" + first["revision"]
    second = read(connected, resume)[0]["output"]
    assert first["text"] + second["text"] == "科研 progress 12345\n"
    remote = Path(invoke(connected, "paper_capabilities")["server_read"]["roots"]["work"]["path"])
    (remote / "训练 log.txt").write_text("next epoch\n", encoding="utf-8")
    with pytest.raises(StudioError, match="changed"):
        read(connected, resume)


@pytest.mark.parametrize("path", ["@server/text/unknown/a", "@server/text/work/%2E%2E/else",
                                  "@server/list/work/holdout", "@server/stat/work/a%2Fb",
                                  "@server/job/1?command=who", "@server/list/work?offset=1&offset=2"])
def test_invalid_or_outside_project(connected, path):
    with pytest.raises(StudioError):
        read(connected, path)


def test_binary_and_drive_delivery(connected):
    raw = read(connected, "@server/bytes/work/matrix.dat?offset=4&limit=8")[0]["output"]
    assert raw["chunk_bytes"] == 8 and raw["base64"]
    cfg = connected[0]
    conf = json.loads(cfg.read_text())
    conf["chat_file_delivery"] = "drive_links_only"
    cfg.write_text(json.dumps(conf))
    assert read(connected, "@server/stat/work/matrix.dat")[0]["output"]["bytes"] == 64
    with pytest.raises(StudioError) as error:
        read(connected, "@server/bytes/work/matrix.dat?limit=16")
    assert error.value.code == "CHAT_FILE_DELIVERY_DISABLED"


def test_unbound_and_cross_project(connected, tmp_path):
    cfg = json.loads(connected[0].read_text())
    roots = tmp_path / "second"
    roots.mkdir()
    cfg["projects"] = [{"project_id": "second", "project_root": str(roots), "artifact_root": str(tmp_path/"art2"),
                       "state_root": str(tmp_path/"state2"), "native_project":"second",
                       "native_artifact_project":"second-art", "writable_roots":[], "readonly_roots":[]}]
    assert "server_read" not in resolve_projects(cfg)["_projects"][0]
    del cfg["projects"]
    del cfg["server_read"]
    connected[0].write_text(json.dumps(cfg))
    assert read(connected, "@server")[0]["output"] == {"enabled": False}
    with pytest.raises(StudioError) as exc:
        read(connected, "@server/list/work")
    assert exc.value.code == "SERVER_NOT_CONFIGURED"


def test_readonly_and_config_revision(connected):
    cfg, gateway = connected
    with pytest.raises(StudioError) as error:
        gateway.call("paper_read_files", {"project_id":"test-reader", "expected_config_revision":"a"*64,
                                          "items":[{"path":"@server/jobs"}]})
    assert error.value.code == "CONFIG_CHANGED"
    with pytest.raises(StudioError) as error:
        invoke(connected, "paper_edit_files", changes=[{"kind":"create","path":"@server/work/edit","text":"x"}])
    assert error.value.code == "WRITE_DENIED"
