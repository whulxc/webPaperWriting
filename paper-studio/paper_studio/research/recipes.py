"""Locally pinned research recipes executed over bounded immutable inputs."""
from __future__ import annotations

import base64
import hashlib
import json
import os
from pathlib import Path
import re
import stat

from paper_studio.security.policy import fail, no_links
from paper_studio.security.sandbox import run_sandbox, relative_path

STREAM_BYTES = 1024 * 1024
SCRIPT_BYTES = 1024 * 1024
SUMMARY_BYTES = 32 * 1024
ARTIFACT_CHUNK_BYTES = 32 * 1024
MANIFEST_BYTES = 128 * 1024
MANIFEST_NAME = "artifact-manifest.json"
DEFAULT_INPUT_BYTES = 1024 * 1024 * 1024
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}\Z")
DIGEST = re.compile(r"[a-f0-9]{64}\Z")


def _api():
    from paper_studio.research.files import open_file, file_revision
    return open_file, file_revision


def validate_recipes(cfg):
    recipes = cfg.get("research_project", {}).get("recipes", {})
    if not isinstance(recipes, dict):
        fail("CONFIG_INVALID", "Research recipes must be a mapping")
    for name, entry in recipes.items():
        if not isinstance(name, str) or not NAME.fullmatch(name):
            fail("CONFIG_INVALID", "Research recipe name is invalid")
        if not isinstance(entry, dict) or not {"script", "sha256"} <= entry.keys() or entry.keys() - {"script", "sha256", "max_input_bytes"}:
            fail("CONFIG_INVALID", "Each research recipe requires a pinned script")
        try:
            relative_path(entry["script"])
        except (TypeError, ValueError):
            fail("CONFIG_INVALID", "Recipe script must be project relative")
        if not entry["script"].endswith(".py") or not isinstance(entry["sha256"], str) or not DIGEST.fullmatch(entry["sha256"]):
            fail("CONFIG_INVALID", "Recipe requires a Python script and SHA-256")
        maximum = entry.get("max_input_bytes", DEFAULT_INPUT_BYTES)
        if type(maximum) is not int or maximum <= 0:
            fail("CONFIG_INVALID", "Recipe input budget must be a positive integer")
    return recipes


def _recipe(cfg, name):
    recipes = validate_recipes(cfg)
    if name not in recipes:
        fail("RECIPE_DENIED", "Unknown locally configured research recipe")
    return {**recipes[name], "max_input_bytes": recipes[name].get("max_input_bytes", DEFAULT_INPUT_BYTES)}


def _stream(fd, maximum, destination=None):
    initial = os.fstat(fd)
    if not stat.S_ISREG(initial.st_mode) or initial.st_nlink != 1 or initial.st_size > maximum:
        fail("INPUT_LIMIT", "Recipe input is linked, nonregular, or exceeds its configured budget")
    os.lseek(fd, 0, os.SEEK_SET)
    digest = hashlib.sha256()
    total = 0
    while True:
        block = os.read(fd, min(STREAM_BYTES, maximum + 1 - total))
        if not block:
            break
        total += len(block)
        if total > maximum:
            fail("INPUT_LIMIT", "Recipe input exceeds its configured budget")
        digest.update(block)
        if destination is not None:
            destination.write(block)
    final = os.fstat(fd)
    identity = lambda value: (value.st_dev, value.st_ino, value.st_size, value.st_mtime_ns, value.st_ctime_ns)
    if identity(initial) != identity(final) or total != initial.st_size:
        fail("REVISION_CONFLICT", "Recipe input changed during streaming")
    return digest.hexdigest(), total


def _check_script(cfg, entry, destination=None):
    open_file, _ = _api()
    with open_file(cfg, entry["script"]) as (fd, info):
        digest, count = _stream(fd, SCRIPT_BYTES, destination)
    if digest != entry["sha256"]:
        fail("RECIPE_CHANGED", "Locally pinned analysis script changed")
    return count


def plan(cfg, recipe, path):
    entry = _recipe(cfg, recipe)
    _check_script(cfg, entry)
    open_file, revision = _api()
    with open_file(cfg, path) as (fd, info):
        count = info.st_size
        if count > entry["max_input_bytes"]:
            fail("INPUT_LIMIT", "Recipe data exceeds its configured input budget")
        current = revision(info)
    return {"recipe": recipe, "script": entry["script"], "script_sha256": entry["sha256"],
            "max_input_bytes": entry["max_input_bytes"], "source_revision": current,
            "source_bytes": count, "expected_revision": current, "build_executed": False}


def _reject_constant(value):
    raise ValueError("Nonfinite JSON is forbidden")


def _open_result(root, relative):
    if relative_path(relative) != relative:
        fail("INVALID_PATH", "Artifact name must be a normalized relative path")
    root = no_links(Path(root))
    descriptors = []
    descriptor = None
    try:
        current = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        descriptors.append(current)
        parts = Path(relative).parts
        for component in parts[:-1]:
            current = os.open(component, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=current)
            descriptors.append(current)
        descriptor = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=current)
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            fail("ARTIFACT_CHANGED", "Analysis artifact is linked or nonregular")
        return descriptor, info
    except BaseException:
        if descriptor is not None:
            os.close(descriptor)
        raise
    finally:
        for current in reversed(descriptors):
            os.close(current)

def _file_identity(info):
    return {"device": info.st_dev, "inode": info.st_ino, "bytes": info.st_size,
            "mtime_ns": info.st_mtime_ns, "ctime_ns": info.st_ctime_ns}


def _artifacts(output, limits):
    folder = output / "artifacts"
    if not folder.is_dir() or folder.is_symlink():
        fail("RECIPE_RESULT_INVALID", "Recipe must create its artifacts directory")
    summary_fd, _ = _open_result(folder, "summary.json")
    try:
        digest, count = _stream(summary_fd, SUMMARY_BYTES)
        os.lseek(summary_fd, 0, os.SEEK_SET)
        raw = os.read(summary_fd, count)
        if hashlib.sha256(raw).hexdigest() != digest:
            fail("ARTIFACT_CHANGED", "Recipe summary changed during reading")
    finally:
        os.close(summary_fd)
    try:
        summary = json.loads(raw, parse_constant=_reject_constant)
    except (ValueError, UnicodeError, RecursionError):
        fail("RECIPE_RESULT_INVALID", "Recipe summary.json must be finite UTF-8 JSON")
    if not isinstance(summary, dict):
        fail("RECIPE_RESULT_INVALID", "Recipe summary.json must be an object")
    artifacts = []
    identities = {}
    for parent, directories, files in os.walk(folder, followlinks=False):
        for name in directories:
            candidate = Path(parent) / name
            if candidate.is_symlink():
                fail("ARTIFACT_CHANGED", "Analysis output contains a symlink")
        for name in sorted(files):
            relative = (Path(parent) / name).relative_to(folder).as_posix()
            if len(relative.encode("utf-8")) > 256:
                fail("OUTPUT_LIMIT", "Analysis artifact name exceeds 256 UTF-8 bytes")
            fd, before = _open_result(folder, relative)
            try:
                digest, count = _stream(fd, limits["max_output_bytes"])
                if _file_identity(os.fstat(fd)) != _file_identity(before):
                    fail("ARTIFACT_CHANGED", "Analysis artifact changed during finalization")
            finally:
                os.close(fd)
            if relative not in {"summary.json", "result.json"}:
                artifacts.append({"name": relative, "bytes": count, "sha256": digest})
                identities[relative] = _file_identity(before)
    if len(artifacts) > min(limits["max_files"], 128):
        fail("OUTPUT_LIMIT", "Analysis artifact manifest exceeds 128 files")
    artifacts.sort(key=lambda value: value["name"])
    return summary, artifacts, identities


def _write_artifact_manifest(folder, result, identities):
    manifest = {
        "schema": "paper-studio.research-artifacts.v1",
        "source": {key: result[key] for key in ("source_revision", "source_sha256", "source_bytes")},
        "artifacts": [{**entry, "identity": identities[entry["name"]]} for entry in result["artifacts"]],
    }
    raw = json.dumps(manifest, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()
    if len(raw) > MANIFEST_BYTES:
        fail("OUTPUT_LIMIT", "Private analysis artifact manifest exceeds its byte budget")
    # The worker can write only folder/output. This host-owned receipt is its
    # sibling and is created after the sandbox process tree has finished.
    fd = os.open(folder / MANIFEST_NAME, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as target:
        target.write(raw)
        target.flush()
        os.fsync(target.fileno())


def _read_artifact_manifest(folder, result):
    fd, before = _open_result(folder, MANIFEST_NAME)
    try:
        if before.st_size > MANIFEST_BYTES or before.st_uid != os.getuid():
            fail("ARTIFACT_CHANGED", "Private analysis artifact manifest is unavailable or insecure")
        raw = os.read(fd, MANIFEST_BYTES + 1)
        if len(raw) != before.st_size or _file_identity(os.fstat(fd)) != _file_identity(before):
            fail("ARTIFACT_CHANGED", "Private analysis artifact manifest changed during reading")
    finally:
        os.close(fd)
    try:
        manifest = json.loads(raw, parse_constant=_reject_constant)
    except (ValueError, UnicodeError, RecursionError):
        fail("ARTIFACT_CHANGED", "Private analysis artifact manifest is invalid")
    source = {key: result.get(key) for key in ("source_revision", "source_sha256", "source_bytes")}
    if not isinstance(manifest, dict) or manifest.get("schema") != "paper-studio.research-artifacts.v1" or manifest.get("source") != source:
        fail("ARTIFACT_CHANGED", "Artifact manifest does not match the completed analysis source")
    entries = manifest.get("artifacts")
    if not isinstance(entries, list) or len(entries) > 128:
        fail("ARTIFACT_CHANGED", "Private analysis artifact manifest is invalid")
    return entries


def run(cfg, spec, path, expected_revision, expected_sha256, work_dir):
    if not isinstance(spec, dict):
        fail("INVALID_ARGUMENT", "A recipe plan is required")
    entry = _recipe(cfg, spec.get("recipe"))
    if any(spec.get(key) != entry[value] for key, value in
           (("script", "script"), ("script_sha256", "sha256"), ("max_input_bytes", "max_input_bytes"))):
        fail("RECIPE_CHANGED", "Recipe plan differs from local authorization")
    if expected_revision != spec.get("source_revision"):
        fail("REVISION_CONFLICT", "Recipe input guards differ from the plan")
    folder = no_links(Path(work_dir))
    if folder.exists() and (not folder.is_dir() or any(folder.iterdir())):
        fail("PATH_DENIED", "Recipe work directory must be fresh or empty")
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    snapshot = folder / "input"
    snapshot.mkdir(mode=0o700)
    with (snapshot / "recipe.py").open("xb") as target:
        script_bytes = _check_script(cfg, entry, target)
    open_file, revision = _api()
    with open_file(cfg, path) as (fd, info):
        if revision(info) != expected_revision:
            fail("REVISION_CONFLICT", "Analysis source revision changed")
        with (snapshot / "data").open("xb") as target:
            digest, count = _stream(fd, entry["max_input_bytes"], target)
    if (expected_sha256 is not None and digest != expected_sha256) or count != spec.get("source_bytes"):
        fail("REVISION_CONFLICT", "Analysis source bytes changed")
    output = folder / "output"
    limits = {**cfg.get("limits", {}), "max_input_bytes": entry["max_input_bytes"] + script_bytes}
    toolchain = cfg.get("toolchain", {})
    isolated = {"limits": limits, "toolchain": {key: toolchain[key] for key in ("python_prefix",) if key in toolchain}}
    run_sandbox(snapshot, output, "research", {"script_sha256": entry["sha256"]}, isolated)
    from paper_studio.security.sandbox import DEFAULT_LIMITS
    summary, artifacts, identities = _artifacts(output, {**DEFAULT_LIMITS, **limits})
    _check_script(cfg, entry)
    result = {"source_revision": expected_revision, "source_sha256": digest, "source_bytes": count,
              "summary": summary, "artifacts": artifacts}
    _write_artifact_manifest(folder, result, identities)
    return result


def read_artifact(job_dir, result, name, offset=0, limit=ARTIFACT_CHUNK_BYTES):
    if type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= ARTIFACT_CHUNK_BYTES:
        fail("INVALID_ARGUMENT", "Artifact chunk must be at most 32 KiB")
    if not isinstance(name, str):
        fail("INVALID_ARGUMENT", "Artifact name is required")
    entries = [entry for entry in result.get("artifacts", []) if entry.get("name") == name]
    if len(entries) != 1:
        fail("NOT_FOUND", "Artifact is absent from the completed analysis manifest")
    entry = entries[0]
    if offset > entry["bytes"]:
        fail("INVALID_ARGUMENT", "Artifact offset exceeds its byte size")
    manifest = _read_artifact_manifest(no_links(Path(job_dir)), result)
    retained = [item for item in manifest if isinstance(item, dict) and item.get("name") == name]
    if len(retained) != 1 or any(retained[0].get(key) != entry[key] for key in ("bytes", "sha256")):
        fail("ARTIFACT_CHANGED", "Artifact does not match its private completion manifest")
    identity = retained[0].get("identity")
    fd, before = _open_result(Path(job_dir) / "output" / "artifacts", name)
    try:
        if _file_identity(before) != identity:
            fail("ARTIFACT_CHANGED", "Completed analysis artifact changed")
        total = entry["bytes"]
        requested = min(limit, total - offset)
        raw = os.pread(fd, requested, offset)
        if len(raw) != requested or _file_identity(os.fstat(fd)) != identity:
            fail("ARTIFACT_CHANGED", "Analysis artifact changed during chunk read")
    finally:
        os.close(fd)
    return {"name": name, "bytes": total, "sha256": entry["sha256"], "offset": offset,
            "chunk_bytes": len(raw), "chunk_sha256": hashlib.sha256(raw).hexdigest(),
            "data_base64": base64.b64encode(raw).decode("ascii"),
            "next_offset": offset + len(raw) if offset + len(raw) < total else None}
