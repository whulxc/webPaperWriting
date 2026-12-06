"""Project Codex registration persists explicit and uniquely verified main chats."""
from contextlib import contextmanager
from copy import deepcopy
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from management import paper_codex_sessions as manager
from management import paper_project as project
from paper_studio.codex_sessions.client import SessionError
from paper_studio.security.policy import StudioError, encoded, load_config, sha

APP = "11111111-1111-4111-8111-111111111111"
MAIN = "22222222-2222-4222-8222-222222222222"
OTHER = "33333333-3333-4333-8333-333333333333"


@pytest.fixture
def paper(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "user-config"))
    root = tmp_path / "study"
    root.mkdir()
    monkeypatch.setattr(project, "toolchain_status", lambda *a, **k: {})
    result = project.setup(project_root=str(root), project_id="study-a", state_root=str(tmp_path / "private"))
    return root, Path(result["connection"]["config_path"])


@pytest.fixture
def grant(tmp_path):
    value = {"schema": "paper-studio.codex-sessions.v1", "project_id": "study-a",
             "host": "windows-app", "app_project_id": APP, "cwd": r"C:\Projects\study",
             "codex_home": r"C:\CodexHome", "executable": r"C:\Tools\codex.exe",
             "host_python": r"C:\Tools\python.exe", "state_root": r"C:\Private\study",
             "chat_app_id": "registered_project_app", "allow_new": False}
    path = tmp_path / "session-grant.json"
    path.write_bytes(encoded(value))
    path.chmod(0o600)
    return path


def bind(paper, **kwargs):
    return manager.codex_bind(connection_config=str(paper[1]), project_id="study-a", **kwargs)


def directory(monkeypatch, rows):
    def listing(cfg):
        binding = cfg["codex_sessions"]
        return {"project_id": cfg["project_id"], "app_project_id": binding["app_project_id"],
                "observed_at": "2026-12-04T00:00:00Z",
                "threads": [{"thread_id": tid, "title": title, "cwd": binding["cwd"],
                             "status": {"type": "busy"}} for tid, title in rows]}
    monkeypatch.setattr(manager.service, "list_threads", listing)


def test_setup_grant_autoselects_and_restart_keeps_primary(tmp_path, grant, monkeypatch):
    directory(monkeypatch, [(OTHER, "analysis worker"), (MAIN, "study-Codex-v1")])
    root = tmp_path / "new-study"
    root.mkdir()
    monkeypatch.setattr(project, "toolchain_status", lambda *a, **k: {})
    result = project.setup(project_root=str(root), project_id="study-a",
                           state_root=str(tmp_path / "new-private"), codex_session_grant=str(grant))
    cfg = result["connection"]["config_path"]
    assert load_config(cfg)["codex_sessions"]["default_thread_id"] == MAIN
    assert result["codex_registration"]["selection"]["reason"] == "unique_primary_title"
    again = project.setup(project_root=str(root), project_id="study-a", state_root=str(tmp_path / "new-private"))
    assert again["connection"]["codex_sessions"]["primary"]["thread_id"] == MAIN
    assert manager.codex_status(connection_config=cfg, project_id="study-a")["primary"]["thread_id"] == MAIN


@pytest.mark.parametrize("rows", [[(MAIN, "only project task")],
                                  [(MAIN, "Main"), (OTHER, "worker")],
                                  [(MAIN, "study 主会话"), (OTHER, "worker")]])
def test_unique_scoped_candidate_is_persistent(paper, grant, monkeypatch, rows):
    directory(monkeypatch, rows)
    value = bind(paper, grant=str(grant), discover=True)
    assert value["primary"]["thread_id"] == MAIN and value["message_sent"] is False
    assert load_config(paper[1])["codex_sessions"]["default_thread_id"] == MAIN


@pytest.mark.parametrize("rows", [[], [(MAIN, "worker one"), (OTHER, "worker two")],
                                  [(MAIN, "one Main"), (OTHER, "two Main")]])
def test_no_main_or_ambiguous_directory_never_selects_recent(paper, grant, monkeypatch, rows):
    directory(monkeypatch, rows)
    value = bind(paper, grant=str(grant), discover=True)
    assert value["primary"]["configured"] is False
    assert value["selection"]["state"] in {"no_thread", "selection_required"}
    assert "default_thread_id" not in load_config(paper[1])["codex_sessions"]


def test_registered_primary_survives_new_candidates_and_busy_status(paper, grant, monkeypatch):
    directory(monkeypatch, [(MAIN, "single candidate")])
    bind(paper, grant=str(grant), discover=True)
    directory(monkeypatch, [(OTHER, "new Main"), (MAIN, "renamed busy task")])
    value = bind(paper, discover=True)
    assert value["primary"]["thread_id"] == MAIN
    assert value["selection"]["reason"] == "registered_primary"


def test_explicit_selection_switches_inside_same_project(paper, grant, monkeypatch):
    directory(monkeypatch, [(MAIN, "one"), (OTHER, "two")])
    initial = bind(paper, grant=str(grant), thread_id=MAIN)
    changed = bind(paper, title="two", expected_config_revision=initial["config_revision"])
    assert changed["primary"]["thread_id"] == OTHER
    with pytest.raises(StudioError):
        bind(paper, thread_id=MAIN, expected_config_revision=initial["config_revision"])
    assert load_config(paper[1])["codex_sessions"]["default_thread_id"] == OTHER


def test_same_title_requires_one_choice(paper, grant, monkeypatch):
    directory(monkeypatch, [(MAIN, "same"), (OTHER, "same")])
    bind(paper, grant=str(grant))
    result = bind(paper, title="same")
    assert result["status"] == "codex_primary_selection_pending"
    assert result["selection"]["state"] == "selection_required"
    assert not result["primary"]["configured"]


def test_missing_existing_primary_does_not_fall_back(paper, grant, monkeypatch):
    directory(monkeypatch, [(MAIN, "one")])
    bind(paper, grant=str(grant), discover=True)
    directory(monkeypatch, [(OTHER, "replacement Main")])
    value = bind(paper, discover=True)
    assert value["primary"]["thread_id"] == MAIN
    assert value["selection"]["state"] == "registered_primary_missing"


def test_host_can_be_registered_without_running_app(paper, grant, monkeypatch):
    monkeypatch.setattr(manager.service, "list_threads",
                        lambda cfg: (_ for _ in ()).throw(SessionError("APP_HOST_UNAVAILABLE", "offline")))
    value = bind(paper, grant=str(grant), discover=True)
    assert value["enabled"] and not value["primary"]["configured"]
    assert value["selection"]["state"] == "unavailable"
    assert manager.codex_status(connection_config=str(paper[1]), project_id="study-a")["enabled"]


@pytest.mark.parametrize("mutation", ["project", "app", "cwd"])
def test_cross_project_directory_cannot_change_config(paper, grant, monkeypatch, mutation):
    bind(paper, grant=str(grant))
    before = paper[1].read_bytes()
    data = {"project_id": "study-a", "app_project_id": APP,
            "threads": [{"thread_id": MAIN, "title": "Main", "cwd": r"C:\Projects\study"}]}
    if mutation == "project":
        data["project_id"] = "another"
    elif mutation == "app":
        data["app_project_id"] = OTHER
    else:
        data["threads"][0]["cwd"] = r"C:\Projects\another"
    monkeypatch.setattr(manager.service, "list_threads", lambda cfg: data)
    with pytest.raises(StudioError):
        bind(paper, discover=True)
    assert paper[1].read_bytes() == before


def test_public_material_is_not_a_private_grant(paper, grant):
    copy = paper[0] / "PaperWriting/reviews/host.json"
    copy.write_bytes(grant.read_bytes())
    before = paper[1].read_bytes()
    with pytest.raises(StudioError):
        bind(paper, grant=str(copy))
    assert paper[1].read_bytes() == before


def test_clear_preserves_other_project_settings(paper, grant):
    cfg = json.loads(paper[1].read_bytes())
    cfg["server_read"] = {"schema": "paper-studio.server-read.v1", "project_id": "study-a",
                          "ssh_host": "science", "roots": {"code": {"path": "/srv/study/code", "exclude": []}},
                          "scheduler": "slurm"}
    paper[1].write_bytes(encoded(cfg))
    bind(paper, grant=str(grant))
    result = bind(paper, clear=True)
    assert not result["enabled"]
    assert load_config(paper[1])["server_read"] == cfg["server_read"]


def profile(paper, tmp_path, monkeypatch):
    from paper_studio.binding import transaction as tx
    from paper_studio.binding.configuration import capture, dump_manifest
    cfg = load_config(paper[1])
    catalog = tmp_path / "catalog"
    catalog.mkdir()
    path = catalog / "study-a.json"
    path.write_bytes(dump_manifest(capture(cfg)))
    value = {"config_path": str(paper[1]), "project_catalog": str(catalog),
             "instance_id": cfg["instance_id"], "client_id": cfg["client_id"]}
    monkeypatch.setattr(tx, "load_profile", lambda p: deepcopy(value))
    return tmp_path / "profile.json", path


def test_profile_registers_effective_instance_and_survives_project_switch(paper, grant, tmp_path, monkeypatch):
    from paper_studio.binding.configuration import compose, load_manifest, capture
    directory(monkeypatch, [(MAIN, "Main")])
    prof, manifest = profile(paper, tmp_path, monkeypatch)
    manager.codex_bind(profile=str(prof), project_id="study-a", grant=str(grant), discover=True)
    cfg = load_config(paper[1])
    assert load_manifest(manifest)["project"]["codex_sessions"] == cfg["codex_sessions"]
    another = tmp_path / "another"
    another.mkdir()
    second = project.setup(project_root=str(another), project_id="study-b", state_root=str(tmp_path / "second-private"))
    next_cfg = load_config(second["connection"]["config_path"])
    switched = compose(cfg, capture(next_cfg))
    assert "codex_sessions" not in switched
    restored = compose(switched, load_manifest(manifest))
    assert restored["codex_sessions"]["default_thread_id"] == MAIN


@pytest.mark.parametrize("failed_write", [1, 2])
def test_interrupted_config_catalog_pair_recovers_same_authorized_write(paper, grant, tmp_path, monkeypatch, failed_write):
    from management import paper_deploy as dep
    from paper_studio.binding.configuration import load_manifest
    directory(monkeypatch, [(MAIN, "Main")])
    prof, manifest = profile(paper, tmp_path, monkeypatch)
    original = dep._write
    calls = []
    def interrupted(*args):
        calls.append(args)
        if len(calls) == failed_write:
            raise OSError("interrupted")
        return original(*args)
    monkeypatch.setattr(dep, "_write", interrupted)
    with pytest.raises(OSError):
        manager.codex_bind(profile=str(prof), project_id="study-a", grant=str(grant), discover=True)
    assert manager.codex_status(profile=str(prof), project_id="study-a")["status"] == "codex_binding_recovery_required"
    monkeypatch.setattr(dep, "_write", original)
    manager.codex_bind(profile=str(prof), project_id="study-a", grant=str(grant), discover=True)
    assert load_manifest(manifest)["project"]["codex_sessions"] == load_config(paper[1])["codex_sessions"]
    assert not (Path(load_config(paper[1])["state_root"]) / "codex-binding-operations/pending.json").exists()


def test_cli_and_windows_forwarding_use_normal_entry(paper, grant, capsys, monkeypatch):
    assert project.main(["codex-bind", "--connection-config", str(paper[1]),
                         "--project-id", "study-a", "--grant", str(grant)]) == 0
    assert json.loads(capsys.readouterr().out)["result"]["enabled"]
    assert project.main(["codex-status", "--connection-config", str(paper[1]), "--project-id", "study-a"]) == 0
    assert json.loads(capsys.readouterr().out)["result"]["primary"]["configured"] is False
    monkeypatch.setattr(project, "_windows_host", lambda: True)
    monkeypatch.setattr(project, "_wsl_inventory", lambda: ("wsl.exe", ["Science"]))
    monkeypatch.setattr(project, "_wsl_path", lambda *a: "/private/" + str(a[-1]).rsplit("/", 1)[-1])
    calls = []
    def run(args, **kwargs):
        calls.append(args)
        return SimpleNamespace(returncode=0, stdout=b"/opt/paper-project\n")
    monkeypatch.setattr(manager.subprocess, "run", run)
    assert manager.dispatch(["codex-status", "--connection-config=" + str(paper[1]),
                             "--project-id", "study-a", "--gateway-distribution=Science"]) == 0
    assert "--gateway-distribution=Science" not in calls[-1]
    assert any(v.startswith("--connection-config=/") for v in calls[-1])



def test_new_setup_explains_once_only_host_registration(tmp_path, monkeypatch):
    root = tmp_path / "offline-study"
    root.mkdir()
    monkeypatch.setattr(project, "toolchain_status", lambda *a, **k: {})
    result = project.setup(project_root=str(root), project_id="offline-study",
                           state_root=str(tmp_path / "offline-private"))
    step = result["codex_registration"]
    assert step["status"] == "codex_binding_not_configured"
    assert step["configuration_written"] is False and "一次" in step["instruction"]
    assert "codex_sessions" not in load_config(result["connection"]["config_path"])


def test_invalid_setup_grant_creates_no_materials(tmp_path, grant):
    value = json.loads(grant.read_bytes())
    value["project_id"] = "different"
    grant.write_bytes(encoded(value))
    root = tmp_path / "untouched"
    root.mkdir()
    with pytest.raises(StudioError):
        project.setup(project_root=str(root), project_id="study-a",
                      state_root=str(tmp_path / "untouched-private"), codex_session_grant=str(grant))
    assert not (root / "PaperWriting").exists()


def test_profile_rejects_inactive_project_and_other_instance(paper, grant, tmp_path, monkeypatch):
    from paper_studio.binding import transaction as tx
    prof, manifest = profile(paper, tmp_path, monkeypatch)
    before = paper[1].read_bytes(), manifest.read_bytes()
    with pytest.raises(StudioError) as inactive:
        manager.codex_bind(profile=str(prof), project_id="study-b", grant=str(grant))
    assert inactive.value.code == "CODEX_PROJECT_INACTIVE"
    original = tx.load_profile(str(prof))
    monkeypatch.setattr(tx, "load_profile", lambda path: {**original, "instance_id": "other"})
    with pytest.raises(StudioError) as mismatch:
        manager.codex_bind(profile=str(prof), project_id="study-a", grant=str(grant))
    assert mismatch.value.code == "CODEX_INSTANCE_MISMATCH"
    assert (paper[1].read_bytes(), manifest.read_bytes()) == before


def test_interrupted_registration_does_not_overwrite_external_changes(paper, grant, tmp_path, monkeypatch):
    from management import paper_deploy as dep
    directory(monkeypatch, [(MAIN, "Main")])
    prof, manifest = profile(paper, tmp_path, monkeypatch)
    original = dep._write
    monkeypatch.setattr(dep, "_write", lambda *a: (_ for _ in ()).throw(OSError("interrupted")))
    with pytest.raises(OSError):
        manager.codex_bind(profile=str(prof), project_id="study-a", grant=str(grant), discover=True)
    changed = json.loads(paper[1].read_bytes())
    changed["project_name"] = "external edit"
    paper[1].write_bytes(encoded(changed))
    after = paper[1].read_bytes(), manifest.read_bytes()
    monkeypatch.setattr(dep, "_write", original)
    with pytest.raises(StudioError) as conflict:
        manager.codex_bind(profile=str(prof), project_id="study-a", grant=str(grant), discover=True)
    assert conflict.value.code == "CODEX_BINDING_RECOVERY"
    assert (paper[1].read_bytes(), manifest.read_bytes()) == after


def test_windows_setup_carries_the_grant_to_the_original_host(tmp_path, grant, monkeypatch):
    monkeypatch.setattr(project, "_windows_host", lambda: True)
    monkeypatch.setattr(project, "_wsl_path", lambda *a: "/private/session-grant.json")
    monkeypatch.setattr(project, "_windows_gateway_preflight",
                        lambda *a, **k: {"gateway_distribution": "Science", "metadata_written": False,
                                        "next_action": {"command": ["wsl.exe", "--exec", "/opt/paper-project", "setup"]}})
    result = project.setup(project_root=str(tmp_path), project_id="study-a", codex_session_grant=str(grant))
    assert result["codex_binding"]["configuration_written"] is False
    assert result["next_action"]["command"][-2:] == ["--codex-session-grant", "/private/session-grant.json"]


def test_research_root_material_cannot_grant_access(paper, grant):
    material = paper[0] / "local-session-grant.json"
    material.write_bytes(grant.read_bytes())
    before = paper[1].read_bytes()
    with pytest.raises(StudioError):
        bind(paper, grant=str(material))
    assert paper[1].read_bytes() == before


def test_windows_setup_never_reads_another_distributions_grant(tmp_path, monkeypatch):
    monkeypatch.setattr(project, "_windows_host", lambda: True)
    monkeypatch.setattr(project, "_windows_gateway_preflight",
                        lambda *a, **k: {"gateway_distribution": "Science", "metadata_written": False,
                                        "next_action": {"command": ["wsl.exe", "--exec", "/opt/paper-project", "setup"]}})
    grant = r"\\wsl.localhost\Other\private\grant.json"
    with pytest.raises(StudioError) as mismatch:
        project.setup(project_root=str(tmp_path), project_id="study-a", codex_session_grant=grant)
    assert mismatch.value.code == "CODEX_GATEWAY_OWNER_MISMATCH"
    assert not (tmp_path / "PaperWriting").exists()


def test_desktop_policy_keeps_old_signed_binding_and_rotates_on_reenable(paper, grant, monkeypatch):
    directory(monkeypatch, [(MAIN, "main")])
    initial = bind(paper, grant=str(grant), thread_id=MAIN)
    path = paper[1]
    before = load_config(path)["codex_sessions"]
    enabled = bind(paper, desktop_queue="use_current_desktop_profile", expected_config_revision=initial["config_revision"])
    current = load_config(path)
    policy = current["codex_desktop_queue"]
    assert current["codex_sessions"] == before and policy["policy"] == "use_current_desktop_profile"
    again = bind(paper, desktop_queue="use_current_desktop_profile", expected_config_revision=enabled["config_revision"])
    assert again["config_revision"] == enabled["config_revision"]
    disabled = bind(paper, desktop_queue="off", expected_config_revision=again["config_revision"])
    assert "codex_desktop_queue" not in load_config(path)
    bind(paper, desktop_queue="use_current_desktop_profile", expected_config_revision=disabled["config_revision"])
    assert load_config(path)["codex_desktop_queue"]["generation"] != policy["generation"]


def test_new_binding_inherits_operator_choice_once(paper, grant, monkeypatch):
    from management import paper_codex_defaults as defaults
    monkeypatch.setattr(defaults, "enabled_for_new_bindings", lambda: True)
    installed = []
    monkeypatch.setattr(defaults, "register_recovery_task", lambda path, project: installed.append(project) or {"registered": True})
    directory(monkeypatch, [(MAIN, "main")])
    bound = bind(paper, grant=str(grant), thread_id=MAIN)
    assert bound["login_recovery"]["registered"] and installed == ["study-a"]
    disabled = bind(paper, desktop_queue="off", expected_config_revision=bound["config_revision"])
    assert "codex_desktop_queue" not in load_config(paper[1])
    assert bind(paper, discover=True)["config_revision"] == disabled["config_revision"]
    assert installed == ["study-a"]
