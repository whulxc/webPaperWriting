"""Exercise additive scope changes and card-first reading through the normal project commands."""
import json
from pathlib import Path

import pytest

from paper_studio.references import library_project as project
from paper_studio.references import library_sources, library_store


def observe(scope, binding, work):
    keys = scope["zotero_collection_keys"]
    parents = {"COLLECT1": "PARENT01", "COLLECT2": "PARENT02"}
    items = [{"key": parents[k], "version": 1, "data": {
        "itemType": "journalArticle", "title": "Study " + k, "collections": [k]}} for k in keys]
    return {"schema": "zotero-native-snapshot.v1", "selected_items": items,
            "collection_parent_keys": {k: [parents[k]] for k in keys}}, None


@pytest.fixture
def local_project(tmp_path, monkeypatch):
    directory = tmp_path / "selected-project"
    directory.mkdir()
    monkeypatch.setattr(library_sources, "collect_sources", observe)
    project.bind_project(directory, state_root=tmp_path / "private", zotero_collections=["COLLECT1"])
    return directory


def test_extend_scope_preserves_already_published_edition(local_project):
    first = project.operate(local_project)
    old_catalog = Path(first["local_entry"]).with_name("catalog.json")
    previous = old_catalog.read_bytes()
    project.extend_project(local_project, zotero_collections=["COLLECT2"])
    second = project.operate(local_project)
    assert second["added"]["papers"] == 1 and second["local_version"] != first["local_version"]
    assert old_catalog.read_bytes() == previous
    project.extend_project(local_project, zotero_collections=["COLLECT2"])
    assert project.operate(local_project)["unchanged"]
    with pytest.raises(ValueError):
        project.extend_project(local_project, project_id="different-project")


def test_scope_cannot_shrink_through_extension(local_project):
    project.extend_project(local_project, zotero_collections=["COLLECT2"])
    project.operate(local_project)
    item = project._bound(local_project)
    narrowed = {**item["scope"], "zotero_collection_keys": ["COLLECT2"]}
    receipt, _ = observe(narrowed, item, None)
    with pytest.raises(ValueError, match="different project or source scope"):
        library_store.refresh_library(item["knowledge_root"], narrowed, zotero_snapshot=receipt, allow_scope_extension=True)


def test_repeat_question_can_read_existing_verified_card_without_engine(local_project):
    initial = project.operate(local_project)
    catalog = json.loads(Path(initial["local_entry"]).with_name("catalog.json").read_bytes())
    pid = catalog["papers"][0]["paper_id"]
    card = {"paper_id": pid, "card_id": "K1", "question": "如何验证留出地点？", "answer": "按地点核对。",
            "verified_by": "fixture review", "source_sha256": "a" * 64, "locator": {"pdf_page": 2},
            "sections": ["实验"], "keywords": ["按地点留出"]}
    changed = project.operate(local_project, additions={"cards": [card]})
    result = project.operate(local_project, question="实验如何验证留出地点", cards_only=True)
    assert result["query_status"] == "cards_found" and result["matching_cards"] == [card]
    assert result["local_version"] == changed["local_version"]
    assert not (Path(result["private_state_root"]) / "questions").exists()
    assert project.operate(local_project, question="entropy", cards_only=True)["query_status"] == "no_matching_cards"


def test_card_keywords_select_original_for_library_over_twenty():
    rows = [{"paper_id": "paper-" + str(n), "citation": "Archived material"} for n in range(25)]
    chosen = project._select({"papers": rows}, "泛化", None, [(4, {"paper_id": "paper-24"})])
    assert chosen == ["paper-24"]

def test_connector_sources_require_a_fresh_complete_observation(local_project, tmp_path, monkeypatch):
    from datetime import datetime, timezone
    project.extend_project(local_project, drive_folders=["input"], connector_folder="knowledge")
    request = project.operate(local_project)
    assert request["status"] == "drive_observation_required" and request["common_version"] is None
    listing = {"schema": "paper-studio.connector-observation.v1", "nonce": request["nonce"],
               "observed_at": datetime.now(timezone.utc).isoformat(), "project_id": request["project_id"],
               "folders": [{"metadata": {"id": "input", "mimeType": "application/vnd.google-apps.folder", "trashed": False},
                            "pages": [{"files": [], "incompleteSearch": False}]}]}
    path = tmp_path / "reading.json"
    path.write_text(json.dumps({**listing, "project_id": "other"}))
    with pytest.raises(ValueError, match="本工程"):
        project.operate(local_project, drive_listing=path)
    path.write_text(json.dumps(listing))
    def read(scope, binding, work, *, drive_listing):
        return observe(scope, binding, work)[0], drive_listing
    monkeypatch.setattr(library_sources, "collect_sources", read)
    refreshed = project.operate(local_project, drive_listing=path)
    assert refreshed["status"] == "connector_publication_required" and refreshed["observed_drive"]
    assert refreshed["common_version"] is None and refreshed["cloud"]["plan_id"]
    with pytest.raises(ValueError, match="本轮"):
        project.operate(local_project, drive_listing=path)


def test_readonly_references_uses_paired_review_directory(tmp_path, monkeypatch):
    directory = tmp_path / "research"
    paper = directory / "PaperWriting"
    (paper / "reviews").mkdir(parents=True)
    contract = {"project_id": "writing", "original_project_root": str(directory), "paper_writing_root": str(paper),
                "logical_paths": {"references": "references", "reviews": "reviews"},
                "readonly_scopes": ["references"], "writable_scopes": ["reviews"]}
    (paper / "PROJECT.yaml").write_text(json.dumps(contract))
    result = project.bind_project(directory, state_root=tmp_path / "state", zotero_collections=["COLLECT1"])
    assert Path(result["knowledge_root"]) == paper / "reviews" / "literature-knowledge"
    assert not (directory / project.POINTER).exists() and not (paper / "references").exists()
    assert (paper / "reviews" / project.POINTER).is_file()
    assert project._bound(directory)["scope"] == project._bound(paper / "reviews")["scope"]
