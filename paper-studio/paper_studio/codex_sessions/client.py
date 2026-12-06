"""Official JSON-RPC client and the fixed WSL-to-Windows program bridge."""
from __future__ import annotations

import json
import ntpath
import os
from pathlib import Path
import queue
import re
import subprocess
import threading
import time


class SessionError(ValueError):
    def __init__(self, code, message, **details):
        self.code = code
        self.details = details
        super().__init__(message)


def windows_path(path):
    value = str(path)
    if re.match(r"^[A-Za-z]:[\\/]", value) or value.startswith("\\\\"):
        return value
    if value.startswith("/mnt/") and len(value) > 7 and value[6] == "/":
        return value[5].upper() + ":\\" + value[7:].replace("/", "\\")
    distro = os.environ.get("WSL_DISTRO_NAME")
    if value.startswith("/") and distro and re.fullmatch(r"[A-Za-z0-9_.-]+", distro):
        return "\\\\wsl.localhost\\" + distro + value.replace("/", "\\")
    if value.startswith("/") and os.name == "posix":
        # WSL systemd services can lack WSL_DISTRO_NAME. Use this host's own translator.
        try:
            mapped = subprocess.run(["/usr/bin/wslpath", "-w", value], capture_output=True, text=True,
                                    encoding="utf-8", timeout=5, check=True).stdout.rstrip("\r\n")
        except (OSError, UnicodeError, subprocess.SubprocessError):
            mapped = ""
        if re.fullmatch(r"\\\\(?:wsl\.localhost|wsl\$)\\[a-zA-Z0-9_.-]+\\[^\r\n]+", mapped, flags=re.IGNORECASE):
            return mapped
    raise SessionError("WINDOWS_HOST_REQUIRED", "This binding requires the registered Windows host")


def windows_executable(value):
    if os.name == "nt":
        return value
    if re.match(r"^[A-Za-z]:\\", value):
        return "/mnt/" + value[0].lower() + "/" + value[3:].replace("\\", "/")
    raise SessionError("WINDOWS_HOST_REQUIRED", "Use a registered Windows program")


def host_call(binding, operation, arguments):
    """Call only this package's fixed Windows helper, without a shell."""
    script = windows_path(Path(__file__).resolve().with_name("service.py"))
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    payload = {"binding": binding, "operation": operation, "arguments": arguments}
    try:
        result = subprocess.run([windows_executable(binding["host_python"]), "-B", script, "--host-call"],
                                input=json.dumps(payload, ensure_ascii=True), stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, text=True, encoding="utf-8", timeout=40, env=env)
        if result.returncode or len(result.stdout) > 262144:
            raise SessionError("APP_HOST_UNAVAILABLE", "The Windows Codex host did not return a response")
        value = json.loads(result.stdout)
    except (OSError, subprocess.TimeoutExpired, ValueError) as error:
        if isinstance(error, SessionError):
            raise
        raise SessionError("APP_HOST_UNAVAILABLE", "The Windows Codex host is unavailable") from error
    if not value.get("ok"):
        fault = value.get("error", {})
        raise SessionError(fault.get("code", "APP_HOST_UNAVAILABLE"), fault.get("message", "Codex host request failed"),
                           **fault.get("details", {}))
    return value["result"]


class RpcClient:
    """Own a stdio client on the explicitly registered native App host."""

    def __init__(self, binding, *, catalog=False, owner_proxy=False):
        self.binding = binding
        native_wsl = binding.get("host") == "wsl-app"
        if native_wsl:
            from paper_studio.codex_sessions.wsl_host import require_local
            require_local(binding)
        # The official Apps collection can emit a multi-megabyte metadata frame.
        self.frame_limit = (8 if catalog else 2) * 1024 * 1024
        self.messages = queue.Queue(maxsize=8192)
        self.events = []
        self.sequence = 0
        env = os.environ.copy()
        env["CODEX_HOME"] = binding["codex_home"]
        options = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}
        try:
            self.process = subprocess.Popen([binding["executable"], "app-server", "proxy" if owner_proxy else "--stdio"],
                                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                            text=True, encoding="utf-8", env=env, **options)
        except OSError as error:
            raise SessionError("APP_SERVER_UNAVAILABLE", "The registered Codex app binary could not start") from error
        threading.Thread(target=self._read, daemon=True).start()
        try:
            response = self.call("initialize", {"clientInfo": {"name": "webpaperwriting_project_bridge", "version": "1.0.0"},
                                                 "capabilities": {"experimentalApi": True}})
            if native_wsl:
                from paper_studio.codex_sessions.wsl_host import verify_initialized
                verify_initialized(binding, response)
            elif (response.get("platformFamily") != "windows"
                  or ntpath.normcase(response.get("codexHome", "")) != ntpath.normcase(binding["codex_home"])):
                raise SessionError("APP_HOST_MISMATCH", "The app server resolved another host or Codex home")
            self.notify("initialized", {})
        except BaseException:
            self.close()
            raise

    def _read(self):
        try:
            while True:
                line = self.process.stdout.readline(self.frame_limit + 1)
                if not line or len(line) > self.frame_limit:
                    break
                value = json.loads(line)
                self.messages.put(value, timeout=1)
        except (ValueError, OSError, queue.Full):
            pass
        finally:
            try:
                self.messages.put_nowait(None)
            except queue.Full:
                pass

    def notify(self, method, params):
        self.process.stdin.write(json.dumps({"method": method, "params": params}, ensure_ascii=True) + "\n")
        self.process.stdin.flush()

    def call(self, method, params, timeout=20):
        self.sequence += 1
        request_id = self.sequence
        self.process.stdin.write(json.dumps({"id": request_id, "method": method, "params": params}, ensure_ascii=True) + "\n")
        self.process.stdin.flush()
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            try:
                message = self.messages.get(timeout=max(.01, end - time.monotonic()))
            except queue.Empty:
                break
            if message is None:
                raise SessionError("APP_CONNECTION_CLOSED", "The Codex app connection closed")
            if message.get("id") == request_id and "method" not in message:
                if "error" in message:
                    text = str(message["error"].get("message", "")).casefold()
                    thread_rpc = method in {"thread/resume", "turn/start"}
                    owner_rejected = (
                        re.search(r"\bhas (?:an? )?active writer\b", text) is not None
                        or re.search(r"\bwriter lock (?:is )?(?:held|owned) by "
                                     r"(?:another|a different) (?:process|client|session)\b", text) is not None)
                    if thread_rpc and owner_rejected:
                        code, kind = "APP_WRITER_OWNED", "official_writer_ownership"
                    elif thread_rpc and "already running" in text:
                        code, kind = "THREAD_BUSY", "official_running_turn"
                    else:
                        code, kind = "APP_RPC_REJECTED", "official_rpc_rejection"
                    raise SessionError(code, "Codex rejected this operation; inspect the recorded delivery stage",
                                       delivery_stage=method, error_kind=kind, rpc_rejected=True)
                return message["result"]
            self.events.append(message)
        raise SessionError("APP_REQUEST_UNCERTAIN", "The Codex response is pending; reconcile this request before retrying")

    def event(self, timeout=1):
        if self.events:
            return self.events.pop(0)
        try:
            return self.messages.get(timeout=timeout)
        except queue.Empty:
            return {}

    def close(self):
        if getattr(self, "process", None) is None:
            return
        self.process.terminate()
        try:
            self.process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.process.kill()
        for stream in (self.process.stdin, self.process.stdout):
            stream.close()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()
