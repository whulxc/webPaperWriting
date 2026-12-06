"""Research recipes keep large datasets local and lock source identities."""
import base64
import hashlib
import json
import os
from pathlib import Path
import sys

import pytest

from paper_studio.research import recipes
from paper_studio.security.policy import StudioError


@pytest.fixture
def study(tmp_path):
    root = tmp_path / "study"
    (root / "methods").mkdir(parents=True)
    (root / "data").mkdir()
    script = root / "methods" / "inspect.py"
    script.write_text("print('approved script')\n")
    (root / "data" / "values.csv").write_text("x\n1\n2\n")
    cfg = {"project_id": "research-demo", "project_root": str(root / "PaperWriting"),
           "state_root": str(tmp_path / "state"), "artifact_root": str(tmp_path / "artifacts"),
           "research_project": {"root": str(root), "writable_roots": ["methods"],
                                "readonly_roots": ["data"], "paper_roots": ["PaperWriting"],
                                "recipes": {"inspect": {"script": "methods/inspect.py",
                                    "sha256": hashlib.sha256(script.read_bytes()).hexdigest(),
                                    "max_input_bytes": 32 * 1024 * 1024}}},
           "toolchain": {"python_prefix": sys.prefix}, "limits": {"timeout_seconds": 30}}
    return cfg, root, tmp_path / "job"


def fake_sandbox(snapshot, output, program, request, config):
    assert program == "research"
    assert config["limits"]["max_input_bytes"] > (snapshot / "data").stat().st_size
    folder = output / "artifacts"
    folder.mkdir(parents=True)
    (folder / "summary.json").write_text('{"count":2}')
    (folder / "plot.svg").write_bytes(b"<svg>fixture</svg>")
    return {"status": "completed"}


def test_plan_reads_only_script_and_stats_large_dataset(study, monkeypatch):
    cfg, root, _ = study
    data = root / "data" / "values.csv"
    with data.open("wb") as target:
        target.truncate(16 * 1024 * 1024)
    observed = []
    stream = recipes._stream
    def bounded(fd, maximum, destination=None):
        observed.append(maximum)
        return stream(fd, maximum, destination)
    monkeypatch.setattr(recipes, "_stream", bounded)
    planned = recipes.plan(cfg, "inspect", "data/values.csv")
    assert planned["source_bytes"] == 16 * 1024 * 1024
    assert "source_sha256" not in planned and "expected_sha256" not in planned
    assert observed == [recipes.SCRIPT_BYTES]
    assert planned["build_executed"] is False


def test_streamed_run_returns_summary_and_hash_locked_artifacts(study, monkeypatch):
    cfg, root, job = study
    planned = recipes.plan(cfg, "inspect", "data/values.csv")
    monkeypatch.setattr(recipes, "run_sandbox", fake_sandbox)
    result = recipes.run(cfg, planned, "data/values.csv", planned["expected_revision"], None, job)
    assert result["summary"] == {"count": 2}
    assert result["source_sha256"] == hashlib.sha256((root / "data/values.csv").read_bytes()).hexdigest()
    part = recipes.read_artifact(job, result, "plot.svg", 0, 5)
    assert base64.b64decode(part["data_base64"]) == b"<svg>"
    assert part["next_offset"] == 5 and part["bytes"] == 18


def test_changed_script_rejected_before_execution(study, monkeypatch):
    cfg, root, job = study
    planned = recipes.plan(cfg, "inspect", "data/values.csv")
    (root / "methods" / "inspect.py").write_text("print('different')\n")
    monkeypatch.setattr(recipes, "run_sandbox", lambda *a, **k: pytest.fail("Must reject stale script"))
    with pytest.raises(StudioError, match="pinned analysis script changed"):
        recipes.run(cfg, planned, "data/values.csv", planned["expected_revision"], None, job)


def test_same_size_source_edit_invalidates_revision(study, monkeypatch):
    cfg, root, job = study
    planned = recipes.plan(cfg, "inspect", "data/values.csv")
    (root / "data" / "values.csv").write_text("x\n8\n9\n")
    monkeypatch.setattr(recipes, "run_sandbox", lambda *a, **k: pytest.fail("Must reject stale source"))
    with pytest.raises(StudioError, match="source revision changed"):
        recipes.run(cfg, planned, "data/values.csv", planned["expected_revision"], None, job)


def test_explicit_source_hash_is_verified_before_execution(study, monkeypatch):
    cfg, _, job = study
    planned = recipes.plan(cfg, "inspect", "data/values.csv")
    monkeypatch.setattr(recipes, "run_sandbox", lambda *a, **k: pytest.fail("Must reject bad expected hash"))
    with pytest.raises(StudioError, match="source bytes changed"):
        recipes.run(cfg, planned, "data/values.csv", planned["expected_revision"], "0" * 64, job)


def test_tampered_artifact_rejected(study, monkeypatch):
    cfg, _, job = study
    planned = recipes.plan(cfg, "inspect", "data/values.csv")
    monkeypatch.setattr(recipes, "run_sandbox", fake_sandbox)
    result = recipes.run(cfg, planned, "data/values.csv", planned["expected_revision"], None, job)
    (job / "output" / "artifacts" / "plot.svg").write_bytes(b"<svg>changed</svg>")
    with pytest.raises(StudioError):
        recipes.read_artifact(job, result, "plot.svg")


def test_artifact_chunk_and_name_bounds(study, monkeypatch):
    cfg, _, job = study
    planned = recipes.plan(cfg, "inspect", "data/values.csv")
    monkeypatch.setattr(recipes, "run_sandbox", fake_sandbox)
    result = recipes.run(cfg, planned, "data/values.csv", planned["expected_revision"], None, job)
    with pytest.raises(StudioError):
        recipes.read_artifact(job, result, "plot.svg", 0, 32769)
    with pytest.raises(StudioError):
        recipes.read_artifact(job, result, "../recipe.py")
    assert recipes.read_artifact(job, result, "plot.svg", 18)["chunk_bytes"] == 0


def test_symlink_artifact_is_rejected(study, monkeypatch):
    cfg, root, job = study
    planned = recipes.plan(cfg, "inspect", "data/values.csv")
    monkeypatch.setattr(recipes, "run_sandbox", fake_sandbox)
    result = recipes.run(cfg, planned, "data/values.csv", planned["expected_revision"], None, job)
    target = job / "output" / "artifacts" / "plot.svg"
    target.unlink()
    target.symlink_to(root / "data" / "values.csv")
    with pytest.raises((StudioError, OSError)):
        recipes.read_artifact(job, result, "plot.svg")


def test_invalid_recipe_configuration_rejected(study):
    cfg, _, _ = study
    cfg["research_project"]["recipes"]["inspect"]["script"] = "../outside.py"
    with pytest.raises(StudioError):
        recipes.validate_recipes(cfg)


@pytest.mark.skipif(os.environ.get("RESEARCH_SANDBOX_SMOKE") != "1", reason="Explicit real Linux sandbox smoke")
def test_real_sandbox_streams_over_ten_mib(study):
    cfg, root, job = study
    host_only = job.parent / "host-only-check.txt"
    host_only.write_text("synthetic isolation probe")
    script = root / "methods" / "inspect.py"
    script.write_text(
        "import argparse,json,pathlib,socket\n"
        "p=argparse.ArgumentParser();p.add_argument('--input');p.add_argument('--output');a=p.parse_args()\n"
        "n=0\n"
        "with open(a.input,'rb') as f:\n"
        " while True:\n"
        "  b=f.read(65536)\n"
        "  if not b:break\n"
        "  n+=len(b)\n"
        f"assert not pathlib.Path({str(host_only)!r}).exists()\n"
        "try:\n"
        " socket.create_connection(('1.1.1.1',80),timeout=1)\n"
        "except OSError:pass\n"
        "else:raise RuntimeError('Network isolation missing')\n"
        "pathlib.Path(a.output,'summary.json').write_text(json.dumps({'bytes':n}))\n"
        "pathlib.Path(a.output,'sample.txt').write_text('bounded artifact')\n")
    cfg["research_project"]["recipes"]["inspect"]["sha256"] = hashlib.sha256(script.read_bytes()).hexdigest()
    cfg["limits"]["max_output_bytes"] = 1024 * 1024
    data = root / "data" / "values.csv"
    with data.open("wb") as target:
        target.truncate(12 * 1024 * 1024)
    planned = recipes.plan(cfg, "inspect", "data/values.csv")
    result = recipes.run(cfg, planned, "data/values.csv", planned["expected_revision"], None, job)
    assert result["summary"]["bytes"] == data.stat().st_size
    assert recipes.read_artifact(job, result, "sample.txt")["chunk_bytes"] == 16
    execution = json.loads((job / "output" / "execution.json").read_text())
    assert execution["status"] == "completed"
    assert execution["isolation"]["network"] == "unshared"


def test_multichunk_download_reads_only_requested_artifact_bytes(study, monkeypatch):
    cfg, _, job = study
    payload = bytes(range(256)) * 8192
    def make_large(snapshot, output, program, request, config):
        fake_sandbox(snapshot, output, program, request, config)
        (output / "artifacts" / "large.bin").write_bytes(payload)
    monkeypatch.setattr(recipes, "run_sandbox", make_large)
    planned = recipes.plan(cfg, "inspect", "data/values.csv")
    result = recipes.run(cfg, planned, "data/values.csv", planned["expected_revision"], None, job)
    manifest = job / recipes.MANIFEST_NAME
    assert manifest.parent != job / "output"
    assert manifest.stat().st_uid == os.getuid()
    assert all(set(entry) == {"name", "bytes", "sha256"} for entry in result["artifacts"])
    monkeypatch.setattr(recipes, "_stream", lambda *a, **k: pytest.fail("Chunk reads must not scan whole files"))
    pread = os.pread
    observed = []
    def bounded(descriptor, length, offset):
        observed.append((offset, length))
        return pread(descriptor, length, offset)
    monkeypatch.setattr(recipes.os, "pread", bounded)
    received = hashlib.sha256()
    offset = 0
    while offset is not None:
        part = recipes.read_artifact(job, result, "large.bin", offset)
        raw = base64.b64decode(part["data_base64"])
        assert len(raw) <= 32768 and hashlib.sha256(raw).hexdigest() == part["chunk_sha256"]
        received.update(raw)
        offset = part["next_offset"]
    expected = next(entry["sha256"] for entry in result["artifacts"] if entry["name"] == "large.bin")
    assert received.hexdigest() == expected == hashlib.sha256(payload).hexdigest()
    assert len(observed) == 64 and sum(length for _, length in observed) == len(payload)


def test_same_size_artifact_edit_with_restored_mtime_is_rejected(study, monkeypatch):
    cfg, _, job = study
    planned = recipes.plan(cfg, "inspect", "data/values.csv")
    def make_with_whole_second_time(snapshot, output, program, request, config):
        fake_sandbox(snapshot, output, program, request, config)
        target = output / "artifacts" / "plot.svg"
        seconds = target.stat().st_mtime_ns // 1000000000 * 1000000000
        os.utime(target, ns=(seconds, seconds))
    monkeypatch.setattr(recipes, "run_sandbox", make_with_whole_second_time)
    result = recipes.run(cfg, planned, "data/values.csv", planned["expected_revision"], None, job)
    target = job / "output" / "artifacts" / "plot.svg"
    original = target.stat()
    target.write_bytes(b"<svg>changed</svg>")
    os.utime(target, ns=(original.st_atime_ns, original.st_mtime_ns))
    assert target.stat().st_size == original.st_size
    assert target.stat().st_mtime_ns == original.st_mtime_ns
    with pytest.raises(StudioError, match="artifact changed"):
        recipes.read_artifact(job, result, "plot.svg")


def test_replaced_artifact_with_identical_bytes_is_rejected(study, monkeypatch):
    cfg, _, job = study
    planned = recipes.plan(cfg, "inspect", "data/values.csv")
    monkeypatch.setattr(recipes, "run_sandbox", fake_sandbox)
    result = recipes.run(cfg, planned, "data/values.csv", planned["expected_revision"], None, job)
    target = job / "output" / "artifacts" / "plot.svg"
    replacement = target.with_name("replacement.svg")
    replacement.write_bytes(target.read_bytes())
    os.replace(replacement, target)
    with pytest.raises(StudioError, match="artifact changed"):
        recipes.read_artifact(job, result, "plot.svg")


def test_public_manifest_cannot_replace_private_completion_hash(study, monkeypatch):
    cfg, _, job = study
    planned = recipes.plan(cfg, "inspect", "data/values.csv")
    monkeypatch.setattr(recipes, "run_sandbox", fake_sandbox)
    result = recipes.run(cfg, planned, "data/values.csv", planned["expected_revision"], None, job)
    result["artifacts"][0]["sha256"] = "0" * 64
    with pytest.raises(StudioError, match="private completion manifest"):
        recipes.read_artifact(job, result, "plot.svg")


def test_worker_output_cannot_supply_private_completion_manifest(study, monkeypatch):
    cfg, _, job = study
    def make_untrusted(snapshot, output, program, request, config):
        fake_sandbox(snapshot, output, program, request, config)
        assert not (output.parent / recipes.MANIFEST_NAME).exists()
        (output / recipes.MANIFEST_NAME).write_text('{"artifacts":[]}')
    monkeypatch.setattr(recipes, "run_sandbox", make_untrusted)
    planned = recipes.plan(cfg, "inspect", "data/values.csv")
    result = recipes.run(cfg, planned, "data/values.csv", planned["expected_revision"], None, job)
    trusted = json.loads((job / recipes.MANIFEST_NAME).read_text())
    assert len(trusted["artifacts"]) == 1
    assert recipes.read_artifact(job, result, "plot.svg")["bytes"] == 18
