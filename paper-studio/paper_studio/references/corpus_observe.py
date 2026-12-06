"""Read exact Zotero collections or Drive folders into corpus source receipts."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import re
import sys
import time
from urllib.parse import quote, urlencode

from paper_studio.bootstrap.workspace import BootstrapError, _atomic, _read, no_links
from paper_studio.references.corpus import canonical, load, require, scope_value
from paper_studio.security.policy import StudioError, load_config, select_project

MAX_ITEMS = 2000
MAX_PAGES = 100
MAX_RECEIPT = 16 * 1024 * 1024


def _inputs(scope_path, output):
    scope, _ = load(scope_path)
    scope = scope_value(scope)
    target = no_links(Path(output))
    require(target.parent.is_dir(), "Output parent must exist")
    require(not target.exists(), "Output already exists; select a new receipt file")
    return scope, target


def _save(target, value):
    raw = canonical(value) + b"\n"
    require(len(raw) <= MAX_RECEIPT, "Source receipt exceeds the 16 MiB limit")
    _atomic(target, raw, exclusive=True)
    return {"ok": True, "schema": value["schema"], "output": str(target)}


def _zotero_engine(directory):
    directory = no_links(Path(directory))
    require(directory.is_dir(), "Select the trusted literature-research scripts directory")
    path = directory / "zotero_native.py"
    _read(path, 2 * 1024 * 1024)
    spec = importlib.util.spec_from_file_location("_corpus_zotero_native", path)
    require(spec is not None and spec.loader is not None, "Zotero reader is unavailable")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def observe_zotero(scope_path, engine_scripts, output, *, reader=None):
    """Read only the explicit My Library collections, without subtree expansion."""
    scope, target = _inputs(scope_path, output)
    roots = scope["zotero_collection_keys"]
    require(roots, "Scope has no selected Zotero collection")
    engine = _zotero_engine(engine_scripts)
    engine.assert_local_library({"type": "user", "local_id": 0})
    reader = reader or engine.Reader(roots, max_requests=250)
    reader.get("/api/")
    collections, membership, items = [], {}, {}
    for key in roots:
        raw, _ = reader.get("/api/users/0/collections/" + key)
        require(isinstance(raw, dict), "Zotero returned invalid collection metadata")
        collection = engine.collection_view(raw)
        require(collection.get("key") == key, "Zotero collection identity changed")
        require(type(collection.get("version")) is int and collection["version"] >= 0,
                "Zotero collection version is missing")
        collections.append(collection)
        rows, complete = reader.pages("/api/users/0/collections/" + key + "/items/top",
                                      {"itemType": engine.BIBLIOGRAPHIC_TYPES}, cap=MAX_ITEMS)
        require(complete, "Zotero collection pagination is incomplete")
        require(isinstance(rows, list), "Zotero returned invalid item rows")
        selected = []
        for raw_item in rows:
            require(isinstance(raw_item, dict), "Zotero returned invalid item metadata")
            library = raw_item.get("library")
            require(library is None or isinstance(library, dict) and library.get("type") == "user",
                    "Zotero item belongs to an unsupported library")
            item = engine.safe_item(raw_item)
            item_key, data = item.get("key"), item.get("data")
            require(isinstance(item_key, str) and re.fullmatch(engine.KEY, item_key),
                    "Zotero item identity is missing")
            require(type(item.get("version")) is int and item["version"] >= 0,
                    "Zotero item version is missing")
            require(isinstance(data, dict) and isinstance(data.get("itemType"), str)
                    and data["itemType"] not in {"attachment", "note", "annotation"},
                    "Zotero collection returned a non-bibliographic item")
            require(isinstance(data.get("collections"), list) and key in data["collections"],
                    "Zotero item does not belong to the selected collection")
            require(item_key not in selected, "Zotero returned a duplicate item in one collection")
            require(item_key not in items or items[item_key] == item,
                    "Zotero item changed while reading the selected collections")
            selected.append(item_key)
            items[item_key] = item
            require(len(items) <= MAX_ITEMS, "Selected Zotero collections exceed the 2000-item limit")
        membership[key] = sorted(selected)
    value = {"schema": "zotero-native-snapshot.v1", "library": {"type": "user", "local_id": 0},
             "project_id": scope["project_id"], "project_revision": scope["project_revision"],
             "collections": collections, "collection_parent_keys": membership,
             "selected_items": [items[key] for key in sorted(items)],
             "library_writes": 0, "full_library_items_inventory": False,
             "subtree_expansion": False, "source_read": "explicit_collections"}
    return {**_save(target, value), "items": len(items), "collections": len(collections)}


def _drive_client(cfg):
    from paper_studio.drive.publisher import RecoveryDrive
    oauth = cfg.get("drive_oauth_file")
    require(isinstance(oauth, str) and oauth, "Project has no independent Drive OAuth binding")
    return RecoveryDrive(oauth, persist_access_token=False, deadline=time.monotonic() + 120)


def observe_drive(scope_path, connection_config, output, *, drive=None):
    """Read direct children of exact folders through the existing project OAuth."""
    scope, target = _inputs(scope_path, output)
    roots = scope["drive_folder_ids"]
    require(roots, "Scope has no selected Drive folder")
    cfg = select_project(load_config(connection_config), scope["project_id"])
    drive = drive or _drive_client(cfg)
    folders, seen = [], set()
    for folder in roots:
        metadata = drive.request("GET", "drive/v3/files/" + quote(folder, safe="") + "?" + urlencode({
            "fields": "id,mimeType,trashed,driveId", "supportsAllDrives": "true"}))
        require(isinstance(metadata, dict) and metadata.get("id") == folder
                and metadata.get("mimeType") == "application/vnd.google-apps.folder"
                and metadata.get("trashed") is False, "Selected Drive folder is unavailable")
        drive_id = metadata.get("driveId")
        require(drive_id is None or isinstance(drive_id, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,200}", drive_id),
                "Selected Drive folder has an invalid shared-drive identity")
        pages, token, tokens = [], None, set()
        for _ in range(MAX_PAGES):
            params = {"q": "'" + folder + "' in parents and trashed=false", "pageSize": 100,
                      "fields": "nextPageToken,incompleteSearch,files(id,name,parents,mimeType,trashed,shortcutDetails,version,modifiedTime,size,md5Checksum,sha256Checksum)",
                      "supportsAllDrives": "true", "includeItemsFromAllDrives": "true",
                      "corpora": "drive" if drive_id else "user"}
            if drive_id:
                params["driveId"] = drive_id
            if token:
                params["pageToken"] = token
            page = drive.request("GET", "drive/v3/files?" + urlencode(params))
            require(isinstance(page, dict) and isinstance(page.get("files"), list),
                    "Drive search page is incomplete")
            incomplete = page.get("incompleteSearch", False)
            require(type(incomplete) is bool, "Drive search completeness must be a boolean")
            require(incomplete is False, "Drive search is incomplete")
            # A projected omitted false value is normalized only for this
            # single corpus. No receipt is written until all pages complete.
            page = {**page, "incompleteSearch": False}
            for item in page["files"]:
                require(isinstance(item, dict), "Drive returned invalid item metadata")
                key = item.get("id")
                require(isinstance(key, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,200}", key),
                        "Drive file identity is missing")
                require(key not in seen, "Drive returned a repeated file or changed pagination")
                require(item.get("parents") == [folder] and item.get("trashed") is False,
                        "Drive file is outside the selected direct parent")
                require(isinstance(item.get("name"), str) and isinstance(item.get("mimeType"), str),
                        "Drive file metadata is incomplete")
                require(isinstance(item.get("version"), str) and item["version"].isdigit(),
                        "Drive file version is missing")
                seen.add(key)
                require(len(seen) <= MAX_ITEMS, "Selected Drive folders exceed the 2000-item limit")
            pages.append(page)
            token = page.get("nextPageToken")
            require(token is None or isinstance(token, str), "Drive returned an invalid page token")
            if not token:
                break
            require(token not in tokens, "Drive pagination token repeated")
            tokens.add(token)
        else:
            raise ValueError("Drive pagination exceeds the 100-page limit")
        folders.append({"folder_id": folder, "pages": pages})
    return {**_save(target, {"schema": "paper-studio.drive-listing.v1",
                            "project_id": scope["project_id"], "project_revision": scope["project_revision"],
                            "folders": folders}),
            "files": len(seen), "folders": len(folders)}


def add_observe_commands(subparsers):
    for command in ("observe-zotero", "observe-drive"):
        parser = subparsers.add_parser(command)
        parser.add_argument("--scope", type=Path, required=True)
        parser.add_argument("--output", type=Path, required=True)
        if command == "observe-zotero":
            parser.add_argument("--engine-scripts", type=Path, required=True)
        else:
            parser.add_argument("--connection-config", type=Path, required=True)
        parser.set_defaults(action_handler=run_cli, observer=command)


def run_cli(args):
    try:
        if args.observer == "observe-zotero":
            result = observe_zotero(args.scope, args.engine_scripts, args.output)
        else:
            result = observe_drive(args.scope, args.connection_config, args.output)
    except (StudioError, BootstrapError) as error:
        print(error.code + ": " + error.message, file=sys.stderr)
        return 1
    except ValueError as error:
        print(str(error), file=sys.stderr)
        return 1
    except (OSError, KeyError, TypeError):
        print("文献来源读取未完成。请检查指定范围、来源版本和本机连接，保留已有回执。", file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0
