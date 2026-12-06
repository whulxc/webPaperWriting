"""Read-only Word PDF export in a dedicated Windows automation process."""
import json
from pathlib import Path
import sys
import threading


def main():
    import win32api
    import win32con
    import win32process
    from win32com.client import DispatchEx

    payload = json.load(sys.stdin)
    source, output = Path(payload["input"]), Path(payload["output"])
    if not source.is_absolute() or source.suffix.lower() != ".docx" or output != source.with_suffix(".pdf"):
        raise ValueError("Expected a scratch DOCX and its PDF")
    existing = set(win32process.EnumProcesses())
    app = DispatchEx("Word.Application")
    handle = None
    watchdog = None
    doc = None
    try:
        app.Visible = False
        probe = app.Documents.Add(Visible=False)
        try:
            hwnd = probe.Windows(1).Hwnd
            _, pid = win32process.GetWindowThreadProcessId(hwnd)
            if pid in existing:
                raise RuntimeError("Word did not create a dedicated automation process")
            handle = win32api.OpenProcess(win32con.PROCESS_TERMINATE, False, pid)
        finally:
            probe.Close(0)
        # A process handle keeps pointing to this automation instance across PID reuse.
        watchdog = threading.Timer(80, lambda: win32api.TerminateProcess(handle, 1))
        watchdog.daemon = True
        watchdog.start()
        old_links = app.Options.UpdateLinksAtOpen
        old_security = app.AutomationSecurity
        try:
            app.Visible = False
            app.DisplayAlerts = 0
            app.AutomationSecurity = 3
            app.Options.UpdateLinksAtOpen = False
            doc = app.Documents.Open(str(source), ConfirmConversions=False, ReadOnly=True, AddToRecentFiles=False)
            doc.ExportAsFixedFormat(str(output), 17)
        finally:
            if doc is not None:
                doc.Close(0)
            app.Options.UpdateLinksAtOpen = old_links
            app.AutomationSecurity = old_security
    finally:
        try:
            app.Quit(0)
        finally:
            if watchdog is not None:
                watchdog.cancel()
            if handle is not None:
                handle.Close()


if __name__ == "__main__":
    main()
