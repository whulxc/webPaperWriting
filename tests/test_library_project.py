"""Exercise the project-facing literature CLI with source transports under test."""
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from paper_studio.references import corpus, library_project, library_publish, library_sources, corpus_runtime
from paper_studio.bootstrap.workspace import _atomic


class Scenario:
    def __init__(self):
        self.raw = b"%PDF-1.4\noriginal source transport fixture\n"
        self.sha = hashlib.sha256(self.raw).hexdigest()
        self.collection = [{"key": "PARENT01", "version": 1, "data": {
            "itemType": "journalArticle", "title": "Synthetic computational method",
            "DOI": "10.1234/test", "collections": ["COLLECT1"]}}]
        self.files = [self.file("article-one")]
        self.collects = 0
        self.publish_fail = False
        self.source_fail = False
        self.interrupt = False
        self.published = []
        self.queries = 0

    def file(self, key):
        return {"id": key, "name": key + ".pdf", "mimeType": "application/pdf",
                "parents": ["references"], "trashed": False, "version": "1",
                "sha256Checksum": self.sha, "size": str(len(self.raw))}

    def collect(self, scope, binding, workdir):
        self.collects += 1
        if self.interrupt:
            raise KeyboardInterrupt()
        if self.source_fail:
            raise ValueError("Zotero source unavailable")
        z = {"schema": "zotero-native-snapshot.v1", "library": {"type": "user", "local_id": 0},
             "project_id": scope["project_id"], "project_revision": scope["project_revision"],
             "collection_parent_keys": {"COLLECT1": [row["key"] for row in self.collection]},
             "selected_items": deepcopy(self.collection)}
        d = {"schema": corpus.DRIVE_SCHEMA, "project_id": scope["project_id"],
             "project_revision": scope["project_revision"],
             "folders": [{"folder_id": "references", "pages": [
                 {"incompleteSearch": False, "files": deepcopy(self.files)}]}]}
        return z, d

    def publish(self, config, scope, version_dir, *, state_root, authorized):
        manifest = Path(version_dir) / "manifest.json"
        sha = hashlib.sha256(manifest.read_bytes()).hexdigest()
        value = json.loads(manifest.read_text())
        self.published.append(value["version"])
        if self.publish_fail:
            raise OSError("Test publication interrupted")
        return {"status": "synced", "sync_complete": True, "published_current": True,
                "project_id": scope["project_id"], "version": value["version"],
                "manifest_sha256": sha, "entry_url": "https://drive.google.com/file/d/test-entry/view",
                "entry_file_id": "test-entry", "bytes_readback_verified": True,
                "stable_version": value["version"], "stable_manifest_sha256": sha,
                "stable_entry_url": "https://drive.google.com/file/d/test-stable-entry/view",
                "stable_entry_file_id": "test-stable-entry",
                "chatgpt_read_verified": False}

    def query(self, bundle, question, *, cache_dir, output, evidence_k):
        self.queries += 1
        bundle = Path(bundle)
        rows = json.loads((bundle / "local/selected-fulltexts.json").read_text())
        index = json.loads((bundle / "chat/reading-index.json").read_text())
        row = rows[0]
        result = {"schema": "paper-studio.corpus-retrieval.v1", "question": question,
                  **{key: index[key] for key in ("project_id", "project_revision", "corpus_sha256")},
                  "network_requests": 0, "answer_model_requests": 0,
                  "evidence": [{"paper_id": row["paper_id"], "pdf_page": 1,
                                "source_sha256": row["sha256"], "excerpt_access": "locator_only",
                                "support_status": "retrieved_requires_verification"}], "issues": []}
        _atomic(Path(output), corpus.canonical(result) + b"\n", exclusive=True)
        return result


@pytest.fixture
def scenario(tmp_path, monkeypatch):
    project = tmp_path / "research-project"
    project.mkdir()
    (project / "methods").mkdir()
    state = tmp_path / "private-data"
    fake = Scenario()
    pdf = tmp_path / "original.pdf"
    pdf.write_bytes(fake.raw)
    pid = "paper-" + hashlib.sha256(b"drive:article-one").hexdigest()[:20]
    registry = tmp_path / "fulltext-registry.json"
    registry.write_text(json.dumps({"schema": "paper-studio.fulltext-registry.v1", "project_id": "test-project",
                                  "files": [{"paper_id": pid, "path": str(pdf), "sha256": fake.sha,
                                             "fulltext_verified": True, "legal_basis": "Original transport fixture",
                                             "share_excerpt": False}]}))
    monkeypatch.setattr(library_project, "_config_for", lambda binding: {
        "project_id": binding["scope"]["project_id"], "project_root": str(project), "state_root": str(state)})
    monkeypatch.setattr(library_sources, "collect_sources", fake.collect)
    monkeypatch.setattr(library_publish, "publish_library", fake.publish)
    monkeypatch.setattr(corpus_runtime, "query", fake.query)
    monkeypatch.chdir(project)
    assert corpus.main(["bind", "--project-id", "test-project", "--state-root", str(state),
                        "--connection-config", str(tmp_path / "project-config.json"),
                        "--zotero-collection", "COLLECT1", "--drive-folder", "references",
                        "--fulltext-registry", str(registry), "--publish"]) == 0
    return fake, project, state, pid


def invoke(capsys, args):
    capsys.readouterr()
    result = corpus.main(args)
    output = capsys.readouterr()
    return result, json.loads(output.out) if output.out else None, output.err


def catalog(result):
    return json.loads(Path(result["local_entry"]).with_name("catalog.json").read_text())


def test_normal_project_entry_refreshes_both_sources_and_reuses_unchanged(scenario, capsys):
    fake, project, state, _ = scenario
    code, first, _ = invoke(capsys, ["sync"])
    assert code == 0 and first["common_version"] == first["local_version"]
    assert first["observed_drive"] and first["observed_zotero"]
    old = Path(first["local_entry"]).read_bytes()
    code, second, _ = invoke(capsys, ["sync"])
    assert code == 0 and second["unchanged"]
    assert first["local_version"] == second["local_version"]
    assert Path(first["local_entry"]).read_bytes() == old and fake.collects == 2


def test_single_sided_addition_and_changed_item_keep_previous_catalogue(scenario, capsys):
    fake, project, state, _ = scenario
    _, first, _ = invoke(capsys, ["sync"])
    old = catalog(first)["papers"]
    original_bytes = Path(first["local_entry"]).read_bytes()
    # A new source with different bytes is an added article. The old source only changed title.
    item = fake.file("article-two")
    item["sha256Checksum"] = "b" * 64
    fake.files.append(item)
    fake.collection[0]["version"] = 2
    fake.collection[0]["data"]["title"] = "Metadata corrected at source"
    code, updated, _ = invoke(capsys, ["sync"])
    assert code == 0 and updated["added"]["papers"] == 1
    assert catalog(updated)["papers"][:len(old)] == old and updated["conflict_count"] == 1
    assert Path(first["local_entry"]).read_bytes() == original_bytes


def test_cloud_failure_retains_last_shared_and_retry_promotes_same_local_version(scenario, capsys):
    fake, _, _, _ = scenario
    _, first, _ = invoke(capsys, ["sync"])
    fake.files.append({**fake.file("article-two"), "sha256Checksum": "b" * 64})
    fake.publish_fail = True
    code, failed, _ = invoke(capsys, ["sync"])
    assert code == 1 and failed["status"] == "drive_error"
    assert failed["local_version"] != first["local_version"]
    assert failed["last_shared_version"] == first["local_version"] and failed["common_version"] is None
    fake.publish_fail = False
    code, retried, _ = invoke(capsys, ["sync"])
    assert code == 0 and retried["unchanged"]
    assert retried["local_version"] == failed["local_version"] == retried["common_version"]


def test_incomplete_publication_does_not_claim_a_common_new_version(scenario, capsys, monkeypatch):
    fake, _, _, _ = scenario
    _, first, _ = invoke(capsys, ["sync"])
    fake.files.append({**fake.file("article-two"), "sha256Checksum": "b" * 64})
    real_publish = fake.publish
    def unpromoted(*args, **kwargs):
        return {**real_publish(*args, **kwargs), "published_current": False}
    monkeypatch.setattr(library_publish, "publish_library", unpromoted)
    code, result, _ = invoke(capsys, ["sync"])
    assert code == 1 and result["common_version"] is None
    assert result["last_shared_version"] == first["local_version"]


def test_wrong_publication_identity_cannot_replace_shared_pointer(scenario, capsys, monkeypatch):
    fake, _, state, _ = scenario
    invoke(capsys, ["sync"])
    before = (state / "shared.json").read_bytes()
    fake.files.append({**fake.file("article-two"), "sha256Checksum": "b" * 64})
    real_publish = fake.publish
    def wrong(*args, **kwargs):
        return {**real_publish(*args, **kwargs), "project_id": "other-project"}
    monkeypatch.setattr(library_publish, "publish_library", wrong)
    code, _, error = invoke(capsys, ["sync"])
    assert code == 1 and "回执不匹配" in error
    assert (state / "shared.json").read_bytes() == before


def test_wrong_stable_navigation_cannot_mark_new_edition_common(scenario, capsys, monkeypatch):
    fake, _, state, _ = scenario
    _, first, _ = invoke(capsys, ["sync"])
    before = (state / "shared.json").read_bytes()
    fake.files.append({**fake.file("article-two"), "sha256Checksum": "b" * 64})
    real_publish = fake.publish
    def wrong_pointer(*args, **kwargs):
        return {**real_publish(*args, **kwargs), "stable_version": first["local_version"]}
    monkeypatch.setattr(library_publish, "publish_library", wrong_pointer)
    code, result, error = invoke(capsys, ["sync"])
    assert code == 1
    assert (state / "shared.json").read_bytes() == before
    _, status, _ = invoke(capsys, ["status"])
    assert status["last_shared_version"] == first["local_version"] and status["common_version"] is None


def test_one_source_unavailable_cannot_advance_local_or_shared_version(scenario, capsys):
    fake, _, state, _ = scenario
    _, first, _ = invoke(capsys, ["sync"])
    before = (state / "shared.json").read_bytes()
    fake.files.append({**fake.file("article-two"), "sha256Checksum": "b" * 64})
    fake.source_fail = True
    code, result, error = invoke(capsys, ["sync"])
    assert code == 1 and result is None and "unavailable" in error
    assert (state / "shared.json").read_bytes() == before
    _, status, _ = invoke(capsys, ["status"])
    assert status["local_version"] == first["local_version"] == status["common_version"]


def test_ask_refreshes_sources_and_uses_real_preparation_before_engine(scenario, capsys):
    fake, _, _, pid = scenario
    _, first, _ = invoke(capsys, ["sync"])
    fake.files.append({**fake.file("article-two"), "sha256Checksum": "b" * 64})
    code, result, _ = invoke(capsys, ["ask", "--question", "What should be recorded?", "--paper-id", pid])
    assert code == 0 and fake.collects == 2 and fake.queries == 1
    assert result["query_status"] == "evidence_found" and result["fulltext_count"] == 1
    assert result["local_version"] != first["local_version"] and result["common_version"] == result["local_version"]
    assert result["evidence"][0]["source_sha256"] == fake.sha and Path(result["receipt"]).is_file()


def test_registry_fulltext_change_prevents_query_and_reports_actual_gap(scenario, capsys):
    fake, _, state, pid = scenario
    binding = json.loads((state / "binding.json").read_text())
    registry = json.loads(Path(binding["fulltext_registry"]).read_text())
    Path(registry["files"][0]["path"]).write_bytes(b"changed fixture")
    code, result, _ = invoke(capsys, ["ask", "--question", "Check method", "--paper-id", pid])
    assert code == 1 and fake.queries == 0
    assert result["query_status"] == "no_verified_fulltext"
    assert any(issue["code"] == "FULLTEXT_CHANGED" for issue in result["issues"])


def test_status_from_nested_directory_locates_same_binding(scenario, capsys, monkeypatch):
    fake, project, _, _ = scenario
    _, first, _ = invoke(capsys, ["sync"])
    monkeypatch.chdir(project / "methods")
    code, result, _ = invoke(capsys, ["status"])
    assert code == 0 and result["knowledge_root"] == first["knowledge_root"]
    assert result["common_version"] == first["common_version"]


def test_binding_copy_into_another_project_is_rejected(scenario, tmp_path, capsys, monkeypatch):
    fake, project, _, _ = scenario
    other = tmp_path / "other"
    other.mkdir()
    (other / library_project.POINTER).write_bytes((project / library_project.POINTER).read_bytes())
    monkeypatch.chdir(other)
    code, result, error = invoke(capsys, ["sync"])
    assert code == 1 and result is None and "绑定不一致" in error
    assert fake.collects == 0


def test_nested_git_project_does_not_inherit_parent_library(scenario, capsys, monkeypatch):
    fake, project, _, _ = scenario
    nested = project / "methods"
    (nested / ".git").mkdir()
    monkeypatch.chdir(nested)
    code, result, error = invoke(capsys, ["sync"])
    assert code == 1 and result is None and "尚未绑定" in error
    assert fake.collects == 0


def test_follow_interruption_releases_operation_lock_and_next_sync_recovers(scenario, capsys, monkeypatch):
    fake, _, _, _ = scenario
    def interrupted_sleep(seconds):
        raise KeyboardInterrupt()
    monkeypatch.setattr(library_project.time, "sleep", interrupted_sleep)
    code, first, _ = invoke(capsys, ["follow", "--interval", "10"])
    assert code == 130 and first["common_version"]
    code, replay, _ = invoke(capsys, ["sync"])
    assert code == 0 and replay["unchanged"]


def test_new_python_session_can_discover_local_only_binding(tmp_path, monkeypatch, capsys):
    project, private = tmp_path / "project", tmp_path / "private"
    project.mkdir()
    (project / "nested").mkdir()
    monkeypatch.chdir(project)
    assert corpus.main(["bind", "--project-id", "session-study", "--state-root", str(private),
                        "--zotero-collection", "COLLECT1"]) == 0
    env = os.environ.copy()
    package = str(Path(corpus.__file__).resolve().parents[2])
    env["PYTHONPATH"] = package
    process = subprocess.run([sys.executable, "-m", "paper_studio.references.corpus", "status"],
                             cwd=project / "nested", env=env, capture_output=True, text=True, timeout=10)
    assert process.returncode == 0, process.stderr
    assert json.loads(process.stdout)["project_id"] == "session-study"
