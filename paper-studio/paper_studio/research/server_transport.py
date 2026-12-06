"""Host-owned OpenSSH transport for the fixed read-only server worker."""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shlex
import shutil
import stat
import subprocess
import tempfile
import threading
import time

from paper_studio.research.server_binding import validate, validate_request, worker_binding
from paper_studio.security.policy import StudioError, atomic_json, encoded, fail, no_links

MAX_REQUEST = 256 * 1024
MAX_RESPONSE = 512 * 1024
MAX_STDERR = 2048
BOOTSTRAP = """import contextlib, datetime, io, json, sys
try:
    raw = sys.stdin.buffer.read(262145)
    if len(raw) > 262144:
        raise ValueError('request size')
    value = json.loads(raw)
    scope = {'__name__': 'paper_server_worker'}
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        exec(compile(value['source'], '<project-server-reader>', 'exec'), scope)
        result = scope['execute'](value['binding'], value['request'])
    reply = json.dumps(result, ensure_ascii=False, allow_nan=False, separators=(',', ':'))
    if len(reply.encode('utf-8')) > 524288:
        raise ValueError('response size')
except BaseException:
    reply = json.dumps({'ok': False, 'error': {'code': 'SERVER_READ_FAILED', 'message': 'Server read could not be completed'}, 'observed_at': datetime.datetime.now(datetime.timezone.utc).isoformat()})
print(reply)
"""


def _utc():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _run(argv, payload, timeout, maximum=MAX_RESPONSE):
    """Bound output while reading both pipes and writing stdin concurrently."""
    try:
        process = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, shell=False)
    except OSError:
        fail("SERVER_UNAVAILABLE", "The registered server transport could not be started")
    output, errors = bytearray(), bytearray()
    oversized = threading.Event()

    def receive(stream, target, limit):
        try:
            while True:
                block = stream.read(8192)
                if not block:
                    return
                if len(target) + len(block) > limit:
                    oversized.set()
                    process.kill()
                    return
                target.extend(block)
        except (OSError, ValueError):
            return

    def send():
        try:
            process.stdin.write(payload)
            process.stdin.close()
        except (BrokenPipeError, OSError, ValueError):
            return

    readers = [threading.Thread(target=receive, args=(process.stdout, output, maximum), daemon=True),
               threading.Thread(target=receive, args=(process.stderr, errors, MAX_STDERR), daemon=True),
               threading.Thread(target=send, daemon=True)]
    for reader in readers:
        reader.start()
    try:
        returncode = process.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()
        fail("SERVER_TIMEOUT", "The registered server did not finish the read in time")
    finally:
        for reader in readers:
            reader.join(timeout=1)
    if oversized.is_set():
        fail("SERVER_RESPONSE_TOO_LARGE", "The server response exceeded the read limit")
    # stderr may contain SSH configuration or private paths. It stays local.
    return returncode, bytes(output)


def _private_directory(path):
    no_links(path)
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    no_links(path)
    info = path.stat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        fail("SERVER_TRANSPORT_STATE_INVALID", "Server transport needs a private owner-only directory")
    return path


@contextmanager
def _lock(directory):
    import fcntl
    path = no_links(directory / "query.lock")
    descriptor = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    expires = time.monotonic() + 2
    try:
        while True:
            try:
                fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= expires:
                    fail("SERVER_BUSY", "Another read for this project is in progress", retry_after_seconds=2)
                time.sleep(.02)
        yield
    finally:
        fcntl.flock(descriptor, fcntl.LOCK_UN)
        os.close(descriptor)


def _argv(binding, socket):
    executable = shutil.which("ssh")
    if executable is None:
        fail("SERVER_UNAVAILABLE", "OpenSSH is unavailable on this host")
    argv = [executable, "-T"]
    if binding.get("ssh_config"):
        argv.extend(["-F", binding["ssh_config"]])
    for setting in ("BatchMode=yes", "StrictHostKeyChecking=yes", "ForwardAgent=no",
                    "ForwardX11=no", "ClearAllForwardings=yes", "PermitLocalCommand=no",
                    "RequestTTY=no", "PasswordAuthentication=no", "KbdInteractiveAuthentication=no",
                    "ConnectionAttempts=1", "ConnectTimeout=8", "ServerAliveInterval=5",
                    "ServerAliveCountMax=1", "LogLevel=ERROR", "ControlMaster=auto",
                    "ControlPersist=90", "ControlPath=" + str(socket).replace("%", "%%")):
        argv.extend(["-o", setting])
    return argv


def _json(raw):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("duplicate field")
            result[key] = value
        return result
    return json.loads(raw, object_pairs_hook=unique,
                      parse_constant=lambda _: (_ for _ in ()).throw(ValueError("nonfinite value")))


def query(cfg, request):
    """Perform a fresh scoped read. Reuse only the authenticated SSH connection."""
    binding = validate(cfg.get("server_read"), cfg["project_id"])
    if binding is None:
        fail("SERVER_NOT_CONFIGURED", "This project has no server read binding")
    request = validate_request(request, binding)
    if os.name != "posix" or not hasattr(os, "O_NOFOLLOW"):
        fail("SERVER_UNAVAILABLE", "The server read transport requires its registered POSIX gateway")
    worker = no_links(Path(__file__).with_name("server_worker.py"))
    source = worker.read_text(encoding="utf-8")
    payload = encoded({"source": source, "binding": worker_binding(binding), "request": request})
    if len(payload) > MAX_REQUEST:
        fail("SERVER_REQUEST_TOO_LARGE", "The registered reader or request exceeded its limit")
    fingerprint = hashlib.sha256(encoded({"binding": binding, "state_root": cfg["state_root"],
                                         "config_revision": cfg.get("_config_revision")})).hexdigest()[:24]
    state = no_links(Path(cfg["state_root"])) / "server-read" / fingerprint
    directory = _private_directory(state)
    control_parent = no_links(Path(binding["control_root"])) if binding.get("control_root") else directory
    if not binding.get("control_root") and len(os.fsencode(control_parent / ("p-" + fingerprint) / "c")) > 100:
        # SSH sockets need a short POSIX runtime path. No research files live here.
        control_parent = _private_directory(Path(tempfile.gettempdir()) / ("webpaper-ssh-" + str(os.getuid())))
    control = _private_directory(control_parent / ("p-" + fingerprint)) / "c"
    if len(os.fsencode(control)) > 100:
        fail("SERVER_TRANSPORT_STATE_INVALID", "Register a shorter private control_root for this project")
    clock = directory / "connection.json"
    with _lock(directory):
        argv = _argv(binding, control)
        # -O check talks to the local control socket and never starts a connection.
        exists = control.exists()
        reuse = False
        if exists:
            result, _ = _run([*argv, "-O", "check", "--", binding["ssh_host"]], b"", 5, 4096)
            reuse = result == 0
        if not reuse:
            previous = 0
            if clock.exists():
                try:
                    previous = _json(no_links(clock).read_bytes())["attempted_at"]
                    if type(previous) not in (int, float) or not 0 <= previous < 10 ** 12:
                        raise ValueError("clock")
                except (KeyError, ValueError, TypeError, OSError):
                    fail("SERVER_TRANSPORT_STATE_INVALID", "The server connection receipt is invalid")
            now = time.time()
            wait = binding["min_interval_seconds"] - (now - previous)
            if wait > 0:
                fail("SERVER_CONNECTION_COOLDOWN", "The next new server connection is not yet due",
                     retry_after_seconds=max(1, int(wait + .999)))
            atomic_json(clock, {"attempted_at": now})
        command = "python3 -I -B -c " + shlex.quote(BOOTSTRAP)
        code, raw = _run([*argv, "--", binding["ssh_host"], command], payload, binding["timeout_seconds"])
        if code:
            fail("SERVER_UNAVAILABLE", "The registered server connection could not complete the read")
        try:
            result = _json(raw)
            if not isinstance(result, dict) or type(result.get("ok")) is not bool:
                raise ValueError("response")
            observed = result["observed_at"]
            if not isinstance(observed, str) or datetime.fromisoformat(observed.replace("Z", "+00:00")).tzinfo is None:
                raise ValueError("timestamp")
        except (KeyError, ValueError, TypeError, UnicodeError):
            fail("SERVER_RESPONSE_INVALID", "The registered server returned an invalid read receipt")
        if not result["ok"]:
            error = result.get("error", {})
            codes = {"INVALID_ARGUMENT", "PATH_DENIED", "NOT_FOUND", "REVISION_CONFLICT",
                     "BINARY_INPUT", "READ_UNAVAILABLE", "JOB_NOT_FOUND", "SCHEDULER_UNAVAILABLE",
                     "SERVER_READ_FAILED", "RESPONSE_TOO_LARGE", "FILE_CHANGED", "JOB_DENIED",
                     "JOB_SCOPE_UNKNOWN", "SCHEDULER_NOT_CONFIGURED", "TEXT_ENCODING", "ROOT_DENIED",
                     "INVALID_PATH", "BINDING_INVALID"}
            code = error.get("code") if isinstance(error, dict) else None
            fail(code if code in codes else "SERVER_READ_FAILED", "The server could not read the selected project item",
                 observed_at=observed)
        return {**result, "project_id": cfg["project_id"], "live": True, "cached": False,
                "transport": "project_bound_ssh", "connection_reused": reuse,
                "received_at": _utc()}
