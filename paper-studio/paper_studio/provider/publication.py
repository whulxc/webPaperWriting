"""Persist immutable build outputs before a terminal completed record is written.

fsync is the primary barrier. A filesystem-wide syncfs on the same open
descriptor is used only when that filesystem explicitly rejects fsync as
unsupported. Writeback and permission errors propagate to the worker.
"""
from __future__ import annotations

import ctypes
import errno
import hashlib
import os
from pathlib import Path
import stat
import sys

from paper_studio.security.policy import no_links, relpath

SCHEMA = "paper-studio.durable-publication.v1"
_UNSUPPORTED_SYNC = {errno.EINVAL, errno.ENOSYS, errno.ENOTSUP, errno.EOPNOTSUPP}


def _sync_filesystem(fd):
    if not sys.platform.startswith("linux"):
        raise OSError(errno.ENOTSUP, "No supported filesystem durability fallback")
    library = ctypes.CDLL(None, use_errno=True)
    syncfs = getattr(library, "syncfs", None)
    if syncfs is None:
        raise OSError(errno.ENOTSUP, "syncfs is unavailable")
    syncfs.argtypes = [ctypes.c_int]
    syncfs.restype = ctypes.c_int
    if syncfs(fd) != 0:
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code))


def _flush(fd):
    try:
        os.fsync(fd)
        return "fsync"
    except OSError as error:
        if error.errno not in _UNSUPPORTED_SYNC:
            raise
        _sync_filesystem(fd)
        return "syncfs_after_unsupported_fsync"


def _digest(fd):
    os.lseek(fd, 0, os.SEEK_SET)
    digest = hashlib.sha256()
    while chunk := os.read(fd, 1024 * 1024):
        digest.update(chunk)
    return digest.hexdigest()


def _readonly(fd, *, required=True):
    mode = stat.S_IMODE(os.fstat(fd).st_mode)
    os.fchmod(fd, mode & ~0o222)
    applied = not bool(stat.S_IMODE(os.fstat(fd).st_mode) & 0o222)
    if required and not applied:
        raise OSError(errno.ENOTSUP, "Filesystem did not apply read-only publication protection")
    return applied


def persist_file(path, expected_sha256, expected_bytes, *, readonly=True):
    """Flush one pinned ordinary file and validate the exact visible bytes."""
    path = no_links(Path(path))
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        before = os.fstat(fd)
        if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1:
            raise ValueError("Publication requires ordinary single-link files")
        if before.st_size != expected_bytes or _digest(fd) != expected_sha256:
            raise ValueError("Publication artifact changed before its durability barrier")
        if readonly:
            _readonly(fd)
        mechanism = _flush(fd)
        after = os.fstat(fd)
        if after.st_size != expected_bytes or _digest(fd) != expected_sha256:
            raise ValueError("Publication artifact changed across its durability barrier")
        visible = path.lstat()
        if ((visible.st_dev, visible.st_ino) != (after.st_dev, after.st_ino)
                or visible.st_nlink != 1 or visible.st_size != expected_bytes):
            raise ValueError("Publication artifact path changed across its durability barrier")
        if readonly and stat.S_IMODE(visible.st_mode) & 0o222:
            raise ValueError("Published artifact lost its read-only protection")
        return mechanism
    finally:
        os.close(fd)


def persist_directories(paths, *, readonly_paths=()):
    """Flush child directory entries before their parent entries."""
    frozen = {no_links(Path(path)) for path in readonly_paths}
    mechanisms = []
    for path in sorted({no_links(Path(p)) for p in paths}, key=lambda p: (-len(p.parts), str(p))):
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            if not stat.S_ISDIR(os.fstat(fd).st_mode):
                raise ValueError("Publication parent must be a directory")
            readonly = _readonly(fd, required=False) if path in frozen else None
            mechanisms.append({"barrier": _flush(fd), "readonly_applied": readonly})
        finally:
            os.close(fd)
    return mechanisms


def seal_outputs(output, artifacts, *, parent_directories):
    """Seal actual output bytes and namespace before a manifest can publish."""
    output = no_links(Path(output))
    expected = {relpath(item["path"]).as_posix(): item for item in artifacts}
    if len(expected) != len(artifacts):
        raise ValueError("Publication artifact paths must be unique")
    files, directories = [], {output}
    visible = set()
    for path in sorted(output.rglob("*")):
        no_links(path)
        info = path.lstat()
        if stat.S_ISDIR(info.st_mode):
            directories.add(path)
        elif stat.S_ISREG(info.st_mode) and info.st_nlink == 1:
            files.append(path)
            relative = path.relative_to(output)
            if not any(part.startswith(".") for part in relative.parts):
                visible.add(relative.as_posix())
        else:
            raise ValueError("Publication output contains a nonregular or linked entry")
    if visible != set(expected):
        raise ValueError("Output files changed after the publication artifact inventory")
    file_mechanisms = []
    for path in files:
        relative = path.relative_to(output).as_posix()
        identity = expected.get(relative)
        if identity is None:
            identity = {"bytes": path.stat().st_size,
                        "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
        file_mechanisms.append(persist_file(path, identity["sha256"], identity["bytes"]))
    directory_mechanisms = persist_directories(
        directories | {Path(p) for p in parent_directories}, readonly_paths=directories)
    # Filesystems can report directory chmod as a no-op. Recheck the exact
    # namespace as well as all published hashes after their writeback barriers.
    current_entries = set()
    for path in output.rglob("*"):
        no_links(path)
        current_entries.add(path)
    if current_entries != set(files) | (directories - {output}):
        raise ValueError("Output namespace changed across publication barriers")
    for relative, identity in expected.items():
        path = no_links(output / relative)
        info = path.lstat()
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                or stat.S_IMODE(info.st_mode) & 0o222 or info.st_size != identity["bytes"]
                or hashlib.sha256(path.read_bytes()).hexdigest() != identity["sha256"]):
            raise ValueError("Published output changed before the completed record")
    return {"schema": SCHEMA, "artifact_count": len(artifacts), "sealed_file_count": len(files),
            "sealed_output_directories": len(directories), "file_barriers": file_mechanisms,
            "directory_barriers": [item["barrier"] for item in directory_mechanisms],
            "artifact_files_readonly": True,
            "output_directories_readonly": all(item["readonly_applied"] for item in directory_mechanisms
                                               if item["readonly_applied"] is not None),
            "semantics": "OS-reported file and directory writeback barriers; later reads retain SHA256 checks"}


def clear_completion_fields(state):
    """Keep failed records from presenting an uncommitted result as available."""
    for name in ("result", "manifest_sha256", "publication_durability",
                 "resource_link_returned", "chatgpt_bytes_received", "user_opened"):
        state.pop(name, None)
    state["artifacts"] = []
    state["generated"] = False
