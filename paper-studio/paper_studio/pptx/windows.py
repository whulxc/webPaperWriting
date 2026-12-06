"""Owned-deck PowerPoint host. Run only through the managed Windows Python.

No service setup, global application Quit, arbitrary COM commands or access to
existing presentation contents. Active, unlocked input desktop is mandatory.
"""
from __future__ import annotations

import argparse
import ctypes
from contextlib import contextmanager
from ctypes import wintypes
import hashlib
import json
import math
from pathlib import Path
import sys
import time

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from paper_studio.pptx.document import read_package
    from paper_studio.pptx.inventory import inspect_validated_package
    from paper_studio.pptx.process_identity import ProcessBindingError, owned_resource_processes
else:
    from .document import read_package
    from .inventory import inspect_validated_package
    from .process_identity import ProcessBindingError, owned_resource_processes


def desktop_preflight():
    if sys.platform != 'win32':
        raise RuntimeError('Native PowerPoint rendering requires Windows')
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    wts = ctypes.WinDLL('wtsapi32', use_last_error=True)
    user = ctypes.WinDLL('user32', use_last_error=True)
    kernel.GetCurrentProcessId.restype = wintypes.DWORD
    kernel.ProcessIdToSessionId.argtypes = [wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
    session = wintypes.DWORD()
    if not kernel.ProcessIdToSessionId(kernel.GetCurrentProcessId(), ctypes.byref(session)) or session.value == 0:
        raise RuntimeError('Office host must run in an interactive user session, not session zero')
    state_ptr = ctypes.c_void_p()
    size = wintypes.DWORD()
    wts.WTSQuerySessionInformationW.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.c_int,
                                               ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(wintypes.DWORD)]
    wts.WTSFreeMemory.argtypes = [ctypes.c_void_p]
    if not wts.WTSQuerySessionInformationW(None, session.value, 8, ctypes.byref(state_ptr), ctypes.byref(size)):
        raise RuntimeError('Cannot verify the Windows user session state')
    try:
        state = ctypes.cast(state_ptr, ctypes.POINTER(ctypes.c_int)).contents.value
    finally:
        wts.WTSFreeMemory(state_ptr)
    if state != 0:  # WTSActive
        raise RuntimeError('Windows user session is not active')
    user.OpenInputDesktop.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    user.OpenInputDesktop.restype = wintypes.HANDLE
    user.CloseDesktop.argtypes = [wintypes.HANDLE]
    user.GetUserObjectInformationW.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p,
                                              wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
    desktop = user.OpenInputDesktop(0, False, 1)  # DESKTOP_READOBJECTS
    if not desktop:
        raise RuntimeError('User input desktop is locked or inaccessible')
    try:
        name = ctypes.create_unicode_buffer(256)
        needed = wintypes.DWORD()
        if not user.GetUserObjectInformationW(desktop, 2, name, ctypes.sizeof(name), ctypes.byref(needed)):
            raise RuntimeError('Cannot verify input desktop identity')
        if name.value.casefold() != 'default':
            raise RuntimeError('Office host requires the unlocked Default user desktop')
    finally:
        user.CloseDesktop(desktop)
    return {'platform': sys.platform, 'process_session_id': session.value,
            'session_state': 'active', 'input_desktop': name.value,
            'interactive_desktop_verified': True}



def _powerpoint_process_candidates(session_id):
    """Read process metadata only, restricted to PowerPoint in this session."""
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    class ProcessEntry(ctypes.Structure):
        _fields_ = [('dwSize', wintypes.DWORD), ('cntUsage', wintypes.DWORD),
                    ('th32ProcessID', wintypes.DWORD), ('th32DefaultHeapID', ctypes.c_size_t),
                    ('th32ModuleID', wintypes.DWORD), ('cntThreads', wintypes.DWORD),
                    ('th32ParentProcessID', wintypes.DWORD), ('pcPriClassBase', wintypes.LONG),
                    ('dwFlags', wintypes.DWORD), ('szExeFile', wintypes.WCHAR * 260)]
    kernel.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    kernel.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    kernel.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(ProcessEntry)]
    kernel.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(ProcessEntry)]
    kernel.ProcessIdToSessionId.argtypes = [wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                                                ctypes.POINTER(wintypes.DWORD)]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.GetProcessTimes.argtypes = [wintypes.HANDLE, *([ctypes.POINTER(wintypes.FILETIME)] * 4)]
    kernel.GetProcessTimes.restype = wintypes.BOOL
    snapshot = kernel.CreateToolhelp32Snapshot(2, 0)  # TH32CS_SNAPPROCESS.
    if not snapshot or snapshot == ctypes.c_void_p(-1).value:
        raise RuntimeError('Cannot inspect the native PowerPoint process identity')
    matches = []
    try:
        entry = ProcessEntry()
        entry.dwSize = ctypes.sizeof(entry)
        more = kernel.Process32FirstW(snapshot, ctypes.byref(entry))
        while more:
            if entry.szExeFile.casefold() == 'powerpnt.exe':
                session = wintypes.DWORD()
                if kernel.ProcessIdToSessionId(entry.th32ProcessID, ctypes.byref(session)) and session.value == session_id:
                    process = kernel.OpenProcess(0x1000, False, entry.th32ProcessID)  # QUERY_LIMITED_INFORMATION.
                    if not process:
                        raise RuntimeError('Cannot verify the PowerPoint executable metadata')
                    try:
                        path = ctypes.create_unicode_buffer(32768)
                        length = wintypes.DWORD(len(path))
                        if not kernel.QueryFullProcessImageNameW(process, 0, path, ctypes.byref(length)):
                            raise RuntimeError('Cannot verify the PowerPoint executable path')
                        created, exited, system, user = (wintypes.FILETIME() for _ in range(4))
                        if not kernel.GetProcessTimes(process, ctypes.byref(created), ctypes.byref(exited),
                                                      ctypes.byref(system), ctypes.byref(user)):
                            raise RuntimeError('Cannot verify the PowerPoint process creation time')
                        matches.append({'process_id': entry.th32ProcessID, 'executable': path.value,
                                        'process_start_filetime': (int(created.dwHighDateTime) << 32) | int(created.dwLowDateTime),
                                        'windows_session_id': session.value})
                    finally:
                        kernel.CloseHandle(process)
            more = kernel.Process32NextW(snapshot, ctypes.byref(entry))
    finally:
        kernel.CloseHandle(snapshot)
    return matches


def application_process_identity(application, session_id, owned_path):
    """Bind the opened private deck to its verified file-holding process."""
    expected = str(Path(str(application.Path)) / 'POWERPNT.EXE')
    candidates = _powerpoint_process_candidates(session_id)
    matches = [p for p in candidates if p['executable'].casefold() == expected.casefold()]
    diagnostics = {'stage': 'after_owned_deck_open_and_save',
                   'powerpoint_candidate_process_ids': [p['process_id'] for p in matches],
                   'resource_query': None}
    try:
        resources = owned_resource_processes(owned_path)
        diagnostics['resource_query'] = resources
    except (OSError, RuntimeError) as exc:
        resources = {'processes': []}
        diagnostics['resource_query'] = {'status': 'unavailable', 'type': type(exc).__name__,
                                         'error': str(exc), 'winerror': getattr(exc, 'winerror', None),
                                         'errno': getattr(exc, 'errno', None)}
    holders = {(p['process_id'], p['process_start_filetime'])
               for p in resources['processes'] if p['windows_session_id'] == session_id}
    owners = [p for p in matches if (p['process_id'], p['process_start_filetime']) in holders]
    if len(owners) == 1:
        match, binding = owners[0], 'owned_file_restart_manager'
    elif not owners and len(matches) == len(candidates) == 1:
        # This fallback is verifiable only when the active session has exactly
        # one PowerPoint process, and its image matches the COM application.
        match, binding = matches[0], 'unique_executable_in_verified_session'
    else:
        diagnostics['matched_owned_process_ids'] = [p['process_id'] for p in owners]
        raise ProcessBindingError(
            'Cannot bind owned PowerPoint candidate to one process: '
            f"{len(matches)} matching session processes, {len(owners)} verified file holders; "
            'see process_binding_diagnostics in PPTX_NATIVE_RECEIPT.json', diagnostics)
    return {'process_id': match['process_id'], 'executable_name': 'POWERPNT.EXE',
            'process_start_filetime': match['process_start_filetime'],
            'windows_session_id': match['windows_session_id'], 'binding_status': binding,
            'owned_file': Path(owned_path).name, 'diagnostics': diagnostics,
            'evidence': 'Owned presentation FullName and save, Restart Manager file holders, '
                        'PowerPoint.Application.Path, executable image, process start time and Windows session'}


def acquire_host_mutex(timeout_ms=120000):
    """Serialise owned COM transactions across Runner processes in this session."""
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    kernel.CreateMutexW.restype = wintypes.HANDLE
    kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel.WaitForSingleObject.restype = wintypes.DWORD
    kernel.ReleaseMutex.argtypes = [wintypes.HANDLE]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel.CreateMutexW(None, False, r'Local\webPaperWriting.PowerPoint.NativeRender.v1')
    if not handle:
        raise RuntimeError('Cannot open the native PowerPoint transaction mutex')
    start = time.monotonic()
    status = kernel.WaitForSingleObject(handle, timeout_ms)
    if status not in (0, 0x80):  # WAIT_OBJECT_0 or abandoned owner.
        kernel.CloseHandle(handle)
        if status == 0x102:
            raise TimeoutError('Another native PowerPoint rendering transaction is still active')
        raise RuntimeError('Cannot acquire the native PowerPoint transaction mutex')
    return kernel, handle, {'backend': 'Windows session named mutex',
                            'wait_seconds': time.monotonic() - start,
                            'previous_owner_abandoned': status == 0x80}


def release_host_mutex(kernel, handle):
    try:
        if not kernel.ReleaseMutex(handle):
            raise RuntimeError('Cannot release the native PowerPoint transaction mutex')
    finally:
        kernel.CloseHandle(handle)


def write_json(path, value):
    with Path(path).open('x', encoding='utf-8') as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2)
        stream.write('\n')


def native_diff(before, after):
    return [{'part': name, 'kind': 'added' if name not in before else 'removed' if name not in after else 'changed',
             'before_sha256': hashlib.sha256(before[name]).hexdigest() if name in before else None,
             'after_sha256': hashlib.sha256(after[name]).hexdigest() if name in after else None}
            for name in sorted(set(before) | set(after)) if before.get(name) != after.get(name)]


def shape_diff(before, after):
    left = {(s['slide'], o['id']): o for s in before['slides'] for o in s['objects']}
    right = {(s['slide'], o['id']): o for s in after['slides'] for o in s['objects']}
    return [{'slide': key[0], 'shape_id': key[1], 'before': left.get(key), 'after': right.get(key)}
            for key in sorted(set(left) | set(right)) if left.get(key) != right.get(key)]


def overflow_checks(deck, inventory=None):
    checks = []
    flattened_groups = []

    class NativeShapeMissing(RuntimeError):
        pass

    def measure(shape, slide):
        if bool(shape.HasTextFrame) and bool(shape.TextFrame.HasText):
            frame = shape.TextFrame2
            available_w = float(shape.Width)-float(frame.MarginLeft)-float(frame.MarginRight)
            available_h = float(shape.Height)-float(frame.MarginTop)-float(frame.MarginBottom)
            bound_w, bound_h = float(frame.TextRange.BoundWidth), float(frame.TextRange.BoundHeight)
            checks.append({'slide': slide, 'shape_id': str(shape.Id), 'name': str(shape.Name),
                           'available_width_pt': available_w, 'available_height_pt': available_h,
                           'text_width_pt': bound_w, 'text_height_pt': bound_h,
                           'possible_overflow': bound_w > available_w+1 or bound_h > available_h+1})

    def by_identity(shapes, identity):
        ident, name = str(identity['id']), identity.get('name')
        if name:
            try:
                shape = shapes.Item(name)
                if str(shape.Id) == ident:
                    return shape
            except Exception:
                pass  # Duplicate/unavailable names fall back to this owned container.
        for index in range(1, int(shapes.Count)+1):
            shape = shapes.Item(index)
            if str(shape.Id) == ident:
                return shape
        raise NativeShapeMissing('Inventory text object is absent from the owned native presentation')

    if inventory is None:
        def walk(shapes, slide):
            for shape in shapes:
                if int(shape.Type) == 6:
                    walk(shape.GroupItems, slide)
                measure(shape, slide)
        for index in range(1, int(deck.Slides.Count)+1):
            walk(deck.Slides.Item(index).Shapes, index)
        mode = 'owned_shape_tree'
        total = None
        candidates = None
    else:
        candidates = 0
        total = sum(len(s['objects']) for s in inventory['slides'])
        for slide in inventory['slides']:
            text_objects = [obj for obj in slide['objects'] if obj.get('text')
                            and obj['type'] in ('sp', 'cxnSp')]
            if not text_objects:
                continue
            top = deck.Slides.Item(slide['slide']).Shapes
            known_groups = {str(obj['id']): obj for obj in slide['objects'] if obj['type'] == 'grpSp'}
            for obj in text_objects:
                shapes = top
                native_ancestors = []
                xml_ancestors = []
                hidden_ancestors = []
                for group in obj.get('ancestors', []):
                    if not isinstance(group, dict):
                        group = {'id': group}
                    try:
                        native_group = by_identity(shapes, group)
                    except NativeShapeMissing:
                        # PowerPoint can expose nested GroupItems as one flat
                        # collection while saved OOXML retains the inner grpSp.
                        # Keep the verified current container; the exact leaf
                        # identity must still resolve before any metric is taken.
                        saved_group = known_groups.get(str(group['id']))
                        saved_ancestors = [] if saved_group is None else [
                            str(g['id']) if isinstance(g, dict) else str(g)
                            for g in saved_group.get('ancestors', [])]
                        if (saved_group is None or saved_ancestors != xml_ancestors
                                or saved_group.get('name') != group.get('name')):
                            raise NativeShapeMissing('Unverified group identity cannot be treated as a flattened native group')
                        hidden_ancestors.append(str(group['id']))
                        xml_ancestors.append(str(group['id']))
                        continue
                    shapes = native_group.GroupItems
                    native_ancestors.append(str(group['id']))
                    xml_ancestors.append(str(group['id']))
                shape = by_identity(shapes, obj)
                if obj.get('name') and str(shape.Name) != obj['name']:
                    raise RuntimeError('Native text object name differs from its validated inventory identity')
                if not bool(shape.HasTextFrame) or not bool(shape.TextFrame.HasText):
                    raise RuntimeError('Validated text object has no native text frame')
                measure(shape, slide['slide'])
                checks[-1]['inventory_ancestor_ids'] = [str(g['id']) if isinstance(g, dict) else str(g)
                                                       for g in obj.get('ancestors', [])]
                checks[-1]['native_ancestor_ids'] = native_ancestors
                if hidden_ancestors:
                    flattened_groups.append({'slide': slide['slide'], 'shape_id': str(obj['id']),
                                             'xml_group_ids_not_exposed_by_com': hidden_ancestors,
                                             'leaf_identity': 'exact shape ID and name in the owned container'})
                candidates += 1
        mode = 'validated_inventory_text_objects'
    return {'status': 'native_metrics_checked', 'checks': checks, 'selection': mode,
            'inventory_object_count': total, 'native_text_candidates': candidates,
            'com_flattened_group_bindings': flattened_groups,
            'limitations': 'Shape text frames checked, including groups; table cell/chart label overflow requires image review.'}


def render_options(slide_count, slides=None, width_px=1600):
    """Validate caller-selected slide order and bound native image allocation."""
    if type(slide_count) is not int or not 1 <= slide_count <= 20:
        raise ValueError('Slide budget exceeded')
    if type(width_px) is not int or not 320 <= width_px <= 8192:
        raise ValueError('width_px must be an integer from 320 through 8192')
    if slides is None:
        selected = list(range(1, slide_count + 1))
    elif (not isinstance(slides, list) or not slides or len(slides) > slide_count
          or any(type(index) is not int or not 1 <= index <= slide_count for index in slides)
          or len(set(slides)) != len(slides)):
        raise ValueError('slides must contain unique one-based slide indices')
    else:
        selected = list(slides)
    return selected, width_px


def _pdf_vector_summary(path):
    from pypdf import PdfReader
    reader = PdfReader(path)
    pages = []
    for page in reader.pages:
        content = page.get_contents()
        operations = content.operations if content is not None else []
        texts = sum(operator in (b'Tj', b'TJ', b"'", b'"') for _, operator in operations)
        paths = sum(operator in (b'm', b'l', b'c', b're') for _, operator in operations)
        pages.append({'text_paint_operations': texts, 'vector_path_operations': paths,
                      'has_native_text_or_paths': bool(texts or paths)})
    return {'page_count': len(reader.pages), 'pages': pages,
            'scope': 'native PDF content operators; raster source objects can remain in a vector PDF'}



@contextmanager
def visible_export_slides(deck, slide_count):
    """Expose hidden slides only in the owned in-memory deck during rendering."""
    hidden = []
    try:
        for index in range(1, slide_count + 1):
            transition = deck.Slides.Item(index).SlideShowTransition
            if int(transition.Hidden) != 0:
                hidden.append((index, transition, int(transition.Hidden)))
                transition.Hidden = 0
        yield [index for index, _, _ in hidden]
    finally:
        for _, transition, state in hidden:
            transition.Hidden = state


def export_selected_pdf(deck, root, selected, slide_count):
    """Select pages from one native PowerPoint PDF without rasterizing content."""
    from pypdf import PdfReader, PdfWriter
    root = Path(root)
    if slide_count == 1:
        deck.SaveAs(str(root/'deck.pdf'), 32)
        with (root/'slide_01.pdf').open('xb') as stream:
            stream.write((root/'deck.pdf').read_bytes())
        return {'backend': 'PowerPoint PDF SaveAs', 'selection': selected, 'per_slide_pdf': True}
    # Export once, then extract native PDF page content in the requested order.
    native_pdf = root/'native_all_slides.pdf'
    deck.SaveAs(str(native_pdf), 32)
    reader = PdfReader(native_pdf)
    if len(reader.pages) != slide_count:
        raise RuntimeError('Native PowerPoint PDF page count differs from the presentation')
    combined = PdfWriter()
    for index in selected:
        page = reader.pages[index - 1]
        single = PdfWriter()
        single.add_page(page)
        with (root/f'slide_{index:02d}.pdf').open('xb') as stream:
            single.write(stream)
        combined.add_page(page)
    with (root/'deck.pdf').open('xb') as stream:
        combined.write(stream)
    native_pdf.unlink()  # Generated private intermediate; selected native pages remain.
    return {'backend': 'PowerPoint PDF SaveAs with native PDF page selection', 'selection': selected,
            'page_merge': 'pypdf page objects, no image rasterization'}


COM_BUSY_HRESULTS = {
    0x80010001: 'RPC_E_CALL_REJECTED',
    0x80010109: 'RPC_E_RETRY',
    0x8001010A: 'RPC_E_SERVERCALL_RETRYLATER',
}
COM_BUSY_ATTEMPTS = 16
COM_BUSY_TIMEOUT_SECONDS = 12.0


def office_window_snapshot(process_id):
    """Read window class/state metadata only, without titles or UI actions."""
    if sys.platform != 'win32' or not process_id:
        return {'status': 'not_available'}
    user = ctypes.WinDLL('user32', use_last_error=True)
    user.GetForegroundWindow.restype = wintypes.HWND
    user.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user.IsWindowVisible.argtypes = [wintypes.HWND]
    user.IsWindowEnabled.argtypes = [wintypes.HWND]
    foreground = user.GetForegroundWindow()
    fg_pid, cls = wintypes.DWORD(), ctypes.create_unicode_buffer(256)
    if foreground:
        user.GetWindowThreadProcessId(foreground, ctypes.byref(fg_pid))
        user.GetClassNameW(foreground, cls, len(cls))
    windows = []
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def visit(hwnd, parameter):
        pid = wintypes.DWORD()
        user.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value == process_id and len(windows) < 20:
            name = ctypes.create_unicode_buffer(256)
            user.GetClassNameW(hwnd, name, len(name))
            windows.append({'window_handle': int(hwnd), 'class': name.value,
                            'visible': bool(user.IsWindowVisible(hwnd)),
                            'enabled': bool(user.IsWindowEnabled(hwnd)),
                            'foreground': hwnd == foreground})
        return True
    callback = callback_type(visit)
    user.EnumWindows.argtypes = [callback_type, wintypes.LPARAM]
    user.EnumWindows(callback, 0)
    return {'status': 'observed', 'foreground_process_id': fg_pid.value,
            'foreground_class': cls.value, 'powerpoint_process_id': process_id,
            'powerpoint_windows': windows,
            'window_titles_or_document_contents_read': False}


def retry_busy_com_call(operation, callback, receipt):
    """Retry only explicit Office busy HRESULTs on owned/idempotent calls."""
    started = time.monotonic()
    entry = {'operation': operation, 'max_attempts': COM_BUSY_ATTEMPTS,
             'timeout_seconds': COM_BUSY_TIMEOUT_SECONDS, 'attempts': [],
             'status': 'running'}
    receipt.setdefault('com_calls', []).append(entry)
    for attempt in range(1, COM_BUSY_ATTEMPTS + 1):
        try:
            result = callback()
            entry.update(status='completed', attempt_count=attempt,
                         rejected_calls=len(entry['attempts']),
                         elapsed_seconds=round(time.monotonic() - started, 3))
            return result
        except Exception as exc:
            raw = getattr(exc, 'hresult', None)
            code = raw & 0xFFFFFFFF if type(raw) is int else None
            record = {'attempt': attempt, 'elapsed_seconds': round(time.monotonic() - started, 3),
                      'type': type(exc).__name__, 'message': str(exc)[:1024],
                      'hresult': raw, 'hresult_hex': f'0x{code:08X}' if code is not None else None,
                      'retryable': code in COM_BUSY_HRESULTS}
            entry['attempts'].append(record)
            if code not in COM_BUSY_HRESULTS:
                entry.update(status='non_retryable_failure', attempt_count=attempt)
                raise
            record['hresult_name'] = COM_BUSY_HRESULTS[code]
            if len(entry['attempts']) == 1:
                pid = receipt.get('powerpoint_process', {}).get('process_id')
                try:
                    entry['office_window_observation'] = office_window_snapshot(pid)
                except Exception as observation_error:
                    entry['office_window_observation'] = {
                        'status': 'diagnostic_unavailable',
                        'type': type(observation_error).__name__, 'error': str(observation_error)[:1024]}
            remaining = COM_BUSY_TIMEOUT_SECONDS - (time.monotonic() - started)
            if attempt == COM_BUSY_ATTEMPTS or remaining <= 0:
                entry.update(status='retry_exhausted', attempt_count=attempt,
                             elapsed_seconds=round(time.monotonic() - started, 3))
                raise
            delay = min(1.0, .25 * (2 ** min(attempt - 1, 2)), remaining)
            record['retry_delay_seconds'] = round(delay, 3)
            time.sleep(delay)


def run(input_path, root, *, slides=None, width_px=1600):
    root, input_path = Path(root), Path(input_path)
    if (not root.is_absolute() or not input_path.is_absolute() or input_path.parent.resolve() != root.resolve()
            or input_path.name != 'deck.pptx' or any(p.is_symlink() for p in [root, input_path, *root.parents])):
        raise ValueError('Office may open only deck.pptx inside the explicit private job root')
    if not root.is_dir() or any((root/name).exists() for name in ('deck.pdf', 'native_all_slides.pdf', 'PPTX_NATIVE_RECEIPT.json')) or list(root.glob('slide_*.png')) or list(root.glob('slide_*.pdf')):
        raise ValueError('Office export paths must be fresh')
    receipt = {'status': 'running', 'backend': 'Windows PowerPoint native save/PDF/PNG',
               'application_quit_called': False, 'existing_deck_contents_read': False,
               'owned_deck_closed': False, 'cleanup_errors': [], 'visual_acceptance': 'pending_actual_image_review'}
    app = deck = None
    mutex = None
    initialized = False
    before_count = after_count = None
    failure = None
    try:
        receipt['desktop_preflight'] = desktop_preflight()
        mutex = acquire_host_mutex()
        receipt['host_serialization'] = mutex[2]
        original, original_parts = read_package(input_path)
        receipt['intent_sha256'] = hashlib.sha256(original).hexdigest()
        before = inspect_validated_package(input_path, original, original_parts)
        import pythoncom
        import win32com.client
        pythoncom.CoInitialize()
        initialized = True
        app = win32com.client.DispatchEx('PowerPoint.Application')
        receipt['powerpoint_version'] = str(app.Version)
        receipt['powerpoint_name'] = str(app.Name)
        before_count = retry_busy_com_call(
            'count_presentations_before_open', lambda: int(app.Presentations.Count), receipt)
        deck = app.Presentations.Open(str(input_path), 0, 0, 0)
        slide_count = int(deck.Slides.Count)
        selected, width_px = render_options(slide_count, slides, width_px)
        deck.Saved = 0
        deck.Save()
        if str(Path(str(deck.FullName)).resolve()).casefold() != str(input_path.resolve()).casefold():
            raise RuntimeError('Opened PowerPoint document identity differs from the job-owned candidate')
        receipt['powerpoint_process'] = application_process_identity(
            app, receipt['desktop_preflight']['process_session_id'], input_path)
        saved, saved_parts = read_package(input_path)
        after = inspect_validated_package(input_path, saved, saved_parts)
        receipt['native_part_changes'] = native_diff(original_parts, saved_parts)
        changed = shape_diff(before, after)
        receipt['native_object_change_count'] = len(changed)
        # A native Office save can normalise every freeform in a complex figure.
        # Retain a full, ID-keyed audit on disk while keeping the chat receipt small.
        if len(changed) > 20:
            details = [{'slide': row['slide'], 'shape_id': row['shape_id'],
                        'before_exists': row['before'] is not None, 'after_exists': row['after'] is not None,
                        'changed_fields': sorted(k for k in set(row['before'] or {}) | set(row['after'] or {})
                                                 if (row['before'] or {}).get(k) != (row['after'] or {}).get(k))}
                       for row in changed]
            write_json(root/'NATIVE_OBJECT_CHANGES.json', details)
            receipt['native_object_changes'] = {'path': 'NATIVE_OBJECT_CHANGES.json', 'count': len(details)}
        else:
            receipt['native_object_changes'] = changed
        receipt['text_overflow'] = overflow_checks(deck, after)
        width, height = float(deck.PageSetup.SlideWidth), float(deck.PageSetup.SlideHeight)
        if not all(math.isfinite(v) and 0 < v <= 6000 for v in (width, height)) or not .1 <= height/width <= 10:
            raise ValueError('Invalid or excessive canvas')
        preview_height = max(1, round(width_px*height/width))
        if preview_height*width_px*len(selected) > 80_000_000:
            raise ValueError('Preview budget exceeds 80 million pixels')
        # The PPTX was saved above with its original hidden-slide flags. Visibility
        # changes below are limited to this owned in-memory deck and are restored.
        with visible_export_slides(deck, slide_count) as hidden:
            receipt['temporarily_visible_slide_indices'] = hidden
            receipt['pdf_export'] = export_selected_pdf(deck, root, selected, slide_count)
            for index in selected:
                deck.Slides.Item(index).Export(str(root/f'slide_{index:02d}.png'), 'PNG', width_px, preview_height)
        receipt['hidden_slide_visibility_restored'] = True
        if not (root/'deck.pdf').read_bytes().startswith(b'%PDF-'):
            raise RuntimeError('PowerPoint did not produce a PDF')
        from pypdf import PdfReader
        from PIL import Image
        if len(PdfReader(root/'deck.pdf').pages) != len(selected):
            raise RuntimeError('PDF page count does not match the deck')
        for preview in root.glob('slide_*.png'):
            with Image.open(preview) as image:
                if image.size != (width_px, preview_height):
                    raise RuntimeError('PowerPoint PNG dimensions differ from the requested size')
                image.verify()
        receipt['pdf_content'] = _pdf_vector_summary(root/'deck.pdf')
        receipt['rendered_slides'] = selected
        receipt['preview_size_px'] = [width_px, preview_height]
        receipt.update(slide_count=slide_count, page_width_pt=width, page_height_pt=height,
                       saved_sha256=hashlib.sha256(input_path.read_bytes()).hexdigest())
    except Exception as exc:
        failure = exc
        if isinstance(exc, ProcessBindingError):
            receipt['process_binding_diagnostics'] = exc.details
    finally:
        if deck is not None:
            try:
                retry_busy_com_call('mark_owned_deck_saved_for_cleanup',
                                    lambda: setattr(deck, 'Saved', -1), receipt)
                retry_busy_com_call('close_owned_deck', lambda: deck.Close(), receipt)
                receipt['owned_deck_closed'] = True
            except Exception as exc:
                receipt['cleanup_errors'].append({'operation': 'close_owned_deck', 'error': str(exc)})
            deck = None
        if app is not None:
            try:
                after_count = retry_busy_com_call(
                    'count_presentations_after_close', lambda: int(app.Presentations.Count), receipt)
            except Exception as exc:
                receipt['cleanup_errors'].append({'operation': 'count_presentations', 'error': str(exc)})
            app = None
        if initialized:
            pythoncom.CoUninitialize()
        if mutex is not None:
            try:
                release_host_mutex(*mutex[:2])
            except Exception as exc:
                receipt['cleanup_errors'].append({'operation': 'release_host_mutex', 'error': str(exc)})
    receipt.update(presentations_before_open=before_count, presentations_after_close=after_count,
                   presentation_count_restored=before_count is not None and before_count == after_count)
    if failure is None and (not receipt['owned_deck_closed'] or not receipt['presentation_count_restored'] or receipt['cleanup_errors']):
        failure = RuntimeError('Could not verify cleanup of the owned presentation')
    if failure is None:
        receipt['status'] = 'completed'
    else:
        receipt.update(status='failed', error={'type': type(failure).__name__, 'message': str(failure)})
    write_json(root/'PPTX_NATIVE_RECEIPT.json', receipt)
    if failure is not None:
        raise RuntimeError(f'Native rendering failed: {type(failure).__name__}: {failure}; see PPTX_NATIVE_RECEIPT.json') from failure
    return receipt


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--preflight', action='store_true')
    parser.add_argument('--input', type=Path)
    parser.add_argument('--root', type=Path)
    parser.add_argument('--slides', help='Comma-separated, unique one-based slide indices in output order')
    parser.add_argument('--width-px', type=int, default=1600)
    args = parser.parse_args()
    if args.preflight:
        print(json.dumps(desktop_preflight()))
    elif args.input and args.root:
        slides = [int(value) for value in args.slides.split(',')] if args.slides else None
        print(json.dumps(run(args.input, args.root, slides=slides, width_px=args.width_px), ensure_ascii=False))
    else:
        parser.error('Use --preflight or --input and --root')
