"""Remote project reads through the existing Chat file tool."""
from __future__ import annotations

import json
import re
from pathlib import PurePosixPath
from urllib.parse import parse_qsl, unquote

from paper_studio.gateway import delivery_policy
from paper_studio.research import server_binding, server_transport
from paper_studio.security.policy import fail


def is_locator(path):
    return isinstance(path, str) and (path == "@server" or path.startswith("@server/"))


def discovery(cfg):
    grant = server_binding.describe(cfg)
    if not grant["enabled"]:
        return grant
    return {**grant, "tool": "paper_read_files",
            "examples": ["@server", "@server/jobs",
                         "@server/list/" + next(iter(grant["roots"])),
                         "@server/tail/<root>/<relative-log>?limit=8192",
                         "@server/job/<id>/<root>/<relative-submission.json>"],
            "paging": "Use ?offset=<next_offset>&revision=<revision> for the next file or directory page. Text, tail and bytes limits use bytes; list and jobs limits count entries.",
            "freshness": "A binding describes access. Each successful remote read includes its own observed_at."}


def _bad(message):
    fail("INVALID_ARGUMENT", message)


def parse(locator):
    if not is_locator(locator) or len(locator) > 4096:
        _bad("Use a bounded @server project locator")
    if locator == "@server":
        return None
    raw_path, _, query = locator[len("@server/"):].partition("?")
    if "#" in locator or re.search(r"%(?![0-9a-fA-F]{2})", locator):
        _bad("Percent-encode reserved characters in server filenames")
    parts = []
    for value in raw_path.split("/"):
        try:
            component = unquote(value, errors="strict")
        except UnicodeDecodeError:
            _bad("Use UTF-8 path components")
        if component in {"", ".", ".."} or any(ord(c) < 32 or ord(c) == 127 or c in "/\\" for c in component):
            fail("PATH_DENIED", "Use canonical components under a registered server root")
        parts.append(component)
    op, *rest = parts
    req = {"op": op}
    if op == "jobs" and not rest:
        options = {"offset", "limit"}
    elif op == "job" and (len(rest) == 1 or len(rest) >= 3):
        req["job_id"] = rest[0]
        if len(rest) > 1:
            req.update(root=rest[1], path="/".join(rest[2:]))
        options = set()
    elif op in {"list", "stat", "text", "tail", "bytes"} and rest:
        if len(rest) == 1 and op not in {"list", "stat"}:
            _bad("Select a project file below the root alias")
        req.update(root=rest[0], path="/".join(rest[1:]) or ".")
        options = {"revision"}
        if op != "stat":
            options.add("limit")
        if op in {"list", "text", "bytes"}:
            options.add("offset")
        if op == "list":
            options.add("pattern")
    else:
        _bad("Read @server for the project's supported file and scheduler locators")
    try:
        pairs = parse_qsl(query, strict_parsing=True, keep_blank_values=True, errors="strict", max_num_fields=4)
    except (ValueError, UnicodeError):
        _bad("Invalid server page options")
    for key, value in pairs:
        if key not in options or not value:
            _bad("Unknown, empty or repeated server page option")
        options.remove(key)
        if key in {"limit", "offset"}:
            if not re.fullmatch(r"[0-9]{1,19}", value):
                _bad("Use unsigned decimal page offsets and limits")
            req[key] = int(value)
        else:
            req["expected_revision" if key == "revision" else key] = value
    return req


def _check_delivery(cfg, req):
    if not delivery_policy.restricted(cfg):
        return
    if req["op"] == "bytes" or (req["op"] in {"text", "tail"} and
            PurePosixPath(req["path"]).suffix.lower() in delivery_policy.BINARY_SUFFIXES):
        delivery_policy.blocked("project_server_file")


def _run(cfg, request):
    if request is None:
        return discovery(cfg)
    if not cfg.get("server_read"):
        fail("SERVER_NOT_CONFIGURED", "This project has no registered server roots")
    _check_delivery(cfg, request)
    return server_transport.query(cfg, request)


def _item(cfg, item):
    request = parse(item["path"])
    if "expected_read_revision" in item or "start_line" in item:
        _bad("For @server reads use ?offset=<next_offset>&revision=<revision>; revisions identify server pages")
    if "limit" in item and request is not None:
        if request["op"] not in {"list", "jobs", "text", "tail", "bytes"} or "limit" in request:
            _bad("Supply one limit for a paginated read")
        request["limit"] = item["limit"]
    return {"path": item["path"], "output": _run(cfg, request)}


def read_batch(cfg, args, native_read):
    # Keep ordinary files on their original Native path, including identity checks.
    selected = args["items"]
    local = [item for item in selected if not is_locator(item["path"])]
    native = native_read({**args, "items": local}) if local else {}
    existing = iter(native.get("native_result", {}).get("items", []))
    items = [_item(cfg, item) if is_locator(item["path"]) else next(existing) for item in selected]
    result = {"project_id": cfg["project_id"], "file_identities": native.get("file_identities", []),
              "native_result": {**native.get("native_result", {}), "items": items}}
    if "guidance" in native:
        result["guidance"] = native["guidance"]
    size = len(json.dumps(result, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    if size > args.get("max_result_bytes", 262144):
        fail("RESULT_TOO_LARGE", "Read fewer server items or request a smaller ?limit= page", response_bytes=size)
    return result


def research_read(cfg, name, args):
    request = parse(args["path"])
    if request is None:
        return discovery(cfg)
    if name == "research_list":
        if request["op"] != "list" or "cursor" in args:
            _bad("Use @server/list/<root>/<path> and ?offset=<next_offset> for server directory pages")
        additions = {k: args[k] for k in ("limit", "pattern") if k in args}
    else:
        if args.get("action") == "find" or "query" in args:
            _bad("Read a bounded server text page to inspect its contents")
        if args.get("action") == "stat" and request["op"] != "stat":
            _bad("Use @server/stat/<root>/<relative-path> for server file metadata")
        additions = {out: args[k] for k, out in (("length", "limit"), ("offset", "offset"),
                     ("expected_revision", "expected_revision")) if k in args}
    if request.keys() & additions.keys():
        _bad("Supply each server paging option once")
    return _run(cfg, {**request, **additions})
