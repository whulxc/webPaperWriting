"""Project identity and transport boundaries for direct server reads."""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
import time

import pytest

from paper_studio.research import server_binding as binding
from paper_studio.research import server_transport as transport
from paper_studio.security.policy import StudioError


@pytest.fixture
def grant(tmp_path):
    return {"schema": binding.SCHEMA, "project_id": "study-a", "ssh_host": "registered-science",
            "roots": {"code": {"path": "/srv/projects/study-a", "exclude": ["sealed", "*.pem"]}},
            "scheduler": "slurm", "timeout_seconds": 15}


@pytest.fixture
def cfg(tmp_path, grant):
    return {"project_id": "study-a", "state_root": str(tmp_path / "state"), "server_read": grant}


def success(**data):
    return {"ok": True, "observed_at": datetime.now(timezone.utc).isoformat(), **data}


def test_binding_detaches_and_public_description_omits_transport(cfg, grant):
    grant["ssh_config"] = "/private/ssh/config"
    checked = binding.validate(grant, "study-a")
    checked["roots"]["code"]["exclude"].append("another")
    assert grant["roots"]["code"]["exclude"] == ["sealed", "*.pem"]
    public = binding.describe(cfg)
    assert public["roots"]["code"]["path"] == "/srv/projects/study-a"
    assert public["access"] == "read_only" and public["live"]
    assert "ssh_host" not in public and "ssh_config" not in public
    assert binding.describe({"project_id": "study-a"}) == {"enabled": False}


@pytest.mark.parametrize("change", [
    {"project_id": "another"}, {"schema": "other"}, {"ssh_host": "host; id"},
    {"ssh_host": "-oProxyCommand=bad"}, {"ssh_host": "user@host"},
    {"scheduler": "arbitrary"}, {"command": "uname"}, {"min_interval_seconds": True},
    {"timeout_seconds": 600}, {"timeout_seconds": -1}, {"roots": {}},
    {"ssh_config": "/somewhere\nelse"},
])
def test_invalid_binding_is_rejected(grant, change):
    with pytest.raises(StudioError):
        binding.validate({**grant, **change}, "study-a")


@pytest.mark.parametrize("root", [
    {"path": "/", "exclude": []}, {"path": "/srv", "exclude": []},
    {"path": "/srv/../other", "exclude": []}, {"path": "//srv/a", "exclude": []},
    {"path": "/srv/a", "exclude": ["../other"]}, {"path": "/srv/a", "exclude": ["/other"]},
    {"path": "/srv/a", "exclude": [{}]}, {"path": "/srv/a", "exclude": ["x", "x"]},
])
def test_invalid_roots_are_rejected(grant, root):
    with pytest.raises(StudioError):
        binding.validate({**grant, "roots": {"code": root}}, "study-a")


@pytest.mark.parametrize("change", [
    {"host": "another"}, {"command": "touch file"}, {"op": "run"},
    {"root": "another"}, {"root": []}, {"path": "../outside"},
    {"path": "/etc/passwd"}, {"path": "foo\x00bar"}, {"path": "a\\b"},
    {"offset": -1}, {"limit": True}, {"limit": 65537},
    {"expected_revision": "current"}, {"job_id": "123;id"}, {"pattern": "x\n"},
])
def test_invalid_query_never_opens_ssh(cfg, monkeypatch, change):
    monkeypatch.setattr(transport, "_run", lambda *a: pytest.fail("invalid input reached SSH"))
    with pytest.raises(StudioError):
        transport.query(cfg, {"op": "text", "root": "code", "path": "train.log", **change})


def test_host_owned_command_and_wire_data_are_separate(cfg, monkeypatch):
    calls = []
    def fake(argv, data, timeout, maximum=transport.MAX_RESPONSE):
        calls.append((argv, json.loads(data), timeout))
        return 0, json.dumps(success(text="epoch 4", revision="a" * 64)).encode()
    monkeypatch.setattr(transport, "_run", fake)
    result = transport.query(cfg, {"op": "text", "root": "code", "path": "train.log"})
    argv, payload, timeout = calls[0]
    assert argv[-2] == "registered-science"
    assert argv[-1].startswith("python3 -I -B -c ")
    assert "train.log" not in argv[-1] and "study-a" not in argv[-1]
    assert payload["request"]["path"] == "train.log"
    assert set(payload["binding"]) == {"roots", "scheduler"}
    assert "ssh_config" not in payload["binding"]
    assert "def execute(" in payload["source"]
    assert "StrictHostKeyChecking=yes" in argv and "ClearAllForwardings=yes" in argv
    assert result["live"] and result["cached"] is False
    assert result["project_id"] == "study-a" and result["text"] == "epoch 4"


def test_control_connection_reuses_live_reads_inside_cooldown(cfg, monkeypatch):
    cfg["server_read"]["min_interval_seconds"] = 60
    count = 0
    def fake(argv, payload, timeout, maximum=transport.MAX_RESPONSE):
        nonlocal count
        if "-O" in argv:
            return 0, b""
        count += 1
        for item in argv:
            if item.startswith("ControlPath="):
                Path(item.split("=", 1)[1]).touch()
        return 0, json.dumps(success(text="epoch " + str(count))).encode()
    monkeypatch.setattr(transport, "_run", fake)
    first = transport.query(cfg, {"op": "text", "root": "code", "path": "first.log"})
    second = transport.query(cfg, {"op": "text", "root": "code", "path": "second.log"})
    assert first["text"] == "epoch 1" and second["text"] == "epoch 2"
    assert second["connection_reused"] is True and second["cached"] is False


def test_new_connection_cooldown_survives_an_unavailable_server(cfg, monkeypatch):
    cfg["server_read"]["min_interval_seconds"] = 60
    attempts = []
    def fake(*args):
        attempts.append(True)
        return 255, b"private host error"
    monkeypatch.setattr(transport, "_run", fake)
    request = {"op": "stat", "root": "code", "path": "train.log"}
    with pytest.raises(StudioError, match="registered server connection") as first:
        transport.query(cfg, request)
    assert "private" not in str(first.value)
    with pytest.raises(StudioError) as second:
        transport.query(cfg, request)
    assert second.value.code == "SERVER_CONNECTION_COOLDOWN" and len(attempts) == 1


def test_different_project_and_binding_have_different_control_channels(cfg, monkeypatch):
    channels = []
    def fake(argv, data, *args):
        channels.extend(item for item in argv if item.startswith("ControlPath="))
        return 0, json.dumps(success(entries=[])).encode()
    monkeypatch.setattr(transport, "_run", fake)
    transport.query(cfg, {"op": "list", "root": "code", "path": "."})
    other = deepcopy(cfg)
    other["project_id"] = other["server_read"]["project_id"] = "study-b"
    other["server_read"]["roots"]["code"]["path"] = "/srv/projects/study-b"
    transport.query(other, {"op": "list", "root": "code", "path": "."})
    assert len(set(channels)) == 2


@pytest.mark.parametrize("reply,code", [
    (b"not json", "SERVER_RESPONSE_INVALID"),
    (b'{"ok":true,"ok":false}', "SERVER_RESPONSE_INVALID"),
    (b'{"ok":true,"observed_at":"yesterday"}', "SERVER_RESPONSE_INVALID"),
    (b'{"ok":true,"observed_at":"2026-12-04T11:00:00"}', "SERVER_RESPONSE_INVALID"),
])
def test_invalid_server_receipt_is_rejected(cfg, monkeypatch, reply, code):
    monkeypatch.setattr(transport, "_run", lambda *args: (0, reply))
    with pytest.raises(StudioError) as caught:
        transport.query(cfg, {"op": "stat", "root": "code", "path": "train.log"})
    assert caught.value.code == code


def test_remote_scope_failure_keeps_code_without_private_message(cfg, monkeypatch):
    reply = success()
    reply.update(ok=False, error={"code": "JOB_SCOPE_UNKNOWN", "message": "/private/path"})
    monkeypatch.setattr(transport, "_run", lambda *args: (0, json.dumps(reply).encode()))
    with pytest.raises(StudioError) as caught:
        transport.query(cfg, {"op": "job", "job_id": "9346"})
    assert caught.value.code == "JOB_SCOPE_UNKNOWN" and "/private" not in str(caught.value)


def test_bounded_process_output_and_timeout():
    with pytest.raises(StudioError) as oversized:
        transport._run([sys.executable, "-c", "print('x'*20000)"], b"", 5, 1000)
    assert oversized.value.code == "SERVER_RESPONSE_TOO_LARGE"
    with pytest.raises(StudioError) as delayed:
        transport._run([sys.executable, "-c", "import time; time.sleep(2)"], b"", .03)
    assert delayed.value.code == "SERVER_TIMEOUT"


def test_fixed_bootstrap_executes_only_the_packaged_worker(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    (root / "train.log").write_text("epoch 8\n", encoding="utf-8")
    source = Path(transport.__file__).with_name("server_worker.py").read_text()
    payload = json.dumps({"source": source,
                          "binding": {"roots": {"code": {"path": str(root), "exclude": []}}, "scheduler": "none"},
                          "request": {"op": "text", "root": "code", "path": "train.log"}}).encode()
    code, raw = transport._run([sys.executable, "-I", "-B", "-c", transport.BOOTSTRAP], payload, 10)
    reply = json.loads(raw)
    assert code == 0 and reply["ok"] and reply["text"] == "epoch 8\n"
