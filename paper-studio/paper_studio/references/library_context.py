"""Bounded, project-local knowledge navigation for ordinary paper context reads."""
from __future__ import annotations

import json
from pathlib import Path, PurePosixPath
import re

from paper_studio.binding.lifecycle import describe_binding
from paper_studio.security.policy import StudioError, path_for, relpath, safe_read, sha
from paper_studio.references.corpus import canonical

CURRENT_SCHEMA = "paper-studio.literature-library-current.v1"
MANIFEST_SCHEMA = "paper-studio.literature-library-manifest.v1"
MEMBERS = {"START_HERE.md": "entry", "cards.jsonl": "cards", "catalog.json": "catalog", "GAPS.md": "gaps"}
VERSION = re.compile(r"v-[a-f0-9]{24}")
SHA = re.compile(r"[a-f0-9]{64}")
MAX_PART = 8 * 1024 * 1024
MAX_TOTAL = 16 * 1024 * 1024


class ContextError(ValueError):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


def _require(condition, code):
    if not condition:
        raise ContextError(code)


def _json(cfg, path, limit=65536):
    path_for(cfg, path)
    value = json.loads(safe_read(cfg["project_root"], path, limit))
    _require(isinstance(value, dict), "PROJECT_LITERATURE_INVALID")
    return value


def _contract(cfg):
    raw = safe_read(cfg["project_root"], "PROJECT.yaml", 256 * 1024)
    try:
        value = json.loads(raw)
    except ValueError:
        import yaml
        value = yaml.safe_load(raw)
    _require(isinstance(value, dict), "PROJECT_LITERATURE_CONTRACT_INVALID")
    return value


def _relative(value):
    return relpath(value).as_posix()


def _candidates(cfg, contract):
    logical = contract.get("logical_paths", {})
    _require(isinstance(logical, dict), "PROJECT_LITERATURE_CONTRACT_INVALID")
    references = _relative(logical.get("references", "references"))
    reviews = _relative(logical.get("reviews", "reviews"))
    configured = contract.get("readonly_scopes", []) + contract.get("writable_scopes", [])
    if not any(key in contract for key in ("readonly_scopes", "writable_scopes")):
        configured = cfg.get("readonly_roots", []) + cfg.get("writable_roots", [])
    _require(isinstance(configured, list), "PROJECT_LITERATURE_CONTRACT_INVALID")
    allowed = [PurePosixPath(_relative(path)) for path in configured]
    candidates = []
    for prefix in (references + "/knowledge", reviews + "/literature-knowledge"):
        if (not any(PurePosixPath(prefix).is_relative_to(root) for root in allowed)
                or prefix in candidates):
            continue
        current = prefix + "/CURRENT.json"
        if path_for(cfg, current).is_file():
            candidates.append(prefix)
    return candidates, reviews


def _check_marker(cfg, contract, reviews):
    for marker in (".paper-literature.json", reviews + "/.paper-literature.json"):
        if not path_for(cfg, marker).is_file():
            continue
        value = _json(cfg, marker)
        _require(value.get("schema") == "paper-studio.project-literature.v1"
                 and value.get("project_id") == cfg["project_id"], "PROJECT_LITERATURE_BINDING_MISMATCH")
        original = value.get("project_root")
        if original is not None:
            expected = {str(Path(cfg["project_root"]))}
            if contract.get("original_project_root"):
                expected.add(contract["original_project_root"])
            _require(original in expected, "PROJECT_LITERATURE_BINDING_MISMATCH")
        # The private state_root in this marker is intentionally never opened.


def summary(cfg):
    """Return only checked paths inside the selected PaperWriting, with no private state."""
    if describe_binding(cfg)["state"] == "unbound":
        return {"status": "unavailable", "error_code": "PROJECT_UNBOUND"}
    try:
        if not path_for(cfg, "PROJECT.yaml").is_file():
            return None
        contract = _contract(cfg)
        candidates, reviews = _candidates(cfg, contract)
        if not candidates:
            return None
        _require(contract.get("schema") == "paper-editor.project.v1"
                 and contract.get("project_id") == cfg["project_id"],
                 "PROJECT_LITERATURE_CONTRACT_MISMATCH")
        if contract.get("paper_writing_root"):
            _require(contract["paper_writing_root"] == str(Path(cfg["project_root"])),
                     "PROJECT_LITERATURE_CONTRACT_MISMATCH")
        _check_marker(cfg, contract, reviews)
        _require(len(candidates) == 1, "PROJECT_LITERATURE_AMBIGUOUS")
        prefix = candidates[0]
        current_path = prefix + "/CURRENT.json"
        pointer_raw = safe_read(cfg["project_root"], current_path, 65536)
        pointer = json.loads(pointer_raw)
        _require(isinstance(pointer, dict) and pointer.get("schema") == CURRENT_SCHEMA
                 and pointer.get("project_id") == cfg["project_id"]
                 and isinstance(pointer.get("version"), str) and VERSION.fullmatch(pointer["version"])
                 and isinstance(pointer.get("manifest_sha256"), str) and SHA.fullmatch(pointer["manifest_sha256"]),
                 "PROJECT_LITERATURE_CURRENT_INVALID")
        version_root = prefix + "/versions/" + pointer["version"]
        manifest_path = version_root + "/manifest.json"
        manifest_raw = safe_read(cfg["project_root"], manifest_path, 65536)
        _require(sha(manifest_raw) == pointer["manifest_sha256"], "PROJECT_LITERATURE_MANIFEST_CHANGED")
        manifest = json.loads(manifest_raw)
        _require(isinstance(manifest, dict) and manifest.get("schema") == MANIFEST_SCHEMA
                 and manifest.get("project_id") == cfg["project_id"] and manifest.get("version") == pointer["version"],
                 "PROJECT_LITERATURE_MANIFEST_INVALID")
        records = manifest.get("files")
        _require(isinstance(records, list) and len(records) == len(MEMBERS),
                 "PROJECT_LITERATURE_MANIFEST_INVALID")
        mapped = {}
        total = 0
        for record in records:
            _require(isinstance(record, dict) and set(record) == {"path", "bytes", "sha256"}
                     and record["path"] in MEMBERS and record["path"] not in mapped
                     and type(record["bytes"]) is int and 0 <= record["bytes"] <= MAX_PART
                     and isinstance(record["sha256"], str) and SHA.fullmatch(record["sha256"]),
                     "PROJECT_LITERATURE_MEMBER_INVALID")
            total += record["bytes"]
            _require(total <= MAX_TOTAL, "PROJECT_LITERATURE_INPUT_LIMIT")
            path = version_root + "/" + record["path"]
            path_for(cfg, path)
            raw = safe_read(cfg["project_root"], path, MAX_PART)
            _require(len(raw) == record["bytes"] and sha(raw) == record["sha256"],
                     "PROJECT_LITERATURE_MEMBER_CHANGED")
            mapped[record["path"]] = {"path": path, "bytes": len(raw), "sha256": record["sha256"]}
            if record["path"] == "catalog.json":
                catalog = json.loads(raw)
                _require(isinstance(catalog, dict) and catalog.get("schema") == "paper-studio.literature-library.v1"
                         and catalog.get("project_id") == cfg["project_id"], "PROJECT_LITERATURE_CATALOG_MISMATCH")
        content = sha(canonical({"project_id": cfg["project_id"], "files": records}))
        _require(manifest.get("content_sha256") == content and pointer["version"] == "v-" + content[:24],
                 "PROJECT_LITERATURE_CONTENT_MISMATCH")
        _require(safe_read(cfg["project_root"], current_path, 65536) == pointer_raw,
                 "PROJECT_LITERATURE_CHANGED_DURING_READ")
        return {"status": "ready", "project_id": cfg["project_id"], "version": pointer["version"],
                "current_path": current_path,
                "manifest": {"path": manifest_path, "sha256": pointer["manifest_sha256"]},
                **{role: mapped[name] for name, role in MEMBERS.items()},
                "guidance": "科研方法、实验设计、论点和相关工作问题，先按当前版本的目录与知识卡查找。"
                            "援引关键数值、适用条件或有争议的结论时，沿卡片出处核原文页。"
                            "资料不足时记录缺口，交本项目 Codex 追加检索后继续。"}
    except (ContextError, StudioError, OSError, ValueError, TypeError, KeyError, ImportError, RecursionError) as error:
        return {"status": "unavailable", "error_code": getattr(error, "code", "PROJECT_LITERATURE_INVALID"),
                "guidance": "当前项目知识入口未完成校验，保留现有稿件和材料，向本项目 Codex 核对知识库版本。"}


def attach(cfg, context):
    information = summary(cfg)
    return context if information is None else {**context, "project_literature": information}
