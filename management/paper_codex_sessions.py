"""Register a project's trusted Codex App host and persistent primary chat."""
from __future__ import annotations

from copy import deepcopy
from contextlib import contextmanager
import json
import ntpath
import os
import posixpath
from pathlib import Path
import re
import stat
import subprocess
from uuid import uuid4

from paper_studio.codex_sessions import service
from paper_studio.codex_sessions.client import SessionError
from paper_studio.security.policy import atomic_json, encoded, fail, load_config, locked, no_links, select_project, sha

MAX_GRANT = 128 * 1024


def read_grant(path, project_id, projects=()):
    from management.paper_server_read import _private_source
    from paper_studio.bootstrap.workspace import _project_metadata
    scopes = list(projects)
    for row in projects:
        root = Path(row["project_root"])
        contract = root / "PROJECT.yaml"
        if contract.is_file():
            original = _project_metadata(contract).get("original_project_root")
            if isinstance(original, str) and Path(original).is_absolute() and root.is_relative_to(Path(original)):
                scopes.append({"project_root": original})
    try:
        path = _private_source(path, scopes)
    except Exception as error:
        fail("CODEX_GRANT_NOT_PRIVATE", "Keep the session grant outside readable project materials")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    with os.fdopen(os.open(path, flags), "rb") as stream:
        before = os.fstat(stream.fileno())
        raw = stream.read(MAX_GRANT + 1)
        after = os.fstat(stream.fileno())
    current = no_links(Path(path)).stat()
    identity = lambda value: (value.st_dev, value.st_ino, value.st_size, value.st_mtime_ns, value.st_ctime_ns)
    if (len(raw) > MAX_GRANT or not stat.S_ISREG(before.st_mode) or before.st_nlink != 1
            or identity(before) != identity(after) or identity(after) != identity(current)):
        fail("CODEX_GRANT_CHANGED", "The private session grant changed during reading")
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                fail("CODEX_GRANT_INVALID", "The private session grant has duplicate JSON keys")
            result[key] = value
        return result
    try:
        value = json.loads(raw, object_pairs_hook=unique)
        checked = service.validate_config({"project_id": project_id, "codex_sessions": value})
    except (ValueError, UnicodeError, SessionError):
        fail("CODEX_GRANT_INVALID", "Use a valid private Codex session grant for this project")
    if checked is None:
        fail("CODEX_GRANT_INVALID", "The private session grant cannot be null")
    return deepcopy(checked), sha(raw)


def _selection(cfg, *, thread_id=None, title=None):
    binding = cfg.get("codex_sessions")
    if binding is None:
        return {"state": "not_configured", "candidates": []}
    try:
        listing = service.list_threads(cfg)
    except (SessionError, OSError) as error:
        return {"state": "unavailable", "error_code": getattr(error, "code", "APP_HOST_UNAVAILABLE"),
                "thread_id": binding.get("default_thread_id"), "candidates": []}
    if (not isinstance(listing, dict) or listing.get("project_id") != cfg["project_id"]
            or listing.get("app_project_id") != binding["app_project_id"]
            or not isinstance(listing.get("threads"), list)):
        fail("CODEX_DIRECTORY_IDENTITY", "The live directory does not match the registered App project")
    rows, seen = [], set()
    normalize = posixpath.normpath if binding.get("host") == "wsl-app" else ntpath.normcase
    aliases = {row["thread_id"]: row["cwd"] for row in binding.get("thread_cwd_aliases", [])}
    for row in listing["threads"]:
        if not isinstance(row, dict):
            fail("CODEX_DIRECTORY_IDENTITY", "The project directory contains an invalid row")
        tid = row.get("thread_id")
        valid_cwd = {normalize(binding["cwd"])}
        if tid in aliases:
            valid_cwd.add(normalize(aliases[tid]))
        if (not isinstance(tid, str) or service.THREAD.fullmatch(tid) is None or tid in seen
                or not isinstance(row.get("title"), str) or not isinstance(row.get("cwd"), str)
                or normalize(row.get("cwd", "")) not in valid_cwd
                or row.get("app_project_id", binding["app_project_id"]) != binding["app_project_id"]):
            fail("CODEX_DIRECTORY_IDENTITY", "A directory row has an unexpected thread or research root")
        seen.add(tid)
        rows.append({"thread_id": tid, "title": row["title"], "status": row.get("status", {})})
    if thread_id is not None:
        candidates = [row for row in rows if row["thread_id"] == thread_id]
        reason = "explicit_thread"
    elif title is not None:
        candidates = [row for row in rows if row["title"] == title]
        reason = "explicit_title"
    elif binding.get("default_thread_id"):
        candidates = [row for row in rows if row["thread_id"] == binding["default_thread_id"]]
        reason = "registered_primary"
        if not candidates:
            return {"state": "registered_primary_missing", "thread_id": binding["default_thread_id"],
                    "candidates": rows, "observed_at": listing.get("observed_at")}
    else:
        primary = re.compile(r"(?:^|[\s(_-])(?:main|primary|主会话|主线程)\)?$|(?:^|[-_\s])codex[-_]v?1$", re.IGNORECASE)
        candidates = [row for row in rows if primary.search(row["title"].strip())]
        reason = "unique_primary_title"
        if not candidates:
            candidates = rows
            reason = "single_project_thread"
    if len(candidates) != 1:
        if thread_id is not None and not candidates:
            fail("CODEX_THREAD_NOT_IN_PROJECT", "The explicit thread is absent from this project's live directory")
        return {"state": "selection_required" if rows else "no_thread", "candidates": rows,
                "observed_at": listing.get("observed_at")}
    return {"state": "verified", "thread_id": candidates[0]["thread_id"], "title": candidates[0]["title"],
            "reason": reason, "observed_at": listing.get("observed_at"), "candidates": rows}


def _target(connection_config, profile, project_id):
    if bool(connection_config) == bool(profile):
        fail("INVALID_ARGUMENT", "Select the existing connection configuration or its instance profile")
    manifest = None
    if profile:
        from paper_studio.binding import transaction as tx
        value = tx.load_profile(profile)
        connection_config = value["config_path"]
        cfg = load_config(connection_config)
        if cfg["instance_id"] != value["instance_id"] or cfg["client_id"] != value["client_id"]:
            fail("CODEX_INSTANCE_MISMATCH", "The profile differs from the effective connection instance")
        if cfg["project_id"] != project_id:
            fail("CODEX_PROJECT_INACTIVE", "Switch the instance to this project before changing its main chat")
        manifest = tx.catalog_path(value, project_id)
        from paper_studio.binding.configuration import load_manifest
        declared = load_manifest(manifest)
        if any(declared["project"].get(key) != cfg.get(key) for key in ("project_id", "project_root", "state_root")):
            fail("CODEX_PROJECT_DECLARATION_MISMATCH", "The project catalog differs from the effective project")
    else:
        cfg = load_config(connection_config)
    return no_links(Path(connection_config)), cfg, manifest


def _public(cfg, *, catalog=False):
    from paper_studio.capabilities import admitted_tool_names
    tools = {"paper_codex_threads", "paper_codex_send", "paper_codex_reply"}
    admitted = tools & admitted_tool_names(cfg)
    binding = cfg.get("codex_sessions")
    return {"enabled": binding is not None, "project_id": cfg["project_id"],
            "app_project_id": binding.get("app_project_id") if binding else None,
            "primary": {"configured": bool(binding and binding.get("default_thread_id")),
                        "thread_id": binding.get("default_thread_id") if binding else None,
                        "verification": "registered_only"},
            "chat_app_id_registered": bool(binding and binding.get("chat_app_id")),
            "desktop_queue_policy": (cfg.get("codex_desktop_queue") or {}).get("policy",
                                    (binding or {}).get("desktop_queue", "explicit_single_request_permission")),
            "catalog_persisted": bool(catalog), "message_sent": False,
            "admitted_session_tools": sorted(admitted), "tool_admission_complete": admitted == tools}


def _replace(cfg, project_id, binding, queue_policy=None):
    candidate = {key: deepcopy(value) for key, value in cfg.items() if not key.startswith("_")}
    if candidate["project_id"] == project_id:
        selected = candidate
    else:
        selected = next((row for row in candidate.get("projects", []) if row.get("project_id") == project_id), None)
        if selected is None:
            fail("PROJECT_DENIED", "This project is not registered by the connection")
    if binding is None:
        selected.pop("codex_sessions", None)
        selected.pop("codex_desktop_queue", None)
    else:
        selected["codex_sessions"] = deepcopy(binding)
        if queue_policy is not None or selected.get("codex_desktop_queue"):
            if queue_policy is None:
                selected.pop("codex_desktop_queue", None)
            else:
                selected["codex_desktop_queue"] = deepcopy(queue_policy)
    from paper_studio.security.policy import resolve_projects
    resolve_projects({**candidate, "_config_path": cfg["_config_path"]})
    return candidate


def _recovery(records, allowed):
    pending = records / "pending.json"
    if not pending.exists():
        return
    value = json.loads(no_links(pending).read_bytes())
    if value.get("schema") != "paper-studio.codex-binding-write.v1":
        fail("CODEX_BINDING_RECOVERY", "Inspect the private session registration receipt")
    for row in value["files"]:
        path = no_links(Path(row["path"]))
        if str(path) not in allowed:
            fail("CODEX_BINDING_RECOVERY", "The pending write belongs to another registration scope")
        before = no_links(records / row["before"]).read_bytes()
        after = no_links(records / row["after"]).read_bytes()
        if sha(before) != row["before_sha256"] or sha(after) != row["after_sha256"]:
            fail("CODEX_BINDING_RECOVERY", "The private registration backup changed")
        if path.read_bytes() not in (before, after):
            fail("CODEX_BINDING_RECOVERY", "A registration file changed outside the pending operation")
    from management import paper_deploy as dep
    for row in value["files"]:
        path = Path(row["path"])
        after = (records / row["after"]).read_bytes()
        current_bytes = path.read_bytes()
        before = (records / row["before"]).read_bytes()
        if current_bytes not in (before, after):
            fail("CODEX_BINDING_RECOVERY", "A registration file changed before recovery")
        if current_bytes != after:
            dep._write(path, after, row["mode"])
    value["status"] = "applied"
    atomic_json(records / (value["operation_id"] + ".json"), value)
    pending.unlink()
    return True


def _write(cfg, changes):
    from management import paper_deploy as dep
    records = no_links(Path(cfg["state_root"])) / "codex-binding-operations"
    records.mkdir(parents=True, exist_ok=True, mode=0o700)
    changed = [(p, before, after) for p, before, after in changes if before != after]
    if not changed:
        return None
    token = sha(encoded([(str(p), sha(before), sha(after)) for p, before, after in changed]))[:32]
    value = {"schema": "paper-studio.codex-binding-write.v1", "operation_id": token,
             "project_id": cfg["project_id"], "status": "prepared", "files": []}
    for index, (path, before, after) in enumerate(changed):
        for kind, raw in (("before", before), ("after", after)):
            backup = records / f"{token}.{index}.{kind}"
            if backup.exists():
                if no_links(backup).read_bytes() != raw:
                    fail("CODEX_BINDING_RECOVERY", "The registration backup conflicts with an earlier write")
            else:
                dep._private_write(backup, raw)
        value["files"].append({"path": str(path), "before": f"{token}.{index}.before",
                               "after": f"{token}.{index}.after", "before_sha256": sha(before),
                               "after_sha256": sha(after), "mode": path.stat().st_mode & 0o777})
    atomic_json(records / "pending.json", value)
    _recovery(records, {str(row[0]) for row in changes})
    return str(records / (token + ".json"))


def codex_status(*, connection_config=None, profile=None, project_id, probe=False, **_):
    path, cfg, manifest = _target(connection_config, profile, project_id)
    selected = select_project(cfg, project_id)
    result = {"status": "codex_binding_current", "config_revision": cfg["_config_revision"],
              **_public(selected, catalog=manifest is not None)}
    pending = Path(cfg["state_root"]) / "codex-binding-operations/pending.json"
    if pending.exists():
        result["status"] = "codex_binding_recovery_required"
    if probe and selected.get("codex_sessions"):
        result["selection"] = _selection(selected)
    return result


@contextmanager
def _delivery_project(connection_config, project_id):
    from paper_studio.binding.lifecycle import guard_request
    from paper_studio.capabilities import require_admitted

    path = no_links(Path(connection_config))
    initial = load_config(path)
    with locked(initial, "routing"):
        cfg = load_config(path)
        if cfg["state_root"] != initial["state_root"] or cfg["instance_id"] != initial["instance_id"]:
            fail("CONFIG_CHANGED", "The connection changed during recovery")
        state = Path(cfg["state_root"])
        if (state / "routing-unavailable.json").exists() or (state / "codex-binding-operations/pending.json").exists():
            fail("BINDING_UNAVAILABLE", "Finish the current binding transaction before recovering messages")
        guard_request(cfg, "paper_codex_send", {"expected_config_revision": cfg["_config_revision"]})
        selected = select_project(cfg, project_id)
        require_admitted(selected, "paper_codex_send")
        if not selected.get("codex_sessions"):
            fail("CODEX_SESSIONS_UNBOUND", "This project has no registered Codex session grant")
        yield selected


def codex_recover(*, connection_config, project_id, **_):
    """Resume definitely unsent signed work on the registered host."""
    from paper_studio.codex_sessions.recovery import recover_pending
    with _delivery_project(connection_config, project_id) as selected:
        return recover_pending(selected)


def codex_authorize_desktop(*, connection_config, project_id, request_id, expected_config_revision,
                            use_current_desktop_permissions=False, **_):
    """Apply a local operator decision to one exact pending message."""
    from paper_studio.codex_sessions.desktop_grant import authorize_ticket
    with _delivery_project(connection_config, project_id) as selected:
        if expected_config_revision != selected["_config_revision"]:
            fail("CONFIG_CHANGED", "Read the current registration before granting a desktop request")
        return authorize_ticket(selected, request_id=request_id, expected_config_revision=expected_config_revision,
                                use_current_desktop_permissions=use_current_desktop_permissions)


def codex_bind(*, connection_config=None, profile=None, project_id, grant=None, clear=False,
               thread_id=None, title=None, discover=False, expected_config_revision=None, desktop_queue=None, **_):
    if desktop_queue is not None:
        if desktop_queue not in {"use_current_desktop_profile", "off"} or not expected_config_revision:
            fail("INVALID_ARGUMENT", "An explicit queue policy and current config revision are required")
    if thread_id is not None and (not isinstance(thread_id, str) or service.THREAD.fullmatch(thread_id) is None):
        fail("INVALID_ARGUMENT", "Use the exact thread id returned by this project")
    if title is not None and (not isinstance(title, str) or not title.strip() or len(title) > 300
                              or any(ord(char) < 32 for char in title)):
        fail("INVALID_ARGUMENT", "Use the complete nonempty project chat title")
    if sum(bool(v) for v in (thread_id, title)) > 1 or clear and any((grant, thread_id, title, discover, desktop_queue)):
        fail("INVALID_ARGUMENT", "Choose a grant, a primary selection, or clearing the session binding")
    if os.name != "posix":
        fail("CODEX_BINDING_NEEDS_POSIX", "Use the existing project WSL connection configuration")
    if not any((grant, clear, thread_id, title, discover, desktop_queue)):
        return codex_status(connection_config=connection_config, profile=profile, project_id=project_id)
    path, cfg, manifest = _target(connection_config, profile, project_id)
    if expected_config_revision is not None and expected_config_revision != cfg["_config_revision"]:
        fail("CONFIG_CHANGED", "The connection differs from the expected revision")
    proposed, grant_sha = read_grant(grant, project_id, [cfg, *cfg.get("_projects", [])]) if grant else (None, None)
    with locked(cfg, "routing"):
        allowed = {str(path), *([str(manifest)] if manifest else [])}
        records = Path(cfg["state_root"]) / "codex-binding-operations"
        recovered = _recovery(records, allowed) if records.exists() else False
        current = load_config(path)
        if current["_config_revision"] != cfg["_config_revision"] and not recovered:
            fail("CONFIG_CHANGED", "The connection changed while acquiring its registration lock")
        selected = select_project(current, project_id)
        existing = selected.get("codex_sessions")
        if grant:
            observed, observed_sha = read_grant(grant, project_id, [current, *current.get("_projects", [])])
            if observed != proposed or observed_sha != grant_sha:
                fail("CODEX_GRANT_CHANGED", "The private grant changed before registration")
        binding = deepcopy(proposed if grant else existing)
        if not clear and binding is None:
            fail("CODEX_SESSIONS_NOT_CONFIGURED", "Register this project's trusted App host first")
        if grant and existing and not binding.get("default_thread_id") and all(
                binding.get(key) == existing.get(key) for key in ("app_project_id", "cwd", "codex_home")):
            for key in ("default_thread_id", "thread_cwd_aliases"):
                if key in existing and key not in binding:
                    binding[key] = deepcopy(existing[key])
        selection = None
        if not clear and (discover or thread_id or title):
            selection = _selection({**selected, "codex_sessions": binding}, thread_id=thread_id, title=title)
            if selection["state"] == "verified":
                binding["default_thread_id"] = selection["thread_id"]
                if binding.get("thread_cwd_aliases"):
                    binding["thread_cwd_aliases"] = [row for row in binding["thread_cwd_aliases"]
                                                    if row["thread_id"] == selection["thread_id"]]
            elif thread_id or title:
                return {"status": "codex_primary_selection_pending", "config_revision": current["_config_revision"],
                        **_public(selected, catalog=manifest is not None), "selection": selection}
        queue_policy = selected.get("codex_desktop_queue")
        if existing != binding:
            queue_policy = None
        from management.paper_codex_defaults import enabled_for_new_bindings
        first_registration = bool(binding and (not existing or
                                  (not existing.get("default_thread_id") and binding.get("default_thread_id"))))
        if desktop_queue is None and first_registration and enabled_for_new_bindings():
            desktop_queue = "use_current_desktop_profile"
        if desktop_queue == "off":
            queue_policy = None
            binding.pop("desktop_queue", None)
        elif desktop_queue == "use_current_desktop_profile":
            from paper_studio.capabilities import require_admitted
            require_admitted({**selected, "codex_sessions": binding}, "paper_codex_send")
            if not queue_policy:
                queue_policy = {"policy": desktop_queue, "generation": uuid4().hex}
        if clear:
            queue_policy = None
        candidate = _replace(current, project_id, None if clear else binding, queue_policy)
        before = path.read_bytes()
        if sha(before) != current["_config_revision"]:
            fail("CONFIG_CHANGED", "The connection changed before registration")
        changes = [(path, before, encoded(candidate))]
        if manifest:
            from paper_studio.binding.configuration import dump_manifest, load_manifest
            before_manifest = manifest.read_bytes()
            document = load_manifest(manifest)
            if manifest.read_bytes() != before_manifest:
                fail("CONFIG_CHANGED", "The project declaration changed during registration")
            if clear:
                document["project"].pop("codex_sessions", None)
            else:
                document["project"]["codex_sessions"] = deepcopy(binding)
            if queue_policy:
                document["project"]["codex_desktop_queue"] = deepcopy(queue_policy)
            else:
                document["project"].pop("codex_desktop_queue", None)
            changes.append((manifest, before_manifest, dump_manifest(document)))
        record = _write(current, changes)
        verified = load_config(path)
        applied = select_project(verified, project_id)
        expected = None if clear else binding
        if applied.get("codex_sessions") != expected or applied.get("codex_desktop_queue") != queue_policy:
            fail("CODEX_BINDING_READBACK", "The saved session binding differs from the selected project")
    result = {"status": "codex_binding_cleared" if clear else "codex_binding_registered" if record else "codex_binding_unchanged",
            "config_revision": verified["_config_revision"], **_public(applied, catalog=manifest is not None),
            "selection": selection, "record": record}
    if queue_policy and first_registration:
        from management.paper_codex_defaults import register_recovery_task
        result["login_recovery"] = register_recovery_task(str(path), project_id)
    return result


def dispatch(arguments):
    """Forward only local management to the selected existing POSIX host."""
    from management import paper_project as project
    if (not project._windows_host() or not arguments
            or arguments[0] not in {"codex-bind", "codex-status", "codex-recover", "codex-authorize-desktop"}):
        return None
    from management.paper_review_display_cli import _unc_configuration, _distribution
    from paper_studio.references.library_host import _flag
    config = _flag(arguments, "--connection-config")
    profile = _flag(arguments, "--profile")
    source = config or profile
    if not source:
        return None
    wsl, names = project._wsl_inventory()
    if not wsl or not names:
        fail("WSL_UNAVAILABLE", "Use the project's registered WSL host")
    try:
        distro = _distribution(source, _flag(arguments, "--gateway-distribution"), names)
    except ValueError as error:
        fail("CODEX_GATEWAY_REQUIRED", str(error))
    translated = list(arguments)
    for flag in ("--connection-config", "--profile", "--grant"):
        value = _flag(arguments, flag)
        if value:
            try:
                _distribution(value, distro, names)
            except ValueError as error:
                fail("CODEX_GATEWAY_OWNER_MISMATCH", str(error))
            mapped = _unc_configuration(value) or (value if value.startswith("/") else project._wsl_path(wsl, distro, value))
            position = next(i for i, item in enumerate(translated) if item == flag or item.startswith(flag + "="))
            if translated[position] == flag:
                translated[position + 1] = mapped
            else:
                translated[position] = flag + "=" + mapped
    for position, item in enumerate(translated):
        if item == "--gateway-distribution":
            del translated[position:position + 2]
            break
        if item.startswith("--gateway-distribution="):
            del translated[position]
            break
    found = subprocess.run([wsl, "--distribution", distro, "--exec", "/bin/sh", "-lc", "command -v paper-project"],
                           capture_output=True, timeout=15)
    target = project._wsl_text(found.stdout) if found.returncode == 0 else ""
    if not target.startswith("/") or "\n" in target:
        fail("WSL_CLI_UNAVAILABLE", "Install the same project CLI on the registered WSL host")
    return subprocess.run([wsl, "--distribution", distro, "--exec", target, *translated]).returncode
