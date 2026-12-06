"""Canonical Drive review URLs derived from observed file identities."""
from __future__ import annotations

import re

from paper_studio.security.policy import fail

FILE_ID = re.compile(r"[A-Za-z0-9_-]{1,256}")
FOLDER_MIME = "application/vnd.google-apps.folder"


def file_url(file_id):
    """Format an observed ID. Formatting alone supplies no access evidence."""
    if not isinstance(file_id, str) or FILE_ID.fullmatch(file_id) is None:
        fail("DRIVE_PROTOCOL", "A verified Google Drive file ID is required")
    return "https://drive.google.com/file/d/" + file_id + "/view?usp=drivesdk"


def verified_file_url(metadata, expected_id, *, expected_mime=None, expected_parent=None):
    """Use an existing metadata readback after the caller's authorization checks.

    This helper makes no requests and grants no permissions. Callers retain
    their existing private or shared folder policy before presenting the URL.
    """
    file_url(expected_id)
    if not isinstance(metadata, dict) or metadata.get("id") != expected_id:
        fail("DRIVE_READBACK_MISMATCH", "Drive metadata returned another file identity")
    mime = metadata.get("mimeType")
    parents = metadata.get("parents")
    if (not isinstance(mime, str) or not mime or mime == FOLDER_MIME
            or any(ord(c) < 32 for c in mime) or not isinstance(parents, list)
            or not parents or any(not isinstance(parent, str) or FILE_ID.fullmatch(parent) is None for parent in parents)
            or len(set(parents)) != len(parents) or metadata.get("trashed") is True):
        fail("DRIVE_READBACK_MISMATCH", "Drive preview needs a readable file and its actual parent metadata")
    if expected_mime is not None and mime != expected_mime:
        fail("DRIVE_READBACK_MISMATCH", "Drive preview MIME differs from its approved source")
    if expected_parent is not None and parents != [expected_parent]:
        fail("DRIVE_READBACK_MISMATCH", "Drive preview parent differs from its approved project folder")
    return file_url(expected_id)


def normalize_verified_receipt(value):
    """Normalize presentation copies of historical receipts without rewriting them."""
    if isinstance(value, list):
        return [normalize_verified_receipt(item) for item in value]
    if not isinstance(value, dict):
        return value
    result = {key: normalize_verified_receipt(item) for key, item in value.items()}
    identity = result.get("file_id", result.get("id"))
    if identity is not None and any(key in result for key in ("url", "drive_url", "preview_url")):
        legacy_upload = (result.get("server_sha256_verified") is True
                         and isinstance(result.get("sha256"), str)
                         and re.fullmatch(r"[0-9a-f]{64}", result["sha256"]) is not None
                         and type(result.get("bytes")) is int and result["bytes"] >= 0
                         and isinstance(result.get("md5"), str)
                         and re.fullmatch(r"[0-9a-f]{32}", result["md5"]) is not None)
        access = result.get("access_verified") is True or result.get("owner_only_verified") is True or legacy_upload
        verified = (result.get("metadata_verified") is True
                    and access
                    and result.get("cloud_verified") is not False
                    and result.get("cloud_status") not in ("pending", "awaiting_remote_byte_verification"))
        for key in ("url", "drive_url", "preview_url"):
            if key in result:
                if verified:
                    result[key] = file_url(identity)
                else:
                    result.pop(key)
    return result
