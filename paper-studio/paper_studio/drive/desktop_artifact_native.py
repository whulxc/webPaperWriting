"""Windows DriveFS artifact transport with pinned paths and exact item IDs.

The signed-in desktop mount supplies non-secret :user.drive.id metadata.
Credentials and DriveFS databases are never opened. Cloud download verification
remains a separate provider observation from a locally synchronized file.
"""
from __future__ import annotations

import base64
import hashlib
import json
import math
import ntpath
import os
import re
import subprocess

from paper_studio.drive import desktop_copy
from paper_studio.security.policy import fail


MAX_BYTES = 64 * 1024**2
ID_PATTERN = re.compile(r"(?!local-)[A-Za-z0-9_-]{1,200}\Z", re.IGNORECASE)
SHA_PATTERN = re.compile(r"[0-9a-f]{64}\Z")

_NATIVE_EXTENSION = r'''
public sealed class DesktopArtifactEntry {
    public string relative_path { get; set; }
    public string file_id { get; set; }
    public bool directory { get; set; }
}
public sealed class DesktopArtifactReceipt {
    public string windows_path { get; set; }
    public string project_directory { get; set; }
    public string project_folder_id { get; set; }
    public string file_id { get; set; }
    public string parent_id { get; set; }
    public string sha256 { get; set; }
    public long bytes { get; set; }
    public string data_base64 { get; set; }
    public List<DesktopArtifactEntry> ancestry { get; set; }
    public bool drivefs_identity_verified { get; set; }
}
public static partial class DesktopCopyNative {
    static string ItemId(string path) {
        string id;
        using (SafeFileHandle metadata = CreateFile(path + ":user.drive.id", Read,
                ShareRead | ShareWrite, IntPtr.Zero, OpenExisting, OpenReparsePoint, IntPtr.Zero)) {
            if (metadata.IsInvalid) {
                Reject("DESKTOP_SYNC_PENDING", "DriveFS has not assigned an item ID; retry this exact request after synchronization");
                return null;
            }
            using (FileStream stream = new FileStream(metadata, FileAccess.Read)) {
                if (stream.Length < 1 || stream.Length > 200)
                    Reject("DESKTOP_IDENTITY_UNAVAILABLE", "DriveFS metadata has an invalid length");
                using (StreamReader reader = new StreamReader(stream, new UTF8Encoding(false, true)))
                    id = reader.ReadToEnd();
            }
        }
        if (id.StartsWith("local-", StringComparison.OrdinalIgnoreCase))
            Reject("DESKTOP_SYNC_PENDING", "DriveFS item has a temporary local ID; retry after cloud synchronization");
        if (!Regex.IsMatch(id, @"\A[A-Za-z0-9_-]{1,200}\z"))
            Reject("DESKTOP_IDENTITY_UNAVAILABLE", "DriveFS returned an invalid item identity");
        return id;
    }

    static List<DesktopArtifactEntry> PinProject(string project, string expectedProjectId,
            List<SafeFileHandle> pins) {
        Segment(project);
        if (expectedProjectId == null || expectedProjectId.StartsWith("local-", StringComparison.OrdinalIgnoreCase)
                || !Regex.IsMatch(expectedProjectId, @"\A[A-Za-z0-9_-]{1,200}\z"))
            Reject("DRIVE_FOLDER_DENIED", "The bound Drive project folder must have a stable cloud ID");
        uint volumeFlags;
        VerifyDrive(out volumeFlags);
        PinRoot(Root, pins);
        string projectPath = Path.Combine(Root, project);
        PinDirectory(projectPath, false, pins);
        string projectId = ItemId(projectPath);
        if (projectId != expectedProjectId)
            Reject("DRIVE_FOLDER_DENIED", "The desktop project directory belongs to another Google Drive folder");
        return new List<DesktopArtifactEntry> {
            new DesktopArtifactEntry { relative_path="", file_id=projectId, directory=true }
        };
    }

    public static DesktopArtifactReceipt ReadArtifact(string project, string expectedProjectId,
            string relative, string expectedId, string expectedSha, bool includeBytes) {
        if (!String.IsNullOrEmpty(expectedId) && (expectedId.StartsWith("local-", StringComparison.OrdinalIgnoreCase)
                || !Regex.IsMatch(expectedId, @"\A[A-Za-z0-9_-]{1,200}\z")))
            Reject("DRIVE_FILE_ID_MISMATCH", "The requested file must have a stable cloud ID");
        if (relative == null || relative.Length > 600 || relative.Contains("\\") || relative.StartsWith("/")
                || relative.EndsWith("/") || relative.Contains("//"))
            Reject("PATH_DENIED", "A bounded project-relative Drive path is required");
        string[] parts = relative.Split('/');
        if (parts.Length < 1 || parts.Length > 12)
            Reject("PATH_DENIED", "Drive artifact nesting exceeds its limit");
        foreach (string part in parts) Segment(part);
        List<SafeFileHandle> pins = new List<SafeFileHandle>();
        try {
            List<DesktopArtifactEntry> ancestry = PinProject(project, expectedProjectId, pins);
            string current = Path.Combine(Root, project);
            string logical = "";
            for (int index=0; index<parts.Length-1; index++) {
                current = Path.Combine(current, parts[index]);
                logical += (logical.Length == 0 ? "" : "/") + parts[index];
                PinDirectory(current, false, pins);
                ancestry.Add(new DesktopArtifactEntry {
                    relative_path=logical, file_id=ItemId(current), directory=true
                });
            }
            string path = Path.Combine(current, parts[parts.Length-1]);
            if (path.Length > 240) Reject("PATH_DENIED", "The controlled path exceeds the Windows path bound");
            SafeFileHandle handle = CreateFile(path, Read, ShareRead, IntPtr.Zero, OpenExisting, OpenReparsePoint, IntPtr.Zero);
            if (handle.IsInvalid) {
                int code = Marshal.GetLastWin32Error();
                handle.Dispose();
                if (code == 2 || code == 3)
                    Reject("DESKTOP_SYNC_PENDING", "The requested artifact is not present in the bound desktop tree");
                throw new Win32Exception(code);
            }
            using (handle) {
                VerifyHandle(handle, path, false, true);
                using (FileStream stream = new FileStream(handle, FileAccess.Read)) {
                    if (stream.Length < 1 || stream.Length > 64 * 1024 * 1024)
                        Reject("INPUT_LIMIT", "Desktop artifacts must contain 1 byte to 64 MiB");
                    string id = ItemId(path);
                    if (!String.IsNullOrEmpty(expectedId) && id != expectedId)
                        Reject("DRIVE_FILE_ID_MISMATCH", "The desktop file ID differs from the requested cloud file");
                    string actualSha = StreamHash(stream);
                    if (!String.IsNullOrEmpty(expectedSha) && actualSha != expectedSha)
                        Reject("REVISION_CONFLICT", "The synchronized bytes differ from the expected SHA256");
                    byte[] bytes = null;
                    if (includeBytes) {
                        stream.Position = 0;
                        using (MemoryStream memory = new MemoryStream()) {
                            stream.CopyTo(memory);
                            bytes = memory.ToArray();
                        }
                        if (Hash(bytes) != actualSha)
                            Reject("REVISION_CONFLICT", "The source changed while its bytes were captured");
                    }
                    VerifyHandle(handle, path, false, true);
                    ancestry.Add(new DesktopArtifactEntry { relative_path=relative, file_id=id, directory=false });
                    return new DesktopArtifactReceipt {
                        windows_path=path, project_directory=project, project_folder_id=expectedProjectId,
                        file_id=id, parent_id=ancestry[ancestry.Count-2].file_id, sha256=actualSha,
                        bytes=stream.Length, data_base64=includeBytes ? Convert.ToBase64String(bytes) : null,
                        ancestry=ancestry, drivefs_identity_verified=true
                    };
                }
            }
        } finally {
            for (int index=pins.Count-1; index>=0; index--) pins[index].Dispose();
        }
    }

    public static DesktopCopyReceipt CopyArtifact(byte[] data, string expected, string project,
            string expectedProjectId, string version, string filename, int timeout) {
        List<SafeFileHandle> pins = new List<SafeFileHandle>();
        try {
            PinProject(project, expectedProjectId, pins);
            uint flags;
            bool allowMissingLinkCount = VerifyDrive(out flags);
            DesktopCopyReceipt result = CopyTypedUnderRoot(Root, data, expected, project,
                version, filename, timeout, allowMissingLinkCount, false);
            result.volume_label = "Google Drive"; result.filesystem = "FAT32";
            result.volume_flags = flags; result.hard_links_supported = !allowMissingLinkCount;
            return result;
        } finally {
            for (int index=pins.Count-1; index>=0; index--) pins[index].Dispose();
        }
    }
}
'''

_POWERSHELL = r'''
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Console]::InputEncoding = [Text.UTF8Encoding]::new($false)
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
try {
    $request = [Console]::In.ReadToEnd() | ConvertFrom-Json
    Add-Type -TypeDefinition ([string]$request.native_source)
    if ($request.action -eq 'read') {
        $expectedId = $null
        $expectedSha = $null
        if ($null -ne $request.file_id) { $expectedId = [string]$request.file_id }
        if ($null -ne $request.sha256) { $expectedSha = [string]$request.sha256 }
        [DesktopCopyNative]::ReadArtifact([string]$request.project_directory,
            [string]$request.project_folder_id, [string]$request.path,
            $expectedId, $expectedSha, [bool]$request.include_bytes) | ConvertTo-Json -Depth 10 -Compress
    } elseif ($request.action -eq 'copy') {
        [DesktopCopyNative]::CopyArtifact([Convert]::FromBase64String($request.data_base64),
            [string]$request.sha256, [string]$request.project_directory, [string]$request.project_folder_id,
            [string]$request.version, [string]$request.filename, [int]$request.timeout_ms) |
            ConvertTo-Json -Depth 10 -Compress
    } else { throw 'Invalid desktop transport action' }
} catch {
    $failure=$_.Exception
    while ($null -ne $failure.InnerException) { $failure=$failure.InnerException }
    $code='DESKTOP_COPY_FAILED'
    if ($failure.GetType().Name -eq 'DesktopCopyFailure') { $code=$failure.Code }
    if ($failure -is [System.ComponentModel.Win32Exception]) {
        if ($failure.NativeErrorCode -in @(2, 3)) { $code='DESKTOP_SYNC_PENDING' }
        if ($failure.NativeErrorCode -eq 5) { $code='DESKTOP_PERMISSION_DENIED' }
        if ($failure.NativeErrorCode -eq 32) { $code='DESKTOP_FILE_BUSY' }
    }
    @{error=@{code=$code;message=$failure.Message}} | ConvertTo-Json -Compress
    exit 1
}
'''
_ENCODED = base64.b64encode(_POWERSHELL.encode("utf-16-le")).decode("ascii")


def validate_relative(path):
    if not isinstance(path, str) or len(path) > 600 or "\\" in path:
        fail("PATH_DENIED", "A bounded project-relative Drive path is required")
    parts = path.split("/")
    if not 1 <= len(parts) <= 12:
        fail("PATH_DENIED", "Drive artifact nesting exceeds its limit")
    for part in parts:
        desktop_copy.validate_segment(part)
    return path


def _identity(value, kind):
    pattern = SHA_PATTERN if kind == "sha256" else ID_PATTERN
    if not isinstance(value, str) or not pattern.fullmatch(value):
        fail("INVALID_ARGUMENT", "A valid " + kind + " is required")
    return value


def validate_receipt_cloud_ids(receipt):
    """Reject transient DriveFS IDs before a receipt may expose any cloud link."""
    if not isinstance(receipt, dict):
        fail("ARTIFACT_TAMPERED", "The desktop identity receipt must be an object")
    chain = receipt.get("ancestry")
    if not isinstance(chain, list) or not chain or any(not isinstance(item, dict) for item in chain):
        fail("ARTIFACT_TAMPERED", "The desktop identity ancestry must contain verified entries")
    identities = [receipt.get(key) for key in ("project_folder_id", "parent_id", "file_id")]
    identities.extend(item.get("file_id") for item in chain)
    for identity in identities:
        if identity is None or identity == "":
            fail("DESKTOP_SYNC_PENDING", "DriveFS has not assigned a stable cloud item ID; retry after synchronization")
        if isinstance(identity, str) and identity.lower().startswith("local-"):
            fail("DESKTOP_SYNC_PENDING", "DriveFS item has a temporary local ID; retry after cloud synchronization")
        if not isinstance(identity, str) or not ID_PATTERN.fullmatch(identity):
            fail("ARTIFACT_TAMPERED", "The desktop receipt is missing a stable cloud item identity")


def _request(values, timeout_seconds=120):
    if (isinstance(timeout_seconds, bool) or not isinstance(timeout_seconds, (int, float))
            or not math.isfinite(timeout_seconds) or not 1 <= timeout_seconds <= 300):
        fail("INVALID_ARGUMENT", "Desktop artifact timeout must be from 1 to 300 seconds")
    native = desktop_copy._NATIVE_SOURCE.replace(
        "public static class DesktopCopyNative {", "public static partial class DesktopCopyNative {", 1)
    payload = {
        **values, "native_source": native + _NATIVE_EXTENSION,
        "timeout_ms": max(1, int(timeout_seconds * 1000) - 1000),
    }
    executable = (r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe" if os.name == "nt"
                  else "/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe")
    command = [executable, "-NoProfile", "-NonInteractive", "-EncodedCommand", _ENCODED]
    try:
        completed = subprocess.run(command, input=json.dumps(payload).encode("ascii"),
                                   capture_output=True, timeout=timeout_seconds, check=False)
    except subprocess.TimeoutExpired:
        fail("DESKTOP_COPY_TIMEOUT", "The desktop operation exceeded its deadline; retry the exact same request")
    except OSError:
        fail("DESKTOP_COPY_UNAVAILABLE", "The Windows desktop bridge is unavailable to this service")
    try:
        result = json.loads(completed.stdout.decode("utf-8-sig"))
    except (UnicodeError, ValueError):
        fail("DESKTOP_COPY_FAILED", "The desktop bridge returned no valid receipt",
             returncode=completed.returncode,
             diagnostics=completed.stderr.decode("utf-8", errors="replace")[:1600])
    if not isinstance(result, dict):
        fail("DESKTOP_COPY_FAILED", "The desktop bridge returned an invalid receipt")
    if "error" in result:
        error = result["error"]
        allowed = {
            "PATH_DENIED", "INPUT_LIMIT", "REVISION_CONFLICT", "ARTIFACT_TAMPERED",
            "DESKTOP_COPY_UNAVAILABLE", "DESKTOP_COPY_BUSY", "DESKTOP_COPY_UNSUPPORTED",
            "DESKTOP_COPY_FAILED", "DESKTOP_SYNC_PENDING", "DESKTOP_IDENTITY_UNAVAILABLE",
            "DRIVE_FOLDER_DENIED", "DRIVE_FILE_ID_MISMATCH", "DESKTOP_PERMISSION_DENIED", "DESKTOP_FILE_BUSY",
        }
        code = error.get("code") if isinstance(error, dict) else None
        fail(code if code in allowed else "DESKTOP_COPY_FAILED",
             error.get("message", "The desktop transport failed") if isinstance(error, dict)
             else "The desktop transport failed")
    if completed.returncode:
        fail("DESKTOP_COPY_FAILED", "The desktop bridge failed without an error receipt")
    return result


def read(project_directory, project_folder_id, path, *, file_id=None, expected_sha256=None,
         include_bytes=False, timeout_seconds=120):
    desktop_copy.validate_project_directory(project_directory)
    _identity(project_folder_id, "file_id")
    validate_relative(path)
    if file_id is not None:
        _identity(file_id, "file_id")
    if expected_sha256 is not None:
        _identity(expected_sha256, "sha256")
    if type(include_bytes) is not bool:
        fail("INVALID_ARGUMENT", "include_bytes must be a boolean")
    result = _request({
        "action": "read", "project_directory": project_directory, "project_folder_id": project_folder_id,
        "path": path, "file_id": file_id, "sha256": expected_sha256, "include_bytes": include_bytes,
    }, timeout_seconds)
    validate_receipt_cloud_ids(result)
    expected_path = ntpath.join(desktop_copy.DRIVE_ROOT, project_directory, *path.split("/"))
    chain = result.get("ancestry")
    if (result.get("drivefs_identity_verified") is not True or result.get("windows_path") != expected_path
            or result.get("project_directory") != project_directory
            or result.get("project_folder_id") != project_folder_id
            or not ID_PATTERN.fullmatch(str(result.get("file_id", "")))
            or not SHA_PATTERN.fullmatch(str(result.get("sha256", "")))
            or type(result.get("bytes")) is not int or not 1 <= result["bytes"] <= MAX_BYTES
            or not isinstance(chain, list) or len(chain) != len(path.split("/")) + 1
            or chain[0] != {"relative_path": "", "file_id": project_folder_id, "directory": True}
            or chain[-1] != {"relative_path": path, "file_id": result["file_id"], "directory": False}
            or result.get("parent_id") != chain[-2]["file_id"]):
        fail("ARTIFACT_TAMPERED", "Desktop source identity receipt differs from the bound request")
    if file_id is not None and result["file_id"] != file_id:
        fail("DRIVE_FILE_ID_MISMATCH", "Desktop source identity differs from the expected file ID")
    if expected_sha256 is not None and result["sha256"] != expected_sha256:
        fail("REVISION_CONFLICT", "Desktop source identity differs from the expected SHA256")
    for index, item in enumerate(chain[1:-1], 1):
        if (item != {"relative_path": "/".join(path.split("/")[:index]),
                     "file_id": item.get("file_id"), "directory": True}
                or not ID_PATTERN.fullmatch(str(item.get("file_id", "")))):
            fail("ARTIFACT_TAMPERED", "Desktop ancestry receipt is malformed")
    raw = result.pop("data_base64", None)
    if include_bytes:
        try:
            data = base64.b64decode(raw, validate=True)
        except (ValueError, TypeError):
            fail("ARTIFACT_TAMPERED", "Desktop transport returned invalid artifact bytes")
        if len(data) != result["bytes"] or hashlib.sha256(data).hexdigest() != result["sha256"]:
            fail("ARTIFACT_TAMPERED", "Desktop transported bytes differ from their source identity")
        result["data"] = data
    return result


def copy(data, expected_sha256, project_directory, project_folder_id, version, filename,
         *, timeout_seconds=120):
    desktop_copy.validate_project_directory(project_directory)
    desktop_copy.validate_segment(version)
    desktop_copy.validate_segment(filename)
    _identity(project_folder_id, "file_id")
    _identity(expected_sha256, "sha256")
    if (not isinstance(data, bytes) or not 1 <= len(data) <= MAX_BYTES
            or hashlib.sha256(data).hexdigest() != expected_sha256):
        fail("ARTIFACT_TAMPERED", "Verified bounded artifact bytes are required")
    expected_path = ntpath.join(desktop_copy.DRIVE_ROOT, project_directory, version, filename)
    if len(expected_path) > 240:
        fail("PATH_DENIED", "The controlled destination exceeds the Windows path bound")
    result = _request({
        "action": "copy", "data_base64": base64.b64encode(data).decode("ascii"),
        "sha256": expected_sha256, "project_directory": project_directory,
        "project_folder_id": project_folder_id, "version": version, "filename": filename,
    }, timeout_seconds)
    if (result.get("local_copy_verified") is not True or result.get("sha256") != expected_sha256
            or type(result.get("bytes")) is not int or result["bytes"] != len(data)
            or result.get("windows_path") != expected_path or result.get("project_directory") != project_directory
            or result.get("version") != version or result.get("filename") != filename
            or type(result.get("reused")) is not bool or result.get("cloud_status") != "pending"):
        fail("ARTIFACT_TAMPERED", "Desktop copy receipt differs from the verified artifact request")
    return result
