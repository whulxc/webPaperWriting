"""Explicit, project-owned scopes for live read-only server queries."""
from __future__ import annotations

from copy import deepcopy
from pathlib import Path, PurePosixPath
import re

from paper_studio.security.policy import fail, no_links

SCHEMA = "paper-studio.server-read.v1"
ALIAS = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,47}")
HOST = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}")


def _invalid(message):
    fail("CONFIG_INVALID", message)


def _remote_path(value):
    if not isinstance(value, str) or len(value) > 2048 or any(ord(c) < 32 for c in value):
        _invalid("Server roots require canonical absolute POSIX paths")
    path = PurePosixPath(value)
    if (not path.is_absolute() or value.startswith("//") or path.as_posix() != value or len(path.parts) < 3
            or ".." in path.parts or "\\" in value):
        _invalid("Server roots require canonical absolute project paths")
    return value


def _exclusions(value):
    if (not isinstance(value, list) or len(value) > 128
            or any(not isinstance(item, str) for item in value) or len(value) != len(set(value))):
        _invalid("Server exclusions must be a bounded unique list")
    for item in value:
        if (not isinstance(item, str) or not item or len(item) > 1024
                or any(ord(c) < 32 for c in item) or "\\" in item
                or item.startswith("/") or ".." in PurePosixPath(item).parts
                or PurePosixPath(item).as_posix() != item):
            _invalid("Server exclusions must use project-relative paths or globs")
    return list(value)


def validate(value, project_id):
    """Return a detached binding. Missing configuration remains disabled."""
    if value is None:
        return None
    required = {"schema", "project_id", "ssh_host", "roots", "scheduler"}
    optional = {"ssh_config", "control_root", "min_interval_seconds", "timeout_seconds"}
    if not isinstance(value, dict) or not required <= value.keys() or value.keys() - required - optional:
        _invalid("Server read binding has missing or unsupported fields")
    if value["schema"] != SCHEMA or value["project_id"] != project_id:
        _invalid("Server read binding must match this project")
    if not isinstance(value["ssh_host"], str) or HOST.fullmatch(value["ssh_host"]) is None:
        _invalid("Server read binding requires one registered SSH host alias")
    if value["scheduler"] not in ("slurm", "none"):
        _invalid("Unsupported read-only server scheduler")
    roots = value["roots"]
    if not isinstance(roots, dict) or not 1 <= len(roots) <= 16:
        _invalid("Server read binding requires bounded project roots")
    checked = {}
    for alias, root in roots.items():
        if not isinstance(alias, str) or ALIAS.fullmatch(alias) is None:
            _invalid("Server root alias is invalid")
        if not isinstance(root, dict) or set(root) != {"path", "exclude"}:
            _invalid("Server roots need an explicit path and exclusion list")
        checked[alias] = {"path": _remote_path(root["path"]), "exclude": _exclusions(root["exclude"])}
    result = {**deepcopy(value), "roots": checked}
    for key in ("ssh_config", "control_root"):
        if key in result:
            if not isinstance(result[key], str) or any(ord(c) < 32 for c in result[key]):
                _invalid("Server transport paths must be absolute local paths")
            result[key] = str(no_links(Path(result[key])))
    for key, default, minimum, maximum in (("min_interval_seconds", 0, 0, 300),
                                           ("timeout_seconds", 30, 5, 60)):
        number = result.get(key, default)
        if type(number) is not int or not minimum <= number <= maximum:
            _invalid("Server transport limits must be bounded integers")
        result[key] = number
    return result


def worker_binding(binding):
    return {"roots": deepcopy(binding["roots"]), "scheduler": binding["scheduler"]}


def describe(cfg):
    binding = validate(cfg.get("server_read"), cfg["project_id"])
    if binding is None:
        return {"enabled": False}
    return {"enabled": True, "schema": SCHEMA, "project_id": cfg["project_id"],
            "roots": deepcopy(binding["roots"]), "scheduler": binding["scheduler"],
            "access": "read_only", "live": True,
            "path_format": "@server/<operation>/<root-alias>/<project-relative-path>",
            "job_paths": ["@server/jobs", "@server/job/<job-id>"],
            "tool": "paper_read_files",
            "operations": ["list", "stat", "text", "tail", "bytes", "jobs", "job"],
            "job_ownership": "Registered project paths or a verified project submission receipt",
            "authorization": "explicit_project_server_binding"}


def validate_request(request, binding):
    """Reject transport and command fields before opening any connection."""
    fields = {"op", "root", "path", "offset", "limit", "expected_revision", "job_id", "pattern"}
    if not isinstance(request, dict) or not request.keys() <= fields:
        fail("INVALID_ARGUMENT", "Unsupported server query fields")
    if request.get("op") not in {"list", "stat", "text", "tail", "bytes", "jobs", "job"}:
        fail("INVALID_ARGUMENT", "Unsupported read-only server operation")
    result = deepcopy(request)
    if "root" in result and (not isinstance(result["root"], str) or result["root"] not in binding["roots"]):
        fail("PATH_DENIED", "Server root is not registered for this project")
    if "path" in result:
        value = result["path"]
        if (not isinstance(value, str) or not value or len(value) > 1024
                or any(ord(c) < 32 for c in value) or "\\" in value
                or PurePosixPath(value).is_absolute() or ".." in PurePosixPath(value).parts
                or PurePosixPath(value).as_posix() != value):
            fail("PATH_DENIED", "A canonical project-relative server path is required")
    if result["op"] not in {"jobs", "job"} and ("root" not in result or "path" not in result):
        fail("INVALID_ARGUMENT", "Server file reads require a registered root and relative path")
    for field, maximum in (("offset", 2 ** 63 - 1), ("limit", 65536)):
        if field in result and (type(result[field]) is not int or not 0 <= result[field] <= maximum):
            fail("INVALID_ARGUMENT", "Server read ranges must be bounded integers")
    if "expected_revision" in result and (not isinstance(result["expected_revision"], str)
            or re.fullmatch(r"[0-9a-f]{64}", result["expected_revision"]) is None):
        fail("INVALID_ARGUMENT", "Server revision must be a SHA-256 identity")
    if "job_id" in result and (not isinstance(result["job_id"], str)
            or re.fullmatch(r"[1-9][0-9]{0,17}(?:_[0-9]{1,8})?", result["job_id"]) is None):
        fail("INVALID_ARGUMENT", "Server job ID must be numeric")
    if "pattern" in result and (not isinstance(result["pattern"], str)
            or len(result["pattern"]) > 128 or any(ord(c) < 32 for c in result["pattern"])):
        fail("INVALID_ARGUMENT", "Server filename pattern is invalid")
    return result
