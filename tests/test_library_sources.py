"""Source refresh and selected fulltext intake stay project- and version-bound."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from paper_studio.references import corpus, library_sources as sources


def put(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value), encoding="utf-8")


@pytest.fixture
def scope():
    return {"schema": corpus.SCOPE_SCHEMA, "project_id": "study", "project_revision": "code-r1",
            "zotero_collection_keys": ["COLL0001"], "drive_folder_ids": ["folder-one"]}


def snapshot(scope):
    return {"schema": "zotero-native-snapshot.v1", "project_id": scope["project_id"],
            "project_revision": scope["project_revision"], "library": {"type": "user", "local_id": 0},
            "collection_parent_keys": {"COLL0001": ["ITEM0001"]},
            "selected_items": [{"key": "ITEM0001", "version": 3,
                                "data": {"itemType": "journalArticle", "title": "Real selected record",
                                         "DOI": "10.1234/selected", "collections": ["COLL0001"]}}]}


PDF = b"%PDF-1.4\noriginal selected PDF bytes\n%%EOF\n"


def drive_meta():
    return {"id": "paper-file", "name": "selected.pdf", "mimeType": "application/pdf",
            "parents": ["folder-one"], "trashed": False, "version": "3", "size": str(len(PDF)),
            "sha256Checksum": hashlib.sha256(PDF).hexdigest(), "md5Checksum": hashlib.md5(PDF).hexdigest()}


def listing(scope):
    return {"schema": corpus.DRIVE_SCHEMA, "project_id": scope["project_id"],
            "project_revision": scope["project_revision"],
            "folders": [{"folder_id": "folder-one", "pages": [
                {"files": [drive_meta()], "incompleteSearch": False}]}]}


def catalog(scope, kind="drive"):
    source = ({"kind": "drive", "file_id": "paper-file", "parent_id": "folder-one", **{
        k: drive_meta()[k] for k in ("version", "sha256Checksum", "md5Checksum", "size")}}
        if kind == "drive" else {"kind": "zotero", "item_key": "ITEM0001", "collection_key": "COLL0001",
                                 "item_version": 3})
    return {"project_id": scope["project_id"], "scope": scope, "source_links": [], "papers": [
        {"paper_id": "paper-one", "citation": "Selected original study", "doi": "10.1234/selected",
         "stable_id": None, "sources": [source], "status": "metadata_only"}]}


def test_collect_refreshes_both_sources_and_persists_receipts(scope, tmp_path, monkeypatch):
    calls = []
    def zotero(scope_arg, binding, workdir, action):
        calls.append(("zotero", action))
        return snapshot(scope_arg)
    def drive(scope_path, connection, output):
        calls.append(("drive", connection))
        put(output, listing(scope))
    monkeypatch.setattr(sources, "_with_zotero_host", zotero)
    monkeypatch.setattr(sources.corpus_observe, "observe_drive", drive)
    found_z, found_d = sources.collect_sources(scope, {"connection_config": "/private/config"}, tmp_path)
    assert found_z["project_id"] == "study" and found_d["project_id"] == "study"
    assert calls == [("zotero", "observe"), ("drive", "/private/config")]


def test_collect_does_not_return_half_refresh_on_drive_failure(scope, tmp_path, monkeypatch):
    monkeypatch.setattr(sources, "_with_zotero_host", lambda *a: snapshot(scope))
    def unavailable(*args):
        raise sources.SourceUnavailable("DRIVE_OFFLINE", "Drive is unavailable")
    monkeypatch.setattr(sources.corpus_observe, "observe_drive", unavailable)
    with pytest.raises(sources.SourceUnavailable, match="Drive is unavailable"):
        sources.collect_sources(scope, {"connection_config": "/private/config"}, tmp_path)


class Drive:
    def __init__(self, changed=False, corrupt=False):
        self.calls = []
        self.meta_calls = 0
        self.changed, self.corrupt = changed, corrupt
    def request(self, method, path):
        assert method == "GET"
        self.calls.append(path)
        self.meta_calls += 1
        return {**drive_meta(), **({"version": "4"} if self.changed and self.meta_calls > 1 else {})}
    def exchange(self, method, url, **kwargs):
        assert method == "GET" and "/files/paper-file?" in url and kwargs["headers"]["Range"] == f"bytes=0-{len(PDF)-1}"
        body = PDF[:-1] + b"X" if self.corrupt else PDF
        return 206, {"Content-Range": f"bytes 0-{len(PDF)-1}/{len(PDF)}"}, body


def test_selected_drive_pdf_is_downloaded_into_real_prepare_bundle(scope, tmp_path, monkeypatch):
    client = Drive()
    monkeypatch.setattr(sources, "_drive", lambda binding, pid: client)
    result = sources.prepare_question_bundle(scope, {"share_excerpt_paper_ids": ["paper-one"]},
                                             catalog(scope), ["paper-one"], tmp_path,
                                             zotero_snapshot=snapshot(scope), drive_listing=listing(scope))
    assert result["fulltext_count"] == 1 and result["issues"] == []
    rows = json.loads((Path(result["bundle"]) / "local/selected-fulltexts.json").read_text())
    assert rows[0]["sha256"] == hashlib.sha256(PDF).hexdigest()
    assert rows[0]["share_excerpt"] is True
    public = (Path(result["bundle"]) / "chat/reading-index.json").read_text()
    assert str(tmp_path) not in public
    assert Path(rows[0]["path"]).read_bytes() == PDF


@pytest.mark.parametrize("changed,corrupt,code", [(True, False, "DRIVE_VERSION_CHANGED"),
                                                (False, True, "DRIVE_FULLTEXT_CHANGED")])
def test_changed_or_corrupt_remote_fulltext_becomes_specific_gap(scope, tmp_path, monkeypatch, changed, corrupt, code):
    monkeypatch.setattr(sources, "_drive", lambda *args: Drive(changed, corrupt))
    result = sources.prepare_question_bundle(scope, {}, catalog(scope), ["paper-one"], tmp_path,
                                             zotero_snapshot=snapshot(scope), drive_listing=listing(scope))
    assert result["fulltext_count"] == 0
    assert result["issues"][0]["code"] == code
    assert json.loads((Path(result["bundle"]) / "local/selected-fulltexts.json").read_text()) == []


def test_catalog_remote_version_change_is_not_silently_replaced(scope, tmp_path, monkeypatch):
    cat = catalog(scope)
    cat["papers"][0]["sources"][0]["version"] = "2"
    monkeypatch.setattr(sources, "_drive", lambda *a: pytest.fail("Changed source must not be downloaded"))
    result = sources.prepare_question_bundle(scope, {}, cat, ["paper-one"], tmp_path,
                                             zotero_snapshot=snapshot(scope), drive_listing=listing(scope))
    assert result["bundle"] is None
    assert result["issues"][0]["code"] == "DRIVE_VERSION_CHANGED"


def test_registered_pdf_is_verified_locally_without_remote_download(scope, tmp_path, monkeypatch):
    original = tmp_path / "selected.pdf"
    original.write_bytes(PDF)
    registry = tmp_path / "registry.json"
    put(registry, {"schema": "paper-studio.fulltext-registry.v1", "project_id": "study", "files": [
        {"paper_id": "paper-one", "path": str(original), "sha256": hashlib.sha256(PDF).hexdigest(),
         "legal_basis": "Author-selected project copy", "fulltext_verified": True}]})
    monkeypatch.setattr(sources, "_drive", lambda *a: pytest.fail("Registered PDF needs no download"))
    result = sources.prepare_question_bundle(scope, {"fulltext_registry": str(registry)},
                                             catalog(scope), ["paper-one"], tmp_path / "question",
                                             zotero_snapshot=snapshot(scope), drive_listing=listing(scope))
    row = json.loads((Path(result["bundle"]) / "local/selected-fulltexts.json").read_text())[0]
    assert row["share_excerpt"] is False


def test_registry_other_project_is_rejected(scope, tmp_path):
    registry = tmp_path / "registry.json"
    put(registry, {"schema": "paper-studio.fulltext-registry.v1", "project_id": "another", "files": []})
    with pytest.raises(sources.SourceUnavailable, match="another project"):
        sources.prepare_question_bundle(scope, {"fulltext_registry": str(registry)}, catalog(scope),
                                         ["paper-one"], tmp_path / "question",
                                         zotero_snapshot=snapshot(scope), drive_listing=listing(scope))


def attachment(raw_path):
    return {"path": str(raw_path), "source": {"kind": "zotero", "item_key": "ITEM0001",
             "collection_key": "COLL0001", "attachment_key": "ATTACH01"},
            "attachment": {"key": "ATTACH01", "version": 2, "data": {"itemType": "attachment",
             "parentItem": "ITEM0001", "contentType": "application/pdf", "md5": hashlib.md5(PDF).hexdigest()}}}


def test_selected_zotero_attachment_acquires_fulltext_and_parent_provenance(scope, tmp_path, monkeypatch):
    original = tmp_path / "zotero-selected.pdf"
    original.write_bytes(PDF)
    monkeypatch.setattr(sources, "_with_zotero_host", lambda *a: attachment(original))
    result = sources.prepare_question_bundle(scope, {}, catalog(scope, "zotero"), ["paper-one"],
                                             tmp_path / "question", zotero_snapshot=snapshot(scope),
                                             drive_listing=listing(scope))
    assert result["fulltext_count"] == 1 and result["issues"] == []
    public = json.loads((Path(result["bundle"]) / "chat/reading-index.json").read_text())
    assert public["papers"][0]["sources"][0]["attachment_key"] == "ATTACH01"
    assert public["papers"][0]["sources"][0]["attachment_version"] == 2
    receipt = json.loads((tmp_path / "question/private-intake/paper-one-zotero-attachment.json").read_text())
    assert receipt["attachment"]["key"] == "ATTACH01"


def test_attachment_choice_is_preserved_as_gap(scope, tmp_path, monkeypatch):
    def ambiguous(*args):
        raise sources.SourceUnavailable("ZOTERO_ATTACHMENT_CHOICE_REQUIRED", "Choose the main PDF")
    monkeypatch.setattr(sources, "_with_zotero_host", ambiguous)
    result = sources.prepare_question_bundle(scope, {}, catalog(scope, "zotero"), ["paper-one"], tmp_path,
                                             zotero_snapshot=snapshot(scope), drive_listing=listing(scope))
    assert result["fulltext_count"] == 0
    assert result["issues"][0]["code"] == "ZOTERO_ATTACHMENT_CHOICE_REQUIRED"


def test_zotero_auto_host_uses_windows_only_for_unavailable_wsl_loopback(scope, tmp_path, monkeypatch):
    from urllib.error import URLError
    monkeypatch.setattr(sources, "_is_wsl", lambda: True)
    def offline(*args):
        raise URLError(ConnectionRefusedError())
    monkeypatch.setattr(sources, "_observe_zotero", offline)
    monkeypatch.setattr(sources, "_windows_reply", lambda payload: snapshot(payload["scope"]))
    assert sources._with_zotero_host(scope, {}, tmp_path, "observe")["project_id"] == "study"


def test_zotero_permission_error_remains_with_host(scope, tmp_path, monkeypatch):
    from urllib.error import HTTPError
    monkeypatch.setattr(sources, "_is_wsl", lambda: True)
    def denied(*args):
        raise HTTPError("http://127.0.0.1:23119/api/", 403, "Disabled", {}, None)
    monkeypatch.setattr(sources, "_observe_zotero", denied)
    monkeypatch.setattr(sources, "_windows_reply", lambda *a: pytest.fail("No fallback for denied access"))
    with pytest.raises(sources.SourceUnavailable, match="enable its local read API"):
        sources._with_zotero_host(scope, {}, tmp_path, "observe")


class LocationResponse:
    status = 200
    headers = {"Zotero-Server-ID": "local-test-server"}
    def __init__(self, url, location):
        self.url, self.location = url, location
    def geturl(self):
        return self.url
    def read(self, limit):
        return self.location.encode("utf-8")
    def __enter__(self):
        return self
    def __exit__(self, *args):
        pass


class Reader:
    def __init__(self, location, *, ambiguous=False):
        self.base, self.server_id = "http://127.0.0.1:23119", "local-test-server"
        self.parents, self.calls = set(), []
        self.location, self.ambiguous = location, ambiguous
        self.opener = self
    def get(self, route):
        assert route == "/api/"
        return {}, {}
    def pages(self, route, params, cap):
        self.calls.append(route)
        if "/collections/" in route:
            return snapshot({"project_id": "study", "project_revision": "r"})["selected_items"], True
        assert route == "/api/users/0/items/ITEM0001/children" and self.parents == {"ITEM0001"}
        row = attachment(Path("/unused"))["attachment"]
        other = {**deepcopy(row), "key": "ATTACH02"}
        return [row, other] if self.ambiguous else [row], True
    def open(self, request, timeout):
        assert request.get_method() == "GET"
        assert request.full_url == "http://127.0.0.1:23119/api/users/0/items/ATTACH01/file/view/url"
        self.calls.append(request.full_url)
        return LocationResponse(request.full_url, self.location)


@pytest.mark.parametrize("ambiguous,location,expected", [
    (False, "file:///tmp/selected.pdf", None),
    (True, "file:///tmp/selected.pdf", "ZOTERO_ATTACHMENT_CHOICE_REQUIRED"),
    (False, "https://external.invalid/private.pdf", "ZOTERO_FILE_UNAVAILABLE"),
    (False, "file://other-host/private.pdf", "ZOTERO_FILE_UNAVAILABLE"),
])
def test_native_zotero_file_url_is_limited_to_selected_parent(scope, tmp_path, monkeypatch, ambiguous, location, expected):
    if location == "file:///tmp/selected.pdf":
        target = tmp_path / "selected.pdf"
        target.write_bytes(PDF)
        location = target.as_uri()
    reader = Reader(location, ambiguous=ambiguous)
    engine = SimpleNamespace(Reader=lambda *a, **k: reader, BIBLIOGRAPHIC_TYPES="journalArticle",
                             safe_item=lambda row: row)
    monkeypatch.setattr(sources, "_engine", lambda binding: tmp_path)
    monkeypatch.setattr(sources.corpus_observe, "_zotero_engine", lambda directory: engine)
    source = {"kind": "zotero", "collection_key": "COLL0001", "item_key": "ITEM0001", "item_version": 3}
    if expected:
        with pytest.raises(sources.SourceUnavailable) as error:
            sources._zotero_attachment(scope, {}, source)
        assert error.value.code == expected
    else:
        result = sources._zotero_attachment(scope, {}, source)
        assert result["source"]["attachment_key"] == "ATTACH01"
        assert Path(result["path"]).name == "selected.pdf"
        assert len(reader.calls) == 4


def test_selected_attachment_alias_resolves_and_copies_only_verified_bytes(scope, tmp_path, monkeypatch):
    target = tmp_path / "actual" / "selected.pdf"
    target.parent.mkdir()
    target.write_bytes(PDF)
    alias = tmp_path / "drive-alias"
    try:
        alias.symlink_to(target.parent, target_is_directory=True)
    except OSError:
        pytest.skip("Directory links need host support")
    reader = Reader((alias / "selected.pdf").as_uri())
    engine = SimpleNamespace(Reader=lambda *a, **k: reader, BIBLIOGRAPHIC_TYPES="journalArticle",
                             safe_item=lambda row: row)
    monkeypatch.setattr(sources, "_engine", lambda binding: tmp_path)
    monkeypatch.setattr(sources.corpus_observe, "_zotero_engine", lambda directory: engine)
    source = {"kind": "zotero", "collection_key": "COLL0001", "item_key": "ITEM0001", "item_version": 3}
    result = sources._zotero_attachment(scope, {}, source, workdir=tmp_path / "private")
    assert Path(result["path"]).read_bytes() == PDF
    assert result["source_path"] == str(target.resolve())
    assert result["source_sha256"] == hashlib.sha256(PDF).hexdigest()
    assert Path(result["path"]).is_relative_to(tmp_path / "private")


def test_local_user_alias_projects_native_online_library_id(scope, tmp_path, monkeypatch):
    target = tmp_path / "selected.pdf"
    target.write_bytes(PDF)
    reader = Reader(target.as_uri())
    old_pages = reader.pages
    def pages(route, params, cap):
        rows, complete = old_pages(route, params, cap)
        if "/children" in route:
            rows = [{**row, "library": {"type": "user", "id": 123456}} for row in rows]
        return rows, complete
    reader.pages = pages
    engine = SimpleNamespace(Reader=lambda *a, **k: reader, BIBLIOGRAPHIC_TYPES="journalArticle",
                             safe_item=lambda row: row)
    monkeypatch.setattr(sources, "_engine", lambda binding: tmp_path)
    monkeypatch.setattr(sources.corpus_observe, "_zotero_engine", lambda directory: engine)
    source = {"kind": "zotero", "collection_key": "COLL0001", "item_key": "ITEM0001", "item_version": 3}
    result = sources._zotero_attachment(scope, {}, source)
    assert result["native_library_identity"] == {"type": "user", "id": 123456}
    assert "library" not in result["attachment"]


def test_registered_fulltext_missing_is_reported_as_gap(scope, tmp_path):
    registry = tmp_path / "registry.json"
    put(registry, {"schema": "paper-studio.fulltext-registry.v1", "project_id": "study", "files": [
        {"paper_id": "paper-one", "path": str(tmp_path / "missing.pdf"), "sha256": "0" * 64,
         "legal_basis": "Author-selected copy", "fulltext_verified": True}]})
    result = sources.prepare_question_bundle(scope, {"fulltext_registry": str(registry)}, catalog(scope),
                                             ["paper-one"], tmp_path / "question",
                                             zotero_snapshot=snapshot(scope), drive_listing=listing(scope))
    assert result["fulltext_count"] == 0
    assert result["issues"][0]["code"] == "FULLTEXT_UNAVAILABLE"


def test_native_google_document_retains_explicit_pdf_export_gap(scope, tmp_path):
    rows = listing(scope)
    rows["folders"][0]["pages"][0]["files"][0]["mimeType"] = "application/vnd.google-apps.document"
    result = sources.prepare_question_bundle(scope, {}, catalog(scope), ["paper-one"], tmp_path,
                                             zotero_snapshot=snapshot(scope), drive_listing=rows)
    assert result["bundle"] is None and result["issues"][0]["code"] == "PDF_EXPORT_REQUIRED"
