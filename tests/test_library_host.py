"""Project literature host dispatch preserves persisted paths and literal arguments."""
import json
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import pytest

from paper_studio.references import library_host as host


@pytest.mark.parametrize("prefix", [r"\\wsl$\Ubuntu", r"\\wsl.localhost\Ubuntu"])
def test_unc_aliases_identify_same_distribution(prefix):
    assert host._distro(prefix + r"\home\user\project") == "Ubuntu"


def test_all_path_arguments_are_translated_and_question_is_literal():
    question = 'What about $(echo private) and "quoted terms"?'
    result = host._translate(
        ["ask", "--project-root", r"\\wsl$\Ubuntu\home\user\study",
         "--question", question, "--state-root=" + r"E:\Research Data\private",
         "--additions", r"..\new cards.json", "--paper-id", "paper-id"],
        r"E:\Studies\study", "Ubuntu")
    assert result == [
        "ask", "--project-root", "/home/user/study", "--question", question,
        "--state-root=/mnt/e/Research Data/private", "--additions", "/mnt/e/Studies/new cards.json",
        "--paper-id", "paper-id"]


def test_conflicting_distribution_is_rejected():
    with pytest.raises(ValueError, match="不同"):
        host._distribution(["Ubuntu", "Debian"])


def test_one_installed_distribution_can_resolve_old_binding(monkeypatch):
    monkeypatch.setattr(host.shutil, "which", lambda _: "wsl.exe")
    monkeypatch.setattr(host.subprocess, "run", lambda *a, **k: SimpleNamespace(
        returncode=0, stdout="Ubuntu\r\n".encode("utf-16-le")))
    assert host._distribution([]) == "Ubuntu"


def test_multiple_legacy_distributions_require_project_identity(monkeypatch):
    monkeypatch.setattr(host.shutil, "which", lambda _: "wsl.exe")
    monkeypatch.setattr(host.subprocess, "run", lambda *a, **k: SimpleNamespace(
        returncode=0, stdout="Ubuntu\r\nDebian\r\n".encode("utf-16-le")))
    with pytest.raises(ValueError, match="实际发行版"):
        host._distribution([])


def test_windows_dispatch_uses_argv_worker_and_preserves_exit_code(monkeypatch):
    monkeypatch.setattr(host, "_windows_host", lambda: True)
    monkeypatch.setattr(host, "_context", lambda args, cwd: {
        "owner": "posix", "directory": cwd, "distributions": ["Ubuntu"]})
    monkeypatch.setattr(host.shutil, "which", lambda _: "wsl.exe")
    calls = []
    def run(command, **kwargs):
        calls.append((command, kwargs))
        return SimpleNamespace(returncode=7)
    monkeypatch.setattr(host.subprocess, "run", run)
    question = '中文 spaces && $(leave-this-literal)'
    assert host.dispatch(["ask", "--question", question]) == 7
    command, options = calls[0]
    assert command[0:3] == ["wsl.exe", "--distribution", "Ubuntu"]
    assert json.loads(command[-1]) == ["ask", "--question", question]
    assert options == {"check": False} and "shell" not in options


def test_windows_owned_binding_stays_on_native_windows(monkeypatch):
    monkeypatch.setattr(host, "_windows_host", lambda: True)
    monkeypatch.setattr(host, "_context", lambda args, cwd: {"owner": "windows"})
    assert host.dispatch(["sync"]) is None


def test_posix_receives_actionable_windows_owner_message(monkeypatch, capsys):
    monkeypatch.setattr(host, "_windows_host", lambda: False)
    monkeypatch.setattr(host, "_context", lambda args, cwd: {
        "owner": "windows", "directory": "/mnt/e/study"})
    assert host.dispatch(["sync"]) == 1
    assert "Windows" in capsys.readouterr().err


def test_worker_marker_prevents_recursive_dispatch(monkeypatch):
    monkeypatch.setenv("PAPER_LITERATURE_HOST_WORKER", "1")
    monkeypatch.setattr(host, "_context", lambda *a: pytest.fail("worker must stay on selected host"))
    assert host.dispatch(["sync"]) is None


def test_other_commands_are_unaffected(monkeypatch):
    monkeypatch.setattr(host, "_context", lambda *a: pytest.fail("unrelated command must stay native"))
    assert host.dispatch(["query", "--question", "test"]) is None
    assert host.dispatch(["engine-status"]) is None


def test_e_drive_context_uses_persisted_wsl_owner_and_original_binding(monkeypatch, tmp_path):
    monkeypatch.setattr(host, "_windows_host", lambda: True)
    pointer = {"owner_host": "posix", "wsl_distribution": "Ubuntu", "state_root": "/mnt/e/private"}
    monkeypatch.setattr(host, "_find_pointer", lambda start: (tmp_path, pointer))
    monkeypatch.setattr(host, "_metadata", lambda path: {"project_root": "/mnt/e/study"})
    monkeypatch.setenv("PAPER_LITERATURE_WSL_DISTRIBUTION", "Ubuntu")
    result = host._context(["sync"], r"E:\study")
    assert result["owner"] == "posix" and "Ubuntu" in result["distributions"]


def test_owner_field_conflicting_with_persisted_root_is_rejected(monkeypatch, tmp_path):
    monkeypatch.setattr(host, "_windows_host", lambda: True)
    pointer = {"owner_host": "windows", "state_root": "E:\\private"}
    monkeypatch.setattr(host, "_find_pointer", lambda start: (tmp_path, pointer))
    monkeypatch.setattr(host, "_metadata", lambda path: {"project_root": "/home/user/study"})
    with pytest.raises(ValueError, match="不一致"):
        host._context(["sync"], r"E:\study")


def test_path_to_other_distribution_does_not_cross_ownership():
    with pytest.raises(ValueError):
        host._translate(["sync", "--state-root", r"\\wsl$\Debian\home\user"], r"E:\study", "Ubuntu")


def test_wsl_mounted_drive_metadata_is_read_through_native_windows_volume(monkeypatch):
    monkeypatch.setattr(host, "_windows_host", lambda: True)
    assert host._native_path("/mnt/e/Research Data/private", "Ubuntu") == "E:\\Research Data\\private"
    assert host._native_path("/home/user/private", "Ubuntu") == r"\\wsl.localhost\Ubuntu\home\user\private"


def test_pointer_in_paired_review_directory_is_discovered_from_project_root(tmp_path):
    paper = tmp_path / "PaperWriting"
    reviews = paper / "review-materials"
    reviews.mkdir(parents=True)
    (paper / "PROJECT.yaml").write_text(json.dumps({"logical_paths": {"reviews": "review-materials"}}))
    pointer = {"schema": "paper-studio.project-literature.v1", "owner_host": "posix",
               "project_root": "/home/user/study", "state_root": "/mnt/e/private",
               "wsl_distribution": "Ubuntu", "project_id": "study"}
    (reviews / ".paper-literature.json").write_text(json.dumps(pointer))
    directory, actual = host._find_pointer(tmp_path)
    assert directory == tmp_path and actual == pointer


def test_worker_source_checkout_can_import_sibling_management_and_yaml(tmp_path):
    root = tmp_path / "source"
    module_root = root / "paper-studio"
    reference = module_root / "paper_studio" / "references"
    reference.mkdir(parents=True)
    for directory in (module_root / "paper_studio", reference):
        (directory / "__init__.py").write_text("")
    management = root / "management"
    management.mkdir()
    (management / "__init__.py").write_text("MARKER='verified-sibling'\n")
    (reference / "corpus.py").write_text(
        "import json,management,yaml\n"
        "def main(arguments):\n"
        "    print(json.dumps({'management':management.MARKER,'yaml':bool(yaml.__version__),'args':arguments}))\n"
        "    return 0\n")
    process = subprocess.run([sys.executable, "-I", "-X", "utf8", "-B", "-c", host.WORKER,
                              str(module_root), json.dumps(["status", "--project-root", "/literal project"])],
                             cwd=tmp_path, capture_output=True, text=True, env=os.environ.copy(), timeout=20)
    assert process.returncode == 0, process.stderr
    result = json.loads(process.stdout)
    assert result["management"] == "verified-sibling" and result["yaml"] is True
    assert result["args"] == ["status", "--project-root", "/literal project"]
