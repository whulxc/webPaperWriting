"""Source readers must enforce exact collection/folder scope and complete pages."""
from copy import deepcopy
import json
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest

from paper_studio.references import corpus_observe as observe


@pytest.fixture
def scope(tmp_path):
    value = {"schema": "paper-studio.literature-scope.v1", "project_id": "study-one",
             "project_revision": "revision-one", "zotero_collection_keys": ["COLLECT1"],
             "drive_folder_ids": ["selected-folder"]}
    path = tmp_path / "scope.json"
    path.write_text(json.dumps(value))
    return path


def item(key="ITEM0001", version=1):
    return {"key": key, "version": version,
            "data": {"itemType": "journalArticle", "title": "Selected study",
                     "collections": ["COLLECT1"], "DOI": "10.1234/test"}}


class ZoteroReader:
    def __init__(self, rows=None, complete=True):
        self.calls = []
        self.rows = [item()] if rows is None else rows
        self.complete = complete

    def get(self, route):
        self.calls.append(("get", route))
        if route == "/api/":
            return {}, {}
        assert route == "/api/users/0/collections/COLLECT1"
        return {"key": "COLLECT1", "version": 2, "name": "Selected"}, {}

    def pages(self, route, params, cap):
        self.calls.append(("pages", route, params, cap))
        assert route == "/api/users/0/collections/COLLECT1/items/top"
        return self.rows, self.complete


@pytest.fixture
def zotero_engine(monkeypatch):
    engine = SimpleNamespace(KEY=r"[A-Z0-9]{8}", BIBLIOGRAPHIC_TYPES="journalArticle",
                             assert_local_library=lambda value: None,
                             collection_view=deepcopy, safe_item=deepcopy)
    monkeypatch.setattr(observe, "_zotero_engine", lambda directory: engine)
    return engine


def test_zotero_reads_only_selected_collections_and_writes_native_membership(scope, tmp_path, zotero_engine):
    reader = ZoteroReader()
    target = tmp_path / "zotero.json"
    result = observe.observe_zotero(scope, tmp_path, target, reader=reader)
    receipt = json.loads(target.read_text())
    assert result["items"] == 1
    assert receipt["schema"] == "zotero-native-snapshot.v1"
    assert receipt["collection_parent_keys"] == {"COLLECT1": ["ITEM0001"]}
    assert receipt["selected_items"][0]["version"] == 1
    assert receipt["subtree_expansion"] is False and receipt["library_writes"] == 0
    assert [call[1] for call in reader.calls] == ["/api/", "/api/users/0/collections/COLLECT1",
                                                "/api/users/0/collections/COLLECT1/items/top"]


@pytest.mark.parametrize("rows,complete,match", [
    ([item()], False, "pagination"),
    ([{**item(), "version": None}], True, "version"),
    ([{**item(), "library": {"type": "group", "id": 123}}], True, "library"),
    ([{**item(), "data": {"itemType": "journalArticle", "collections": ["OTHER001"]}}], True, "belong"),
    ([item(), item()], True, "duplicate"),
])
def test_zotero_rejects_incomplete_or_mismatched_source(scope, tmp_path, zotero_engine, rows, complete, match):
    target = tmp_path / "zotero.json"
    with pytest.raises(ValueError, match=match):
        observe.observe_zotero(scope, tmp_path, target, reader=ZoteroReader(rows, complete))
    assert not target.exists()


def drive_file(key="FILE1", **changes):
    return {"id": key, "name": "paper.pdf", "parents": ["selected-folder"], "trashed": False,
            "mimeType": "application/pdf", "version": "12", "size": "100", **changes}


class Drive:
    def __init__(self, pages=None, drive_id=None):
        self.pages = iter(pages if pages is not None else [{"files": [drive_file()], "nextPageToken": "next"},
                                                         {"files": [drive_file("FILE2")]}])
        self.calls = []
        self.drive_id = drive_id

    def request(self, method, path):
        assert method == "GET"
        self.calls.append((method, path))
        if path.startswith("drive/v3/files/selected-folder?"):
            return {"id": "selected-folder", "mimeType": "application/vnd.google-apps.folder", "trashed": False,
                    **({"driveId": self.drive_id} if self.drive_id is not None else {})}
        assert path.startswith("drive/v3/files?")
        return next(self.pages)


@pytest.fixture
def project_config(monkeypatch, tmp_path):
    monkeypatch.setattr(observe, "load_config", lambda path: {"project_id": "study-one"})
    return tmp_path / "config.json"


def test_drive_reads_only_exact_folder_and_finishes_pagination(scope, tmp_path, project_config):
    drive = Drive()
    target = tmp_path / "drive.json"
    result = observe.observe_drive(scope, project_config, target, drive=drive)
    receipt = json.loads(target.read_text())
    assert result["files"] == 2
    assert receipt["schema"] == "paper-studio.drive-listing.v1"
    assert receipt["project_id"] == "study-one" and receipt["project_revision"] == "revision-one"
    assert receipt["folders"][0]["folder_id"] == "selected-folder"
    assert len(receipt["folders"][0]["pages"]) == 2
    queries = [parse_qs(urlsplit(path).query) for _, path in drive.calls[1:]]
    assert all(q["q"] == ["'selected-folder' in parents and trashed=false"] for q in queries)
    assert all(q["corpora"] == ["user"] and "driveId" not in q for q in queries)
    assert all(page["incompleteSearch"] is False for page in receipt["folders"][0]["pages"])
    assert "pageToken" not in queries[0] and queries[1]["pageToken"] == ["next"]


@pytest.mark.parametrize("pages,match", [
    ([{"files": [], "incompleteSearch": True}], "incomplete"),
    ([{"files": [], "incompleteSearch": "false"}], "boolean"),
    ([{"files": [], "incompleteSearch": 0}], "boolean"),
    ([{"files": [], "incompleteSearch": None}], "boolean"),
    ([{"files": [drive_file(parents=["different-folder"])]}], "outside"),
    ([{"files": [drive_file(version=None)]}], "version"),
    ([{"files": [drive_file()], "nextPageToken": "repeated"},
      {"files": [], "nextPageToken": "repeated"}], "repeated"),
    ([{"files": [drive_file(), drive_file()]}], "repeated"),
])
def test_drive_rejects_scope_or_pagination_ambiguity(scope, tmp_path, project_config, pages, match):
    target = tmp_path / "drive.json"
    with pytest.raises(ValueError, match=match):
        observe.observe_drive(scope, project_config, target, drive=Drive(pages))
    assert not target.exists()


def test_drive_lists_shortcut_metadata_without_following_target(scope, tmp_path, project_config):
    shortcut = drive_file(mimeType="application/vnd.google-apps.shortcut",
                          shortcutDetails={"targetId": "PRIVATE_TARGET", "targetMimeType": "application/pdf"})
    drive = Drive([{"files": [shortcut]}])
    observe.observe_drive(scope, project_config, tmp_path / "drive.json", drive=drive)
    assert len(drive.calls) == 2
    assert all("PRIVATE_TARGET" not in call[1] for call in drive.calls)


def test_drive_uses_one_explicit_shared_drive_corpus(scope, tmp_path, project_config):
    drive = Drive(drive_id="shared-drive-one")
    observe.observe_drive(scope, project_config, tmp_path / "drive.json", drive=drive)
    metadata_query = parse_qs(urlsplit(drive.calls[0][1]).query)
    assert "driveId" in metadata_query["fields"][0]
    queries = [parse_qs(urlsplit(path).query) for _, path in drive.calls[1:]]
    assert all(q["corpora"] == ["drive"] and q["driveId"] == ["shared-drive-one"] for q in queries)


def test_observer_cli_reports_relative_output_without_a_traceback(scope, tmp_path, capsys):
    args = SimpleNamespace(observer="observe-zotero", scope=scope,
                           engine_scripts=tmp_path, output=Path("relative.json"))
    assert observe.run_cli(args) == 1
    error = capsys.readouterr().err
    assert "BOOTSTRAP_PATH_INVALID" in error and "Traceback" not in error


def test_observed_drive_receipt_prepares_a_scoped_corpus(scope, tmp_path, project_config):
    from paper_studio.references.corpus import prepare
    target = tmp_path / "drive.json"
    observe.observe_drive(scope, project_config, target, drive=Drive([{"files": [drive_file()]}]))
    selection = [{"paper_id": "selected-paper", "citation": "Selected Study (2026)",
                  "doi": "10.1234/test", "sources": [{"kind": "drive", "file_id": "FILE1",
                                                          "parent_id": "selected-folder"}]}]
    selection_path = tmp_path / "selection.json"
    selection_path.write_text(json.dumps(selection))
    result = prepare(scope, selection_path, tmp_path / "bundle", drive_listing=target)
    assert result["ok"] is True and result["papers"] == 1
    index = json.loads((tmp_path / "bundle/chat/reading-index.json").read_text())
    assert index["papers"][0]["sources"][0]["version"] == "12"


def test_existing_receipt_is_preserved_without_source_reads(scope, tmp_path, project_config):
    target = tmp_path / "drive.json"
    target.write_text("original")
    drive = Drive()
    with pytest.raises(ValueError, match="already exists"):
        observe.observe_drive(scope, project_config, target, drive=drive)
    assert target.read_text() == "original" and drive.calls == []


def test_drive_requires_same_project_before_source_reads(scope, tmp_path, project_config, monkeypatch):
    monkeypatch.setattr(observe, "load_config", lambda path: {"project_id": "other-study"})
    drive = Drive()
    with pytest.raises(observe.StudioError, match="not bound"):
        observe.observe_drive(scope, project_config, tmp_path / "drive.json", drive=drive)
    assert drive.calls == []


def test_observer_commands_bind_their_handlers(tmp_path):
    import argparse
    parser = argparse.ArgumentParser()
    observe.add_observe_commands(parser.add_subparsers(required=True))
    args = parser.parse_args(["observe-drive", "--scope", str(tmp_path / "scope.json"),
                             "--connection-config", str(tmp_path / "config.json"), "--output", str(tmp_path / "new.json")])
    assert args.action_handler is observe.run_cli and args.observer == "observe-drive"
