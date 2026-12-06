"""Prepare a project-selected literature bundle from bounded source receipts."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile

from paper_studio.bootstrap.workspace import BootstrapError, _read, no_links

SCHEMA = "paper-studio.literature-corpus.v1"
SCOPE_SCHEMA = "paper-studio.literature-scope.v1"
DRIVE_SCHEMA = "paper-studio.drive-listing.v1"
LABEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,95}")
KEY = re.compile(r"[A-Z0-9]{8}")
SHA = re.compile(r"[a-f0-9]{64}")
MAX_TEXT = 30 * 1024 * 1024


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")


def corpus_digest(index):
    return hashlib.sha256(canonical({k: v for k, v in index.items() if k != "corpus_sha256"})).hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def text(value, name, limit=4000):
    require(isinstance(value, str) and value.strip() and len(value) <= limit, "Invalid " + name)
    require(not any(ord(c) < 32 and c not in "\n\t" for c in value), "Invalid " + name)
    return value


def doi(value):
    if value is None:
        return None
    value = re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", text(value, "DOI", 256), flags=re.I).strip().lower()
    require(re.fullmatch(r"10\.\d{4,9}/\S+", value) is not None, "Invalid DOI")
    return value


def load(path):
    path = no_links(Path(path))
    raw = _read(path, 16 * 1024 * 1024)
    value = json.loads(raw)
    return value, {"path": str(path), "sha256": hashlib.sha256(raw).hexdigest()}


def scope_value(scope):
    fields = {"schema", "project_id", "project_revision", "zotero_collection_keys", "drive_folder_ids"}
    require(isinstance(scope, dict) and set(scope) == fields and scope["schema"] == SCOPE_SCHEMA, "Invalid literature scope")
    require(LABEL.fullmatch(text(scope["project_id"], "project_id", 96)), "Invalid project_id")
    text(scope["project_revision"], "project_revision", 200)
    for name, pattern in (("zotero_collection_keys", KEY), ("drive_folder_ids", re.compile(r"[A-Za-z0-9_-]{1,200}"))):
        values = scope[name]
        require(isinstance(values, list) and len(values) <= 200 and len(set(values)) == len(values), "Invalid scope list")
        require(all(isinstance(v, str) and pattern.fullmatch(v) for v in values), "Invalid scope identifier")
    require(scope["zotero_collection_keys"] or scope["drive_folder_ids"], "Select at least one source collection or folder")
    return {**scope, "zotero_collection_keys": sorted(scope["zotero_collection_keys"]), "drive_folder_ids": sorted(scope["drive_folder_ids"])}


def zotero_rows(snapshot):
    if snapshot is None:
        return {}, {}
    require(isinstance(snapshot, dict) and snapshot.get("schema") == "zotero-native-snapshot.v1", "Unsupported Zotero snapshot")
    if "library" in snapshot:
        require(snapshot["library"].get("type") == "user" and snapshot["library"].get("local_id") == 0, "Only current local My Library is supported")
    membership = snapshot.get("collection_parent_keys")
    items = snapshot.get("selected_items")
    require(isinstance(membership, dict) and isinstance(items, list), "Missing native Zotero membership")
    result = {}
    for item in items:
        require(isinstance(item, dict) and isinstance(item.get("key"), str) and KEY.fullmatch(item["key"]), "Invalid Zotero parent item")
        require(item["key"] not in result, "Duplicate Zotero item")
        result[item["key"]] = item
    for key, values in membership.items():
        require(KEY.fullmatch(key) and isinstance(values, list) and all(isinstance(k, str) and KEY.fullmatch(k) for k in values), "Invalid native collection membership")
        require(len(set(values)) == len(values), "Duplicate native collection membership")
    return membership, result


def receipt_project(receipt, scope, source):
    for field in ("project_id", "project_revision"):
        if field in receipt:
            require(receipt[field] == scope[field], source + " receipt project identity differs from scope")


def drive_rows(listing, scope):
    if listing is None:
        return {}
    require(isinstance(listing, dict) and {"schema", "folders"} <= set(listing)
            and not set(listing) - {"schema", "folders", "project_id", "project_revision"}
            and listing["schema"] == DRIVE_SCHEMA, "Unsupported Drive listing")
    receipt_project(listing, scope, "Drive")
    require(isinstance(listing["folders"], list), "Drive folder receipts must be a list")
    result, folders = {}, set()
    for folder in listing["folders"]:
        require(isinstance(folder, dict) and set(folder) == {"folder_id", "pages"}, "Invalid Drive folder receipt")
        parent, pages = folder["folder_id"], folder["pages"]
        require(parent in scope["drive_folder_ids"] and parent not in folders, "Drive receipt folder outside scope or repeated")
        folders.add(parent)
        require(isinstance(pages, list) and 1 <= len(pages) <= 100, "Missing Drive pages")
        for number, page in enumerate(pages):
            require(isinstance(page, dict) and isinstance(page.get("files"), list) and page.get("incompleteSearch") is False, "Incomplete Drive search")
            token = page.get("nextPageToken")
            require(bool(token) == (number < len(pages) - 1), "Incomplete or inconsistent Drive pagination")
            require(token is None or isinstance(token, str), "Invalid Drive page token")
            for item in page["files"]:
                require(isinstance(item, dict) and isinstance(item.get("id"), str), "Invalid Drive file")
                require(item["id"] not in result, "Duplicate Drive file in listing")
                result[item["id"]] = (parent, item)
    return result


def identity(item):
    wanted_doi = doi(item.get("doi"))
    stable = item.get("stable_id")
    if stable is not None:
        stable = text(stable, "stable_id", 500).strip()
    require(wanted_doi or stable, "Each paper requires a DOI or stable_id")
    return wanted_doi, stable


def source_value(source, scope, membership, items, files, wanted_doi):
    require(isinstance(source, dict), "Invalid paper source")
    if source.get("kind") == "zotero":
        require({"kind", "item_key", "collection_key"} <= set(source)
                and not set(source) - {"kind", "item_key", "collection_key", "attachment_key"}, "Invalid Zotero selector")
        key, collection = source["item_key"], source["collection_key"]
        require(collection in scope["zotero_collection_keys"] and key in membership.get(collection, []), "Zotero item outside selected collection")
        require(key in items, "Selected Zotero item missing from native snapshot")
        item = items[key]
        data = item.get("data", {})
        require(isinstance(data, dict) and isinstance(data.get("itemType"), str)
                and data["itemType"] not in {"attachment", "annotation", "note"}, "Zotero source must be a bibliographic parent")
        if "library" in item:
            library = item["library"]
            require(library.get("type") == "user" and library.get("id", library.get("local_id")) == 0, "Zotero library identity conflicts")
        if "collections" in data:
            require(isinstance(data["collections"], list) and collection in data["collections"], "Zotero snapshot membership conflicts with item data")
        observed = doi(data.get("DOI") or None)
        require(not wanted_doi or not observed or wanted_doi == observed, "Selected DOI conflicts with Zotero item")
        result = {**source, "item_version": item.get("version"), "doi": observed, "title": data.get("title"),
                  "source_metadata_sha256": hashlib.sha256(canonical(item)).hexdigest()}
        if "attachment_key" in source:
            attachment_key = source["attachment_key"]
            require(isinstance(attachment_key, str) and KEY.fullmatch(attachment_key), "Invalid Zotero attachment key")
            attachments = item.get("attachments")
            require(isinstance(attachments, list), "Selected parent lacks a native attachment receipt")
            matches = [row for row in attachments if isinstance(row, dict) and row.get("key") == attachment_key]
            require(len(matches) == 1, "Selected Zotero attachment is missing or ambiguous")
            attachment = matches[0]
            metadata = attachment.get("data", {})
            require(isinstance(metadata, dict) and metadata.get("itemType") == "attachment"
                    and metadata.get("parentItem") == key, "Zotero attachment belongs to a different parent")
            if "library" in attachment:
                library = attachment["library"]
                require(library.get("type") == "user" and library.get("id", library.get("local_id")) == 0,
                        "Zotero attachment library identity conflicts")
            version = attachment.get("version", metadata.get("version"))
            require(type(version) is int and version >= 0, "Zotero attachment version is missing")
            content_type = metadata.get("contentType")
            require(isinstance(content_type, str) and content_type.strip(), "Zotero attachment content type is missing")
            result.update(attachment_version=version, attachment_content_type=content_type,
                          attachment_metadata_sha256=hashlib.sha256(canonical(attachment)).hexdigest())
        return result
    require(source.get("kind") == "drive" and set(source) == {"kind", "file_id", "parent_id"}, "Invalid Drive selector")
    parent, key = source["parent_id"], source["file_id"]
    require(parent in scope["drive_folder_ids"] and key in files, "Drive file outside selected folder")
    listing_parent, item = files[key]
    require(listing_parent == parent and item.get("parents") == [parent] and item.get("trashed") is False, "Drive file ancestry or availability conflicts")
    mime = item.get("mimeType")
    require(isinstance(mime, str) and not mime.startswith("application/vnd.google-apps."), "Export native Google documents or explicitly select the actual shortcut target")
    checksum = item.get("sha256Checksum")
    require(checksum is None or isinstance(checksum, str) and SHA.fullmatch(checksum), "Invalid server SHA256")
    md5 = item.get("md5Checksum")
    require(md5 is None or isinstance(md5, str) and re.fullmatch(r"[a-fA-F0-9]{32}", md5), "Invalid server MD5")
    return {**source, **{k: item[k] for k in ("name", "mimeType", "version", "modifiedTime", "size", "sha256Checksum", "md5Checksum") if k in item},
            "source_metadata_sha256": hashlib.sha256(canonical(item)).hexdigest()}


def prepare(scope_path, selection_path, output, *, zotero_snapshot=None, drive_listing=None):
    scope, scope_audit = load(scope_path)
    scope = scope_value(scope)
    selection, selection_audit = load(selection_path)
    require(isinstance(selection, list) and 1 <= len(selection) <= 1000, "Select one to 1000 explicit paper records")
    snapshot, snapshot_audit = load(zotero_snapshot) if zotero_snapshot else (None, None)
    listing, listing_audit = load(drive_listing) if drive_listing else (None, None)
    if snapshot is not None:
        require(isinstance(snapshot, dict), "Unsupported Zotero snapshot")
        receipt_project(snapshot, scope, "Zotero")
    membership, items = zotero_rows(snapshot)
    files = drive_rows(listing, scope)
    papers, manifest, seen_ids, sources_used, bytes_used, local_paths, local_rights = [], {}, set(), {}, {}, {}, {}
    for item in selection:
        require(isinstance(item, dict) and not set(item) - {"paper_id", "citation", "doi", "stable_id", "project_citation_key", "sources", "fulltext"}, "Unsupported paper selection fields")
        pid = item.get("paper_id")
        require(isinstance(pid, str) and LABEL.fullmatch(pid) and pid not in seen_ids, "Paper IDs must be unique stable labels")
        seen_ids.add(pid)
        citation = text(item.get("citation"), "citation")
        wanted_doi, stable = identity(item)
        sources = item.get("sources")
        require(isinstance(sources, list) and 1 <= len(sources) <= 100, "Each selected paper needs explicit sources")
        observed = [source_value(s, scope, membership, items, files, wanted_doi) for s in sources]
        require(len({canonical(s) for s in sources}) == len(sources), "Duplicate source selector")
        paper = {"paper_id": pid, "citation": citation, "doi": wanted_doi, "stable_id": stable,
                 "status": "metadata_only", "sources": sorted(observed, key=canonical)}
        if "project_citation_key" in item:
            paper["project_citation_key"] = text(item["project_citation_key"], "project_citation_key", 128)
        for source in observed:
            key = (source["kind"], source.get("attachment_key", source.get("item_key", source.get("file_id"))))
            ident = (wanted_doi, stable)
            if key in sources_used:
                require(sources_used[key] == ident, "One source was assigned conflicting paper identities")
            sources_used[key] = ident
        full = item.get("fulltext")
        if full is not None:
            require(isinstance(full, dict) and {"path", "sha256", "legal_basis", "fulltext_verified"} <= set(full)
                    and not set(full) - {"path", "sha256", "legal_basis", "fulltext_verified", "share_excerpt"}, "Invalid fulltext record")
            share_excerpt = full.get("share_excerpt", False)
            require(type(share_excerpt) is bool, "share_excerpt must be an explicit boolean")
            require(full["fulltext_verified"] is True, "Fulltext requires existing verification")
            path = no_links(Path(full["path"]))
            require(path.suffix.lower() in {".pdf", ".txt", ".html", ".htm"}, "Unsupported PaperQA source type")
            require(isinstance(full["sha256"], str) and SHA.fullmatch(full["sha256"]), "Invalid fulltext SHA256")
            legal = text(full["legal_basis"], "legal_basis")
            raw = _read(path, MAX_TEXT)
            checksum = hashlib.sha256(raw).hexdigest()
            require(checksum == full["sha256"], "Fulltext bytes changed after verification")
            for source in observed:
                if source["kind"] == "drive":
                    require(source.get("sha256Checksum") or source.get("md5Checksum"),
                            "Drive fulltext needs a server SHA256 or MD5 receipt; keep metadata-only until byte identity is verified")
                    if source.get("sha256Checksum"):
                        require(source["sha256Checksum"] == checksum, "Fulltext differs from selected Drive version")
                    if source.get("md5Checksum"):
                        require(source["md5Checksum"].lower() == hashlib.md5(raw).hexdigest(), "Fulltext differs from Drive MD5")
                    require("size" not in source or str(source["size"]) == str(len(raw)), "Fulltext differs from Drive size")
            local_paths[pid] = str(path)
            local_rights[pid] = {**full, "path": str(path), "share_excerpt": share_excerpt}
            ident = (wanted_doi, stable)
            if checksum in bytes_used:
                require(bytes_used[checksum] == ident, "Identical fulltext bytes have conflicting paper identities")
            bytes_used[checksum] = ident
            paper.update(status="fulltext", sha256=checksum, share_excerpt=share_excerpt)
            candidate = {"path": str(path), "citation": citation, "doi": wanted_doi, "stable_id": stable,
                         "sha256": checksum, "legal_basis": legal, "fulltext_verified": True,
                         "share_excerpt": share_excerpt, "paper_id": pid}
            if checksum not in manifest or pid < manifest[checksum]["paper_id"]:
                manifest[checksum] = candidate
        papers.append(paper)
    require(len(manifest) <= 20, "Select at most 20 unique fulltexts for one PaperQA corpus")
    consolidated, by_sha = [], {}
    for paper in sorted(papers, key=lambda p: p["paper_id"]):
        checksum = paper.get("sha256")
        if checksum is None or checksum not in by_sha:
            consolidated.append(paper)
            if checksum is not None:
                by_sha[checksum] = paper
            continue
        chosen = by_sha[checksum]
        chosen["share_excerpt"] = chosen["share_excerpt"] or paper["share_excerpt"]
        chosen.setdefault("aliases", []).append(paper["paper_id"])
        chosen.setdefault("alias_records", []).append({k: paper[k] for k in ("paper_id", "citation", "project_citation_key") if k in paper})
        combined = {canonical(s): s for s in [*chosen["sources"], *paper["sources"]]}
        chosen["sources"] = [combined[key] for key in sorted(combined)]
    for paper in consolidated:
        if paper["status"] == "fulltext":
            manifest[paper["sha256"]]["share_excerpt"] = paper["share_excerpt"]
    index = {"schema": SCHEMA, "project_id": scope["project_id"], "project_revision": scope["project_revision"],
             "scope": scope, "papers": consolidated,
             "selected_record_count": len(papers), "metadata_count": len(consolidated), "unique_fulltext_count": len(manifest)}
    index["corpus_sha256"] = corpus_digest(index)
    require(len(canonical(index)) <= 4 * 1024 * 1024, "Reading index exceeds the bounded query input budget")
    audit = {"schema": "paper-studio.literature-corpus-audit.v1", "inputs": {"scope": scope_audit, "selection": selection_audit,
             "zotero_snapshot": snapshot_audit, "drive_listing": listing_audit}, "source_receipts_are_live": False,
             "fulltext_paths": local_paths, "fulltext_source_rights": local_rights}
    output = no_links(Path(output))
    require(output.parent.is_dir(), "Output parent must exist")
    require(not output.exists(), "Output already exists; use a fresh corpus revision directory")
    stage = Path(tempfile.mkdtemp(prefix=".literature-prepare-", dir=output.parent))
    try:
        for folder in ("chat", "local"):
            (stage / folder).mkdir()
        for name, value in (("chat/reading-index.json", index), ("local/selected-fulltexts.json", sorted(manifest.values(), key=lambda p: p["paper_id"])), ("local/prepare-receipt.json", audit)):
            (stage / name).write_bytes(canonical(value) + b"\n")
        require(not output.exists(), "Output appeared during preparation")
        os.rename(stage, output)
    finally:
        if stage.exists():
            shutil.rmtree(stage)
    return {"ok": True, "project_id": scope["project_id"], "corpus_sha256": index["corpus_sha256"],
            "output": str(output), "papers": len(consolidated), "selected_records": len(papers), "unique_fulltexts": len(manifest)}


def main(argv=None):
    arguments = sys.argv[1:] if argv is None else argv
    if arguments and arguments[0] in {"bind", "sync", "status", "ask", "recall", "follow", "cache-drive", "drive-render", "drive-confirm"}:
        from paper_studio.references.library_host import dispatch
        forwarded = dispatch(arguments)
        if forwarded is not None:
            return forwarded
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    build = commands.add_parser("prepare")
    build.add_argument("--scope", type=Path, required=True)
    build.add_argument("--selection", type=Path, required=True)
    build.add_argument("--zotero-snapshot", type=Path)
    build.add_argument("--drive-listing", type=Path)
    build.add_argument("--output", type=Path, required=True)
    query = commands.add_parser("query")
    from paper_studio.references import corpus_observe
    corpus_observe.add_observe_commands(commands)
    from paper_studio.references import corpus_handoff
    corpus_handoff.add_handoff_commands(commands)
    from paper_studio.references import corpus_runtime, library_project
    corpus_runtime.add_runtime_commands(commands)
    library_project.add_project_commands(commands)
    if arguments and arguments[0] == "query":
        from paper_studio.references import corpus_retrieve
        corpus_retrieve.add_query_args(query)
    args = parser.parse_args(arguments)
    if hasattr(args, "action_handler"):
        return args.action_handler(args)
    if args.command == "query":
        return corpus_retrieve.run_cli(args)
    try:
        result = prepare(args.scope, args.selection, args.output,
                         zotero_snapshot=args.zotero_snapshot, drive_listing=args.drive_listing)
    except (BootstrapError, OSError, KeyError, TypeError, ValueError) as error:
        parser.exit(1, str(error) + "\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
