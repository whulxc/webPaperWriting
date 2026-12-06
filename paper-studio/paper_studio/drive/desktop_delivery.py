"""Deliver a proven manuscript PDF through its configured Drive desktop folder."""
from __future__ import annotations

import re
from pathlib import PureWindowsPath

from paper_studio.drive import target_display
from paper_studio.security.policy import StudioError, fail, safe_read, sha


SCHEMA = 'paper-studio.desktop-delivery.v1'


def desktop_config(cfg):
    value = cfg.get('drive_desktop')
    if value is None:
        fail('DESKTOP_DELIVERY_NOT_CONFIGURED', 'This project has no configured Drive desktop folder')
    if (not isinstance(value, dict) or set(value) != {'project_folder', 'project_folder_id'}
            or not isinstance(value.get('project_folder_id'), str)
            or not re.fullmatch(r'[A-Za-z0-9_-]{1,200}', value['project_folder_id'])):
        fail('CONFIG_INVALID', 'drive_desktop requires a project_folder and fixed project_folder_id')
    from paper_studio.drive import desktop_copy
    try:
        folder = desktop_copy.validate_project_directory(value['project_folder'])
    except StudioError:
        fail('CONFIG_INVALID', 'drive_desktop.project_folder must be a valid Windows project directory name')
    return {**value, 'project_folder':folder}


def deliver_review(cfg, *, build_id, expected_sha256, version, language, current=False):
    """Copy exact proven build bytes and leave cloud synchronization unverified."""
    desktop = desktop_config(cfg)
    from paper_studio.drive import desktop_copy
    try:
        version = desktop_copy.validate_segment(version)
    except StudioError:
        fail('INVALID_ARGUMENT', 'Desktop delivery requires a valid Windows version directory name')
    if len(version)>64:
        fail('INVALID_ARGUMENT', 'Desktop delivery requires a bounded version label')
    if language not in ('en', 'zh') or type(current) is not bool:
        fail('INVALID_ARGUMENT', 'Desktop delivery requires en or zh and an explicit current-source policy')
    if not isinstance(expected_sha256, str) or not re.fullmatch(r'[0-9a-f]{64}', expected_sha256):
        fail('INVALID_ARGUMENT', 'Desktop delivery requires the expected PDF SHA256')

    source = target_display.review_build_source(cfg, build_id, language, current=current)
    path, identity = target_display.review_build_pdf(cfg, build_id)
    raw = safe_read(path.parent, path.name, target_display.MAX_BYTES)
    digest = sha(raw)
    if (not raw.startswith(b'%PDF-') or type(identity.get('bytes')) is not int
            or len(raw) != identity['bytes'] or digest != identity.get('sha256')):
        fail('ARTIFACT_TAMPERED', 'The selected primary PDF differs from its verified build identity')
    if digest != expected_sha256:
        fail('REVISION_CONFLICT', 'The selected PDF differs from the expected SHA256')

    filename = f'{version}_{language}_{build_id}.pdf'
    copied = desktop_copy.copy_review_pdf(raw, digest, desktop['project_folder'], version, filename)
    if (not isinstance(copied, dict) or copied.get('local_copy_verified') is not True
            or copied.get('sha256') != digest or copied.get('bytes') != len(raw)
            or copied.get('project_directory') != desktop['project_folder']
            or copied.get('version') != version or copied.get('filename') != filename
            or not isinstance(copied.get('windows_path'), str) or not copied['windows_path']
            or PureWindowsPath(copied['windows_path']) != PureWindowsPath(desktop_copy.DRIVE_ROOT)/desktop['project_folder']/version/filename):
        fail('DESKTOP_COPY_UNVERIFIED', 'The desktop copy did not confirm the expected destination and bytes')
    return {
        'schema': SCHEMA, 'delivery_mode': 'drive_desktop', 'project_id': cfg['project_id'],
        'build_id': build_id, 'version': version, 'language': language, 'filename': filename,
        'sha256': digest, 'bytes': len(raw), 'windows_path': copied['windows_path'],
        'reused': copied.get('reused', False), 'source_binding': source,
        'local_copy_verified': True, 'cloud_status': 'pending', 'cloud_verified': False,
        'cloud_lookup': {
            'folder_id': desktop['project_folder_id'], 'version': version, 'filename': filename,
            'expected_sha256': digest, 'expected_bytes': len(raw)}}
