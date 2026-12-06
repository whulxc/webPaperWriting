"""Explicit same-user, same-distribution bindings for the native WSL App host."""
from pathlib import Path, PurePosixPath
import hashlib
import os
import platform
import posixpath
import re
import subprocess

from paper_studio.codex_sessions.client import SessionError


def absolute(value):
    return (isinstance(value, str) and value.startswith("/") and not value.startswith("//")
            and posixpath.normpath(value) == value
            and not any(ord(char) < 32 for char in value) and "\\" not in value and ":" not in value)


def validate(binding):
    if not isinstance(binding.get("distribution"), str) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", binding["distribution"]):
        raise SessionError("CONFIG_INVALID", "Register the exact WSL distribution identity")
    for key in ("cwd", "codex_home", "executable", "host_python", "state_root"):
        if not absolute(binding.get(key)):
            raise SessionError("CONFIG_INVALID", "Register canonical Linux host paths")
    if (PurePosixPath(binding["executable"]).name != "codex"
            or not re.fullmatch(r"python(?:3(?:\.\d+)?)?", PurePosixPath(binding["host_python"]).name)):
        raise SessionError("CONFIG_INVALID", "Register the actual native Codex and Python programs")
    if not re.fullmatch(r"[0-9a-f]{64}", str(binding.get("executable_sha256", ""))):
        raise SessionError("CONFIG_INVALID", "A WSL binding requires the exact Codex binary SHA-256")
    project, private = PurePosixPath(binding["cwd"]), PurePosixPath(binding["state_root"])
    if project.is_relative_to(private) or private.is_relative_to(project):
        raise SessionError("CONFIG_INVALID", "Private WSL request state and research files must be separate")


def _distribution(binding):
    current = os.environ.get("WSL_DISTRO_NAME")
    if current:
        return current
    # User systemd services can omit WSL_DISTRO_NAME. Ask WSL's official path
    # translator about the selected Linux home without starting another distro.
    try:
        output = subprocess.run(["/usr/bin/wslpath", "-w", binding["codex_home"]],
                                capture_output=True, text=True, encoding="utf-8", timeout=5, check=True).stdout.rstrip("\r\n")
    except (OSError, UnicodeError, subprocess.SubprocessError) as error:
        raise SessionError("WSL_HOST_REQUIRED", "The registered WSL distribution could not be verified") from error
    match = re.fullmatch(r"\\\\(?:wsl\.localhost|wsl\$)\\([A-Za-z0-9_.-]+)\\[^\r\n]+", output, re.IGNORECASE)
    if match is None:
        raise SessionError("WSL_HOST_REQUIRED", "The registered WSL distribution could not be verified")
    return match[1]


def require_local(binding):
    """A Linux-looking path never authorises a different host, user or distro."""
    if os.name != "posix" or platform.system() != "Linux" or "microsoft" not in platform.release().casefold():
        raise SessionError("WSL_HOST_REQUIRED", "Use this project's registered native WSL host")
    if _distribution(binding) != binding["distribution"]:
        raise SessionError("APP_HOST_MISMATCH", "The current WSL distribution differs from the registered host")
    home = Path(binding["codex_home"])
    if not home.is_dir() or home.is_symlink() or home.stat().st_uid != os.geteuid():
        raise SessionError("APP_HOST_MISMATCH", "The registered Codex home does not belong to this WSL user")
    sqlite = os.environ.get("CODEX_SQLITE_HOME")
    if sqlite is not None and sqlite != binding["codex_home"]:
        raise SessionError("APP_HOST_MISMATCH", "An inherited SQLite home differs from the registered Codex home")


def check_program(binding):
    require_local(binding)
    for key in ("codex_home", "executable", "host_python"):
        path = Path(binding[key])
        if any(part.is_symlink() for part in (path, *path.parents)):
            raise SessionError("APP_HOST_UNAVAILABLE", "Registered native host paths must not traverse symbolic links")
        if key != "codex_home" and (not path.is_file() or not os.access(path, os.X_OK)):
            raise SessionError("APP_HOST_UNAVAILABLE", "The registered native host program is unavailable")
    with Path(binding["executable"]).open("rb") as stream:
        actual = hashlib.file_digest(stream, "sha256").hexdigest()
    if actual != binding["executable_sha256"]:
        raise SessionError("APP_BINARY_CHANGED", "Verify the updated native App binary before continuing")


def verify_initialized(binding, response):
    if (response.get("platformFamily") != "unix"
            or response.get("platformOs") not in {None, "linux"}
            or response.get("codexHome") != binding["codex_home"]):
        raise SessionError("APP_HOST_MISMATCH", "The native app server resolved another Linux host or Codex home")
