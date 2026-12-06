"""Read-only research grants through the existing paper_read_files signature."""
from __future__ import annotations

import json
from pathlib import Path, PurePosixPath

from paper_studio.capabilities import admitted_tool_names, require_admitted
from paper_studio.gateway.delivery_policy import BINARY_SUFFIXES
from paper_studio.research import interface as research
from paper_studio.research.files import MAX_TEXT_BYTES
from paper_studio.security.policy import fail, sha

MAX_INPUT_BYTES = 32 * 1024 * 1024


def applies(cfg):
    """Only the loader's narrowed additional-project marker activates this route."""
    return cfg.get("_project_tool_ceiling") is True and cfg.get("research_project") is not None


def _require_grant(cfg, args):
    if not applies(cfg):
        fail("PERMISSION_DENIED", "No narrowed additional research grant is selected")
    explicit = cfg.get("admitted_tools")
    allowed = admitted_tool_names(cfg)
    if (not isinstance(explicit, list)
            or not {"paper_read_files", "research_read"} <= set(explicit)
            or not {"paper_read_files", "research_read"} <= allowed):
        fail("PERMISSION_DENIED", "This read route requires both explicitly admitted read tools")
    require_admitted(cfg, "research_read")
    scope = cfg["research_project"]
    if (not isinstance(scope, dict) or scope.get("writable_roots") or cfg.get("writable_roots")
            or Path(scope.get("root", "")) != Path(cfg["project_root"])):
        fail("PERMISSION_DENIED", "Compatibility reads require one identical read-only project root")
    if args.get("project_id") != cfg["project_id"]:
        fail("PROJECT_DENIED", "Read the selected additional project only")


def _read(cfg, **args):
    # Reuse the research reader's validation, descriptor safety and revision fence.
    return research.dispatch(cfg, "research_read", {"project_id": cfg["project_id"], **args})


def read_batch(cfg, args):
    """Preserve line-based items and budgets without claiming a Native revision."""
    _require_grant(cfg, args)
    items = args.get("items")
    budget = args.get("max_result_bytes", 262144)
    if (not isinstance(items, list) or not 1 <= len(items) <= 8
            or type(budget) is not int or not 1024 <= budget <= 262144):
        fail("INVALID_ARGUMENT", "Read one to eight files within the existing response budget")
    for item in items:
        if not isinstance(item, dict) or set(item) - {"path", "start_line", "limit", "expected_read_revision"}:
            fail("INVALID_ARGUMENT", "Use the existing line-based read item fields")
        if "expected_read_revision" in item:
            fail("REVISION_UNSUPPORTED", "Read-only research inputs have no Native numeric read_revision",
                 guidance="Use research_read with its observed filesystem expected_revision")
        if (type(item.get("start_line", 1)) is not int or item.get("start_line", 1) < 1
                or type(item.get("limit", 200)) is not int or not 1 <= item.get("limit", 200) <= 2000):
            fail("INVALID_ARGUMENT", "Use a positive start line and a limit of at most 2000 lines")
    total, results, identities = 0, [], []
    for item in items:
        path = item.get("path")
        metadata = _read(cfg, action="stat", path=path)
        if metadata.get("kind") != "file":
            fail("PATH_DENIED", "Only regular research source text files can use line-based reads")
        if PurePosixPath(path).suffix.casefold() in BINARY_SUFFIXES:
            fail("BINARY_INPUT", "This compatibility route reads source text, not binary artifacts")
        total += metadata["bytes"]
        if total > MAX_INPUT_BYTES:
            fail("INPUT_LIMIT", "Read identity batch exceeds 32 MiB; read fewer or smaller files")
        revision, offset, chunks = metadata["revision"], 0, []
        while True:
            page = _read(cfg, path=path, offset=offset, length=MAX_TEXT_BYTES,
                         expected_revision=revision)
            chunks.append(page["text"])
            following = page["next_offset"]
            if following is None:
                break
            if following <= offset:
                fail("REVISION_CONFLICT", "The research page made no progress")
            offset = following
        raw = "".join(chunks).encode("utf-8")
        if len(raw) != metadata["bytes"]:
            fail("REVISION_CONFLICT", "Research text and observed source size differ", path=path)
        lines = raw.decode("utf-8").splitlines(keepends=True)
        start = item.get("start_line", 1) - 1
        selected = lines[start:start + item.get("limit", 200)]
        text = "".join(selected)
        next_line = start + len(selected) + 1
        identity = {"path": path, "bytes": len(raw), "sha256": sha(raw),
                    "revision": revision, "revision_kind": "filesystem_identity"}
        identities.append(identity)
        results.append({"path": path, "output": {
            "text": text, "start_line": start + 1, "lines_returned": len(selected),
            "total_lines": len(lines), "next_start_line": next_line if next_line <= len(lines) else None,
            "chunk_sha256": sha(text.encode("utf-8")), "revision": revision,
            "revision_kind": "filesystem_identity", "source": "research_read", "editable": False}})
    for identity in identities:
        _read(cfg, action="stat", path=identity["path"], expected_revision=identity["revision"])
    result = {"project_id": cfg["project_id"], "source": "research_read",
              "compatibility_tool": "paper_read_files", "read_only": True,
              "items": results, "file_identities": identities,
              "guidance": "Source text is from the registered research reader at the stated filesystem revision. "
                          "No Native numeric read_revision or edit authority is issued. "
                          "Continue with next_start_line; use research_read expected_revision for a pinned byte page."}
    size = len(json.dumps(result, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    if size > budget:
        fail("OUTPUT_LIMIT", "Read result exceeds max_result_bytes; reduce item line limits", bytes=size)
    return result
