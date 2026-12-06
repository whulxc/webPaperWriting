"""Project-bound scientific artifact import and export through Drive Desktop.

This module transfers data. It never executes imported plotting sources and never
uses Publisher OAuth. Exact DriveFS IDs bind the signed-in mount to the configured
project. A cloud link is accompanied by a pending remote-byte-verification state.
"""
from __future__ import annotations

import contextlib
import ctypes
import errno
import io
import json
import os
import stat
from pathlib import Path, PurePosixPath
import time
import zipfile
from xml.etree import ElementTree

from paper_studio.drive import desktop_artifact_native as native
from paper_studio.drive.desktop_delivery import desktop_config
from paper_studio.security.policy import (
    StudioError, atomic_json, encoded, fail, locked, no_links, path_for, relpath,
    safe_read, sha,
)

SCHEMA = "paper-studio.desktop-artifact-transfer.v1"
EXTENSIONS = frozenset({".pptx", ".pdf", ".png", ".svg", ".csv", ".json", ".py", ".tex", ".zip", ".md", ".txt"})
FIELDS = frozenset({"action", "path", "expected_sha256", "file_id", "destination", "version",
                    "filename", "build_id", "project_id", "expected_config_revision"})


def _directory_write_scope(cfg, relative):
    """Distinguish existing scoped directories from exact file authorizations."""
    project_root = cfg.get("project_root")
    if project_root is None:
        return not bool(relative.suffix)
    location = Path(project_root).joinpath(*relative.parts)
    try:
        no_links(location)
        information = location.lstat()
    except FileNotFoundError:
        # A not-yet-created path with a file-like suffix supplies no evidence
        # that the grant describes a directory.
        return not bool(relative.suffix)
    except (OSError, StudioError):
        return False
    return stat.S_ISDIR(information.st_mode)


def candidate_directories(cfg):
    """Return configured figure/review prefixes that can hold explicit candidates."""
    figure = cfg.get("execution_policy", {}).get("figure_root")
    configured = relpath(figure) if figure else None
    candidates = []
    for value in cfg.get("writable_roots", []):
        root = relpath(value)
        if not _directory_write_scope(cfg, root):
            continue
        if root.parts[0] in {"figures", "reviews", "candidates"}:
            candidates.append(root.as_posix())
        if configured is not None:
            if configured.is_relative_to(root):
                candidates.append(configured.as_posix())
            elif root.is_relative_to(configured):
                candidates.append(root.as_posix())
    return sorted(set(candidates))


def configured_candidate_directories(cfg):
    """Resolve the registered legacy web_candidates root against writable scopes."""
    figure = cfg.get("execution_policy", {}).get("figure_root")
    if not figure or relpath(figure).name != "web_candidates":
        return []
    configured = relpath(figure)
    readonly = [relpath(value) for value in cfg.get("readonly_roots", [])]
    return [
        value for value in candidate_directories(cfg)
        if relpath(value).is_relative_to(configured)
        and not any(relpath(value).is_relative_to(root) for root in readonly)
    ]


def _candidate(cfg, path):
    parsed = relpath(path)
    roots = candidate_directories(cfg)
    dedicated = configured_candidate_directories(cfg)
    explicit = ("candidates" in parsed.parts[:-1]
                and any(parsed.is_relative_to(root) for root in roots))
    configured = any(parsed.is_relative_to(root) and parsed != PurePosixPath(root)
                     for root in dedicated)
    if not explicit and not configured:
        fail("WRITE_DENIED", "Artifact transfers require an explicit candidates directory or the registered dedicated candidate scope",
             candidate_prefixes=roots, configured_candidate_directories=dedicated)
    return path_for(cfg, path, True)


def _validate_data(path, data):
    suffix = PurePosixPath(path).suffix.lower()
    if suffix not in EXTENSIONS:
        fail("ARTIFACT_TYPE_DENIED", "This scientific artifact suffix is not admitted",
             allowed_suffixes=sorted(EXTENSIONS))
    if not isinstance(data, bytes) or not 1 <= len(data) <= native.MAX_BYTES:
        fail("INPUT_LIMIT", "Scientific artifacts must contain 1 byte to 64 MiB")
    if suffix == ".pdf" and not data.startswith(b"%PDF-"):
        fail("ARTIFACT_TYPE_MISMATCH", "The PDF signature is missing")
    if suffix == ".png" and not data.startswith(b"\x89PNG\r\n\x1a\n"):
        fail("ARTIFACT_TYPE_MISMATCH", "The PNG signature is missing")
    if suffix == ".pptx":
        from paper_studio.pptx.document import _unzip, _validate_parts
        documents = {}
        try:
            budget = {"entries": 0, "expanded": 0, "xml_nodes": 0}
            parts = _unzip(data, budget)
            documents, _, _ = _validate_parts(parts, budget)
        except (ValueError, TypeError, KeyError) as error:
            fail("ARTIFACT_TYPE_MISMATCH", "The native PowerPoint package failed the existing Office safety validator",
                 reason=str(error))
        finally:
            for document in documents.values():
                document.unlink()
    if suffix == ".zip":
        # A source archive is copied as inert bytes and is never extracted.
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                if len(archive.infolist()) > 20000:
                    fail("INPUT_LIMIT", "An artifact archive has too many members")
        except (zipfile.BadZipFile, ValueError):
            fail("ARTIFACT_TYPE_MISMATCH", "The ZIP artifact is invalid")
    if suffix in {".svg", ".csv", ".json", ".py", ".tex", ".md", ".txt"}:
        try:
            text = data.decode("utf-8-sig")
            if "\x00" in text:
                raise ValueError("NUL in source")
            if suffix == ".json":
                json.loads(text)
            if suffix == ".svg":
                from paper_studio.figures.worker import validate_svg_bytes
                validate_svg_bytes(data)
        except (UnicodeError, ValueError, ElementTree.ParseError):
            fail("ARTIFACT_TYPE_MISMATCH", "The declared UTF-8 scientific artifact is malformed")


def _atomic_candidate(cfg, destination, data):
    """Publish complete bytes with no replacement under pinned local parents."""
    path = _candidate(cfg, destination)
    if path.exists():
        prior = safe_read(cfg["project_root"], destination, native.MAX_BYTES)
        if prior != data:
            fail("REVISION_CONFLICT", "The candidate already contains different bytes", path=destination)
        return True
    root = no_links(Path(cfg["project_root"]))
    parts = relpath(destination).parts
    handles = []
    temporary = None
    try:
        fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        handles.append(fd)
        for name in parts[:-1]:
            try:
                os.mkdir(name, mode=0o755, dir_fd=fd)
            except FileExistsError:
                pass
            fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            handles.append(fd)
        temporary = ".artifact-transfer-" + os.urandom(12).hex() + ".tmp"
        output = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644, dir_fd=fd)
        try:
            view = memoryview(data)
            while view:
                view = view[os.write(output, view):]
            os.fsync(output)
        finally:
            os.close(output)
        rename = getattr(ctypes.CDLL(None, use_errno=True), "renameat2", None)
        published = False
        if rename is not None:
            if rename(fd, os.fsencode(temporary), fd, os.fsencode(parts[-1]), 1) == 0:
                published = True
            else:
                code = ctypes.get_errno()
                if code == errno.EEXIST:
                    fail("REVISION_CONFLICT", "The candidate was concurrently created")
                if code not in {errno.EINVAL, errno.ENOSYS, errno.ENOTSUP, errno.EOPNOTSUPP}:
                    raise OSError(code, os.strerror(code))
        if not published:
            try:
                os.link(temporary, parts[-1], src_dir_fd=fd, dst_dir_fd=fd, follow_symlinks=False)
            except FileExistsError:
                fail("REVISION_CONFLICT", "The candidate was concurrently created")
            except OSError:
                fail("ATOMIC_COPY_UNSUPPORTED", "The candidate filesystem cannot publish a complete file without replacement")
        with contextlib.suppress(OSError):
            os.fsync(fd)
    except OSError as error:
        fail("PATH_DENIED", "The candidate could not be created through pinned project directories",
             errno=error.errno)
    finally:
        if temporary is not None and handles:
            with contextlib.suppress(FileNotFoundError):
                os.unlink(temporary, dir_fd=handles[-1])
        for handle in reversed(handles):
            os.close(handle)
    if safe_read(cfg["project_root"], destination, native.MAX_BYTES) != data:
        fail("ARTIFACT_TAMPERED", "The published candidate failed its complete byte readback")
    return False


def _base(cfg, args):
    if not isinstance(args, dict) or set(args) - FIELDS:
        fail("INVALID_ARGUMENT", "Artifact transfer arguments contain unsupported fields")
    if args.get("project_id", cfg["project_id"]) != cfg["project_id"]:
        fail("PROJECT_DENIED", "Artifact transfer belongs to another project")
    if args.get("expected_config_revision", cfg.get("_config_revision")) != cfg.get("_config_revision"):
        fail("CONFIG_CHANGED", "Refresh the selected project binding before transferring")
    if args.get("action") not in {"inspect", "import", "export"}:
        fail("INVALID_ARGUMENT", "Artifact transfer action must be inspect, import, or export")
    path = args.get("path")
    if not isinstance(path, str) or PurePosixPath(path).suffix.lower() not in EXTENSIONS:
        fail("ARTIFACT_TYPE_DENIED", "A supported scientific artifact path is required")
    if args.get("expected_sha256") is not None:
        native._identity(args["expected_sha256"], "sha256")
    return desktop_config(cfg)


def _record(cfg, args, result):
    identity = sha(encoded({"project_id": cfg["project_id"], "request": args}))
    state = no_links(Path(cfg["state_root"]) / "desktop-artifact-transfers")
    state.mkdir(parents=True, exist_ok=True)
    path = state / (identity + ".json")
    now = time.time()
    with locked(cfg, "desktop-artifact-receipts"):
        observations = []
        if path.exists():
            try:
                prior = json.loads(safe_read(state, path.name, 8 * 1024**2))
            except (ValueError, TypeError):
                fail("TRANSFER_RECEIPT_CORRUPT", "A prior transfer receipt requires review before it can be updated")
            if prior.get("schema") != SCHEMA or prior.get("request") != args:
                fail("TRANSFER_RECEIPT_CORRUPT", "A prior transfer receipt belongs to another request")
            observations = prior.get("observations", [
                {"observed_at": prior["observed_at"], "result": prior["result"]}])
        observation = {"observed_at": now, "result": result}
        if not observations or observations[-1]["result"] != result:
            observations.append(observation)
        value = {"schema": SCHEMA, "request": args, "result": result,
                 "observed_at": now, "observations": observations}
        # New synchronization observations retain every earlier stage. Artifacts
        # retain their original names and exact bytes across all retries.
        atomic_json(path, value)
    return {**result, "transfer_id": identity, "receipt_path": str(path)}


def _public_source(source):
    native.validate_receipt_cloud_ids(source)
    file_id = source["file_id"]
    from paper_studio.drive.preview_link import file_url
    return {
        **source, "drivefs_identity_verified": True,
        "source_navigation_url": file_url(file_id), "preview_ready": False,
        "cloud_status": "awaiting_remote_byte_verification", "cloud_verified": False,
        "verification_required": ["Exact cloud file ID", "Bound project folder ancestry",
                                  "Complete downloaded bytes and SHA256"],
    }


def _import_or_inspect(cfg, args, desktop):
    native.validate_relative(args["path"])
    native._identity(args.get("file_id"), "file_id")
    importing = args["action"] == "import"
    if importing:
        native._identity(args.get("expected_sha256"), "sha256")
        _candidate(cfg, args.get("destination"))
        if PurePosixPath(args["destination"]).suffix.lower() != PurePosixPath(args["path"]).suffix.lower():
            fail("ARTIFACT_TYPE_MISMATCH", "Import must preserve the scientific artifact type")
    source = native.read(
        desktop["project_folder"], desktop["project_folder_id"], args["path"],
        file_id=args["file_id"], expected_sha256=args.get("expected_sha256"), include_bytes=importing)
    raw = source.pop("data", None)
    result = {"schema": SCHEMA, "project_id": cfg["project_id"], "action": args["action"],
              "source": _public_source(source), "local_copy_verified": False}
    if importing:
        _validate_data(args["destination"], raw)
        with locked(cfg, "desktop-artifacts"):
            _candidate(cfg, args["destination"])
            reused = _atomic_candidate(cfg, args["destination"], raw)
        result.update(destination=args["destination"], sha256=source["sha256"],
                      bytes=source["bytes"], local_copy_verified=True, reused=reused)
    return _record(cfg, args, result)


def _export_source(cfg, args):
    native._identity(args.get("expected_sha256"), "sha256")
    if args.get("build_id") is not None:
        from paper_studio.provider import jobs
        meta = jobs.artifact(cfg, args["build_id"], args["path"], action="metadata")
        if meta["sha256"] != args["expected_sha256"]:
            fail("REVISION_CONFLICT", "The completed artifact differs from its expected SHA256")
        raw = safe_read(jobs.job_path(cfg, args["build_id"]) / "output", args["path"], native.MAX_BYTES)
        if len(raw) != meta["bytes"]:
            fail("ARTIFACT_TAMPERED", "The completed artifact size differs from its manifest")
        origin = {"build_id": args["build_id"], "path": args["path"], "artifact_sha256": meta["sha256"]}
    else:
        _candidate(cfg, args["path"])
        raw = safe_read(cfg["project_root"], args["path"], native.MAX_BYTES)
        origin = {"candidate_path": args["path"]}
    if sha(raw) != args["expected_sha256"]:
        fail("REVISION_CONFLICT", "The requested export differs from its expected SHA256")
    _validate_data(args["path"], raw)
    return raw, origin


def _export(cfg, args, desktop):
    raw, origin = _export_source(cfg, args)
    version = args.get("version")
    filename = args.get("filename", PurePosixPath(args["path"]).name)
    from paper_studio.drive import desktop_copy
    desktop_copy.validate_segment(version)
    desktop_copy.validate_segment(filename)
    if len(version) > 64 or PurePosixPath(filename).suffix.lower() != PurePosixPath(args["path"]).suffix.lower():
        fail("INVALID_ARGUMENT", "Use a bounded version and preserve the artifact filename suffix")
    copied = native.copy(raw, args["expected_sha256"], desktop["project_folder"],
                         desktop["project_folder_id"], version, filename)
    result = {
        "schema": SCHEMA, "project_id": cfg["project_id"], "action": "export", "source": origin,
        **copied, "cloud_verified": False, "cloud_status": "pending",
        "cloud_lookup": {"project_folder_id": desktop["project_folder_id"], "version": version,
                         "filename": filename, "expected_sha256": args["expected_sha256"],
                         "expected_bytes": len(raw)},
    }
    # Copying can complete before DriveFS creates the stable provider ID.
    # The retry only reads the same destination and reuses the exact bytes.
    try:
        synchronized = native.read(desktop["project_folder"], desktop["project_folder_id"],
                                   version + "/" + filename, expected_sha256=args["expected_sha256"])
        result["destination"] = _public_source(synchronized)
        result["cloud_status"] = "awaiting_remote_byte_verification"
    except StudioError as error:
        if error.code not in {"DESKTOP_SYNC_PENDING", "DESKTOP_IDENTITY_UNAVAILABLE"}:
            raise
        result["sync_observation"] = {"code": error.code, "message": error.message}
    return _record(cfg, args, result)


def dispatch(cfg, args):
    desktop = _base(cfg, args)
    return (_export if args["action"] == "export" else _import_or_inspect)(cfg, args, desktop)
