"""Accept a selected Drive PDF by its catalog identity into private local storage."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re

from paper_studio.bootstrap.workspace import _atomic, _read, no_links
from paper_studio.references import corpus, library_store

REGISTRY = "drive-fulltext-registry.json"
REGISTRY_SCHEMA = "paper-studio.fulltext-registry.v1"
MAX_PDF = 30 * 1024 * 1024


def cache_pdf(binding, file_id, local_file):
    """Cache the actual bytes of one catalogued Drive version, without OAuth."""
    corpus.require(isinstance(file_id, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,200}", file_id),
                   "Use the exact selected Drive file ID")
    scope = corpus.scope_value(binding["scope"])
    root = no_links(Path(binding["knowledge_root"]))
    current, catalog, _ = library_store._load_current(root)
    corpus.require(current is not None and catalog["project_id"] == scope["project_id"]
                   and catalog["scope"] == library_store._scope_binding(scope),
                   "Synchronize the exact bound project sources before caching a PDF")
    matches = []
    for paper in catalog["papers"]:
        for source in library_store.paper_sources(catalog, paper["paper_id"]):
            if source["kind"] == "drive" and source["file_id"] == file_id:
                matches.append((paper, source))
    identities = {(paper["paper_id"], source["parent_id"], source.get("version"),
                   source.get("sha256Checksum"), source.get("md5Checksum")) for paper, source in matches}
    corpus.require(len(identities) == 1, "Drive file is absent or ambiguous in the synchronized project catalog")
    paper, source = matches[0]
    corpus.require(source["parent_id"] in scope["drive_folder_ids"] and source.get("mimeType") == "application/pdf",
                   "Select an actual PDF inside this project's bound source folder")
    corpus.require(source.get("sha256Checksum") or source.get("md5Checksum"),
                   "Synchronize a real Drive checksum before caching the selected PDF")
    raw = _read(no_links(Path(local_file)), MAX_PDF)
    corpus.require(raw.startswith(b"%PDF-") and len(raw) > 8, "The selected local bytes are not a PDF")
    sha = hashlib.sha256(raw).hexdigest()
    md5 = hashlib.md5(raw).hexdigest()
    corpus.require(source.get("sha256Checksum", sha) == sha
                   and source.get("md5Checksum", md5).lower() == md5,
                   "Local PDF bytes differ from the selected Drive version")
    corpus.require("size" not in source or str(source["size"]) == str(len(raw)),
                   "Local PDF size differs from the selected Drive version")
    corpus.require(not paper.get("sha256") or paper["sha256"] == sha,
                   "Local PDF bytes differ from this paper's fixed version")
    private = no_links(Path(binding["state_root"]))
    corpus.require(not private.is_relative_to(root) and not root.is_relative_to(private),
                   "PDF cache must be outside the shared knowledge directory")
    project = no_links(Path(binding["project_root"]))
    corpus.require(not private.is_relative_to(project) and not project.is_relative_to(private),
                   "PDF cache must stay in the project's private data directory")
    entry = {"paper_id": paper["paper_id"], "sha256": sha,
             "legal_basis": "Selected Drive PDF obtained through the project's connected account; server checksum and bytes verified",
             "fulltext_verified": True, "share_excerpt": False,
             "source": {"kind": "drive", "file_id": file_id, "parent_id": source["parent_id"]},
             "source_version": source.get("version"), "source_bytes": len(raw),
             "verification": "catalogued_drive_server_checksum_and_pdf_signature"}
    private.mkdir(parents=True, mode=0o700, exist_ok=True)
    with library_store.library_lock(private, ".drive-pdf-cache.lock"):
        path = no_links(private / "drive-pdf-cache" / (sha + ".pdf"))
        entry["path"] = str(path)
        registry_path = private / REGISTRY
        if registry_path.exists():
            registry = json.loads(_read(registry_path, library_store.MAX_BYTES))
            corpus.require(registry.get("schema") == REGISTRY_SCHEMA and registry.get("project_id") == scope["project_id"]
                           and isinstance(registry.get("files"), list), "Cached fulltext registry belongs to another project")
        else:
            registry = {"schema": REGISTRY_SCHEMA, "project_id": scope["project_id"], "files": []}
        matching = [row for row in registry["files"] if row.get("paper_id") == paper["paper_id"]]
        corpus.require(len(matching) <= 1 and (not matching or matching[0] == entry),
                       "An earlier cache entry binds this paper to another version or source; retain both for review")
        if path.exists():
            corpus.require(_read(path, MAX_PDF) == raw, "An earlier cached PDF changed locally")
        else:
            _atomic(path, raw, exclusive=True)
        if not matching:
            registry["files"].append(entry)
            _atomic(registry_path, corpus.canonical(registry) + b"\n")
    return {"project_id": scope["project_id"], "paper_id": paper["paper_id"], "file_id": file_id,
            "path": str(path), "sha256": sha, "registry": str(registry_path),
            "source_version": source.get("version"), "share_excerpt": False, "reused": bool(matching)}
