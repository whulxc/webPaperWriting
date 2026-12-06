"""Current-user defaults for new Codex bindings and verified recovery-task setup."""
from __future__ import annotations

import json
import hashlib
import os
from pathlib import Path, PureWindowsPath
import re
import shutil
import stat
import subprocess
import sys
import sysconfig

from paper_studio.bootstrap.workspace import _atomic
from paper_studio.codex_sessions import service
from paper_studio.codex_sessions.client import windows_executable, windows_path
from paper_studio.security.policy import StudioError, encoded, fail, no_links

SCHEMA = "webpaperwriting.codex-desktop-defaults.v1"
TASK_SCHEMA = "webpaperwriting.codex-recovery-task.v1"
POLICY = "use_current_desktop_profile"
FILE_NAME = "codex-desktop-defaults.json"


def _defaults_path():
    if os.name != "posix":
        fail("WSL_USER_REQUIRED", "Manage desktop defaults from the current WSL user")
    configured = os.environ.get("XDG_CONFIG_HOME")
    base = Path(configured) if configured else Path.home() / ".config"
    return no_links(base / "webPaperWriting" / FILE_NAME)


def _read(path):
    no_links(path)
    if not path.exists():
        return None
    parent = path.parent.stat()
    info = path.stat()
    if (parent.st_uid != os.getuid() or stat.S_IMODE(parent.st_mode) & 0o022
            or not stat.S_ISREG(info.st_mode) or info.st_size > 4096
            or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) & 0o022):
        fail("CODEX_DEFAULTS_INVALID", "Desktop defaults must be a private current-user configuration")
    raw = path.read_bytes()
    try:
        value = json.loads(raw)
    except (ValueError, UnicodeError):
        fail("CODEX_DEFAULTS_INVALID", "Invalid desktop defaults")
    if (not isinstance(value, dict) or set(value) != {"schema", "enabled", "desktop_queue"}
            or value["schema"] != SCHEMA or type(value["enabled"]) is not bool
            or value["desktop_queue"] != (POLICY if value["enabled"] else "off")):
        fail("CODEX_DEFAULTS_INVALID", "Invalid desktop defaults")
    return value


def set_defaults(enabled=None):
    """Only an explicit boolean writes. Discovery never enables or registers anything."""
    if enabled is not None and type(enabled) is not bool:
        fail("INVALID_ARGUMENT", "Desktop defaults require an explicit boolean")
    path = _defaults_path()
    if enabled is None:
        value = _read(path)
    else:
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        no_links(path.parent)
        if (path.parent.stat().st_uid != os.getuid()
                or stat.S_IMODE(path.parent.stat().st_mode) & 0o022):
            fail("CODEX_DEFAULTS_INVALID", "Desktop defaults belong to another user")
        with service._lock(path.with_suffix(".lock")):
            value = {"schema": SCHEMA, "enabled": enabled,
                     "desktop_queue": POLICY if enabled else "off"}
            raw = encoded(value)
            # An explicit selection can repair malformed content, after path and ownership checks.
            same = False
            if path.exists():
                info = path.stat()
                if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid():
                    fail("CODEX_DEFAULTS_INVALID", "Desktop defaults belong to another user")
                same = (info.st_size <= 4096 and not stat.S_IMODE(info.st_mode) & 0o022
                        and path.read_bytes() == raw)
            if not same:
                _atomic(path, raw)
    return {"schema": SCHEMA, "status": "configured" if value is not None else "not_configured",
            "enabled": value["enabled"] if value is not None else False,
            "desktop_queue": value["desktop_queue"] if value is not None else "off",
            "path": str(path), "scope": "current_wsl_user"}


def enabled_for_new_bindings():
    """Call only at a new binding decision, never to overwrite existing project choices."""
    try:
        value = _read(_defaults_path())
        return value is not None and value["enabled"] is True
    except (StudioError, OSError, ValueError):
        return False


def _recovery_script():
    installed = Path(sysconfig.get_path("data")) / "share/webPaperWriting/scripts/install-codex-recovery.ps1"
    root = Path(__file__).resolve().parents[1]
    candidates = [installed]
    if (root / "management/paper_project.py").is_file() and (root / "paper-studio/paper_studio/__init__.py").is_file():
        candidates.extend([root / "scripts/install-codex-recovery.ps1",
                           root / "distribution/public/scripts/install-codex-recovery.ps1"])
    for path in candidates:
        if path.is_file():
            return no_links(path.resolve(strict=True))
    return None


def _paper_project():
    candidates = []
    current = Path(sys.argv[0])
    if current.name == "paper-project" and current.is_absolute():
        candidates.append(current)
    candidates.append(Path(sysconfig.get_path("scripts")) / "paper-project")
    found = shutil.which("paper-project")
    if found:
        candidates.append(Path(found))
    for candidate in candidates:
        if not candidate.is_absolute() or not candidate.is_file() or not os.access(candidate, os.X_OK):
            continue
        resolved = candidate.resolve(strict=True)
        no_links(resolved)
        if any(ord(character) < 32 for character in str(resolved)):
            continue
        return resolved
    return None


def _installer_for_windows(installer, binding):
    """Prefer the same wheel's native Windows asset when WSL exposes its copy over UNC."""
    discovered = windows_path(installer)
    if not discovered.startswith("\\\\"):
        return discovered, None
    cache = no_links(_defaults_path().with_name("windows-recovery-installer.json"))
    candidates = []
    host_python = PureWindowsPath(binding.get("host_python", ""))
    if host_python.drive and host_python.parent.name.casefold() == "scripts":
        candidates.append(str(host_python.parents[1] / "share/webPaperWriting/scripts/install-codex-recovery.ps1"))
    if cache.is_file() and cache.stat().st_uid == os.getuid() and cache.stat().st_size <= 4096:
        candidates.append(json.loads(cache.read_text(encoding="utf-8")).get("path"))
    expected = installer.read_bytes()
    for candidate in candidates:
        if not isinstance(candidate, str) or not re.match(r"^[A-Za-z]:\\", candidate):
            continue
        path = no_links(Path(windows_executable(candidate)))
        if (path.is_file() and path.stat().st_size == len(expected) and path.read_bytes() == expected
                and path.name == "install-codex-recovery.ps1"):
            return candidate, cache
    return discovered, None


def _powershell():
    standard = Path("/mnt/c/Program Files/PowerShell/7/pwsh.exe")
    if standard.is_file():
        return no_links(standard)
    system = Path("/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe")
    if not system.is_file():
        return None
    # Query a fixed current-user KnownFolder location, never PATH or an arbitrary
    # executable supplied by the caller. This probe only inspects the installed
    # Codex runtime. The selected host applies its own existing execution policy.
    probe = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
Import-Module (Join-Path $PSHOME 'Modules\Microsoft.PowerShell.Security\Microsoft.PowerShell.Security.psd1')
Import-Module (Join-Path $PSHOME 'Modules\Microsoft.PowerShell.Utility\Microsoft.PowerShell.Utility.psd1')
$userProfilePath = [Environment]::GetFolderPath('UserProfile')
$relative = '.cache\codex-runtimes\codex-primary-runtime\dependencies\native\powershell\pwsh.exe'
$path = Join-Path $userProfilePath $relative
$result = [ordered]@{profile=$userProfilePath; path=$path; present=$false}
if (Test-Path -LiteralPath $path -PathType Leaf) {
    $signature = Get-AuthenticodeSignature -LiteralPath $path
    $result.present = $true
    $result.signature = [string]$signature.Status
    $result.signer = if ($signature.SignerCertificate) {
        $signature.SignerCertificate.GetNameInfo([Security.Cryptography.X509Certificates.X509NameType]::SimpleName, $false)
    } else { '' }
    $result.sha256 = (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash.ToLowerInvariant()
}
$result | ConvertTo-Json -Compress
"""
    try:
        result = subprocess.run([str(system), "-NoProfile", "-NonInteractive", "-Command", probe],
                                capture_output=True, text=True, encoding="utf-8", timeout=15, check=False)
        if result.returncode != 0 or len(result.stdout) > 16384:
            return system
        value = json.loads(result.stdout.lstrip("\ufeff"))
        profile = PureWindowsPath(value["profile"])
        expected = profile / ".cache/codex-runtimes/codex-primary-runtime/dependencies/native/powershell/pwsh.exe"
        if (not profile.is_absolute() or not re.fullmatch(r"[A-Za-z]:", profile.drive)
                or value.get("path", "").casefold() != str(expected).casefold()
                or value.get("present") is not True or value.get("signature") != "Valid"
                or value.get("signer") != "Microsoft Corporation"
                or not re.fullmatch(r"[0-9a-f]{64}", value.get("sha256", ""))):
            return system
        managed = no_links(Path(windows_executable(value["path"])))
        if managed.is_file() and hashlib.sha256(managed.read_bytes()).hexdigest() == value["sha256"]:
            return managed
    except (StudioError, OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.SubprocessError):
        pass
    return system


def _pending(project_id, reason):
    return {"schema": TASK_SCHEMA, "project_id": project_id, "status": "pending",
            "registered": False, "retryable": True, "reason": reason}


def _receipt(value, project_id, distribution, config_path, paper_project):
    if not isinstance(value, dict):
        return False
    binding, schedule = value.get("binding"), value.get("schedule")
    return (value.get("schema") == TASK_SCHEMA and value.get("action") == "install"
            and value.get("status") in {"installed", "already_installed", "updated"}
            and isinstance(value.get("task_name"), str)
            and re.fullmatch(r"webPaperWriting-CodexRecovery-[0-9a-f]{32}", value["task_name"]) is not None
            and isinstance(binding, dict) and binding.get("schema") == TASK_SCHEMA
            and binding.get("project_id") == project_id
            and binding.get("distribution") == distribution
            and binding.get("connection_config") == config_path
            and binding.get("paper_project") == paper_project
            and isinstance(schedule, dict) and schedule.get("at_current_user_logon") is True
            and schedule.get("run_level") == "Limited" and schedule.get("logon_type") == "Interactive"
            and schedule.get("multiple_instances") == "IgnoreNew")


def register_recovery_task(config_path, project_id):
    """Register the supplied project's current-user task, reporting unsupported setups as pending."""
    if not isinstance(project_id, str) or re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", project_id) is None:
        fail("INVALID_ARGUMENT", "Use a registered project identifier")
    if not isinstance(config_path, (str, Path)):
        fail("INVALID_ARGUMENT", "Use the actual connection configuration path")
    source = Path(config_path)
    if not source.is_absolute() or any(ord(character) < 32 for character in str(source)):
        fail("INVALID_PATH", "An absolute connection configuration path is required")
    source = no_links(source)
    if os.name != "posix":
        return _pending(project_id, "wsl_installation_required")
    distribution = os.environ.get("WSL_DISTRO_NAME")
    if not isinstance(distribution, str) or re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", distribution) is None:
        return _pending(project_id, "current_wsl_distribution_unavailable")
    powershell = _powershell()
    if powershell is None:
        return _pending(project_id, "trusted_windows_powershell_unavailable")
    if not source.is_file() or source.stat().st_size > 1048576:
        return _pending(project_id, "connection_configuration_unavailable")
    try:
        config = json.loads(source.read_bytes())
        projects = [config, *config.get("projects", [])]
        selected = [item for item in projects if isinstance(item, dict) and item.get("project_id") == project_id]
        if len(selected) != 1 or not isinstance(selected[0].get("codex_sessions"), dict):
            return _pending(project_id, "project_codex_binding_unavailable")
        primary = selected[0]["codex_sessions"].get("default_thread_id")
        if primary is not None and (not isinstance(primary, str) or service.THREAD.fullmatch(primary) is None):
            return _pending(project_id, "project_codex_primary_unavailable")
        installer, paper_project = _recovery_script(), _paper_project()
        if installer is None:
            return _pending(project_id, "distributed_recovery_installer_unavailable")
        if paper_project is None:
            return _pending(project_id, "installed_paper_project_unavailable")
        script_path, cache = _installer_for_windows(installer, selected[0]["codex_sessions"])
        command = [str(powershell), "-NoProfile", "-NonInteractive", "-File", script_path,
                   "-Action", "Install", "-Distribution", distribution,
                   "-ConnectionConfig", str(source), "-ProjectId", project_id,
                   "-PaperProjectPath", str(paper_project)]
        result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8",
                                timeout=45, check=False)
        if result.returncode != 0 or len(result.stdout) > 262144:
            return _pending(project_id, "task_registration_failed")
        value = json.loads(result.stdout.lstrip("\ufeff"))
        if not _receipt(value, project_id, distribution, str(source), str(paper_project)):
            return _pending(project_id, "task_registration_receipt_unverified")
        if cache is not None:
            _atomic(cache, encoded({"path": script_path}))
    except (StudioError, OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.SubprocessError):
        return _pending(project_id, "task_registration_unavailable")
    return {"schema": TASK_SCHEMA, "project_id": project_id, "status": value["status"],
            "registered": True, "retryable": False, "task_name": value["task_name"],
            "verification": "installer_readback", "scope": "current_windows_user"}
