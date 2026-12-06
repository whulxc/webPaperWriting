"""A shared source collection does not become the selected project's literature."""
from copy import deepcopy
import json
from pathlib import Path

import pytest

from paper_studio.references import corpus, library_bibliography as bib, library_store


@pytest.fixture
def selection(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    path = root / "refs.bib"
    path.write_text(
        "@article{method2024, title={A {GNSS} method}, year={2024}, doi={10.1234/method}}\n"
        "@article{title2023, title={Exact title and year}, year={2023}}\n",
        encoding="utf-8")
    scope = {"schema": corpus.SCOPE_SCHEMA, "project_id": "study", "project_revision": "library",
             "zotero_collection_keys": ["COLLECT1", "COLLECT2"], "drive_folder_ids": []}
    binding = {"project_root": str(root), "paper_root": None, "scope": scope,
               "project_bibliography": str(path)}
    def item(key, title, date, doi=None):
        data = {"itemType": "journalArticle", "title": title, "date": date,
                "collections": ["COLLECT1", "COLLECT2"]}
        if doi:
            data["DOI"] = doi
        return {"key": key, "version": 1, "data": data}
    snapshot = {"schema": "zotero-native-snapshot.v1", "library": {"type": "user", "local_id": 0},
                "project_id": "study", "project_revision": "library", "pagination_complete": True,
                "server_id_sha256": "a" * 64, "source_read": "explicit_collections",
                "collections": [{"key": "COLLECT1", "name": "Shared sources"}, {"key": "COLLECT2", "name": "Topic"}],
                "collection_parent_keys": {"COLLECT1": ["ITEM0001", "ITEM0002", "ITEM0003"],
                                           "COLLECT2": ["ITEM0001"]},
                "selected_items": [item("ITEM0001", "A GNSS method", "2024-01-01", "10.1234/method"),
                                   item("ITEM0002", "Exact title and year", "2023"),
                                   item("ITEM0003", "UNRELATED PRIVATE ARTICLE", "2024", "10.9999/unrelated")],
                "parent_keys": ["ITEM0001", "ITEM0002", "ITEM0003"],
                "identity_checks": [{"title": "UNRELATED PRIVATE ARTICLE"}]}
    return {"root": root, "path": path, "scope": scope, "binding": binding, "snapshot": snapshot}


def test_exact_project_references_preserve_real_membership_and_database_identity(selection):
    original = deepcopy(selection["snapshot"])
    result = bib.filter_snapshot(selection["scope"], selection["binding"], selection["snapshot"])
    assert result["collection_parent_keys"] == {"COLLECT1": ["ITEM0001", "ITEM0002"], "COLLECT2": ["ITEM0001"]}
    assert [row["key"] for row in result["selected_items"]] == ["ITEM0001", "ITEM0002"]
    assert result["server_id_sha256"] == original["server_id_sha256"]
    assert result["pagination_complete"] is True
    assert "UNRELATED PRIVATE ARTICLE" not in json.dumps(result)
    assert result["parent_keys"] == ["ITEM0001", "ITEM0002"]
    assert selection["snapshot"] == original
    summary = result["project_bibliography_filter"]
    assert summary["reference_count"] == summary["matched_reference_count"] == 2
    assert summary["selected_item_count"] == 2 and not summary["ambiguous"] and not summary["missing"]
    # The normal append-only library accepts the actual filtered collection relation.
    receipt = library_store.refresh_library(selection["root"] / "knowledge", selection["scope"],
                                            zotero_snapshot=result)
    catalog = json.loads((Path(receipt["version_dir"]) / "catalog.json").read_text())
    assert len(catalog["papers"]) == 2
    assert {link["project_citation_key"] for link in catalog["citation_links"]} == {"method2024", "title2023"}
    assert library_store.refresh_library(selection["root"] / "knowledge", selection["scope"],
                                         zotero_snapshot=result)["unchanged"]


def test_unconfigured_selector_returns_same_object(selection):
    binding = {k: value for k, value in selection["binding"].items() if k != "project_bibliography"}
    assert bib.filter_snapshot(selection["scope"], binding, selection["snapshot"]) is selection["snapshot"]
    assert bib.filter_snapshot(selection["scope"], selection["binding"], None) is None


def test_same_doi_multiple_items_are_pending_and_excluded(selection):
    duplicate = deepcopy(selection["snapshot"]["selected_items"][0])
    duplicate["key"] = "ITEM0004"
    selection["snapshot"]["selected_items"].append(duplicate)
    selection["snapshot"]["collection_parent_keys"]["COLLECT1"].append("ITEM0004")
    result = bib.filter_snapshot(selection["scope"], selection["binding"], selection["snapshot"])
    assert [row["key"] for row in result["selected_items"]] == ["ITEM0002"]
    ambiguity = result["project_bibliography_filter"]["ambiguous"][0]
    assert ambiguity["project_citation_key"] == "method2024"
    assert ambiguity["candidate_item_keys"] == ["ITEM0001", "ITEM0004"]


def test_title_match_needs_exact_year_and_cannot_override_different_doi(selection):
    selection["snapshot"]["selected_items"][0]["data"]["DOI"] = "10.1234/different"
    selection["snapshot"]["selected_items"][1]["data"]["date"] = "2022"
    result = bib.filter_snapshot(selection["scope"], selection["binding"], selection["snapshot"])
    assert result["selected_items"] == []
    assert len(result["project_bibliography_filter"]["missing"]) == 2


def test_new_formal_bibliography_entry_is_matched_on_next_call(selection):
    first = bib.filter_snapshot(selection["scope"], selection["binding"], selection["snapshot"])
    with selection["path"].open("a", encoding="utf-8") as stream:
        stream.write("@article{added2024,title={UNRELATED PRIVATE ARTICLE},year={2024},doi={10.9999/unrelated}}\n")
    second = bib.filter_snapshot(selection["scope"], selection["binding"], selection["snapshot"])
    assert len(first["selected_items"]) == 2 and len(second["selected_items"]) == 3
    assert first["project_bibliography_filter"]["bibliography_sha256"] != second["project_bibliography_filter"]["bibliography_sha256"]


def test_unmatched_bibliography_append_does_not_rewrite_existing_citation_links(selection):
    first = bib.filter_snapshot(selection["scope"], selection["binding"], selection["snapshot"])
    initial = library_store.refresh_library(selection["root"] / "knowledge", selection["scope"], zotero_snapshot=first)
    with selection["path"].open("a") as stream:
        stream.write("@article{missing2024,title={A currently missing paper},year={2024}}\n")
    second = bib.filter_snapshot(selection["scope"], selection["binding"], selection["snapshot"])
    replay = library_store.refresh_library(selection["root"] / "knowledge", selection["scope"], zotero_snapshot=second)
    old_catalog = json.loads((Path(initial["version_dir"]) / "catalog.json").read_text())
    new_catalog = json.loads((Path(replay["version_dir"]) / "catalog.json").read_text())
    assert new_catalog["citation_links"] == old_catalog["citation_links"]
    assert new_catalog["papers"] == old_catalog["papers"]
    assert replay["version"] != initial["version"]
    gaps = (Path(replay["version_dir"]) / "GAPS.md").read_text(encoding="utf-8")
    assert "missing2024" in gaps and "A currently missing paper" in gaps
    assert library_store.refresh_library(selection["root"] / "knowledge", selection["scope"],
                                         zotero_snapshot=second)["unchanged"]


def test_unrelated_source_changes_and_bibliography_comments_do_not_revise_the_library(selection):
    first = bib.filter_snapshot(selection["scope"], selection["binding"], selection["snapshot"])
    initial = library_store.refresh_library(selection["root"] / "knowledge", selection["scope"], zotero_snapshot=first)
    selection["snapshot"]["selected_items"][2]["version"] = 999
    selection["snapshot"]["selected_items"][2]["data"]["title"] = "DIFFERENT UNRELATED PRIVATE ARTICLE"
    with selection["path"].open("a") as stream:
        stream.write("% A formatting-only comment\n")
    second = bib.filter_snapshot(selection["scope"], selection["binding"], selection["snapshot"])
    replay = library_store.refresh_library(selection["root"] / "knowledge", selection["scope"], zotero_snapshot=second)
    assert replay["unchanged"] and replay["version"] == initial["version"]
    assert "PRIVATE ARTICLE" not in (Path(replay["version_dir"]) / "GAPS.md").read_text()


def test_ambiguous_project_reference_is_readable_in_public_gap_file(selection):
    duplicate = deepcopy(selection["snapshot"]["selected_items"][0])
    duplicate["key"] = "ITEM0004"
    selection["snapshot"]["selected_items"].append(duplicate)
    selection["snapshot"]["collection_parent_keys"]["COLLECT1"].append("ITEM0004")
    filtered = bib.filter_snapshot(selection["scope"], selection["binding"], selection["snapshot"])
    result = library_store.refresh_library(selection["root"] / "knowledge", selection["scope"], zotero_snapshot=filtered)
    gaps = (Path(result["version_dir"]) / "GAPS.md").read_text(encoding="utf-8")
    assert "有歧义" in gaps and "method2024" in gaps and "A {GNSS} method" in gaps and "10.1234/method" in gaps
    catalog = json.loads((Path(result["version_dir"]) / "catalog.json").read_text())
    assert "candidate_item_keys" not in json.dumps(catalog["bibliography_selection"])


def test_native_project_reference_index_schema_is_supported(selection):
    path = selection["root"] / "reference_index.json"
    path.write_text(json.dumps({"schema": bib.INDEX_SCHEMA, "entries": [
        {"project_citation_key": "native-key", "doi": "10.1234/method",
         "metadata": {"title": "A GNSS method", "year": "2024"},
         "zotero_item_key": None, "metadata_status": "parsed_local_unverified"}]}))
    selection["binding"]["project_bibliography"] = str(path)
    result = bib.filter_snapshot(selection["scope"], selection["binding"], selection["snapshot"])
    assert result["project_bibliography_filter"]["matched"][0]["project_citation_key"] == "native-key"
    assert result["project_bibliography_filter"]["bibliography_kind"] == bib.INDEX_SCHEMA


@pytest.mark.parametrize("broken", ["missing_root", "incomplete", "missing_item", "wrong_project", "outside_item"])
def test_incomplete_or_cross_scope_snapshot_cannot_be_filtered_as_complete(selection, broken):
    snap = selection["snapshot"]
    if broken == "missing_root":
        del snap["collection_parent_keys"]["COLLECT2"]
    elif broken == "incomplete":
        snap["pagination_complete"] = False
    elif broken == "missing_item":
        snap["selected_items"].pop()
    elif broken == "wrong_project":
        snap["project_id"] = "other"
    else:
        extra = deepcopy(snap["selected_items"][0])
        extra["key"] = "OTHER001"
        snap["selected_items"].append(extra)
    with pytest.raises(ValueError):
        bib.filter_snapshot(selection["scope"], selection["binding"], snap)


def test_reference_file_outside_bound_project_is_rejected(selection, tmp_path):
    path = tmp_path / "other.bib"
    path.write_text("@article{other,title={Other},year={2024}}")
    selection["binding"]["project_bibliography"] = str(path)
    with pytest.raises(ValueError, match="bound research"):
        bib.filter_snapshot(selection["scope"], selection["binding"], selection["snapshot"])


def test_duplicate_project_key_with_conflicting_identity_is_rejected(selection):
    with selection["path"].open("a") as stream:
        stream.write("@article{method2024,title={Another work},year={2024}}")
    with pytest.raises(ValueError, match="conflicting bibliography"):
        bib.filter_snapshot(selection["scope"], selection["binding"], selection["snapshot"])


def test_exact_title_normalization_handles_latex_punctuation_and_case(selection):
    selection["path"].write_text('@article{x,title={{EXACT} title \\& year},year={2023}}')
    selection["snapshot"]["selected_items"][1]["data"]["title"] = "Exact title & year"
    result = bib.filter_snapshot(selection["scope"], selection["binding"], selection["snapshot"])
    assert [row["key"] for row in result["selected_items"]] == ["ITEM0002"]


def test_wrong_json_schema_does_not_get_treated_as_a_reference_index(selection):
    path = selection["root"] / "random.json"
    path.write_text('{"entries": []}')
    selection["binding"]["project_bibliography"] = str(path)
    with pytest.raises(ValueError, match="Unsupported"):
        bib.filter_snapshot(selection["scope"], selection["binding"], selection["snapshot"])
