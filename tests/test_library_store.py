"""Incremental source snapshots preserve prior article and knowledge-card bytes."""
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from threading import Event, Thread

import pytest

from paper_studio.references import corpus
from paper_studio.references import library_store as store


@pytest.fixture
def sample(tmp_path):
    scope = {"schema": corpus.SCOPE_SCHEMA, "project_id": "study", "project_revision": "code-r01",
             "zotero_collection_keys": ["COLLECT1"], "drive_folder_ids": ["folder"]}
    zotero = {"schema": "zotero-native-snapshot.v1", "library": {"type": "user", "local_id": 0},
              "project_id": "study", "project_revision": "code-r01",
              "collection_parent_keys": {"COLLECT1": ["PARENT01"]},
              "selected_items": [{"key": "PARENT01", "version": 1, "data": {
                  "itemType": "journalArticle", "title": "Method article", "DOI": "10.1234/method",
                  "date": "2025", "collections": ["COLLECT1"]}}]}
    drive = {"schema": corpus.DRIVE_SCHEMA, "project_id": "study", "project_revision": "code-r01",
             "folders": [{"folder_id": "folder", "pages": [{"incompleteSearch": False, "files": [
                 {"id": "pdf-one", "name": "method.pdf", "mimeType": "application/pdf", "parents": ["folder"],
                  "trashed": False, "version": "1", "size": "100", "sha256Checksum": "a" * 64}
             ]}]}]}
    return {"root": tmp_path / "knowledge", "scope": scope, "zotero": zotero, "drive": drive}


def refresh(sample, **kwargs):
    return store.refresh_library(sample["root"], sample["scope"],
                                 zotero_snapshot=sample["zotero"], drive_listing=sample["drive"], **kwargs)


def read(result, name="catalog.json"):
    path = Path(result["version_dir"]) / name
    return json.loads(path.read_text(encoding="utf-8"))


def edition_bytes(result):
    return {path.name: path.read_bytes() for path in Path(result["version_dir"]).iterdir()}


def card(pid, **extra):
    return {"card_id": "K1", "paper_id": pid, "question": "What does the paper assume?",
            "answer": "The training and evaluation units must be checked.",
            "locator": {"pdf_page": 2}, "source_sha256": "a" * 64,
            "verified_by": "reviewed fixture", **extra}


def test_initial_catalog_is_complete_and_replay_preserves_version(sample):
    result = refresh(sample)
    catalog = read(result)
    assert len(catalog["papers"]) == 2
    assert result["added"] == {"papers": 2, "sources": 2, "conflicts": 0, "cards": 0}
    before = edition_bytes(result)
    again = refresh(sample)
    assert again["unchanged"] and again["version"] == result["version"]
    assert edition_bytes(result) == before
    assert result["cloud_status"] == "not_checked"
    assert str(sample["root"]) not in json.dumps(catalog)


def test_new_paper_appends_without_touching_prior_records_and_old_edition(sample):
    first = refresh(sample)
    original = read(first)["papers"]
    original_bytes = edition_bytes(first)
    new = deepcopy(sample["zotero"]["selected_items"][0])
    new["key"], new["data"]["DOI"], new["data"]["title"] = "PARENT02", "10.1234/new", "Second method"
    sample["zotero"]["collection_parent_keys"]["COLLECT1"].append("PARENT02")
    sample["zotero"]["selected_items"].append(new)
    second = refresh(sample)
    assert second["version"] != first["version"]
    assert read(second)["papers"][:2] == original
    assert second["added"]["papers"] == 1
    assert edition_bytes(first) == original_bytes


def test_cards_append_and_changes_to_old_id_become_review_requests(sample):
    result = refresh(sample)
    pid = read(result)["papers"][0]["paper_id"]
    with_card = refresh(sample, additions={"cards": [card(pid)]})
    before = (Path(with_card["version_dir"]) / "cards.jsonl").read_bytes()
    assert len(before.splitlines()) == 1
    changed = refresh(sample, additions={"cards": [card(pid, answer="Changed answer")]})
    assert (Path(changed["version_dir"]) / "cards.jsonl").read_bytes() == before
    assert changed["conflicts"][-1]["kind"] == "card_change_requested"
    assert refresh(sample, additions={"cards": [card(pid, answer="Changed answer")]} )["unchanged"]


def test_knowledge_card_reads_include_conditions_and_reject_invented_zero_page(sample):
    first = refresh(sample)
    pid = read(first)["papers"][0]["paper_id"]
    with pytest.raises(ValueError, match="positive actual"):
        refresh(sample, additions={"cards": [card(pid, locator={"pdf_page": 0})]})
    result = refresh(sample, additions={"cards": [card(pid, conditions="Use disjoint participants",
                                                     limitations="Synthetic evidence only",
                                                     sections=["Evaluation"])]})
    rendered = (Path(result["version_dir"]) / "START_HERE.md").read_text(encoding="utf-8")
    assert "Use disjoint participants" in rendered and "Synthetic evidence only" in rendered
    assert "Evaluation" in rendered and "原件 SHA-256" in rendered


def test_same_source_changed_preserves_catalog_and_records_conflict(sample):
    first = refresh(sample)
    old = read(first)["papers"]
    sample["zotero"]["selected_items"][0]["version"] = 2
    sample["zotero"]["selected_items"][0]["data"]["title"] = "Changed metadata"
    second = refresh(sample)
    assert read(second)["papers"] == old
    assert second["conflicts"][-1]["kind"] == "source_changed"
    assert refresh(sample)["unchanged"]


def test_missing_article_is_retained_and_loss_is_explicit(sample):
    first = refresh(sample)
    sample["drive"]["folders"][0]["pages"][0]["files"] = []
    second = refresh(sample)
    assert read(first)["papers"] == read(second)["papers"]
    assert second["conflicts"][-1]["kind"] == "source_not_in_current_listing"


@pytest.mark.parametrize("broken", ["missing_zotero", "missing_folder", "incomplete_page", "missing_items", "outside"])
def test_partial_source_receipt_cannot_advance_current(sample, broken):
    first = refresh(sample)
    before = (sample["root"] / "CURRENT.json").read_bytes()
    if broken == "missing_zotero":
        sample["zotero"] = None
    elif broken == "missing_folder":
        sample["drive"]["folders"] = []
    elif broken == "incomplete_page":
        sample["drive"]["folders"][0]["pages"][0]["nextPageToken"] = "next"
    elif broken == "missing_items":
        sample["zotero"]["selected_items"] = []
    else:
        sample["zotero"]["collection_parent_keys"]["OTHER123"] = []
    with pytest.raises(ValueError):
        refresh(sample)
    assert (sample["root"] / "CURRENT.json").read_bytes() == before
    assert read(first)


def test_unbound_project_or_source_scope_cannot_reuse_root(sample):
    refresh(sample)
    sample["scope"]["project_id"] = "other"
    sample["zotero"]["project_id"] = "other"
    sample["drive"]["project_id"] = "other"
    with pytest.raises(ValueError, match="different project"):
        refresh(sample)


def test_empty_complete_sources_can_create_library(sample):
    sample["zotero"]["selected_items"] = []
    sample["zotero"]["collection_parent_keys"]["COLLECT1"] = []
    sample["drive"]["folders"][0]["pages"][0]["files"] = []
    result = refresh(sample)
    assert read(result)["papers"] == []
    assert refresh(sample)["unchanged"]


def test_generated_files_shortcuts_and_folders_are_excluded(sample):
    files = sample["drive"]["folders"][0]["pages"][0]["files"]
    for key, name, mime in [("output", "knowledge-" + "a" * 64 + "-cards.jsonl", "text/plain"),
                            ("link", "shortcut.pdf", "application/vnd.google-apps.shortcut"),
                            ("folder", "input.pdf", "application/vnd.google-apps.folder"),
                            ("image", "image.png", "image/png")]:
        files.append({**deepcopy(files[0]), "id": key, "name": name, "mimeType": mime})
    result = refresh(sample)
    assert len(read(result)["papers"]) == 2
    assert len(result["excluded"]) == 4


def test_shared_bytes_are_single_paper_with_multiple_sources(sample, tmp_path):
    raw = b"Original fixture fulltext"
    path = tmp_path / "original.pdf"
    path.write_bytes(raw)
    sha = hashlib.sha256(raw).hexdigest()
    source = sample["drive"]["folders"][0]["pages"][0]["files"][0]
    source["size"], source["sha256Checksum"] = str(len(raw)), sha
    selected = {"paper_id": "reviewed-method", "citation": "Reviewed article", "doi": "10.1234/method",
                "sources": [{"kind": "zotero", "item_key": "PARENT01", "collection_key": "COLLECT1"},
                            {"kind": "drive", "file_id": "pdf-one", "parent_id": "folder"}],
                "fulltext": {"path": str(path), "sha256": sha, "legal_basis": "Original fixture",
                             "fulltext_verified": True, "share_excerpt": True}}
    first = refresh(sample, additions={"papers": [selected]})
    assert len(read(first)["papers"]) == 1 and not first["conflicts"]
    second_file = {**deepcopy(source), "id": "pdf-two", "name": "same-bytes.pdf"}
    sample["drive"]["folders"][0]["pages"][0]["files"].append(second_file)
    second = refresh(sample)
    catalog = read(second)
    assert len(catalog["papers"]) == 1
    assert len(store.paper_sources(catalog, "reviewed-method")) == 3
    assert catalog["papers"] == read(first)["papers"]


def test_same_doi_different_originals_do_not_merge(sample):
    next_item = deepcopy(sample["zotero"]["selected_items"][0])
    next_item["key"], next_item["data"]["title"] = "PARENT02", "Preprint version"
    sample["zotero"]["selected_items"].append(next_item)
    sample["zotero"]["collection_parent_keys"]["COLLECT1"].append("PARENT02")
    result = refresh(sample)
    assert len(read(result)["papers"]) == 3


def test_changed_local_edition_is_detected_before_advance(sample):
    first = refresh(sample)
    path = Path(first["version_dir"]) / "START_HERE.md"
    path.write_bytes(path.read_bytes() + b"changed")
    with pytest.raises(ValueError, match="Immutable"):
        refresh(sample)


def test_failed_pointer_write_can_resume_same_immutable_edition(sample, monkeypatch):
    real = store._atomic
    monkeypatch.setattr(store, "_atomic", lambda *args, **kwargs: (_ for _ in ()).throw(OSError("interrupted")))
    with pytest.raises(OSError):
        refresh(sample)
    assert not (sample["root"] / "CURRENT.json").exists()
    before = {p.name: p.read_bytes() for p in (sample["root"] / "versions").glob("*/*")}
    monkeypatch.setattr(store, "_atomic", real)
    result = refresh(sample)
    assert before == edition_bytes(result)


def test_concurrent_refresh_is_rejected_without_losing_new_edition(sample, monkeypatch):
    entered, release = Event(), Event()
    real = store._ingest_observations
    def pause(*args):
        entered.set()
        assert release.wait(5)
        return real(*args)
    monkeypatch.setattr(store, "_ingest_observations", pause)
    results = []
    thread = Thread(target=lambda: results.append(refresh(sample)))
    thread.start()
    assert entered.wait(5)
    try:
        with pytest.raises(Exception, match="lock"):
            refresh(sample)
    finally:
        release.set()
        thread.join(5)
    assert len(results) == 1
    assert read(results[0])


@pytest.mark.parametrize("source", ["zotero", "drive"])
def test_single_source_catalog_replays_with_other_service_absent(sample, source):
    if source == "zotero":
        sample["scope"]["drive_folder_ids"] = []
        sample["drive"] = None
    else:
        sample["scope"]["zotero_collection_keys"] = []
        sample["zotero"] = None
    first = refresh(sample)
    assert len(read(first)["papers"]) == 1
    assert refresh(sample)["unchanged"]


def test_observed_duplicate_bytes_share_one_metadata_record(sample):
    row = sample["drive"]["folders"][0]["pages"][0]["files"][0]
    sample["drive"]["folders"][0]["pages"][0]["files"].append({**row, "id": "another-copy"})
    result = refresh(sample)
    catalog = read(result)
    assert len(catalog["papers"]) == 2
    drive_paper = next(paper for paper in catalog["papers"] if paper["stable_id"].startswith("drive:"))
    assert len(store.paper_sources(catalog, drive_paper["paper_id"])) == 2
    assert drive_paper["status"] == "metadata_only"


def test_legitimate_article_name_with_knowledge_prefix_is_not_a_workflow_output(sample):
    source = sample["drive"]["folders"][0]["pages"][0]["files"][0]
    source["name"] = "knowledge-graph-learning.pdf"
    result = refresh(sample)
    assert len(read(result)["papers"]) == 2 and not result["excluded"]


def test_version_directory_link_cannot_redirect_outputs(sample, tmp_path):
    sample["root"].mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    try:
        (sample["root"] / "versions").symlink_to(outside, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("Directory links are unavailable on this host")
    with pytest.raises(Exception, match="links"):
        refresh(sample)
    assert not list(outside.iterdir())


def test_process_exit_releases_library_lock_without_manual_cleanup(sample):
    code = (
        "import os,sys\n"
        "from pathlib import Path\n"
        "from paper_studio.references.library_store import library_lock\n"
        "with library_lock(Path(sys.argv[1])):\n"
        "    os._exit(0)\n"
    )
    child = subprocess.run([sys.executable, "-c", code, str(sample["root"])],
                           env=os.environ.copy(), capture_output=True, timeout=10)
    assert child.returncode == 0, child.stderr.decode(errors="replace")
    assert (sample["root"] / ".library-refresh.lock").exists()
    result = refresh(sample)
    assert len(read(result)["papers"]) == 2


def test_zotero_instance_identity_is_pinned_and_changed_library_is_rejected(sample):
    sample["zotero"]["server_id_sha256"] = "1" * 64
    initial = refresh(sample)
    before = (sample["root"] / "CURRENT.json").read_bytes()
    assert read(initial)["zotero_server_id_sha256"] == "1" * 64
    assert refresh(sample)["unchanged"]
    for identity in ("2" * 64, None):
        sample["zotero"]["server_id_sha256"] = identity
        with pytest.raises(ValueError, match="database instance"):
            refresh(sample)
        assert (sample["root"] / "CURRENT.json").read_bytes() == before


def test_legacy_zotero_instance_adoption_preserves_records_and_marks_review(sample):
    original = refresh(sample)
    rows = read(original)["papers"]
    original_bytes = edition_bytes(original)
    sample["zotero"]["server_id_sha256"] = "1" * 64
    adopted = refresh(sample)
    assert read(adopted)["papers"] == rows
    assert adopted["conflicts"][-1]["kind"] == "legacy_zotero_instance_unverified"
    assert edition_bytes(original) == original_bytes
    assert refresh(sample)["unchanged"]
