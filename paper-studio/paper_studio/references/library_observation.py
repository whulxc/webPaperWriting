"""Bind one fresh Codex Drive connector listing to its project refresh request."""
from datetime import datetime, timezone
import json
from pathlib import Path
import time
import uuid

from paper_studio.bootstrap.workspace import _atomic, _json, _read, no_links
from paper_studio.references.corpus import canonical, drive_rows, require


def request_listing(binding):
    scope = binding["scope"]
    nonce = uuid.uuid4().hex
    value = {"schema": "paper-studio.connector-observation-request.v1", "project_id": scope["project_id"],
             "folders": scope["drive_folder_ids"], "nonce": nonce, "issued_at": time.time()}
    private = no_links(Path(binding["state_root"]) / "drive-observations")
    private.mkdir(parents=True, exist_ok=True, mode=0o700)
    _atomic(private / "pending.json", canonical(value) + b"\n")
    return {**value, "status": "drive_observation_required",
            "next_action": "用本账号 Drive 连接按文件夹 ID 核元数据并遍历所有直接子项，用 --drive-listing 交回本轮结果。",
            "file_fields": "id,name,mimeType,parents,trashed,version,modifiedTime,size,sha256Checksum,md5Checksum",
            "receipt_schema": "paper-studio.connector-observation.v1"}


def read_listing(binding, path):
    scope = binding["scope"]
    private = no_links(Path(binding["state_root"]) / "drive-observations")
    pending = private / "pending.json"
    require(pending.is_file(), "请先用当前工程的 sync 或 ask 取得本轮 Drive 读取请求。")
    expected = _json(pending)
    receipt = json.loads(_read(path, 16 * 1024 * 1024))
    require(receipt.get("schema") == "paper-studio.connector-observation.v1"
            and receipt.get("nonce") == expected["nonce"] and receipt.get("project_id") == scope["project_id"]
            and expected["folders"] == scope["drive_folder_ids"]
            and 0 <= time.time() - expected["issued_at"] <= 1800, "Drive 回执须来自本工程本轮的目录读取。")
    stamp = datetime.fromisoformat(receipt["observed_at"].replace("Z", "+00:00"))
    require(stamp.tzinfo is not None and expected["issued_at"] - 5 <= stamp.timestamp() <= time.time() + 60,
            "Drive 读取时间与本轮请求不符。")
    folders = []
    for observed in receipt["folders"]:
        folder = observed["metadata"]
        require(folder["id"] in expected["folders"] and folder["mimeType"] == "application/vnd.google-apps.folder"
                and folder.get("trashed") is False, "Drive 回执中的文件夹身份不符。")
        folders.append({"folder_id": folder["id"], "pages": observed["pages"]})
    require(sorted(f["folder_id"] for f in folders) == sorted(expected["folders"]), "缺少已绑定的文件夹或目录重复。")
    listing = {"schema": "paper-studio.drive-listing.v1", "project_id": scope["project_id"],
               "project_revision": scope["project_revision"], "folders": folders}
    rows = drive_rows(listing, scope)
    for parent, item in rows.values():
        require(item.get("parents") == [parent] and item.get("trashed") is False, "Drive 子项归属未核实。")
    _atomic(private / "last-observed.json", canonical({"nonce": expected["nonce"], "observed_at": stamp.astimezone(timezone.utc).isoformat(),
            "project_id": scope["project_id"], "folders": expected["folders"], "items": len(rows)}) + b"\n")
    pending.unlink()
    return listing
