"""Prepare and publish one project review asset, keeping its editable source."""
from __future__ import annotations

import base64
from hashlib import sha256
import json
import re
import os
from pathlib import Path, PurePosixPath
import shutil
import struct
import sys
import subprocess
import tempfile
import zipfile
from io import BytesIO
from xml.etree import ElementTree

from paper_studio.bootstrap.workspace import _atomic, _project_metadata
from paper_studio.drive import review_standard, target_display
from paper_studio.security.policy import atomic_json, encoded, fail, locked, no_links, path_for, safe_read

MAX_BYTES = target_display.MAX_BYTES

# Inputs arrive as JSON on stdin. Do not interpolate project names or paths as commands.
_OFFICE = """
$ErrorActionPreference = 'Stop'
try {
    $utf8 = New-Object System.Text.UTF8Encoding($false)
    [Console]::InputEncoding = $utf8
    $req = ([Console]::In.ReadToEnd()) | ConvertFrom-Json
    if ($req.kind -eq 'pptx') {
        $app = New-Object -ComObject PowerPoint.Application
        $before = $app.AutomationSecurity
        try {
            $app.AutomationSecurity = 3
            $deck = $app.Presentations.Open($req.input, -1, 0, 0)
            try { $deck.SaveAs($req.output, 32) }
            finally { $deck.Close() }
        } finally { $app.AutomationSecurity = $before }
    } else { exit 2 }
} catch { exit 1 }
"""


def _preview_type(data, suffix):
    if suffix == ".pdf" and data.startswith(b"%PDF-"):
        return "application/pdf"
    if (suffix == ".png" and data.startswith(b"\x89PNG\r\n\x1a\n") and len(data) >= 33
            and data[12:16] == b"IHDR" and min(struct.unpack(">II", data[16:24])) > 0):
        return "image/png"
    fail("REVIEW_FORMAT_INVALID", "The review copy must be an actual PDF or PNG")


def _run(argv, *, payload=None):
    try:
        result = subprocess.run(argv, input=payload, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                timeout=120, check=False)
    except (OSError, subprocess.TimeoutExpired):
        fail("REVIEW_RENDER_UNAVAILABLE", "The document renderer could not finish; supply its prepared review PDF")
    if result.returncode:
        fail("REVIEW_RENDER_FAILED", "The document renderer could not export the review PDF")


def _office_source(data):
    try:
        with zipfile.ZipFile(BytesIO(data)) as z:
            entries = z.infolist()
            if len(entries) > 12000 or sum(i.file_size for i in entries) > 512 * 1024 * 1024:
                fail("REVIEW_RENDER_LIMIT", "Office package exceeds the review renderer budget")
            for item in entries:
                name = item.filename.lower()
                if "vbaproject" in name or "/activex/" in name:
                    fail("REVIEW_RENDER_UNAVAILABLE", "Use a prepared PDF for an active Office document")
                if name.endswith(".rels"):
                    for rel in ElementTree.fromstring(z.read(item)):
                        if rel.get("TargetMode") == "External" and not rel.get("Type", "").endswith("/hyperlink"):
                            fail("REVIEW_RENDER_UNAVAILABLE", "Provide the prepared PDF for a document with external content")
    except (zipfile.BadZipFile, ElementTree.ParseError):
        fail("REVIEW_FORMAT_INVALID", "The Office input is not a readable document package")


def _windows_path(path):
    if os.name == "nt":
        return str(path)
    try:
        return subprocess.check_output(["wslpath", "-w", str(path)], text=True, timeout=6).strip()
    except (OSError, subprocess.SubprocessError):
        fail("REVIEW_RENDER_UNAVAILABLE", "The Windows renderer cannot access this project path")


def _word_command():
    if os.name == "nt":
        command = [sys.executable]
    else:
        host_python = os.environ.get("PAPER_STUDIO_WINDOWS_PYTHON")
        if host_python and os.path.isabs(host_python) and Path(host_python).is_file():
            command = [host_python]
        else:
            search = os.pathsep.join((os.environ.get("PATH", ""), str(Path.home() / ".local/bin")))
            toolchain = shutil.which("codex-toolchain", path=search)
            if toolchain:
                command = [toolchain, "run", "python", "--host", "windows", "--"]
            elif shutil.which("py.exe") and shutil.which("wslpath"):
                command = [shutil.which("py.exe"), "-3"]
            else:
                fail("REVIEW_RENDER_UNAVAILABLE", "Use LibreOffice, a Windows Python with pywin32 and Word, or a prepared PDF")
    return command + ["-B", _windows_path(Path(__file__).with_name("word_export.py"))]


def _office_pdf(source, target):
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if soffice:
        _run([soffice, "-env:UserInstallation=" + (source.parent / "lo-profile").as_uri(),
              "--headless", "--norestore", "--convert-to", "pdf", "--outdir", str(target.parent), str(source)])
    elif source.suffix == ".docx":
        payload = {"input": _windows_path(source), "output": _windows_path(target)}
        _run(_word_command(), payload=json.dumps(payload, ensure_ascii=True).encode("ascii"))
    else:
        powershell = shutil.which("powershell.exe") if os.name == "nt" or shutil.which("wslpath") else None
        if not powershell:
            fail("REVIEW_RENDER_UNAVAILABLE", "Supply a prepared PDF or use a host with Office or LibreOffice")
        payload = {"kind": source.suffix[1:], "input": _windows_path(source), "output": _windows_path(target)}
        _run([powershell, "-NoLogo", "-NoProfile", "-NonInteractive", "-EncodedCommand",
              base64.b64encode(_OFFICE.encode("utf-16le")).decode("ascii")],
             payload=json.dumps(payload, ensure_ascii=True).encode("ascii"))


def _figure_png(source, target):
    try:
        import pymupdf as fitz
    except ImportError:
        try:
            import fitz
        except ImportError:
            fail("REVIEW_RENDER_UNAVAILABLE", "Use the project figure renderer to prepare a high-resolution PNG")
    if source.suffix == ".svg":
        raw = source.read_bytes()
        try:
            xml = ElementTree.fromstring(raw)
        except ElementTree.ParseError:
            fail("REVIEW_FORMAT_INVALID", "The figure source is not SVG")
        if any(k.rsplit("}", 1)[-1] == "href" and not v.startswith(("#", "data:image/"))
               for node in xml.iter() for k, v in node.attrib.items()):
            fail("REVIEW_RENDER_UNAVAILABLE", "Use a self-contained figure or its prepared PNG")
    with fitz.open(source) as doc:
        if len(doc) != 1:
            fail("REVIEW_FORMAT_INVALID", "Select a single figure or supply its PNG export")
        page = doc[0]
        if page.rect.width <= 0 or page.rect.height <= 0 or page.rect.width * page.rect.height * (300/72)**2 > 64000000:
            fail("REVIEW_RENDER_LIMIT", "Use the project's PNG export for this figure size")
        page.get_pixmap(dpi=300, alpha=True).save(str(target))


def prepare(cfg, asset, *, kind="auto", prepared_preview=None):
    root = Path(cfg["project_root"])
    source = path_for(cfg, asset)
    source_bytes = safe_read(root, asset, MAX_BYTES)
    digest = sha256(source_bytes).hexdigest()
    suffix = source.suffix.lower()
    figure = kind == "figure" or kind == "auto" and suffix in {".png", ".svg"}
    ext = ".png" if figure else ".pdf"
    if prepared_preview:
        path = path_for(cfg, prepared_preview)
        data = safe_read(root, prepared_preview, MAX_BYTES)
    elif suffix == ext:
        path, data = source, source_bytes
    else:
        if suffix not in ({".pdf", ".svg"} if figure else {".pptx", ".docx"}):
            fail("REVIEW_PREVIEW_REQUIRED", "Provide the project-rendered review PDF/PNG or select the completed paper build")
        if suffix in {".pptx", ".docx"}:
            _office_source(source_bytes)
        metadata = _project_metadata(root / "PROJECT.yaml")
        if metadata.get("project_id", cfg["project_id"]) != cfg["project_id"]:
            fail("PROJECT_DENIED", "The review workspace belongs to a different project")
        paths = metadata.get("logical_paths") or metadata.get("paths") or {}
        directory = PurePosixPath(paths.get("reviews", "reviews"), "online-previews", digest)
        state = no_links(Path(cfg["state_root"]) / "review-renders" / (digest + ext + ".json"))
        with locked(cfg, "review-render-" + digest):
            if state.exists():
                proof = json.loads(state.read_bytes())
                expected = proof.get("sha256")
                if not isinstance(expected, str) or not re.fullmatch("[a-f0-9]{64}", expected):
                    fail("REVIEW_CACHE_INVALID", "The stored preview identity could not be verified")
            else:
                anchor = path_for(cfg, str(directory / ("preview" + ext)), write=True).parent
                anchor.mkdir(mode=0o700, parents=True, exist_ok=True)
                no_links(anchor)
                with tempfile.TemporaryDirectory(prefix=".render-", dir=anchor) as temp:
                    scratch = Path(temp) / ("preview" + suffix)
                    scratch.write_bytes(source_bytes)
                    rendered = Path(temp) / ("preview" + ext)
                    if figure:
                        _figure_png(scratch, rendered)
                    else:
                        _office_pdf(scratch, rendered)
                    if not rendered.is_file():
                        fail("REVIEW_RENDER_FAILED", "The renderer produced no review file")
                    data = safe_read(Path(temp), rendered.name, MAX_BYTES)
                    _preview_type(data, ext)
                    expected = sha256(data).hexdigest()
                    path = path_for(cfg, str(directory / (expected + ext)), write=True)
                    try:
                        _atomic(path, data, exclusive=True)
                    except FileExistsError:
                        pass
            relative = str(directory / (expected + ext))
            path = path_for(cfg, relative, write=True)
            data = safe_read(root, relative, MAX_BYTES)
            if sha256(data).hexdigest() != expected:
                fail("REVISION_CONFLICT", "The saved preview changed after rendering")
            if not state.exists():
                atomic_json(state, {"sha256": expected, "source_sha256": digest}, exclusive=True)
    mime = _preview_type(data, path.suffix.lower())
    if path.suffix.lower() != ext:
        fail("REVIEW_FORMAT_INVALID", "Choose a PNG for a figure and a PDF for a document")
    return {"path": path, "name": source.stem + ext, "mime": mime, "sha256": sha256(data).hexdigest(),
            "bytes": len(data), "editable_source": asset, "editable_sha256": digest}


def publish(cfg, *, asset, kind="auto", prepared_preview=None, project_folder_id=None,
            parent_id=None, language="shared", name=None, expected_sha256=None, drive=None):
    item = prepare(cfg, asset, kind=kind, prepared_preview=prepared_preview)
    if expected_sha256 and expected_sha256 != item["sha256"]:
        fail("REVISION_CONFLICT", "The selected review copy differs from the expected SHA-256")
    folder = project_folder_id or cfg.get("review_drive_folder_id") or (cfg.get("drive_desktop") or {}).get("project_folder_id")
    if not folder:
        fail("DRIVE_REVIEW_FOLDER_REQUIRED", "Use the project's existing Drive review folder or its connected Drive app")
    parent = parent_id or folder
    label = name or item["name"]
    if Path(label).suffix.lower() != item["path"].suffix.lower():
        fail("REVIEW_FORMAT_INVALID", "The review name must keep its PDF or PNG extension")
    identity = dict(project_id=cfg["project_id"], project_folder_id=folder, parent_id=parent,
                    name=label, sha256=item["sha256"], bytes=item["bytes"],
                    role="figure_source" if item["mime"] == "image/png" else "review", language=language)
    journal = Path(cfg["state_root"]) / "review-assets" / (sha256(encoded(identity)).hexdigest() + ".json")
    receipt = target_display.publish_review_asset(cfg, **identity, source_path=item["path"], journal_path=journal,
                                                 authorized=True, drive=drive)
    presentation = review_standard.review_markdown(receipt, kind=kind, language=language, mime=item["mime"])
    return {**receipt, "review_markdown": presentation, "review_copy": item["path"].relative_to(cfg["project_root"]).as_posix(),
            "editable_source": item["editable_source"], "editable_source_sha256": item["editable_sha256"]}
