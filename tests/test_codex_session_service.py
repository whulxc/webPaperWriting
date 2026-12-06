"""Project, user-message and exact-turn guards for Windows Codex messaging."""
from copy import deepcopy
import json
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import threading

import pytest

from paper_studio.codex_sessions import service
from paper_studio.codex_sessions.client import SessionError, windows_path

TARGET = "11111111-1111-4111-8111-111111111111"
OTHER = "22222222-2222-4222-8222-222222222222"


class FakeClient:
    def __init__(self, binding):
        self.binding = binding
        self.calls = []
        self.status = "notLoaded"
        self.turn_status = "completed"
        self.sandbox = "readOnly"
        self.models = [{"model": service.MODEL, "supportedReasoningEfforts": [{"reasoningEffort": "max"}]}]
        self.rows = [{"id": TARGET, "name": "Main project thread", "cwd": binding["cwd"], "status": {"type": "notLoaded"}},
                     {"id": OTHER, "name": "Main project thread", "cwd": binding["cwd"], "status": {"type": "notLoaded"}},
                     {"id": "outside", "name": "Other project", "cwd": r"C:\other", "status": {"type": "idle"}}]
        self.items = {"old": [{"type": "agentMessage", "id": "prior-answer", "text": "OLD ANSWER"}],
                      "new": [{"type": "agentMessage", "id": "new-answer", "text": "hello", "phase": "final_answer"}]}
        self.turns = [{"id": "old", "status": "completed", "items": []}]
        self.events = []
        self.archived_rows = []

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def call(self, method, params, **kwargs):
        self.calls.append((method, deepcopy(params)))
        if method == "thread/list":
            return {"data": self.archived_rows if params.get("archived") else self.rows}
        if method == "thread/read":
            rows = [row for row in [*self.rows, *self.archived_rows] if row["id"] == params["threadId"]]
            if not rows:
                raise SessionError("APP_RPC_REJECTED", "The thread is unavailable")
            return {"thread": rows[0]}
        if method == "model/list":
            return {"data": self.models}
        if method == "thread/turns/list":
            return {"data": self.turns}
        if method == "thread/items/list":
            return {"data": [{"turnId": params["turnId"], "item": item} for item in self.items[params["turnId"]]], "nextCursor": None}
        if method in {"thread/resume", "thread/start"}:
            return {"thread": {"id": TARGET, "cwd": self.binding["cwd"]}, "cwd": self.binding["cwd"], "sandbox": {"type": self.sandbox}}
        if method == "turn/start":
            self.items["new"].insert(0, {"type": "userMessage", "id": params["clientUserMessageId"], "content": params["input"]})
            self.turns.insert(0, {"id": "new", "status": "completed", "items": []})
            self.events = [{"method": "turn/completed", "params": {"threadId": TARGET, "turn": {"id": "new", "status": "completed", "items": []}}}]
            return {"turn": {"id": "new", "status": "inProgress", "items": []}}
        raise AssertionError(method)

    def event(self, **kwargs):
        return self.events.pop(0)


@pytest.fixture
def setup(tmp_path, monkeypatch):
    cfg = {"project_id": "study", "codex_sessions": {
        "schema": service.SCHEMA, "project_id": "study", "host": "windows-app",
        "app_project_id": "33333333-3333-4333-8333-333333333333", "cwd": r"C:\research\study",
        "codex_home": r"E:\codex-home", "executable": r"C:\App\codex.exe",
        "host_python": r"E:\runtime\python.exe", "state_root": r"E:\private\study",
        "default_thread_id": TARGET, "allow_new": False, "sandbox": "read-only"}}
    client = FakeClient(cfg["codex_sessions"])
    launched = []
    monkeypatch.setattr(service, "_on_windows", lambda: True)
    monkeypatch.setattr(service, "_check_program", lambda binding: None)
    monkeypatch.setattr(service, "_state_root", lambda binding: tmp_path)
    monkeypatch.setattr(service, "_client", lambda binding: client)
    monkeypatch.setattr(service, "_launch", lambda path: launched.append(path))
    return cfg, client, launched, tmp_path


def dispatch(setup, request="hello-1", **args):
    cfg, client, launched, root = setup
    reply = service.send_message(cfg, message="hi", request_id=request, **args)
    service._worker(launched[-1])
    return service.read_reply(cfg, request_id=request)


def test_exact_original_message_fixed_model_and_new_turn_reply(setup):
    cfg, client, launched, root = setup
    result = dispatch(setup)
    turn = next(args for method, args in client.calls if method == "turn/start")
    assert turn["input"] == [{"type": "text", "text": "hi", "text_elements": []}]
    assert turn["threadId"] == TARGET and turn["model"] == "gpt-6.2-astra" and turn["effort"] == "max"
    assert result["state"] == "completed" and result["turn_id"] == "new"
    assert result["assistant_text"] == "hello" and "OLD ANSWER" not in json.dumps(result)
    resumed = next(args for method, args in client.calls if method == "thread/resume")
    assert resumed["sandbox"] == "read-only" and "approvalPolicy" not in resumed
    assert not any(key in turn for key in ["approvalPolicy", "sandboxPolicy", "config"])


def test_same_request_launches_once_and_changed_text_is_rejected(setup):
    cfg, client, launched, root = setup
    first = service.send_message(cfg, message="hi", request_id="r1")
    assert first == service.send_message(cfg, message="hi", request_id="r1")
    assert len(launched) == 1
    with pytest.raises(SessionError, match="another message"):
        service.send_message(cfg, message="different", request_id="r1")
    assert len(launched) == 1


def test_completed_worker_cannot_send_again(setup):
    result = dispatch(setup)
    cfg, client, launched, root = setup
    before = len(client.calls)
    service._worker(launched[0])
    assert len(client.calls) == before
    assert service.send_message(cfg, message="hi", request_id="hello-1")["turn_id"] == result["turn_id"]
    assert len(launched) == 1


@pytest.mark.parametrize("mutation,code", [
    ({"project_id": "other"}, "PROJECT_DENIED"), ({"host": "wsl-cli"}, "PROJECT_DENIED"),
    ({"sandbox": "danger-full-access"}, "CONFIG_INVALID"), ({"cwd": "relative"}, "CONFIG_INVALID"),
    ({"executable": r"C:\App\arbitrary.exe"}, "CONFIG_INVALID"),
    ({"state_root": r"C:\research\study\private"}, "CONFIG_INVALID"),
    ({"allow_new": "true"}, "CONFIG_INVALID"), ({"command": "anything"}, "CONFIG_INVALID")])
def test_private_configuration_cannot_change_project_host_or_execute_commands(setup, mutation, code):
    cfg, client, launched, root = setup
    cfg["codex_sessions"].update(mutation)
    with pytest.raises(SessionError) as fault:
        service.list_threads(cfg)
    assert fault.value.code == code and not client.calls


def test_list_uses_exact_cwd_and_returns_ids_for_ambiguous_titles(setup):
    cfg, client, launched, root = setup
    result = service.list_threads(cfg)
    assert [r["thread_id"] for r in result["threads"]] == [TARGET, OTHER]
    assert len({r["title"] for r in result["threads"]}) == 1
    query = client.calls[0][1]
    assert query["cwd"] == cfg["codex_sessions"]["cwd"] and not query["archived"]
    assert "projectId" not in query


def test_no_default_target_cannot_pick_first_matching_title(setup):
    cfg, client, launched, root = setup
    del cfg["codex_sessions"]["default_thread_id"]
    with pytest.raises(SessionError) as fault:
        service.send_message(cfg, message="hi", request_id="r1")
    assert fault.value.code == "THREAD_SELECTION_REQUIRED" and not launched


@pytest.mark.parametrize("state", ["active", "systemError", "unknown"])
def test_busy_threads_wait_and_unavailable_threads_reject_sending(setup, monkeypatch, state):
    cfg, client, launched, root = setup
    client.rows[0]["status"] = {"type": state}
    waits = []
    def make_available(delay):
        assert service._read(root / "hello-1.state.json")["state"] == "queued"
        assert not any(method in {"turn/start", "thread/resume"} for method, _ in client.calls)
        waits.append(delay)
        client.rows[0]["status"] = {"type": "notLoaded"}
    monkeypatch.setattr(service.time, "sleep", make_available)
    result = dispatch(setup)
    if state == "active":
        assert waits == [service.QUEUE_FIRST_DELAY]
        assert result["state"] == "completed" and result["thread_id"] == TARGET
        assert len([method for method, _ in client.calls if method == "turn/start"]) == 1
    else:
        assert not waits
        assert result["state"] == "blocked" and result["error_code"] == "THREAD_STATE_UNAVAILABLE"
        assert not any(method in {"turn/start", "thread/resume"} for method, _ in client.calls)


def test_archived_or_other_project_thread_is_not_resumed(setup):
    cfg, client, launched, root = setup
    client.rows = [row for row in client.rows if row["id"] != TARGET]
    result = dispatch(setup)
    assert result["error_code"] == "THREAD_NOT_IN_PROJECT"
    assert not any(method in {"turn/start", "thread/resume"} for method, _ in client.calls)


def test_in_progress_persisted_turn_waits_even_if_server_reports_not_loaded(setup, monkeypatch):
    cfg, client, launched, root = setup
    client.turns[0]["status"] = "inProgress"
    waits = []
    def finish_previous_turn(delay):
        assert service._read(root / "hello-1.state.json")["state"] == "queued"
        assert not any(method in {"turn/start", "thread/resume"} for method, _ in client.calls)
        waits.append(delay)
        client.turns[0]["status"] = "completed"
    monkeypatch.setattr(service.time, "sleep", finish_previous_turn)
    result = dispatch(setup)
    assert waits == [service.QUEUE_FIRST_DELAY]
    assert result["state"] == "completed" and result["turn_id"] == "new"
    assert len([method for method, _ in client.calls if method == "turn/start"]) == 1


def test_model_effort_unavailable_never_falls_back(setup):
    cfg, client, launched, root = setup
    client.models[0]["supportedReasoningEfforts"] = [{"reasoningEffort": "high"}]
    assert dispatch(setup)["error_code"] == "MODEL_UNAVAILABLE"
    assert not any(method == "turn/start" for method, _ in client.calls)


def test_new_thread_requires_explicit_new_and_local_enablement(setup):
    cfg, client, launched, root = setup
    with pytest.raises(SessionError) as fault:
        service.send_message(cfg, message="hi", request_id="r1", new=True)
    assert fault.value.code == "NEW_THREAD_NOT_ENABLED"
    cfg["codex_sessions"]["allow_new"] = True
    result = dispatch(setup, new=True)
    assert result["new_thread"] is True and result["thread_id"] == TARGET
    start = next(args for method, args in client.calls if method == "thread/start")
    assert start["cwd"] == cfg["codex_sessions"]["cwd"] and start["sandbox"] == "read-only"
    assert not any(method == "thread/resume" for method, _ in client.calls)


def test_inherited_unsafe_profile_rejects_turn_without_disabling_approvals(setup):
    cfg, client, launched, root = setup
    cfg["codex_sessions"]["sandbox"] = "inherit"
    client.sandbox = "dangerFullAccess"
    result = dispatch(setup)
    assert result["error_code"] == "UNSAFE_SESSION_PROFILE"
    assert not any(method == "turn/start" for method, _ in client.calls)


def test_request_signature_prevents_modified_worker_payload(setup):
    cfg, client, launched, root = setup
    service.send_message(cfg, message="hi", request_id="r1")
    value = service._read(launched[0])
    value["payload"]["selection"]["message"] = "tampered"
    launched[0].write_text(json.dumps(value))
    with pytest.raises(SessionError) as fault:
        service._worker(launched[0])
    assert fault.value.code == "REQUEST_SIGNATURE_INVALID" and not client.calls


def test_uncertain_delivery_reconciles_client_message_id_without_resending(setup):
    cfg, client, launched, root = setup
    service.send_message(cfg, message="hi", request_id="r1")
    payload = service._read(launched[0])["payload"]
    state_path = root / "r1.state.json"
    state = service._read(state_path)
    state["state"] = "delivery_uncertain"
    service._save(state_path, state)
    client.turns = [{"id": "old", "status": "completed"}, {"id": "new", "status": "completed"}]
    client.items["new"].insert(0, {"type": "userMessage", "id": payload["client_message_id"]})
    result = service.read_reply(cfg, request_id="r1")
    assert result["state"] == "completed" and result["turn_id"] == "new" and result["assistant_text"] == "hello"
    assert not any(method in {"turn/start", "thread/resume"} for method, _ in client.calls)


def test_uncertain_delivery_cannot_claim_an_older_assistant_reply(setup):
    cfg, client, launched, root = setup
    service.send_message(cfg, message="hi", request_id="r1")
    state_path = root / "r1.state.json"
    state = service._read(state_path)
    state["state"] = "delivery_uncertain"
    service._save(state_path, state)
    result = service.read_reply(cfg, request_id="r1")
    assert result["state"] == "delivery_uncertain" and "assistant_text" not in result


def test_native_owner_can_keep_working_after_an_independent_reader_projects_interrupted(setup):
    cfg, client, launched, root = setup
    service.send_message(cfg, message="hi", request_id="r1")
    path = root / "r1.state.json"
    state = service._read(path)
    service._save(path, {**state, "state": "interrupted", "turn_id": "new", "delivery_transport": "desktop_queue",
                         "reply_complete": True, "assistant_text": "Interim question"})
    client.turns = [{"id": "new", "status": "interrupted", "completedAt": None}]
    result = service.read_reply(cfg, request_id="r1")
    assert result["state"] == "reply_pending" and result["latest_visible_text"] == "hello"
    assert result["assistant_text"] == "" and result["reply_complete"] is False
    client.turns = [{"id": "new", "status": "completed", "completedAt": 120}]
    completed = service.read_reply(cfg, request_id="r1")
    assert completed["state"] == "completed" and completed["assistant_text"] == "hello"
    assert not any(method in {"turn/start", "thread/queue/add"} for method, _ in client.calls)


def test_wsl_mapping_is_fixed_program_path_not_a_shell(monkeypatch):
    monkeypatch.setenv("WSL_DISTRO_NAME", "Ubuntu")
    assert windows_path("/home/user/code/project") == r"\\wsl.localhost\Ubuntu\home\user\code\project"
    assert windows_path("/mnt/e/runtime/python.exe") == r"E:\runtime\python.exe"


def test_official_writer_lock_rejection_waits_before_starting_one_turn(setup, monkeypatch):
    cfg, client, launched, root = setup
    call = client.call
    busy = True
    waits = []
    def locked(method, params, **kwargs):
        if method == "thread/resume" and busy:
            raise SessionError("THREAD_BUSY", "Another app owns the official writer lock")
        return call(method, params, **kwargs)
    def release_writer(delay):
        nonlocal busy
        assert service._read(root / "hello-1.state.json")["state"] == "queued"
        assert not any(method == "turn/start" for method, _ in client.calls)
        waits.append(delay)
        busy = False
    monkeypatch.setattr(client, "call", locked)
    monkeypatch.setattr(service.time, "sleep", release_writer)
    result = dispatch(setup)
    assert waits == [service.QUEUE_FIRST_DELAY]
    assert result["state"] == "completed" and result["thread_id"] == TARGET
    assert len([method for method, _ in client.calls if method == "turn/start"]) == 1


def test_platform_approval_request_is_preserved_without_automatic_response(setup, monkeypatch):
    cfg, client, launched, root = setup
    call = client.call
    def awaiting(method, params, **kwargs):
        result = call(method, params, **kwargs)
        if method == "turn/start":
            client.turns[0]["status"] = "inProgress"
            client.events = [{"id": 999, "method": "item/commandExecution/requestApproval", "params": {"threadId": TARGET}}]
        return result
    monkeypatch.setattr(client, "call", awaiting)
    clock = iter([0, 1, 901])
    monkeypatch.setattr(service.time, "monotonic", lambda: next(clock))
    result = dispatch(setup)
    assert result["state"] == "waiting_for_platform_confirmation"
    assert result["needs_attention"]["method"] == "item/commandExecution/requestApproval"
    assert "assistant_text" not in result
    assert not any(method in {"approve", "respond", "turn/steer"} for method, _ in client.calls)


def test_read_only_request_rejects_broader_profile_returned_by_server(setup):
    cfg, client, launched, root = setup
    client.sandbox = "workspaceWrite"
    result = dispatch(setup)
    assert result["error_code"] == "UNSAFE_SESSION_PROFILE"
    assert not any(method == "turn/start" for method, _ in client.calls)


def test_registered_primary_is_named_explicitly_and_does_not_follow_recency(setup):
    cfg, client, launched, root = setup
    client.rows[0], client.rows[1] = client.rows[1], client.rows[0]
    directory = service.list_threads(cfg)
    assert directory["primary"]["thread_id"] == TARGET and directory["primary"]["state"] == "available"
    assert next(row for row in directory["threads"] if row["is_primary"])["thread_id"] == TARGET
    result = dispatch(setup, main=True)
    assert result["thread_id"] == TARGET and result["selection_rule"] == "registered_project_default"
    assert next(args for method, args in client.calls if method == "turn/start")["threadId"] == TARGET


def test_main_without_registered_primary_is_recoverable_without_guessing(setup):
    cfg, client, launched, root = setup
    del cfg["codex_sessions"]["default_thread_id"]
    assert service.list_threads(cfg)["primary"]["state"] == "not_configured"
    with pytest.raises(SessionError) as fault:
        service.send_message(cfg, message="hi", request_id="main1", main=True)
    assert fault.value.code == "PRIMARY_NOT_CONFIGURED" and not launched


@pytest.mark.parametrize("mode,code", [("archived", "PRIMARY_ARCHIVED"), ("gone", "PRIMARY_UNAVAILABLE"),
                                      ("outside", "PRIMARY_OUTSIDE_PROJECT"), ("busy", None)])
def test_primary_keeps_original_target_when_busy_or_unavailable(setup, mode, code):
    cfg, client, launched, root = setup
    target = client.rows[0]
    if mode == "archived":
        client.rows.remove(target)
        client.archived_rows = [target]
    elif mode == "gone":
        client.rows.remove(target)
    elif mode == "outside":
        target["cwd"] = r"C:\other"
    else:
        target["status"] = {"type": "active"}
    if mode == "busy":
        result = service.send_message(cfg, message="hi", request_id="main1", main=True)
        assert result["state"] == "queued" and result["thread_id"] == TARGET
        assert len(launched) == 1
    else:
        with pytest.raises(SessionError) as fault:
            service.send_message(cfg, message="hi", request_id="main1", main=True)
        assert fault.value.code == code and not launched
    assert not any(method in {"turn/start", "thread/resume"} for method, _ in client.calls)


def test_primary_rebinding_does_not_redirect_an_existing_request(setup):
    cfg, client, launched, root = setup
    first = service.send_message(cfg, message="hi", request_id="main1", main=True)
    cfg["codex_sessions"]["default_thread_id"] = OTHER
    second = service.send_message(cfg, message="hi", request_id="main1", main=True)
    assert first == second and second["thread_id"] == TARGET and len(launched) == 1


def test_legacy_explicit_id_and_main_are_equivalent_for_same_request(setup):
    cfg, client, launched, root = setup
    first = service.send_message(cfg, message="hi", request_id="main1", thread_id=TARGET)
    assert service.send_message(cfg, message="hi", request_id="main1", main=True) == first
    assert len(launched) == 1


def test_historical_cwd_is_allowed_for_only_the_registered_primary(setup):
    cfg, client, launched, root = setup
    historical = r"C:\legacy\research\study"
    cfg["codex_sessions"]["thread_cwd_aliases"] = [{"thread_id": TARGET, "cwd": historical,
                                                    "app_project_id": cfg["codex_sessions"]["app_project_id"]}]
    client.rows[0]["cwd"] = historical
    client.rows[1]["cwd"] = historical
    rows = service.list_threads(cfg)
    assert [row["thread_id"] for row in rows["threads"]] == [TARGET]
    assert rows["primary"]["cwd"] == historical
    result = dispatch(setup, main=True)
    resumed = next(args for method, args in client.calls if method == "thread/resume")
    assert result["state"] == "completed" and resumed["cwd"] == cfg["codex_sessions"]["cwd"]
    assert resumed["sandbox"] == "read-only"


@pytest.mark.parametrize("field,value", [("thread_id", OTHER), ("app_project_id", "44444444-4444-4444-8444-444444444444")])
def test_historical_alias_needs_matching_primary_and_project(setup, field, value):
    cfg, client, launched, root = setup
    alias = {"thread_id": TARGET, "cwd": r"C:\legacy\study", "app_project_id": cfg["codex_sessions"]["app_project_id"]}
    alias[field] = value
    cfg["codex_sessions"]["thread_cwd_aliases"] = [alias]
    with pytest.raises(SessionError) as fault:
        service.list_threads(cfg)
    assert fault.value.code == "CONFIG_INVALID" and not client.calls


def test_interrupted_empty_turn_is_rechecked_until_same_turn_finishes(setup, monkeypatch):
    cfg, client, launched, root = setup
    service.send_message(cfg, message="hi", request_id="r1")
    path = root / "r1.state.json"
    state = service._read(path)
    state.update(state="interrupted", turn_id="new", assistant_text="")
    service._save(path, state)
    observations = []
    def find(_client, thread_id, turn_id):
        observations.append((thread_id, turn_id))
        return [{"id": "new", "status": "interrupted" if len(observations) == 1 else "completed"}]
    calls = iter([[], client.items["new"]])
    monkeypatch.setattr(service, "_find_turn", find)
    monkeypatch.setattr(service, "_turn_items", lambda *args: next(calls))
    monkeypatch.setattr(service.time, "sleep", lambda delay: None)
    result = service.read_reply(cfg, request_id="r1")
    assert result["state"] == "completed" and result["assistant_text"] == "hello" and result["reply_complete"]
    assert observations == [(TARGET, "new"), (TARGET, "new")]
    assert not any(method in {"turn/start", "thread/resume"} for method, _ in client.calls)


def test_provisional_empty_read_has_a_bound_and_remains_explicitly_pending(setup, monkeypatch):
    cfg, client, launched, root = setup
    service.send_message(cfg, message="hi", request_id="r1")
    path = root / "r1.state.json"
    state = service._read(path)
    state.update(state="interrupted", turn_id="new", assistant_text="")
    service._save(path, state)
    calls = []
    monkeypatch.setattr(service, "_find_turn", lambda *args: calls.append(args[-1]) or [{"id": "new", "status": "interrupted"}])
    monkeypatch.setattr(service, "_turn_items", lambda *args: [])
    monkeypatch.setattr(service.time, "sleep", lambda delay: None)
    result = service.read_reply(cfg, request_id="r1")
    assert calls == ["new", "new"] and result["reply_pending"] and not result["reply_complete"]


def test_concurrent_poll_does_not_duplicate_reads_or_erase_verified_reply(setup):
    cfg, client, launched, root = setup
    service.send_message(cfg, message="hi", request_id="r1")
    path = root / "r1.state.json"
    state = service._read(path)
    state.update(state="interrupted", turn_id="new", assistant_text="")
    service._save(path, state)
    with service._lock(root / "r1.read.lock"):
        assert service.read_reply(cfg, request_id="r1")["state"] == "interrupted"
    assert not client.calls
    service._commit_state(path, state, state="completed", turn_id="new", assistant_text="verified", reply_complete=True)
    late = service._commit_state(path, state, state="interrupted", assistant_text="", reply_complete=False)
    assert late["state"] == "completed" and late["assistant_text"] == "verified"


def test_commentary_cannot_be_reported_as_final_answer():
    progress = {"id": "turn1", "status": "completed", "items": [
        {"type": "agentMessage", "text": "Still checking", "phase": "commentary"}]}
    assert service._reply(progress) == ""
    legacy = {"status": "completed", "items": [
        {"type": "agentMessage", "text": "old progress"}, {"type": "agentMessage", "text": "Final body\n"}]}
    assert service._reply(legacy) == "Final body\n"
    legacy["status"] = "interrupted"
    assert service._reply(legacy) == ""


def test_oversized_answer_is_explicitly_unavailable_instead_of_truncated(setup, monkeypatch):
    cfg, client, launched, root = setup
    client.items["new"][0]["text"] = "x" * 65537
    result = dispatch(setup)
    assert result["state"] == "reply_unavailable" and result["error_code"] == "REPLY_TOO_LARGE"
    assert not result["reply_complete"] and "assistant_text" not in result


def test_chat_app_identity_is_optional_and_exact_private_binding(setup):
    cfg, client, launched, root = setup
    cfg["codex_sessions"]["chat_app_id"] = "asdk_app_example"
    assert service.validate_config(cfg)["chat_app_id"] == "asdk_app_example"
    cfg["codex_sessions"]["chat_app_id"] = "https://other.example/"
    with pytest.raises(SessionError):
        service.validate_config(cfg)


def test_concurrent_same_request_launches_only_once(setup, monkeypatch):
    cfg, client, launched, root = setup
    entered, release = threading.Event(), threading.Event()
    def launch(path):
        launched.append(path)
        entered.set()
        assert release.wait(2)
    monkeypatch.setattr(service, "_launch", launch)
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(service.send_message, cfg, thread_id=TARGET, message="hi", request_id="once")
        assert entered.wait(2)
        try:
            with pytest.raises(SessionError) as fault:
                service.send_message(cfg, thread_id=TARGET, message="hi", request_id="once")
            assert fault.value.code == "REQUEST_IN_PROGRESS"
        finally:
            release.set()
        result = first.result(timeout=2)
    assert service.send_message(cfg, thread_id=TARGET, message="hi", request_id="once") == result
    assert len(launched) == 1


def test_worker_keeps_same_turn_for_a_provisional_interruption(setup, monkeypatch):
    cfg, client, launched, root = setup
    call = client.call
    def provisional(method, params, **kwargs):
        result = call(method, params, **kwargs)
        if method == "turn/start":
            client.events.insert(0, {"method": "turn/completed", "params": {
                "threadId": TARGET, "turn": {"id": "new", "status": "interrupted", "items": []}}})
        return result
    monkeypatch.setattr(client, "call", provisional)
    pages = iter([[], client.items["new"]])
    monkeypatch.setattr(service, "_turn_items", lambda *args: next(pages))
    result = dispatch(setup)
    assert result["state"] == "completed" and result["assistant_text"] == "hello" and result["reply_complete"]
    assert len([method for method, args in client.calls if method == "turn/start"]) == 1


def test_completed_legacy_ticket_recovers_official_wrapped_final_without_resending(setup):
    cfg, client, launched, root = setup
    service.send_message(cfg, message="hi", request_id="r1")
    path = root / "r1.state.json"
    state = service._read(path)
    state.update(state="completed", turn_id="new", assistant_text="", reply_complete=False, reply_pending=True)
    service._save(path, state)
    client.turns = [{"id": "new", "status": "completed", "items": [], "itemsView": "notLoaded"}]
    client.items["new"] = [
        {"type": "agentMessage", "text": "checking", "phase": "commentary"},
        {"type": "agentMessage", "text": "你好，我在。", "phase": "final_answer"}]
    result = service.read_reply(cfg, request_id="r1")
    assert result["assistant_text"] == "你好，我在。" and result["reply_complete"]
    assert result["turn_id"] == "new" and not result["reply_pending"]
    assert service.read_reply(cfg, request_id="r1") == result
    assert not any(method in {"thread/resume", "thread/start", "turn/start"} for method, _ in client.calls)
    assert len([method for method, _ in client.calls if method == "thread/items/list"]) == 1


def test_official_wrapped_message_pages_preserve_final_and_request_cursor(setup, monkeypatch):
    cfg, client, launched, root = setup
    pages = iter([
        {"data": [{"turnId": "new", "item": {"type": "agentMessage", "phase": "commentary", "text": "checking"}}], "nextCursor": "second"},
        {"data": [{"turnId": "new", "item": {"type": "agentMessage", "phase": "final_answer", "text": "final body\n"}}], "nextCursor": None}])
    calls = []
    def page(method, args):
        calls.append((method, args))
        return next(pages)
    monkeypatch.setattr(client, "call", page)
    items = service._turn_items(client, TARGET, "new")
    assert service._reply({"status": "completed", "items": items}) == "final body\n"
    assert calls[1][1]["cursor"] == "second"
    assert all(args["threadId"] == TARGET and args["turnId"] == "new" for _, args in calls)


@pytest.mark.parametrize("entry,code", [
    ({"turnId": "other", "item": {"type": "agentMessage", "phase": "final_answer", "text": "wrong turn"}}, "REPLY_UNVERIFIED"),
    ({"turnId": "new", "item": {"type": "agentMessage", "phase": "final_answer", "text": "incomplete"}, "outputDeferred": True}, "REPLY_INCOMPLETE"),
    ({"turnId": "new", "item": None}, "REPLY_INCOMPLETE")])
def test_official_item_entry_cannot_claim_foreign_or_deferred_body(setup, monkeypatch, entry, code):
    cfg, client, launched, root = setup
    monkeypatch.setattr(client, "call", lambda *args: {"data": [entry]})
    with pytest.raises(SessionError) as fault:
        service._turn_items(client, TARGET, "new")
    assert fault.value.code == code


def test_newer_completed_turn_does_not_treat_stale_history_as_current_work(setup):
    cfg, client, launched, root = setup
    client.turns = [{"id": "recent", "status": "completed"},
                    {"id": "stale", "status": "inProgress"}]
    assert service.list_threads(cfg)["primary"]["state"] == "available"
    result = dispatch(setup)
    assert result["state"] == "completed"
    assert len([method for method, _ in client.calls if method == "turn/start"]) == 1


def test_unknown_latest_turn_is_never_reported_as_active_work(setup):
    cfg, client, launched, root = setup
    client.turns = [{"id": "latest", "status": "unknown"}]
    result = dispatch(setup)
    assert result["state"] == "blocked" and result["error_code"] == "THREAD_STATE_UNAVAILABLE"
    assert result["last_error_kind"] == "unknown_latest_turn"
    assert result["blocking_turn_id"] == "latest"
    assert not any(method == "turn/start" for method, _ in client.calls)


def test_active_latest_turn_records_exact_blocker_and_stage(setup, monkeypatch):
    cfg, client, launched, root = setup
    client.turns = [{"id": "active-latest", "status": "inProgress", "startedAt": 1234}]
    def release(delay):
        state = service._read(root / "hello-1.state.json")
        assert state["state"] == "queued" and state["last_error_kind"] == "active_latest_turn"
        assert state["last_delivery_stage"] == "thread/availability"
        assert state["blocking_turn_id"] == "active-latest" and state["blocking_turn_started_at"] == 1234
        client.turns[0]["status"] = "completed"
    monkeypatch.setattr(service.time, "sleep", release)
    assert dispatch(setup)["state"] == "completed"


def _install_owner(monkeypatch, connect):
    import sys
    from types import SimpleNamespace
    monkeypatch.setitem(sys.modules, "paper_studio.codex_sessions.owner_transport",
                        SimpleNamespace(connect_owner=connect))


def test_idle_desktop_ownership_uses_confirmed_owner_once_after_stdio_exit(setup, monkeypatch):
    cfg, client, launched, root = setup
    owner = FakeClient(cfg["codex_sessions"])
    closed = []
    monkeypatch.setattr(FakeClient, "__exit__", lambda self, *args: closed.append(self))
    original = client.call
    def competing(method, params, **kwargs):
        if method == "thread/resume":
            raise SessionError("APP_WRITER_OWNED", "Official writer rejection",
                               delivery_stage=method, error_kind="official_writer_ownership", rpc_rejected=True)
        return original(method, params, **kwargs)
    monkeypatch.setattr(client, "call", competing)
    owner_call = owner.call
    def owned(method, params, **kwargs):
        result = owner_call(method, params, **kwargs)
        if method == "thread/resume":
            assert set(params) == {"threadId", "excludeTurns"}
            result.update(model=service.MODEL, reasoningEffort=service.EFFORT)
        return result
    monkeypatch.setattr(owner, "call", owned)
    def connect(binding, thread_id):
        assert closed == [client] and thread_id == TARGET
        assert binding == cfg["codex_sessions"]
        return owner
    _install_owner(monkeypatch, connect)
    result = dispatch(setup)
    assert result["state"] == "completed" and result["owner_transport_status"] == "connected"
    assert not any(method == "turn/start" for method, _ in client.calls)
    turns = [args for method, args in owner.calls if method == "turn/start"]
    payload = service._read(launched[0])["payload"]
    assert len(turns) == 1 and turns[0]["clientUserMessageId"] == payload["client_message_id"]
    assert turns[0]["input"][0]["text"] == payload["selection"]["message"]
    service._worker(launched[0])
    assert len([method for method, _ in owner.calls if method == "turn/start"]) == 1


def test_missing_owner_preserves_request_without_restarting_competing_stdio(setup, monkeypatch):
    cfg, client, launched, root = setup
    original = client.call
    attempts = []
    def competing(method, params, **kwargs):
        if method == "thread/resume":
            attempts.append(method)
            raise SessionError("APP_WRITER_OWNED", "Official writer rejection",
                               delivery_stage=method, error_kind="official_writer_ownership", rpc_rejected=True)
        return original(method, params, **kwargs)
    monkeypatch.setattr(client, "call", competing)
    def unavailable(binding, thread_id):
        raise SessionError("APP_OWNER_UNAVAILABLE", "The configured official owner route is unavailable",
                           delivery_stage="owner/connect", error_kind="owner_endpoint_unavailable")
    _install_owner(monkeypatch, unavailable)
    class StopTest(BaseException):
        pass
    waits = []
    def stop_after_two(delay):
        state = service._read(root / "hello-1.state.json")
        assert state["state"] == "waiting_for_writer" and not state.get("turn_id")
        assert state["queue_reason"] == "APP_WRITER_OWNED"
        assert state["last_error_kind"] == "owner_endpoint_unavailable"
        assert state["observed_thread_status"] == "notLoaded"
        assert delay == service.OWNER_RETRY_DELAY
        waits.append(delay)
        if len(waits) == 2:
            raise StopTest()
    monkeypatch.setattr(service.time, "sleep", stop_after_two)
    service.send_message(cfg, message="hi", request_id="hello-1")
    with pytest.raises(StopTest):
        service._worker(launched[0])
    result = service.read_reply(cfg, request_id="hello-1")
    assert result["state"] == "waiting_for_writer"
    assert result["next_action"]["tool"] == "paper_codex_reply"
    assert attempts == ["thread/resume"]
    assert not any(method == "turn/start" for method, _ in client.calls)


def test_owner_permission_mismatch_waits_until_original_safe_profile_is_proven(setup, monkeypatch):
    cfg, client, launched, root = setup
    owner = FakeClient(cfg["codex_sessions"])
    owner.sandbox = "dangerFullAccess"
    original = client.call
    def competing(method, params, **kwargs):
        if method == "thread/resume":
            raise SessionError("APP_WRITER_OWNED", "Official writer rejection",
                               delivery_stage=method, error_kind="official_writer_ownership", rpc_rejected=True)
        return original(method, params, **kwargs)
    monkeypatch.setattr(client, "call", competing)
    original_owner = owner.call
    def owned(method, params, **kwargs):
        result = original_owner(method, params, **kwargs)
        if method == "thread/resume":
            assert set(params) == {"threadId", "excludeTurns"}
            result.update(model=service.MODEL, reasoningEffort=service.EFFORT)
        return result
    monkeypatch.setattr(owner, "call", owned)
    _install_owner(monkeypatch, lambda binding, thread_id: owner)
    def restore_profile(delay):
        state = service._read(root / "hello-1.state.json")
        assert state["state"] == "waiting_for_writer"
        assert state["owner_transport_status"] == "APP_OWNER_PROFILE_MISMATCH"
        assert not any(method == "turn/start" for method, _ in owner.calls)
        owner.sandbox = "readOnly"
    monkeypatch.setattr(service.time, "sleep", restore_profile)
    result = dispatch(setup)
    assert result["state"] == "completed"
    assert len([method for method, _ in owner.calls if method == "turn/start"]) == 1


def test_turn_start_connection_uncertainty_never_reenters_owner_or_retry(setup, monkeypatch):
    cfg, client, launched, root = setup
    original = client.call
    def disconnected(method, params, **kwargs):
        if method == "turn/start":
            raise SessionError("APP_WRITER_OWNED", "Unattributed error without explicit RPC rejection")
        return original(method, params, **kwargs)
    monkeypatch.setattr(client, "call", disconnected)
    _install_owner(monkeypatch, lambda *args: pytest.fail("An uncertain send cannot connect or retry"))
    result = dispatch(setup)
    assert result["state"] == "delivery_uncertain" and result["error_code"] == "APP_WRITER_OWNED"
    assert len(launched) == 1


def test_waiting_writer_abandoned_worker_recovers_only_same_request(setup, monkeypatch):
    cfg, client, launched, root = setup
    service.send_message(cfg, message="hi", request_id="hello-1")
    path = root / "hello-1.state.json"
    state = service._read(path)
    state.update(state="waiting_for_writer", queue_reason="APP_WRITER_OWNED")
    service._save(path, state)
    import os
    os.utime(path, (0, 0))
    result = service.read_reply(cfg, request_id="hello-1")
    assert result["dispatch_worker"] == "resume_required" and result["next_action"]["reuse_original_request"]
    resumed = service.send_message(cfg, message="hi", request_id="hello-1")
    assert len(launched) == 2
    assert resumed["state"] == "waiting_for_writer" and resumed["queue_reason"] == "APP_WRITER_OWNED"
    assert resumed["retry_after_seconds"] == service.OWNER_RETRY_DELAY
    with pytest.raises(SessionError) as fault:
        service.send_message(cfg, message="a different task", request_id="hello-1")
    assert fault.value.code == "REQUEST_CONFLICT"


def _desktop_owner_setup(setup, monkeypatch):
    cfg, client, launched, root = setup
    owner = FakeClient(cfg["codex_sessions"])
    original = client.call
    def competing(method, params, **kwargs):
        if method == "thread/resume":
            raise SessionError("APP_WRITER_OWNED", "Official writer rejection",
                               delivery_stage=method, error_kind="official_writer_ownership", rpc_rejected=True)
        return original(method, params, **kwargs)
    monkeypatch.setattr(client, "call", competing)
    original_owner = owner.call
    def owned(method, params, **kwargs):
        result = original_owner(method, params, **kwargs)
        if method == "thread/resume":
            result.update(model=service.MODEL, reasoningEffort=service.EFFORT)
        return result
    monkeypatch.setattr(owner, "call", owned)
    _install_owner(monkeypatch, lambda binding, thread_id: owner)
    return owner


def test_owner_turn_uses_exact_verified_sandbox_and_cwd_without_changing_approvals(setup, monkeypatch):
    cfg, client, launched, root = setup
    owner = _desktop_owner_setup(setup, monkeypatch)
    assert dispatch(setup)["state"] == "completed"
    turn = next(params for method, params in owner.calls if method == "turn/start")
    assert turn["sandboxPolicy"] == {"type": "readOnly"}
    assert turn["cwd"] == cfg["codex_sessions"]["cwd"]
    assert "approvalPolicy" not in turn
    resumed = next(params for method, params in owner.calls if method == "thread/resume")
    assert set(resumed) == {"threadId", "excludeTurns"}


def test_owner_network_enabled_profile_cannot_expand_read_only_grant(setup, monkeypatch):
    cfg, client, launched, root = setup
    owner = _desktop_owner_setup(setup, monkeypatch)
    original = owner.call
    def network_enabled(method, params, **kwargs):
        result = original(method, params, **kwargs)
        if method == "thread/resume":
            result["sandbox"]["networkAccess"] = True
        return result
    monkeypatch.setattr(owner, "call", network_enabled)
    class StopTest(BaseException):
        pass
    monkeypatch.setattr(service.time, "sleep", lambda _: (_ for _ in ()).throw(StopTest()))
    service.send_message(cfg, message="hi", request_id="hello-1")
    with pytest.raises(StopTest):
        service._worker(launched[0])
    state = service._read(root / "hello-1.state.json")
    assert state["state"] == "waiting_for_writer" and not state.get("turn_id")
    assert state["owner_transport_status"] == "APP_OWNER_PROFILE_MISMATCH"
    assert not any(method == "turn/start" for method, _ in owner.calls)


@pytest.mark.parametrize("owner_path", [False, True])
def test_writer_error_after_accepted_turn_never_returns_request_to_waiting(setup, monkeypatch, owner_path):
    cfg, client, launched, root = setup
    selected = _desktop_owner_setup(setup, monkeypatch) if owner_path else client
    original = selected.call
    def denied_read(method, params, **kwargs):
        if method == "thread/items/list":
            raise SessionError("APP_WRITER_OWNED", "Ownership rejected during reply observation",
                               delivery_stage=method, error_kind="official_writer_ownership", rpc_rejected=True)
        return original(method, params, **kwargs)
    monkeypatch.setattr(selected, "call", denied_read)
    service.send_message(cfg, message="hi", request_id="hello-1")
    service._worker(launched[0])
    state = service._read(root / "hello-1.state.json")
    assert state["state"] == "delivery_uncertain" and state["turn_id"] == "new"
    assert state["last_delivery_stage"] == "thread/items/list"
    assert len([method for method, _ in selected.calls if method == "turn/start"]) == 1
    service._worker(launched[0])
    assert len([method for method, _ in selected.calls if method == "turn/start"]) == 1


def test_late_unsent_update_cannot_erase_an_accepted_turn(setup):
    cfg, client, launched, root = setup
    service.send_message(cfg, message="hi", request_id="hello-1")
    path = root / "hello-1.state.json"
    previous = service._read(path)
    service._commit_state(path, previous, state="submitted", turn_id="accepted")
    state = service._commit_state(path, previous, state="waiting_for_writer", queue_reason="APP_WRITER_OWNED")
    assert state["state"] == "submitted" and state["turn_id"] == "accepted"


def test_owner_fast_retry_rechecks_registered_binary_before_connecting(setup, monkeypatch):
    cfg, client, launched, root = setup
    service.send_message(cfg, message="hi", request_id="hello-1")
    path = root / "hello-1.state.json"
    state = service._read(path)
    state.update(state="waiting_for_writer", queue_reason="APP_WRITER_OWNED",
                 writer_stdio_retry_at=service.time.time() + service.OWNER_RETRY_DELAY)
    service._save(path, state)
    checks = []
    def binary_changed(binding):
        checks.append(binding)
        raise SessionError("APP_BINARY_CHANGED", "The pinned executable changed")
    monkeypatch.setattr(service, "_check_program", binary_changed)
    _install_owner(monkeypatch, lambda *args: pytest.fail("Changed executable must not be started"))
    service._worker(launched[0])
    result = service.read_reply(cfg, request_id="hello-1")
    assert checks == [cfg["codex_sessions"]]
    assert result["state"] == "blocked" and result["error_code"] == "APP_BINARY_CHANGED"
    assert not client.calls


@pytest.mark.parametrize("status,expected", [
    ("APP_OWNER_UNAVAILABLE", "官方本地投递端点尚未连通"),
    ("APP_OWNER_PROFILE_MISMATCH", "桌面当前配置不满足原投递授权"),
])
def test_writer_wait_guidance_exposes_actual_recovery_condition(status, expected):
    result = service._public({"request_id": "r1", "state": "waiting_for_writer",
                              "owner_transport_status": status})
    assert expected in result["guidance"] and "同一 request_id" in result["guidance"]
    assert "桌面正常释放此会话" in result["guidance"]
    assert result["next_action"] == {"tool": "paper_codex_reply", "request_id": "r1"}


def _old_native_ack(setup):
    cfg, client, launched, root = setup
    service.send_message(cfg, message='hi', request_id='old-ack')
    path = root / 'old-ack.state.json'
    state = service._read(path)
    service._save(path, {**state, 'state':'platform_queued', 'delivery_transport':'desktop_queue',
                         'queued_submission_id':'old-native-ack', 'desktop_queue_status':'accepted'})
    return cfg, client, launched, root, path


def test_legacy_ack_read_reports_complete_current_scan_absence_and_can_recover_exact_turn(setup, monkeypatch):
    cfg, client, launched, root, path = _old_native_ack(setup)
    call = client.call
    def native_read(method, params, **kw):
        if method == 'thread/queue/list':return {'data':[],'nextCursor':None}
        return call(method, params, **kw)
    monkeypatch.setattr(client, 'call', native_read)
    result = service.read_reply(cfg, request_id='old-ack')
    assert result['state'] == 'platform_queued' and result['execution_status'] == 'unknown'
    assert result['desktop_queue_reconciliation']['status'] == 'not_visible'
    assert '均未匹配' in result['guidance'] and '原桌面 owner 队列未核实' in result['guidance']
    assert result['desktop_owner_receipt_confirmed'] is False
    assert result['next_action'] == {'tool':'paper_codex_reply','request_id':'old-ack'}
    payload = service._read(root / 'old-ack.request.json')['payload']
    client.turns = [{'id':'new','status':'completed','startedAt':service.time.time()}]
    client.items['new'].insert(0, {'type':'userMessage','id':'server-id','clientId':payload['client_message_id'],
                                'content':[{'type':'text','text':'hi'}]})
    completed = service.read_reply(cfg, request_id='old-ack')
    assert completed['state'] == 'completed' and completed['turn_id'] == 'new'
    assert completed['assistant_text'] == 'hello' and completed['desktop_queue_status'] == 'consumed'
    assert completed['desktop_queue_reconciliation']['status'] == 'consumed'
    assert len(launched) == 1
    assert not any(method in {'thread/queue/add','turn/start','thread/resume'} for method,_ in client.calls)


@pytest.mark.parametrize('code,status', [('APP_OWNER_UNAVAILABLE','owner_unavailable'), ('APP_CONNECTION_CLOSED','read_unavailable')])
def test_old_ack_host_read_failure_returns_original_receipt_without_resend(setup, monkeypatch, code, status):
    cfg, client, launched, root, path = _old_native_ack(setup)
    def unavailable(binding):raise SessionError(code, 'read unavailable')
    monkeypatch.setattr(service, '_client', unavailable)
    result = service.read_reply(cfg, request_id='old-ack')
    assert result['state'] == 'platform_queued' and result['desktop_queue_reconciliation']['status'] == status
    assert result['execution_status'] == 'unknown' and '不要重投' in result['guidance']
    assert result['next_action']['tool'] == 'paper_codex_reply' and len(launched) == 1
    assert result['queued_submission_id'] == 'old-native-ack' and not client.calls


def test_old_ack_partial_history_read_is_returned_as_incomplete_not_absent(setup, monkeypatch):
    cfg, client, launched, root, path = _old_native_ack(setup)
    call = client.call
    def partial(method, params, **kw):
        if method == 'thread/queue/list':return {'data':[]}
        if method == 'thread/items/list':raise SessionError('REPLY_INCOMPLETE','deferred body')
        return call(method, params, **kw)
    monkeypatch.setattr(client, 'call', partial)
    result = service.read_reply(cfg, request_id='old-ack')
    observation = result['desktop_queue_reconciliation']
    assert observation['status'] == 'scan_incomplete'
    assert observation['queue_scan_complete'] is True and observation['history_scan_complete'] is False
    assert '扫描未完成' in result['guidance'] and '均未匹配' not in result['guidance']


@pytest.mark.parametrize('cursor', ['', 0, [], 'repeated'])
def test_invalid_or_repeated_item_cursor_does_not_claim_complete_ack_history_scan(setup, monkeypatch, cursor):
    cfg, client, launched, root, path = _old_native_ack(setup)
    call = client.call
    def invalid(method, params, **kw):
        if method == 'thread/queue/list':return {'data':[]}
        if method == 'thread/items/list':return {'data':[], 'nextCursor':cursor}
        return call(method, params, **kw)
    monkeypatch.setattr(client, 'call', invalid)
    result = service.read_reply(cfg, request_id='old-ack')
    assert result['desktop_queue_reconciliation']['status'] == 'scan_incomplete'
    assert result['desktop_queue_reconciliation']['history_scan_complete'] is False
    assert result['next_action']['tool'] == 'paper_codex_reply'


def test_ack_never_exposes_an_old_resume_worker_action():
    result = service._public({'request_id':'r1','state':'platform_queued','queued_submission_id':'native',
                              'dispatch_worker':'resume_required'})
    assert result['next_action']['tool'] == 'paper_codex_reply'
    assert result['dispatch_worker'] != 'resume_required' and result['execution_status'] == 'unknown'
    assert '原桌面 owner 是否接收' in result['guidance']


def test_late_ack_scan_cannot_erase_a_concurrently_confirmed_turn(setup):
    cfg, client, launched, root, path = _old_native_ack(setup)
    previous = service._read(path)
    service._commit_state(path, previous, state='submitted',turn_id='confirmed',desktop_queue_status='consumed',
                          desktop_queue_reconciliation={'status':'consumed'})
    actual = service._commit_state(path, previous, state='platform_queued',desktop_queue_status='accepted_not_visible',
                                  desktop_queue_reconciliation={'status':'not_visible'})
    assert actual['state'] == 'submitted' and actual['turn_id'] == 'confirmed'
    assert actual['desktop_queue_status'] == 'consumed' and actual['desktop_queue_reconciliation']['status'] == 'consumed'


@pytest.mark.parametrize("previous_state,previous_reason,expected_state,expected_reason", [
    ("prepared", None, "prepared", None),
    ("queued", "LOCAL_REQUEST_LOCK", "queued", "LOCAL_REQUEST_LOCK"),
    ("blocked", None, "queued", "LEGACY_THREAD_BUSY"),
])
def test_unsent_worker_recovery_preserves_actual_evidence_without_inventing_activity(
        setup, previous_state, previous_reason, expected_state, expected_reason):
    import os
    cfg, client, launched, root = setup
    service.send_message(cfg, message="hi", request_id="hello-1")
    path = root / "hello-1.state.json"
    state = service._read(path)
    state.update(state=previous_state, queue_reason=previous_reason)
    if previous_state == "blocked":
        state["error_code"] = "THREAD_BUSY"
    service._save(path, state)
    os.utime(path, (0, 0))
    resumed = service.send_message(cfg, message="hi", request_id="hello-1")
    assert resumed["state"] == expected_state and resumed.get("queue_reason") == expected_reason
    assert "有活动轮次" not in resumed["guidance"]
    assert resumed["next_action"]["tool"] == "paper_codex_reply"
    assert not any(method == "turn/start" for method, _ in client.calls)
    assert len(launched) == 2
