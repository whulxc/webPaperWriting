"""Research opt-in must preserve paper boundaries and existing author data."""
from pathlib import Path
import json

import pytest

from management import paper_project as project
from management import paper_research_project as research
from paper_studio.binding.lifecycle import guard_request
from paper_studio.research.config import validate_config
from paper_studio.security.policy import StudioError, load_config, sha


@pytest.fixture
def study(tmp_path):
    root = tmp_path / "study"
    root.mkdir()
    (root / "methods").mkdir()
    (root / "methods/model.py").write_text("print('source')\n")
    (root / "data").mkdir()
    (root / "data/observations.csv").write_text("value\n3\n")
    return root, tmp_path / "private"


def setup(study, **kwargs):
    root, private = study
    return research.research_setup(project_root=str(root), project_id="research-one",
                                   state_root=str(private), **kwargs)


def test_standalone_root_needs_no_paper_workspace_and_has_explicit_default_scopes(study):
    root, _ = study
    result = setup(study)
    cfg = load_config(result["config_path"])
    assert result["status"] == "research_setup_prepared"
    assert cfg["admission_profile"] == "research-project.v1"
    assert cfg["project_root"] == str(root)
    assert cfg["research_project"]["root"] == str(root)
    assert cfg["research_project"]["writable_roots"] == ["research-analysis"]
    assert "data" in cfg["research_project"]["readonly_roots"]
    assert cfg["writable_roots"] == []
    assert "recipes" not in cfg["research_project"]
    assert cfg["binding_lifecycle"]["state"] == "unbound"
    assert not (root / "PaperWriting").exists()
    assert not any(Path(path).exists() for path in cfg["credentials"].values())
    assert result["online_verified"] is False
    assert "expected_config_revision" in result["chat_prompt"]
    assert "research-analysis/literature/CURRENT.json" in result["chat_prompt"]


def test_repeat_standalone_setup_preserves_files_and_config_bytes(study):
    root, _ = study
    first = setup(study)
    path = Path(first["config_path"])
    before = path.read_bytes()
    second = setup(study)
    assert second["status"] == "research_setup_unchanged"
    assert second["private_draft_created"] is False
    assert path.read_bytes() == before
    assert (root / "data/observations.csv").read_text() == "value\n3\n"


@pytest.fixture
def paper(study, monkeypatch):
    root, private = study
    monkeypatch.setattr(project, "toolchain_status", lambda *args: {})
    result = project.setup(project_root=str(root), project_id="research-one",
                           state_root=str(private / "paper"))
    return root, Path(result["connection"]["config_path"])


def test_existing_paper_setup_does_not_grant_root_access(paper):
    root, path = paper
    before = path.read_bytes()
    project.setup(project_root=str(root), project_id="research-one",
                  connection_config=str(path))
    assert path.read_bytes() == before
    assert "research_project" not in load_config(path)


def test_existing_config_needs_explicit_authorization_and_current_revision(paper):
    root, path = paper
    before = path.read_bytes()
    cfg = load_config(path)
    with pytest.raises(StudioError) as error:
        research.research_setup(project_root=str(root), project_id="research-one",
                                connection_config=str(path))
    assert error.value.code == "AUTHORIZATION_REQUIRED"
    with pytest.raises(StudioError) as error:
        research.research_setup(project_root=str(root), project_id="research-one",
                                connection_config=str(path), authorized=True,
                                expected_config_revision="0" * 64)
    assert error.value.code == "CONFIG_CHANGED"
    assert path.read_bytes() == before
    result = research.research_setup(project_root=str(root), project_id="research-one",
                                    connection_config=str(path), authorized=True,
                                    expected_config_revision=cfg["_config_revision"])
    after = load_config(path)
    assert result["status"] == "research_authorization_updated"
    assert after["project_root"] == cfg["project_root"]
    assert after["writable_roots"] == cfg["writable_roots"]
    assert after["research_project"]["paper_roots"] == ["PaperWriting", "PaperWrite"]
    assert after["binding_lifecycle"] == cfg["binding_lifecycle"]
    assert after["_config_revision"] != cfg["_config_revision"]
    assert json.loads(Path(result["record"]).read_bytes())["status"] == "applied"


def test_enabling_research_invalidates_old_bound_session_revision(paper):
    root, path = paper
    project.change_binding(path, "bound", operation_id="bind-for-analysis", authorized=True)
    before = load_config(path)
    research.research_setup(project_root=str(root), project_id="research-one",
                            connection_config=str(path), authorized=True,
                            expected_config_revision=before["_config_revision"])
    after = load_config(path)
    with pytest.raises(StudioError) as error:
        guard_request(after, "paper_edit_files",
                      {"expected_config_revision": before["_config_revision"]})
    assert error.value.code == "CONFIG_CHANGED"


def test_selected_paper_is_protected_from_research_writes(paper):
    root, path = paper
    before = path.read_bytes()
    with pytest.raises(StudioError) as error:
        research.research_setup(project_root=str(root), project_id="research-one",
                                connection_config=str(path), authorized=True,
                                writable_roots=["PaperWriting/manuscript"],
                                expected_config_revision=load_config(path)["_config_revision"])
    assert error.value.code == "CONFIG_INVALID"
    assert path.read_bytes() == before


def test_existing_config_cannot_retarget_another_project_root_or_identity(paper, tmp_path):
    root, path = paper
    unrelated = tmp_path / "unrelated"
    unrelated.mkdir()
    for project_id, selected in [("another-project", root), ("research-one", unrelated)]:
        with pytest.raises(StudioError) as error:
            research.research_setup(project_root=str(selected), project_id=project_id,
                                    connection_config=str(path), authorized=True,
                                    expected_config_revision=load_config(path)["_config_revision"])
        assert error.value.code == "PROJECT_DENIED"


def test_local_recipe_registration_pins_current_script_and_requires_reregistration(study):
    root, _ = study
    script = root / "methods/model.py"
    first = setup(study, recipes=["model=methods/model.py"])
    path = Path(first["config_path"])
    cfg = load_config(path)
    assert cfg["research_project"]["recipes"]["model"]["sha256"] == sha(script.read_bytes())
    script.write_text("print('updated method')\n")
    assert cfg["research_project"]["recipes"]["model"]["sha256"] != sha(script.read_bytes())
    result = setup(study, recipes=["model=methods/model.py"], authorized=True,
                   expected_config_revision=cfg["_config_revision"])
    assert result["status"] == "research_authorization_updated"
    assert load_config(path)["research_project"]["recipes"]["model"]["sha256"] == sha(script.read_bytes())


def test_private_state_inside_research_root_is_refused_without_new_config(study):
    root, _ = study
    with pytest.raises(StudioError) as error:
        research.research_setup(project_root=str(root), project_id="research-one",
                                state_root=str(root / "private"))
    assert error.value.code == "PRIVATE_STATE_OVERLAP"
    assert not (root / "private").exists()


def test_changed_config_cannot_overlap_private_credential_root(study):
    root, _ = study
    result = setup(study)
    cfg = load_config(result["config_path"])
    cfg["credentials"]["reader"] = str(root / "reader-token")
    with pytest.raises(StudioError) as error:
        validate_config(cfg)
    assert error.value.code == "CONFIG_INVALID"


def test_busy_connection_preserves_original_config(paper, monkeypatch):
    root, path = paper
    before = path.read_bytes()
    def busy(cfg):
        raise StudioError("BINDING_BUSY", "synthetic running build")
    monkeypatch.setattr(project, "_idle", busy)
    with pytest.raises(StudioError) as error:
        research.research_setup(project_root=str(root), project_id="research-one",
                                connection_config=str(path), authorized=True,
                                expected_config_revision=load_config(path)["_config_revision"])
    assert error.value.code == "BINDING_BUSY"
    assert path.read_bytes() == before


def test_failed_registration_readback_rolls_back_config(paper, monkeypatch):
    root, path = paper
    original = path.read_bytes()
    real_load = research.load_config
    count = 0
    def fail_readback(config):
        nonlocal count
        count += 1
        if count == 3:
            raise RuntimeError("synthetic readback failure")
        return real_load(config)
    monkeypatch.setattr(research, "load_config", fail_readback)
    with pytest.raises(RuntimeError, match="synthetic readback"):
        research.research_setup(project_root=str(root), project_id="research-one",
                                connection_config=str(path), authorized=True,
                                expected_config_revision=load_config(path)["_config_revision"])
    assert path.read_bytes() == original


def test_cli_returns_research_root_and_does_not_create_paper(study, capsys):
    root, private = study
    code = project.main(["research-setup", "--project-root", str(root),
                         "--project-id", "research-one", "--state-root", str(private)])
    reply = json.loads(capsys.readouterr().out)
    assert code == 0
    assert reply["ok"] and reply["result"]["research_project"]["root"] == str(root)
    assert not (root / "PaperWriting").exists()


def test_read_only_setup_cannot_write_and_preserves_restricted_admission(paper):
    root, path = paper
    raw = json.loads(path.read_bytes())
    raw["admitted_tools"] = ["paper_read_files", "paper_runtime_status", "paper_capabilities"]
    path.write_text(json.dumps(raw))
    original = load_config(path)
    research.research_setup(project_root=str(root), project_id="research-one",
                            connection_config=str(path), authorized=True, read_only=True,
                            expected_config_revision=original["_config_revision"])
    current = load_config(path)
    assert current["research_project"]["writable_roots"] == []
    assert current["admitted_tools"] == original["admitted_tools"]


def test_explicit_tool_admission_only_adds_selected_research_tools(paper):
    root, path = paper
    raw = json.loads(path.read_bytes())
    raw["admitted_tools"] = ["paper_read_files"]
    path.write_text(json.dumps(raw))
    original = load_config(path)
    research.research_setup(project_root=str(root), project_id="research-one",
                            connection_config=str(path), authorized=True, read_only=True,
                            admit_tools=["research_read"],
                            expected_config_revision=original["_config_revision"])
    current = load_config(path)
    assert current["admitted_tools"] == ["paper_read_files", "research_read"]
    before = path.read_bytes()
    with pytest.raises(StudioError) as error:
        research.research_setup(project_root=str(root), project_id="research-one",
                                connection_config=str(path), authorized=True,
                                admit_tools=["paper_edit_files"],
                                expected_config_revision=current["_config_revision"])
    assert error.value.code == "INVALID_ARGUMENT"
    assert path.read_bytes() == before


def test_standalone_bind_uses_local_lifecycle_without_native_accounts(study):
    first = setup(study)
    path = Path(first["config_path"])
    result = project.change_binding(path, "bound", operation_id="local-bind", authorized=True)
    current = load_config(path)
    assert result["binding"]["state"] == "bound"
    assert not any(Path(value).exists() for value in current["credentials"].values())
    assert not (study[0] / "PaperWriting").exists()


def test_research_active_job_guard_blocks_plain_binding_change(study, monkeypatch):
    first = setup(study)
    path = Path(first["config_path"])
    from paper_studio.research import jobs
    def busy(cfg):
        raise StudioError("RESEARCH_BUSY", "Synthetic active research job")
    monkeypatch.setattr(jobs, "guard_idle", busy)
    before = path.read_bytes()
    with pytest.raises(StudioError) as error:
        project.change_binding(path, "bound", operation_id="busy-bind", authorized=True)
    assert error.value.code == "RESEARCH_BUSY"
    assert path.read_bytes() == before


def test_windows_preflight_returns_before_any_private_or_paper_writes(study, monkeypatch):
    root, private = study
    monkeypatch.setattr(project, "_windows_host", lambda: True)
    monkeypatch.setattr(project, "_wsl_inventory", lambda: (None, []))
    result = setup(study)
    assert result["status"] == "research_gateway_host_preflight"
    assert result["metadata_written"] is False
    assert result["next_action"]["code"] == "SELECT_POSIX_GATEWAY_HOST"
    assert not private.exists()
    assert not (root / "PaperWriting").exists()


def test_windows_preflight_requires_distribution_when_multiple_are_installed(study, monkeypatch):
    root, private = study
    monkeypatch.setattr(project, "_windows_host", lambda: True)
    monkeypatch.setattr(project, "_wsl_inventory", lambda: ("wsl.exe", ["Ubuntu", "Research"]))
    result = setup(study)
    assert result["next_action"]["code"] == "SELECT_WSL_DISTRIBUTION"
    assert result["next_action"]["choices"] == ["Ubuntu", "Research"]
    assert not private.exists()


def test_windows_preflight_maps_paths_and_preserves_request_options(paper, monkeypatch):
    root, config = paper
    monkeypatch.setattr(project, "_windows_host", lambda: True)
    monkeypatch.setattr(project, "_wsl_inventory", lambda: ("wsl.exe", ["Ubuntu"]))
    monkeypatch.setattr(project, "_wsl_path", lambda exe, distro, path: "/mapped/" + Path(path).name)
    before = config.read_bytes()
    result = research.research_setup(
        project_root=str(root), project_id="research-one", connection_config=str(config),
        connection_name="科研工程 John's 名称", writable_roots=["analysis-output"],
        readonly_roots=["raw"], recipes=["method=methods/model.py"], authorized=True,
        expected_config_revision="a" * 64, admit_tools=["research_read"],
        gateway_distribution="Ubuntu", gateway_executable="/opt/app/bin/paper-project")
    action = result["next_action"]
    assert action["code"] == "RUN_RESEARCH_SETUP_ON_GATEWAY_HOST"
    args = action["command"]
    assert args[:5] == ["wsl.exe", "--distribution", "Ubuntu", "--exec", "/opt/app/bin/paper-project"]
    assert args[5] == "research-setup"
    assert args[args.index("--project-root") + 1] == "/mapped/study"
    assert args[args.index("--connection-config") + 1] == "/mapped/connection.json"
    assert args[args.index("--connection-name") + 1] == "科研工程 John's 名称"
    assert args[args.index("--writable-root") + 1] == "analysis-output"
    assert args[args.index("--readonly-root") + 1] == "raw"
    assert args[args.index("--recipe") + 1] == "method=methods/model.py"
    assert args[args.index("--admit-tool") + 1] == "research_read"
    assert args[args.index("--expected-config-revision") + 1] == "a" * 64
    assert "--authorized" in args
    assert "John''s" in action["command_powershell"]
    assert config.read_bytes() == before


def test_windows_connection_with_windows_paths_gets_host_review_before_write(study, tmp_path, monkeypatch):
    root, private = study
    config = tmp_path / "old-windows-connection.json"
    original = json.dumps({"project_root": "E:\\research\\PaperWriting",
                           "state_root": "E:\\private\\state", "artifact_root": "E:\\artifacts"})
    config.write_text(original)
    monkeypatch.setattr(project, "_windows_host", lambda: True)
    monkeypatch.setattr(project, "_wsl_inventory", lambda: ("wsl.exe", ["Ubuntu"]))
    monkeypatch.setattr(project, "_wsl_path", lambda exe, distro, path: "/mapped/" + Path(path).name)
    result = research.research_setup(
        project_root=str(root), project_id="research-one", connection_config=str(config),
        read_only=True, gateway_executable="/opt/app/bin/paper-project")
    assert result["next_action"]["code"] == "EXISTING_CONNECTION_HOST_REVIEW"
    assert "--read-only" in result["next_action"]["research_setup_after_review"]
    assert config.read_text() == original
    assert not private.exists()
