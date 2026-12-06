"""Ordinary project context exposes only the current local project's checked knowledge."""
from copy import deepcopy
import json
import os
from pathlib import Path

import pytest

from paper_studio.bootstrap.workspace import _atomic
from paper_studio.gateway.main import Gateway
from paper_studio.provider.main import dispatch
from paper_studio.references import corpus, library_context, library_store
from paper_studio.security.policy import StudioError, sha


@pytest.fixture
def study(tmp_path):
    root = tmp_path / "PaperWriting"
    root.mkdir()
    cfg = {"project_id": "paper-p", "project_root": str(root),
           "state_root": str(tmp_path / "private"), "artifact_root": str(tmp_path / "artifacts"),
           "writable_roots": ["draft", "reviews"], "readonly_roots": ["references", "materials"],
           "admission_profile": "paper-editor.v3", "_config_revision": "a" * 64,
           "target_index": {"enabled": True, "ingest_roots": ["draft"], "seed_members": {}},
           "limits": {"max_files": 40}}
    contract = {"schema": "paper-editor.project.v1", "project_id": "paper-p",
                "paper_writing_root": str(root), "original_project_root": str(tmp_path),
                "logical_paths": {"references": "references", "reviews": "reviews"},
                "readonly_scopes": ["PROJECT.yaml", "references", "materials"],
                "writable_scopes": ["draft", "reviews"]}
    (root / "PROJECT.yaml").write_text(json.dumps(contract))
    (root / "HANDOFF.md").write_text("Existing project handoff.")
    marker = {"schema": "paper-studio.project-literature.v1", "project_id": "paper-p",
              "project_root": str(tmp_path), "state_root": "/private/do-not-open",
              "owner_host": "posix"}
    (root / ".paper-literature.json").write_text(json.dumps(marker))
    scope = {"schema": corpus.SCOPE_SCHEMA, "project_id": "paper-p", "project_revision": "library",
             "zotero_collection_keys": [], "drive_folder_ids": ["literature-source"]}
    listing = {"schema": corpus.DRIVE_SCHEMA, "folders": [{"folder_id": "literature-source", "pages": [
        {"incompleteSearch": False, "files": [{"id": "one", "name": "Public article.pdf", "version": "1",
             "mimeType": "application/pdf", "parents": ["literature-source"], "trashed": False,
             "sha256Checksum": "b" * 64}]}]}]}
    knowledge = root / "references/knowledge"
    result = library_store.refresh_library(knowledge, scope, drive_listing=listing)
    return {"root": root, "cfg": cfg, "contract": contract, "scope": scope,
            "listing": listing, "knowledge": knowledge, "result": result}


def gateway(cfg, **args):
    return Gateway(None)._call_locked(cfg, "paper_project_context", {"project_id": cfg["project_id"], **args})


def corrupt_manifest(study, change):
    root = study["knowledge"]
    pointer = json.loads((root / "CURRENT.json").read_text())
    path = root / "versions" / pointer["version"] / "manifest.json"
    value = json.loads(path.read_text())
    change(value)
    raw = corpus.canonical(value) + b"\n"
    path.write_bytes(raw)
    pointer["manifest_sha256"] = sha(raw)
    (root / "CURRENT.json").write_bytes(corpus.canonical(pointer) + b"\n")


def test_both_indexed_context_routes_return_same_checked_local_knowledge(study, monkeypatch):
    def no_scan(*a, **k):
        pytest.fail("Knowledge navigation cannot enumerate the project")
    monkeypatch.setattr(os, "walk", no_scan)
    monkeypatch.setattr(os, "scandir", no_scan)
    from_gateway = gateway(study["cfg"])
    from_provider = dispatch(study["cfg"], "paper_project_context", {"project_id": "paper-p"})
    guide = from_gateway["project_literature"]
    assert guide == from_provider["project_literature"]
    assert guide["status"] == "ready" and guide["version"] == study["result"]["version"]
    assert guide["current_path"] == "references/knowledge/CURRENT.json"
    assert not Path(guide["current_path"]).is_absolute() and ".." not in Path(guide["current_path"]).parts
    assert guide["entry"]["path"].endswith("/START_HERE.md") and guide["cards"]["path"].endswith("/cards.jsonl")
    assert guide["gaps"]["path"].endswith("/GAPS.md") and guide["catalog"]["path"].endswith("/catalog.json")
    assert "/private" not in json.dumps(guide) and "state_root" not in json.dumps(guide)
    assert len(json.dumps(guide, ensure_ascii=False).encode()) < 4000


def test_default_and_evidence_context_routes_share_literature_navigation(study):
    cfg = {**study["cfg"], "target_index": {"enabled": False}, "legacy_provider_only": True}
    local = gateway(cfg)
    provider = dispatch(cfg, "paper_project_context", {"project_id": "paper-p", "view": "evidence"})
    assert local["project_literature"] == provider["project_literature"]
    assert local["project_literature"]["status"] == "ready"
    assert local["entrypoints"] and local["facts"] == []


def test_gateway_can_add_current_navigation_when_native_provider_is_older(study, monkeypatch):
    older = {"project_id": "paper-p", "entrypoints": ["HANDOFF.md"], "facts": []}
    monkeypatch.setattr(Gateway, "plugin", lambda *args: older)
    guide = gateway(study["cfg"], view="evidence")["project_literature"]
    assert guide["status"] == "ready"
    assert "project_literature" not in older


def test_second_context_read_gets_new_current_version_without_cache(study):
    first = gateway(study["cfg"])["project_literature"]
    row = deepcopy(study["listing"]["folders"][0]["pages"][0]["files"][0])
    row.update(id="two", name="Another public article.pdf", sha256Checksum="c" * 64)
    study["listing"]["folders"][0]["pages"][0]["files"].append(row)
    result = library_store.refresh_library(study["knowledge"], study["scope"], drive_listing=study["listing"])
    second = gateway(study["cfg"])["project_literature"]
    assert first["version"] != second["version"] == result["version"]
    assert first["current_path"] == second["current_path"] == "references/knowledge/CURRENT.json"
    assert first["entry"]["path"] != second["entry"]["path"]


def test_existing_project_without_library_keeps_prior_context_shape(study):
    (study["knowledge"] / "CURRENT.json").unlink()
    assert library_context.summary(study["cfg"]) is None
    assert "project_literature" not in gateway(study["cfg"])


def test_protected_references_are_readable_and_never_rewritten(study):
    before = {p.name: p.read_bytes() for p in Path(study["result"]["version_dir"]).iterdir()}
    assert gateway(study["cfg"])["project_literature"]["status"] == "ready"
    assert {p.name: p.read_bytes() for p in Path(study["result"]["version_dir"]).iterdir()} == before


def test_review_role_pointer_and_knowledge_location_are_supported(study):
    old = study["knowledge"]
    destination = study["root"] / "reviews/literature-knowledge"
    destination.parent.mkdir(exist_ok=True)
    old.rename(destination)
    marker = study["root"] / ".paper-literature.json"
    marker.rename(destination.parent / marker.name)
    guide = gateway(study["cfg"])["project_literature"]
    assert guide["status"] == "ready"
    assert guide["cards"]["path"].startswith("reviews/literature-knowledge/")
    assert guide["current_path"] == "reviews/literature-knowledge/CURRENT.json"


@pytest.mark.parametrize("changed", ["manifest_hash", "foreign_manifest", "outside_member", "content_hash", "foreign_catalog", "card_bytes"])
def test_tampered_or_cross_project_knowledge_never_becomes_ready(study, changed):
    version = Path(study["result"]["version_dir"])
    if changed == "manifest_hash":
        path = version / "manifest.json"
        path.write_bytes(path.read_bytes() + b" ")
    elif changed == "foreign_manifest":
        corrupt_manifest(study, lambda value: value.update(project_id="another-paper"))
    elif changed == "outside_member":
        corrupt_manifest(study, lambda value: value["files"][0].update(path="../../other.json"))
    elif changed == "content_hash":
        corrupt_manifest(study, lambda value: value.update(content_sha256="0" * 64))
    elif changed == "foreign_catalog":
        path = version / "catalog.json"
        value = json.loads(path.read_text())
        value["project_id"] = "another-paper"
        raw = corpus.canonical(value)
        path.write_bytes(raw)
        corrupt_manifest(study, lambda value: next(row for row in value["files"] if row["path"] == "catalog.json").update(
            sha256=sha(raw), bytes=len(raw)))
    else:
        (version / "cards.jsonl").write_text("changed")
    guide = gateway(study["cfg"])["project_literature"]
    assert guide["status"] == "unavailable"
    assert "entry" not in guide and "cards" not in guide and "/private" not in json.dumps(guide)


def test_project_contract_and_marker_must_match_selected_binding(study):
    contract = study["contract"]
    contract["project_id"] = "another-paper"
    (study["root"] / "PROJECT.yaml").write_text(json.dumps(contract))
    assert gateway(study["cfg"])["project_literature"]["status"] == "unavailable"
    contract["project_id"] = "paper-p"
    (study["root"] / "PROJECT.yaml").write_text(json.dumps(contract))
    marker = study["root"] / ".paper-literature.json"
    value = json.loads(marker.read_text())
    value["project_id"] = "another-paper"
    marker.write_text(json.dumps(value))
    guide = gateway(study["cfg"])["project_literature"]
    assert guide["status"] == "unavailable" and guide["error_code"] == "PROJECT_LITERATURE_BINDING_MISMATCH"


def test_unbound_connection_does_not_probe_knowledge_files(study, monkeypatch):
    cfg = {**study["cfg"], "binding_lifecycle": {
        "schema": "paper-studio.binding-lifecycle.v1", "state": "unbound", "generation": "a" * 64}}
    monkeypatch.setattr(library_context, "safe_read", lambda *args: pytest.fail("Unpaired binding cannot read knowledge"))
    guide = library_context.summary(cfg)
    assert guide == {"status": "unavailable", "error_code": "PROJECT_UNBOUND"}


def test_knowledge_role_must_be_in_the_existing_contract_scope(study):
    study["contract"]["readonly_scopes"] = ["materials"]
    study["contract"]["writable_scopes"] = ["draft"]
    (study["root"] / "PROJECT.yaml").write_text(json.dumps(study["contract"]))
    assert "project_literature" not in gateway(study["cfg"])


def test_symlink_cannot_redirect_knowledge_reading_to_other_project(study, tmp_path):
    current = study["knowledge"] / "CURRENT.json"
    outside = tmp_path / "other-project-current.json"
    outside.write_bytes(current.read_bytes())
    current.unlink()
    current.symlink_to(outside)
    guide = gateway(study["cfg"])["project_literature"]
    assert guide["status"] == "unavailable" and "entry" not in guide


def test_changing_pointer_mid_read_requires_another_context_read(study, monkeypatch):
    actual = library_context.safe_read
    current_path = "references/knowledge/CURRENT.json"
    changed = False
    def reader(root, relative, limit):
        nonlocal changed
        raw = actual(root, relative, limit)
        if relative.endswith("/cards.jsonl") and not changed:
            changed = True
            _atomic(Path(root) / current_path, b"{}\n")
        return raw
    monkeypatch.setattr(library_context, "safe_read", reader)
    guide = gateway(study["cfg"])["project_literature"]
    assert guide["status"] == "unavailable" and guide["error_code"] == "PROJECT_LITERATURE_CHANGED_DURING_READ"


def test_wrong_project_request_cannot_discover_this_papers_literature(study):
    with pytest.raises(StudioError):
        Gateway(None)._call_locked(study["cfg"], "paper_project_context", {"project_id": "other-paper"})
    with pytest.raises(StudioError):
        dispatch(study["cfg"], "paper_project_context", {"project_id": "other-paper"})


def test_legacy_project_without_contract_keeps_existing_context(study):
    (study["root"] / "PROJECT.yaml").unlink()
    result = gateway(study["cfg"])
    assert "project_literature" not in result


def test_two_current_knowledge_roots_need_explicit_resolution(study):
    import shutil
    destination = study["root"] / "reviews" / "literature-knowledge"
    shutil.copytree(study["knowledge"], destination)
    guide = gateway(study["cfg"])["project_literature"]
    assert guide["status"] == "unavailable"
    assert guide["error_code"] == "PROJECT_LITERATURE_AMBIGUOUS"


@pytest.mark.parametrize("changed", ["contract_root", "marker_root"])
def test_identical_project_id_does_not_allow_another_project_root(study, changed):
    if changed == "contract_root":
        study["contract"]["paper_writing_root"] = "/another-project/PaperWriting"
        (study["root"] / "PROJECT.yaml").write_text(json.dumps(study["contract"]))
    else:
        marker = study["root"] / ".paper-literature.json"
        value = json.loads(marker.read_text())
        value["project_root"] = "/another-project"
        marker.write_text(json.dumps(value))
    guide = gateway(study["cfg"])["project_literature"]
    assert guide["status"] == "unavailable" and "entry" not in guide
