"""Read project-scoped server files and Slurm state using only the stdlib.

The host supplies a trusted binding. Requests cannot select a host or command.
The standalone wire format is one JSON object containing binding and request.
"""
from __future__ import annotations

import base64
import codecs
import contextlib
import datetime
import fnmatch
import hashlib
import json
import os
from pathlib import PurePosixPath
import re
import selectors
import stat
import subprocess
import sys
import time

MAX_BYTES = 65536
MAX_DIRECTORY_SCAN = 4096
PRIVATE = frozenset({
    ".git", ".ssh", ".aws", ".azure", ".kube", ".gnupg", ".docker",
    ".netrc", "_netrc", ".npmrc", ".pypirc", ".git-credentials",
    "id_rsa", "id_ed25519", "id_ecdsa", "id_dsa", "credentials.json",
    "service-account.json", "token.json", "tokens.json", "secrets.json",
})


class ReadError(ValueError):
    def __init__(self, code, message):
        self.code = code
        super().__init__(message)


def reject(code, message):
    raise ReadError(code, message)


def utc_now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="milliseconds")


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def identity(info):
    return {"device": info.st_dev, "inode": info.st_ino, "bytes": info.st_size,
            "mtime_ns": info.st_mtime_ns, "ctime_ns": info.st_ctime_ns}


def revision(info):
    return hashlib.sha256(canonical(identity(info))).hexdigest()


def _relative(value, directory=False, exclusion=False):
    if not isinstance(value, str) or not value or len(value) > 2048:
        reject("INVALID_PATH", "Use a bounded project-relative path")
    if any(ord(char) < 32 or ord(char) == 127 for char in value) or "\\" in value:
        reject("INVALID_PATH", "Control characters and backslashes are not allowed")
    if directory and value == ".":
        return PurePosixPath(".")
    path = PurePosixPath(value)
    if path.is_absolute() or ".." in path.parts or str(path) != value:
        reject("INVALID_PATH", "Use a canonical project-relative path")
    for part in path.parts:
        lower = part.casefold()
        if not exclusion and (lower in PRIVATE or lower == ".env" or lower.startswith(".env.")
                or lower.endswith((".pem", ".key", ".p12", ".pfx"))
                or re.search(r"(^|[-_.])(credentials?|secrets?|tokens?)([-_.]|$)", lower)):
            reject("PATH_DENIED", "Credential and private runtime paths are excluded")
    return path


def validate_binding(binding):
    if not isinstance(binding, dict) or set(binding) - {"roots", "scheduler"}:
        reject("BINDING_INVALID", "Invalid server binding")
    roots = binding.get("roots")
    if not isinstance(roots, dict) or not roots or len(roots) > 16:
        reject("BINDING_INVALID", "Register one or more project roots")
    for alias, value in roots.items():
        if not isinstance(alias, str) or re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,47}", alias) is None:
            reject("BINDING_INVALID", "Invalid root alias")
        if not isinstance(value, dict) or set(value) - {"path", "exclude"} or "path" not in value:
            reject("BINDING_INVALID", "Each root needs its absolute path")
        path = value["path"]
        if (not isinstance(path, str) or not path.startswith("/") or path == "/"
                or str(PurePosixPath(path)) != path or ".." in PurePosixPath(path).parts
                or any(ord(char) < 32 or ord(char) == 127 for char in path)):
            reject("BINDING_INVALID", "Register a canonical absolute project directory")
        excluded = value.get("exclude", [])
        if not isinstance(excluded, list) or len(excluded) > 256:
            reject("BINDING_INVALID", "Invalid excluded path list")
        for item in excluded:
            _relative(item, exclusion=True)
    if binding.get("scheduler", "none") not in {"none", "slurm"}:
        reject("BINDING_INVALID", "Unsupported scheduler")
    return binding


def _policy(root, relative):
    text = relative.as_posix()
    if text == ".":
        return
    prefixes = [PurePosixPath(*relative.parts[:count]).as_posix()
                for count in range(1, len(relative.parts) + 1)]
    if any(fnmatch.fnmatchcase(prefix, pattern)
           for prefix in prefixes for pattern in root.get("exclude", [])):
        reject("PATH_DENIED", "This path is outside the registered readable scope")


@contextlib.contextmanager
def _directory(root, relative):
    """Retain every directory from / and reject replaced or symbolic components."""
    components = list(PurePosixPath(root["path"]).parts[1:])
    if relative != PurePosixPath("."):
        components.extend(relative.parts)
    descriptors = []
    try:
        current = os.open("/", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        descriptors.append(current)
        for name in components:
            current = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                              dir_fd=current)
            descriptors.append(current)
        def verify():
            for index, name in enumerate(components):
                linked = os.stat(name, dir_fd=descriptors[index], follow_symlinks=False)
                opened = os.fstat(descriptors[index + 1])
                if (linked.st_dev, linked.st_ino) != (opened.st_dev, opened.st_ino):
                    reject("REVISION_CONFLICT", "Directory changed during access")
        verify()
        yield current
        verify()
    except (FileNotFoundError, NotADirectoryError):
        reject("NOT_FOUND", "The registered path does not exist")
    except OSError:
        reject("PATH_DENIED", "The registered path cannot be opened safely")
    finally:
        for descriptor in reversed(descriptors):
            os.close(descriptor)


@contextlib.contextmanager
def _file(root, relative):
    with _directory(root, relative.parent) as directory:
        fd = None
        try:
            fd = os.open(relative.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                         dir_fd=directory)
            before = os.fstat(fd)
            if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1:
                reject("PATH_DENIED", "Only regular single-link files can be read")
            yield fd, before
            after = os.fstat(fd)
            current = os.stat(relative.name, dir_fd=directory, follow_symlinks=False)
            if identity(before) != identity(after) or (current.st_dev, current.st_ino) != (after.st_dev, after.st_ino):
                reject("REVISION_CONFLICT", "File changed during access; read its current revision")
        except FileNotFoundError:
            reject("NOT_FOUND", "The registered file does not exist")
        except OSError:
            reject("PATH_DENIED", "The registered file cannot be opened safely")
        finally:
            if fd is not None:
                os.close(fd)


def _expected(info, request):
    actual = revision(info)
    if request.get("expected_revision", actual) != actual:
        reject("REVISION_CONFLICT", "The selected path has changed")
    return actual


def _selection(binding, request):
    alias = request.get("root")
    if alias not in binding["roots"]:
        reject("ROOT_DENIED", "Select a registered root alias")
    root = binding["roots"][alias]
    path = _relative(request.get("path", "."), directory=request["op"] in {"list", "stat"})
    _policy(root, path)
    return root, path


def _stat(root, path, request):
    if path == PurePosixPath("."):
        with _directory(root, path) as descriptor:
            info = os.fstat(descriptor)
            return {"kind": "directory", "revision": _expected(info, request), **identity(info)}
    with _directory(root, path.parent) as descriptor:
        try:
            info = os.stat(path.name, dir_fd=descriptor, follow_symlinks=False)
        except FileNotFoundError:
            reject("NOT_FOUND", "The registered path does not exist")
        if stat.S_ISDIR(info.st_mode):
            with _directory(root, path) as opened:
                info = os.fstat(opened)
                return {"kind": "directory", "revision": _expected(info, request), **identity(info)}
    with _file(root, path) as (_, info):
        return {"kind": "file", "revision": _expected(info, request), **identity(info)}


def _listing(root, path, request):
    offset, limit = request.get("offset", 0), request.get("limit", 80)
    if not 1 <= limit <= 200:
        reject("INVALID_ARGUMENT", "Directory limit must be from 1 through 200")
    pattern = request.get("pattern", "*")
    if not isinstance(pattern, str) or not 1 <= len(pattern) <= 128 or "/" in pattern:
        reject("INVALID_ARGUMENT", "Use a bounded filename pattern")
    with _directory(root, path) as fd:
        before = os.fstat(fd)
        rev = _expected(before, request)
        entries, seen, exhausted = [], 0, True
        with os.scandir(fd) as directory:
            for position, item in enumerate(directory):
                if position < offset:
                    continue
                seen += 1
                next_offset = position + 1
                try:
                    relative = _relative((path / item.name).as_posix())
                    _policy(root, relative)
                    info = item.stat(follow_symlinks=False)
                    permitted = stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode) and info.st_nlink == 1
                    if permitted and fnmatch.fnmatchcase(item.name, pattern):
                        entries.append({"name": item.name, "kind": "directory" if stat.S_ISDIR(info.st_mode) else "file",
                                        "bytes": info.st_size, "revision": revision(info)})
                except (ReadError, FileNotFoundError):
                    pass
                if len(entries) >= limit or seen >= MAX_DIRECTORY_SCAN:
                    exhausted = False
                    break
        if revision(os.fstat(fd)) != rev:
            reject("REVISION_CONFLICT", "Directory contents changed during listing")
        return {"entries": entries, "revision": rev, "offset": offset,
                "next_offset": None if exhausted else next_offset,
                "listing_complete": exhausted, "scanned_entries": seen}


def _read(root, path, request):
    operation = request["op"]
    limit = request.get("limit", 16384)
    maximum = 32768 if operation == "bytes" else MAX_BYTES
    if not 4 <= limit <= maximum:
        reject("INVALID_ARGUMENT", "Read limit is outside the permitted byte range")
    with _file(root, path) as (descriptor, info):
        rev = _expected(info, request)
        offset = request.get("offset", 0)
        if operation == "tail":
            if "offset" in request:
                reject("INVALID_ARGUMENT", "Tail selects the current file ending")
            offset = max(0, info.st_size - limit)
        if offset > info.st_size:
            reject("INVALID_ARGUMENT", "Offset exceeds the current file size")
        raw = os.pread(descriptor, limit, offset)
        if operation != "bytes":
            if b"\x00" in raw:
                reject("BINARY_INPUT", "Use bounded binary reads for a binary file")
            if operation == "tail":
                skip = 0
                while skip < min(3, len(raw)) and raw[skip] & 0xc0 == 0x80:
                    skip += 1
                raw, offset = raw[skip:], offset + skip
            try:
                decoder = codecs.getincrementaldecoder("utf-8")()
                text = decoder.decode(raw, final=offset + len(raw) >= info.st_size)
                pending = len(decoder.getstate()[0])
            except UnicodeDecodeError:
                reject("TEXT_ENCODING", "Select a UTF-8 boundary or use a binary read")
            if pending:
                raw = raw[:-pending]
        result = {"revision": rev, "revision_kind": "filesystem_identity",
                  "bytes": info.st_size, "offset": offset, "chunk_bytes": len(raw),
                  "chunk_sha256": hashlib.sha256(raw).hexdigest(),
                  "next_offset": offset + len(raw) if offset + len(raw) < info.st_size else None,
                  "read_complete": offset == 0 and len(raw) == info.st_size}
        result["base64" if operation == "bytes" else "text"] = base64.b64encode(raw).decode("ascii") if operation == "bytes" else text
        return result


def _command(arguments):
    """Bound scheduler output while it is produced, including a stalled pipe."""
    process = None
    try:
        process = subprocess.Popen(arguments, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                   env={**os.environ, "LC_ALL": "C"})
        deadline = time.monotonic() + 3
        chunks, size = [], 0
        with selectors.DefaultSelector() as monitor:
            monitor.register(process.stdout, selectors.EVENT_READ)
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0 or not monitor.select(remaining):
                    return None
                raw = os.read(process.stdout.fileno(), min(65536, 262145 - size))
                if not raw:
                    break
                size += len(raw)
                if size > 262144:
                    return None
                chunks.append(raw)
        process.wait(timeout=max(.001, deadline - time.monotonic()))
        if process.returncode:
            return None
        return b"".join(chunks).decode("utf-8", errors="replace")
    except (OSError, subprocess.TimeoutExpired):
        return None
    finally:
        if process is not None:
            if process.poll() is None:
                process.kill()
                process.wait()
            process.stdout.close()


def _scoped_absolute(binding, absolute):
    if not isinstance(absolute, str) or not absolute.startswith("/"):
        return None
    target = PurePosixPath(absolute)
    for alias, root in binding["roots"].items():
        try:
            relative = target.relative_to(root["path"])
            path = _relative(relative.as_posix(), directory=True)
            _policy(root, path)
            # Scheduler paths need the same directory boundary checks as files.
            # A log may not exist until the scheduler starts the allocation.
            parent = path.parent if path != PurePosixPath(".") else path
            with _directory(root, parent) as directory:
                if path != PurePosixPath("."):
                    try:
                        info = os.stat(path.name, dir_fd=directory, follow_symlinks=False)
                    except FileNotFoundError:
                        info = None
                    if info is not None and stat.S_ISLNK(info.st_mode):
                        continue
            return {"root": alias, "path": path.as_posix()}
        except (ValueError, ReadError):
            continue
    return None


def _live_job(binding, job_id):
    text = _command(["scontrol", "show", "job", "--oneliner", job_id])
    if text is None:
        return None
    values = dict(re.findall(r"(?:^|\s)([A-Za-z][A-Za-z0-9_]*)=(.*?)(?=\s[A-Za-z][A-Za-z0-9_]*=|$)", text.strip()))
    if values.get("JobId") != job_id:
        return None
    paths = {key: _scoped_absolute(binding, values.get(key)) for key in ("WorkDir", "StdOut", "StdErr")}
    if not any(paths.values()):
        return None
    result = {"job_id": job_id, "state": values.get("JobState", "UNKNOWN"),
              "elapsed": values.get("RunTime"), "time_limit": values.get("TimeLimit"),
              "cpus": values.get("NumCPUs"), "gpu_utilisation": "UNKNOWN",
              "source": "slurm_scontrol", "scope_evidence": paths}
    return result


def _historical_job(binding, request):
    """A readable project receipt proves ownership before accounting is queried."""
    if "root" not in request or "path" not in request:
        reject("JOB_SCOPE_UNKNOWN", "A project submission receipt is required for this historical job")
    root, path = _selection(binding, {**request, "op": "text"})
    if path.name != "submission.json":
        reject("JOB_SCOPE_UNKNOWN", "Select this project's submission.json receipt")
    with _file(root, path) as (fd, info):
        _expected(info, request)
        if info.st_size > MAX_BYTES:
            reject("JOB_SCOPE_UNKNOWN", "The submission receipt is too large")
        try:
            receipt = json.loads(os.pread(fd, MAX_BYTES, 0))
        except (ValueError, UnicodeDecodeError):
            reject("JOB_SCOPE_UNKNOWN", "The submission receipt is not readable JSON")
    if not isinstance(receipt, dict) or str(receipt.get("job_id")) != request["job_id"]:
        reject("JOB_SCOPE_UNKNOWN", "The submission receipt selects another job")
    run_dir = PurePosixPath(root["path"]) / path.parent
    local_run = receipt.get("run_dir") == str(run_dir) and receipt.get("run_id") == run_dir.name
    scoped_log = _scoped_absolute(binding, receipt.get("log"))
    if not local_run or scoped_log is None:
        reject("JOB_SCOPE_UNKNOWN", "The submission must identify its project run directory and scoped log")
    return {"root": request["root"], "path": path.as_posix(), "revision": revision(info),
            "run_id": run_dir.name, "log": scoped_log}


def _jobs(binding, request):
    if binding.get("scheduler") != "slurm":
        reject("SCHEDULER_NOT_CONFIGURED", "This project has no registered Slurm reader")
    if request["op"] == "jobs":
        import pwd
        deadline = time.monotonic() + 8
        limit = request.get("limit", 20)
        if not 1 <= limit <= 40:
            reject("INVALID_ARGUMENT", "Job limit must be from 1 through 40")
        text = _command(["squeue", "--noheader", "--user", pwd.getpwuid(os.getuid()).pw_name,
                         "--format=%i"])
        if text is None:
            reject("SCHEDULER_UNAVAILABLE", "The scheduler did not return current state")
        ids = [line.strip() for line in text.splitlines() if re.fullmatch(r"[1-9][0-9]{0,15}", line.strip())]
        # Limit controller queries. The offset is an index into this observed queue.
        offset = request.get("offset", 0)
        candidates = ids[offset:offset + min(limit * 3, 60)]
        found = []
        consumed = 0
        for job_id in candidates:
            if time.monotonic() >= deadline:
                break
            consumed += 1
            value = _live_job(binding, job_id)
            if value is not None:
                found.append(value)
                if len(found) == limit:
                    break
        end = offset + consumed
        return {"jobs": found, "source": "slurm_live", "offset": offset,
                "next_offset": end if end < len(ids) else None,
                "queue_snapshot_sha256": hashlib.sha256(canonical(ids)).hexdigest(),
                "scope": "registered_project_roots", "gpu_utilisation": "UNKNOWN"}
    job_id = request.get("job_id")
    if not isinstance(job_id, str) or re.fullmatch(r"[1-9][0-9]{0,15}", job_id) is None:
        reject("INVALID_ARGUMENT", "Use a numeric allocation job id")
    live = _live_job(binding, job_id)
    if live is not None:
        return live
    proof = _historical_job(binding, request)
    row = _command(["sacct", "--allocations", "--noheader", "--parsable2", "--jobs", job_id,
                    "--format=JobIDRaw,State,ElapsedRaw,ExitCode,Start,End,AllocCPUS"])
    if row is None:
        reject("SCHEDULER_UNAVAILABLE", "The scheduler did not return accounting state")
    matches = [line.split("|") for line in row.splitlines() if line.split("|", 1)[0] == job_id]
    if len(matches) != 1 or len(matches[0]) < 7:
        return {"job_id": job_id, "state": "UNKNOWN", "source": "slurm_sacct",
                "scope_evidence": proof, "gpu_utilisation": "UNKNOWN"}
    values = matches[0]
    return {"job_id": job_id, "state": values[1], "elapsed_seconds": values[2],
            "exit_code": values[3], "start": values[4], "end": values[5], "cpus": values[6],
            "source": "slurm_sacct", "scope_evidence": proof, "gpu_utilisation": "UNKNOWN"}


def execute(binding, request):
    """Return one bounded read result, with no filesystem or scheduler writes."""
    try:
        validate_binding(binding)
        allowed = {"op", "root", "path", "offset", "limit", "expected_revision", "job_id", "pattern"}
        if not isinstance(request, dict) or set(request) - allowed:
            reject("INVALID_ARGUMENT", "Unknown server read argument")
        operation = request.get("op")
        if operation not in {"list", "stat", "text", "tail", "bytes", "jobs", "job"}:
            reject("INVALID_ARGUMENT", "Unknown server read operation")
        for key in ("offset", "limit"):
            if key in request and (type(request[key]) is not int or request[key] < 0):
                reject("INVALID_ARGUMENT", "Offsets and limits must be nonnegative integers")
        if "expected_revision" in request and (not isinstance(request["expected_revision"], str)
                or re.fullmatch(r"[0-9a-f]{64}", request["expected_revision"]) is None):
            reject("INVALID_ARGUMENT", "Use a complete filesystem revision")
        if operation in {"jobs", "job"}:
            result = _jobs(binding, request)
        else:
            root, path = _selection(binding, request)
            if operation == "list":
                result = _listing(root, path, request)
            elif operation == "stat":
                result = _stat(root, path, request)
            else:
                result = _read(root, path, request)
            result.update({"root": request["root"], "path": path.as_posix()})
        return {"ok": True, "op": operation, "observed_at": utc_now(), **result}
    except ReadError as error:
        return {"ok": False, "error": {"code": error.code, "message": str(error)}, "observed_at": utc_now()}
    except (OSError, ValueError, TypeError):
        return {"ok": False, "error": {"code": "READ_UNAVAILABLE", "message": "Server input could not be read safely"}, "observed_at": utc_now()}


def main():
    try:
        raw = sys.stdin.buffer.read(262145)
        if len(raw) > 262144:
            reject("REQUEST_TOO_LARGE", "The request is too large")
        value = json.loads(raw)
        if not isinstance(value, dict) or set(value) != {"binding", "request"}:
            reject("INVALID_ARGUMENT", "Expected binding and request")
        answer = execute(value["binding"], value["request"])
    except (ReadError, ValueError, TypeError):
        answer = {"ok": False, "error": {"code": "INVALID_REQUEST", "message": "Invalid server read request"}, "observed_at": utc_now()}
    print(json.dumps(answer, separators=(",", ":"), ensure_ascii=False, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
