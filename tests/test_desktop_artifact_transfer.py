"""Boundary regressions for project-bound Desktop artifact data transfers."""
import hashlib
import io
from pathlib import Path
import zipfile

import pytest

from paper_studio.drive import artifact_transfer as transfer
from paper_studio.drive import desktop_artifact_native as native
from paper_studio.security.policy import StudioError, fail, sha

DATA = b"sample,value\nA1,1.0\n"


@pytest.fixture
def cfg(tmp_path):
    project = tmp_path / "paper"
    project.mkdir()
    return {
        "project_id": "paper-alpha", "_config_revision": "revision-alpha",
        "project_root": str(project), "state_root": str(tmp_path / "state"),
        "writable_roots": ["reviews"], "readonly_roots": ["materials"],
        "drive_desktop": {"project_folder": "Paper Alpha", "project_folder_id": "cloud-project-alpha"},
    }


def read_result(data=DATA, file_id="cloud-file-alpha"):
    return {
        "file_id": file_id, "parent_id": "cloud-version-alpha", "sha256": sha(data),
        "bytes": len(data), "data": data, "drivefs_identity_verified": True,
        "project_folder_id": "cloud-project-alpha",
        "ancestry": [
            {"relative_path": "", "file_id": "cloud-project-alpha", "directory": True},
            {"relative_path": "R1", "file_id": "cloud-version-alpha", "directory": True},
            {"relative_path": "R1/profile.csv", "file_id": file_id, "directory": False},
        ],
    }


def arguments(**changes):
    return {
        "action": "import", "path": "R1/profile.csv", "file_id": "cloud-file-alpha",
        "expected_sha256": sha(DATA), "destination": "reviews/R1/candidates/profile.csv", **changes,
    }


def test_import_preserves_bytes_history_and_durable_identity(cfg, monkeypatch):
    monkeypatch.setattr(native, "read", lambda *a, **k: read_result())
    first = transfer.dispatch(cfg, arguments())
    destination = Path(cfg["project_root"]) / first["destination"]
    assert destination.read_bytes() == DATA
    assert first["local_copy_verified"] and not first["reused"]
    assert first["source"]["drivefs_identity_verified"]
    assert not first["source"]["cloud_verified"]
    # Repeat after reconstructing all Python objects, as after service restart.
    second = transfer.dispatch(dict(cfg), dict(arguments()))
    assert second["reused"] and second["transfer_id"] == first["transfer_id"]
    assert len(list((Path(cfg["state_root"]) / "desktop-artifact-transfers").glob("*.json"))) == 1
    assert destination.read_bytes() == DATA
    import json
    history = json.loads(Path(second["receipt_path"]).read_text())["observations"]
    assert len(history) == 2
    assert not history[0]["result"]["reused"] and history[1]["result"]["reused"]


def test_conflict_never_replaces_existing_candidate(cfg, monkeypatch):
    destination = Path(cfg["project_root"]) / arguments()["destination"]
    destination.parent.mkdir(parents=True)
    destination.write_bytes(b"Author candidate")
    monkeypatch.setattr(native, "read", lambda *a, **k: read_result())
    with pytest.raises(StudioError) as error:
        transfer.dispatch(cfg, arguments())
    assert error.value.code == "REVISION_CONFLICT"
    assert destination.read_bytes() == b"Author candidate"


@pytest.mark.parametrize("path", ["materials/candidates/x.csv", "other/candidates/x.csv", "reviews/R1/x.csv"])
def test_import_only_reaches_candidates_under_selected_write_scope(cfg, monkeypatch, path):
    monkeypatch.setattr(native, "read", lambda *a, **k: pytest.fail("Source opened before scope check"))
    with pytest.raises(StudioError) as error:
        transfer.dispatch(cfg, arguments(destination=path))
    assert error.value.code == "WRITE_DENIED"


def test_symlink_candidate_ancestor_is_denied(cfg, monkeypatch, tmp_path):
    reviews = Path(cfg["project_root"]) / "reviews"
    reviews.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (reviews / "R1").symlink_to(outside, target_is_directory=True)
    monkeypatch.setattr(native, "read", lambda *a, **k: pytest.fail("Source opened"))
    with pytest.raises(StudioError) as error:
        transfer.dispatch(cfg, arguments())
    assert error.value.code == "PATH_DENIED"
    assert list(outside.iterdir()) == []


@pytest.mark.parametrize("changes,code", [
    ({"expected_sha256": None}, "INVALID_ARGUMENT"),
    ({"file_id": "bad/id"}, "INVALID_ARGUMENT"),
    ({"expected_sha256": "0" * 63}, "INVALID_ARGUMENT"),
    ({"path": "../profile.csv"}, "PATH_DENIED"),
    ({"path": "R1/profile.exe"}, "ARTIFACT_TYPE_DENIED"),
    ({"project_id": "paper-beta"}, "PROJECT_DENIED"),
    ({"expected_config_revision": "changed"}, "CONFIG_CHANGED"),
    ({"destination": "reviews/R1/candidates/profile.png"}, "ARTIFACT_TYPE_MISMATCH"),
    ({"extra": "argument"}, "INVALID_ARGUMENT"),
])
def test_invalid_identity_and_type_are_denied_before_host_call(cfg, monkeypatch, changes, code):
    monkeypatch.setattr(native, "read", lambda *a, **k: pytest.fail("Source opened"))
    with pytest.raises(StudioError) as error:
        transfer.dispatch(cfg, arguments(**changes))
    assert error.value.code == code


@pytest.mark.parametrize("code", ["DESKTOP_SYNC_PENDING", "DRIVE_FILE_ID_MISMATCH", "DRIVE_FOLDER_DENIED", "REVISION_CONFLICT"])
def test_unsynchronized_and_mismatched_sources_leave_no_candidate(cfg, monkeypatch, code):
    monkeypatch.setattr(native, "read", lambda *a, **k: fail(code, "Synthetic transport boundary fixture"))
    with pytest.raises(StudioError) as error:
        transfer.dispatch(cfg, arguments())
    assert error.value.code == code
    assert not (Path(cfg["project_root"]) / arguments()["destination"]).exists()


def test_imported_source_files_are_data_and_never_executed(cfg, monkeypatch):
    data = b"raise RuntimeError('The plotting source must remain unexecuted')\n"
    monkeypatch.setattr(native, "read", lambda *a, **k: read_result(data))
    a = arguments(path="R1/plot.py", expected_sha256=sha(data),
                  destination="reviews/R1/candidates/plot.py")
    result = transfer.dispatch(cfg, a)
    assert result["local_copy_verified"]
    assert (Path(cfg["project_root"]) / a["destination"]).read_bytes() == data


def test_export_checks_source_hash_and_requires_candidate_scope(cfg, monkeypatch):
    path = Path(cfg["project_root"]) / arguments()["destination"]
    path.parent.mkdir(parents=True)
    path.write_bytes(DATA)
    monkeypatch.setattr(native, "copy", lambda *a, **k: pytest.fail("Unverified bytes copied"))
    for source, digest, code in [
        (arguments()["destination"], "0" * 64, "REVISION_CONFLICT"),
        ("materials/source.csv", sha(DATA), "WRITE_DENIED"),
        ("reviews/source.csv", sha(DATA), "WRITE_DENIED"),
    ]:
        with pytest.raises(StudioError) as error:
            transfer.dispatch(cfg, {"action": "export", "path": source,
                                   "expected_sha256": digest, "version": "R1"})
        assert error.value.code == code


def test_export_success_is_explicitly_pending_remote_verification(cfg, monkeypatch):
    path = Path(cfg["project_root"]) / arguments()["destination"]
    path.parent.mkdir(parents=True)
    path.write_bytes(DATA)
    calls = []

    def copy(data, digest, directory, folder, version, filename):
        calls.append((data, digest, directory, folder))
        return {
            "local_copy_verified": True, "sha256": digest, "bytes": len(data),
            "reused": len(calls) > 1, "version": version, "filename": filename,
            "cloud_status": "pending", "windows_path": "Synthetic fixture destination",
        }

    monkeypatch.setattr(native, "copy", copy)
    monkeypatch.setattr(native, "read", lambda *a, **k: {key: value for key, value in read_result().items() if key != "data"})
    a = {"action": "export", "path": arguments()["destination"], "expected_sha256": sha(DATA), "version": "R1"}
    first = transfer.dispatch(cfg, a)
    assert first["cloud_status"] == "awaiting_remote_byte_verification"
    assert not first["cloud_verified"] and not first["destination"]["cloud_verified"]
    assert first["destination"]["source_navigation_url"].endswith("/cloud-file-alpha/view?usp=drivesdk")
    assert "drive_url" not in first["destination"] and first["destination"]["preview_ready"] is False
    assert calls[0] == (DATA, sha(DATA), "Paper Alpha", "cloud-project-alpha")
    second = transfer.dispatch(cfg, a)
    assert second["reused"] and first["transfer_id"] == second["transfer_id"]


def test_export_sync_delay_retains_successful_copy_and_can_retry(cfg, monkeypatch):
    path = Path(cfg["project_root"]) / arguments()["destination"]
    path.parent.mkdir(parents=True)
    path.write_bytes(DATA)
    monkeypatch.setattr(native, "copy", lambda *a, **k: {
        "local_copy_verified": True, "sha256": sha(DATA), "bytes": len(DATA),
        "reused": False, "cloud_status": "pending",
    })
    monkeypatch.setattr(native, "read", lambda *a, **k: fail("DESKTOP_SYNC_PENDING", "Synthetic DriveFS delay"))
    result = transfer.dispatch(cfg, {"action": "export", "path": arguments()["destination"],
                                    "expected_sha256": sha(DATA), "version": "R1"})
    assert result["local_copy_verified"] and not result["cloud_verified"]
    assert result["cloud_status"] == "pending"
    assert result["sync_observation"]["code"] == "DESKTOP_SYNC_PENDING"
    assert Path(result["receipt_path"]).is_file()


def test_project_identity_does_not_inherit_another_projects_folder(cfg, monkeypatch, tmp_path):
    observed = []

    def read(directory, folder, path, **options):
        observed.append((directory, folder))
        if folder != "cloud-project-alpha":
            fail("DRIVE_FOLDER_DENIED", "Synthetic different project binding")
        return read_result()

    monkeypatch.setattr(native, "read", read)
    transfer.dispatch(cfg, arguments())
    beta = {**cfg, "project_id": "paper-beta",
            "drive_desktop": {"project_folder": "Paper Beta", "project_folder_id": "cloud-project-beta"}}
    with pytest.raises(StudioError) as error:
        transfer.dispatch(beta, arguments())
    assert error.value.code == "DRIVE_FOLDER_DENIED"
    assert observed == [("Paper Alpha", "cloud-project-alpha"), ("Paper Beta", "cloud-project-beta")]


@pytest.mark.parametrize("name,data", [
    ("figure.svg", b'<svg xmlns="http://www.w3.org/2000/svg"><path d="M0 0L1 1"/></svg>'),
    ("data.json", b'{"A1":[0,1]}'), ("plot.py", b"print('source only')\n"),
    ("figure.tex", b"\\begin{tikzpicture}\\end{tikzpicture}\n"),
    ("data.csv", DATA), ("image.png", b"\x89PNG\r\n\x1a\nfixture"),
    ("figure.pdf", b"%PDF-1.7\nfixture"),
])
def test_scientific_formats_are_admitted_as_data(name, data):
    transfer._validate_data(name, data)


@pytest.mark.parametrize("name,data", [
    ("figure.svg", b'<!DOCTYPE svg [<!ENTITY x SYSTEM "file:///etc/passwd">]><svg/>'),
    ("data.json", b'{broken'), ("plot.py", b"\x00"), ("figure.pdf", b"PDF"),
    ("figure.pptx", b"not a zip"),
])
def test_malformed_declared_types_are_denied(name, data):
    with pytest.raises(StudioError) as error:
        transfer._validate_data(name, data)
    assert error.value.code == "ARTIFACT_TYPE_MISMATCH"


def test_pptx_archive_requires_native_presentation_parts(tmp_path):
    from paper_studio.pptx.create import create_deck
    path = tmp_path / "fixture.pptx"
    create_deck(path, {"slides": [{"objects": []}]})
    stream = io.BytesIO(path.read_bytes())
    transfer._validate_data("figure.pptx", stream.getvalue())
    transfer._validate_data("sources.zip", stream.getvalue())

    with zipfile.ZipFile(stream, "a") as output:
        output.writestr("ppt/vbaProject.bin", b"Prohibited macro fixture")
    with pytest.raises(StudioError) as error:
        transfer._validate_data("figure.pptx", stream.getvalue())
    assert error.value.code == "ARTIFACT_TYPE_MISMATCH"


def test_atomic_copy_failure_does_not_publish_partial_data(cfg, monkeypatch):
    from paper_studio.drive import artifact_transfer as module
    original = module.os.write
    invoked = False

    def broken(descriptor, data):
        nonlocal invoked
        if not invoked:
            invoked = True
            original(descriptor, data[:4])
            raise OSError(28, "Synthetic full volume")
        return original(descriptor, data)

    monkeypatch.setattr(module.os, "write", broken)
    monkeypatch.setattr(native, "read", lambda *a, **k: read_result())
    with pytest.raises(StudioError):
        transfer.dispatch(cfg, arguments())
    destination = Path(cfg["project_root"]) / arguments()["destination"]
    assert not destination.exists()
    assert list(destination.parent.glob(".artifact-transfer-*")) == []
    monkeypatch.setattr(module.os, "write", original)
    assert transfer.dispatch(cfg, arguments())["local_copy_verified"]


def test_broad_manuscript_write_scope_does_not_authorize_figure_transfers(cfg, monkeypatch):
    cfg["writable_roots"].append("manuscript")
    monkeypatch.setattr(native, "read", lambda *a, **k: pytest.fail("Out-of-scope source opened"))
    assert "manuscript" not in transfer.candidate_directories(cfg)
    with pytest.raises(StudioError) as error:
        transfer.dispatch(cfg, arguments(destination="manuscript/candidates/profile.csv"))
    assert error.value.code == "WRITE_DENIED"


def test_explicit_configured_figure_root_is_intersected_with_writable_scopes(cfg):
    cfg["execution_policy"] = {"figure_root": "custom/figure-area"}
    cfg["writable_roots"] = ["custom", "reviews/webcodex"]
    assert transfer.candidate_directories(cfg) == ["custom/figure-area", "reviews/webcodex"]
    transfer._candidate(cfg, "custom/figure-area/candidates/curve.svg")
    transfer._candidate(cfg, "reviews/webcodex/review-v1/candidates/curve.svg")
    with pytest.raises(StudioError):
        transfer._candidate(cfg, "custom/unrelated/candidates/curve.svg")


@pytest.mark.parametrize("content", [
    b'<svg xmlns="http://www.w3.org/2000/svg"><script>bad()</script></svg>',
    b'<svg xmlns="http://www.w3.org/2000/svg"><image href="https://example.invalid/x.png"/></svg>',
    b'<svg xmlns="http://www.w3.org/2000/svg"><path onclick="bad()" d="M0 0"/></svg>',
])
def test_source_svg_reuses_the_existing_resource_and_script_guard(content):
    with pytest.raises(StudioError) as error:
        transfer._validate_data("figure.svg", content)
    assert error.value.code == "ARTIFACT_TYPE_MISMATCH"


def test_completed_build_export_uses_its_own_project_artifact_manifest(cfg, monkeypatch):
    import json
    cfg.update(artifact_root=str(Path(cfg["project_root"]) / "builds"),
               artifact_layout="project-builds-v1", native_artifact_project="native-alpha-artifacts")
    build_id = "rb_" + "1" * 24
    job = Path(cfg["artifact_root"]) / build_id
    (job / "output").mkdir(parents=True)
    (job / "output" / "curve.csv").write_bytes(DATA)
    state = {"build_id": build_id, "project_id": cfg["project_id"], "status": "completed",
             "artifacts": [{"path": "curve.csv", "bytes": len(DATA), "sha256": sha(DATA), "mime_type": "text/csv"}]}
    (job / "status.json").write_text(json.dumps(state))
    args = {"action": "export", "build_id": build_id, "path": "curve.csv",
            "expected_sha256": sha(DATA), "version": "R1"}
    raw, source = transfer._export_source(cfg, args)
    assert raw == DATA
    assert source == {"build_id": build_id, "path": "curve.csv", "artifact_sha256": sha(DATA)}
    state["project_id"] = "another-project"
    (job / "status.json").write_text(json.dumps(state))
    with pytest.raises(StudioError) as error:
        transfer._export_source(cfg, args)
    assert error.value.code == "PROJECT_DENIED"
    state["project_id"] = cfg["project_id"]
    state["status"] = "failed"
    (job / "status.json").write_text(json.dumps(state))
    with pytest.raises(StudioError) as error:
        transfer._export_source(cfg, args)
    assert error.value.code == "BUILD_NOT_COMPLETE"
    state["status"] = "completed"
    (job / "status.json").write_text(json.dumps(state))
    (job / "output" / "curve.csv").write_bytes(DATA + b"tampered")
    with pytest.raises(StudioError) as error:
        transfer._export_source(cfg, args)
    assert error.value.code == "ARTIFACT_TAMPERED"
