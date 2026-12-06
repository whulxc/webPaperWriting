"""Bounded, idempotent project messaging through the official Codex app server."""
from __future__ import annotations

import argparse
import contextlib
import datetime
import hashlib
import hmac
import json
import ntpath
import os
import posixpath
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
import uuid

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from paper_studio.codex_sessions.client import RpcClient, SessionError, host_call, windows_path

MODEL = "gpt-6.2-astra"
EFFORT = "max"
QUEUE_FIRST_DELAY = 5
QUEUE_MAX_DELAY = 60
OWNER_RETRY_DELAY = 300
UNSENT_STATES = frozenset({"prepared", "queued", "waiting_for_writer"})
TERMINAL_TURNS = frozenset({"completed", "failed", "interrupted"})
SCHEMA = "paper-studio.codex-sessions.v1"
ID = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}")
THREAD = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")


def now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


def encoded(value):
    return (json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(",", ":"), allow_nan=False) + "\n").encode()


def _windows_absolute(value):
    return isinstance(value, str) and ntpath.isabs(value) and ntpath.normpath(value) == value and not any(ord(x) < 32 for x in value)


def _host_paths(binding):
    return posixpath if binding.get("host") == "wsl-app" else ntpath


def _same_host_path(binding, left, right):
    return isinstance(left, str) and isinstance(right, str) and _host_paths(binding).normcase(left) == _host_paths(binding).normcase(right)


def validate_config(cfg):
    """Validate trusted private binding without contacting the app or exposing it."""
    binding = cfg.get("codex_sessions")
    if binding is None:
        return None
    required = {"schema", "project_id", "host", "app_project_id", "cwd", "codex_home", "executable", "host_python", "state_root"}
    optional = {"default_thread_id", "allow_new", "sandbox", "max_turn_seconds", "executable_sha256",
                "chat_app_id", "thread_cwd_aliases", "desktop_queue", "distribution"}
    if not isinstance(binding, dict) or not required <= set(binding) or set(binding) - required - optional:
        raise SessionError("CONFIG_INVALID", "Codex sessions need an explicit project and native App host binding")
    if binding["schema"] != SCHEMA or binding["host"] not in {"windows-app", "wsl-app"} or binding["project_id"] != cfg.get("project_id"):
        raise SessionError("PROJECT_DENIED", "Codex session binding belongs to another project or host")
    if not isinstance(binding["app_project_id"], str) or THREAD.fullmatch(binding["app_project_id"]) is None:
        raise SessionError("CONFIG_INVALID", "A verified Codex App project identity is required")
    if binding["host"] == "wsl-app":
        from paper_studio.codex_sessions import wsl_host
        wsl_host.validate(binding)
        absolute = wsl_host.absolute
    else:
        absolute = _windows_absolute
        if "distribution" in binding:
            raise SessionError("CONFIG_INVALID", "A Windows App binding cannot name a WSL distribution")
        for field in ("cwd", "codex_home", "executable", "host_python", "state_root"):
            if not absolute(binding[field]):
                raise SessionError("CONFIG_INVALID", "Register canonical Windows host paths")
        if not binding["executable"].lower().endswith("\\codex.exe") or not binding["host_python"].lower().endswith("\\python.exe"):
            raise SessionError("CONFIG_INVALID", "Register the actual Codex App binary and Windows Python")
        try:
            common = ntpath.commonpath([binding["state_root"], binding["cwd"]])
        except ValueError:
            common = None
        if common is not None and common.casefold() == binding["cwd"].casefold():
            raise SessionError("CONFIG_INVALID", "Private messaging state must be outside the readable research root")
    if binding.get("sandbox", "read-only") not in {"read-only", "inherit"}:
        raise SessionError("CONFIG_INVALID", "Use read-only or the target's existing safe permission profile")
    if "desktop_queue" in binding and (binding["desktop_queue"] != "use_current_desktop_profile"
                                       or not binding.get("default_thread_id")):
        raise SessionError("CONFIG_INVALID", "The desktop queue requires explicit permission for a registered primary thread")
    if type(binding.get("allow_new", False)) is not bool:
        raise SessionError("CONFIG_INVALID", "allow_new must be explicit")
    if type(binding.get("max_turn_seconds", 900)) is not int or not 30 <= binding.get("max_turn_seconds", 900) <= 3600:
        raise SessionError("CONFIG_INVALID", "A bounded turn wait from 30 through 3600 seconds is required")
    if "default_thread_id" in binding and THREAD.fullmatch(str(binding["default_thread_id"])) is None:
        raise SessionError("CONFIG_INVALID", "The default thread needs its actual identifier")
    if "chat_app_id" in binding and (not isinstance(binding["chat_app_id"], str)
            or re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,127}", binding["chat_app_id"]) is None):
        raise SessionError("CONFIG_INVALID", "Register the verified original Chat app identity")
    aliases = binding.get("thread_cwd_aliases", [])
    if not isinstance(aliases, list) or len(aliases) > 16:
        raise SessionError("CONFIG_INVALID", "Historical directories need explicit thread-scoped bindings")
    seen = set()
    for alias in aliases:
        if (not isinstance(alias, dict) or set(alias) != {"thread_id", "cwd", "app_project_id"}
                or alias["thread_id"] != binding.get("default_thread_id")
                or not isinstance(alias["thread_id"], str) or THREAD.fullmatch(alias["thread_id"]) is None
                or alias["app_project_id"] != binding["app_project_id"] or not absolute(alias["cwd"])):
            raise SessionError("CONFIG_INVALID", "A historical directory must identify this project's registered primary thread")
        key = (alias["thread_id"], _host_paths(binding).normcase(alias["cwd"]))
        if key in seen:
            raise SessionError("CONFIG_INVALID", "Historical thread directory bindings must be unique")
        seen.add(key)
    if "executable_sha256" in binding and re.fullmatch(r"[0-9a-f]{64}", str(binding["executable_sha256"])) is None:
        raise SessionError("CONFIG_INVALID", "Executable identity needs a complete SHA-256")
    return binding


def _binding(cfg):
    value = validate_config(cfg)
    if value is None:
        raise SessionError("CODEX_SESSIONS_NOT_CONFIGURED", "This project has no Codex App messaging binding")
    return value


def covers_original_binding(current, original):
    """A later desktop opt-in preserves the narrower authority of older signed tickets."""
    if current == original:
        return True
    return (isinstance(current, dict) and isinstance(original, dict) and "desktop_queue" not in original
            and current.get("desktop_queue") == "use_current_desktop_profile"
            and {key: value for key, value in current.items() if key != "desktop_queue"} == original)


def _on_windows():
    return os.name == "nt"


def _uses_local_host(binding):
    if binding.get("host") == "wsl-app":
        from paper_studio.codex_sessions.wsl_host import require_local
        require_local(binding)
        return True
    return _on_windows()


def _check_program(binding):
    if binding.get("host") == "wsl-app":
        from paper_studio.codex_sessions.wsl_host import check_program
        check_program(binding)
        return
    for name in ("executable", "host_python"):
        p = Path(binding[name])
        if not p.is_file() or p.is_symlink():
            raise SessionError("APP_HOST_UNAVAILABLE", "The registered Windows program is unavailable")
    if "executable_sha256" in binding:
        with Path(binding["executable"]).open("rb") as stream:
            actual = hashlib.file_digest(stream, "sha256").hexdigest()
        if actual != binding["executable_sha256"]:
            raise SessionError("APP_BINARY_CHANGED", "Verify the updated App binary before continuing")


def _client(binding):
    _check_program(binding)
    return RpcClient(binding)


def _matches_thread(binding, thread):
    if thread.get("projectId") not in {None, binding["app_project_id"]}:
        return False
    cwd = thread.get("cwd", "")
    return _same_host_path(binding, cwd, binding["cwd"]) or any(
        alias["thread_id"] == thread.get("id") and _same_host_path(binding, alias["cwd"], cwd)
        for alias in binding.get("thread_cwd_aliases", []))


def _thread_summaries(client, binding, *, archived=False):
    output, cursor = [], None
    directories = list(dict.fromkeys([binding["cwd"], *[v["cwd"] for v in binding.get("thread_cwd_aliases", [])]]))
    for _ in range(20):
        params = {"cwd": directories[0] if len(directories) == 1 else directories,
                  "archived": archived, "limit": 50, "useStateDbOnly": True}
        if cursor:
            params["cursor"] = cursor
        result = client.call("thread/list", params)
        for thread in result.get("data", []):
            if not _matches_thread(binding, thread):
                continue
            output.append({"thread_id": thread["id"], "title": thread.get("name") or "",
                           "status": thread.get("status", {}), "cwd": thread["cwd"], "host_id": "local",
                           "is_primary": thread["id"] == binding.get("default_thread_id")})
        cursor = result.get("nextCursor")
        if not cursor:
            return output
    raise SessionError("THREAD_DIRECTORY_INCOMPLETE", "Refine this project's thread directory before selecting a target")


def primary_binding(binding):
    """Describe only the trusted primary selection, without claiming live availability."""
    thread_id = binding.get("default_thread_id")
    return {"thread_id": thread_id, "selection": "registered_project_default",
            "state": "configured" if thread_id else "not_configured",
            "guidance": "Use main=true, or pass this exact thread_id with older tool schemas. Primary changes require an explicit project binding update."}


def _primary(client, binding, rows):
    value = primary_binding(binding)
    if value["thread_id"] is None:
        return value
    matches = [row for row in rows if row["thread_id"] == value["thread_id"]]
    if len(matches) == 1:
        row = matches[0]
        state = row["status"].get("type")
        availability = "unavailable"
        if state == "active":
            availability = "busy"
        elif state in {"idle", "notLoaded"}:
            try:
                unfinished = _blocking_turn(_turns(client, value["thread_id"])) is not None
            except SessionError as error:
                if error.code != "THREAD_BUSY":
                    raise
                unfinished = True
            availability = "busy" if unfinished else "available"
        value.update(title=row["title"], state=availability,
                     observed_status=row["status"], cwd=row["cwd"], writer_lock_required=True,
                     writer_availability="not_checked")
        return value
    if any(row["thread_id"] == value["thread_id"] for row in _thread_summaries(client, binding, archived=True)):
        return {**value, "state": "archived"}
    try:
        thread = client.call("thread/read", {"threadId": value["thread_id"], "includeTurns": False}).get("thread", {})
        state = "outside_project" if thread and not _matches_thread(binding, thread) else "unavailable"
    except SessionError:
        state = "unavailable"
    return {**value, "state": state}


def list_threads(cfg):
    binding = _binding(cfg)
    if not _uses_local_host(binding):
        return host_call(binding, "list", {})
    with _client(binding) as client:
        rows = _thread_summaries(client, binding)
        primary = _primary(client, binding, rows)
    return {"project_id": cfg["project_id"], "app_project_id": binding["app_project_id"],
            "host": binding["host"], "observed_at": now(), "threads": rows,
            "model": MODEL, "reasoning_effort": EFFORT, "primary": primary}


def _state_root(binding):
    root = Path(binding["state_root"])
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    for p in (root, *root.parents):
        if p.is_symlink():
            raise SessionError("PRIVATE_STATE_INVALID", "Private state cannot use symbolic links")
    return root


def _read(path):
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 262144:
        raise SessionError("PRIVATE_STATE_INVALID", "Private request state is unavailable")
    return json.loads(path.read_bytes())


def _save(path, value, exclusive=False):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    raw = encoded(value)
    if exclusive:
        with path.open("xb") as stream:
            stream.write(raw)
        os.chmod(path, 0o600)
        return
    fd, temporary = tempfile.mkstemp(prefix=".codex-request-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        if path.is_symlink():
            raise SessionError("PRIVATE_STATE_INVALID", "Private state cannot use symbolic links")
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def _commit_state(path, previous, **changes):
    """Serialize worker and polling updates without replacing a verified reply."""
    for attempt in range(3):
        try:
            with _lock(path.with_name(path.name + ".write.lock")):
                current = _read(path)
                if current.get("fingerprint") != previous.get("fingerprint"):
                    raise SessionError("REQUEST_CONFLICT", "The message request identity changed")
                if current.get("turn_id") and changes.get("turn_id", current["turn_id"]) != current["turn_id"]:
                    raise SessionError("REQUEST_CONFLICT", "The reply belongs to another turn")
                if current.get("state") == "completed" and current.get("reply_complete") is True:
                    return current
                requested_state = changes.get("state")
                if current.get("turn_id") and (changes.get("desktop_queue_reconciliation") or {}).get("status") not in {None, "consumed"}:
                    return current
                if current.get("turn_id") and (requested_state in UNSENT_STATES | {"platform_queued"}
                        or (requested_state == "delivery_uncertain" and current.get("delivery_transport") == "desktop_queue")):
                    return current
                if current.get("state") == "platform_queued" and changes.get("state") in UNSENT_STATES | {"delivery_uncertain"}:
                    return current
                if (current.get("state") == "delivery_uncertain" and current.get("delivery_transport") == "desktop_queue"
                        and changes.get("state") in UNSENT_STATES):
                    return current
                current.update(changes, updated_at=now())
                _save(path, current)
                return current
        except SessionError as error:
            if error.code != "THREAD_BUSY" or attempt == 2:
                raise
            time.sleep(.02)


@contextlib.contextmanager
def _lock(path):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if path.is_symlink():
        raise SessionError("PRIVATE_STATE_INVALID", "Private state cannot use symbolic links")
    with path.open("a+b") as stream:
        stream.seek(0)
        if os.name == "nt":
            import msvcrt
            if path.stat().st_size == 0:
                stream.write(b"0")
                stream.flush()
            stream.seek(0)
            try:
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as error:
                raise SessionError("THREAD_BUSY", "A project request is already using this thread") from error
            try:
                yield
            finally:
                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            try:
                fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as error:
                raise SessionError("THREAD_BUSY", "A project request is already using this thread") from error
            try:
                yield
            finally:
                fcntl.flock(stream.fileno(), fcntl.LOCK_UN)


@contextlib.contextmanager
def _try_lock(path):
    with contextlib.ExitStack() as stack:
        try:
            stack.enter_context(_lock(path))
        except SessionError as error:
            if error.code != "THREAD_BUSY":
                raise
            yield False
        else:
            yield True


def _paths(binding, request_id):
    if not isinstance(request_id, str) or ID.fullmatch(request_id) is None:
        raise SessionError("REQUEST_INVALID", "Use a stable bounded request identifier")
    root = _state_root(binding)
    return root, root / (request_id + ".request.json"), root / (request_id + ".state.json")


def _public(state):
    keys = {"request_id", "project_id", "thread_id", "turn_id", "state", "model", "reasoning_effort",
            "created_at", "updated_at", "assistant_text", "needs_attention", "error_code", "new_thread",
            "app_project_assignment", "selection_rule", "reply_pending", "observed_turn_status"}
    keys.update(("reply_complete", "queue_reason", "retry_after_seconds", "dispatch_worker",
                 "last_delivery_stage", "last_error_kind", "last_delivery_observed_at",
                 "observed_thread_status", "blocking_turn_id", "blocking_turn_started_at",
                 "owner_transport_status", "writer_conflict_stage", "writer_conflict_observed_at",
                 "delivery_transport", "queued_submission_id", "desktop_queue_status", "latest_visible_text"))
    keys.add("desktop_queue_reconciliation")
    result = {k: v for k, v in state.items() if k in keys}
    if state["state"] == "queued":
        result["next_action"] = {"tool": "paper_codex_reply", "request_id": state["request_id"]}
        if state.get("queue_reason") == "LOCAL_REQUEST_LOCK":
            result["guidance"] = "原指令尚未送达。中转正在等待同一目标的本地请求锁，用同一 request_id 查询结果。"
        elif state.get("last_error_kind") in {"active_thread", "active_latest_turn", "official_running_turn"}:
            result["guidance"] = "原指令尚未送达。已观测到原会话有活动轮次，后台等待该轮结束，用同一 request_id 查询结果。"
        else:
            result["guidance"] = "原指令尚未送达。中转尚未确认可投递，正在沿原授权核对，用同一 request_id 查询结果。"
    if state["state"] == "prepared":
        result["next_action"] = {"tool": "paper_codex_reply", "request_id": state["request_id"]}
        result["guidance"] = "原指令已登记，后台准备按原授权投递，用同一 request_id 查询结果。"
    if state["state"] == "waiting_for_writer":
        result["next_action"] = {"tool": "paper_codex_reply", "request_id": state["request_id"]}
        status = state.get("owner_transport_status")
        if state.get("desktop_queue_status") == "MODEL_UNAVAILABLE":
            result["guidance"] = "桌面会话尚未确认已登记的模型和推理强度。保留原请求，在原会话核实模型设置后继续同号投递。"
        elif state.get("desktop_queue_status") == "requires_desktop_profile_grant":
            result["guidance"] = "原票缺少本工程桌面权限。已登记工程许可时，用户明确要求继续执行即可沿原目标、正文和请求号补记许可。"
        elif state.get("queue_reason") == "DESKTOP_PROFILE_REQUESTED":
            result["guidance"] = "原请求已获准使用本工程桌面权限。正在等待原桌面队列可用，继续查询同一请求号。"
        elif status == "APP_OWNER_UNAVAILABLE":
            result["guidance"] = "原指令尚未送达。桌面 App 保留会话写入权，官方本地投递端点尚未连通。保留同一 request_id 低频核对；桌面正常释放此会话后，中转可沿原授权恢复投递。"
        elif status == "APP_OWNER_PROFILE_MISMATCH":
            result["guidance"] = "原指令尚未送达。桌面当前配置不满足原投递授权，保留同一 request_id 等待。桌面正常释放此会话后，中转可沿原授权恢复投递。"
        else:
            result["guidance"] = "原指令尚未送达。桌面 App 保留会话写入权，后台沿同一 request_id 低频核对官方投递入口。"
    if (state["state"] == "platform_queued" or state.get("queued_submission_id")) and not state.get("turn_id"):
        result["next_action"] = {"tool": "paper_codex_reply", "request_id": state["request_id"]}
        result["queue_add_acknowledged"] = True
        result["desktop_owner_receipt_confirmed"] = False
        result["execution_status"] = "unknown"
        status = (state.get("desktop_queue_reconciliation") or {}).get("status")
        if status == "not_visible":
            result["guidance"] = "本机官方 queue/add 接口的历史 ACK 已记录。本次独立官方客户端的可见队列及原请求时间范围内的历史已完整核对，均未匹配；原桌面 owner 队列未核实，执行状态未知。只按同一 request_id 回读，不要重投。"
        elif status == "owner_unavailable":
            result["guidance"] = "本机官方 queue/add 接口的历史 ACK 已记录。本次原桌面 owner 读取入口不可达，原 owner 队列未核实；执行状态未知。只按同一 request_id 回读，不要重投。"
        elif status == "read_unavailable":
            result["guidance"] = "本机官方 queue/add 接口的历史 ACK 已记录。本次官方读取连接不可用，队列与历史核对未完成；原桌面 owner 队列未核实，执行状态未知。只按同一 request_id 回读，不要重投。"
        elif status == "scan_incomplete":
            result["guidance"] = "本机官方 queue/add 接口的历史 ACK 已记录。本次队列或历史扫描未完成；原桌面 owner 队列未核实，执行状态未知。只按同一 request_id 回读，不要重投。"
        elif status == "visible_in_queue":
            result["guidance"] = "本机官方 queue/add 接口已确认 ACK，本次在独立官方客户端的可见队列中匹配到该消息。原桌面 owner 是否接收及执行状态尚未确认；只按同一 request_id 回读，取得 turn_id 后核对实际轮次。"
        elif status == "acknowledged":
            result["guidance"] = "本机官方 queue/add 接口已返回 ACK；原桌面 owner 是否接收、消息当前可见性和执行状态尚未确认。只按同一 request_id 回读，不要重投。"
        else:
            result["guidance"] = "本机官方 queue/add 接口的历史 ACK 已记录；本次尚未完成后续队列与历史核对，原桌面 owner 是否接收和执行状态尚未确认。只按同一 request_id 回读，不要重投。"
        if result.get("dispatch_worker") == "resume_required":
            result["dispatch_worker"] = "read_original_request_only"
    if state.get("dispatch_worker") == "resume_required" and not _has_platform_delivery(state):
        result["next_action"] = {"tool": "paper_codex_send", "request_id": state["request_id"], "reuse_original_request": True}
        result["guidance"] = "待投递的后台进程已退出。使用原授权、原正文和同一 request_id 恢复这条请求。"
    return result


def _signing_key(root, *, create=True):
    path = root / "signing.key"
    if not path.exists() and not create:
        raise SessionError("PRIVATE_STATE_INVALID", "The original request signing key is unavailable")
    if not path.exists():
        try:
            with path.open("xb") as stream:
                stream.write(os.urandom(32))
            os.chmod(path, 0o600)
        except FileExistsError:
            pass
    if path.is_symlink():
        raise SessionError("PRIVATE_STATE_INVALID", "Private signing state is invalid")
    raw = path.read_bytes()
    if len(raw) != 32:
        raise SessionError("PRIVATE_STATE_INVALID", "Private signing state is invalid")
    return raw


def _verify_envelope(root, envelope):
    payload = envelope["payload"]
    signature = hmac.new(_signing_key(root, create=False), encoded(payload), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(envelope["signature"], signature):
        raise SessionError("REQUEST_SIGNATURE_INVALID", "The project request cannot be verified")
    return payload


def _check_current_binding(payload):
    """A delayed delivery must still belong to the same authorized project and host."""
    source = payload.get("binding_file")
    if source is None:
        return
    try:
        path = Path(source)
        if path.is_symlink():
            raise OSError
        config = json.loads(path.read_bytes())
        projects = [config, *config.get("projects", [])]
        matches = [row for row in projects if row.get("project_id") == payload["selection"]["project_id"]]
    except (OSError, ValueError, TypeError, AttributeError) as error:
        raise SessionError("BINDING_UNAVAILABLE", "Could not read the project's current messaging grant") from error
    if len(matches) != 1 or not covers_original_binding(matches[0].get("codex_sessions"), payload["binding"]):
        raise SessionError("PROJECT_BINDING_CHANGED", "The original Codex session grant has changed")
    lifecycle = config.get("binding_lifecycle")
    if lifecycle is not None and (not isinstance(lifecycle, dict) or lifecycle.get("state") != "bound"):
        raise SessionError("PROJECT_BINDING_CHANGED", "This connection is no longer bound")
    for owner in (config, matches[0]):
        admitted = owner.get("admitted_tools")
        if admitted is not None and (not isinstance(admitted, list) or "paper_codex_send" not in admitted):
            raise SessionError("PROJECT_BINDING_CHANGED", "This connection no longer admits Codex messaging")


def _launch(request_path):
    binding = _verify_envelope(request_path.parent, _read(request_path))["binding"]
    options = ({"creationflags": subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP}
               if os.name == "nt" else {"start_new_session": True})
    subprocess.Popen([binding["host_python"], "-B", str(Path(__file__).resolve()), "--worker", str(request_path)],
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     close_fds=True, **options)


def _has_platform_delivery(state):
    return bool(state.get("turn_id") or state.get("queued_submission_id") or state.get("delivery_transport") == "desktop_queue")


def _worker_missing(root, state_path, state, *, allow_legacy=False):
    # Give a just-spawned process time to acquire its lifetime lock.
    if (not (state.get("queue_supported") or allow_legacy) or _has_platform_delivery(state) or state["state"] not in UNSENT_STATES
            or time.time() - state_path.stat().st_mtime < 30):
        return False
    with _try_lock(root / (state["request_id"] + ".worker.lock")) as unused:
        return unused


def _refused_profile_before_turn(state):
    """An explicit profile rejection during resume precedes every turn-creating RPC."""
    return (state.get("state") == "blocked" and not state.get("new_thread")
            and state.get("error_code") in {"UNSAFE_SESSION_PROFILE", "APP_OWNER_PROFILE_MISMATCH"}
            and state.get("last_error_kind") == state.get("error_code")
            and state.get("last_delivery_stage") == "thread/resume"
            and not any(state.get(key) for key in ("turn_id", "queued_submission_id", "delivery_transport")))


def _resume_unsent(binding, binding_file, request_path, state_path, state, original, *,
                   automatic=False, expected_config_revision=None, retry_profile=False):
    """Resume the original signed authorization, with stricter states for automatic recovery."""
    if automatic and state["state"] not in UNSENT_STATES:
        return _public(state)
    legacy_busy = state["state"] == "blocked" and state.get("error_code") == "THREAD_BUSY"
    missing = (_worker_missing(request_path.parent, state_path, state, allow_legacy=True)
               if automatic else _worker_missing(request_path.parent, state_path, state))
    profile_refused = not automatic and retry_profile and _refused_profile_before_turn(state)
    if (state.get("new_thread") or _has_platform_delivery(state) or not (legacy_busy or missing or profile_refused)):
        return _public(state)
    if not covers_original_binding(binding, original["binding"]):
        raise SessionError("PROJECT_BINDING_CHANGED", "The unsent request belongs to a different binding")
    with _try_lock(request_path.parent / (state["request_id"] + ".worker.lock")) as unused:
        state = _read(state_path)
        if not unused or _has_platform_delivery(state):
            return _public(state)
        current_original = _verify_envelope(request_path.parent, _read(request_path))
        if current_original != original:
            raise SessionError("REQUEST_CONFLICT", "The signed request changed during recovery")
        if automatic and state["state"] not in UNSENT_STATES:
            return _public(state)
        if profile_refused:
            from paper_studio.codex_sessions.desktop_grant import allows_native_desktop
            if not _refused_profile_before_turn(state) or not allows_native_desktop(original):
                return _public(state)
        if state["state"] not in UNSENT_STATES and not profile_refused and not (
                state["state"] == "blocked" and state.get("error_code") == "THREAD_BUSY"):
            return _public(state)
        if binding_file and not original.get("binding_file"):
            original = {**original, "binding_file": str(binding_file)}
            signature = hmac.new(_signing_key(request_path.parent), encoded(original), hashlib.sha256).hexdigest()
            _save(request_path, {"payload": original, "signature": signature})
        _check_current_binding(original)
        if automatic:
            from paper_studio.codex_sessions.recovery import _current_config
            _current_config(binding, binding["project_id"], binding_file, expected_config_revision)
        restored_state = "queued" if state["state"] == "blocked" else state["state"]
        reason = ("DESKTOP_PROFILE_REQUESTED" if profile_refused else
                  "LEGACY_THREAD_BUSY" if state["state"] == "blocked" else state.get("queue_reason"))
        delay = OWNER_RETRY_DELAY if restored_state == "waiting_for_writer" else QUEUE_FIRST_DELAY
        state = _commit_state(state_path, state, state=restored_state, queue_supported=True,
                              queue_reason=reason, retry_after_seconds=delay, error_code=None)
    try:
        _launch(request_path)
    except OSError as error:
        raise SessionError("APP_HOST_UNAVAILABLE", "The unsent request worker could not restart") from error
    result = _public(state)
    if automatic:
        result["recovery_launch_requested"] = True
    return result


def _missing_state_reply(cfg, binding, root, request_path, request_id, *, expected_fingerprint=None):
    """Classify a signed orphan under its request lock; never infer it was unsent."""
    if not request_path.exists() and not request_path.is_symlink():
        return None
    try:
        envelope = _read(request_path)
        if not isinstance(envelope, dict) or set(envelope) != {"payload", "signature"}:
            raise ValueError("Invalid request envelope")
        payload = _verify_envelope(root, envelope)
    except SessionError:
        raise
    except (KeyError, TypeError, ValueError, AttributeError) as error:
        raise SessionError("REQUEST_SIGNATURE_INVALID", "The project request cannot be verified") from error
    selection = payload.get("selection") if isinstance(payload, dict) else None
    if not isinstance(selection, dict) or selection.get("project_id") != cfg["project_id"]:
        raise SessionError("PROJECT_DENIED", "This request does not identify the selected project")
    if (set(selection) != {"project_id", "thread_id", "message", "request_id", "new"}
            or selection.get("request_id") != request_id or type(selection.get("new")) is not bool
            or not isinstance(selection.get("message"), str) or not selection["message"].strip()
            or len(selection["message"].encode()) > 16384
            or (selection["new"] and selection["thread_id"] is not None)
            or (not selection["new"] and (not isinstance(selection["thread_id"], str)
                                          or THREAD.fullmatch(selection["thread_id"]) is None))):
        raise SessionError("REQUEST_CONFLICT", "The signed request identity is invalid")
    fingerprint = hashlib.sha256(encoded(selection)).hexdigest()
    if (payload.get("fingerprint") != fingerprint
            or expected_fingerprint is not None and expected_fingerprint != fingerprint):
        raise SessionError("REQUEST_CONFLICT", "This identifier represents another signed request")
    if not covers_original_binding(binding, payload.get("binding")):
        raise SessionError("PROJECT_BINDING_CHANGED", "The original request belongs to another binding")
    if payload.get("binding_file") is not None and not isinstance(payload["binding_file"], str):
        raise SessionError("REQUEST_CONFLICT", "The signed request configuration identity is invalid")
    source = cfg.get("_config_path")
    if (source and payload.get("binding_file") is not None
            and not _same_host_path(binding, source, payload["binding_file"])):
        raise SessionError("PROJECT_BINDING_CHANGED", "The original request uses another configuration source")
    return {"request_id": request_id, "project_id": cfg["project_id"],
            "thread_id": selection["thread_id"], "new_thread": selection["new"],
            "state": "recovery_required", "error_code": "REQUEST_STATE_MISSING", "needs_attention": True,
            "execution_status": "unknown", "dispatch_worker": "manual_recovery_required",
            "next_action": {"action": "local_ticket_recovery", "request_id": request_id, "resubmit": False},
            "guidance": "已核原请求的签名和工程身份，但状态文件缺失，无法判定是否曾投递。保留原票，由本地维护核对原队列和轮次后恢复记录，不重发或新建请求。"}


def send_message(cfg, *, thread_id=None, message, request_id, new=False, main=False, _binding_file=None):
    """Only call from the host's explicitly authorised mutating tool."""
    binding = _binding(cfg)
    if not isinstance(message, str) or not message.strip() or len(message.encode()) > 16384:
        raise SessionError("REQUEST_INVALID", "Use a nonempty message up to 16 KiB")
    if type(new) is not bool or type(main) is not bool or new and thread_id is not None or main and (new or thread_id is not None):
        raise SessionError("REQUEST_INVALID", "Choose an existing thread or explicitly request a new one")
    if new and not binding.get("allow_new", False):
        raise SessionError("NEW_THREAD_NOT_ENABLED", "This project has not enabled explicit new Codex chats")
    selected = thread_id if thread_id is not None else None if new else binding.get("default_thread_id")
    if not _uses_local_host(binding):
        arguments = {"thread_id": None if main else selected, "message": message, "request_id": request_id, "new": new}
        if cfg.get("_config_path"):
            arguments["_binding_file"] = windows_path(cfg["_config_path"])
        if main:
            arguments["main"] = True
        return host_call(binding, "send", arguments)
    _check_program(binding)
    root, request_path, state_path = _paths(binding, request_id)
    selection = {"project_id": cfg["project_id"], "thread_id": selected, "message": message, "request_id": request_id, "new": new}
    fingerprint = hashlib.sha256(encoded(selection)).hexdigest()
    binding_file = _binding_file or cfg.get("_config_path")
    with _try_lock(root / (request_id + ".lock")) as acquired:
        if not acquired:
            raise SessionError("REQUEST_IN_PROGRESS", "This same request is being recorded; follow its original request id")
        if state_path.exists():
            state = _read(state_path)
            original = _verify_envelope(root, _read(request_path))
            pinned_primary = (main and state.get("selection_rule") == "registered_project_default"
                              and original["selection"].get("message") == message and original["selection"].get("new") is False)
            if (state.get("project_id") != cfg["project_id"] or state.get("fingerprint") != original["fingerprint"]
                    or not pinned_primary and state.get("fingerprint") != fingerprint):
                raise SessionError("REQUEST_CONFLICT", "This request identifier already represents another message")
            retry_profile = False
            if (binding_file and not new and (state["state"] in UNSENT_STATES or _refused_profile_before_turn(state))
                    and not state.get("turn_id")
                    and selected == original["selection"]["thread_id"] and covers_original_binding(binding, original["binding"])):
                from paper_studio.codex_sessions.desktop_grant import allows_native_desktop, extend_from_registered_project
                extend_from_registered_project(original, state, source=str(binding_file))
                retry_profile = _refused_profile_before_turn(state) and allows_native_desktop(original)
            return _resume_unsent(binding, binding_file, request_path, state_path, state, original, retry_profile=retry_profile)
        if state_path.is_symlink():
            raise SessionError("PRIVATE_STATE_INVALID", "Private request state is unavailable")
        missing = _missing_state_reply(cfg, binding, root, request_path, request_id, expected_fingerprint=fingerprint)
        if missing is not None:
            return missing
        if not new and (not isinstance(selected, str) or THREAD.fullmatch(selected) is None):
            code = "PRIMARY_NOT_CONFIGURED" if main else "THREAD_SELECTION_REQUIRED"
            raise SessionError(code, "Register this project's primary thread or select an exact existing thread identifier")
        busy = False
        if main:
            with _client(binding) as client:
                rows = _thread_summaries(client, binding)
                primary = _primary(client, binding, rows)
                busy = primary["state"] == "busy"
                if not busy and primary["state"] != "available":
                    raise SessionError("PRIMARY_" + primary["state"].upper(), "The registered primary is unavailable; review its project binding before sending")
        state = {"request_id": request_id, "project_id": cfg["project_id"], "thread_id": selected,
                 "state": "prepared", "fingerprint": fingerprint, "model": MODEL,
                 "reasoning_effort": EFFORT, "created_at": now(), "updated_at": now(), "new_thread": new}
        if not new:
            state["queue_supported"] = True
        if busy:
            state.update(state="queued", queue_reason="THREAD_BUSY", retry_after_seconds=QUEUE_FIRST_DELAY)
        if main:
            state["selection_rule"] = "registered_project_default"
        if new:
            state["app_project_assignment"] = "pending_app_verification"
        payload = {"binding": binding, "selection": selection, "fingerprint": fingerprint,
                   "client_message_id": str(uuid.uuid5(uuid.NAMESPACE_URL, fingerprint))}
        if binding_file:
            payload["binding_file"] = str(binding_file)
            if not new:
                from paper_studio.codex_sessions.desktop_grant import project_queue_generation
                generation = project_queue_generation(binding, binding_file)
                if generation:
                    payload["desktop_queue_generation"] = generation
        signature = hmac.new(_signing_key(root), encoded(payload), hashlib.sha256).hexdigest()
        _save(request_path, {"payload": payload, "signature": signature}, exclusive=True)
        _save(state_path, state, exclusive=True)
        try:
            _launch(request_path)
        except OSError as error:
            state.update(state="launch_failed", error_code="APP_HOST_UNAVAILABLE", updated_at=now())
            _save(state_path, state)
            raise SessionError("APP_HOST_UNAVAILABLE", "The project message worker could not start") from error
    return _public(state)


def read_reply(cfg, *, request_id):
    binding = _binding(cfg)
    if not _uses_local_host(binding):
        return host_call(binding, "read", {"request_id": request_id})
    root, request_path, path = _paths(binding, request_id)
    if not path.exists():
        with _try_lock(root / (request_id + ".lock")) as acquired:
            if not acquired:
                raise SessionError("REQUEST_IN_PROGRESS", "This same request is being recorded; follow its original request id")
            if path.is_symlink():
                raise SessionError("PRIVATE_STATE_INVALID", "Private request state is unavailable")
            if not path.exists():
                missing = _missing_state_reply(cfg, binding, root, request_path, request_id)
                if missing is not None:
                    return missing
                raise SessionError("REQUEST_NOT_FOUND", "No message was sent with this request identifier")
    state = _read(path)
    if state.get("project_id") != cfg["project_id"]:
        raise SessionError("PROJECT_DENIED", "This message belongs to another project")
    provisional = (state["state"] == "interrupted" and (not state.get("assistant_text", "").strip()
                   or state.get("delivery_transport") == "desktop_queue")
                   or state["state"] == "completed" and state.get("reply_complete") is not True)
    if (provisional or state["state"] in {"delivery_uncertain", "platform_queued", "submitted", "reply_pending", "waiting_for_platform_confirmation"}
            or state.get("queued_submission_id") and not state.get("turn_id")):
        try:
            with _lock(root / (request_id + ".read.lock")):
                state = _read(path)
                _reconcile(binding, request_id, state, path)
        except SessionError as error:
            from paper_studio.codex_sessions.desktop_queue import record_read_failure
            if not error.details.get("queue_reconciliation_recorded"):
                def update(**changes):
                    state.update(_commit_state(path, state, **changes))
                recorded = record_read_failure(state, update, error)
            else:
                recorded = True
            if not recorded and error.code != "THREAD_BUSY":
                raise
        state = _read(path)
    if _worker_missing(root, path, state):
        state = {**state, "dispatch_worker": "resume_required"}
    return _public(state)


def _turns(client, thread_id):
    return client.call("thread/turns/list", {"threadId": thread_id, "limit": 10, "sortDirection": "desc", "itemsView": "notLoaded"}).get("data", [])


def _turn_items(client, thread_id, turn_id):
    output, cursor, seen = [], None, set()
    for _ in range(20):
        args = {"threadId": thread_id, "turnId": turn_id, "limit": 50,
                "sortDirection": "asc", "deferOutput": {"commandExecution": True, "mcpToolCall": True}}
        if cursor:
            args["cursor"] = cursor
        page = client.call("thread/items/list", args)
        # Official pagination returns ThreadItemEntry wrappers, unlike inline
        # turn/completed events, whose items are bare ThreadItem objects.
        entries = page.get("data")
        if not isinstance(entries, list):
            raise SessionError("REPLY_INCOMPLETE", "The selected turn item page is unavailable")
        for entry in entries:
            if not isinstance(entry, dict) or entry.get("turnId") != turn_id:
                raise SessionError("REPLY_UNVERIFIED", "An item page does not identify the selected turn")
            item = entry.get("item")
            if not isinstance(item, dict):
                raise SessionError("REPLY_INCOMPLETE", "The selected turn item body is unavailable")
            if item.get("type") in {"agentMessage", "userMessage"}:
                if entry.get("outputDeferred"):
                    raise SessionError("REPLY_INCOMPLETE", "The selected message body was deferred")
                output.append(item)
        cursor = page.get("nextCursor")
        if cursor is None:
            return output
        if not isinstance(cursor, str) or not cursor or cursor in seen:
            raise SessionError("REPLY_INCOMPLETE", "The selected turn item cursor is invalid")
        seen.add(cursor)
    raise SessionError("REPLY_INCOMPLETE", "The selected turn needs more item pages")


def _find_turn(client, thread_id, turn_id):
    cursor = None
    for _ in range(20):
        args = {"threadId": thread_id, "limit": 50, "sortDirection": "desc", "itemsView": "notLoaded"}
        if cursor:
            args["cursor"] = cursor
        page = client.call("thread/turns/list", args)
        matches = [turn for turn in page.get("data", []) if turn.get("id") == turn_id]
        if matches:
            if len(matches) != 1:
                raise SessionError("REPLY_UNVERIFIED", "The selected turn identity is ambiguous")
            return matches
        cursor = page.get("nextCursor")
        if not cursor:
            return []
    raise SessionError("REPLY_INCOMPLETE", "The requested turn needs more history pages")


def _reconcile(binding, request_id, state, state_path):
    """Read only the persisted requested turn after an uncertain connection."""
    _, request_path, _ = _paths(binding, request_id)
    envelope = _read(request_path)
    request = (_verify_envelope(request_path.parent, envelope) if state.get("delivery_transport") == "desktop_queue"
               else envelope["payload"])
    thread_id = state.get("thread_id")
    if not thread_id:
        return
    with _client(binding) as client:
        if not any(row["thread_id"] == thread_id for row in _thread_summaries(client, binding)):
            raise SessionError("THREAD_NOT_IN_PROJECT", "The requested thread is no longer available in this project")
        if state.get("delivery_transport") == "desktop_queue" and not state.get("turn_id"):
            from paper_studio.codex_sessions.desktop_queue import reconcile
            if (not covers_original_binding(binding, request["binding"]) or request["fingerprint"] != state["fingerprint"]
                    or request["selection"]["thread_id"] != thread_id):
                raise SessionError("REQUEST_CONFLICT", "The queued message does not match this project request")

            def update(**changes):
                state.update(_commit_state(state_path, state, **changes))
            reconcile(client, request, state, update)
            if not state.get("turn_id"):
                return
        for attempt in range(2):
            if state.get("turn_id"):
                matches = _find_turn(client, thread_id, state["turn_id"])
            else:
                matches = []
                for turn in _turns(client, thread_id):
                    items = _turn_items(client, thread_id, turn["id"])
                    if any(item.get("type") == "userMessage" and request["client_message_id"] in {item.get("id"), item.get("clientId")}
                           for item in items):
                        matches.append({**turn, "items": items})
            if len(matches) != 1:
                return
            actual = matches[0]
            if actual.get("status") not in {"completed", "failed", "interrupted"}:
                if actual.get("status") == "inProgress" and state["state"] == "delivery_uncertain":
                    state.update(_commit_state(state_path, state, state="submitted", turn_id=actual["id"],
                                               observed_turn_status="inProgress", error_code=None))
                return
            actual["items"] = actual.get("items") or _turn_items(client, thread_id, actual["id"])
            try:
                reply = _reply(actual)
            except SessionError as error:
                if error.code != "REPLY_TOO_LARGE":
                    raise
                state.update(_commit_state(state_path, state, turn_id=actual["id"], state="reply_unavailable",
                             assistant_text="", error_code=error.code, reply_complete=False, reply_pending=False,
                             observed_turn_status=actual["status"]))
                return
            if (state.get("delivery_transport") == "desktop_queue" and actual["status"] == "interrupted"
                    and actual.get("completedAt") is None):
                # A second server synthesizes an interruption while the desktop owner is still working.
                state.update(_commit_state(state_path, state, turn_id=actual["id"], state="reply_pending",
                                           assistant_text="", latest_visible_text=reply, reply_pending=True,
                                           reply_complete=False, observed_turn_status="interrupted", error_code=None))
                return
            pending = actual["status"] in {"interrupted", "completed"} and not reply.strip()
            state.update(_commit_state(state_path, state, turn_id=actual["id"], state=actual["status"],
                         assistant_text=reply, needs_attention=None, reply_pending=pending,
                         reply_complete=bool(reply), observed_turn_status=actual["status"], error_code=None,
                         **({"latest_visible_text": None} if "latest_visible_text" in state else {})))
            if not pending or attempt == 1:
                return
            time.sleep(.15)


def _blocking_turn(turns):
    """The descending turn directory identifies the latest work, not all historical work."""
    if not turns:
        return None
    latest = turns[0]
    if latest.get("status") == "inProgress":
        return latest
    if latest.get("status") not in TERMINAL_TURNS:
        raise SessionError("THREAD_STATE_UNAVAILABLE", "The latest turn has no confirmed activity state",
                           error_kind="unknown_latest_turn", blocking_turn_id=latest.get("id"))
    return None


def _safe_target(client, binding, thread_id, update=None):
    rows = _thread_summaries(client, binding)
    matches = [row for row in rows if row["thread_id"] == thread_id]
    if len(matches) != 1:
        raise SessionError("THREAD_NOT_IN_PROJECT", "The selected active thread is outside this project or archived")
    status = matches[0]["status"].get("type")
    if update:
        update(observed_thread_status=status, last_delivery_observed_at=now())
    if status == "active":
        raise SessionError("THREAD_BUSY", "The selected thread is active", error_kind="active_thread")
    if status not in {"idle", "notLoaded"}:
        raise SessionError("THREAD_STATE_UNAVAILABLE", "The selected thread has no confirmed activity state")
    prior = _turns(client, thread_id)
    blocking = _blocking_turn(prior)
    if blocking is not None:
        raise SessionError("THREAD_BUSY", "The selected thread has an unfinished latest turn",
                           error_kind="active_latest_turn", blocking_turn_id=blocking.get("id"),
                           blocking_turn_started_at=blocking.get("startedAt"))
    return prior


def _require_model(client):
    models = client.call("model/list", {"limit": 100, "includeHidden": False}).get("data", [])
    selected = [m for m in models if m.get("model") == MODEL]
    if len(selected) != 1 or EFFORT not in {v.get("reasoningEffort") for v in selected[0].get("supportedReasoningEfforts", [])}:
        raise SessionError("MODEL_UNAVAILABLE", "The required Codex model and reasoning effort are unavailable")


def _reply(turn):
    messages = [item for item in turn.get("items", []) if item.get("type") == "agentMessage"]
    final = [item for item in messages if item.get("phase") == "final_answer"]
    if not final and turn.get("status") == "completed":
        # Older protocol messages have no phase. Only the final assistant item
        # of a completed turn is evidence of its final body.
        unphased = [item for item in messages if item.get("phase") is None]
        final = unphased[-1:] if messages and messages[-1].get("phase") is None else []
    text = "\n\n".join(item.get("text", "") for item in final)
    if len(text.encode("utf-8")) > 65536 or len(encoded({"assistant_text": text})) > 131072:
        raise SessionError("REPLY_TOO_LARGE", "The full reply exceeds this transport; open the original Codex turn to read it completely")
    return text


def _observe_reply(client, binding, thread_id, turn_id, state, update):
    deadline = time.monotonic() + binding.get("max_turn_seconds", 900)
    while time.monotonic() < deadline:
        event = client.event(timeout=1)
        if event is None:
            raise SessionError("APP_CONNECTION_CLOSED", "The Codex connection closed during this request")
        if "method" not in event:
            continue
        parameters = event.get("params", {})
        if "id" in event:
            update(state="needs_attention", needs_attention={"type": "platform_request", "method": event["method"]})
            continue
        if event["method"] == "turn/completed" and parameters.get("threadId") == thread_id and parameters.get("turn", {}).get("id") == turn_id:
            actual = parameters["turn"]
            if not actual.get("items"):
                actual = {**actual, "items": _turn_items(client, thread_id, turn_id)}
            status = actual.get("status", "failed")
            reply = _reply(actual)
            if status == "interrupted" and not reply.strip():
                update(state="reply_pending", assistant_text="", observed_turn_status="interrupted", reply_pending=True)
                deadline = min(deadline, time.monotonic() + 2)
                continue
            update(state=status if status in {"completed", "failed", "interrupted"} else "reply_unverified",
                   assistant_text=reply, needs_attention=None, reply_pending=False,
                   reply_complete=bool(reply), observed_turn_status=status, error_code=None)
            return
    update(state="waiting_for_platform_confirmation" if state.get("needs_attention") else "reply_pending",
           error_code="APP_WAIT_LIMIT")


def _record_delivery_error(update, error, stage):
    details = error.details
    update(last_delivery_stage=details.get("delivery_stage", stage),
           last_error_kind=details.get("error_kind", error.code),
           last_delivery_observed_at=now(),
           blocking_turn_id=details.get("blocking_turn_id"),
           blocking_turn_started_at=details.get("blocking_turn_started_at"))


def _deliver_with_client(client, payload, state, update, *, owner=False):
    binding, selection = payload["binding"], payload["selection"]
    thread_id = selection["thread_id"]
    stage = "thread/availability"
    try:
        if selection["new"]:
            _require_model(client)
            params = {"model": MODEL, "cwd": binding["cwd"], "ephemeral": False}
            if binding.get("sandbox", "read-only") == "read-only":
                params["sandbox"] = "read-only"
            stage = "thread/start"
            result = client.call(stage, params)
            thread_id = result["thread"]["id"]
            update(thread_id=thread_id)
        else:
            _safe_target(client, binding, thread_id, update)
            _require_model(client)
            params = {"threadId": thread_id, "excludeTurns": True}
            if not owner:
                params["model"] = MODEL
                if binding.get("sandbox", "read-only") == "read-only":
                    params["sandbox"] = "read-only"
                if any(alias["thread_id"] == thread_id for alias in binding.get("thread_cwd_aliases", [])):
                    params["cwd"] = binding["cwd"]
            stage = "thread/resume"
            update(last_delivery_stage=stage)
            result = client.call(stage, params)
            if result.get("thread", {}).get("id") != thread_id:
                raise SessionError("PROJECT_DENIED", "Codex resumed a different thread")
        if not _same_host_path(binding, result.get("cwd", result.get("thread", {}).get("cwd", "")), binding["cwd"]):
            raise SessionError("PROJECT_DENIED", "Codex resumed another research directory")
        sandbox = result.get("sandbox", {})
        if sandbox.get("type") not in {"readOnly", "workspaceWrite"}:
            code = "APP_OWNER_PROFILE_MISMATCH" if owner else "UNSAFE_SESSION_PROFILE"
            raise SessionError(code, "The target permission profile exceeds the registered messaging grant")
        if binding.get("sandbox", "read-only") == "read-only" and (
                sandbox["type"] != "readOnly" or sandbox.get("networkAccess", False) is not False):
            code = "APP_OWNER_PROFILE_MISMATCH" if owner else "UNSAFE_SESSION_PROFILE"
            raise SessionError(code, "The target did not preserve this request's read-only profile")
        for path in sandbox.get("writableRoots", []):
            try:
                within = _host_paths(binding).commonpath([path, binding["cwd"]])
            except (ValueError, TypeError):
                within = None
            if within is None or not _same_host_path(binding, within, binding["cwd"]):
                raise SessionError("PROJECT_DENIED", "The inherited writable scope exceeds this project binding")
        if owner and (result.get("model") != MODEL or result.get("reasoningEffort") != EFFORT):
            raise SessionError("APP_OWNER_PROFILE_MISMATCH", "The owner did not confirm the registered model and effort")
        _check_current_binding(payload)
        stage = "turn/start"
        # Persist intent before the only mutating turn RPC. A lost response is never retried.
        update(state="delivery_uncertain", queue_reason=None, retry_after_seconds=None, error_code=None,
               last_delivery_stage=stage, last_error_kind=None, last_delivery_observed_at=now())
        if state.get("turn_id") or state["state"] != "delivery_uncertain":
            return True
        turn_params = {"threadId": thread_id,
                       "input": [{"type": "text", "text": selection["message"], "text_elements": []}],
                       "model": MODEL, "effort": EFFORT, "clientUserMessageId": payload["client_message_id"]}
        if owner:
            # Keep the accepted grant fixed if another desktop client changes settings before this RPC.
            turn_params.update(cwd=binding["cwd"], sandboxPolicy=dict(sandbox))
        response = client.call(stage, turn_params)
        turn_id = response["turn"]["id"]
        if not isinstance(turn_id, str) or not turn_id:
            raise SessionError("APP_REQUEST_UNCERTAIN", "The platform did not identify the submitted turn")
        update(state="submitted", turn_id=turn_id, owner_transport_status="connected" if owner else None)
        _observe_reply(client, binding, thread_id, turn_id, state, update)
        return True
    except SessionError as error:
        _record_delivery_error(update, error, stage)
        # Only explicit matching RPC rejections are definitely unsent after turn/start.
        definitely_unsent = stage != "turn/start" or (
            error.details.get("rpc_rejected") is True and error.details.get("delivery_stage") == "turn/start")
        if error.code == "THREAD_BUSY" and not selection["new"] and not state.get("turn_id") and definitely_unsent:
            update(state="queued", queue_reason="THREAD_BUSY", error_code=None)
            return False
        raise


def _owner_delivery(payload, state, update):
    from paper_studio.codex_sessions.owner_transport import connect_owner
    binding, selection = payload["binding"], payload["selection"]
    _check_program(binding)
    try:
        with connect_owner(binding, selection["thread_id"]) as client:
            return _deliver_with_client(client, payload, state, update, owner=True)
    except SessionError as error:
        if state.get("turn_id") or (state["state"] == "delivery_uncertain"
                                    and not (error.details.get("rpc_rejected") is True
                                             and error.details.get("delivery_stage") == "turn/start")):
            raise
        if error.code not in {"APP_OWNER_UNAVAILABLE", "APP_OWNER_PROFILE_MISMATCH", "APP_WRITER_OWNED"}:
            raise
        _record_delivery_error(update, error, "owner/connect")
        update(state="waiting_for_writer", queue_reason="APP_WRITER_OWNED", error_code=None,
               owner_transport_status=error.code)
    return _native_desktop_delivery(payload, state, update)


def _native_desktop_delivery(payload, state, update):
    from paper_studio.codex_sessions.desktop_grant import allows_native_desktop
    if not allows_native_desktop(payload):
        update(desktop_queue_status="requires_desktop_profile_grant")
        return False
    from paper_studio.codex_sessions.desktop_queue import deliver
    def check_authorization():
        _check_current_binding(payload)
        if not allows_native_desktop(payload):
            raise SessionError("PROJECT_BINDING_CHANGED", "The desktop queue authority is no longer current")
    try:
        with _client(payload["binding"]) as client:
            deliver(client, payload, state, update, check_authorization)
        return state.get("state") in {"delivery_uncertain", "platform_queued", "submitted"} or bool(state.get("turn_id"))
    except SessionError as error:
        if state.get("delivery_transport") == "desktop_queue" and state["state"] in {"platform_queued", "delivery_uncertain"}:
            _record_delivery_error(update, error, "thread/queue/add")
            return True
        if error.code not in {"APP_DESKTOP_QUEUE_UNAVAILABLE", "MODEL_UNAVAILABLE"}:
            raise
        _record_delivery_error(update, error, "thread/queue/preflight")
        update(state="waiting_for_writer", queue_reason="DESKTOP_PROFILE_REQUESTED",
               desktop_queue_status=error.code, error_code=None)
        return False


def _attempt_delivery(root, payload, state, update):
    """Retry only definitely unsent work under the original project and request locks."""
    from paper_studio.codex_sessions.desktop_grant import allows_native_desktop
    binding, selection = payload["binding"], payload["selection"]
    thread_id = selection["thread_id"]
    _check_current_binding(payload)
    with _try_lock(root / (thread_id or selection["request_id"] + ".new")) as acquired:
        if not acquired:
            update(state="queued", queue_reason="LOCAL_REQUEST_LOCK",
                   last_delivery_stage="bridge/request-lock", last_error_kind="local_request_lock",
                   last_delivery_observed_at=now(), error_code=None)
            return False
        # Apply the project's signed desktop profile even if a separate stdio
        # server could first acquire the target with the former read-only grant.
        if not selection["new"] and binding.get("sandbox", "read-only") == "read-only" and allows_native_desktop(payload):
            return _native_desktop_delivery(payload, state, update)
        # Once the desktop writer is known, avoid repeatedly starting competing stdio servers.
        if state["state"] == "waiting_for_writer" and time.time() < state.get("writer_stdio_retry_at", 0):
            return _owner_delivery(payload, state, update)
        try:
            with _client(binding) as client:
                return _deliver_with_client(client, payload, state, update)
        except SessionError as error:
            if (not selection["new"] and error.code == "UNSAFE_SESSION_PROFILE"
                    and state.get("last_delivery_stage") == "thread/resume" and not _has_platform_delivery(state)
                    and allows_native_desktop(payload)):
                return _native_desktop_delivery(payload, state, update)
            if error.code != "APP_WRITER_OWNED" or selection["new"]:
                raise
            if state.get("turn_id") or (state["state"] == "delivery_uncertain"
                    and not (error.details.get("rpc_rejected") is True
                             and error.details.get("delivery_stage") == "turn/start")):
                raise
            update(state="waiting_for_writer", queue_reason="APP_WRITER_OWNED", error_code=None,
                   owner_transport_status="pending", writer_stdio_retry_at=time.time() + 2 * OWNER_RETRY_DELAY,
                   writer_conflict_stage=state.get("last_delivery_stage"),
                   writer_conflict_observed_at=now())
        # The competing client has exited before connecting to the official existing owner.
        return _owner_delivery(payload, state, update)


def _worker(request_path):
    envelope = _read(request_path)
    selection = envelope["payload"]["selection"]
    binding = validate_config({"project_id": selection["project_id"], "codex_sessions": envelope["payload"]["binding"]})
    root, expected_request, state_path = _paths(binding, selection["request_id"])
    if request_path != expected_request:
        raise SessionError("REQUEST_SIGNATURE_INVALID", "Unexpected project request location")
    with _try_lock(root / (selection["request_id"] + ".worker.lock")) as owner:
        if not owner:
            return
        payload = _verify_envelope(root, _read(expected_request))
        if payload["binding"] != binding or payload["selection"] != selection:
            raise SessionError("REQUEST_CONFLICT", "The signed target or message has changed")
        state = _read(state_path)
        if (state.get("fingerprint") != payload["fingerprint"] or _has_platform_delivery(state)
                or state["state"] not in UNSENT_STATES):
            return

        def update(**values):
            state.update(_commit_state(state_path, state, **values))

        try:
            delay = QUEUE_FIRST_DELAY
            while not _attempt_delivery(root, payload, state, update):
                if selection["new"]:
                    raise SessionError("THREAD_BUSY", "The new thread request already has a writer")
                if state["state"] == "waiting_for_writer":
                    delay = OWNER_RETRY_DELAY
                    update(retry_after_seconds=delay)
                elif state.get("retry_after_seconds") != delay:
                    update(retry_after_seconds=delay)
                time.sleep(delay)
                delay = min(delay * 2, QUEUE_MAX_DELAY)
        except SessionError as error:
            if error.code == "REPLY_TOO_LARGE":
                update(state="reply_unavailable", error_code=error.code, reply_complete=False, reply_pending=False)
            else:
                uncertain = state.get("turn_id") or state["state"] == "delivery_uncertain"
                update(state="delivery_uncertain" if uncertain else "blocked", error_code=error.code,
                       queue_reason=None, retry_after_seconds=None)
        except (OSError, ValueError, KeyError, TypeError):
            uncertain = state.get("turn_id") or state["state"] == "delivery_uncertain"
            update(state="delivery_uncertain" if uncertain else "blocked", error_code="APP_WORKER_FAILED",
                   queue_reason=None, retry_after_seconds=None)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--host-call", action="store_true")
    parser.add_argument("--worker")
    args = parser.parse_args()
    if args.worker:
        _worker(Path(args.worker))
        return 0
    try:
        if not args.host_call or os.name != "nt":
            raise SessionError("WINDOWS_HOST_REQUIRED", "Use the registered Windows host helper")
        raw = sys.stdin.buffer.read(131073)
        if len(raw) > 131072:
            raise SessionError("REQUEST_INVALID", "The host request is too large")
        value = json.loads(raw)
        cfg = {"project_id": value["binding"]["project_id"], "codex_sessions": value["binding"]}
        operations = {"list": list_threads, "send": send_message, "read": read_reply}
        if value.get("operation") == "recover":
            from paper_studio.codex_sessions.recovery import recover_pending
            operations["recover"] = recover_pending
        if value.get("operation") == "authorize_desktop_ticket":
            from paper_studio.codex_sessions.desktop_grant import authorize_ticket
            operations["authorize_desktop_ticket"] = authorize_ticket
        if value.get("operation") == "catalog":
            from paper_studio.codex_sessions.catalog import refresh_host
            operations["catalog"] = refresh_host
        if value.get("operation") not in operations:
            raise SessionError("REQUEST_INVALID", "Unknown project message operation")
        result = operations[value["operation"]](cfg, **value["arguments"])
        answer = {"ok": True, "result": result}
    except (SessionError, OSError, ValueError, KeyError, TypeError) as error:
        answer = {"ok": False, "error": {"code": error.code if isinstance(error, SessionError) else "APP_HOST_UNAVAILABLE",
                                           "message": str(error) if isinstance(error, SessionError) else "The Codex host request failed",
                                           "details": error.details if isinstance(error, SessionError) else {}}}
    print(json.dumps(answer, ensure_ascii=True, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
