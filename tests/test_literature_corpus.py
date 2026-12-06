import copy
import hashlib
import json
from pathlib import Path
import sys
import types

import pytest

from paper_studio.references import corpus


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
    return path


@pytest.fixture
def sample(tmp_path):
    scope = {"schema": corpus.SCOPE_SCHEMA, "project_id": "synthetic-corpus", "project_revision": "r01",
             "zotero_collection_keys": ["COLLECT1"], "drive_folder_ids": ["drive-folder"]}
    snapshot = {"schema": "zotero-native-snapshot.v1", "library": {"type": "user", "local_id": 0},
                "collection_parent_keys": {"COLLECT1": ["PARENT01"]},
                "selected_items": [{"key": "PARENT01", "version": 7, "data": {
                    "itemType": "journalArticle", "title": "Synthetic reference", "DOI": "10.1234/synthetic",
                    "collections": ["COLLECT1"]}}]}
    raw = b"Synthetic full text for bounded retrieval.\n"
    full = tmp_path / "paper.txt"
    full.write_bytes(raw)
    checksum = hashlib.sha256(raw).hexdigest()
    drive = {"schema": corpus.DRIVE_SCHEMA, "folders": [{"folder_id": "drive-folder", "pages": [{
        "incompleteSearch": False, "files": [{"id": "drive-file", "parents": ["drive-folder"], "trashed": False,
        "mimeType": "text/plain", "name": "paper.txt", "sha256Checksum": checksum,
        "size": str(len(raw)), "version": "12", "modifiedTime": "2026-12-04T00:00:00Z"}]}]}]}
    paper = {"paper_id": "paper-one", "citation": "Synthetic reference (2026)", "doi": "10.1234/synthetic",
             "project_citation_key": "ExistingKey2026",
             "sources": [{"kind": "zotero", "item_key": "PARENT01", "collection_key": "COLLECT1"},
                         {"kind": "drive", "file_id": "drive-file", "parent_id": "drive-folder"}],
             "fulltext": {"path": str(full), "sha256": checksum, "legal_basis": "Synthetic test fixture",
                          "fulltext_verified": True}}
    return {"scope": scope, "snapshot": snapshot, "drive": drive, "papers": [paper], "full": full,
            "out": tmp_path / "bundle", "root": tmp_path}


def run(sample, *, snapshot=True, drive=True):
    root = sample["root"]
    return corpus.prepare(write(root / "scope.json", sample["scope"]),
                          write(root / "selection.json", sample["papers"]), sample["out"],
                          zotero_snapshot=write(root / "zotero.json", sample["snapshot"]) if snapshot else None,
                          drive_listing=write(root / "drive.json", sample["drive"]) if drive else None)


def outputs(sample):
    index = json.loads((sample["out"] / "chat/reading-index.json").read_text())
    manifest = json.loads((sample["out"] / "local/selected-fulltexts.json").read_text())
    return index, manifest


def test_selected_fulltext_preserves_sources_versions_and_project_key(sample):
    report = run(sample)
    index, manifest = outputs(sample)
    assert report["unique_fulltexts"] == 1 and report["papers"] == 1
    assert index["corpus_sha256"] == corpus.corpus_digest(index)
    row = index["papers"][0]
    assert row["status"] == "fulltext" and row["project_citation_key"] == "ExistingKey2026"
    assert {s.get("item_version", s.get("version")) for s in row["sources"]} == {7, "12"}
    assert manifest[0]["paper_id"] == "paper-one"
    assert manifest[0]["path"] == str(sample["full"])
    assert str(sample["root"]) not in json.dumps(index)
    assert manifest[0]["sha256"] == row["sha256"]


@pytest.mark.parametrize("source", ["zotero", "drive"])
def test_single_service_corpus_works_without_other_receipt(sample, source):
    sample["papers"][0]["sources"] = [s for s in sample["papers"][0]["sources"] if s["kind"] == source]
    run(sample, snapshot=source == "zotero", drive=source == "drive")
    assert outputs(sample)[0]["papers"][0]["status"] == "fulltext"


def test_metadata_only_records_can_exceed_fulltext_count(sample):
    prototype = sample["papers"][0]
    prototype.pop("fulltext")
    sample["papers"] = [{**copy.deepcopy(prototype), "paper_id": f"paper-{i:02d}"} for i in range(25)]
    run(sample)
    index, manifest = outputs(sample)
    assert index["metadata_count"] == 25 and not manifest
    assert all(p["status"] == "metadata_only" for p in index["papers"])


def test_wrong_collection_and_conflicting_item_membership_are_rejected(sample):
    sample["papers"][0]["sources"] = [sample["papers"][0]["sources"][0]]
    sample["papers"][0]["sources"][0]["collection_key"] = "OTHER123"
    with pytest.raises(ValueError, match="outside selected collection"):
        run(sample)
    assert not sample["out"].exists()
    sample["papers"][0]["sources"][0]["collection_key"] = "COLLECT1"
    sample["snapshot"]["selected_items"][0]["data"]["collections"] = ["OTHER123"]
    with pytest.raises(ValueError, match="membership conflicts"):
        run(sample)


def test_zotero_group_library_is_rejected(sample):
    sample["snapshot"]["library"] = {"type": "group", "local_id": 0}
    with pytest.raises(ValueError, match="My Library"):
        run(sample)


def test_zotero_doi_conflict_is_explicit(sample):
    sample["snapshot"]["selected_items"][0]["data"]["DOI"] = "10.9999/another"
    with pytest.raises(ValueError, match="DOI conflicts"):
        run(sample)


@pytest.mark.parametrize("change", ["parent", "trash", "shortcut", "native", "missing"])
def test_drive_unavailable_or_outside_scope_source_rejected(sample, change):
    sample["papers"][0]["sources"] = [sample["papers"][0]["sources"][1]]
    page = sample["drive"]["folders"][0]["pages"][0]
    file = page["files"][0]
    if change == "parent":
        file["parents"] = ["unselected-folder"]
    elif change == "trash":
        file["trashed"] = True
    elif change == "missing":
        page["files"] = []
    else:
        file["mimeType"] = "application/vnd.google-apps." + ("shortcut" if change == "shortcut" else "document")
    with pytest.raises(ValueError):
        run(sample)
    assert not sample["out"].exists()


@pytest.mark.parametrize("problem", ["incomplete", "unfinished", "missing-search-status"])
def test_drive_listing_must_have_complete_pages(sample, problem):
    page = sample["drive"]["folders"][0]["pages"][0]
    if problem == "incomplete":
        page["incompleteSearch"] = True
    elif problem == "unfinished":
        page["nextPageToken"] = "more"
    else:
        page.pop("incompleteSearch")
    with pytest.raises(ValueError):
        run(sample)


def test_complete_paginated_drive_receipt(sample):
    folder = sample["drive"]["folders"][0]
    last = folder["pages"].pop()
    folder["pages"] = [{"files": [], "incompleteSearch": False, "nextPageToken": "page-two"}, last]
    run(sample)
    assert outputs(sample)[0]["unique_fulltext_count"] == 1


def test_changed_fulltext_does_not_publish_partial_bundle(sample):
    sample["full"].write_bytes(b"Changed after verification")
    with pytest.raises(ValueError, match="bytes changed"):
        run(sample)
    assert not sample["out"].exists()
    assert not list(sample["root"].glob(".literature-prepare-*"))


def test_drive_file_version_hash_is_compared_to_local_fulltext(sample):
    file = sample["drive"]["folders"][0]["pages"][0]["files"][0]
    file["sha256Checksum"] = "0" * 64
    with pytest.raises(ValueError, match="Drive version"):
        run(sample)


def test_same_doi_distinct_fulltext_versions_stay_distinct(sample):
    second = copy.deepcopy(sample["papers"][0])
    second["paper_id"] = "paper-two"
    second["sources"] = [second["sources"][0]]
    path = sample["root"] / "version-two.txt"
    path.write_bytes(b"Distinct revised synthetic fulltext")
    second["fulltext"].update(path=str(path), sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    sample["papers"].append(second)
    run(sample)
    index, manifest = outputs(sample)
    assert len(index["papers"]) == len(manifest) == 2
    assert len({p["sha256"] for p in manifest}) == 2


def test_identical_bytes_keep_aliases_and_only_one_manifest_entry(sample):
    second = copy.deepcopy(sample["papers"][0])
    second["paper_id"] = "paper-alpha"
    second["sources"] = [second["sources"][0]]
    sample["papers"].append(second)
    run(sample)
    index, manifest = outputs(sample)
    assert len(index["papers"]) == len(manifest) == 1
    assert manifest[0]["paper_id"] == "paper-alpha"
    assert index["papers"][0]["aliases"] == ["paper-one"]


def test_identical_bytes_with_different_identity_rejected(sample):
    second = copy.deepcopy(sample["papers"][0])
    second.update(paper_id="paper-other", doi="10.4567/different")
    second["sources"] = [second["sources"][1]]
    sample["papers"][0]["sources"] = [sample["papers"][0]["sources"][0]]
    sample["papers"].append(second)
    with pytest.raises(ValueError, match="conflicting paper identities"):
        run(sample)


def test_duplicate_ids_and_source_selectors_rejected(sample):
    sample["papers"].append(copy.deepcopy(sample["papers"][0]))
    with pytest.raises(ValueError, match="unique stable labels"):
        run(sample)
    sample["papers"].pop()
    sample["papers"][0]["sources"].append(copy.deepcopy(sample["papers"][0]["sources"][0]))
    with pytest.raises(ValueError, match="Duplicate source"):
        run(sample)


def test_existing_output_is_never_replaced(sample):
    run(sample)
    original = (sample["out"] / "chat/reading-index.json").read_bytes()
    with pytest.raises(ValueError, match="already exists"):
        run(sample)
    assert (sample["out"] / "chat/reading-index.json").read_bytes() == original


def test_digest_deterministic_and_sensitive_to_scope_and_versions(sample):
    run(sample)
    first = outputs(sample)[0]
    sample["out"] = sample["root"] / "again"
    sample["papers"].reverse()
    run(sample)
    assert first["corpus_sha256"] == outputs(sample)[0]["corpus_sha256"]
    changed = copy.deepcopy(first)
    changed["project_revision"] = "r02"
    assert corpus.corpus_digest(changed) != first["corpus_sha256"]


def test_prepare_cli_does_not_import_query_implementation(sample, monkeypatch, capsys):
    for module_name, hook in (("corpus_observe", "add_observe_commands"), ("corpus_handoff", "add_handoff_commands")):
        module = types.ModuleType("paper_studio.references." + module_name)
        setattr(module, hook, lambda parser: None)
        monkeypatch.setitem(sys.modules, module.__name__, module)
    def forbidden(*args):
        raise AssertionError("Query must remain lazy")
    module = types.ModuleType("paper_studio.references.corpus_retrieve")
    module.add_query_args = forbidden
    monkeypatch.setitem(sys.modules, module.__name__, module)
    root = sample["root"]
    result = corpus.main(["prepare", "--scope", str(write(root / "scope.json", sample["scope"])),
                          "--selection", str(write(root / "selection.json", sample["papers"])),
                          "--zotero-snapshot", str(write(root / "zotero.json", sample["snapshot"])),
                          "--drive-listing", str(write(root / "drive.json", sample["drive"])),
                          "--output", str(sample["out"])])
    assert result == 0 and json.loads(capsys.readouterr().out)["ok"]


@pytest.mark.parametrize("duplicates", [False, True])
def test_prepared_corpus_loads_into_query_interface(sample, duplicates):
    from paper_studio.references.corpus_retrieve import load_inputs
    if duplicates:
        other = copy.deepcopy(sample["papers"][0])
        other.update(paper_id="alias-reference", citation="Existing alternative citation")
        other["sources"] = [other["sources"][0]]
        sample["papers"].append(other)
    run(sample)
    index, public, selected = load_inputs(sample["out"])
    assert set(public) == set(selected)
    assert len(public) == 1
    if duplicates:
        assert index["papers"][0]["paper_id"] == "alias-reference"
        assert index["papers"][0]["aliases"] == ["paper-one"]
        assert len(index["papers"][0]["sources"]) == 2
        assert index["papers"][0]["alias_records"][0]["project_citation_key"] == "ExistingKey2026"


def test_more_than_twenty_unique_fulltexts_does_not_create_output(sample):
    prototype = sample["papers"][0]
    prototype["sources"] = [prototype["sources"][0]]
    sample["papers"] = []
    for number in range(21):
        path = sample["root"] / f"source-{number}.txt"
        path.write_text(f"Different synthetic version {number}")
        item = copy.deepcopy(prototype)
        item["paper_id"] = f"paper-{number:02d}"
        item["fulltext"].update(path=str(path), sha256=hashlib.sha256(path.read_bytes()).hexdigest())
        sample["papers"].append(item)
    with pytest.raises(ValueError, match="at most 20"):
        run(sample)
    assert not sample["out"].exists()


def test_stable_id_can_identify_drive_only_metadata(sample):
    paper = sample["papers"][0]
    paper.pop("doi")
    paper.pop("fulltext")
    paper["stable_id"] = "arxiv:2401.12345v2"
    paper["sources"] = [paper["sources"][1]]
    run(sample, snapshot=False)
    index, manifest = outputs(sample)
    assert index["papers"][0]["stable_id"] == "arxiv:2401.12345v2" and not manifest



def test_excerpt_sharing_defaults_false_in_public_private_and_audit(sample):
    run(sample)
    index, manifest = outputs(sample)
    audit = json.loads((sample["out"] / "local/prepare-receipt.json").read_text())
    assert index["papers"][0]["share_excerpt"] is manifest[0]["share_excerpt"] is False
    rights = audit["fulltext_source_rights"]["paper-one"]
    assert rights["share_excerpt"] is False
    assert rights["legal_basis"] == "Synthetic test fixture"


def test_identical_bytes_share_only_when_one_source_explicitly_allows_it(sample):
    sample["papers"][0]["fulltext"]["share_excerpt"] = True
    second = copy.deepcopy(sample["papers"][0])
    second["paper_id"] = "canonical-first"
    second["fulltext"]["share_excerpt"] = False
    second["fulltext"]["legal_basis"] = "Second source with local-only approval"
    sample["papers"].append(second)
    run(sample)
    index, manifest = outputs(sample)
    assert index["papers"][0]["paper_id"] == "canonical-first"
    assert index["papers"][0]["share_excerpt"] is manifest[0]["share_excerpt"] is True
    audit = json.loads((sample["out"] / "local/prepare-receipt.json").read_text())
    assert audit["fulltext_source_rights"]["canonical-first"]["share_excerpt"] is False
    assert audit["fulltext_source_rights"]["paper-one"]["share_excerpt"] is True


@pytest.mark.parametrize("value", ["true", 1, None])
def test_sharing_flag_requires_boolean(sample, value):
    sample["papers"][0]["fulltext"]["share_excerpt"] = value
    with pytest.raises(ValueError, match="explicit boolean"):
        run(sample)
    assert not sample["out"].exists()



def attachment(key="ATTACH01", parent="PARENT01", version=3):
    return {"key": key, "version": version, "data": {"itemType": "attachment", "parentItem": parent,
            "contentType": "application/pdf", "title": "Selected paper version"}}


def test_explicit_zotero_attachment_preserves_native_identity_and_version(sample):
    parent = sample["snapshot"]["selected_items"][0]
    parent["attachments"] = [attachment()]
    source = sample["papers"][0]["sources"][0]
    source["attachment_key"] = "ATTACH01"
    sample["papers"][0]["sources"] = [source]
    run(sample, drive=False)
    row = outputs(sample)[0]["papers"][0]["sources"][0]
    assert row["attachment_key"] == "ATTACH01"
    assert row["attachment_version"] == 3 and row["attachment_content_type"] == "application/pdf"


@pytest.mark.parametrize("issue", ["missing", "wrong-parent", "group-library", "missing-version", "duplicate"])
def test_attachment_selector_requires_actual_unambiguous_parent_receipt(sample, issue):
    parent = sample["snapshot"]["selected_items"][0]
    parent["attachments"] = [attachment()]
    sample["papers"][0]["sources"] = [{**sample["papers"][0]["sources"][0], "attachment_key": "ATTACH01"}]
    if issue == "missing":
        parent.pop("attachments")
    elif issue == "wrong-parent":
        parent["attachments"] = [attachment(parent="OTHER001")]
    elif issue == "group-library":
        parent["attachments"][0]["library"] = {"type": "group", "id": 7}
    elif issue == "missing-version":
        parent["attachments"][0].pop("version")
    else:
        parent["attachments"].append(attachment())
    with pytest.raises(ValueError):
        run(sample, drive=False)
    assert not sample["out"].exists()


def test_two_native_attachments_of_same_parent_can_supply_distinct_versions(sample):
    parent = sample["snapshot"]["selected_items"][0]
    parent["attachments"] = [attachment(), attachment(key="ATTACH02", version=4)]
    first = sample["papers"][0]
    first["sources"] = [{**first["sources"][0], "attachment_key": "ATTACH01"}]
    first["stable_id"] = "arxiv:2401.12345v1"
    second = copy.deepcopy(first)
    second.update(paper_id="revised-paper", stable_id="arxiv:2401.12345v2")
    second["sources"][0]["attachment_key"] = "ATTACH02"
    revised = sample["root"] / "revised-paper.txt"
    revised.write_bytes(b"Verified synthetic revision with changed method.")
    second["fulltext"].update(path=str(revised), sha256=hashlib.sha256(revised.read_bytes()).hexdigest())
    sample["papers"].append(second)
    run(sample, drive=False)
    index, manifest = outputs(sample)
    assert len(index["papers"]) == len(manifest) == 2
    assert {p["sources"][0]["attachment_version"] for p in index["papers"]} == {3, 4}


@pytest.mark.parametrize("service,field", [("snapshot", "project_id"), ("snapshot", "project_revision"),
                                           ("drive", "project_id"), ("drive", "project_revision")])
def test_source_receipt_explicit_project_binding_must_match_scope(sample, service, field):
    sample[service][field] = "different-context"
    with pytest.raises(ValueError, match="receipt project identity"):
        run(sample)
    assert not sample["out"].exists()


def test_matching_project_bound_receipts_still_prepare(sample):
    for service in ("snapshot", "drive"):
        sample[service].update(project_id=sample["scope"]["project_id"], project_revision=sample["scope"]["project_revision"])
    run(sample)
    assert outputs(sample)[0]["unique_fulltext_count"] == 1


def test_drive_fulltext_requires_server_checksum_but_metadata_remains_usable(sample):
    sample["papers"][0]["sources"] = [sample["papers"][0]["sources"][1]]
    file = sample["drive"]["folders"][0]["pages"][0]["files"][0]
    file.pop("sha256Checksum")
    with pytest.raises(ValueError, match="server SHA256 or MD5"):
        run(sample, snapshot=False)
    assert not sample["out"].exists()
    sample["papers"][0].pop("fulltext")
    run(sample, snapshot=False)
    assert outputs(sample)[0]["papers"][0]["status"] == "metadata_only"


def test_drive_fulltext_can_match_md5_when_sha256_is_unavailable(sample):
    sample["papers"][0]["sources"] = [sample["papers"][0]["sources"][1]]
    file = sample["drive"]["folders"][0]["pages"][0]["files"][0]
    file.pop("sha256Checksum")
    file["md5Checksum"] = hashlib.md5(sample["full"].read_bytes()).hexdigest().upper()
    run(sample, snapshot=False)
    assert outputs(sample)[0]["papers"][0]["status"] == "fulltext"


def test_drive_fulltext_md5_conflict_is_rejected(sample):
    file = sample["drive"]["folders"][0]["pages"][0]["files"][0]
    file.pop("sha256Checksum")
    file["md5Checksum"] = "0" * 32
    with pytest.raises(ValueError, match="Drive MD5"):
        run(sample)
    assert not sample["out"].exists()

