"""Read-only Restart Manager ownership evidence for a job-owned PPTX.

Only RmStartSession, RmRegisterResources, RmGetList and RmEndSession are used.
No shutdown/restart, system-wide handle scanning or other presentation access.
"""
from __future__ import annotations

import ctypes
from ctypes import wintypes
from pathlib import Path


class ProcessBindingError(RuntimeError):
    def __init__(self, message, details):
        super().__init__(message)
        self.details = details


def owned_resource_processes(path):
    """Return PIDs/start times holding the private candidate or its lock file."""
    path = Path(path)
    if not path.is_absolute() or path.name != "deck.pptx" or not path.is_file():
        raise ValueError("Process ownership requires the existing job-owned deck.pptx")
    resources = [path]
    lock = path.with_name("~$" + path.name)
    if lock.is_file():
        resources.append(lock)

    class UniqueProcess(ctypes.Structure):
        _fields_ = [("dwProcessId", wintypes.DWORD), ("ProcessStartTime", wintypes.FILETIME)]

    class ProcessInfo(ctypes.Structure):
        _fields_ = [("Process", UniqueProcess), ("strAppName", wintypes.WCHAR * 256),
                    ("strServiceShortName", wintypes.WCHAR * 64), ("ApplicationType", ctypes.c_int),
                    ("AppStatus", wintypes.ULONG), ("TSSessionId", wintypes.DWORD),
                    ("bRestartable", wintypes.BOOL)]

    manager = ctypes.WinDLL("rstrtmgr", use_last_error=True)
    manager.RmStartSession.argtypes = [ctypes.POINTER(wintypes.DWORD), wintypes.DWORD, wintypes.LPWSTR]
    manager.RmStartSession.restype = wintypes.DWORD
    manager.RmRegisterResources.argtypes = [wintypes.DWORD, wintypes.UINT,
                                          ctypes.POINTER(wintypes.LPCWSTR), wintypes.UINT,
                                          ctypes.POINTER(UniqueProcess), wintypes.UINT,
                                          ctypes.POINTER(wintypes.LPCWSTR)]
    manager.RmRegisterResources.restype = wintypes.DWORD
    manager.RmGetList.argtypes = [wintypes.DWORD, ctypes.POINTER(wintypes.UINT),
                                ctypes.POINTER(wintypes.UINT), ctypes.POINTER(ProcessInfo),
                                ctypes.POINTER(wintypes.DWORD)]
    manager.RmGetList.restype = wintypes.DWORD
    manager.RmEndSession.argtypes = [wintypes.DWORD]
    manager.RmEndSession.restype = wintypes.DWORD
    handle, key = wintypes.DWORD(), ctypes.create_unicode_buffer(33)
    status = manager.RmStartSession(ctypes.byref(handle), 0, key)
    if status:
        raise OSError(status, "Restart Manager RmStartSession failed")
    try:
        filenames = (wintypes.LPCWSTR * len(resources))(*map(str, resources))
        status = manager.RmRegisterResources(handle, len(resources), filenames, 0, None, 0, None)
        if status:
            raise OSError(status, "Restart Manager RmRegisterResources failed")
        needed, count, reason = wintypes.UINT(), wintypes.UINT(), wintypes.DWORD()
        status = manager.RmGetList(handle, ctypes.byref(needed), ctypes.byref(count), None, ctypes.byref(reason))
        for _ in range(4):
            if status == 0 and not needed.value:
                return {"resources": [p.name for p in resources], "processes": []}
            if status != 234 or not 1 <= needed.value <= 512:
                raise OSError(status, "Restart Manager RmGetList failed or exceeded the 512-process bound")
            count.value = needed.value
            records = (ProcessInfo * count.value)()
            status = manager.RmGetList(handle, ctypes.byref(needed), ctypes.byref(count), records, ctypes.byref(reason))
            if status == 0:
                return {"resources": [p.name for p in resources],
                        "processes": [
                            {"process_id": int(item.Process.dwProcessId),
                             "process_start_filetime": (int(item.Process.ProcessStartTime.dwHighDateTime) << 32)
                                                       | int(item.Process.ProcessStartTime.dwLowDateTime),
                             "windows_session_id": int(item.TSSessionId)}
                            for item in records[:count.value]]}
        raise RuntimeError("Restart Manager resource list kept changing across four bounded reads")
    finally:
        manager.RmEndSession(handle)
