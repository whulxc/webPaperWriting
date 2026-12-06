"""Validate a project's long-chain CURRENT pointer and exact protocol bytes offline."""
from __future__ import annotations

import argparse
from datetime import date
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import sys
from urllib.parse import urlsplit


class LongchainError(ValueError):
    """The current pointer or the selected protocol cannot be verified."""


def _object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise LongchainError("Duplicate CURRENT key: " + key)
        result[key] = value
    return result


def _reject_constant(value):
    raise LongchainError("Nonfinite JSON value: " + value)


def _text(value, field):
    if not isinstance(value, str) or not value.strip():
        raise LongchainError(field + " must be a nonempty string")
    return value


def _sha256(value, field):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value):
        raise LongchainError(field + " must be a lowercase SHA-256 digest")
    return value


def _reference(value, field):
    value = _text(value, field)
    url = urlsplit(value)
    if url.scheme or url.netloc:
        if url.scheme != "https" or not url.netloc or url.username or url.password:
            raise LongchainError(field + " must be an HTTPS link or project-relative path")
        return "https"
    path = PurePosixPath(value)
    if path.is_absolute() or "\\" in value or ".." in path.parts or not path.parts:
        raise LongchainError(field + " escapes the project directory")
    return "relative"


def _file(root, relative, field):
    if _reference(relative, field) != "relative":
        raise LongchainError(field + " needs a downloaded project-relative file")
    path = root / relative
    resolved = path.resolve(strict=True)
    if not resolved.is_relative_to(root):
        raise LongchainError(field + " escapes the project directory")
    cursor = root
    for part in PurePosixPath(relative).parts:
        cursor = cursor / part
        if cursor.is_symlink():
            raise LongchainError(field + " must not use a symbolic link")
    if not resolved.is_file():
        raise LongchainError(field + " must be an ordinary file")
    return resolved


def validate(root, project_id, *, protocol_file=None,
             expected_current_sha256=None, include_protocol=False):
    """Read CURRENT and the complete protocol, preserving unknown CURRENT fields."""
    root = Path(root)
    if not root.is_absolute():
        raise LongchainError("root must be an absolute project directory")
    root = root.resolve(strict=True)
    if not root.is_dir():
        raise LongchainError("root must be a directory")
    _text(project_id, "project_id")
    current_file = _file(root, "CURRENT.json", "CURRENT.json")
    current_bytes = current_file.read_bytes()
    current_sha = hashlib.sha256(current_bytes).hexdigest()
    if expected_current_sha256 is not None:
        _sha256(expected_current_sha256, "expected_current_sha256")
        if current_sha != expected_current_sha256:
            raise LongchainError("CURRENT changed from the expected revision")
    current = json.loads(
        current_bytes.decode("utf-8"), object_pairs_hook=_object,
        parse_constant=_reject_constant,
    )
    if not isinstance(current, dict):
        raise LongchainError("CURRENT must be a JSON object")
    if current.get("schema") != "research.longchain.current.v1":
        raise LongchainError("Unsupported CURRENT schema")
    if current.get("project_id") != project_id:
        raise LongchainError("CURRENT belongs to a different project")
    for field in ("project_name", "status", "current_phase", "updated_date"):
        _text(current.get(field), field)
    try:
        date.fromisoformat(current["updated_date"])
    except ValueError as error:
        raise LongchainError("updated_date must be an ISO calendar date") from error
    version = current.get("protocol_version")
    if not isinstance(version, str) or not re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+", version):
        raise LongchainError("protocol_version must have the form v1.0.0")
    expected_protocol_sha = _sha256(current.get("protocol_sha256"), "protocol_sha256")
    kind = _reference(current.get("protocol_file"), "protocol_file")
    for field in ("handoff_file", "changelog_file"):
        _reference(current.get(field), field)
    if protocol_file is None and kind == "https":
        raise LongchainError("Download the original protocol bytes into this project and pass --protocol-file")
    local_reference = protocol_file if protocol_file is not None else current["protocol_file"]
    selected = _file(root, local_reference, "local protocol_file")
    protocol_bytes = selected.read_bytes()
    actual_sha = hashlib.sha256(protocol_bytes).hexdigest()
    if actual_sha != expected_protocol_sha:
        raise LongchainError("Protocol SHA-256 mismatch")
    protocol_text = protocol_bytes.decode("utf-8")
    if current_file.read_bytes() != current_bytes:
        raise LongchainError("CURRENT changed during validation; read the new pointer")
    result = {
        "ok": True,
        "validated_scope": "CURRENT.json and the complete UTF-8 protocol bytes",
        "current_sha256": current_sha,
        "protocol_sha256": actual_sha,
        "protocol_utf8_bytes": len(protocol_bytes),
        "local_protocol_file": selected.relative_to(root).as_posix(),
        "current": current,
    }
    if include_protocol:
        result["protocol_text"] = protocol_text
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, help="Absolute project long-chain directory")
    parser.add_argument("--project-id", required=True, help="Expected project identity")
    parser.add_argument("--protocol-file", help="Downloaded protocol path relative to root")
    parser.add_argument("--expected-current-sha256", help="Previously observed CURRENT SHA-256")
    parser.add_argument("--include-protocol", action="store_true", help="Return the complete verified protocol text")
    args = parser.parse_args(argv)
    try:
        result = validate(
            args.root, args.project_id, protocol_file=args.protocol_file,
            expected_current_sha256=args.expected_current_sha256,
            include_protocol=args.include_protocol,
        )
    except (OSError, ValueError) as error:
        print(json.dumps({"ok": False, "error": str(error)}, ensure_ascii=False), file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
