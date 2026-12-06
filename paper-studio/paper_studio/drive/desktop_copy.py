"""Copy verified review PDFs into the signed-in Windows Drive for desktop tree."""

import base64
import hashlib
import json
import math
import ntpath
import os
import re
import subprocess
import unicodedata

from paper_studio.security.policy import fail


DRIVE_ROOT = r'F:\My Drive\论文编辑器\写作项目库'
MAX_PDF_BYTES = 64 * 1024**2
_SEGMENT = re.compile(r'[A-Za-z0-9_\u4e00-\u9fff][A-Za-z0-9_\u4e00-\u9fff .()\u2014\-]{0,119}\Z')
_DEVICE = re.compile(r'(?:CON|PRN|AUX|NUL|COM[0-9]|LPT[0-9])\Z', re.IGNORECASE)


def validate_segment(value):
    """Validate one literal Windows component without normalization or aliases."""
    if (not isinstance(value, str) or not _SEGMENT.fullmatch(value)
            or value.endswith((' ', '.')) or value != unicodedata.normalize('NFKC', value)
            or _DEVICE.fullmatch(value.split('.', 1)[0].rstrip())):
        fail('PATH_DENIED', 'A bounded literal Windows directory or file component is required')
    return value


def validate_project_directory(value):
    return validate_segment(value)


# The host program is fixed. Request values reach it only as JSON on stdin.
# Directory handles deny deletion and pin every parent while the final name is
# published by a no-replace, same-volume handle rename after the complete write.
_NATIVE_SOURCE = r'''
using System;
using System.Collections.Generic;
using System.ComponentModel;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using Microsoft.Win32.SafeHandles;

public sealed class DesktopCopyFailure : Exception {
    public string Code { get; private set; }
    public DesktopCopyFailure(string code, string message) : base(message) { Code = code; }
}

public sealed class DesktopCopyReceipt {
    public bool local_copy_verified { get; set; }
    public string cloud_status { get; set; }
    public string windows_path { get; set; }
    public string project_directory { get; set; }
    public string version { get; set; }
    public string filename { get; set; }
    public string sha256 { get; set; }
    public long bytes { get; set; }
    public bool reused { get; set; }
    public string volume_label { get; set; }
    public string filesystem { get; set; }
    public uint volume_flags { get; set; }
    public bool hard_links_supported { get; set; }
}

public static class DesktopCopyNative {
    const string Root = @"F:\My Drive\论文编辑器\写作项目库";
    const uint ReadAttributes = 0x80;
    const uint Read = 0x80000000;
    const uint Write = 0x40000000;
    const uint Delete = 0x10000;
    const uint ShareRead = 1;
    const uint ShareWrite = 2;
    const uint OpenExisting = 3;
    const uint CreateNew = 1;
    const uint BackupSemantics = 0x02000000;
    const uint OpenReparsePoint = 0x00200000;
    const uint WriteThrough = 0x80000000;
    const uint Temporary = 0x100;
    const uint DirectoryAttribute = 0x10;
    const uint ReparseAttribute = 0x400;

    [StructLayout(LayoutKind.Sequential)]
    struct FileInformation {
        public uint Attributes;
        public System.Runtime.InteropServices.ComTypes.FILETIME CreationTime;
        public System.Runtime.InteropServices.ComTypes.FILETIME LastAccessTime;
        public System.Runtime.InteropServices.ComTypes.FILETIME LastWriteTime;
        public uint VolumeSerialNumber;
        public uint FileSizeHigh;
        public uint FileSizeLow;
        public uint NumberOfLinks;
        public uint FileIndexHigh;
        public uint FileIndexLow;
    }

    [DllImport("kernel32.dll", CharSet=CharSet.Unicode, SetLastError=true)]
    static extern SafeFileHandle CreateFile(string name, uint access, uint share,
        IntPtr security, uint creation, uint flags, IntPtr template);
    [DllImport("kernel32.dll", CharSet=CharSet.Unicode, SetLastError=true)]
    static extern uint GetFinalPathNameByHandle(SafeFileHandle handle, StringBuilder text, uint length, uint flags);
    [DllImport("kernel32.dll", SetLastError=true)]
    static extern bool GetFileInformationByHandle(SafeFileHandle handle, out FileInformation information);
    [DllImport("kernel32.dll", SetLastError=true)]
    static extern bool SetFileInformationByHandle(SafeFileHandle handle, int kind, IntPtr information, uint size);
    [DllImport("kernel32.dll", CharSet=CharSet.Unicode, SetLastError=true)]
    static extern uint QueryDosDevice(string name, StringBuilder target, int size);
    [DllImport("kernel32.dll", CharSet=CharSet.Unicode, SetLastError=true)]
    static extern bool GetVolumeInformation(string root, StringBuilder label, int labelSize,
        out uint serial, out uint componentLength, out uint flags, StringBuilder filesystem, int filesystemSize);

    static void Reject(string code, string message) { throw new DesktopCopyFailure(code, message); }

    static string Segment(string value) {
        if (value == null || !Regex.IsMatch(value, @"\A[A-Za-z0-9_\u4e00-\u9fff][A-Za-z0-9_\u4e00-\u9fff .()\u2014\-]{0,119}\z")
                || value.EndsWith(" ") || value.EndsWith(".")
                || value != value.Normalize(NormalizationForm.FormKC)
                || Regex.IsMatch(value.Split('.')[0].TrimEnd(), @"\A(CON|PRN|AUX|NUL|COM[0-9]|LPT[0-9])\z", RegexOptions.IgnoreCase))
            Reject("PATH_DENIED", "Invalid literal Windows path component");
        return value;
    }

    static string Hash(byte[] data) {
        using (SHA256 algorithm = SHA256.Create())
            return BitConverter.ToString(algorithm.ComputeHash(data)).Replace("-", "").ToLowerInvariant();
    }

    static string StreamHash(FileStream stream) {
        stream.Position = 0;
        using (SHA256 algorithm = SHA256.Create())
            return BitConverter.ToString(algorithm.ComputeHash(stream)).Replace("-", "").ToLowerInvariant();
    }

    static bool VerifyDrive(out uint volumeFlags) {
        DriveInfo drive = new DriveInfo(@"F:\");
        StringBuilder device = new StringBuilder(4096);
        if (!drive.IsReady || drive.DriveType != DriveType.Fixed || drive.VolumeLabel != "Google Drive"
                || drive.DriveFormat != "FAT32" || QueryDosDevice("F:", device, device.Capacity) == 0
                || !Regex.IsMatch(device.ToString(), @"\A\\Device\\Volume\{[0-9A-Fa-f-]{36}\}\z"))
            Reject("DESKTOP_COPY_UNAVAILABLE", "F drive is not the expected mounted Google Drive virtual volume");
        bool running = false;
        int session = Process.GetCurrentProcess().SessionId;
        string installation = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles), @"Google\Drive File Stream\");
        foreach (Process process in Process.GetProcessesByName("GoogleDriveFS")) {
            using (process) {
                try {
                    string path = process.MainModule.FileName;
                    if (process.SessionId == session && path.StartsWith(installation, StringComparison.OrdinalIgnoreCase)
                            && Path.GetFileName(path).Equals("GoogleDriveFS.exe", StringComparison.OrdinalIgnoreCase))
                        running = true;
                } catch (Win32Exception) { } catch (InvalidOperationException) { }
            }
        }
        if (!running) Reject("DESKTOP_COPY_UNAVAILABLE", "The signed-in desktop session has no running Google Drive for desktop process");
        StringBuilder label = new StringBuilder(256), filesystem = new StringBuilder(256);
        uint serial, componentLength, flags;
        if (!GetVolumeInformation(@"F:\", label, label.Capacity, out serial, out componentLength,
                out flags, filesystem, filesystem.Capacity))
            throw new Win32Exception(Marshal.GetLastWin32Error());
        if (label.ToString() != "Google Drive" || filesystem.ToString() != "FAT32")
            Reject("DESKTOP_COPY_UNAVAILABLE", "Google Drive virtual volume identity changed");
        volumeFlags = flags;
        return (flags & 0x00400000) == 0;
    }

    static void VerifyHandle(SafeFileHandle handle, string expected, bool directory, bool allowMissingLinkCount = false) {
        FileInformation information;
        if (!GetFileInformationByHandle(handle, out information)) throw new Win32Exception(Marshal.GetLastWin32Error());
        if ((information.Attributes & ReparseAttribute) != 0
                || ((information.Attributes & DirectoryAttribute) != 0) != directory
                || (!directory && information.NumberOfLinks != 1
                    && !(allowMissingLinkCount && information.NumberOfLinks == 0)))
            Reject("PATH_DENIED", "A regular unaliased file or directory is required (attributes="
                + information.Attributes + ", links=" + information.NumberOfLinks + ", directory=" + directory + ")");
        StringBuilder path = new StringBuilder(4096);
        uint length = GetFinalPathNameByHandle(handle, path, (uint)path.Capacity, 0);
        if (length == 0 || length >= path.Capacity) throw new Win32Exception(Marshal.GetLastWin32Error());
        string actual = path.ToString();
        if (actual.StartsWith(@"\\?\")) actual = actual.Substring(4);
        if (!actual.TrimEnd('\\').Equals(Path.GetFullPath(expected).TrimEnd('\\'), StringComparison.OrdinalIgnoreCase))
            Reject("PATH_DENIED", "Windows resolved the destination through an alias");
    }

    static void PinDirectory(string path, bool create, List<SafeFileHandle> pins) {
        if (create) Directory.CreateDirectory(path);
        SafeFileHandle handle = CreateFile(path, ReadAttributes, ShareRead | ShareWrite,
            IntPtr.Zero, OpenExisting, BackupSemantics | OpenReparsePoint, IntPtr.Zero);
        if (handle.IsInvalid) { handle.Dispose(); throw new Win32Exception(Marshal.GetLastWin32Error()); }
        try { VerifyHandle(handle, path, true); pins.Add(handle); }
        catch { handle.Dispose(); throw; }
    }

    static void PinRoot(string root, List<SafeFileHandle> pins) {
        string current = Path.GetPathRoot(root);
        PinDirectory(current, false, pins);
        foreach (string part in root.Substring(current.Length).Split(new char[] {'\\'}, StringSplitOptions.RemoveEmptyEntries)) {
            current = Path.Combine(current, part);
            PinDirectory(current, false, pins);
        }
    }

    static bool ExistingMatches(string path, string expected, long size, bool allowMissingLinkCount) {
        SafeFileHandle handle = CreateFile(path, Read, ShareRead, IntPtr.Zero,
            OpenExisting, OpenReparsePoint, IntPtr.Zero);
        if (handle.IsInvalid) {
            int error = Marshal.GetLastWin32Error(); handle.Dispose();
            if (error == 2 || error == 3) return false;
            throw new Win32Exception(error);
        }
        using (handle) {
            VerifyHandle(handle, path, false, allowMissingLinkCount);
            using (FileStream stream = new FileStream(handle, FileAccess.Read)) {
                if (stream.Length != size || StreamHash(stream) != expected)
                    Reject("REVISION_CONFLICT", "The destination already contains different file bytes");
                return true;
            }
        }
    }

    static bool RenameCompleteFile(SafeFileHandle handle, string destination) {
        byte[] name = Encoding.Unicode.GetBytes(destination);
        int rootOffset = IntPtr.Size == 8 ? 8 : 4;
        int lengthOffset = rootOffset + IntPtr.Size;
        int nameOffset = lengthOffset + 4;
        // Preserve a UTF-16 NUL for the Windows path translation layer.
        int size = nameOffset + name.Length + 2;
        IntPtr information = Marshal.AllocHGlobal(size);
        try {
            Marshal.Copy(new byte[size], 0, information, size);
            Marshal.WriteInt32(information, lengthOffset, name.Length);
            Marshal.Copy(name, 0, IntPtr.Add(information, nameOffset), name.Length);
            if (SetFileInformationByHandle(handle, 3, information, (uint)size)) return true;
            int error = Marshal.GetLastWin32Error();
            if (error == 80 || error == 183) return false;
            if (error == 1 || error == 50 || error == 87)
                Reject("DESKTOP_COPY_UNSUPPORTED", "The mounted filesystem does not support safe no-replace file publication");
            throw new Win32Exception(error);
        } finally { Marshal.FreeHGlobal(information); }
    }

    static void DiscardTemporary(SafeFileHandle handle) {
        IntPtr information = Marshal.AllocHGlobal(4);
        try { Marshal.WriteInt32(information, 1); SetFileInformationByHandle(handle, 4, information, 4); }
        finally { Marshal.FreeHGlobal(information); }
    }

    public static DesktopCopyReceipt CopyPdf(byte[] data, string expected, string project, string version, string filename, int timeout) {
        uint volumeFlags;
        bool allowMissingLinkCount = VerifyDrive(out volumeFlags);
        DesktopCopyReceipt result = CopyUnderRoot(Root, data, expected, project, version, filename, timeout, allowMissingLinkCount);
        result.volume_label = "Google Drive"; result.filesystem = "FAT32";
        result.volume_flags = volumeFlags; result.hard_links_supported = !allowMissingLinkCount;
        return result;
    }

    static DesktopCopyReceipt CopyUnderRoot(string root, byte[] data, string expected, string project, string version, string filename, int timeout, bool allowMissingLinkCount) {
        return CopyTypedUnderRoot(root, data, expected, project, version, filename, timeout, allowMissingLinkCount, true);
    }

    static DesktopCopyReceipt CopyTypedUnderRoot(string root, byte[] data, string expected, string project, string version, string filename, int timeout, bool allowMissingLinkCount, bool pdfOnly) {
        Segment(project); Segment(version); Segment(filename);
        if (data == null || data.Length < 1 || data.Length > 64 * 1024 * 1024
                || (pdfOnly && (!filename.EndsWith(".pdf", StringComparison.OrdinalIgnoreCase)
                    || data.Length < 5 || Encoding.ASCII.GetString(data, 0, 5) != "%PDF-"))
                || expected == null || !Regex.IsMatch(expected, @"\A[0-9a-f]{64}\z") || Hash(data) != expected)
            Reject("ARTIFACT_TAMPERED", "Verified file bytes and SHA256 are required");
        if (timeout < 1 || timeout > 300000) Reject("DESKTOP_COPY_FAILED", "Invalid copy deadline");
        string directory = Path.Combine(root, project, version);
        string destination = Path.Combine(directory, filename);
        if (destination.Length > 240) Reject("PATH_DENIED", "The controlled destination exceeds the Windows path bound");
        string lockName = @"Local\WebPaperWritingDesktopCopy_" + Hash(Encoding.UTF8.GetBytes(destination.ToUpperInvariant()));
        using (Mutex mutex = new Mutex(false, lockName)) {
            bool acquired = false;
            List<SafeFileHandle> pins = new List<SafeFileHandle>();
            try {
                try { acquired = mutex.WaitOne(timeout); } catch (AbandonedMutexException) { acquired = true; }
                if (!acquired) Reject("DESKTOP_COPY_BUSY", "Another desktop copy still owns this destination");
                PinRoot(root, pins);
                string projectRoot = Path.Combine(root, project);
                PinDirectory(projectRoot, true, pins);
                PinDirectory(directory, true, pins);
                bool reused = ExistingMatches(destination, expected, data.LongLength, allowMissingLinkCount);
                if (!reused) {
                    string temporary = Path.Combine(directory, ".webpaperwriting-copy-" + Guid.NewGuid().ToString("N") + ".tmp");
                    using (SafeFileHandle handle = CreateFile(temporary, Read | Write | Delete, ShareRead,
                            IntPtr.Zero, CreateNew, Temporary | WriteThrough | OpenReparsePoint, IntPtr.Zero)) {
                        if (handle.IsInvalid) throw new Win32Exception(Marshal.GetLastWin32Error());
                        bool published = false;
                        try {
                            VerifyHandle(handle, temporary, false, allowMissingLinkCount);
                            using (FileStream stream = new FileStream(new SafeFileHandle(handle.DangerousGetHandle(), false), FileAccess.ReadWrite, 65536, false)) {
                                stream.Write(data, 0, data.Length); stream.Flush(true);
                                if (stream.Length != data.LongLength || StreamHash(stream) != expected)
                                    Reject("ARTIFACT_TAMPERED", "Temporary file failed the complete write and SHA256 check");
                                published = RenameCompleteFile(handle, destination);
                                if (!published) {
                                    reused = ExistingMatches(destination, expected, data.LongLength, allowMissingLinkCount);
                                    DiscardTemporary(handle);
                                } else {
                                    VerifyHandle(handle, destination, false, allowMissingLinkCount);
                                    if (stream.Length != data.LongLength || StreamHash(stream) != expected)
                                        Reject("ARTIFACT_TAMPERED", "Published file failed SHA256 readback");
                                }
                            }
                        } catch { if (!published && !handle.IsClosed) DiscardTemporary(handle); throw; }
                    }
                }
                if (!ExistingMatches(destination, expected, data.LongLength, allowMissingLinkCount))
                    Reject("DESKTOP_COPY_FAILED", "The complete destination could not be read back");
                return new DesktopCopyReceipt {
                    local_copy_verified=true, cloud_status="pending", windows_path=destination,
                    project_directory=project, version=version, filename=filename,
                    sha256=expected, bytes=data.LongLength, reused=reused
                };
            } finally {
                for (int index=pins.Count-1; index>=0; index--) pins[index].Dispose();
                if (acquired) mutex.ReleaseMutex();
            }
        }
    }
}
'''

_POWERSHELL = r'''
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Console]::InputEncoding = [System.Text.UTF8Encoding]::new($false)
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
try {
    $request = [Console]::In.ReadToEnd() | ConvertFrom-Json
    Add-Type -TypeDefinition ([string]$request.native_source)
    $result = [DesktopCopyNative]::CopyPdf(
        [Convert]::FromBase64String($request.pdf_base64), [string]$request.sha256,
        [string]$request.project_directory, [string]$request.version,
        [string]$request.filename, [int]$request.timeout_ms)
    $result | ConvertTo-Json -Depth 5 -Compress
} catch {
    $failure = $_.Exception
    while ($null -ne $failure.InnerException) { $failure = $failure.InnerException }
    $code = 'DESKTOP_COPY_FAILED'
    if ($failure.GetType().Name -eq 'DesktopCopyFailure') { $code = $failure.Code }
    @{error=@{code=$code; message=$failure.Message}} | ConvertTo-Json -Compress
    exit 1
}
'''


_ENCODED_COMMAND = base64.b64encode(_POWERSHELL.encode('utf-16-le')).decode('ascii')


def copy_review_pdf(pdf_bytes, expected_sha256, project_directory, version, filename, *, timeout_seconds=120):
    """Copy one verified PDF to the fixed desktop tree and verify its local bytes."""
    validate_project_directory(project_directory)
    validate_segment(version)
    validate_segment(filename)
    if not filename.lower().endswith('.pdf'):
        fail('PATH_DENIED', 'Desktop review files must have a PDF filename')
    destination = ntpath.join(DRIVE_ROOT, project_directory, version, filename)
    if len(destination) > 240:
        fail('PATH_DENIED', 'The controlled destination exceeds the Windows path bound')
    if (not isinstance(pdf_bytes, bytes) or not 5 <= len(pdf_bytes) <= MAX_PDF_BYTES
            or not pdf_bytes.startswith(b'%PDF-') or not isinstance(expected_sha256, str)
            or not re.fullmatch('[0-9a-f]{64}', expected_sha256)
            or hashlib.sha256(pdf_bytes).hexdigest() != expected_sha256):
        fail('ARTIFACT_TAMPERED', 'Verified PDF bytes and their lowercase SHA256 are required')
    if (isinstance(timeout_seconds, bool) or not isinstance(timeout_seconds, (int, float))
            or not math.isfinite(timeout_seconds) or not 1 <= timeout_seconds <= 300):
        fail('INVALID_ARGUMENT', 'Desktop copy timeout must be from 1 to 300 seconds')
    payload = {'native_source': _NATIVE_SOURCE,
               'pdf_base64': base64.b64encode(pdf_bytes).decode('ascii'), 'sha256': expected_sha256,
               'project_directory': project_directory, 'version': version, 'filename': filename,
               'timeout_ms': max(1, int(timeout_seconds * 1000) - 1000)}
    executable = (r'C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe' if os.name == 'nt'
                  else '/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe')
    command = [executable, '-NoProfile', '-NonInteractive', '-EncodedCommand', _ENCODED_COMMAND]
    try:
        completed = subprocess.run(command, input=json.dumps(payload).encode('ascii'),
                                   capture_output=True, timeout=timeout_seconds, check=False)
    except subprocess.TimeoutExpired:
        fail('DESKTOP_COPY_TIMEOUT', 'Desktop copy exceeded its deadline; retry the same destination and SHA256 to resolve its outcome')
    except OSError:
        fail('DESKTOP_COPY_UNAVAILABLE', 'The Windows desktop bridge is unavailable to this service')
    try:
        result = json.loads(completed.stdout.decode('utf-8-sig'))
    except (UnicodeError, ValueError):
        fail('DESKTOP_COPY_FAILED', 'Windows desktop copy returned no valid receipt', returncode=completed.returncode)
    if not isinstance(result, dict):
        fail('DESKTOP_COPY_FAILED', 'Windows desktop copy returned an invalid receipt')
    if 'error' in result:
        error = result['error']
        code = error.get('code') if isinstance(error, dict) else None
        allowed = {'PATH_DENIED', 'REVISION_CONFLICT', 'ARTIFACT_TAMPERED', 'DESKTOP_COPY_UNAVAILABLE',
                   'DESKTOP_COPY_BUSY', 'DESKTOP_COPY_UNSUPPORTED', 'DESKTOP_COPY_FAILED'}
        fail(code if code in allowed else 'DESKTOP_COPY_FAILED',
             error.get('message', 'Windows desktop copy failed') if isinstance(error, dict) else 'Windows desktop copy failed')
    if (completed.returncode != 0 or result.get('local_copy_verified') is not True
            or result.get('sha256') != expected_sha256 or type(result.get('bytes')) is not int
            or result.get('bytes') != len(pdf_bytes)
            or result.get('windows_path') != destination or result.get('project_directory') != project_directory
            or result.get('version') != version or result.get('filename') != filename
            or result.get('cloud_status') != 'pending' or type(result.get('reused')) is not bool):
        fail('ARTIFACT_TAMPERED', 'Desktop copy receipt differs from the verified PDF and requested destination')
    return result
