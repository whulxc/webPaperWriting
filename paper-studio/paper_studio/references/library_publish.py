"""Publish one immutable literature-library version to its project's References."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path, PurePosixPath
import re
from urllib.parse import quote, urlencode

from paper_studio.bootstrap.workspace import _atomic, _read, no_links, relative
from paper_studio.drive import publisher, source_sync
from paper_studio.drive.review_import import _download
from paper_studio.references.corpus import scope_value
from paper_studio.security.policy import (
    StudioError, atomic_json, fail, load_config, locked, select_project, sha,
)

MANIFEST_SCHEMA = "paper-studio.literature-library-manifest.v1"
REQUIRED = {"START_HERE.md", "catalog.json", "cards.jsonl", "GAPS.md"}
MAX_FILES = 256
MAX_MEMBER_BYTES = 16 * 1024 * 1024
MAX_TOTAL_BYTES = 64 * 1024 * 1024
CURRENT_HEADER = "Knowledge-Current: "


def _identity(raw):
    return {"bytes": len(raw), "sha256": sha(raw), "md5": hashlib.md5(raw).hexdigest()}


def _members(version_dir, scope):
    root = no_links(Path(version_dir))
    raw = _read(root / "manifest.json", 1024 * 1024)
    manifest = json.loads(raw)
    if manifest.get("schema") != MANIFEST_SCHEMA or manifest.get("project_id") != scope["project_id"]:
        fail("PROJECT_DENIED", "Knowledge manifest belongs to another project")
    if not isinstance(manifest.get("project_revision"), str) or not manifest["project_revision"]:
        fail("LIBRARY_MANIFEST_INVALID", "Knowledge manifest needs its recorded engineering baseline")
    version = manifest.get("version")
    if not isinstance(version, str) or not re.fullmatch(r"v-[a-f0-9]{16,64}", version):
        fail("LIBRARY_MANIFEST_INVALID", "Knowledge manifest needs its immutable version identity")
    if root.name != version:
        fail("LIBRARY_MANIFEST_INVALID", "Knowledge version directory differs from the manifest version")
    rows = manifest.get("files")
    if not isinstance(rows, list) or not 4 <= len(rows) <= MAX_FILES:
        fail("LIBRARY_MANIFEST_INVALID", "Knowledge manifest needs a bounded explicit file list")
    members = {}
    total = len(raw)
    for row in rows:
        if not isinstance(row, dict) or set(row) != {"path", "bytes", "sha256"}:
            fail("LIBRARY_MANIFEST_INVALID", "Knowledge members require path, bytes and SHA256")
        path = relative(row["path"])
        parts = PurePosixPath(path).parts
        allowed = path in REQUIRED or (len(parts) == 2 and parts[0] == "chapters" and path.endswith(".md"))
        if not allowed or path in members:
            fail("LIBRARY_MEMBER_DENIED", "Only the listed reading index, cards, gaps and chapter pages can be published")
        if (type(row["bytes"]) is not int or not 0 <= row["bytes"] <= MAX_MEMBER_BYTES
                or not isinstance(row["sha256"], str) or not re.fullmatch(r"[a-f0-9]{64}", row["sha256"])):
            fail("LIBRARY_MANIFEST_INVALID", "Invalid knowledge member byte identity")
        member_raw = _read(root / path, MAX_MEMBER_BYTES)
        identity = _identity(member_raw)
        if any(row[key] != identity[key] for key in ("bytes", "sha256")):
            fail("LIBRARY_MEMBER_CHANGED", "Knowledge member differs from its immutable manifest", member=path)
        total += len(member_raw)
        members[path] = {"path": path, **identity}
    if not REQUIRED <= set(members) or total > MAX_TOTAL_BYTES:
        fail("LIBRARY_MANIFEST_INVALID", "Knowledge version is incomplete or exceeds its byte budget")
    members["manifest.json"] = {"path": "manifest.json", **_identity(raw)}
    return root, manifest, members


def _object_name(path, identity):
    item = PurePosixPath(path)
    stem = re.sub(r"[^A-Za-z0-9_.-]", "_", item.stem)[:40] or "page"
    return "knowledge-" + identity["sha256"] + "-" + sha(path.encode())[:12] + "-" + stem + item.suffix


def _references_folder(cfg, policy, drive):
    source_sync.verify_folder(drive, cfg, policy["root_folder_id"])
    found = source_sync.find_folder(drive, cfg, policy["root_folder_id"], "project")
    project_id = policy.get("project_folder_id") or found
    if project_id is None:
        fail("DRIVE_PROJECT_FOLDER_REQUIRED", "Configure the existing project Drive folder before publishing its knowledge")
    if policy.get("project_binding_mode") == "explicit_id":
        source_sync.verify_explicit_project_folder(cfg, policy, drive, found)
    else:
        if found != project_id:
            fail("DRIVE_SYNC_FOLDER_MISMATCH", "Pinned project does not match the current Drive binding")
        source_sync.verify_folder(drive, cfg, project_id, policy["root_folder_id"], "project")
    references = source_sync.find_folder(drive, cfg, project_id, "References")
    if references is None:
        fail("DRIVE_REFERENCES_FOLDER_REQUIRED", "Set up the project's References role before publishing its knowledge")
    source_sync.verify_folder(drive, cfg, references, project_id, "References", need_write=True)
    return project_id, references


def _verify_bytes(drive, remote, name, folder, identity):
    publisher._verify_recovery_file(drive, remote["id"], name, folder, identity, identity["md5"])
    meta = drive.private(remote["id"])
    raw, checksum = _download(drive, remote["id"], meta, identity["bytes"])
    if len(raw) != identity["bytes"] or checksum != identity["sha256"]:
        fail("DRIVE_READBACK_MISMATCH", "Knowledge file readback differs from the local immutable version")
    publisher._verify_recovery_file(drive, remote["id"], name, folder, identity, identity["md5"])
    return {**remote, "bytes_readback_verified": True,
            "url": remote.get("url") or "https://drive.google.com/file/d/" + remote["id"] + "/view"}


def _entry(manifest, manifest_sha256, files):
    lines = [
        "# 项目文献与知识入口", "",
        "项目 `" + manifest["project_id"] + "`，知识库版本 `" + manifest["version"] + "`。",
        "工程基线 `" + manifest["project_revision"] + "`。",
        "版本清单 SHA-256 为 `" + manifest_sha256 + "`。", "",
        "按下方文件链接读取同一版文章目录、知识卡和缺口。原页与文献身份见目录及卡片。", "",
    ]
    for item in files:
        lines.append("- [" + item["path"] + "](" + item["url"] + ") · SHA-256 `" + item["sha256"] + "`")
    return ("\n".join(lines) + "\n").encode("utf-8")


def _may_promote(root, private, manifest, manifest_sha256):
    current_path = root.parent.parent / "CURRENT.json"
    if current_path.exists():
        current = json.loads(_read(current_path, 4096))
        if (current.get("schema") != "paper-studio.literature-library-current.v1"
                or current.get("project_id") != manifest["project_id"]):
            fail("PROJECT_DENIED", "Local knowledge pointer belongs to another project")
        return current.get("version") == manifest["version"] and current.get("manifest_sha256") == manifest_sha256
    published = private / "current-published.json"
    return not published.exists() or source_sync.load_json(published).get("version") == manifest["version"]


def _navigation_raw(project_id, references, version, manifest_sha256, entry):
    target = {"schema": "paper-studio.literature-library-navigation.v1", "project_id": project_id,
              "references_folder_id": references, "version": version, "manifest_sha256": manifest_sha256,
              "entry_file_id": entry["id"], "entry_url": entry["url"]}
    return (CURRENT_HEADER + json.dumps(target, ensure_ascii=False, sort_keys=True) + "\n\n"
            "# 当前项目文献与知识\n\n"
            "当前共同版本为 `" + version + "`。"
            "[打开文献目录、知识卡和缺口](" + entry["url"] + ")。\n"
            "继续阅读时先刷新本文件，再按当前版本入口取材料。\n").encode("utf-8")


def _navigation_read(drive, file_id, name, references, project_id):
    url = publisher.API_ROOT + "drive/v3/files/" + quote(file_id, safe="") + "?" + urlencode({
        "fields": "id,name,mimeType,parents,size,md5Checksum,sha256Checksum,appProperties,permissions(type,role),capabilities(canEdit),trashed"})
    _, headers, raw = drive.exchange("GET", url, allowed=(200,))
    meta = publisher.Drive.decode(raw)
    if (meta.get("id") != file_id or meta.get("name") != name or meta.get("parents") != [references]
            or meta.get("trashed") is True or not meta.get("permissions")
            or any(p.get("type") != "user" or p.get("role") != "owner" for p in meta["permissions"])):
        fail("LIBRARY_NAVIGATION_CONFLICT", "Stable knowledge navigation does not match this project's private References")
    try:
        size = int(meta.get("size", -1))
    except (TypeError, ValueError):
        size = -1
    if not 0 < size <= 32768:
        fail("LIBRARY_NAVIGATION_CONFLICT", "Stable knowledge navigation has an invalid byte size")
    payload, checksum = _download(drive, file_id, meta, size)
    if (checksum != meta.get("sha256Checksum") or meta.get("appProperties", {}).get("sha256") != checksum
            or meta.get("appProperties", {}).get("software_id") != "webcodex-paper-studio"):
        fail("LIBRARY_NAVIGATION_CONFLICT", "Stable knowledge navigation byte identity is not verified")
    lines = payload.decode("utf-8").splitlines()
    if not lines or not lines[0].startswith(CURRENT_HEADER):
        fail("LIBRARY_NAVIGATION_CONFLICT", "Existing knowledge navigation has no project identity")
    value = json.loads(lines[0][len(CURRENT_HEADER):])
    required = {"schema", "project_id", "references_folder_id", "version", "manifest_sha256", "entry_file_id", "entry_url"}
    if (set(value) != required or value["schema"] != "paper-studio.literature-library-navigation.v1"
            or value["project_id"] != project_id or value["references_folder_id"] != references
            or not re.fullmatch(r"v-[a-f0-9]{16,64}", value["version"])
            or not re.fullmatch(r"[a-f0-9]{64}", value["manifest_sha256"])):
        fail("LIBRARY_NAVIGATION_CONFLICT", "Existing stable navigation belongs to another project or invalid version")
    publisher._drive_id(value["entry_file_id"])
    etag = next((v for key, v in headers.items() if key.casefold() == "etag"), None)
    # An exact second metadata read prevents accepting a mixed content revision.
    _, after_headers, after_raw = drive.exchange("GET", url, allowed=(200,))
    after = publisher.Drive.decode(after_raw)
    after_etag = next((v for key, v in after_headers.items() if key.casefold() == "etag"), None)
    if after != meta or after_etag != etag:
        fail("LIBRARY_NAVIGATION_CONFLICT", "Stable navigation changed while its bytes were read")
    return {"meta": meta, "etag": etag, "raw": payload, "sha256": checksum, "target": value}


def _stable_navigation(drive, cfg, references, manifest, manifest_sha256, remote_entry, private, promote, policy, used_bytes):
    name = "knowledge-current-" + sha(cfg["project_id"].encode())[:24] + ".md"
    path = private / "stable-navigation.json"
    anchor = {"project_id": cfg["project_id"], "references_folder_id": references, "name": name}
    journal = source_sync.load_json(path) if path.exists() else {**anchor, "attempted": False}
    if any(journal.get(key) != value for key, value in anchor.items()):
        fail("LIBRARY_NAVIGATION_CONFLICT", "Stable navigation journal belongs to another project")
    found = publisher._find_attempted_file(drive, name, references, allow_absent=not journal["attempted"])
    if journal.get("id") and journal["id"] != found:
        fail("LIBRARY_NAVIGATION_CONFLICT", "Stable navigation file identity changed")
    desired = _navigation_raw(cfg["project_id"], references, manifest["version"], manifest_sha256, remote_entry)
    desired_identity = _identity(desired)
    if (desired_identity["bytes"] > policy["max_file_bytes"]
            or used_bytes + desired_identity["bytes"] > policy["max_total_bytes"]):
        fail("INPUT_LIMIT", "Stable knowledge navigation exceeds the project's synchronization byte budget")
    if found is None:
        if not promote:
            return {}
        upload_path = private / ("navigation-" + desired_identity["sha256"] + ".md")
        if upload_path.exists():
            if _read(upload_path, 32768) != desired:
                fail("LIBRARY_NAVIGATION_CONFLICT", "Prepared stable navigation differs")
        else:
            _atomic(upload_path, desired, exclusive=True)
        journal.update(attempted=True, create_sha256=desired_identity["sha256"])
        atomic_json(path, journal)
        def progress(value):
            if value.get("id"):
                journal["id"] = publisher._drive_id(value["id"])
                atomic_json(path, journal)
        uploaded = drive.upload(upload_path, name, references, progress=progress,
                                expected_sha256=desired_identity["sha256"], expected_bytes=desired_identity["bytes"])
        found = publisher._drive_id(uploaded.get("id"))
        journal["id"] = found
        atomic_json(path, journal)
    current = _navigation_read(drive, found, name, references, cfg["project_id"])
    journal.update(id=found, attempted=True)
    if not promote:
        return {"stable_entry_file_id": found, "stable_entry_url": "https://drive.google.com/file/d/" + found + "/view",
                "stable_version": current["target"]["version"], "stable_manifest_sha256": current["target"]["manifest_sha256"]}
    if current["sha256"] != desired_identity["sha256"]:
        expected_before = journal.get("confirmed_sha256")
        if expected_before is None or current["sha256"] != expected_before:
            fail("LIBRARY_NAVIGATION_CONFLICT", "Remote stable navigation changed independently; reconcile the shared version")
        etag = current["etag"]
        if (not isinstance(etag, str) or not etag or etag.startswith("W/") or "\n" in etag or "\r" in etag
                or current["meta"].get("capabilities", {}).get("canEdit") is not True):
            fail("LIBRARY_NAVIGATION_PRECONDITION", "Stable navigation update needs its current strong ETag and edit capability")
        attempt_path = private / ("navigation-update-" + desired_identity["sha256"] + ".json")
        attempt = source_sync.load_json(attempt_path) if attempt_path.exists() else {
            **anchor, "id": found, "before_sha256": current["sha256"], "target_sha256": desired_identity["sha256"],
            "etag": etag, "attempts": 0,
        }
        if (attempt.get("id") != found or attempt.get("before_sha256") != current["sha256"]
                or attempt.get("target_sha256") != desired_identity["sha256"] or attempt.get("etag") != etag
                or type(attempt.get("attempts")) is not int or attempt["attempts"] >= 2):
            fail("LIBRARY_NAVIGATION_UNCERTAIN", "Earlier navigation update requires reconciliation before another conditional attempt")
        attempt["attempts"] += 1
        atomic_json(attempt_path, attempt)
        boundary = "paperknowledge" + desired_identity["sha256"][:24]
        metadata = {"appProperties": {**current["meta"].get("appProperties", {}),
                                     "sha256": desired_identity["sha256"]}}
        payload = (("--" + boundary + "\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n").encode()
                   + json.dumps(metadata).encode()
                   + ("\r\n--" + boundary + "\r\nContent-Type: text/markdown; charset=UTF-8\r\n\r\n").encode()
                   + desired + ("\r\n--" + boundary + "--\r\n").encode())
        failure = None
        try:
            drive.exchange("PATCH", publisher.API_ROOT + "upload/drive/v3/files/" + quote(found, safe="")
                           + "?uploadType=multipart&fields=id", payload,
                           {"Content-Type": "multipart/related; boundary=" + boundary, "If-Match": etag}, allowed=(200,))
        except Exception as error:
            failure = error
        current = _navigation_read(drive, found, name, references, cfg["project_id"])
        if current["sha256"] != desired_identity["sha256"]:
            if failure is not None:
                raise failure
            fail("LIBRARY_NAVIGATION_UNCERTAIN", "Conditional navigation update has no verified target bytes")
        attempt["confirmed"] = True
        atomic_json(attempt_path, attempt)
    if current["raw"] != desired:
        fail("LIBRARY_NAVIGATION_CONFLICT", "Stable navigation does not contain the expected complete shared version")
    journal.update(confirmed_sha256=desired_identity["sha256"], version=manifest["version"],
                   manifest_sha256=manifest_sha256)
    atomic_json(path, journal)
    return {"stable_entry_file_id": found, "stable_entry_url": "https://drive.google.com/file/d/" + found + "/view",
            "stable_version": manifest["version"], "stable_manifest_sha256": manifest_sha256,
            "stable_navigation_bytes_verified": True}


def publish_library(connection_config, scope, version_dir, *, state_root, authorized=False, drive=None):
    """Create/reuse immutable objects and confirm every remote member's bytes.

    The caller supplies the actual local sync authorization. Missing/disabled
    project publication remains a distinct status, preserving the local version.
    Credentials and current knowledge pointers are owned by their existing layers.
    """
    scope = scope_value(scope)
    root, manifest, members = _members(version_dir, scope)
    manifest_sha256 = members["manifest.json"]["sha256"]
    base = {"project_id": scope["project_id"], "version": manifest["version"],
            "manifest_sha256": manifest_sha256, "sync_complete": False}
    if connection_config is None:
        return {**base, "status": "drive_not_configured"}
    cfg = select_project(load_config(connection_config), scope["project_id"])
    if not isinstance(cfg.get("drive_source_sync"), dict):
        return {**base, "status": "drive_not_configured"}
    policy = source_sync.config(cfg)
    if policy["enabled"] is not True:
        return {**base, "status": "drive_sync_disabled"}
    if authorized is not True:
        return {**base, "status": "publication_authorization_required"}
    if (len(members) + 2 > policy["max_files"]
            or max(member["bytes"] for member in members.values()) > policy["max_file_bytes"]
            or sum(member["bytes"] for member in members.values()) > policy["max_total_bytes"]):
        fail("INPUT_LIMIT", "Knowledge publication exceeds the project's source synchronization budget")
    private = no_links(Path(state_root))
    if private.is_relative_to(root) or root.is_relative_to(private):
        fail("LIBRARY_STATE_SCOPE", "Publication state must be outside the shareable version directory")
    publisher._private_state_directory(private)
    state_cfg = {**cfg, "state_root": str(private)}
    with locked(state_cfg, "library-publish"):
        identity = {"project_id": scope["project_id"], "root_folder_id": policy["root_folder_id"],
                    "project_folder_id": policy.get("project_folder_id")}
        binding = private / "binding.json"
        if binding.exists():
            if source_sync.load_json(binding) != identity:
                fail("PROJECT_DENIED", "Knowledge publication state belongs to another project Drive binding")
        else:
            atomic_json(binding, identity, exclusive=True)
        operation = private / (manifest["version"] + ".json")
        anchor = {**base, "project_revision": manifest["project_revision"]}
        receipt = source_sync.load_json(operation) if operation.exists() else {
            **anchor, "schema": "paper-studio.literature-library-publication.v1", "files": [],
            "status": "prepared",
        }
        if any(receipt.get(key) != value for key, value in anchor.items() if key != "sync_complete"):
            fail("LIBRARY_PUBLICATION_CONFLICT", "An earlier operation binds this version to a different manifest")
        def persist():
            atomic_json(operation, receipt)
        persist()
        try:
            drive = drive or source_sync.client(cfg, policy)
            project_folder, references = _references_folder(cfg, policy, drive)
            receipt.update(status="publishing", project_folder_id=project_folder,
                           references_folder_id=references, sync_complete=False, files=[])
            persist()
            def transfer(path, logical_path, object_name, member):
                _, ledger_path, entry = source_sync.shared_object_entry(cfg, private, references, object_name, member)
                def save_object():
                    atomic_json(ledger_path, entry)
                remote = source_sync.upload_or_reconcile(
                    drive, path, object_name, references, member, entry, save_object)
                verified = _verify_bytes(drive, remote, object_name, references, member)
                return {**verified, "path": logical_path}
            ordered = sorted(members, key=lambda item: (item == "manifest.json", item))
            for path in ordered:
                member = members[path]
                raw = _read(root / path, MAX_MEMBER_BYTES)
                if _identity(raw) != {key: member[key] for key in ("bytes", "sha256", "md5")}:
                    fail("LIBRARY_MEMBER_CHANGED", "Knowledge changed during publication", member=path)
                remote = transfer(root / path, path, _object_name(path, member), member)
                receipt["files"].append(remote)
                persist()
            entry_raw = _entry(manifest, manifest_sha256, receipt["files"])
            entry_path = private / ("entry-" + manifest_sha256 + ".md")
            if entry_path.exists():
                if _read(entry_path, MAX_MEMBER_BYTES) != entry_raw:
                    fail("LIBRARY_PUBLICATION_CONFLICT", "Existing knowledge entry resolves to different remote objects")
            else:
                _atomic(entry_path, entry_raw, exclusive=True)
            entry_identity = _identity(entry_raw)
            if (entry_identity["bytes"] > policy["max_file_bytes"]
                    or sum(member["bytes"] for member in members.values()) + entry_identity["bytes"] > policy["max_total_bytes"]):
                fail("INPUT_LIMIT", "Knowledge entry exceeds the project's remaining synchronization byte budget")
            remote_entry = transfer(entry_path, "@entry", "knowledge-entry-" + manifest_sha256 + ".md", entry_identity)
            # Recheck all local bytes before announcing a jointly usable version.
            _, current_manifest, current_members = _members(root, scope)
            if current_manifest != manifest or current_members != members:
                fail("LIBRARY_MEMBER_CHANGED", "Knowledge version changed while publishing")
            receipt.update(status="synced", sync_complete=True, entry_file_id=remote_entry["id"],
                           entry_url=remote_entry["url"], entry=remote_entry,
                           bytes_readback_verified=True, chatgpt_read_verified=False)
            promote = _may_promote(root, private, manifest, manifest_sha256)
            stable = _stable_navigation(drive, cfg, references, manifest, manifest_sha256,
                                        remote_entry, private, promote, policy,
                                        sum(member["bytes"] for member in members.values()) + entry_identity["bytes"])
            receipt.update(stable)
            receipt["published_current"] = promote
            receipt.pop("error", None)
            persist()
            if promote:
                atomic_json(private / "current-published.json", {
                    **base, "sync_complete": True, "entry_file_id": remote_entry["id"],
                    "entry_url": remote_entry["url"], "receipt": operation.name, **stable})
            return receipt
        except Exception as error:
            detail = ({"code": error.code, "message": error.message} if isinstance(error, StudioError)
                      else {"code": "LIBRARY_PUBLICATION_FAILED", "message": "Knowledge publication did not complete"})
            receipt.update(status="partial_publication_retained", sync_complete=False, error=detail)
            receipt.setdefault("error_history", []).append(detail)
            receipt["error_history"] = receipt["error_history"][-64:]
            persist()
            raise
