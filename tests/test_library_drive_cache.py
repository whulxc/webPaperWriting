"""Drive connector downloads are admitted only by the project's actual source identity."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path

import pytest

from paper_studio.references import corpus, library_drive_cache as cache, library_sources, library_store


@pytest.fixture
def study(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    private = tmp_path / "private"
    knowledge = project / "research-analysis/literature"
    scope = {"schema": corpus.SCOPE_SCHEMA, "project_id": "drive-study", "project_revision": "library",
             "zotero_collection_keys": [], "drive_folder_ids": ["source-folder"]}
    raw = b"%PDF-1.4\nOriginal byte-verified transport fixture.\n"
    pdf = tmp_path / "connector-download.pdf"
    pdf.write_bytes(raw)
    row = {"id": "actual-file", "name": "article.pdf", "parents": ["source-folder"], "trashed": False,
           "mimeType": "application/pdf", "version": "2", "size": str(len(raw)),
           "sha256Checksum": hashlib.sha256(raw).hexdigest(), "md5Checksum": hashlib.md5(raw).hexdigest()}
    listing = {"schema": corpus.DRIVE_SCHEMA, "folders": [
        {"folder_id": "source-folder", "pages": [{"incompleteSearch": False, "files": [row]}]}]}
    library_store.refresh_library(knowledge, scope, drive_listing=listing)
    binding = {"scope": scope, "project_root": str(project), "knowledge_root": str(knowledge),
               "state_root": str(private)}
    return {"binding": binding, "pdf": pdf, "raw": raw, "row": row, "listing": listing}


def test_selected_pdf_cached_privately_without_oauth_and_replay_is_stable(study):
    result = cache.cache_pdf(study["binding"], "actual-file", study["pdf"])
    registry = Path(result["registry"])
    before = registry.read_bytes()
    assert result["project_id"] == "drive-study"
    assert Path(result["path"]).read_bytes() == study["raw"]
    assert result["share_excerpt"] is False and not result["reused"]
    repeated = cache.cache_pdf(study["binding"], "actual-file", study["pdf"])
    assert repeated["reused"] and registry.read_bytes() == before
    entry = library_sources._registry(study["binding"], "drive-study")[result["paper_id"]]
    assert entry["source"] == {"kind": "drive", "file_id": "actual-file", "parent_id": "source-folder"}
    assert entry["share_excerpt"] is False


@pytest.mark.parametrize("change", ["wrong_id", "changed_bytes", "not_pdf", "wrong_project", "private_inside_project"])
def test_unmatched_source_or_bytes_cannot_enter_automatic_registry(study, change):
    file_id = "actual-file"
    if change == "wrong_id":
        file_id = "same-name-other-file"
    elif change == "changed_bytes":
        study["pdf"].write_bytes(b"%PDF-1.4\nChanged version")
    elif change == "not_pdf":
        study["pdf"].write_bytes(b"<html>login challenge</html>")
    elif change == "wrong_project":
        study["binding"]["scope"]["project_id"] = "other"
    else:
        study["binding"]["state_root"] = str(Path(study["binding"]["project_root"]) / "private")
    with pytest.raises(ValueError):
        cache.cache_pdf(study["binding"], file_id, study["pdf"])
    assert not (Path(study["binding"]["state_root"]) / cache.REGISTRY).exists()


def test_catalogue_integrity_checked_before_cache_admission(study):
    root = Path(study["binding"]["knowledge_root"])
    current = json.loads((root / "CURRENT.json").read_text())
    catalog = root / "versions" / current["version"] / "catalog.json"
    catalog.write_bytes(catalog.read_bytes() + b" ")
    with pytest.raises(ValueError, match="Immutable"):
        cache.cache_pdf(study["binding"], "actual-file", study["pdf"])


def test_automatic_registry_is_used_by_actual_question_preparation(study, tmp_path):
    result = cache.cache_pdf(study["binding"], "actual-file", study["pdf"])
    _, catalog, _ = library_store._load_current(Path(study["binding"]["knowledge_root"]))
    prepared = library_sources.prepare_question_bundle(
        study["binding"]["scope"], study["binding"], catalog, [result["paper_id"]],
        tmp_path / "question", drive_listing=study["listing"])
    assert prepared["fulltext_count"] == 1
    selected = json.loads((Path(prepared["bundle"]) / "local/selected-fulltexts.json").read_text())
    assert selected[0]["sha256"] == result["sha256"] and selected[0]["share_excerpt"] is False


def test_explicit_registry_preserved_and_preferred_for_same_verified_bytes(study, tmp_path):
    result = cache.cache_pdf(study["binding"], "actual-file", study["pdf"])
    auto = json.loads(Path(result["registry"]).read_text())
    explicit = tmp_path / "original-registry.json"
    row = {**deepcopy(auto["files"][0]), "path": str(study["pdf"]), "share_excerpt": True}
    explicit.write_text(json.dumps({"schema": cache.REGISTRY_SCHEMA, "project_id": "drive-study", "files": [row]}))
    original_bytes = explicit.read_bytes()
    study["binding"]["fulltext_registry"] = str(explicit)
    merged = library_sources._registry(study["binding"], "drive-study")
    assert merged[result["paper_id"]]["path"] == str(study["pdf"])
    assert merged[result["paper_id"]]["share_excerpt"] is True
    assert explicit.read_bytes() == original_bytes


def test_differing_explicit_and_automatic_versions_report_conflict(study, tmp_path):
    result = cache.cache_pdf(study["binding"], "actual-file", study["pdf"])
    explicit = tmp_path / "original-registry.json"
    row = {**json.loads(Path(result["registry"]).read_text())["files"][0], "sha256": "b" * 64}
    explicit.write_text(json.dumps({"schema": cache.REGISTRY_SCHEMA, "project_id": "drive-study", "files": [row]}))
    before = explicit.read_bytes(), Path(result["registry"]).read_bytes()
    study["binding"]["fulltext_registry"] = str(explicit)
    with pytest.raises(library_sources.SourceUnavailable) as failure:
        library_sources._registry(study["binding"], "drive-study")
    assert failure.value.code == "FULLTEXT_REGISTRY_CONFLICT"
    assert (explicit.read_bytes(), Path(result["registry"]).read_bytes()) == before


def test_private_cached_bytes_changed_does_not_get_overwritten(study):
    result = cache.cache_pdf(study["binding"], "actual-file", study["pdf"])
    cached = Path(result["path"])
    cached.write_bytes(b"manually changed local file")
    before = Path(result["registry"]).read_bytes()
    with pytest.raises(ValueError, match="cached PDF changed"):
        cache.cache_pdf(study["binding"], "actual-file", study["pdf"])
    assert cached.read_bytes() == b"manually changed local file"
    assert Path(result["registry"]).read_bytes() == before


def test_interrupted_registry_write_reuses_original_private_copy(study, monkeypatch):
    real = cache._atomic
    def interrupted(path, *args, **kwargs):
        if Path(path).name == cache.REGISTRY:
            raise OSError("interrupted registry write")
        return real(path, *args, **kwargs)
    monkeypatch.setattr(cache, "_atomic", interrupted)
    with pytest.raises(OSError):
        cache.cache_pdf(study["binding"], "actual-file", study["pdf"])
    folder = Path(study["binding"]["state_root"]) / "drive-pdf-cache"
    originals = {p.name: p.read_bytes() for p in folder.iterdir()}
    monkeypatch.setattr(cache, "_atomic", real)
    result = cache.cache_pdf(study["binding"], "actual-file", study["pdf"])
    assert originals == {p.name: p.read_bytes() for p in folder.iterdir()}
    assert Path(result["registry"]).exists()
