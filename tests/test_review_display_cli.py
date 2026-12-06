"""The public Windows review command uses the original POSIX connection."""
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from management import paper_review_display_cli as cli


@pytest.fixture
def config(tmp_path):
    path = tmp_path / "connection.json"
    path.write_text(json.dumps({"project_id": "study", "project_root": "/srv/projects/study"}))
    return path


def test_posix_keeps_the_original_entry(monkeypatch):
    monkeypatch.setattr(cli.paper_project, "_windows_host", lambda: False)
    monkeypatch.setattr(cli, "review_main", lambda args: (args, 7))
    assert cli.main(["--help"]) == (["--help"], 7)


@pytest.mark.parametrize("root", [r"E:\\project", "/", "/srv/../other", "//srv/project"])
def test_windows_material_metadata_never_launches_wsl(config, monkeypatch, root):
    config.write_text(json.dumps({"project_id": "study", "project_root": root}))
    monkeypatch.setattr(cli.paper_project, "_windows_host", lambda: True)
    monkeypatch.setattr(cli.paper_project, "_wsl_inventory", lambda: pytest.fail("invalid metadata reached WSL"))
    assert cli.main(["--config", str(config), "--project-id", "study"]) == 2


def test_wrong_project_never_launches_wsl(config, monkeypatch):
    monkeypatch.setattr(cli.paper_project, "_windows_host", lambda: True)
    monkeypatch.setattr(cli.paper_project, "_wsl_inventory", lambda: pytest.fail("wrong project reached WSL"))
    assert cli.main(["--config", str(config), "--project-id", "another"]) == 2


def test_multiple_hosts_require_a_registered_selection(config, monkeypatch):
    monkeypatch.setattr(cli.paper_project, "_windows_host", lambda: True)
    monkeypatch.setattr(cli.paper_project, "_wsl_inventory", lambda: ("wsl.exe", ["Science", "Other"]))
    assert cli.main(["--config", str(config), "--project-id", "study"]) == 2


def test_unc_path_selects_its_owner():
    assert cli._distribution(r"\\wsl.localhost\Science\srv\connection.json", None, ["Science", "Other"]) == "Science"
    with pytest.raises(ValueError):
        cli._distribution(r"\\wsl$\Science\srv\connection.json", "Other", ["Science", "Other"])


@pytest.mark.parametrize("exit_code", [0, 9])
def test_windows_maps_only_the_configuration_and_preserves_exit_code(config, monkeypatch, exit_code):
    monkeypatch.setattr(cli.paper_project, "_windows_host", lambda: True)
    monkeypatch.setattr(cli.paper_project, "_wsl_inventory", lambda: ("wsl.exe", ["Science"]))
    monkeypatch.setattr(cli.paper_project, "_wsl_path", lambda *args: "/mapped/private/connection.json")
    calls = []
    def run(args, **kwargs):
        calls.append(args)
        if "command -v paper-review-display" in args:
            return SimpleNamespace(returncode=0, stdout=b"/opt/venv/bin/paper-review-display\n")
        return SimpleNamespace(returncode=exit_code)
    monkeypatch.setattr(cli.subprocess, "run", run)
    status = cli.main(["--config", str(config), "--project-id", "study",
                       "--asset", "reviews/report one.pdf", "--prepare-only"])
    assert status == exit_code
    assert calls[-1] == ["wsl.exe", "--distribution", "Science", "--exec", "/opt/venv/bin/paper-review-display",
                         "--config", "/mapped/private/connection.json", "--project-id", "study",
                         "--asset", "reviews/report one.pdf", "--prepare-only"]


def test_unc_private_config_is_opened_only_by_its_posix_host(monkeypatch):
    monkeypatch.setattr(cli.paper_project, "_windows_host", lambda: True)
    monkeypatch.setattr(cli.paper_project, "_wsl_inventory", lambda: ("wsl.exe", ["Science", "Other"]))
    monkeypatch.setattr(cli, "_configuration", lambda *args: pytest.fail("Windows must not read a private UNC config"))
    calls = []
    def run(args, **kwargs):
        calls.append(args)
        if "command -v paper-review-display" in args:
            return SimpleNamespace(returncode=0, stdout=b"/opt/venv/bin/paper-review-display\n")
        return SimpleNamespace(returncode=0)
    monkeypatch.setattr(cli.subprocess, "run", run)
    config = r"\\wsl.localhost\Science\srv\private\connection.json"
    assert cli.main(["--config", config, "--project-id", "study", "--asset", "reviews/report.pdf", "--prepare-only"]) == 0
    assert calls[-1][2] == "Science"
    assert calls[-1][calls[-1].index("--config") + 1] == "/srv/private/connection.json"


def test_unc_path_traversal_is_rejected():
    with pytest.raises(ValueError):
        cli._unc_configuration(r"\\wsl.localhost\Science\srv\..\private\connection.json")
