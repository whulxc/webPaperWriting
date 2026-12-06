"""Ordinary questions recall existing knowledge with no synchronization or writes."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import socket
from types import SimpleNamespace

import pytest

from paper_studio.references import corpus, corpus_runtime, library_host, library_project, library_sources, library_store


def card(pid, identity="K1", **extra):
    return {"card_id": identity, "paper_id": pid, "question": "如何校准GNSS时钟？",
            "answer": "Reviewed clocks require disjoint calibration and evaluation units.",
            "locator": {"pdf_page": 2, "section": "Methods"}, "source_sha256": "a" * 64,
            "verified_by": "Original fixture page reviewed", "claim_status": "verified",
            "keywords": ["时钟校准", "clock calibration", "I/Q"], **extra}


def snapshot(scope):
    return {"schema": "zotero-native-snapshot.v1", "project_id": scope["project_id"],
            "project_revision": scope["project_revision"], "collection_parent_keys": {"COLLECT1": ["PAPER001", "PAPER002"]},
            "selected_items": [
                {"key": "PAPER001", "version": 1, "data": {"itemType": "journalArticle",
                  "title": "GNSS Clock Calibration Study", "DOI": "10.1234/clock", "collections": ["COLLECT1"],
                  "creators": [{"firstName": "Alice", "lastName": "Anderson", "creatorType": "author"}],
                  "citationKey": "Anderson2024Calibration"}},
                {"key": "PAPER002", "version": 1, "data": {"itemType": "journalArticle",
                  "title": "Unseen Sensor Theorem", "DOI": "10.1234/sensor", "collections": ["COLLECT1"]}},
            ]}


def files(root):
    return {p.relative_to(root).as_posix(): (p.read_bytes(), p.stat().st_mtime_ns)
            for p in root.rglob("*") if p.is_file()}


@pytest.fixture
def prepared(tmp_path, monkeypatch):
    project = tmp_path / "project"
    project.mkdir()
    private = tmp_path / "private"
    library_project.bind_project(project, project_id="clock-study", state_root=private, zotero_collections=["COLLECT1"])
    item = library_project._bound(project)
    pid = "paper-" + hashlib.sha256(b"zotero:user:0:PAPER001").hexdigest()[:20]
    source = snapshot(item["scope"])
    library_store.refresh_library(item["knowledge_root"], item["scope"], zotero_snapshot=source)
    additions = {"cards": [
        card(pid),
        card(pid, "K2", question="What is the Doppler counterexample?", answer="Unverified hidden statement",
             claim_status="unverified", keywords=["Doppler"]),
        card(pid, "K3", question="What does the abstract assume?", answer="Abstract-only assumption",
             locator={"section": "Abstract"}, keywords=["abstract assumptions"]),
    ]}
    library_store.refresh_library(item["knowledge_root"], item["scope"], zotero_snapshot=source, additions=additions)
    nested = project / "methods" / "analysis"
    nested.mkdir(parents=True)
    monkeypatch.chdir(nested)
    return project, private, item, pid, source


def test_normal_question_reuses_verified_cards_without_refresh_network_model_or_write(prepared, monkeypatch):
    project, private, item, pid, _ = prepared
    original_project, original_private = files(project), files(private)
    def forbidden(*args, **kwargs):
        pytest.fail("A recall must only read existing project materials")
    for module, name in ((library_project, "_sync"), (library_project, "_atomic"),
                         (library_store, "refresh_library"), (library_store, "library_lock"),
                         (library_store, "_atomic"), (library_sources, "collect_sources"), (corpus_runtime, "query")):
        monkeypatch.setattr(module, name, forbidden)
    monkeypatch.setattr(socket.socket, "connect", forbidden)
    result = library_project.recall_project(question="Anderson 的时钟校准有哪些条件？")
    assert result["status"] == "cards_found" and result["read_only"] and not result["source_refresh"]
    assert result["network_requests"] == result["answer_model_requests"] == 0
    assert [r["card_id"] for r in result["matching_cards"]] == ["K1"]
    assert result["matching_cards"][0]["locator"]["pdf_page"] == 2
    assert result["matching_cards"][0]["source"]["doi"] == "10.1234/clock"
    assert result["matching_cards"][0]["source"]["reading_status"] == "metadata_only"
    assert result["gaps_entry"].endswith("GAPS.md")
    assert files(project) == original_project and files(private) == original_private


@pytest.mark.parametrize("question", ["Anderson", "Anderson2024Calibration", "Clock Calibration Study", "时钟校准", "I/Q"])
def test_author_title_citation_key_and_chinese_terms_find_same_card(prepared, question):
    result = library_project.recall_project(question=question)
    assert result["matching_cards"][0]["card_id"] == "K1"
    assert result["local_version"] and result["local_manifest_sha256"]


def test_no_hit_metadata_only_and_unverified_cards_expose_gap_without_claim(prepared):
    missing = library_project.recall_project(question="What does the undiscovered cactus theory say?")
    assert missing["status"] == "no_matching_cards" and missing["matching_cards"] == []
    assert missing["gaps_entry"].endswith("GAPS.md")
    title = library_project.recall_project(question="Unseen Sensor Theorem")
    assert title["matching_cards"] == [] and title["catalog_matches"][0]["reading_status"] == "metadata_only"
    for query in ("Doppler", "abstract assumptions"):
        result = library_project.recall_project(question=query)
        assert result["status"] == "no_matching_cards" and result["pending_cards"]
        assert all("answer" not in row for row in result["pending_cards"])


def test_named_paper_takes_priority_over_generic_content_word_matches(prepared):
    project, private, item, pid, source = prepared
    _, catalog, _ = library_store._load_current(Path(item["knowledge_root"]))
    other = next(p["paper_id"] for p in catalog["papers"] if p["paper_id"] != pid)
    library_store.refresh_library(item["knowledge_root"], item["scope"], zotero_snapshot=source,
        additions={"cards": [card(other, "DISTRACTOR", question="这篇文章哪部分可以参考？",
                                  answer="这部分参考任务条件和参考轨迹。", keywords=["参考", "哪部分"])]})
    result = library_project.recall_project(question="Anderson2024Calibration 这篇文章应该参考哪部分？", limit=1)
    assert result["matching_cards"][0]["card_id"] == "K1"
    assert result["matching_cards"][0]["source"]["identity_matched"]


def test_later_current_version_is_immediately_visible_and_old_edition_is_preserved(prepared):
    project, private, item, pid, source = prepared
    first = library_project.recall_project(question="calibration")
    old = Path(first["local_entry"]).parent
    before = files(old)
    library_store.refresh_library(item["knowledge_root"], item["scope"], zotero_snapshot=source,
                                  additions={"cards": [card(pid, "K4", question="What is the calibration bound?",
                                                           answer="A new separately reviewed bound.")]})
    latest = library_project.recall_project(question="bound", limit=1)
    assert latest["local_version"] != first["local_version"] and len(latest["matching_cards"]) == 1
    assert latest["verified_card_count"] == 2
    assert latest["matching_cards"][0]["card_id"] == "K4"
    assert files(old) == before


@pytest.mark.parametrize("target", ["cards.jsonl", "catalog.json", "manifest.json", "CURRENT.json"])
def test_changed_library_bytes_fail_closed(prepared, target):
    project, private, item, _, _ = prepared
    result = library_project.recall_project(question="calibration")
    path = Path(item["knowledge_root"]) / target if target == "CURRENT.json" else Path(result["local_entry"]).with_name(target)
    path.write_bytes(path.read_bytes() + b" changed")
    with pytest.raises((ValueError, KeyError)):
        library_project.recall_project(question="calibration")


def test_other_project_current_and_outside_paper_id_are_rejected(prepared, tmp_path):
    project, private, item, _, _ = prepared
    with pytest.raises(ValueError, match="属于本项目"):
        library_project.recall_project(question="calibration", paper_ids=["paper-other-project"])
    other = tmp_path / "other-knowledge"
    scope = {**item["scope"], "project_id": "another-project"}
    source = snapshot(scope)
    library_store.refresh_library(other, scope, zotero_snapshot=source)
    original = Path(item["knowledge_root"])
    current = (other / "CURRENT.json").read_bytes()
    parsed = json.loads(current)
    target = original / "versions" / parsed["version"]
    target.mkdir()
    for member in (other / "versions" / parsed["version"]).iterdir():
        (target / member.name).write_bytes(member.read_bytes())
    (original / "CURRENT.json").write_bytes(current)
    with pytest.raises(ValueError, match="版本记录|另一项目"):
        library_project.recall_project(question="calibration")


def test_empty_library_and_cli_no_match_are_successful_reads(tmp_path, monkeypatch, capsys):
    project = tmp_path / "empty-project"
    project.mkdir()
    private = tmp_path / "empty-state"
    library_project.bind_project(project, project_id="empty-project", state_root=private, zotero_collections=["COLLECT1"])
    monkeypatch.chdir(project)
    before = files(project)
    assert corpus.main(["recall", "--question", "clock calibration"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["status"] == "knowledge_not_initialized" and result["gaps_entry"] is None
    assert files(project) == before
    assert not Path(result["knowledge_root"]).exists()


def test_windows_dispatch_routes_recall_and_keeps_question_literal(monkeypatch):
    monkeypatch.setattr(library_host, "_windows_host", lambda: True)
    monkeypatch.setattr(library_host, "_context", lambda args, cwd: {"owner": "posix", "distributions": ["Ubuntu"]})
    monkeypatch.setattr(library_host.shutil, "which", lambda _: "wsl.exe")
    calls = []
    def execute(command, **options):
        calls.append((command, options))
        return SimpleNamespace(returncode=0)
    monkeypatch.setattr(library_host.subprocess, "run", execute)
    question = 'Blais 与 TEX-CUP 哪部分可参考？ $(literal) "quoted"'
    assert library_host.dispatch(["recall", "--question", question]) == 0
    command, options = calls[0]
    assert json.loads(command[-1]) == ["recall", "--question", question]
    assert options == {"check": False}
