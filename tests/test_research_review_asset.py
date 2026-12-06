"""The same verified review copy is offered to weekly reports, slides, and papers."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
import struct

import pytest

from paper_studio.drive import review_standard, review_upload
from paper_studio.security.policy import StudioError


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "writing"
    (root / "inputs").mkdir(parents=True)
    (root / "PROJECT.yaml").write_text(json.dumps({"project_id": "study", "logical_paths": {"reviews": "assessment"}}))
    return {"project_id": "study", "project_root": str(root), "state_root": str(tmp_path / "private"),
            "writable_roots": ["assessment"], "readonly_roots": ["inputs"], "review_drive_folder_id": "study-folder"}, root


def png(width=2300, height=1200):
    import zlib

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    header = struct.pack(">II5B", width, height, 1, 0, 0, 0, 0)
    raster = bytes((1 + (width + 7) // 8) * height)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(raster)) + chunk(b"IEND", b"")


def test_verified_receipt_presents_only_actual_figure(project, monkeypatch):
    cfg, root = project
    data = png()
    (root / "inputs/figure.png").write_bytes(data)
    calls = []
    def publish(cfg, **kwargs):
        calls.append(kwargs)
        return {"file_id": "observed-file", "url": "https://drive.google.com/file/d/observed-file/view?usp=drivesdk",
                "access_verified": True, "metadata_verified": True}
    monkeypatch.setattr(review_upload.target_display, "publish_review_asset", publish)
    receipt = review_upload.publish(cfg, asset="inputs/figure.png")
    assert calls[0]["project_folder_id"] == calls[0]["parent_id"] == "study-folder"
    assert calls[0]["role"] == "figure_source"
    assert receipt["editable_source_sha256"] == sha256(data).hexdigest()
    assert receipt["review_markdown"] == "Google Drive 在线审阅\n\n[高清图件 PNG](https://drive.google.com/file/d/observed-file/view?usp=drivesdk)"


@pytest.mark.parametrize("receipt", [
    {"file_id": "pending", "cloud_verified": False},
    {"file_id": "x", "url":"https://drive.google.com/open?id=x", "metadata_verified":True, "access_verified":True},
    {"file_id": "x", "metadata_verified": True},
])
def test_pending_receipt_has_no_review_link(receipt):
    with pytest.raises(StudioError, match="verif"):
        review_standard.review_markdown(receipt)


@pytest.mark.parametrize("kind,language,expected", [
    ("manuscript","zh","中文审阅版 PDF"), ("manuscript","en","英文审阅版 PDF"),
    ("redline","zh","高亮修订对照版 PDF"), ("slides","shared","汇报审阅版 PDF"),
    ("experiment","shared","审查报告 PDF")])
def test_response_labels_match_actual_review(kind, language, expected):
    receipt = {"file_id":"observed", "access_verified":True, "metadata_verified":True,
               "url":"https://drive.google.com/file/d/observed/view?usp=drivesdk"}
    assert f"[{expected}]" in review_standard.review_markdown(receipt, kind=kind, language=language)


def test_existing_production_tex_uses_its_actual_pdf(project):
    cfg, root = project
    (root / "inputs/paper.tex").write_text("content")
    pdf = b"%PDF-1.7 actual content fixture"
    (root / "inputs/built.pdf").write_bytes(pdf)
    result = review_upload.prepare(cfg, "inputs/paper.tex", prepared_preview="inputs/built.pdf")
    assert result["sha256"] == sha256(pdf).hexdigest()
    assert result["name"] == "paper.pdf"
    with pytest.raises(StudioError, match="expected SHA"):
        review_upload.publish(cfg, asset="inputs/paper.tex", prepared_preview="inputs/built.pdf", expected_sha256="f"*64)
    with pytest.raises(StudioError):
        review_upload.prepare(cfg, "../other/manuscript.pdf")


def test_concurrent_conversions_share_complete_project_mapped_output(project, monkeypatch):
    cfg, root = project
    source = b"<svg/>"
    (root / "inputs/original.svg").write_bytes(source)
    calls = []
    def render(input_path, output_path):
        assert input_path.read_bytes() == source
        calls.append(input_path)
        output_path.write_bytes(png())
    monkeypatch.setattr(review_upload, "_figure_png", render)
    with ThreadPoolExecutor(max_workers=3) as executor:
        items = list(executor.map(lambda _: review_upload.prepare(cfg, "inputs/original.svg"), range(3)))
    assert len(calls) == 1
    assert len({item["sha256"] for item in items}) == 1
    assert items[0]["path"].relative_to(root).parts[:2] == ("assessment", "online-previews")
    assert (root / "inputs/original.svg").read_bytes() == source
    items[0]["path"].write_bytes(png(100, 140))
    with pytest.raises(StudioError) as exc:
        review_upload.prepare(cfg, "inputs/original.svg")
    assert exc.value.code == "REVISION_CONFLICT"


def test_unconfigured_folder_leaves_a_real_file_for_host_fallback(project):
    cfg, root = project
    cfg.pop("review_drive_folder_id")
    (root / "inputs/file.pdf").write_bytes(b"%PDF-1.7")
    with pytest.raises(StudioError) as error:
        review_upload.publish(cfg, asset="inputs/file.pdf")
    assert error.value.code == "DRIVE_REVIEW_FOLDER_REQUIRED"
    assert review_upload.prepare(cfg, "inputs/file.pdf")["path"].is_file()
    assert "project_folder_id" not in review_standard.describe(cfg)
