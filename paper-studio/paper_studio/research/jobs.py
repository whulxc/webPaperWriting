"""Bounded asynchronous analysis of one authorized research file.

The worker executes built-in streaming CSV/TSV statistics or hashing. It never
evaluates a project script or returns the source data through the gateway.
"""
from __future__ import annotations

import argparse
import base64
import csv
import hashlib
import io
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import time

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from paper_studio.provider.jobs import process_identity
from paper_studio.security.policy import (
    StudioError, atomic_json, encoded, fail, locked, no_links, safe_read, sha,
)

JOB_ID = re.compile(r"ra_[0-9a-f]{24}\Z")
DIGEST = re.compile(r"[0-9a-f]{64}\Z")
MAX_RESULT_BYTES = 256 * 1024
MAX_INPUT_BYTES = 1024 ** 4
MAX_FIELD_BYTES = 1024 * 1024
MAX_ROWS = 100_000_000
MAX_SECONDS = 3600
MAX_COLUMNS = 32
MAX_ACTIVE_JOBS = 2
TERMINAL = {"completed", "failed", "recovery_required"}


def _fingerprint(cfg):
    return sha(encoded({
        key: cfg.get(key) for key in (
            "project_id", "project_root", "research_project",
            "binding_lifecycle", "_config_revision",
        )
    }))


def _root(cfg):
    from paper_studio.research.files import research_config
    from paper_studio.binding.lifecycle import validate
    binding = validate(cfg)
    if binding and binding["state"] != "bound":
        fail("PROJECT_UNBOUND", "Research project connection is unbound")
    research_config(cfg)
    root = no_links(Path(cfg["state_root"]) / "research-jobs")
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    return root


def _job(cfg, job_id):
    if not isinstance(job_id, str) or not JOB_ID.fullmatch(job_id):
        fail("INVALID_ARGUMENT", "Invalid research analysis job ID")
    path = no_links(_root(cfg) / job_id)
    if not path.is_dir():
        fail("NOT_FOUND", "Research analysis job does not exist")
    return path


def _json(path, limit=MAX_RESULT_BYTES):
    try:
        value = json.loads(safe_read(path.parent, path.name, limit))
        if not isinstance(value, dict):
            fail("ANALYSIS_RECORD_CORRUPT", "Research analysis record must be a JSON object")
        return value
    except (ValueError, UnicodeError):
        fail("ANALYSIS_RECORD_CORRUPT", "Research analysis record is invalid")


def _record(cfg, job):
    record = _json(job / "request.json")
    if (record.get("project_id") != cfg["project_id"]
            or record.get("job_id") != job.name):
        fail("PROJECT_DENIED", "Research analysis record belongs to another project")
    if (not isinstance(record.get("request"), dict)
            or record.get("request_sha256") != sha(encoded({
                "project_id": cfg["project_id"], "request": record["request"],
            }))):
        fail("ANALYSIS_RECORD_CORRUPT", "Research analysis request integrity check failed")
    if record.get("binding_sha256") != _fingerprint(cfg):
        fail("CONFIG_CHANGED", "Research project binding changed; submit a new analysis request")
    return record


def status(cfg, job_id):
    job = _job(cfg, job_id)
    record = _record(cfg, job)
    value = _json(job / "status.json")
    if (value.get("job_id") != job_id or value.get("project_id") != cfg["project_id"]
            or value.get("request_sha256") != record.get("request_sha256")
            or value.get("status") not in {"queued", "running", *TERMINAL}):
        fail("ANALYSIS_RECORD_CORRUPT", "Research analysis status identity is invalid")
    if value["status"] in {"queued", "running"}:
        identity = value.get("worker_identity")
        if identity is None and (job / "launch.json").exists():
            identity = _json(job / "launch.json")
        if identity:
            live = process_identity(identity.get("pid"))
            if (not live or live.get("state") == "Z"
                    or live.get("start_ticks") != identity.get("start_ticks")):
                return {**value, "status": "recovery_required",
                        "error": {"code": "WORKER_LOST",
                                  "message": "Analysis worker ended before publishing a result"}}
        elif time.time() - value["created_at"] > 15:
            return {**value, "status": "recovery_required",
                    "error": {"code": "WORKER_LOST", "message": "Analysis worker did not start"}}
    if value["status"] == "completed":
        raw = safe_read(job, "summary.json", MAX_RESULT_BYTES)
        if sha(raw) != value.get("result_sha256") or len(raw) != value.get("result_bytes"):
            fail("ARTIFACT_TAMPERED", "Research analysis result integrity check failed")
        value["result"] = json.loads(raw)
    return value


def _active(cfg, job_id):
    try:
        value = status(cfg, job_id)
    except StudioError as error:
        if error.code != "CONFIG_CHANGED":
            raise
        # A changed binding fences reads, but a still-running former worker
        # continues occupying a slot until it notices the new configuration.
        value = _json(_job(cfg, job_id) / "status.json")
        if value.get("project_id") != cfg["project_id"] or value.get("job_id") != job_id:
            fail("ANALYSIS_RECORD_CORRUPT", "Active analysis identity is invalid")
        identity = value.get("worker_identity")
        launch = _job(cfg, job_id) / "launch.json"
        if identity is None and launch.exists():
            identity = _json(launch)
        if identity:
            live = process_identity(identity.get("pid"))
            if not live or live.get("state") == "Z" or live.get("start_ticks") != identity.get("start_ticks"):
                return False
        elif time.time() - value.get("created_at", 0) > 15:
            return False
    return value["status"] in {"queued", "running"}


def active_jobs(cfg):
    """Read the small activity index without creating research state."""
    if "research_project" not in cfg:
        return []
    root = no_links(Path(cfg["state_root"]) / "research-jobs")
    if not root.exists():
        return []
    active_path = root / "active.json"
    if not active_path.exists():
        return []
    active = _json(active_path).get("jobs")
    if (not isinstance(active, list) or len(active) > MAX_ACTIVE_JOBS
            or any(not isinstance(jid, str) or not JOB_ID.fullmatch(jid) for jid in active)):
        fail("ANALYSIS_RECORD_CORRUPT", "Research analysis activity record is invalid")
    return [{"job_id": jid, "status": "active"} for jid in active if _active(cfg, jid)]


def guard_idle(cfg):
    active = active_jobs(cfg)
    if active:
        fail("RESEARCH_BUSY", "Finish active research analyses before changing this binding",
             job_id=active[0]["job_id"])


def _request(request_id, path, expected_revision, operation, columns, delimiter, expected_sha256):
    if not isinstance(request_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", request_id):
        fail("INVALID_ARGUMENT", "request_id must contain 1..64 letters, digits, dash or underscore")
    if operation not in {"csv_summary", "hash", "recipe"}:
        fail("INVALID_ARGUMENT", "Use csv_summary, hash, or a locally registered recipe")
    if not isinstance(expected_revision, str) or not DIGEST.fullmatch(expected_revision):
        fail("REVISION_REQUIRED", "Use the filesystem revision returned by research file discovery")
    if expected_sha256 is not None and (not isinstance(expected_sha256, str) or not DIGEST.fullmatch(expected_sha256)):
        fail("INVALID_ARGUMENT", "expected_sha256 must be a complete SHA-256")
    if columns is not None and (not isinstance(columns, list) or not 1 <= len(columns) <= MAX_COLUMNS
            or any(not isinstance(c, str) or not c or len(c.encode()) > 256 for c in columns)
            or len(set(columns)) != len(columns)):
        fail("INVALID_ARGUMENT", "Choose up to 32 unique column names, each at most 256 UTF-8 bytes")
    if delimiter is None:
        delimiter = "\t" if isinstance(path, str) and path.lower().endswith(".tsv") else ","
    if delimiter not in {",", "\t"}:
        fail("INVALID_ARGUMENT", "Use comma or tab as the CSV delimiter")
    if operation in {"hash", "recipe"} and columns is not None:
        fail("INVALID_ARGUMENT", "Hash analysis does not accept CSV column selections")
    return dict(request_id=request_id, path=path, expected_revision=expected_revision,
                operation=operation, columns=columns, delimiter=delimiter,
                expected_sha256=expected_sha256)


def submit(cfg, *, request_id, path, expected_revision, operation="csv_summary",
           columns=None, delimiter=None, expected_sha256=None, recipe=None):
    from paper_studio.research.files import open_file, file_revision
    request = _request(request_id, path, expected_revision, operation, columns, delimiter, expected_sha256)
    if operation == "recipe":
        if columns is not None or delimiter is not None:
            fail("INVALID_ARGUMENT", "Recipe analysis does not accept CSV-specific parameters")
        from paper_studio.research.recipes import plan
        request["recipe"] = recipe
        request["recipe_spec"] = plan(cfg, recipe, path)
    elif recipe is not None:
        fail("INVALID_ARGUMENT", "A recipe name requires the recipe operation")
    root = _root(cfg)
    body_hash = sha(encoded({"project_id": cfg["project_id"], "request": request}))
    job_id = "ra_" + sha(encoded({"project_id": cfg["project_id"], "request_id": request_id}))[:24]
    job = root / job_id
    with locked(cfg, "research-analysis-submit"):
        if job.exists():
            old = _record(cfg, job)
            if old.get("request_sha256") != body_hash:
                fail("IDEMPOTENCY_CONFLICT", "This request_id already belongs to a different analysis")
            return status(cfg, job_id)
        active_path = root / "active.json"
        active = _json(active_path).get("jobs", []) if active_path.exists() else []
        if not isinstance(active, list) or len(active) > MAX_ACTIVE_JOBS:
            fail("ANALYSIS_RECORD_CORRUPT", "Research analysis activity record is invalid")
        active = [jid for jid in active if _active(cfg, jid)]
        if len(active) >= MAX_ACTIVE_JOBS:
            fail("ANALYSIS_BUSY", "Two research analyses are already active; poll their job IDs")
        with open_file(cfg, path) as (_, before):
            if file_revision(before) != expected_revision:
                fail("REVISION_CONFLICT", "Research input changed before submission", path=path)
            if before.st_size > MAX_INPUT_BYTES:
                fail("INPUT_LIMIT", "Research input exceeds the built-in one-terabyte analysis limit")
        job.mkdir(mode=0o700)
        started = time.time()
        record = {"schema": "paper-studio.research-analysis-request.v1", "job_id": job_id,
                  "project_id": cfg["project_id"], "request": request, "request_sha256": body_hash,
                  "binding_sha256": _fingerprint(cfg), "created_at": started,
                  "worker_sha256": sha(Path(__file__).read_bytes())}
        atomic_json(job / "request.json", record, True)
        state = {"schema": "paper-studio.research-analysis-status.v1", "job_id": job_id,
                 "project_id": cfg["project_id"], "operation": operation, "path": path,
                 "request_sha256": body_hash, "status": "queued", "created_at": started}
        atomic_json(job / "status.json", state, True)
        worker_keys = ("project_id", "project_root", "artifact_root", "state_root", "research_project",
                       "binding_lifecycle", "_config_revision", "_config_path",
                       "readonly_roots", "writable_roots", "chapter_workflow", "version_management")
        worker_cfg = {key: cfg[key] for key in worker_keys if key in cfg}
        atomic_json(job / "worker.json", worker_cfg, True)
        atomic_json(active_path, {"jobs": [*active, job_id]})
        try:
            with (job / "worker.log").open("xb") as log:
                process = subprocess.Popen(
                    [sys.executable, "-B", str(Path(__file__).resolve()), "--worker", str(job)],
                    stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                    start_new_session=True,
                    env={"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "PYTHONDONTWRITEBYTECODE": "1"},
                )
            identity = process_identity(process.pid)
            if identity:
                atomic_json(job / "launch.json", identity, True)
        except OSError:
            atomic_json(job / "status.json", {**state, "status": "failed", "finished_at": time.time(),
                        "error": {"code": "WORKER_START_FAILED", "message": "Research worker could not start"}})
            raise
    return status(cfg, job_id)


class _Stream(io.RawIOBase):
    def __init__(self, fd, total, progress):
        super().__init__()
        self.fd = fd
        self.total = total
        self.digest = hashlib.sha256()
        self.bytes_read = 0
        self.start = time.monotonic()
        self.progress = progress
        self.last_progress = self.start

    def readable(self):
        return True

    def readinto(self, buffer):
        if time.monotonic() - self.start > MAX_SECONDS:
            fail("ANALYSIS_TIMEOUT", "Research analysis exceeded its one-hour time limit")
        data = os.read(self.fd, min(len(buffer), 65536))
        self.bytes_read += len(data)
        if self.bytes_read > MAX_INPUT_BYTES:
            fail("INPUT_LIMIT", "Research input grew beyond the analysis byte limit")
        self.digest.update(data)
        buffer[:len(data)] = data
        current = time.monotonic()
        if current - self.last_progress >= 1:
            self.progress(self.bytes_read, self.total)
            self.last_progress = current
        return len(data)


def _empty_column():
    return {"numeric_count": 0, "missing_count": 0, "non_numeric_count": 0,
            "non_finite_count": 0, "min": None, "max": None, "mean": 0.0, "_m2": 0.0}


def _observe(result, value):
    value = value.strip()
    if not value:
        result["missing_count"] += 1
        return
    try:
        number = float(value)
    except ValueError:
        result["non_numeric_count"] += 1
        return
    if not math.isfinite(number):
        result["non_finite_count"] += 1
        return
    count = result["numeric_count"] + 1
    delta = number - result["mean"]
    mean = result["mean"] + delta / count
    m2 = result["_m2"] + delta * (number - mean)
    if not math.isfinite(mean) or not math.isfinite(m2):
        fail("NUMERIC_RANGE", "A numeric column exceeds the supported floating-point statistics range")
    result.update(numeric_count=count, mean=mean, _m2=m2,
                  min=number if result["min"] is None else min(result["min"], number),
                  max=number if result["max"] is None else max(result["max"], number))


def _bounded_lines(text):
    while True:
        line = text.readline(MAX_FIELD_BYTES + 1)
        if not line:
            return
        if len(line) > MAX_FIELD_BYTES:
            fail("CSV_LINE_LIMIT", "CSV physical line exceeds the one-megacharacter parser limit")
        yield line


def _summarize(stream, request):
    csv.field_size_limit(MAX_FIELD_BYTES)
    with io.TextIOWrapper(io.BufferedReader(stream), encoding="utf-8-sig", newline="") as text:
        rows = csv.reader(_bounded_lines(text), delimiter=request["delimiter"], strict=True)
        header = next(rows, None)
        if not header or len(header) > 256 or len(set(header)) != len(header):
            fail("CSV_HEADER_INVALID", "CSV requires a nonempty header with at most 256 unique column names")
        if any(not name or len(name.encode()) > 256 for name in header):
            fail("CSV_HEADER_INVALID", "CSV column names must contain 1..256 UTF-8 bytes")
        selected = request["columns"] if request["columns"] is not None else header
        if len(selected) > MAX_COLUMNS:
            fail("COLUMN_LIMIT", "CSV has more than 32 columns; choose the columns to summarize")
        if any(column not in header for column in selected):
            fail("CSV_COLUMN_MISSING", "A requested column is absent from the CSV header")
        indices = [header.index(column) for column in selected]
        results = [_empty_column() for _ in selected]
        count = 0
        for row in rows:
            count += 1
            if count > MAX_ROWS:
                fail("ROW_LIMIT", "CSV analysis exceeded the 100-million-row limit")
            if len(row) != len(header):
                fail("CSV_ROW_INVALID", "CSV record length differs from its header", record=count)
            for result, index in zip(results, indices):
                _observe(result, row[index])
        for result in results:
            m2 = result.pop("_m2")
            n = result["numeric_count"]
            result["mean"] = result["mean"] if n else None
            result["stddev_sample"] = math.sqrt(max(0.0, m2 / (n - 1))) if n > 1 else None
        return {"rows": count, "header_columns": len(header),
                "columns": [{"name": name, **value} for name, value in zip(selected, results)],
                "coverage": "all_records", "missing": "empty or whitespace-only field",
                "numeric": "finite IEEE-754 binary64; standard deviation uses n-1"}


def _current_cfg(snapshot):
    if snapshot.get("_config_path"):
        from paper_studio.security.policy import load_config, select_project
        actual = select_project(load_config(snapshot["_config_path"]), snapshot["project_id"])
        if _fingerprint(actual) != _fingerprint(snapshot):
            fail("CONFIG_CHANGED", "Research project binding changed while the analysis was queued")
        return actual
    return snapshot


def worker(job_path):
    job = no_links(Path(job_path))
    snapshot = _json(job / "worker.json")
    cfg = snapshot
    state = _json(job / "status.json")
    try:
        cfg = _current_cfg(snapshot)
        record = _record(cfg, job)
        if record["worker_sha256"] != sha(Path(__file__).read_bytes()):
            fail("WORKER_CHANGED", "Analysis worker changed after the request was recorded")
        state = {**state, "status": "running", "started_at": time.time(),
                 "worker_identity": process_identity(os.getpid())}
        atomic_json(job / "status.json", state)
        request = record["request"]
        from paper_studio.research.files import open_file, file_identity, file_revision
        def progress(done, total):
            _current_cfg(snapshot)
            atomic_json(job / "status.json", {**state, "bytes_read": done, "source_bytes": total})
        if request["operation"] == "recipe":
            from paper_studio.research.recipes import run
            result = run(cfg, request["recipe_spec"], request["path"],
                         request["expected_revision"], request["expected_sha256"], work_dir=job / "recipe")
            _current_cfg(snapshot)
            result.update(schema="paper-studio.research-analysis-result.v1", operation="recipe",
                          request_sha256=record["request_sha256"], worker_sha256=record["worker_sha256"])
            _publish(job, state, result, result["source_bytes"])
            return
        with open_file(cfg, request["path"]) as (fd, before):
            if file_revision(before) != request["expected_revision"]:
                fail("REVISION_CONFLICT", "Research input changed while analysis was queued")
            stream = _Stream(fd, before.st_size, progress)
            if request["operation"] == "csv_summary":
                result = _summarize(stream, request)
            else:
                buffer = bytearray(65536)
                while stream.readinto(buffer):
                    pass
                result = {"coverage": "all_bytes"}
            after = os.fstat(fd)
            if file_identity(before) != file_identity(after):
                fail("REVISION_CONFLICT", "Research input changed during analysis")
            with open_file(cfg, request["path"]) as (_, current):
                if file_identity(before) != file_identity(current):
                    fail("REVISION_CONFLICT", "Research input path was replaced during analysis")
            digest = stream.digest.hexdigest()
            if stream.bytes_read != before.st_size:
                fail("REVISION_CONFLICT", "Research input size changed during analysis")
            if request["expected_sha256"] is not None and digest != request["expected_sha256"]:
                fail("SOURCE_HASH_MISMATCH", "Research input SHA-256 differs from the requested source")
        _current_cfg(snapshot)
        result.update(schema="paper-studio.research-analysis-result.v1", operation=request["operation"],
                      source={"path": request["path"], "revision": request["expected_revision"],
                              "revision_kind": "filesystem_identity", "sha256": digest, "bytes": stream.bytes_read},
                      request_sha256=record["request_sha256"], worker_sha256=record["worker_sha256"],
                      elapsed_seconds=round(time.monotonic() - stream.start, 6))
        _publish(job, state, result, stream.bytes_read)
    except Exception as error:
        detail = error.as_dict() if isinstance(error, StudioError) else {
            "code": "CSV_INVALID" if isinstance(error, (csv.Error, UnicodeError)) else "ANALYSIS_FAILED",
            "message": "Research analysis could not complete with the selected input",
            "exception_type": type(error).__name__,
        }
        atomic_json(job / "status.json", {**state, "status": "failed", "finished_at": time.time(), "error": detail})


def _publish(job, state, result, source_bytes):
    raw = encoded(result)
    if len(raw) > MAX_RESULT_BYTES:
        fail("RESULT_LIMIT", "Research analysis result exceeds the bounded output limit")
    atomic_json(job / "summary.json", result, True)
    atomic_json(job / "status.json", {**state, "status": "completed", "finished_at": time.time(),
                "bytes_read": source_bytes, "source_bytes": source_bytes,
                "result_path": "summary.json", "result_sha256": sha(raw), "result_bytes": len(raw)})


def artifact(cfg, job_id, offset=0, limit=16384, name="result.json"):
    if type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 32768:
        fail("INVALID_ARGUMENT", "Artifact byte offset must be nonnegative and limit must be 1..32768")
    value = status(cfg, job_id)
    if value["status"] != "completed":
        fail("ARTIFACT_NOT_READY", "Research analysis must complete before reading its result")
    if name not in {"result.json", "summary.json"}:
        if value["operation"] != "recipe":
            fail("NOT_FOUND", "This analysis has only summary.json")
        from paper_studio.research.recipes import read_artifact
        return read_artifact(_job(cfg, job_id) / "recipe", value["result"], name, offset, limit)
    raw = safe_read(_job(cfg, job_id), "summary.json", MAX_RESULT_BYTES)
    if offset > len(raw):
        fail("INVALID_ARGUMENT", "Artifact offset is past the end of the result")
    chunk = raw[offset:offset + limit]
    end = offset + len(chunk)
    return {"job_id": job_id, "path": "result.json", "offset": offset, "bytes": len(chunk),
            "total_bytes": len(raw), "sha256": sha(raw), "chunk_sha256": sha(chunk),
            "encoding": "base64", "data_base64": base64.b64encode(chunk).decode("ascii"),
            "next_offset": end if end < len(raw) else None}


read_status = status


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--worker", required=True)
    worker(parser.parse_args().worker)
