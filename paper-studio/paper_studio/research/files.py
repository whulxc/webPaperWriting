"""Bounded project file operations for explicitly admitted research roots.

Directory cursors retain only bounded pages and an OS directory iterator.
Source files are opened relative to retained directory descriptors. Large inputs
are read by range.
"""
from __future__ import annotations

import atexit
import codecs
import contextlib
import json
import os
import re
import threading
from collections import OrderedDict
from copy import deepcopy
import stat
import time
import uuid
from pathlib import Path, PurePosixPath

from paper_studio.security.policy import (
    StudioError, encoded, fail, locked, no_links, relpath,
    require_posix_filesystem, sha,
)

MAX_TEXT_BYTES = 65536
DEFAULT_TEXT_BYTES = 16384
MAX_WRITE_BYTES = 1048576
MAX_PAGE_BYTES = 131072
STREAM_SCAN_ENTRIES = 512
STREAM_SCAN_SECONDS = 0.15
STREAM_TTL_SECONDS = 300
MAX_DIRECTORY_STREAMS = 16
_STREAMS = OrderedDict()
_STREAM_LOCK = threading.RLock()
PRIVATE_NAMES = frozenset({
    ".npmrc", ".pypirc", ".netrc", "_netrc", ".git-credentials",
    "id_rsa", "id_ed25519", "id_ecdsa", "id_dsa", "id_ecdsa_sk", "id_ed25519_sk",
    ".kube", ".gnupg", ".docker",
})
PROTECTED_COMPONENTS = frozenset({
    "raw", "raw_data", "raw-data", "frozen", "ground_truth", "ground-truth",
    "checkpoints", ".venv", "venv", "env", "envs",
})


def file_identity(info):
    """Identity of a captured regular input, without reading its complete body."""
    return {
        "device": info.st_dev, "inode": info.st_ino, "bytes": info.st_size,
        "mtime_ns": info.st_mtime_ns, "ctime_ns": info.st_ctime_ns,
    }


def file_revision(info):
    return sha(encoded(file_identity(info)))


revision_for = file_revision


def research_config(cfg):
    from paper_studio.research.config import validate_config
    value = validate_config(cfg)
    if value is None:
        fail("RESEARCH_NOT_CONFIGURED", "Research project access has not been registered")
    return value


def _scope(cfg):
    value = research_config(cfg)
    return value, Path(value["root"])


def _relative(path, *, directory=False):
    if directory and path == ".":
        return PurePosixPath(".")
    relative = relpath(path)
    # Windows-mounted project roots can resolve differently cased spellings
    # to the same private file. Keep these guards conservative across hosts.
    relpath(path.casefold())
    if any(part.casefold() in PRIVATE_NAMES for part in relative.parts):
        fail("PATH_DENIED", "Credential or private configuration path rejected")
    return relative


def _within_protected(path, root):
    candidate = PurePosixPath(path.as_posix().casefold())
    boundary = PurePosixPath(root.as_posix().casefold())
    return candidate == boundary or candidate.is_relative_to(boundary)


def _protected(cfg, relative, root, scope, *, write=False):
    target = root.joinpath(*relative.parts)
    for key in ("state_root", "artifact_root"):
        protected = Path(cfg[key])
        if _within_protected(target, protected):
            fail("PATH_DENIED", "Private state and generated artifact storage use their dedicated tools")
    papers = [root.joinpath(*PurePosixPath(value).parts) for value in scope.get("paper_roots", [])]
    paper = Path(cfg["project_root"])
    if paper != root and paper.is_relative_to(root):
        papers.append(paper)
    if (any(part.casefold() in {"paperwriting", "paperwrite"} for part in relative.parts)
            or any(_within_protected(target, paper) for paper in papers)):
        fail("WRITE_DENIED" if write else "PAPER_WORKSPACE_ACCESS",
             "Use the registered paper tools for this paper workspace", path=relative.as_posix())
    if write:
        if any(part.casefold() in PROTECTED_COMPONENTS for part in relative.parts):
            fail("WRITE_DENIED", "Original inputs and frozen material are protected")
        if any(_within_protected(relative, PurePosixPath(value))
               for value in scope.get("readonly_roots", [])):
            fail("WRITE_DENIED", "Research path is registered as read only")
        if not any(relative == PurePosixPath(value) or relative.is_relative_to(value)
                   for value in scope.get("writable_roots", [])):
            fail("WRITE_DENIED", "Research path is outside its admitted writable roots")
    return target


def research_path(cfg, path, *, write=False, directory=False):
    """Policy check only. Actual input access must use open_file."""
    scope, root = _scope(cfg)
    relative = _relative(path, directory=directory)
    return _protected(cfg, relative, root, scope, write=write)


def _same_object(left, right):
    return (left.st_dev, left.st_ino) == (right.st_dev, right.st_ino)


@contextlib.contextmanager
def _directory(cfg, relative, *, create=False):
    require_posix_filesystem()
    scope, root = _scope(cfg)
    _protected(cfg, relative, root, scope)
    descriptors = []
    components = [] if relative == PurePosixPath(".") else list(relative.parts)
    try:
        descriptor = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        descriptors.append(descriptor)
        for component in components:
            if create:
                try:
                    os.mkdir(component, 0o755, dir_fd=descriptor)
                except FileExistsError:
                    pass
            descriptor = os.open(component, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                                 dir_fd=descriptor)
            descriptors.append(descriptor)
        def verify():
            current = os.stat(root, follow_symlinks=False)
            if not _same_object(current, os.fstat(descriptors[0])):
                fail("REVISION_CONFLICT", "Research directory changed while it was being accessed")
            for position, component in enumerate(components):
                current = os.stat(component, dir_fd=descriptors[position], follow_symlinks=False)
                if not _same_object(current, os.fstat(descriptors[position + 1])):
                    fail("REVISION_CONFLICT", "Research directory changed while it was being accessed")
        verify()
        yield descriptor
        verify()
    except (FileNotFoundError, NotADirectoryError):
        fail("NOT_FOUND", "Research path does not exist")
    except OSError:
        fail("PATH_DENIED", "Research directory could not be opened safely")
    finally:
        for descriptor in reversed(descriptors):
            os.close(descriptor)


@contextlib.contextmanager
def open_file(cfg, path, *, write=False):
    """Yield a retained read-only descriptor and stat for one admitted input."""
    relative = _relative(path)
    research_path(cfg, path, write=write)
    parent = relative.parent
    with _directory(cfg, parent) as directory:
        descriptor = None
        try:
            descriptor = os.open(relative.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                                 dir_fd=directory)
            before = os.fstat(descriptor)
            if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1:
                fail("PATH_DENIED", "Only regular single-link research inputs are permitted")
            yield descriptor, before
            after = os.fstat(descriptor)
            current = os.stat(relative.name, dir_fd=directory, follow_symlinks=False)
            if file_identity(before) != file_identity(after) or not _same_object(current, after):
                fail("REVISION_CONFLICT", "Research input changed during access", path=path)
        except FileNotFoundError:
            fail("NOT_FOUND", "Research input does not exist", path=path)
        except OSError:
            fail("PATH_DENIED", "Research input could not be opened safely", path=path)
        finally:
            if descriptor is not None:
                os.close(descriptor)


def _expected(info, expected):
    actual = file_revision(info)
    if expected is not None and expected != actual:
        fail("REVISION_CONFLICT", "Research input differs from the selected revision",
             actual_revision=actual)
    return actual


def read_text(cfg, path, offset=0, length=DEFAULT_TEXT_BYTES, expected_revision=None):
    """Read a UTF-8 byte range. The returned offset never splits a character."""
    if type(offset) is not int or offset < 0 or type(length) is not int or not 4 <= length <= MAX_TEXT_BYTES:
        fail("INVALID_ARGUMENT", "Use a nonnegative byte offset and a length from 4 to 65536")
    with open_file(cfg, path) as (descriptor, before):
        revision = _expected(before, expected_revision)
        if offset > before.st_size:
            fail("INVALID_ARGUMENT", "Offset is beyond the selected research input")
        raw = os.pread(descriptor, length, offset)
        if b"\x00" in raw:
            fail("BINARY_INPUT", "This range contains binary data; use a local analysis operation")
        try:
            decoder = codecs.getincrementaldecoder("utf-8")()
            text = decoder.decode(raw, final=offset + len(raw) >= before.st_size)
            pending = len(decoder.getstate()[0])
        except UnicodeDecodeError:
            fail("TEXT_ENCODING", "Range must start at a UTF-8 character boundary")
        raw = raw[:len(raw) - pending] if pending else raw
        end = offset + len(raw)
        result = {
            "path": path, "revision": revision, "revision_kind": "filesystem_identity",
            "bytes": before.st_size, "offset": offset, "chunk_bytes": len(raw),
            "chunk_sha256": sha(raw), "text": text,
            "next_offset": end if end < before.st_size else None,
            "read_complete": offset == 0 and end == before.st_size,
        }
    return result


def stat_path(cfg, path):
    """Inspect one known file or directory without indexing its siblings."""
    relative = _relative(path, directory=True)
    try:
        research_path(cfg, path, directory=True)
    except StudioError as error:
        if error.code != "PAPER_WORKSPACE_ACCESS":
            raise
        # A paper directory is navigable only through the paper tool family.
        scope, root = _scope(cfg)
        target = root.joinpath(*relative.parts)
        no_links(target)
        if target.is_dir():
            return {
                "path": path, "kind": "paper_workspace", "bytes": None,
                "revision": file_revision(target.stat()), "revision_kind": "filesystem_identity",
                "use_tools": ["paper_project_context", "paper_project_inventory", "paper_read_files"],
            }
        raise
    if relative == PurePosixPath("."):
        with _directory(cfg, relative) as descriptor:
            info = os.fstat(descriptor)
            return {"path": path, "kind": "directory", "bytes": info.st_size,
                    "revision": file_revision(info), "revision_kind": "filesystem_identity"}
    with _directory(cfg, relative.parent) as descriptor:
        try:
            info = os.stat(relative.name, dir_fd=descriptor, follow_symlinks=False)
        except FileNotFoundError:
            fail("NOT_FOUND", "Research path does not exist", path=path)
        if stat.S_ISDIR(info.st_mode):
            kind = "directory"
        elif stat.S_ISREG(info.st_mode) and info.st_nlink == 1:
            kind = "file"
        else:
            fail("PATH_DENIED", "Only regular single-link files and directories are admitted")
        return {"path": path, "kind": kind, "bytes": info.st_size,
                "revision": file_revision(info), "revision_kind": "filesystem_identity"}


def _close_stream(identifier):
    state = _STREAMS.pop(identifier, None)
    if state is not None:
        try:
            state["iterator"].close()
        finally:
            os.close(state["descriptor"])


def close_directory_cursors():
    """Release per-process directory resources during shutdown or tests."""
    with _STREAM_LOCK:
        for identifier in list(_STREAMS):
            _close_stream(identifier)


atexit.register(close_directory_cursors)


def _prune_streams():
    threshold = time.monotonic() - STREAM_TTL_SECONDS
    for identifier, state in list(_STREAMS.items()):
        if state["accessed"] <= threshold:
            _close_stream(identifier)
    while len(_STREAMS) >= MAX_DIRECTORY_STREAMS:
        _close_stream(next(iter(_STREAMS)))


def _page_cursor(identifier, number):
    return identifier + "/" + str(number)


def _parse_page_cursor(value):
    if not isinstance(value, str):
        fail("INVALID_ARGUMENT", "Directory cursor must be the previously returned string")
    match = re.fullmatch(r"([0-9a-f]{32})/([0-9]{1,9})", value)
    if match is None:
        fail("INVALID_ARGUMENT", "Directory cursor is invalid")
    return match[1], int(match[2])


def _entry_record(cfg, path, entry, scope, root):
    relative_path = entry.name if path == "." else path + "/" + entry.name
    relative = _relative(relative_path)
    info = entry.stat(follow_symlinks=False)
    if stat.S_ISDIR(info.st_mode):
        kind = "directory"
    elif stat.S_ISREG(info.st_mode) and info.st_nlink == 1:
        kind = "file"
    else:
        return None
    try:
        _protected(cfg, relative, root, scope)
    except StudioError as error:
        if error.code != "PAPER_WORKSPACE_ACCESS" or kind != "directory":
            raise
        return {
            "path": relative_path, "kind": "paper_workspace", "bytes": None,
            "revision": file_revision(info), "revision_kind": "filesystem_identity",
            "use_tools": ["paper_project_context", "paper_project_inventory", "paper_read_files"],
        }
    return {"path": relative_path, "kind": kind, "bytes": info.st_size,
            "revision": file_revision(info), "revision_kind": "filesystem_identity"}


def _verify_cached_entries(state, response):
    for entry in response["entries"]:
        try:
            current = os.stat(PurePosixPath(entry["path"]).name,
                              dir_fd=state["descriptor"], follow_symlinks=False)
        except FileNotFoundError:
            fail("REVISION_CONFLICT", "A previously listed entry changed; restart this directory")
        if file_revision(current) != entry["revision"]:
            fail("REVISION_CONFLICT", "A previously listed entry changed; restart this directory")


def list_directory(cfg, path=".", cursor=None, limit=100, pattern="*"):
    """Stream one directory with bounded scan work, response size and retry cache."""
    if type(limit) is not int or not 1 <= limit <= 200:
        fail("INVALID_ARGUMENT", "Directory page limit must be from 1 to 200")
    if not isinstance(pattern, str) or not 1 <= len(pattern) <= 128 or any(c in pattern for c in ("/", "\\\\", ":", "\\x00")):
        fail("INVALID_ARGUMENT", "Use a bounded filename glob without directory separators")
    import fnmatch

    relative = _relative(path, directory=True)
    research_path(cfg, path, directory=True)
    scope, root = _scope(cfg)
    with _directory(cfg, relative) as descriptor:
        before = os.fstat(descriptor)
        if not any(character in pattern for character in "*?["):
            if cursor is not None:
                fail("INVALID_ARGUMENT", "An exact filename lookup has no continuation cursor")
            selected = pattern if path == "." else path + "/" + pattern
            try:
                entries = [stat_path(cfg, selected)]
            except StudioError as error:
                if error.code == "NOT_FOUND":
                    entries = []
                else:
                    raise
            return {
                "path": path, "revision": file_revision(before), "revision_kind": "filesystem_identity",
                "entries": entries, "next_cursor": None, "scanned_entries": 0, "excluded_entries": 0,
                "recursive": False, "pattern": pattern, "scan_complete": True, "order": "exact_filename",
            }
        selection = sha(encoded({"project_id": cfg["project_id"], "scope": scope, "path": path,
                                 "config_revision": cfg.get("_config_revision"),
                                 "pattern": pattern, "limit": limit}))
        with _STREAM_LOCK:
            if cursor is None:
                _prune_streams()
                identifier, number = uuid.uuid4().hex, 0
                retained = os.dup(descriptor)
                try:
                    iterator = os.scandir(retained)
                except BaseException:
                    os.close(retained)
                    raise
                state = {
                    "descriptor": retained, "iterator": iterator, "revision": file_revision(before),
                    "selection": selection, "accessed": time.monotonic(), "next_page": 0,
                    "responses": OrderedDict(), "scanned": 0, "excluded": 0, "pending": None,
                }
                _STREAMS[identifier] = state
            else:
                identifier, number = _parse_page_cursor(cursor)
                state = _STREAMS.get(identifier)
                if state is None or state["accessed"] <= time.monotonic() - STREAM_TTL_SECONDS:
                    _close_stream(identifier)
                    fail("DIRECTORY_CURSOR_EXPIRED",
                         "Directory cursor expired or its server restarted; restart from the same path and pattern")
                if state["selection"] != selection:
                    fail("INVALID_ARGUMENT", "Directory cursor belongs to a different path, pattern or page size")
                if state["revision"] != file_revision(before):
                    _close_stream(identifier)
                    fail("REVISION_CONFLICT", "Directory changed; restart from the same path and pattern")
            try:
                if number in state["responses"]:
                    cached = state["responses"][number]
                    _verify_cached_entries(state, cached)
                    state["accessed"] = time.monotonic()
                    _STREAMS.move_to_end(identifier)
                    return deepcopy(cached)
                if number != state["next_page"]:
                    fail("DIRECTORY_CURSOR_EXPIRED",
                         "This page is outside the recent retry window; restart its directory")
                records = []
                used = 0
                scanned = 0
                complete = False
                deadline = time.monotonic() + STREAM_SCAN_SECONDS
                while scanned < STREAM_SCAN_ENTRIES and time.monotonic() < deadline:
                    if state["pending"] is not None:
                        value = state["pending"]
                        state["pending"] = None
                    else:
                        try:
                            entry = next(state["iterator"])
                        except StopIteration:
                            complete = True
                            break
                        state["scanned"] += 1
                        scanned += 1
                        if not fnmatch.fnmatchcase(entry.name, pattern):
                            continue
                        try:
                            value = _entry_record(cfg, path, entry, scope, root)
                        except (StudioError, FileNotFoundError):
                            state["excluded"] += 1
                            continue
                        if value is None:
                            state["excluded"] += 1
                            continue
                    size = len(json.dumps(value, ensure_ascii=False).encode("utf-8"))
                    if len(records) >= limit or used + size > MAX_PAGE_BYTES - 2048:
                        state["pending"] = value
                        break
                    records.append(value)
                    used += size
                if state["revision"] != file_revision(os.fstat(descriptor)):
                    fail("REVISION_CONFLICT", "Directory changed during its page scan; restart its listing")
                _verify_cached_entries(state, {"entries": records})
                response = {
                    "path": path, "revision": state["revision"], "revision_kind": "filesystem_identity",
                    "entries": records,
                    "next_cursor": None if complete else _page_cursor(identifier, number + 1),
                    "scanned_entries": state["scanned"], "page_scanned_entries": scanned,
                    "excluded_entries": state["excluded"], "recursive": False, "pattern": pattern,
                    "scan_complete": complete, "order": "filesystem_stream",
                    "cursor_lifetime_seconds": STREAM_TTL_SECONDS, "retry_pages": 2,
                }
                state["responses"][number] = response
                while len(state["responses"]) > 2:
                    state["responses"].popitem(last=False)
                state["next_page"] = number + 1
                state["accessed"] = time.monotonic()
                _STREAMS.move_to_end(identifier)
                # The final response is retained for the same bounded retry window.
                return deepcopy(response)
            except BaseException:
                _close_stream(identifier)
                raise


def _write_data(text):
    if not isinstance(text, str):
        fail("INVALID_ARGUMENT", "UTF-8 text is required")
    data = text.encode("utf-8")
    if len(data) > MAX_WRITE_BYTES or b"\x00" in data:
        fail("INPUT_LIMIT", "Research text writes are limited to 1 MiB and exclude binary content")
    return data


def _replace(cfg, path, data, expected_revision):
    if not isinstance(expected_revision, str) or (
            expected_revision != "absent" and not re.fullmatch("[0-9a-f]{64}", expected_revision)):
        fail("REVISION_REQUIRED", "Use the selected filesystem revision or absent for a new file")
    relative = _relative(path)
    research_path(cfg, path, write=True)
    with locked(cfg, "research-file-write"):
        with _directory(cfg, relative.parent, create=True) as directory:
            with contextlib.ExitStack() as descriptors:
                try:
                    original = os.open(relative.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                                       dir_fd=directory)
                    descriptors.callback(os.close, original)
                    before = os.fstat(original)
                    if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1:
                        fail("PATH_DENIED", "Only regular single-link research files can be changed")
                    if before.st_size > MAX_WRITE_BYTES:
                        fail("INPUT_LIMIT", "Research text editing is limited to files at most 1 MiB")
                    _expected(before, expected_revision)
                    current_text = os.pread(original, MAX_WRITE_BYTES + 1, 0)
                    try:
                        current_text.decode("utf-8")
                    except UnicodeDecodeError:
                        fail("TEXT_ENCODING", "Only UTF-8 research source files can be replaced")
                    if b"\x00" in current_text:
                        fail("BINARY_INPUT", "Binary research inputs require a separate local analysis output")
                except FileNotFoundError:
                    if expected_revision != "absent":
                        fail("REVISION_CONFLICT", "The selected research file no longer exists")
                    original, before = None, None
                temporary = ".research-write-" + uuid.uuid4().hex
                try:
                    temporary_fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                                           0o600 if before is None else stat.S_IMODE(before.st_mode),
                                           dir_fd=directory)
                    descriptors.callback(os.close, temporary_fd)
                    if before is not None:
                        os.fchmod(temporary_fd, stat.S_IMODE(before.st_mode))
                    view = memoryview(data)
                    while view:
                        view = view[os.write(temporary_fd, view):]
                    os.fsync(temporary_fd)
                    published = os.fstat(temporary_fd)
                    if before is None:
                        try:
                            os.link(temporary, relative.name, src_dir_fd=directory, dst_dir_fd=directory,
                                    follow_symlinks=False)
                        except FileExistsError:
                            fail("REVISION_CONFLICT", "A research file appeared before the write completed")
                        os.unlink(temporary, dir_fd=directory)
                    else:
                        try:
                            current = os.stat(relative.name, dir_fd=directory, follow_symlinks=False)
                        except FileNotFoundError:
                            fail("REVISION_CONFLICT", "Research file disappeared before the write completed")
                        if (file_identity(before) != file_identity(current)
                                or file_identity(before) != file_identity(os.fstat(original))):
                            fail("REVISION_CONFLICT", "Research file changed before the write completed")
                        os.replace(temporary, relative.name, src_dir_fd=directory, dst_dir_fd=directory)
                    # DrvFS exposes a replaced target after the new file handle
                    # closes. Retain its inode before releasing both old and new
                    # handles, then verify the published name.
                    descriptors.close()
                    os.fsync(directory)
                    written = os.stat(relative.name, dir_fd=directory, follow_symlinks=False)
                    if (not _same_object(written, published) or written.st_nlink != 1
                            or written.st_size != len(data)):
                        fail("REVISION_CONFLICT", "Research file changed after the write completed")
                    result = {"path": path, "bytes": len(data), "sha256": sha(data),
                              "revision": file_revision(written), "revision_kind": "filesystem_identity",
                              "previous_revision": expected_revision, "operation": "create" if before is None else "replace"}
                finally:
                    try:
                        os.unlink(temporary, dir_fd=directory)
                    except FileNotFoundError:
                        pass
    return result


def write_text(cfg, path, text, expected_revision):
    """Create or replace bounded UTF-8 text in an explicitly writable scope."""
    return _replace(cfg, path, _write_data(text), expected_revision)


def patch_text(cfg, path, start, end, replacement, expected_revision):
    """Replace one exact UTF-8 byte range in a bounded source file."""
    if type(start) is not int or type(end) is not int or not 0 <= start <= end:
        fail("INVALID_ARGUMENT", "Patch byte range must satisfy 0 <= start <= end")
    addition = _write_data(replacement)
    with open_file(cfg, path, write=True) as (descriptor, before):
        _expected(before, expected_revision)
        if before.st_size > MAX_WRITE_BYTES:
            fail("INPUT_LIMIT", "Research text editing is limited to files at most 1 MiB")
        if end > before.st_size:
            fail("INVALID_ARGUMENT", "Patch range extends past the selected file")
        raw = os.pread(descriptor, MAX_WRITE_BYTES + 1, 0)
        try:
            raw[:start].decode("utf-8")
            raw[start:end].decode("utf-8")
            raw[end:].decode("utf-8")
        except UnicodeDecodeError:
            fail("TEXT_ENCODING", "Patch range must align with UTF-8 character boundaries")
        data = raw[:start] + addition + raw[end:]
        if len(data) > MAX_WRITE_BYTES or b"\x00" in data:
            fail("INPUT_LIMIT", "Patched research text exceeds its byte limit or is binary")
    return _replace(cfg, path, data, expected_revision)


def describe(cfg):
    scope, root = _scope(cfg)
    return {
        "root": str(root), "writable_roots": scope.get("writable_roots", []),
        "readonly_roots": scope.get("readonly_roots", []), "paper_roots": scope.get("paper_roots", []),
        "read_bytes_per_call": MAX_TEXT_BYTES, "write_file_bytes": MAX_WRITE_BYTES,
        "directory_page_bytes": MAX_PAGE_BYTES, "directory_scan_entries_per_page": STREAM_SCAN_ENTRIES,
        "directory_scan_seconds_per_page": STREAM_SCAN_SECONDS, "directory_cursor_lifetime_seconds": STREAM_TTL_SECONDS,
        "directory_open_cursors": MAX_DIRECTORY_STREAMS, "revision_kind": "filesystem_identity",
    }
