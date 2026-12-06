"""Private scope registration through the normal project CLI."""
from contextlib import contextmanager
from copy import deepcopy
import json
from pathlib import Path

import pytest

from management import paper_project as project
from management import paper_server_read as manager
from paper_studio.security.policy import StudioError, encoded, load_config, sha


@pytest.fixture
def paper(tmp_path, monkeypatch):
    root = tmp_path / "study"
    root.mkdir()
    private = tmp_path / "private"
    monkeypatch.setattr(project, "toolchain_status", lambda *args: {})
    result = project.setup(project_root=str(root), project_id="study-a", state_root=str(private))
    cfg = Path(result["connection"]["config_path"])
    return root, cfg


@pytest.fixture
def grant(tmp_path):
    p = tmp_path / "authorization.json"
    p.write_bytes(encoded({"schema": "paper-studio.server-read.v1", "project_id": "study-a",
                          "ssh_host": "science-alias", "scheduler": "slurm",
                          "roots": {"code": {"path": "/srv/projects/study-a", "exclude": ["sealed"]}}}))
    p.chmod(0o600)
    return p


def bind(paper, **kwargs):
    return manager.server_bind(connection_config=str(paper[1]), project_id="study-a", **kwargs)


def test_bind_show_repeat_and_clear_keep_config_and_workflow(paper, grant):
    _, path = paper
    before = path.read_bytes()
    show = bind(paper)
    assert show["server_read"] == {"enabled": False} and path.read_bytes() == before
    applied = bind(paper, grant=str(grant), expected_config_revision=sha(before))
    cfg = load_config(path)
    assert applied["status"] == "server_binding_registered"
    assert applied["server_read"]["tool"] == "paper_read_files"
    assert cfg["server_read"]["ssh_host"] == "science-alias"
    assert json.loads(before)["binding_lifecycle"] == cfg["binding_lifecycle"]
    assert json.loads(Path(applied["record"]).read_bytes())["status"] == "applied"
    after = path.read_bytes()
    assert bind(paper, grant=str(grant))["status"] == "server_binding_unchanged"
    assert path.read_bytes() == after
    removed = bind(paper, clear=True, expected_config_revision=sha(after))
    assert removed["status"] == "server_binding_cleared"
    assert "server_read" not in load_config(path)
    assert bind(paper, clear=True)["status"] == "server_binding_unchanged"


def test_wrong_identity_and_stale_revision_cannot_change_config(paper, grant):
    before = paper[1].read_bytes()
    with pytest.raises(StudioError) as wrong:
        manager.server_bind(connection_config=str(paper[1]), project_id="study-b", grant=str(grant))
    assert wrong.value.code == "PROJECT_DENIED"
    with pytest.raises(StudioError) as stale:
        bind(paper, grant=str(grant), expected_config_revision="0" * 64)
    assert stale.value.code == "CONFIG_CHANGED" and paper[1].read_bytes() == before


@pytest.mark.parametrize("location", ["grant", "ssh_config", "control_root"])
def test_chat_material_cannot_be_used_as_permission_source(paper, grant, location):
    root, cfg = paper
    outside = json.loads(grant.read_bytes())
    if location == "grant":
        material = root / "PaperWriting/reviews/server-grant.json"
        material.write_bytes(grant.read_bytes())
        selected = material
    else:
        material = root / "PaperWriting/reviews/host-settings"
        if location == "control_root":
            material.mkdir()
        else:
            material.write_text("Host anything\n")
        outside[location] = str(material)
        grant.write_bytes(encoded(outside))
        selected = grant
    before = cfg.read_bytes()
    with pytest.raises(StudioError) as caught:
        bind(paper, grant=str(selected))
    assert caught.value.code == "SERVER_GRANT_NOT_PRIVATE" and cfg.read_bytes() == before


def test_private_source_symlinks_and_duplicate_keys_are_rejected(paper, grant, tmp_path):
    linked = tmp_path / "linked.json"
    linked.symlink_to(grant)
    with pytest.raises(StudioError):
        bind(paper, grant=str(linked))
    grant.write_text('{"project_id":"study-a","project_id":"study-b"}')
    with pytest.raises(StudioError) as duplicate:
        bind(paper, grant=str(grant))
    assert duplicate.value.code == "SERVER_GRANT_INVALID"


def test_config_change_while_acquiring_lock_is_preserved(paper, grant, monkeypatch):
    path = paper[1]
    modified = json.loads(path.read_bytes())
    modified["project_name"] = "external edit"
    changed = encoded(modified)
    @contextmanager
    def racing(*args):
        path.write_bytes(changed)
        yield
    monkeypatch.setattr(manager, "locked", racing)
    with pytest.raises(StudioError) as caught:
        bind(paper, grant=str(grant))
    assert caught.value.code == "CONFIG_CHANGED" and path.read_bytes() == changed


def test_failure_after_atomic_write_restores_own_change(paper, grant, monkeypatch):
    from management import paper_deploy
    original = paper_deploy._write
    calls = []
    before = paper[1].read_bytes()
    def fail_once(path, raw, mode):
        original(path, raw, mode)
        calls.append(True)
        if len(calls) == 1:
            raise RuntimeError("injected interrupted write")
    monkeypatch.setattr(paper_deploy, "_write", fail_once)
    with pytest.raises(RuntimeError):
        bind(paper, grant=str(grant))
    assert paper[1].read_bytes() == before
    assert bind(paper, grant=str(grant))["status"] == "server_binding_registered"


def test_second_project_binding_never_inherits_or_changes_first(paper, grant, tmp_path):
    _, path = paper
    first = json.loads(path.read_bytes())
    first.pop("binding_lifecycle")
    other_root = tmp_path / "other"
    other_root.mkdir()
    fields = {"project_id", "project_root", "artifact_root", "state_root", "native_project",
              "native_artifact_project", "writable_roots", "readonly_roots"}
    extra = {key: deepcopy(first[key]) for key in fields}
    extra.update(project_id="study-b", project_root=str(other_root),
                 artifact_root=str(tmp_path / "other-builds"), state_root=str(tmp_path / "other-private"),
                 native_project="agent:study-b:paper", native_artifact_project="agent:study-b:artifacts")
    first["projects"] = [extra]
    path.write_bytes(encoded(first))
    bind(paper, grant=str(grant))
    applied = json.loads(path.read_bytes())
    assert applied["projects"] == [extra]
    assert manager.server_bind(connection_config=str(path), project_id="study-b")["server_read"] == {"enabled": False}
    value = json.loads(grant.read_bytes())
    value["project_id"] = "study-b"
    value["roots"]["code"]["path"] = "/srv/projects/study-b"
    grant.write_bytes(encoded(value))
    old_main = applied["server_read"]
    manager.server_bind(connection_config=str(path), project_id="study-b", grant=str(grant))
    result = json.loads(path.read_bytes())
    assert result["server_read"] == old_main and result["projects"][0]["server_read"]["project_id"] == "study-b"


def test_setup_registers_private_grant_and_repeat_preserves_it(paper, grant):
    root, path = paper
    first = project.setup(project_root=str(root), project_id="study-a", connection_config=str(path),
                          server_grant=str(grant))
    assert first["connection"]["server_read"]["enabled"]
    before = path.read_bytes()
    second = project.setup(project_root=str(root), project_id="study-a", connection_config=str(path))
    assert second["connection"]["server_read"]["enabled"] and path.read_bytes() == before


def test_setup_invalid_grant_fails_before_creating_materials(tmp_path, grant):
    root = tmp_path / "unprepared"
    root.mkdir()
    bad = json.loads(grant.read_bytes())
    bad["project_id"] = "another"
    grant.write_bytes(encoded(bad))
    with pytest.raises(StudioError):
        project.setup(project_root=str(root), project_id="study-a", state_root=str(tmp_path / "private"),
                      server_grant=str(grant))
    assert not (root / "PaperWriting").exists()


def test_cli_server_bind_uses_normal_parser(paper, grant, capsys):
    args = ["server-bind", "--connection-config", str(paper[1]), "--project-id", "study-a"]
    assert project.main([*args, "--grant", str(grant)]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["ok"] and result["result"]["server_read"]["enabled"]
    assert project.main(args) == 0
    assert json.loads(capsys.readouterr().out)["result"]["status"] == "server_binding_current"


def test_windows_setup_explains_the_posix_registration_step(tmp_path, grant, monkeypatch):
    monkeypatch.setattr(project, "_windows_host", lambda: True)
    monkeypatch.setattr(project, "_windows_gateway_preflight", lambda *a, **k: {"metadata_written": False})
    result = project.setup(project_root=str(tmp_path), project_id="study-a", server_grant=str(grant))
    assert result["metadata_written"] is False
    assert result["server_binding"]["status"] == "pending_registered_gateway_host"
    assert result["server_binding"]["configuration_written"] is False
