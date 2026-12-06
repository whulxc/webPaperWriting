"""Project-scoped remote reads and filtered scheduler contracts."""
import base64
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from paper_studio.research import server_worker as worker

pytestmark = pytest.mark.skipif(os.name != "posix", reason="Remote descriptor reads use POSIX filesystem semantics")


@pytest.fixture
def binding(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    return {"roots": {"source": {"path": str(root), "exclude": ["sealed", "raw/*", "*.private"]}},
            "scheduler": "slurm"}


def file(binding, name, content):
    root = Path(binding["roots"]["source"]["path"])
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return path


def call(binding, op, path=".", **kwargs):
    return worker.execute(binding, {"op": op, "root": "source", "path": path, **kwargs})


def test_text_pages_preserve_full_unicode_and_real_observation(binding):
    content = ("科研🙂alpha\n" * 41).encode()
    file(binding, "training.log", content)
    parts, offset, revision = [], 0, None
    while offset is not None:
        args = {"offset": offset, "limit": 19}
        if revision is not None:
            args["expected_revision"] = revision
        result = call(binding, "text", "training.log", **args)
        assert result["ok"] and result["chunk_bytes"] <= 19
        assert result["observed_at"].endswith("+00:00")
        assert result["chunk_sha256"] == hashlib.sha256(result["text"].encode()).hexdigest()
        revision, offset = result["revision"], result["next_offset"]
        parts.append(result["text"])
    assert "".join(parts).encode() == content


def test_tail_skips_partial_unicode_and_fences_log_revision(binding):
    path = file(binding, "train.log", ("🙂末尾\n" * 6).encode())
    result = call(binding, "tail", "train.log", limit=13)
    assert result["ok"] and result["text"].endswith("末尾\n")
    assert path.read_bytes()[result["offset"]:] == result["text"].encode()
    path.write_bytes(path.read_bytes() + b"next epoch\n")
    stale = call(binding, "tail", "train.log", limit=20, expected_revision=result["revision"])
    assert stale["error"]["code"] == "REVISION_CONFLICT"


def test_binary_ranges_are_bounded_and_hash_checked(binding, monkeypatch):
    path = file(binding, "large.bin", b"prefix\x00")
    with path.open("r+b") as stream:
        stream.seek(32 * 1024 * 1024)
        stream.write(b"suffix")
    sizes, original = [], worker.os.pread
    def observe(fd, count, offset):
        sizes.append(count)
        return original(fd, count, offset)
    monkeypatch.setattr(worker.os, "pread", observe)
    result = call(binding, "bytes", "large.bin", limit=7)
    assert result["ok"] and base64.b64decode(result["base64"]) == b"prefix\x00"
    assert result["next_offset"] == 7 and sizes == [7]
    assert call(binding, "text", "large.bin", limit=7)["error"]["code"] == "BINARY_INPUT"


@pytest.mark.parametrize("path", ["../outside", "/etc/passwd", "folder/../x", "x\\y", "x\nq",
                                   ".ssh/id_rsa", ".env", "x/.env.prod", "key.pem", "tokens.json",
                                   "sealed/protocol.txt", "raw/samples.npy", "secret.private/data"])
def test_scope_and_private_paths_fail_before_open(binding, path, monkeypatch):
    def unsafe(*args, **kwargs):
        raise AssertionError("forbidden path reached the filesystem")
    monkeypatch.setattr(worker.os, "open", unsafe)
    result = call(binding, "text", path)
    assert not result["ok"] and result["error"]["code"] in {"INVALID_PATH", "PATH_DENIED"}


def test_symlinks_hardlinks_and_special_files_are_rejected(binding, tmp_path):
    root = Path(binding["roots"]["source"]["path"])
    outside = tmp_path / "outside"
    outside.mkdir()
    secret = outside / "secret"
    secret.write_text("outside")
    (root / "linked").symlink_to(outside, target_is_directory=True)
    (root / "link.txt").symlink_to(secret)
    os.link(secret, root / "hard.txt")
    os.mkfifo(root / "pipe")
    for name in ("linked/secret", "link.txt", "hard.txt", "pipe"):
        assert not call(binding, "text", name)["ok"]
    binding["roots"]["source"]["path"] = str(root / "linked")
    assert not call(binding, "stat")["ok"]


def test_directory_pages_omit_forbidden_names_and_keep_cursor(binding):
    for index in range(11):
        file(binding, "item-%02d.txt" % index, b"result")
    file(binding, ".env", b"private")
    file(binding, "sealed/predictions.csv", b"sealed")
    names, offset, revision = [], 0, None
    while offset is not None:
        args = {"offset": offset, "limit": 3}
        if revision:
            args["expected_revision"] = revision
        value = call(binding, "list", **args)
        assert value["ok"] and len(value["entries"]) <= 3
        revision, offset = value["revision"], value["next_offset"]
        names += [entry["name"] for entry in value["entries"]]
    assert sorted(names) == ["item-%02d.txt" % index for index in range(11)]
    file(binding, "later.txt", b"new")
    assert call(binding, "list", expected_revision=revision)["error"]["code"] == "REVISION_CONFLICT"


def test_sparse_directory_filter_returns_continue_even_without_matches(binding, monkeypatch):
    for index in range(5):
        file(binding, "other-%s" % index, b"x")
    monkeypatch.setattr(worker, "MAX_DIRECTORY_SCAN", 2)
    value = call(binding, "list", pattern="*.json")
    assert value["ok"] and value["entries"] == [] and value["next_offset"] == 2
    assert not value["listing_complete"]


def test_changed_file_during_read_is_rejected(binding, monkeypatch):
    path = file(binding, "train.log", b"epoch 1\n")
    original = worker.os.pread
    def append(fd, count, offset):
        raw = original(fd, count, offset)
        with path.open("ab") as stream:
            stream.write(b"epoch 2\n")
        return raw
    monkeypatch.setattr(worker.os, "pread", append)
    assert call(binding, "text", "train.log")["error"]["code"] == "REVISION_CONFLICT"


def test_renamed_root_during_read_cannot_pass_as_same_directory(binding, monkeypatch):
    file(binding, "train.log", b"epoch 1\n")
    root = Path(binding["roots"]["source"]["path"])
    original = worker.os.pread
    def replace_root(fd, count, offset):
        raw = original(fd, count, offset)
        root.rename(root.with_name("previous-project"))
        root.mkdir()
        return raw
    monkeypatch.setattr(worker.os, "pread", replace_root)
    assert call(binding, "text", "train.log")["error"]["code"] == "REVISION_CONFLICT"


def test_scheduler_has_bounded_query_time_and_resumable_offset(binding, monkeypatch):
    times = iter([0, 0, 9])
    monkeypatch.setattr(worker.time, "monotonic", lambda: next(times))
    monkeypatch.setattr(worker, "_command", lambda args: "18\n19\n20\n")
    monkeypatch.setattr(worker, "_live_job", lambda *args: None)
    result = worker.execute(binding, {"op": "jobs"})
    assert result["ok"] and result["jobs"] == [] and result["next_offset"] == 1


def test_scheduler_unavailable_and_none_return_controlled_errors(binding, monkeypatch):
    monkeypatch.setattr(worker, "_command", lambda args: None)
    assert worker.execute(binding, {"op": "jobs"})["error"]["code"] == "SCHEDULER_UNAVAILABLE"
    binding["scheduler"] = "none"
    assert worker.execute(binding, {"op": "jobs"})["error"]["code"] == "SCHEDULER_NOT_CONFIGURED"


def test_scheduler_filters_other_projects_and_hides_command(binding, monkeypatch):
    root = binding["roots"]["source"]["path"]
    commands = []
    def run(args):
        commands.append(args)
        if args[0] == "squeue":
            return "18\n19\n20\n"
        if args[-1] == "18":
            return "JobId=18 JobState=RUNNING WorkDir=%s RunTime=00:01:00 Command=SECRET TOKEN=bad NumCPUs=2" % root
        if args[-1] == "19":
            return "JobId=19 JobState=RUNNING WorkDir=/other/project Command=other-private"
        return "JobId=20 JobState=RUNNING WorkDir=%s/sealed StdOut=/outside.log" % root
    monkeypatch.setattr(worker, "_command", run)
    value = worker.execute(binding, {"op": "jobs"})
    assert value["ok"] and [j["job_id"] for j in value["jobs"]] == ["18"]
    assert "SECRET" not in json.dumps(value) and "other-private" not in json.dumps(value)
    assert value["jobs"][0]["gpu_utilisation"] == "UNKNOWN"
    assert commands[0][0] == "squeue"


def test_live_job_stdout_proves_project_scope_and_path_symlinks_do_not(binding, tmp_path, monkeypatch):
    root = Path(binding["roots"]["source"]["path"])
    (root / "logs").mkdir()
    (root / "elsewhere").symlink_to(tmp_path, target_is_directory=True)
    def run(args):
        if args[-1] == "12":
            return "JobId=12 JobState=PENDING WorkDir=/shared/code StdOut=%s/logs/future.log" % root
        return "JobId=13 JobState=RUNNING WorkDir=%s/elsewhere Command=hidden" % root
    monkeypatch.setattr(worker, "_command", run)
    ok = worker.execute(binding, {"op": "job", "job_id": "12"})
    assert ok["ok"] and ok["scope_evidence"]["StdOut"]["root"] == "source"
    assert worker.execute(binding, {"op": "job", "job_id": "13"})["error"]["code"] == "JOB_SCOPE_UNKNOWN"


def test_historical_accounting_requires_matching_project_receipt(binding, monkeypatch):
    root = Path(binding["roots"]["source"]["path"])
    file(binding, "logs/r01.log", b"")
    file(binding, "runs/r01/submission.json", json.dumps({"job_id": "9346", "run_id": "r01",
         "run_dir": str(root / "runs/r01"), "log": str(root / "logs/r01.log"), "command": ["PRIVATE"]}).encode())
    calls = []
    def run(args):
        calls.append(args)
        if args[0] == "scontrol":
            return None
        return "9346|COMPLETED|1|0:0|2026-01-01T00:00:00|2026-01-01T00:00:01|1|\n"
    monkeypatch.setattr(worker, "_command", run)
    result = call(binding, "job", "runs/r01/submission.json", job_id="9346")
    assert result["ok"] and result["state"] == "COMPLETED" and result["elapsed_seconds"] == "1"
    assert "PRIVATE" not in json.dumps(result) and calls[-1][0] == "sacct"
    denied = call(binding, "job", "runs/r01/submission.json", job_id="9347")
    assert denied["error"]["code"] == "JOB_SCOPE_UNKNOWN"
    assert len([c for c in calls if c[0] == "sacct"]) == 1


@pytest.mark.parametrize("change", [{"command": "rm -rf /"}, {"op": "submit"}, {"job_id": "12;bad"},
                                   {"offset": True}, {"limit": -1}, {"root": "other"}])
def test_request_injection_and_bad_parameters_fail(binding, change):
    request = {"op": "job" if "job_id" in change else "text", "root": "source", "path": "log.txt", **change}
    assert not worker.execute(binding, request)["ok"]


def test_standalone_stdin_contract_is_one_json_object(binding):
    file(binding, "report.txt", b"ready\n")
    payload = {"binding": binding, "request": {"op": "text", "root": "source", "path": "report.txt"}}
    process = subprocess.run([sys.executable, "-I", "-B", worker.__file__], input=json.dumps(payload),
                             capture_output=True, text=True, timeout=10)
    assert process.returncode == 0 and process.stderr == ""
    result = json.loads(process.stdout)
    assert result["ok"] and result["text"] == "ready\n" and process.stdout.count("\n") == 1


def test_scheduler_subprocess_bounds_output_while_streaming():
    assert worker._command([sys.executable, "-c", "print('current state')"]) == "current state\n"
    assert worker._command([sys.executable, "-c", "import sys; sys.stdout.write('x' * 300000)"]) is None
    assert worker._command([sys.executable, "-c", "raise SystemExit(2)"]) is None
