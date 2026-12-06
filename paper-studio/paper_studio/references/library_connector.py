"""Verify Codex Drive connector uploads against an immutable local knowledge version.

The calling Codex performs actual cloud uploads, metadata reads and raw downloads.
Call connector_plan with the bound project scope, immutable version directory,
private state root and exact authorized Drive folder ID. Its files list supplies
the literal cloud names, MIME types, local paths, byte lengths and checksums.

Both connector_render and connector_confirm accept this JSON receipt:

    {
      "schema": "paper-studio.literature-connector-readback.v1",
      "plan_id": "<exact plan_id>",
      "nonce": "<exact nonce>",
      "observed_at": "<UTC ISO timestamp after this plan was created>",
      "folder": {"id": "<folder ID>", "mimeType": "application/vnd.google-apps.folder", "trashed": false},
      "name_matches": {"<exact cloud name>": ["<unique matching file ID>"]},
      "files": [{
        "path": "<logical path from the plan>",
        "metadata": {"id": "<file ID>", "name": "<exact cloud name>",
                     "mimeType": "<planned MIME>", "parents": ["<folder ID>"],
                     "trashed": false, "size": "<byte length>",
                     "sha256Checksum": "<actual server SHA256 or supply md5Checksum>"},
        "content_base64": "<exact downloaded bytes, strict base64>"
      }]
    }

content_utf8 may carry exact UTF-8 text in place of content_base64. When both are
supplied their bytes must agree. name_matches comes from complete folder-scoped
name observations. Render takes every immutable member and produces @entry plus
@current. Upload @entry once and retain @current's existing_file_id when present.
Confirm takes every member and both entries, then records the joint version.
Scope, version and folder may be omitted after planning because the nonce-bound
plan persists them. Completed older immutable entry IDs remain in the journal.
"""
from __future__ import annotations

import base64
import binascii
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import secrets

from paper_studio.bootstrap.workspace import _atomic, _lock, _read, digest, encoded, no_links
from paper_studio.references.corpus import canonical, scope_value
from paper_studio.references import library_publish as publisher
from paper_studio.security.policy import fail

PLAN_SCHEMA = "paper-studio.literature-connector-plan.v1"
READBACK_SCHEMA = "paper-studio.literature-connector-readback.v1"
ID = re.compile(r"[A-Za-z0-9_-]{1,200}")
MIMES = {".md": "text/markdown", ".json": "application/json", ".jsonl": "application/x-ndjson"}


def _json(path, limit=1024 * 1024):
    return json.loads(_read(path, limit))


def _private(state_root, root):
    private = no_links(Path(state_root))
    if private.is_relative_to(root) or root.is_relative_to(private):
        fail("LIBRARY_STATE_SCOPE", "Connector state must be outside the shareable version directory")
    private.mkdir(parents=True, exist_ok=True)
    return private


def _current(root, project_id, version, manifest_sha256):
    path = root.parent.parent / "CURRENT.json"
    raw = _read(path, 64 * 1024)
    current = json.loads(raw)
    if (current.get("schema") != "paper-studio.literature-library-current.v1"
            or current.get("project_id") != project_id or current.get("version") != version
            or current.get("manifest_sha256") != manifest_sha256):
        fail("LIBRARY_CURRENT_CHANGED", "Local knowledge current pointer does not select this exact version")
    return digest(raw)


def _prior(private, project_id, folder_id):
    path = private / "current-published.json"
    if not path.exists():
        return None, None
    raw = _read(path, 4 * 1024 * 1024)
    prior = json.loads(raw)
    if (prior.get("project_id") != project_id
            or prior.get("references_folder_id", folder_id) != folder_id):
        fail("PROJECT_DENIED", "Previous publication belongs to another project or folder")
    return prior, digest(raw)


def _file(path, local, name, member, existing_id=None):
    return {"path": path, "local_path": str(local), "name": name,
            "mime_type": MIMES.get(Path(path).suffix, "text/markdown"),
            **{key: member[key] for key in ("bytes", "sha256", "md5")},
            "existing_file_id": existing_id}


def connector_plan(scope, version_dir, *, state_root, folder_id):
    """Persist one resumable plan before any connector upload is attempted."""
    scope = scope_value(scope)
    if not isinstance(folder_id, str) or not ID.fullmatch(folder_id):
        fail("INVALID_ARGUMENT", "Use the registered project Drive folder ID")
    root, manifest, members = publisher._members(version_dir, scope)
    private = _private(state_root, root)
    with _lock(private / "connector.lock"):
        binding = {"schema": "paper-studio.literature-connector-binding.v1",
                   "project_id": scope["project_id"], "references_folder_id": folder_id}
        binding_path = private / "connector-binding.json"
        if binding_path.exists():
            if _json(binding_path) != binding:
                fail("PROJECT_DENIED", "Connector state is already bound to another project folder")
        else:
            _atomic(binding_path, encoded(binding), exclusive=True)
        prior, prior_sha = _prior(private, scope["project_id"], folder_id)
        manifest_sha = members["manifest.json"]["sha256"]
        current_sha = _current(root, scope["project_id"], manifest["version"], manifest_sha)
        anchor = {"project_id": scope["project_id"], "references_folder_id": folder_id,
                  "version": manifest["version"], "manifest_sha256": manifest_sha}
        plan_id = digest(canonical(anchor))
        plans = private / "connector-plans"
        plans.mkdir(exist_ok=True)
        path = plans / (plan_id + ".json")
        if path.exists():
            plan = _json(path, 4 * 1024 * 1024)
            if (any(plan.get(key) != value for key, value in anchor.items())
                    or plan.get("local_current_sha256") != current_sha or plan.get("version_dir") != str(root)):
                fail("LIBRARY_CONNECTOR_CONFLICT", "Saved connector plan selects different local inputs")
            return plan
        known = {(r["path"], r["sha256"]): r.get("id") for r in (prior or {}).get("files", [])}
        files = [_file(name, root / name, publisher._object_name(name, item), item,
                       known.get((name, item["sha256"]))) for name, item in sorted(members.items())]
        plan = {"schema": PLAN_SCHEMA, "transport": "codex_drive_connector",
                **anchor, "project_revision": manifest["project_revision"], "plan_id": plan_id,
                "nonce": secrets.token_hex(24), "created_at": datetime.now(timezone.utc).isoformat(),
                "scope": scope, "version_dir": str(root), "local_current_sha256": current_sha,
                "previous_publication_sha256": prior_sha,
                "previous_stable_file_id": (prior or {}).get("stable_entry_file_id"),
                "previous_entry_file_id": (prior or {}).get("entry_file_id"),
                "previous_version": (prior or {}).get("version"), "files": files}
        _atomic(path, encoded(plan), exclusive=True)
        return plan


def _load(receipt, state_root, scope, version_dir, folder_id):
    if (not isinstance(receipt, dict) or receipt.get("schema") != READBACK_SCHEMA
            or not isinstance(receipt.get("plan_id"), str) or not re.fullmatch("[a-f0-9]{64}", receipt["plan_id"])):
        fail("LIBRARY_CONNECTOR_RECEIPT", "A connector readback needs its exact plan identity")
    private = no_links(Path(state_root))
    plan = _json(private / "connector-plans" / (receipt["plan_id"] + ".json"), 4 * 1024 * 1024)
    if (plan.get("schema") != PLAN_SCHEMA or plan.get("nonce") != receipt.get("nonce")
            or plan.get("transport") != "codex_drive_connector"):
        fail("LIBRARY_CONNECTOR_NONCE", "The readback belongs to another connector request")
    if (scope is not None and scope_value(scope) != plan["scope"]
            or version_dir is not None and str(no_links(Path(version_dir))) != plan["version_dir"]
            or folder_id is not None and folder_id != plan["references_folder_id"]):
        fail("PROJECT_DENIED", "Connector request does not match its original local binding")
    root, manifest, members = publisher._members(Path(plan["version_dir"]), plan["scope"])
    _private(private, root)
    if (members["manifest.json"]["sha256"] != plan["manifest_sha256"]
            or _current(root, plan["project_id"], plan["version"], plan["manifest_sha256"]) != plan["local_current_sha256"]):
        fail("LIBRARY_CURRENT_CHANGED", "Local knowledge version changed during connector publication")
    try:
        if not isinstance(receipt.get("observed_at"), str):
            raise ValueError("Missing observation time")
        observed = datetime.fromisoformat(receipt["observed_at"].replace("Z", "+00:00"))
        started = datetime.fromisoformat(plan["created_at"])
        valid = observed.tzinfo is not None and started <= observed <= datetime.now(timezone.utc)
    except (KeyError, TypeError, ValueError):
        valid = False
    if not valid:
        fail("LIBRARY_CONNECTOR_OBSERVATION", "Record the actual UTC time of this plan's connector reads")
    folder = receipt.get("folder")
    if (not isinstance(folder, dict) or folder.get("id") != plan["references_folder_id"]
            or folder.get("mimeType") != "application/vnd.google-apps.folder" or folder.get("trashed") is not False):
        fail("PROJECT_DENIED", "Read back the exact registered project folder")
    return private, plan, root, manifest, members


def _content(row, limit):
    raw = None
    if "content_utf8" in row:
        if not isinstance(row["content_utf8"], str) or len(row["content_utf8"]) > limit:
            fail("LIBRARY_CONNECTOR_BYTES", "UTF-8 readback must be a string")
        raw = row["content_utf8"].encode("utf-8")
    if "content_base64" in row:
        value = row["content_base64"]
        if not isinstance(value, str) or len(value) > 4 * ((limit + 2) // 3):
            fail("LIBRARY_CONNECTOR_BYTES", "Base64 readback exceeds the selected member size")
        try:
            decoded = base64.b64decode(value, validate=True)
        except (ValueError, binascii.Error):
            fail("LIBRARY_CONNECTOR_BYTES", "Base64 readback must encode the exact file bytes")
        if raw is not None and decoded != raw:
            fail("LIBRARY_CONNECTOR_BYTES", "The two readback representations differ")
        raw = decoded
    if raw is None or len(raw) != limit:
        fail("LIBRARY_CONNECTOR_BYTES", "Read back the complete bounded file body")
    return raw


def _verify(rows, expected, plan, *, complete, name_matches):
    if not isinstance(rows, list) or len(rows) > len(expected):
        fail("LIBRARY_CONNECTOR_RECEIPT", "Readback members differ from the bounded upload plan")
    result, seen = {}, set()
    for row in rows:
        if not isinstance(row, dict) or row.get("path") not in expected or row["path"] in result:
            fail("LIBRARY_CONNECTOR_RECEIPT", "Unknown or repeated readback member")
        wanted = expected[row["path"]]
        meta = row.get("metadata")
        if not isinstance(meta, dict):
            fail("LIBRARY_CONNECTOR_RECEIPT", "Actual Drive file metadata is required")
        identity = meta.get("id")
        if (not isinstance(identity, str) or not ID.fullmatch(identity) or identity in seen
                or meta.get("parents") != [plan["references_folder_id"]] or meta.get("trashed") is not False
                or meta.get("name") != wanted["name"] or meta.get("mimeType") != wanted["mime_type"]):
            fail("PROJECT_DENIED", "Drive file identity, literal name, parent or MIME differs from the plan")
        if wanted.get("existing_file_id") and identity != wanted["existing_file_id"]:
            fail("LIBRARY_CONNECTOR_CONFLICT", "Previously verified file ID must be retained")
        if not isinstance(name_matches, dict) or name_matches.get(wanted["name"]) != [identity]:
            fail("LIBRARY_CONNECTOR_AMBIGUOUS", "Each exact cloud name must resolve to one verified file ID in this folder")
        try:
            size_matches = int(meta.get("size", -1)) == wanted["bytes"]
        except (TypeError, ValueError):
            size_matches = False
        checksums = [("sha256Checksum", wanted["sha256"]), ("md5Checksum", wanted["md5"])]
        present = [(key, value) for key, value in checksums if meta.get(key) is not None]
        if not size_matches or not present or any(not isinstance(meta[key], str) or meta[key].lower() != value
                                                  for key, value in present):
            fail("DRIVE_READBACK_MISMATCH", "Drive size or server checksum differs from the local member")
        raw = _content(row, wanted["bytes"])
        if digest(raw) != wanted["sha256"]:
            fail("DRIVE_READBACK_MISMATCH", "Actual connector readback bytes differ from the local version")
        seen.add(identity)
        result[row["path"]] = {"path": row["path"], "id": identity,
                               "url": "https://drive.google.com/file/d/" + identity + "/view",
                               "bytes": wanted["bytes"], "sha256": wanted["sha256"], "md5": wanted["md5"],
                               "bytes_readback_verified": True, "observation_origin": "codex_drive_connector"}
    if complete and set(result) != set(expected):
        fail("LIBRARY_CONNECTOR_INCOMPLETE", "Read back every planned member and both knowledge entry files")
    return result


def _journal(private, plan, verified):
    path = private / "connector-objects.json"
    ledger = _json(path, 4 * 1024 * 1024) if path.exists() else {}
    for logical, row in verified.items():
        earlier = ledger.get(row["id"])
        mutable = logical == "@current" and row["id"] == plan.get("previous_stable_file_id")
        if earlier and earlier["sha256"] != row["sha256"] and not mutable:
            fail("LIBRARY_CONNECTOR_CONFLICT", "An immutable cloud file ID was assigned different content")
        ledger[row["id"]] = {"sha256": row["sha256"], "path": logical, "project_id": plan["project_id"]}
    _atomic(path, encoded(ledger))


def connector_render(scope=None, version_dir=None, *, state_root, folder_id=None, receipt):
    """Verify member reads, then render two entries whose URLs use those IDs."""
    private, plan, root, manifest, members = _load(receipt, state_root, scope, version_dir, folder_id)
    expected = {r["path"]: r for r in plan["files"]}
    with _lock(private / "connector.lock"):
        verified = _verify(receipt.get("files"), expected, plan, complete=True, name_matches=receipt.get("name_matches"))
        _journal(private, plan, verified)
        entry_raw = publisher._entry(manifest, plan["manifest_sha256"], [verified[key] for key in sorted(verified)])
        navigation_header = {"schema": "paper-studio.literature-library-navigation.v1",
                             "project_id": plan["project_id"], "references_folder_id": plan["references_folder_id"],
                             "version": plan["version"], "manifest_sha256": plan["manifest_sha256"],
                             "member_file_ids": {key: row["id"] for key, row in verified.items()}}
        navigation = (publisher.CURRENT_HEADER + json.dumps(navigation_header, ensure_ascii=False, sort_keys=True)
                      + "\n\n").encode("utf-8") + entry_raw
        rendered = private / "connector-rendered" / plan["plan_id"]
        rendered.mkdir(parents=True, exist_ok=True)
        files = []
        for logical, name, raw, existing in (
                ("@entry", "knowledge-entry-" + plan["manifest_sha256"] + ".md", entry_raw, None),
                ("@current", "knowledge-current-" + plan["project_id"] + ".md", navigation, plan["previous_stable_file_id"])):
            local = rendered / (logical[1:] + ".md")
            if local.exists():
                if _read(local, publisher.MAX_MEMBER_BYTES) != raw:
                    fail("LIBRARY_CONNECTOR_CONFLICT", "The rendered entry already binds different cloud file IDs")
            else:
                _atomic(local, raw, exclusive=True)
            files.append(_file(logical, local, name, publisher._identity(raw), existing))
        checkpoint = {"plan_id": plan["plan_id"], "nonce": plan["nonce"], "files": files,
                      "verified_members": verified, "observed_at": receipt["observed_at"]}
        _atomic(rendered / "rendered.json", encoded(checkpoint))
        return {"transport": "codex_drive_connector", "status": "entries_ready", "plan_id": plan["plan_id"],
                "nonce": plan["nonce"], "files": files, "version": plan["version"],
                "manifest_sha256": plan["manifest_sha256"]}


def connector_confirm(scope=None, version_dir=None, *, state_root, folder_id=None, receipt):
    """Commit a common version only after exact member and entry readback."""
    private, plan, root, manifest, members = _load(receipt, state_root, scope, version_dir, folder_id)
    with _lock(private / "connector.lock"):
        rendered = _json(private / "connector-rendered" / plan["plan_id"] / "rendered.json", 4 * 1024 * 1024)
        expected = {r["path"]: r for r in [*plan["files"], *rendered["files"]]}
        verified = _verify(receipt.get("files"), expected, plan, complete=True, name_matches=receipt.get("name_matches"))
        for path, old in rendered["verified_members"].items():
            if verified[path]["id"] != old["id"]:
                fail("LIBRARY_CONNECTOR_CONFLICT", "Entry member links differ from the confirmed cloud file IDs")
        _journal(private, plan, verified)
        prior, prior_sha = _prior(private, plan["project_id"], plan["references_folder_id"])
        if prior_sha != plan["previous_publication_sha256"] and (prior or {}).get("plan_id") != plan["plan_id"]:
            fail("LIBRARY_CONNECTOR_CONFLICT", "Another common version was published during this connector request")
        if _current(root, plan["project_id"], plan["version"], plan["manifest_sha256"]) != plan["local_current_sha256"]:
            fail("LIBRARY_CURRENT_CHANGED", "The active local version changed before connector confirmation")
        entry, stable = verified["@entry"], verified["@current"]
        record = {"schema": "paper-studio.literature-library-publication.v1",
                  "transport": "codex_drive_connector", "project_id": plan["project_id"],
                  "project_revision": plan["project_revision"], "version": plan["version"],
                  "manifest_sha256": plan["manifest_sha256"], "references_folder_id": plan["references_folder_id"],
                  "plan_id": plan["plan_id"], "status": "synced", "sync_complete": True,
                  "files": [verified[key] for key in sorted(verified) if not key.startswith("@")],
                  "entry_file_id": entry["id"], "entry_url": entry["url"], "entry": entry,
                  "stable_entry_file_id": stable["id"], "stable_entry_url": stable["url"],
                  "stable_version": plan["version"], "stable_manifest_sha256": plan["manifest_sha256"],
                  "stable_navigation_bytes_verified": True, "published_current": True,
                  "bytes_readback_verified": True, "chatgpt_read_verified": False,
                  "observed_at": receipt["observed_at"], "observation_origin": "codex_drive_connector"}
        archive = private / "connector-publications"
        archive.mkdir(exist_ok=True)
        path = archive / (plan["plan_id"] + ".json")
        _atomic(path, encoded(record))
        _atomic(private / "current-published.json", encoded({**record, "receipt": str(path.relative_to(private))}))
        return record
