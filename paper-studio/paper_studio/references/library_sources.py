"""Observe project sources afresh and obtain only explicitly selected fulltexts."""
from __future__ import annotations

from copy import deepcopy

import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from urllib.error import URLError
from urllib.parse import quote, unquote, urlsplit
from urllib.request import Request

from paper_studio.bootstrap.workspace import BootstrapError, _atomic, _read, no_links
from paper_studio.references import corpus, corpus_observe
from paper_studio.security.policy import StudioError, load_config, select_project


MAX_PDF = 30 * 1024 * 1024
MAX_RECEIPT = 16 * 1024 * 1024
KEY = re.compile(r"[A-Z0-9]{8}")
SHA = re.compile(r"[a-f0-9]{64}")


class SourceUnavailable(ValueError):
    def __init__(self, code, message):
        self.code = code
        super().__init__(message)


def _check(condition, code, message):
    if not condition:
        raise SourceUnavailable(code, message)


def _write(path, value):
    raw = corpus.canonical(value) + b"\n"
    if path.exists():
        _check(_read(path, MAX_RECEIPT) == raw, "RECEIPT_CONFLICT", "Use a new source observation directory")
    else:
        _atomic(path, raw, exclusive=True)


def _engine(binding):
    from paper_studio.references.corpus_runtime import discover_scripts

    path = discover_scripts(binding.get("engine_scripts"))
    _check((path / "zotero_native.py").is_file(), "ZOTERO_READER_MISSING",
           "Configured literature scripts do not contain the native Zotero reader")
    return path


def _is_wsl():
    try:
        return os.name != "nt" and "microsoft" in Path("/proc/version").read_text().lower()
    except OSError:
        return False


def _zotero_host(binding):
    host = binding.get("zotero_host", "auto")
    _check(host in {"auto", "native", "windows"}, "ZOTERO_HOST_INVALID",
           "Choose auto, native or windows for zotero_host")
    return host


def _windows_reply(payload):
    from paper_studio.references.zotero_readonly import windows_path

    launcher = Path.home() / ".local/bin/codex-toolchain"
    _check(launcher.is_file(), "WINDOWS_BRIDGE_UNAVAILABLE",
           "Configure the existing Windows Python toolchain for the Zotero desktop host")
    source_root = Path(__file__).resolve().parents[2]
    translated = dict(payload)
    translated["workdir"] = windows_path(payload["workdir"])
    translated["binding"] = {**payload["binding"], "engine_scripts": windows_path(_engine(payload["binding"])),
                             "zotero_host": "native"}
    bootstrap = ("import sys; sys.path.insert(0,sys.argv[1]); "
                 "from paper_studio.references.library_sources import worker_main; "
                 "raise SystemExit(worker_main())")
    result = subprocess.run(
        [str(launcher), "run", "python", "--host", "windows", "--", "-c", bootstrap,
         windows_path(source_root)],
        input=json.dumps(translated, ensure_ascii=False), capture_output=True, text=True, encoding="utf-8",
        timeout=150, shell=False,
    )
    _check(len(result.stdout.encode("utf-8")) <= MAX_RECEIPT, "WINDOWS_RESPONSE_LIMIT",
           "Windows Zotero observation exceeded the project receipt limit")
    try:
        reply = json.loads(result.stdout)
    except (ValueError, UnicodeError):
        raise SourceUnavailable("WINDOWS_BRIDGE_FAILED", "Windows Zotero reader did not return its JSON receipt")
    _check(result.returncode == 0 and reply.get("ok") is True,
           reply.get("code", "WINDOWS_BRIDGE_FAILED"),
           reply.get("message", "Windows Zotero reader could not complete this selected operation"))
    return reply["result"]


def _with_zotero_host(scope, binding, workdir, action, source=None):
    payload = {"scope": scope, "binding": binding, "workdir": str(workdir), "action": action, "source": source}
    host = _zotero_host(binding)
    if host == "windows" and os.name != "nt":
        _check(_is_wsl(), "WINDOWS_BRIDGE_UNAVAILABLE", "Windows Zotero bridging requires the existing WSL host")
        return _windows_reply(payload)
    try:
        if action == "observe":
            return _observe_zotero(scope, binding, workdir)
        return _zotero_attachment(scope, binding, source, workdir=workdir)
    except URLError as error:
        # An unavailable loopback on WSL can use the existing Windows host.
        # Permission errors remain attached to the host which returned them.
        if host == "auto" and _is_wsl() and isinstance(getattr(error, "reason", None), OSError):
            return _windows_reply(payload)
        raise SourceUnavailable("ZOTERO_UNAVAILABLE", "Open Zotero and enable its local read API on the selected host")


def _observe_zotero(scope, binding, workdir):
    scope_path, output = workdir / "scope.json", workdir / "zotero-native-observation.json"
    _write(scope_path, scope)
    engine_path = _engine(binding)
    engine = corpus_observe._zotero_engine(engine_path)
    reader = engine.Reader(scope["zotero_collection_keys"], max_requests=250)
    corpus_observe.observe_zotero(scope_path, engine_path, output, reader=reader)
    value = json.loads(_read(output, MAX_RECEIPT))
    _check(isinstance(reader.server_id, str) and reader.server_id, "ZOTERO_INSTANCE_UNKNOWN",
           "Selected Zotero reader did not identify its local database instance")
    value["server_id_sha256"] = hashlib.sha256(reader.server_id.encode("utf-8")).hexdigest()
    return value


def collect_sources(scope, binding, workdir, *, drive_listing=None):
    """Observe every bound source; one unavailable source aborts this refresh."""
    scope = corpus.scope_value(scope)
    _check(isinstance(binding, dict), "BINDING_INVALID", "Project literature binding must be an object")
    workdir = no_links(Path(workdir))
    workdir.mkdir(parents=True, exist_ok=True)
    scope_path = workdir / "scope.json"
    _write(scope_path, scope)
    snapshot = listing = None
    if scope["zotero_collection_keys"]:
        snapshot = _with_zotero_host(scope, binding, workdir, "observe")
        _write(workdir / "zotero-snapshot.json", snapshot)
    if drive_listing is not None:
        corpus.receipt_project(drive_listing, scope, "Drive")
        corpus.drive_rows(drive_listing, scope)
        listing = drive_listing
    elif scope["drive_folder_ids"]:
        config = binding.get("connection_config")
        _check(config, "DRIVE_BINDING_MISSING", "Select this project's existing Drive connection_config")
        path = workdir / "drive-listing.json"
        corpus_observe.observe_drive(scope_path, config, path)
        listing = json.loads(_read(path, MAX_RECEIPT))
    return snapshot, listing


def _attachment_key(value):
    _check(isinstance(value, str) and KEY.fullmatch(value), "ZOTERO_ATTACHMENT_INVALID",
           "Select a real Zotero attachment key")
    return value


def _file_location(reader, key):
    """Use Zotero's local URL endpoint after selected-parent membership checks."""
    key = _attachment_key(key)
    url = reader.base + "/api/users/0/items/" + key + "/file/view/url"
    headers = {"Zotero-API-Version": "3"}
    if reader.server_id:
        headers["Zotero-Server-ID"] = reader.server_id
    with reader.opener.open(Request(url, headers=headers), timeout=20) as response:
        _check(response.geturl() == url and response.status == 200, "ZOTERO_FILE_UNAVAILABLE",
               "Zotero could not resolve the selected attachment's local file")
        returned = response.headers.get("Zotero-Server-ID")
        _check(not reader.server_id or returned == reader.server_id, "ZOTERO_INSTANCE_CHANGED",
               "Zotero changed instance during attachment selection")
        raw = response.read(16385)
    _check(len(raw) <= 16384, "ZOTERO_FILE_UNAVAILABLE", "Attachment location response exceeded its limit")
    location = raw.decode("utf-8").strip()
    parsed = urlsplit(location)
    _check(parsed.scheme == "file" and parsed.netloc in {"", "localhost"} and not parsed.query and not parsed.fragment,
           "ZOTERO_FILE_UNAVAILABLE", "Selected attachment is not a locally available file")
    path = unquote(parsed.path)
    if os.name == "nt" and re.match(r"^/[A-Za-z]:/", path):
        path = path[1:]
    # The database may legitimately store a drive alias or directory junction.
    # Resolve only this API-selected attachment, then apply the existing guards
    # to its concrete target. All further reads use that guarded target.
    return str(no_links(Path(path).resolve(strict=True)))


def _zotero_attachment(scope, binding, source, *, workdir=None):
    _check(isinstance(source, dict) and source.get("kind") == "zotero", "ZOTERO_SOURCE_INVALID",
           "Select a Zotero source in this project")
    collection, parent = source["collection_key"], _attachment_key(source["item_key"])
    _check(collection in scope["zotero_collection_keys"], "ZOTERO_SCOPE_MISMATCH",
           "Selected item is outside this project's Zotero collections")
    engine = corpus_observe._zotero_engine(_engine(binding))
    reader = engine.Reader([collection], max_requests=50)
    reader.get("/api/")
    instance = source.get("server_id_sha256")
    _check(instance is None or isinstance(reader.server_id, str)
           and hashlib.sha256(reader.server_id.encode("utf-8")).hexdigest() == instance,
           "ZOTERO_INSTANCE_CHANGED", "The local Zotero database differs from this source observation")
    rows, complete = reader.pages("/api/users/0/collections/" + collection + "/items/top",
                                  {"itemType": engine.BIBLIOGRAPHIC_TYPES}, cap=2000)
    _check(complete, "ZOTERO_INCOMPLETE", "Selected collection could not be completely observed")
    parents = [row for row in rows if row.get("key", row.get("data", {}).get("key")) == parent]
    _check(len(parents) == 1, "ZOTERO_SOURCE_MISSING", "Selected parent is no longer in the bound collection")
    actual_parent = engine.safe_item(parents[0])
    expected = source.get("item_version")
    _check(expected is None or actual_parent.get("version") == expected, "ZOTERO_VERSION_CHANGED",
           "Selected Zotero parent changed; review the new observation before reusing its knowledge")
    reader.parents.add(parent)
    attachments, done = reader.pages("/api/users/0/items/" + parent + "/children",
                                     {"itemType": "attachment"}, cap=100)
    _check(done, "ZOTERO_INCOMPLETE", "Selected item's attachment list is incomplete")
    pdfs = [row for row in attachments
            if row.get("data", {}).get("itemType") == "attachment"
            and row["data"].get("parentItem") == parent and row["data"].get("contentType") == "application/pdf"]
    wanted = source.get("attachment_key")
    if wanted:
        pdfs = [row for row in pdfs if row.get("key", row["data"].get("key")) == wanted]
    _check(len(pdfs) == 1, "ZOTERO_ATTACHMENT_CHOICE_REQUIRED",
           "Select one available PDF attachment for this item; multiple versions require an explicit attachment key")
    attachment = pdfs[0]
    native_library = attachment.get("library")
    _check(native_library is None or isinstance(native_library, dict) and native_library.get("type") == "user",
           "ZOTERO_LIBRARY_MISMATCH", "The selected local attachment belongs to another library type")
    key = _attachment_key(attachment.get("key", attachment["data"].get("key")))
    version = attachment.get("version", attachment["data"].get("version"))
    _check(type(version) is int, "ZOTERO_ATTACHMENT_INVALID", "Selected attachment has no actual version")
    _check(source.get("attachment_version", version) == version, "ZOTERO_VERSION_CHANGED",
           "Selected Zotero attachment changed since the project catalog")
    path = _file_location(reader, key)
    local_path = path
    source_sha256 = None
    if workdir is not None:
        raw = _read(no_links(Path(path)), MAX_PDF)
        source_sha256 = hashlib.sha256(raw).hexdigest()
        expected_md5 = attachment["data"].get("md5")
        _check(not expected_md5 or expected_md5.lower() == hashlib.md5(raw).hexdigest(),
               "FULLTEXT_CHANGED", "Selected attachment differs from its native checksum")
        local_path = str(_private_pdf(no_links(Path(workdir)), raw))
    again, done = reader.pages("/api/users/0/items/" + parent + "/children",
                               {"itemType": "attachment"}, cap=100)
    _check(done and attachment in again, "ZOTERO_VERSION_CHANGED",
           "Selected attachment changed while its local location was resolved")
    if source_sha256 is not None:
        _check(hashlib.sha256(_read(no_links(Path(path)), MAX_PDF)).hexdigest() == source_sha256,
               "FULLTEXT_CHANGED", "Selected attachment bytes changed during local intake")
    # users/0 is the local alias, while native JSON may report the account's
    # actual online user ID. Preserve that observation privately and project
    # attachment fields into the same local format as the existing reader.
    local_attachment = {key: value for key, value in attachment.items() if key != "library"}
    return {"path": local_path, "source_path": path, "source_sha256": source_sha256,
            "native_library_identity": native_library, "parent": actual_parent, "attachment": local_attachment,
            "source": {"kind": "zotero", "collection_key": collection, "item_key": parent, "attachment_key": key}}


def _host_path(value):
    if os.name != "nt" and re.match(r"^[A-Za-z]:[\\/]", value):
        drive, tail = value[0].lower(), value[3:].replace("\\", "/")
        return no_links(Path("/mnt") / drive / tail)
    return no_links(Path(value))


def _pdf(raw):
    _check(0 < len(raw) <= MAX_PDF and raw[:1024].lstrip().startswith(b"%PDF-"),
           "FULLTEXT_NOT_PDF", "Selected fulltext needs a bounded, actual PDF")


def _private_pdf(workdir, raw):
    _pdf(raw)
    path = workdir / "fulltext" / (hashlib.sha256(raw).hexdigest() + ".pdf")
    if path.exists():
        _check(_read(path, MAX_PDF) == raw, "FULLTEXT_CHANGED", "Existing selected PDF copy changed")
    else:
        try:
            _atomic(path, raw, exclusive=True)
        except FileExistsError:
            _check(_read(path, MAX_PDF) == raw, "FULLTEXT_CHANGED", "Concurrent selected PDF copy changed")
    return path


def _drive(binding, project_id):
    config = binding.get("connection_config")
    _check(config, "DRIVE_BINDING_MISSING", "Use this project's existing Drive connection")
    cfg = select_project(load_config(config), project_id)
    return corpus_observe._drive_client(cfg)


def _drive_pdf(client, source, workdir):
    key = source["file_id"]
    path = "drive/v3/files/" + quote(key, safe="")
    fields = "?fields=id,name,mimeType,parents,trashed,version,size,sha256Checksum,md5Checksum&supportsAllDrives=true"
    meta = client.request("GET", path + fields)
    _check(meta.get("id") == key and meta.get("parents") == [source["parent_id"]] and meta.get("trashed") is False,
           "DRIVE_SOURCE_CHANGED", "Selected Drive file left its bound source folder")
    _check(meta.get("mimeType") == "application/pdf", "FULLTEXT_NOT_PDF", "Select an actual Drive PDF")
    for field in ("version", "sha256Checksum", "md5Checksum"):
        if field in source:
            _check(source[field] == meta.get(field), "DRIVE_VERSION_CHANGED",
                   "Selected Drive PDF changed since the project catalog")
    declared_size = meta.get("size")
    _check(type(declared_size) is int or isinstance(declared_size, str) and declared_size.isdigit(),
           "DRIVE_FULLTEXT_UNVERIFIED", "Drive PDF has no valid byte size")
    size = int(declared_size)
    _check(0 < size <= MAX_PDF and (meta.get("sha256Checksum") or meta.get("md5Checksum")),
           "DRIVE_FULLTEXT_UNVERIFIED", "Drive needs actual file size and a server checksum before PDF retrieval")
    from paper_studio.drive.publisher import API_ROOT, CHUNK_BYTES
    chunks = []
    for offset in range(0, size, CHUNK_BYTES):
        end = min(offset + CHUNK_BYTES, size) - 1
        code, headers, raw = client.exchange(
            "GET", API_ROOT + path + "?alt=media&supportsAllDrives=true",
            headers={"Range": f"bytes={offset}-{end}"}, allowed=(200, 206))
        _check(len(raw) == end - offset + 1 and (code == 206 or offset == 0 and len(raw) == size),
               "DRIVE_DOWNLOAD_INCOMPLETE", "Drive PDF did not return the requested bytes")
        content_range = next((v for k, v in headers.items() if k.lower() == "content-range"), None)
        _check(code != 206 or content_range == f"bytes {offset}-{end}/{size}",
               "DRIVE_DOWNLOAD_INCOMPLETE", "Drive PDF range identity changed")
        chunks.append(raw)
    raw = b"".join(chunks)
    for field, actual in (("sha256Checksum", hashlib.sha256(raw).hexdigest()),
                          ("md5Checksum", hashlib.md5(raw).hexdigest())):
        _check(field not in meta or meta[field].lower() == actual, "DRIVE_FULLTEXT_CHANGED",
               "Downloaded PDF differs from the selected Drive version")
    _check(client.request("GET", path + fields) == meta, "DRIVE_VERSION_CHANGED",
           "Drive PDF changed while it was downloaded")
    return _private_pdf(workdir, raw), meta


def _registry(binding, project_id):
    paths = []
    if binding.get("fulltext_registry"):
        paths.append(no_links(Path(binding["fulltext_registry"])))
    if binding.get("state_root"):
        automatic = no_links(Path(binding["state_root"]) / "drive-fulltext-registry.json")
        if automatic.exists() and automatic not in paths:
            paths.append(automatic)
    result = {}
    for path in paths:
        value = json.loads(_read(path, MAX_RECEIPT))
        _check(value.get("schema") == "paper-studio.fulltext-registry.v1" and value.get("project_id") == project_id,
               "FULLTEXT_REGISTRY_MISMATCH", "Selected fulltext registry belongs to another project")
        rows = value.get("files")
        _check(isinstance(rows, list) and len(rows) <= 2000, "FULLTEXT_REGISTRY_INVALID", "Use a bounded fulltext registry")
        seen = set()
        for row in rows:
            _check(isinstance(row, dict) and isinstance(row.get("paper_id"), str) and row["paper_id"] not in seen,
                   "FULLTEXT_REGISTRY_INVALID", "Register each selected paper version once")
            seen.add(row["paper_id"])
            _check(row.get("fulltext_verified") is True and row.get("legal_basis")
                   and isinstance(row.get("sha256"), str) and SHA.fullmatch(row["sha256"])
                   and type(row.get("share_excerpt", False)) is bool,
                   "FULLTEXT_REGISTRY_INVALID", "Registered PDFs need verified identity, hash and source basis")
            existing = result.get(row["paper_id"])
            _check(existing is None or existing["sha256"] == row["sha256"]
                   and (not existing.get("source") or not row.get("source") or existing["source"] == row["source"]),
                   "FULLTEXT_REGISTRY_CONFLICT", "Explicit and cached fulltexts bind the same paper to different versions or sources")
            if existing is None:
                result[row["paper_id"]] = row
    _check(len(result) <= 2000, "FULLTEXT_REGISTRY_INVALID", "Selected fulltext registries exceed the combined item limit")
    return result


def _selector(source):
    fields = ("kind", "collection_key", "item_key", "attachment_key") if source["kind"] == "zotero" else ("kind", "file_id", "parent_id")
    return {key: source[key] for key in fields if key in source}


def _observed(source, snapshot, files):
    if source["kind"] == "drive":
        entry = files.get(source["file_id"])
        _check(entry and entry[0] == source["parent_id"], "SOURCE_MISSING", "Selected Drive source is not in this observation")
        item = entry[1]
        _check(not item.get("mimeType", "").startswith("application/vnd.google-apps."),
               "PDF_EXPORT_REQUIRED", "Select a versioned PDF export of this native document or shortcut")
        for field in ("version", "sha256Checksum", "md5Checksum"):
            _check(field not in source or source[field] == item.get(field), "DRIVE_VERSION_CHANGED",
                   "Selected Drive source has a newer version requiring review")
        return source
    membership, items = corpus.zotero_rows(snapshot)
    key = source["item_key"]
    _check(key in membership.get(source["collection_key"], []) and key in items,
           "SOURCE_MISSING", "Selected Zotero item is not in this observation")
    _check("item_version" not in source or source["item_version"] == items[key].get("version"),
           "ZOTERO_VERSION_CHANGED", "Selected Zotero source has a newer version requiring review")
    return source


def prepare_question_bundle(scope, binding, catalog, paper_ids, workdir, *, zotero_snapshot=None, drive_listing=None):
    """Obtain a selected PDF subset, then delegate identity checks to prepare."""
    scope = corpus.scope_value(scope)
    workdir = no_links(Path(workdir))
    workdir.mkdir(parents=True, exist_ok=True)
    _check(catalog.get("project_id") == scope["project_id"], "CATALOG_PROJECT_MISMATCH",
           "Use the selected project's catalog")
    _check(isinstance(paper_ids, list) and 1 <= len(paper_ids) <= 20 and len(set(paper_ids)) == len(paper_ids),
           "PAPER_SELECTION_INVALID", "Choose one to twenty explicit catalog paper IDs")
    papers = {row["paper_id"]: row for row in catalog["papers"]}
    _check(all(key in papers for key in paper_ids), "PAPER_SELECTION_INVALID", "Selected paper is absent from this catalog")
    if (scope["zotero_collection_keys"] and zotero_snapshot is None
            or scope["drive_folder_ids"] and drive_listing is None):
        zotero_snapshot, drive_listing = collect_sources(scope, binding, workdir / "observation")
    if zotero_snapshot is not None:
        corpus.receipt_project(zotero_snapshot, scope, "Zotero")
        zotero_snapshot = deepcopy(zotero_snapshot)
    files = corpus.drive_rows(drive_listing, scope)
    registry = _registry(binding, scope["project_id"])
    from paper_studio.references.library_store import paper_sources
    allowed = binding.get("share_excerpt_paper_ids", [])
    _check(isinstance(allowed, list) and all(isinstance(v, str) for v in allowed),
           "EXCERPT_SCOPE_INVALID", "Explicit excerpt sharing must list selected project paper IDs")
    selected, issues, client = [], [], None
    for pid in paper_ids:
        paper = papers[pid]
        candidates = paper_sources(catalog, pid)
        live = []
        for source in candidates:
            try:
                live.append(_observed(source, zotero_snapshot, files))
            except SourceUnavailable as error:
                issues.append({"paper_id": pid, "code": error.code, "needed": str(error)})
        if not live:
            continue
        selection = {"paper_id": pid, "citation": paper["citation"], "doi": paper.get("doi"),
                     "stable_id": paper.get("stable_id"), "sources": [_selector(s) for s in live]}
        if paper.get("project_citation_key"):
            selection["project_citation_key"] = paper["project_citation_key"]
        full = None
        try:
            if pid in registry:
                entry = registry[pid]
                raw = _read(_host_path(entry["path"]), MAX_PDF)
                _check(hashlib.sha256(raw).hexdigest() == entry["sha256"], "FULLTEXT_CHANGED",
                       "Registered fulltext bytes changed")
                path = _private_pdf(workdir, raw)
                pinned = entry.get("source")
                if pinned is not None:
                    matching = [s for s in live if _selector(s) == pinned]
                    _check(len(matching) == 1, "FULLTEXT_SOURCE_MISMATCH",
                           "Registered fulltext source does not match a live selected source")
                    selection["sources"] = [_selector(matching[0])]
                else:
                    matching = [s for s in live if s["kind"] == "zotero" or
                                s.get("sha256Checksum") == entry["sha256"] or
                                s.get("md5Checksum", "").lower() == hashlib.md5(raw).hexdigest()]
                    _check(matching, "FULLTEXT_SOURCE_MISMATCH",
                           "Registered fulltext does not match the observed source checksums")
                    selection["sources"] = [_selector(matching[0])]
                full = {**{k: entry[k] for k in ("sha256", "legal_basis", "fulltext_verified")},
                        "path": str(path), "share_excerpt": entry.get("share_excerpt", False)}
            else:
                failures = []
                for source in sorted(live, key=lambda s: s["kind"] != "zotero"):
                    try:
                        if source["kind"] == "zotero":
                            query_source = dict(source)
                            if zotero_snapshot.get("server_id_sha256"):
                                query_source["server_id_sha256"] = zotero_snapshot["server_id_sha256"]
                            attachment_key = binding.get("zotero_attachment_keys", {}).get(pid)
                            if attachment_key:
                                query_source["attachment_key"] = _attachment_key(attachment_key)
                            observed = _with_zotero_host(scope, binding, workdir, "attachment", query_source)
                            _write(workdir / "private-intake" / (pid + "-zotero-attachment.json"), observed)
                            raw = _read(_host_path(observed["path"]), MAX_PDF)
                            expected_md5 = observed["attachment"].get("data", {}).get("md5")
                            _check(not expected_md5 or expected_md5.lower() == hashlib.md5(raw).hexdigest(),
                                   "FULLTEXT_CHANGED", "Local attachment differs from its observed checksum")
                            path = _private_pdf(workdir, raw)
                            parent = next(row for row in zotero_snapshot["selected_items"] if row["key"] == source["item_key"])
                            attachment = observed["attachment"]
                            chosen_key = observed["source"]["attachment_key"]
                            parent["attachments"] = [
                                row for row in parent.get("attachments", [])
                                if row.get("key", row.get("data", {}).get("key")) != chosen_key
                            ] + [attachment]
                            selection["sources"] = [observed["source"]]
                            legal = "Selected project Zotero local attachment"
                        else:
                            client = client or _drive(binding, scope["project_id"])
                            path, metadata = _drive_pdf(client, source, workdir)
                            selection["sources"] = [_selector(source)]
                            legal = "Selected project Drive PDF obtained through the bound account"
                        full = {"path": str(path), "sha256": hashlib.sha256(_read(path, MAX_PDF)).hexdigest(),
                                "legal_basis": legal, "fulltext_verified": True, "share_excerpt": pid in allowed}
                        break
                    except (SourceUnavailable, OSError, URLError, StudioError, BootstrapError) as error:
                        failures.append({"paper_id": pid, "code": getattr(error, "code", "FULLTEXT_UNAVAILABLE"),
                                         "needed": str(error) if isinstance(error, SourceUnavailable) else "Restore access to this selected fulltext"})
                if full is None:
                    issues.extend(failures)
            if full is not None:
                _check(not paper.get("sha256") or paper["sha256"] == full["sha256"],
                       "FULLTEXT_VERSION_CHANGED", "Selected PDF differs from the catalog's fixed fulltext version")
                selection["fulltext"] = full
        except (SourceUnavailable, OSError, StudioError, BootstrapError) as error:
            issues.append({"paper_id": pid, "code": getattr(error, "code", "FULLTEXT_UNAVAILABLE"),
                           "needed": str(error) if isinstance(error, SourceUnavailable) else
                           "Restore access to the selected local PDF or its bound source"})
        selected.append(selection)
    if not selected:
        return {"bundle": None, "issues": issues, "selected_paper_ids": [], "fulltext_count": 0}
    _write(workdir / "scope.json", scope)
    _write(workdir / "selection.json", selected)
    snapshot_path = listing_path = None
    if zotero_snapshot is not None:
        snapshot_path = workdir / "selected-zotero.json"
        _write(snapshot_path, zotero_snapshot)
    if drive_listing is not None:
        listing_path = workdir / "selected-drive.json"
        _write(listing_path, drive_listing)
    bundle = workdir / "bundle"
    result = corpus.prepare(workdir / "scope.json", workdir / "selection.json", bundle,
                            zotero_snapshot=snapshot_path, drive_listing=listing_path)
    _write(workdir / "fulltext-issues.json", {"project_id": scope["project_id"], "issues": issues})
    return {"bundle": str(bundle), "issues": issues, "selected_paper_ids": [row["paper_id"] for row in selected],
            "fulltext_count": result["unique_fulltexts"]}


def worker_main():
    """Fixed JSON operation used on the Zotero desktop host through its Python."""
    try:
        raw = sys.stdin.buffer.read(1024 * 1024 + 1)
        _check(len(raw) <= 1024 * 1024, "WORKER_INPUT_LIMIT", "Bounded Zotero operation required")
        request = json.loads(raw)
        scope = corpus.scope_value(request["scope"])
        workdir = no_links(Path(request["workdir"]))
        workdir.mkdir(parents=True, exist_ok=True)
        action = request["action"]
        _check(action in {"observe", "attachment"}, "WORKER_ACTION_INVALID", "Unknown Zotero operation")
        result = (_observe_zotero(scope, request["binding"], workdir) if action == "observe" else
                  _zotero_attachment(scope, request["binding"], request["source"], workdir=workdir))
        envelope = {"ok": True, "result": result}
        _check(len(corpus.canonical(envelope)) <= MAX_RECEIPT, "WORKER_RESPONSE_LIMIT", "Zotero result exceeds its limit")
    except Exception as error:
        envelope = {"ok": False, "code": getattr(error, "code", "ZOTERO_HOST_FAILED"),
                    "message": str(error) if isinstance(error, SourceUnavailable) else
                    "The selected Zotero read could not complete on its desktop host"}
    print(json.dumps(envelope, ensure_ascii=False))
    return 0 if envelope["ok"] else 1
