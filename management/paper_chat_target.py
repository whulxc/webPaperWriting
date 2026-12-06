"""Project-local routing to an existing ChatGPT chat through Codex App tools.

The saved target is private metadata. This command never sends a message, reads
credentials, opens a browser, or grants permission for a future consultation.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import uuid

from paper_studio.bootstrap.workspace import _atomic, _lock, _project_metadata, _read
from paper_studio.binding.lifecycle import describe_binding
from paper_studio.security.policy import encoded, fail, load_config, no_links, sha

SCHEMA = "webpaperwriting.chat-target.v1"
WORKER_FLAG = "PAPER_CHAT_TARGET_HOST_WORKER"
IDENTITY_EVIDENCE_FIELDS = frozenset({"connection_authority_sha256", "binding_generation_source"})
RELEASE_METADATA_FIELDS = frozenset({"version", "release_id", "path", "manifest_path",
                                    "manifest_sha256", "source_sha256", "git_commit"})
WORKER = """import importlib.util,json,os,subprocess,sys
from pathlib import Path
module_root,arguments=sys.argv[1],sys.argv[2]
sys.path.insert(0,module_root)
source=Path(module_root)/'paper-studio'
if source.is_dir():sys.path.insert(0,str(source))
os.environ['PAPER_CHAT_TARGET_HOST_WORKER']='1'
if importlib.util.find_spec('yaml') is None:
    helper=Path.home()/'.local/bin/codex-toolchain'
    if not helper.is_file() or os.environ.get('PAPER_CHAT_TARGET_YAML_BRIDGE')=='1':
        raise SystemExit('Existing WSL Python with PyYAML is required')
    from management.paper_chat_target import WORKER
    env=os.environ.copy()
    env['PAPER_CHAT_TARGET_YAML_BRIDGE']='1'
    raise SystemExit(subprocess.run([str(helper),'run','python','--host','wsl','--',
                                    '-I','-X','utf8','-B','-c',WORKER,module_root,arguments],env=env).returncode)
from management.paper_project import main
raise SystemExit(main(json.loads(arguments)))
"""


def _windows_host():
    return os.name == "nt"


def _json(path):
    value = json.loads(_read(no_links(Path(path)), 256 * 1024))
    if not isinstance(value, dict):
        fail("CHAT_TARGET_INVALID", "Chat routing metadata must be an object")
    return value


def _uuid(value):
    try:
        valid = str(uuid.UUID(value)) == value.lower()
    except (TypeError, ValueError, AttributeError):
        valid = False
    if not valid:
        fail("INVALID_ARGUMENT", "Use the exact ChatGPT conversation UUID returned by Codex App")
    return value.lower()


def _authority_sha256(path, cfg):
    """Hash the verified full connection, excluding known publication labels only."""
    raw = _read(no_links(Path(path)), 1024 * 1024)
    if sha(raw) != cfg["_config_revision"]:
        fail("CONFIG_CHANGED", "The connection changed while checking its routing identity")
    def unique(pairs):
        value = {}
        for key, item in pairs:
            if key in value:
                fail("CONFIG_INVALID", "The connection contains duplicate configuration fields")
            value[key] = item
        return value
    value = json.loads(raw, object_pairs_hook=unique)
    if isinstance(value.get("extension_version"), str):
        value.pop("extension_version")
    release = value.get("release")
    if isinstance(release, dict):
        # Unknown fields or unexpected types remain authority-bearing. A future
        # configuration option must not silently become publication metadata.
        remaining = {key: item for key, item in release.items()
                     if key not in RELEASE_METADATA_FIELDS or not isinstance(item, str)}
        if remaining:
            value["release"] = remaining
        else:
            value.pop("release")
    return sha(encoded(value))


def _same_identity(saved, current):
    if not IDENTITY_EVIDENCE_FIELDS.intersection(saved):
        # Older records have no proof of an unchanged authority. Preserve their
        # original exact-revision semantics until an authorised CAS upgrades them.
        return saved == {key: item for key, item in current.items()
                         if key not in IDENTITY_EVIDENCE_FIELDS}
    if set(saved) != set(current):
        return False
    ignored = {"connection_revision"}
    if saved.get("binding_generation_source") == current.get("binding_generation_source") == "connection_revision":
        ignored.add("binding_generation")
    return all(saved[key] == current[key] for key in current if key not in ignored)


def _identity(paper_root, connection_config):
    paper = no_links(Path(paper_root))
    if not paper.is_dir():
        fail("PROJECT_DENIED", "Select an existing PaperWriting directory")
    contract = _project_metadata(paper / "PROJECT.yaml")
    setup_path = paper / "PROJECT_SETUP.json"
    setup = _json(setup_path) if setup_path.exists() else None
    if setup:
        if (setup.get("schema") != "webpaperwriting.project-setup.v1"
                or setup.get("paper_writing_root") != str(paper)
                or not isinstance(setup.get("connection_config"), str)):
            fail("PROJECT_DENIED", "Paper setup identity does not match this directory")
        if connection_config and str(no_links(Path(connection_config))) != setup["connection_config"]:
            fail("PROJECT_DENIED", "Use the connection registered by this paper setup")
        connection_config = setup["connection_config"]
    if not connection_config:
        fail("INVALID_ARGUMENT", "A legacy project requires its existing --connection-config")
    config_path = no_links(Path(connection_config))
    cfg = load_config(config_path)
    authority = _authority_sha256(config_path, cfg)
    project_id = cfg["project_id"]
    if (cfg["project_root"] != str(paper)
            or contract.get("project_id") != project_id
            or contract.get("paper_writing_root") != str(paper)
            or setup and setup.get("project_id") != project_id):
        fail("PROJECT_DENIED", "Paper contract, setup and current connection must select the same project")
    original = contract.get("original_project_root")
    if not isinstance(original, str):
        fail("PROJECT_DENIED", "The paper contract must identify its original research root")
    research = no_links(Path(original))
    if setup and setup.get("project_root") != str(research):
        fail("PROJECT_DENIED", "Research root differs from the registered paper setup")
    state = no_links(Path(cfg["state_root"]))
    if any(state.is_relative_to(root) or root.is_relative_to(state) for root in (paper, research)):
        fail("CHAT_TARGET_PRIVATE_ROOT_REQUIRED", "Use the existing private state directory outside the research project")
    name = setup.get("connection_name") if setup else contract.get("connection_display_name") or cfg.get("project_name")
    if (not isinstance(name, str) or not name.strip() or len(name) > 200
            or any(ord(character) < 32 for character in name)):
        fail("PROJECT_DENIED", "The project needs its registered connection display name")
    binding = describe_binding(cfg)
    # A lifecycle generation rotates on unbind/rebind. Keep the revision fallback
    # for legacy records; new records separately prove unchanged authority.
    revision = binding.get("generation") or cfg["_config_revision"]
    identity = {"project_id": project_id, "paper_root": str(paper),
                "research_root": str(research), "connection_config": str(config_path),
                "connection_name": name, "binding_generation": revision,
                "connection_revision": cfg["_config_revision"],
                "connection_authority_sha256": authority,
                "binding_generation_source": "lifecycle" if binding.get("generation") else "connection_revision"}
    namespace = sha(encoded({"project_id": project_id, "paper_root": str(paper)}))[:32]
    location = no_links(state / "chat-targets" / namespace / "target.json")
    return identity, location, binding


def _target(path, identity):
    if not path.exists():
        return None
    value = _json(path)
    if (set(value) != {"schema", "identity", "target"}
            or value.get("schema") != SCHEMA or not isinstance(value.get("identity"), dict)
            or not isinstance(value.get("target"), dict)
            or set(value["target"]) != {"source", "thread_id", "title"}
            or value["target"].get("source") != "chatgpt"):
        fail("CHAT_TARGET_INVALID", "Saved target metadata has an unsupported format")
    _uuid(value["target"]["thread_id"])
    _title(value["target"]["title"])
    if any(value["identity"].get(key) != identity[key]
           for key in ("project_id", "paper_root", "research_root")):
        fail("CHAT_TARGET_PROJECT_MISMATCH", "Saved destination belongs to another project")
    return value


def _title(value):
    if (not isinstance(value, str) or not value.strip() or len(value) > 300
            or any(ord(character) < 32 for character in value)):
        fail("INVALID_ARGUMENT", "Use the exact nonempty ChatGPT conversation title")
    return value


def _result(identity, path, binding, value):
    stale = value is not None and not _same_identity(value["identity"], identity)
    status = "stale" if stale else "configured" if value else "not_configured"
    return {"status": status, "project_id": identity["project_id"],
            "connection_name": identity["connection_name"], "binding_state": binding["state"],
            "routing_path": str(path), "target": value["target"] if value and not stale else None,
            "expected_thread_id": value["target"]["thread_id"] if value else None,
            "delivery": "codex_app_tools", "message_sent": False,
            "next_action": ("Recheck this project's ChatGPT destination before updating its saved route"
                            if stale else "Read and verify the selected chat with Codex App before an explicitly requested send"
                            if value else "Select an existing ChatGPT chat in Codex App, then save its returned ID and title")}


def chat_target(*, paper_root, connection_config=None, thread_id=None, title=None,
                expected_thread_id=None, clear=False):
    """Inspect or atomically compare-and-set one private project destination."""
    if (bool(thread_id) != bool(title) or clear and thread_id
            or not (thread_id or clear) and expected_thread_id):
        fail("INVALID_ARGUMENT", "Use --thread-id with --title, or --clear with --expected-thread-id")
    if thread_id:
        thread_id = _uuid(thread_id)
        _title(title)
    if expected_thread_id:
        expected_thread_id = _uuid(expected_thread_id)
    identity, path, binding = _identity(paper_root, connection_config)
    if not thread_id and not clear:
        return _result(identity, path, binding, _target(path, identity))
    if clear and not path.exists():
        return _result(identity, path, binding, None)
    if binding["state"] == "unbound" and not clear:
        fail("PROJECT_UNBOUND", "Bind this project's connection before saving its ChatGPT destination")
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with _lock(path.parent / ".target.lock"):
        current_identity, current_path, current_binding = _identity(paper_root, connection_config)
        if identity != current_identity or path != current_path or binding != current_binding:
            fail("CONFIG_CHANGED", "The project connection changed before its target could be saved")
        previous = _target(path, identity)
        actual = previous["target"]["thread_id"] if previous else None
        candidate = None if clear else {"schema": SCHEMA, "identity": identity,
                                        "target": {"source": "chatgpt", "thread_id": thread_id, "title": title}}
        if previous == candidate:
            return _result(identity, path, binding, previous)
        if (previous is not None and candidate is not None and expected_thread_id is None
                and previous["target"] == candidate["target"]
                and _same_identity(previous["identity"], identity)):
            return _result(identity, path, binding, previous)
        if (previous is not None and expected_thread_id != actual
                or previous is None and expected_thread_id is not None):
            fail("CHAT_TARGET_CHANGED", "Read the current saved chat ID and pass it as --expected-thread-id")
        if clear:
            if expected_thread_id is None:
                fail("INVALID_ARGUMENT", "Clearing a saved destination requires --expected-thread-id")
            if previous:
                path.unlink()
            return _result(identity, path, binding, None)
        _atomic(path, encoded(candidate))
        return _result(identity, path, binding, candidate)


def dispatch(arguments):
    """Forward Windows access to WSL-owned project metadata without a browser."""
    if (not arguments or arguments[0] != "chat-target" or not _windows_host()
            or os.environ.get(WORKER_FLAG) == "1"):
        return None
    from paper_studio.references import library_host as host
    from paper_studio.references.corpus_runtime import windows_to_wsl
    root = host._flag(arguments, "--paper-root")
    if not root:
        return None
    candidates = [host._distro(root), host._distro(str(Path.cwd()))]
    distro = host._distribution(candidates) if any(candidates) or host._is_posix(root) else None
    native = host._native_path(root, distro) if distro else root
    setup_path = Path(native) / "PROJECT_SETUP.json"
    setup = _json(setup_path) if setup_path.exists() else {}
    contract = _project_metadata(Path(native) / "PROJECT.yaml")
    config = host._flag(arguments, "--connection-config") or setup.get("connection_config")
    if not any(host._is_posix(value) for value in (config, contract.get("paper_writing_root"))):
        return None
    distro = distro or host._distribution(candidates)
    executable = host.shutil.which("wsl.exe")
    if not executable:
        fail("WSL_UNAVAILABLE", "Run this command from the project's existing WSL host")
    module_root = windows_to_wsl(Path(__file__).absolute().parent.parent, distro)
    translated = host._translate(arguments, str(Path.cwd()), distro)
    command = [executable, "--distribution", distro, "--exec", "python3", "-I", "-X", "utf8", "-B",
               "-c", WORKER, module_root, json.dumps(translated, ensure_ascii=False)]
    return subprocess.run(command, check=False).returncode

