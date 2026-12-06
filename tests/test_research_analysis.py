"""Research analysis streams large local inputs and returns bounded evidence."""
import base64
import hashlib
import json
import os
from pathlib import Path
import time
from types import SimpleNamespace

import pytest

from paper_studio.research import jobs
from paper_studio.research.files import file_revision, open_file
from paper_studio.security.policy import StudioError, atomic_json


@pytest.fixture
def cfg(tmp_path):
    root = tmp_path / "project"
    paper = root / "PaperWriting"
    paper.mkdir(parents=True)
    (root / "data").mkdir()
    return {"project_id": "research-fixture", "project_root": str(paper),
            "artifact_root": str(tmp_path / "artifacts"), "state_root": str(tmp_path / "state"),
            "research_project": {"root": str(root), "writable_roots": ["analysis"],
                                 "readonly_roots": ["data"], "paper_roots": ["PaperWriting"]},
            "writable_roots": [], "readonly_roots": [], "_config_revision": "fixture-v1"}


def source(cfg, body, name="sample.csv"):
    path = Path(cfg["research_project"]["root"]) / "data" / name
    path.write_bytes(body)
    with open_file(cfg, "data/" + name) as (_, info):
        return "data/" + name, file_revision(info)


def staged(cfg, monkeypatch, body=b"x,y\n1,2\n3,4\n", **options):
    monkeypatch.setattr(jobs.subprocess, "Popen", lambda *a, **k: SimpleNamespace(pid=os.getpid()))
    path, revision = source(cfg, body)
    value = jobs.submit(cfg, request_id="sample", path=path, expected_revision=revision, **options)
    return value["job_id"], path, revision


def finish(cfg, job_id):
    jobs.worker(jobs._job(cfg, job_id))
    return jobs.status(cfg, job_id)


def assert_code(error, code):
    assert error.value.code == code


def test_complete_csv_statistics_have_source_identity(cfg, monkeypatch):
    jid, path, revision = staged(cfg, monkeypatch,
        b"x,y\n1,\n3,nan\n5,word\n7,2\n", columns=["x", "y"])
    result = finish(cfg, jid)
    assert result["status"] == "completed"
    report = result["result"]
    assert report["coverage"] == "all_records" and report["rows"] == 4
    assert report["columns"][0] == {"name": "x", "numeric_count": 4, "missing_count": 0,
        "non_numeric_count": 0, "non_finite_count": 0, "min": 1.0, "max": 7.0,
        "mean": 4.0, "stddev_sample": pytest.approx(2.581988897)}
    assert report["columns"][1]["numeric_count"] == 1
    assert report["columns"][1]["missing_count"] == 1
    assert report["columns"][1]["non_numeric_count"] == report["columns"][1]["non_finite_count"] == 1
    assert report["source"]["revision"] == revision
    assert report["source"]["sha256"] == hashlib.sha256(
        (Path(cfg["research_project"]["root"]) / path).read_bytes()).hexdigest()
    assert len(json.dumps(result).encode()) < 16384
    assert list(Path(cfg["research_project"]["root"]).glob("data/*"))


def test_tsv_and_unicode_headers(cfg, monkeypatch):
    body = "误差\t分组\n1.5\t甲\n2.5\t乙\n".encode()
    path, revision = source(cfg, body, "sample.tsv")
    monkeypatch.setattr(jobs.subprocess, "Popen", lambda *a, **k: SimpleNamespace(pid=os.getpid()))
    value = jobs.submit(cfg, request_id="tsv", path=path, expected_revision=revision, columns=["误差"])
    result = finish(cfg, value["job_id"])["result"]
    assert result["columns"][0]["mean"] == 2
    assert result["rows"] == 2


def test_same_request_reuses_completed_result_and_changed_request_rejected(cfg, monkeypatch):
    jid, path, revision = staged(cfg, monkeypatch)
    result = finish(cfg, jid)
    retry = jobs.submit(cfg, request_id="sample", path=path, expected_revision=revision)
    assert retry == result
    with pytest.raises(StudioError) as error:
        jobs.submit(cfg, request_id="sample", path=path, expected_revision=revision, columns=["x"])
    assert_code(error, "IDEMPOTENCY_CONFLICT")


def test_boundaries_and_changed_binding(cfg, monkeypatch):
    jid, path, revision = staged(cfg, monkeypatch)
    finish(cfg, jid)
    changed = {**cfg, "_config_revision": "new-bind"}
    with pytest.raises(StudioError) as error:
        jobs.status(changed, jid)
    assert_code(error, "CONFIG_CHANGED")
    with pytest.raises(StudioError) as error:
        jobs.status(cfg, "../../elsewhere")
    assert_code(error, "INVALID_ARGUMENT")


def test_changed_input_before_submission_and_after_queue(cfg, monkeypatch):
    path, revision = source(cfg, b"x\n1\n")
    (Path(cfg["research_project"]["root"]) / path).write_text("x\n2\n")
    with pytest.raises(StudioError) as error:
        jobs.submit(cfg, request_id="changed", path=path, expected_revision=revision)
    assert_code(error, "REVISION_CONFLICT")
    jid, path, revision = staged(cfg, monkeypatch)
    (Path(cfg["research_project"]["root"]) / path).write_text("x,y\n8,9\n")
    result = finish(cfg, jid)
    assert result["status"] == "failed" and result["error"]["code"] == "REVISION_CONFLICT"
    assert not (jobs._job(cfg, jid) / "summary.json").exists()


def test_source_replacement_during_read_is_rejected(cfg, monkeypatch):
    jid, path, revision = staged(cfg, monkeypatch)
    original = jobs._Stream.readinto
    replaced = False
    target = Path(cfg["research_project"]["root"]) / path
    def read_and_replace(stream, buffer):
        nonlocal replaced
        count = original(stream, buffer)
        if not replaced:
            replaced = True
            alternate = target.with_name("replacement.csv")
            alternate.write_bytes(b"x,y\n9,9\n")
            os.replace(alternate, target)
        return count
    monkeypatch.setattr(jobs._Stream, "readinto", read_and_replace)
    result = finish(cfg, jid)
    assert result["status"] == "failed" and result["error"]["code"] == "REVISION_CONFLICT"


@pytest.mark.parametrize(("body", "columns", "code"), [
    (b"x,x\n1,2\n", None, "CSV_HEADER_INVALID"),
    (b"x,y\n1\n", None, "CSV_ROW_INVALID"),
    (b"x\n1\n", ["absent"], "CSV_COLUMN_MISSING"),
    (b"x\n1e308\n-1e308\n", None, "NUMERIC_RANGE"),
    (b"x\n\xff\n", None, "CSV_INVALID"),
])
def test_invalid_csv_fails_without_result(cfg, monkeypatch, body, columns, code):
    jid, _, _ = staged(cfg, monkeypatch, body, columns=columns)
    result = finish(cfg, jid)
    assert result["status"] == "failed" and result["error"]["code"] == code
    assert not (jobs._job(cfg, jid) / "summary.json").exists()


def test_hash_operation_and_expected_hash(cfg, monkeypatch):
    body = bytes(range(256)) * 128
    jid, _, _ = staged(cfg, monkeypatch, body, operation="hash", expected_sha256="0" * 64)
    result = finish(cfg, jid)
    assert result["status"] == "failed" and result["error"]["code"] == "SOURCE_HASH_MISMATCH"
    path, revision = source(cfg, body)
    value = jobs.submit(cfg, request_id="good-hash", path=path, expected_revision=revision,
                        operation="hash", expected_sha256=hashlib.sha256(body).hexdigest())
    result = finish(cfg, value["job_id"])
    assert result["result"]["coverage"] == "all_bytes"
    assert result["result"]["source"]["sha256"] == hashlib.sha256(body).hexdigest()


def test_result_download_is_hash_checked_and_paged(cfg, monkeypatch):
    jid, _, _ = staged(cfg, monkeypatch)
    state = finish(cfg, jid)
    reconstructed = bytearray()
    offset = 0
    while True:
        part = jobs.artifact(cfg, jid, offset, 17)
        chunk = base64.b64decode(part["data_base64"])
        assert hashlib.sha256(chunk).hexdigest() == part["chunk_sha256"]
        reconstructed.extend(chunk)
        if part["next_offset"] is None:
            break
        offset = part["next_offset"]
    assert hashlib.sha256(reconstructed).hexdigest() == state["result_sha256"]
    assert json.loads(reconstructed)["rows"] == 2
    (jobs._job(cfg, jid) / "summary.json").write_bytes(b"{}")
    with pytest.raises(StudioError) as error:
        jobs.status(cfg, jid)
    assert_code(error, "ARTIFACT_TAMPERED")


def test_lost_worker_does_not_restart_on_retry(cfg, monkeypatch):
    jid, path, revision = staged(cfg, monkeypatch)
    monkeypatch.setattr(jobs, "process_identity", lambda pid: None)
    state = jobs.status(cfg, jid)
    assert state["status"] == "recovery_required"
    def no_spawn(*args, **kwargs):
        pytest.fail("Retry launched a duplicate worker")
    monkeypatch.setattr(jobs.subprocess, "Popen", no_spawn)
    assert jobs.submit(cfg, request_id="sample", path=path, expected_revision=revision)["status"] == "recovery_required"


def test_invalid_column_objects_are_reported(cfg):
    path, revision = source(cfg, b"x\n1\n")
    with pytest.raises(StudioError) as error:
        jobs.submit(cfg, request_id="bad", path=path, expected_revision=revision, columns=[{}])
    assert_code(error, "INVALID_ARGUMENT")


def test_actual_worker_summarizes_file_larger_than_tunnel_envelope(cfg):
    path = Path(cfg["research_project"]["root"]) / "data/large.csv"
    digest = hashlib.sha256()
    with path.open("wb") as output:
        row = b"2," + b"a" * 600 + b"\n"
        header = b"x,padding\n"
        output.write(header)
        digest.update(header)
        for _ in range(20000):
            output.write(row)
            digest.update(row)
    assert path.stat().st_size > 10 * 1024 ** 2
    with open_file(cfg, "data/large.csv") as (_, info):
        revision = file_revision(info)
    state = jobs.submit(cfg, request_id="large-live", path="data/large.csv",
                        expected_revision=revision, columns=["x"])
    deadline = time.monotonic() + 30
    while state["status"] in {"queued", "running"} and time.monotonic() < deadline:
        time.sleep(.05)
        state = jobs.status(cfg, state["job_id"])
    assert state["status"] == "completed", state
    assert state["result"]["rows"] == 20000
    assert state["result"]["columns"][0]["mean"] == 2
    assert state["result"]["source"]["sha256"] == digest.hexdigest()
    assert state["result"]["source"]["bytes"] == path.stat().st_size
    assert len(json.dumps(state).encode()) < 16384


@pytest.mark.parametrize(("body", "override", "expected"), [
    (b"x\n" + b"a" * (1024 * 1024 + 1), None, "CSV_LINE_LIMIT"),
    (b"x\n1\n2\n", ("MAX_ROWS", 1), "ROW_LIMIT"),
    (b"x\n1\n", ("MAX_SECONDS", 0), "ANALYSIS_TIMEOUT"),
    ((",".join("c" + str(i) for i in range(33)) + "\n").encode(), None, "COLUMN_LIMIT"),
])
def test_parser_resources_fail_explicitly(cfg, monkeypatch, body, override, expected):
    jid, _, _ = staged(cfg, monkeypatch, body)
    if override:
        monkeypatch.setattr(jobs, override[0], override[1])
    result = finish(cfg, jid)
    assert result["status"] == "failed" and result["error"]["code"] == expected


def test_finished_prior_binding_does_not_block_new_analysis(cfg, monkeypatch):
    jid, path, revision = staged(cfg, monkeypatch)
    finish(cfg, jid)
    changed = {**cfg, "_config_revision": "new-bind"}
    next_job = jobs.submit(changed, request_id="new-binding", path=path, expected_revision=revision)
    assert next_job["status"] == "queued"


def test_active_queue_is_bounded(cfg, monkeypatch):
    jid, path, revision = staged(cfg, monkeypatch)
    other = jobs.submit(cfg, request_id="other", path=path, expected_revision=revision)
    assert other["job_id"] != jid
    with pytest.raises(StudioError) as error:
        jobs.submit(cfg, request_id="too-many", path=path, expected_revision=revision)
    assert_code(error, "ANALYSIS_BUSY")
    finish(cfg, jid)
    assert jobs.submit(cfg, request_id="next", path=path, expected_revision=revision)["status"] == "queued"


def test_recipe_keeps_pinned_plan_and_its_output_directory(cfg, monkeypatch):
    from paper_studio.research import recipes
    monkeypatch.setattr(recipes, "plan", lambda cfg, recipe, path: {"recipe": recipe, "pinned": "a" * 64})
    jid, path, revision = staged(cfg, monkeypatch, operation="recipe", recipe="summarize")
    def run(selected_cfg, spec, selected_path, selected_revision, expected_hash, work_dir):
        assert spec == {"recipe": "summarize", "pinned": "a" * 64}
        assert selected_path == path and selected_revision == revision
        assert work_dir == jobs._job(cfg, jid) / "recipe"
        return {"source_bytes": 12, "source_revision": revision, "source_sha256": "b" * 64,
                "summary": {"observations": 2}, "artifacts": []}
    monkeypatch.setattr(recipes, "run", run)
    state = finish(cfg, jid)
    assert state["result"]["summary"] == {"observations": 2}
    seen = []
    monkeypatch.setattr(recipes, "read_artifact", lambda *args: seen.append(args) or {"ok": True})
    assert jobs.artifact(cfg, jid, name="plot.svg") == {"ok": True}
    assert seen[0][0] == jobs._job(cfg, jid) / "recipe"
    assert seen[0][2:] == ("plot.svg", 0, 16384)


def test_request_and_status_record_tampering_is_rejected(cfg, monkeypatch):
    jid, _, _ = staged(cfg, monkeypatch)
    record = jobs._job(cfg, jid) / "request.json"
    value = json.loads(record.read_bytes())
    value["request"]["path"] = "data/other.csv"
    atomic_json(record, value)
    with pytest.raises(StudioError) as error:
        jobs.status(cfg, jid)
    assert_code(error, "ANALYSIS_RECORD_CORRUPT")

def test_binding_idle_guard_reads_only_existing_activity(cfg, monkeypatch):
    assert jobs.active_jobs(cfg) == []
    jobs.guard_idle(cfg)
    assert not Path(cfg["state_root"]).exists()
    unconfigured = {key: value for key, value in cfg.items() if key != "research_project"}
    jobs.guard_idle(unconfigured)
    assert not Path(cfg["state_root"]).exists()
    jid, _, _ = staged(cfg, monkeypatch)
    assert jobs.active_jobs(cfg) == [{"job_id": jid, "status": "active"}]
    with pytest.raises(StudioError) as error:
        jobs.guard_idle(cfg)
    assert_code(error, "RESEARCH_BUSY")
    finish(cfg, jid)
    assert jobs.active_jobs(cfg) == []
    jobs.guard_idle(cfg)