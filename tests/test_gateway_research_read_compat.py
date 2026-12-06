"""Legacy file-read schema stays scoped to explicit read-only research grants."""
from copy import deepcopy
from pathlib import Path
import hashlib
import json
import os

import pytest

from paper_studio.gateway.main import Gateway
from paper_studio.gateway import research_read_compat as compat
from paper_studio.research import interface as research
from paper_studio.security.policy import StudioError


def test_configured_secondary_research_project_can_read_through_an_older_client(tmp_path):
    connection = {"schema_version": 1, "software_id": "webcodex-paper-studio",
                  "instance_id": "fixture", "client_id": "fixture", "admission_profile": "paper-editor.v4",
                  "admitted_tools": ["paper_read_files", "research_read"]}
    projects = []
    for name in ("primary", "review"):
        root = tmp_path / name / "source"
        root.mkdir(parents=True)
        (root / "entry.md").write_text(name, encoding="utf-8")
        projects.append({"project_id": name, "project_root": str(root),
                         "state_root": str(root.parent / "state"), "artifact_root": str(root.parent / "artifacts"),
                         "native_project": "fixture:" + name, "native_artifact_project": "fixture:" + name + "-assets",
                         "writable_roots": [], "readonly_roots": []})
    primary, review = projects
    review["research_project"] = {"root": review["project_root"], "writable_roots": [],
                                  "readonly_roots": [], "paper_roots": []}
    review["admitted_tools"] = ["paper_read_files", "research_read"]
    path = tmp_path / "connection.json"
    path.write_text(json.dumps({**connection, **primary, "projects": [review]}), encoding="utf-8")
    gateway = Gateway(path)
    gateway.client = lambda *args: pytest.fail("this read-only project does not use a Native alias")
    revision = gateway.cfg()["_config_revision"]
    result = gateway.call("paper_read_files", {"project_id": "review", "expected_config_revision": revision,
                                                 "items": [{"path": "entry.md"}]})
    assert result["items"][0]["output"]["text"] == "review"
    assert result["file_identities"][0]["sha256"] == hashlib.sha256(b"review").hexdigest()


@pytest.fixture
def selected(tmp_path):
    root = tmp_path / "snapshot"
    root.mkdir()
    (root / "src").mkdir()
    (root / "REVIEW_START.md").write_bytes("# Review\n中文范围\nthird\n".encode())
    (root / "src/model.py").write_bytes(b"def value():\r\n    return 7\r\n")
    cfg = {
        "project_id": "review-fixture", "project_root": str(root),
        "state_root": str(tmp_path / "private"), "artifact_root": str(tmp_path / "artifacts"),
        "_config_revision": "a" * 64, "_project_tool_ceiling": True,
        "native_project": "fixture:native", "writable_roots": [],
        "readonly_roots": ["src", "REVIEW_START.md"], "credentials": {},
        "admission_profile": "paper-editor.project.v1",
        "admitted_tools": ["paper_read_files", "research_read"],
        "research_project": {"root": str(root), "writable_roots": [],
                             "readonly_roots": ["src", "REVIEW_START.md"], "paper_roots": []},
    }
    gateway = Gateway(tmp_path / "unused.json")
    gateway.cfg = lambda: cfg
    gateway.client = lambda *a, **k: pytest.fail("compatibility reads must not call Native")
    return root, cfg, gateway


def read(selected, items=None, **args):
    _, cfg, gateway = selected
    request = {"project_id": cfg["project_id"], "expected_config_revision": cfg["_config_revision"],
               "items": items or [{"path": "REVIEW_START.md"}], **args}
    return gateway.call("paper_read_files", request)


def test_line_ranges_and_source_identity_do_not_issue_native_edit_revision(selected):
    root, _, _ = selected
    result = read(selected, [{"path": "REVIEW_START.md", "start_line": 2, "limit": 1},
                             {"path": "src/model.py", "start_line": 1, "limit": 2}])
    assert result["source"] == "research_read" and result["read_only"] is True
    first = result["items"][0]["output"]
    assert first["text"] == "中文范围\n"
    assert first["next_start_line"] == 3 and first["total_lines"] == 3
    assert result["items"][1]["output"]["text"] == "def value():\r\n    return 7\r\n"
    assert result["file_identities"][0]["sha256"] == hashlib.sha256((root/"REVIEW_START.md").read_bytes()).hexdigest()
    assert result["file_identities"][0]["revision_kind"] == "filesystem_identity"
    assert '"read_revision":' not in json.dumps(result)


def test_unicode_crosses_research_pages_and_final_page_has_no_followup(selected):
    root, _, _ = selected
    data = ("a" * 65535 + "方法🙂\nlast").encode()
    (root/"src/large.py").write_bytes(data)
    result = read(selected, [{"path":"src/large.py","start_line":2,"limit":1}])
    assert result["items"][0]["output"]["text"] == "last"
    assert result["items"][0]["output"]["next_start_line"] is None
    assert result["file_identities"][0]["sha256"] == hashlib.sha256(data).hexdigest()


@pytest.mark.parametrize("path", ["../outside.py", "/etc/passwd", "src/../../outside.py",
                                  "C:\\outside.py", ".env", "@server/text/code/source.py"])
def test_traversal_private_absolute_and_server_paths_are_not_compatibility_reads(selected, path):
    with pytest.raises(StudioError):
        read(selected, [{"path":path}])


def test_symlink_and_hardlink_sources_are_rejected(selected):
    root, _, _ = selected
    (root/"src/link.py").symlink_to(root/"src/model.py")
    os.link(root/"REVIEW_START.md", root/"src/hard.md")
    for path in ["src/link.py","src/hard.md"]:
        with pytest.raises(StudioError) as error:
            read(selected, [{"path":path}])
        assert error.value.code == "PATH_DENIED"


@pytest.mark.parametrize("name,raw", [("artifact.pdf",b"%PDF-text"), ("blob.txt",b"text\x00binary"),
                                     ("invalid.txt",b"\xff\xfe")])
def test_binary_and_invalid_utf8_are_rejected(selected, name, raw):
    root, _, _ = selected
    (root/"src"/name).write_bytes(raw)
    with pytest.raises(StudioError):
        read(selected, [{"path":"src/"+name}])


def test_expected_native_revision_is_refused(selected):
    with pytest.raises(StudioError) as error:
        read(selected, [{"path":"REVIEW_START.md","expected_read_revision":12}])
    assert error.value.code == "REVISION_UNSUPPORTED"


@pytest.mark.parametrize("change", ["missing_research_read", "missing_explicit_ceiling", "paper_writable", "research_writable", "different_root"])
def test_grant_must_remain_explicitly_read_only_and_identical(selected, change):
    root, cfg, _ = selected
    if change == "missing_research_read":
        cfg["admitted_tools"].remove("research_read")
    elif change == "missing_explicit_ceiling":
        cfg.pop("admitted_tools")
    elif change == "paper_writable":
        cfg["writable_roots"] = ["src"]
    elif change == "research_writable":
        cfg["research_project"]["writable_roots"] = ["src"]
    else:
        cfg["research_project"]["root"] = str(root/"src")
    with pytest.raises(StudioError) as error:
        read(selected)
    assert error.value.code == "PERMISSION_DENIED"


def test_other_project_and_stale_binding_are_rejected(selected):
    for args, code in [({"project_id":"another-project"},"PROJECT_DENIED"),
                       ({"expected_config_revision":"b"*64},"CONFIG_CHANGED")]:
        with pytest.raises(StudioError) as error:
            read(selected, **args)
        assert error.value.code == code


def test_response_and_total_source_input_budgets_are_enforced(selected, monkeypatch):
    root, _, _ = selected
    (root/"src/long.txt").write_text("x"*3000)
    with pytest.raises(StudioError) as error:
        read(selected, [{"path":"src/long.txt"}], max_result_bytes=1024)
    assert error.value.code == "OUTPUT_LIMIT"
    monkeypatch.setattr(compat, "MAX_INPUT_BYTES", 16)
    with pytest.raises(StudioError) as error:
        read(selected)
    assert error.value.code == "INPUT_LIMIT"


def test_source_changes_between_pages_or_before_batch_return_fail(selected, monkeypatch):
    root, _, _ = selected
    original = research.dispatch
    changed = False
    def changing(cfg, name, args):
        nonlocal changed
        result = original(cfg, name, args)
        if args.get("action","text") == "text" and not changed:
            changed = True
            (root/"REVIEW_START.md").write_text("changed source\n")
        return result
    monkeypatch.setattr(research,"dispatch",changing)
    with pytest.raises(StudioError) as error:
        read(selected)
    assert error.value.code == "REVISION_CONFLICT"


def test_default_native_route_is_unchanged_without_additional_marker(selected):
    _, cfg, gateway = selected
    cfg.pop("_project_tool_ceiling")
    calls = []
    class Native:
        def call(self, name, args):
            calls.append((name,args))
            return {"structuredContent":{"items":[{"path":"REVIEW_START.md",
                "output":{"text":"# Review\n中文范围\nthird\n","read_revision":41}}]}}
    gateway.client = lambda *a, **k: Native()
    result = read(selected)
    assert calls[0][0] == "read_files"
    assert result["native_result"]["items"][0]["output"]["read_revision"] == 41
    assert "compatibility_tool" not in result


def test_narrowed_pdf_preview_checks_selected_project_admission(selected, monkeypatch):
    _, cfg, gateway = selected
    base = deepcopy(cfg)
    base.pop("_project_tool_ceiling")
    base["project_id"] = "default-fixture"
    base["_projects"] = [cfg]
    gateway.cfg = lambda: base
    monkeypatch.setattr("paper_studio.gateway.preview.describe_current",
                        lambda *a, **k: pytest.fail("denied preview must not run"))
    with pytest.raises(StudioError) as error:
        gateway.call("paper_pdf_preview", {"project_id":cfg["project_id"]})
    assert error.value.code == "PERMISSION_DENIED"


def test_narrowed_grant_cannot_write_through_paper_or_research_tools(selected):
    _, cfg, gateway = selected
    for name, fields in [("paper_edit_files", {"changes":[{"kind":"create","path":"src/new.py","text":"x"}]}),
                         ("research_write", {"action":"write","path":"src/new.py","text":"x","expected_revision":"absent"})]:
        with pytest.raises(StudioError) as error:
            gateway.call(name, {"project_id":cfg["project_id"], "expected_config_revision":cfg["_config_revision"], **fields})
        assert error.value.code == "PERMISSION_DENIED"
