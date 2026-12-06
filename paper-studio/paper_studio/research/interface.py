"""Project-scoped research MCP contracts and host-local dispatch."""
from __future__ import annotations

import json
import os

from paper_studio.security.policy import fail

PROFILE = "research-project.v1"
READ_TOOLS = frozenset({"research_list", "research_read", "research_job_status", "research_job_artifact"})
WRITE_TOOLS = frozenset({"research_write", "research_analyze"})
TOOL_NAMES = READ_TOOLS | WRITE_TOOLS
MAX_ARGUMENT_BYTES = 60 * 1024

def contracts(base):
    path = {"type": "string", "minLength": 1, "maxLength": 1024}
    revision = {"type": "string", "minLength": 64, "maxLength": 64}
    job = {"type": "string", "maxLength": 80}
    offset = {"type": "integer", "minimum": 0}
    return [
        base("research_list", "Browse one directory of the registered research project. Use a filename glob and next_cursor for more entries. Does not traverse the whole project.", {
            "path": path, "pattern": {"type": "string", "maxLength": 128},
            "cursor": {"type": "string", "maxLength": 4096}, "limit": {"type": "integer", "minimum": 1, "maximum": 200}}, readonly=True),
        base("research_read", "Get metadata/revision for any permitted file (action=stat); read one UTF-8 page (text); or find a literal within a bounded region (find). Continue at next_offset with the same revision. Large or binary data can be analyzed locally.", {
            "action": {"type": "string", "enum": ["stat", "text", "find"]}, "path": path, "offset": offset,
            "length": {"type": "integer", "minimum": 4, "maximum": 65536}, "expected_revision": revision,
            "query": {"type": "string", "minLength": 1, "maxLength": 256}}, ["path"], readonly=True),
        base("research_write", "Create with expected_revision=absent, replace a selected small UTF-8 file, or patch [start,end) UTF-8 byte offsets at its observed revision. Only registered writable roots. Read paper_capabilities for expected_config_revision.", {
            "action": {"type": "string", "enum": ["write", "patch"]}, "path": path,
            "expected_revision": {"type": "string", "maxLength": 64}, "text": {"type": "string", "maxLength": MAX_ARGUMENT_BYTES},
            "start": offset, "end": offset}, ["path", "action", "expected_revision", "text"]),
        base("research_analyze", "Start or reuse a local csv_summary (CSV/TSV), hash, or a locally registered recipe on one research input. Use its filesystem revision; the worker computes the full SHA-256. Poll research_job_status.", {
            "operation": {"type": "string", "enum": ["csv_summary", "hash", "recipe"]},
            "path": path, "expected_revision": revision, "expected_sha256": revision,
            "request_id": {"type": "string", "minLength": 1, "maxLength": 64},
            "columns": {"type": "array", "minItems": 1, "maxItems": 32, "items": {"type": "string", "minLength": 1, "maxLength": 128}},
            "delimiter": {"type": "string", "enum": [",", "\t"]},
            "recipe": {"type": "string", "minLength": 1, "maxLength": 64}}, ["request_id", "path", "expected_revision"]),
        base("research_job_status", "Read the selected local research job state, failure or bounded verified analysis result; no file transfer.", {"job_id": job}, ["job_id"], readonly=True),
        base("research_job_artifact", "Read a completed research result or manifest-listed recipe artifact in bounded verified chunks. Follow next_offset and verify the final SHA-256. Direct file delivery must be enabled.", {
            "job_id": job, "name": path, "offset": offset,
            "limit": {"type": "integer", "minimum": 1, "maximum": 32768}}, ["job_id"], readonly=True),
    ]


def _find(cfg, path, expected_revision, offset, query):
    """Look ahead across page edges so a literal crossing the boundary is found once."""
    from paper_studio.research.files import open_file, file_revision
    if not query or "\x00" in query:
        fail("INVALID_ARGUMENT", "A nonempty UTF-8 literal is required")
    needle = query.encode("utf-8")
    scan_bytes = 256 * 1024
    with open_file(cfg, path) as (fd, info):
        revision = file_revision(info)
        if expected_revision is not None and expected_revision != revision:
            fail("REVISION_CONFLICT", "The selected research file has changed")
        if offset > info.st_size:
            fail("INVALID_ARGUMENT", "Offset exceeds the input size")
        end = min(info.st_size, offset + scan_bytes)
        buf = os.pread(fd, end - offset + len(needle) - 1, offset)
        if b"\x00" in buf:
            fail("BINARY_INPUT", "Use local analysis for binary input")
        hits = []
        pos = 0
        while len(hits) < 24:
            at = buf.find(needle, pos)
            if at < 0 or offset + at >= end:
                break
            hits.append({"offset": offset + at, "end": offset + at + len(needle)})
            pos = at + 1
        stop = offset + pos if len(hits) == 24 else end
    return {"path": path, "revision": revision, "bytes": info.st_size, "matches": hits,
            "next_offset": stop if stop < info.st_size else None}


def dispatch(cfg, name, args):
    from paper_studio.research import files, jobs
    args = dict(args)
    args.pop("project_id")
    from paper_studio.research import server_surface
    if server_surface.is_locator(args.get("path")):
        if name not in {"research_read", "research_list"}:
            fail("WRITE_DENIED", "The project server connection is read-only")
        return server_surface.research_read(cfg, name, args)
    if name == "research_list":
        return files.list_directory(cfg, **args)
    if name == "research_read":
        action = args.pop("action", "text")
        if action == "stat":
            if set(args) - {"path", "expected_revision"}:
                fail("INVALID_ARGUMENT", "stat takes a file path and an optional revision")
            metadata = files.stat_path(cfg, args["path"])
            if args.get("expected_revision", metadata["revision"]) != metadata["revision"]:
                fail("REVISION_CONFLICT", "The selected research path has changed")
            return metadata
        if action == "find":
            if "query" not in args or "length" in args:
                fail("INVALID_ARGUMENT", "find requires a literal query and uses a bounded scan window")
            return _find(cfg, args["path"], args.get("expected_revision"), args.get("offset", 0), args["query"])
        if "query" in args:
            fail("INVALID_ARGUMENT", "query belongs to action=find")
        return files.read_text(cfg, **args)
    if name == "research_write":
        action = args.pop("action")
        if action == "patch":
            if "start" not in args or "end" not in args:
                fail("INVALID_ARGUMENT", "patch requires start and end byte offsets")
            args["replacement"] = args.pop("text")
            return files.patch_text(cfg, **args)
        if "start" in args or "end" in args:
            fail("INVALID_ARGUMENT", "A byte range requires action=patch")
        return files.write_text(cfg, **args)
    if name == "research_analyze":
        return jobs.submit(cfg, **args)
    if name == "research_job_status":
        return jobs.status(cfg, **args)
    if name == "research_job_artifact":
        return jobs.artifact(cfg, **args)
    fail("TOOL_DENIED", "Unknown research tool")


def validate_request(name, args):
    size = len(json.dumps(args, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    if size > MAX_ARGUMENT_BYTES:
        fail("REQUEST_TOO_LARGE", "Research calls accept at most 60 KiB of JSON; use smaller text edits", bytes=size)
    if name in WRITE_TOOLS and "expected_config_revision" not in args:
        fail("BINDING_REVISION_REQUIRED", "Read paper_capabilities and include its config_revision")


def response(value):
    payload = json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    length = len(payload.encode("utf-8"))
    if length > 420 * 1024:
        fail("RESPONSE_TOO_LARGE", "Request a smaller file range, result chunk or directory page")
    message = payload if length <= 32 * 1024 else "Bounded research result is in structuredContent."
    return {"content": [{"type": "text", "text": message}], "structuredContent": value, "isError": False}
