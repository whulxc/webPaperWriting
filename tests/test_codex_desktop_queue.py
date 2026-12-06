"""A native queue acknowledgement never permits a duplicate Desktop submission."""
from copy import deepcopy
from datetime import datetime

import pytest

from paper_studio.codex_sessions import desktop_queue as queue
from paper_studio.codex_sessions.client import SessionError

TARGET = "11111111-1111-4111-8111-111111111111"
CREATED = "2026-12-05T02:33:02-08:00"
STARTED = datetime.fromisoformat(CREATED).timestamp()


class NativeClient:
    def __init__(self):
        self.thread = {"id": TARGET, "cwd": r"C:\study", "projectId": "project", "status": {"type": "notLoaded"}, "model": queue.MODEL, "reasoningEffort": queue.EFFORT}
        self.queue = []
        self.turns = []
        self.items = {}
        self.calls = []
        self.add_error = None
        self.malformed_ack = False
        self.before_add = None

    def call(self, method, params, timeout=20):
        self.calls.append((method, deepcopy(params)))
        if method == "thread/list":
            return {"data": [self.thread]}
        if method == "thread/read":
            return {"thread": self.thread}
        if method == "thread/queue/list":
            return {"data": deepcopy(self.queue)}
        if method == "thread/turns/list":
            start = int(params.get("cursor", 0))
            stop = start + params["limit"]
            return {"data": deepcopy(self.turns[start:stop]), "nextCursor": str(stop) if stop < len(self.turns) else None}
        if method == "thread/items/list":
            return {"data": [{"turnId": params["turnId"], "item": item} for item in self.items.get(params["turnId"], [])]}
        if method == "thread/queue/add":
            if self.before_add:
                self.before_add()
            if self.add_error:
                raise self.add_error
            entry = {"id": "native-1", "clientUserMessageId": params["clientUserMessageId"], "input": params["input"]}
            self.queue.append(entry)
            return {"queuedSubmission": {**entry, "id": None} if self.malformed_ack else entry}
        raise AssertionError("Unexpected native operation: " + method)


@pytest.fixture
def setup():
    payload = {"binding": {"project_id": "study", "cwd": r"C:\study", "app_project_id": "project", "default_thread_id": TARGET},
               "selection": {"project_id": "study", "thread_id": TARGET, "new": False, "message": "original request"},
               "client_message_id": "stable-client-id"}
    state = {"state": "prepared", "created_at": CREATED}
    changes = []

    def update(**values):
        changes.append(deepcopy(values))
        state.update(values)

    return NativeClient(), payload, state, update, changes


def entry(payload, identity="native-1"):
    return {"id": identity, "clientUserMessageId": payload["client_message_id"], "input": [{"type": "text", "text": payload["selection"]["message"]}]}


def add_count(client):
    return sum(method == "thread/queue/add" for method, _ in client.calls)


def historical(client, payload, turn="accepted", message=None, client_field="clientId"):
    client.turns.append({"id": turn, "status": "completed", "startedAt": STARTED + 1})
    client.items[turn] = [{"id": "server-item", "type": "userMessage", client_field: payload["client_message_id"], "content": [{"type": "text", "text": message if message is not None else payload["selection"]["message"]}]}]


def test_queue_once_with_original_identity_and_no_permission_mutation(setup):
    client, payload, state, update, changes = setup
    client.before_add = lambda: state["state"] == "delivery_uncertain" or pytest.fail("Missing durable intent")
    queue.deliver(client, payload, state, update, lambda: None)
    queue.deliver(client, payload, state, update, lambda: None)
    assert add_count(client) == 1
    assert state["state"] == "platform_queued" and state["queued_submission_id"] == "native-1"
    assert "turn_id" not in state and state["delivery_transport"] == "desktop_queue"
    args = next(params for method, params in client.calls if method == "thread/queue/add")
    assert set(args) == {"threadId", "clientUserMessageId", "input"}
    assert not any(method in {"thread/resume", "thread/queue/start", "thread/settings/update", "turn/start"} for method, _ in client.calls)


@pytest.mark.parametrize("error", [SessionError("APP_REQUEST_UNCERTAIN", "lost response"), SessionError("APP_CONNECTION_CLOSED", "closed")])
def test_lost_native_ack_never_retries_add(setup, error):
    client, payload, state, update, changes = setup
    client.add_error = error
    with pytest.raises(SessionError):
        queue.deliver(client, payload, state, update, lambda: None)
    assert state["state"] == "delivery_uncertain"
    assert queue.deliver(client, payload, state, update, lambda: None) is False
    assert add_count(client) == 1


def test_uncertain_ack_can_be_reconciled_without_resending(setup):
    client, payload, state, update, changes = setup
    state.update(state="delivery_uncertain", delivery_transport="desktop_queue")
    client.queue = [entry(payload)]
    assert queue.deliver(client, payload, state, update, lambda: None)
    assert state["state"] == "platform_queued" and add_count(client) == 0


def test_existing_consumed_message_is_correlated_to_its_actual_turn(setup):
    client, payload, state, update, changes = setup
    historical(client, payload)
    assert queue.deliver(client, payload, state, update, lambda: None)
    assert state["state"] == "submitted" and state["turn_id"] == "accepted"
    assert add_count(client) == 0


def test_history_reconciliation_works_beyond_recent_ten_and_one_page(setup):
    client, payload, state, update, changes = setup
    client.turns = [{"id": f"later-{i}", "status": "completed", "startedAt": STARTED + 1000 - i} for i in range(52)]
    historical(client, payload)
    state.update(state="delivery_uncertain")
    assert queue.reconcile(client, payload, state, update)
    assert state["turn_id"] == "accepted" and add_count(client) == 0
    assert len([method for method, _ in client.calls if method == "thread/turns/list"]) == 2


@pytest.mark.parametrize("native_part", ["queue", "history"])
def test_same_identity_different_body_is_rejected(setup, native_part):
    client, payload, state, update, changes = setup
    if native_part == "queue":
        client.queue = [entry(payload)]
        client.queue[0]["input"][0]["text"] = "different"
    else:
        historical(client, payload, message="different")
    with pytest.raises(SessionError) as error:
        queue.deliver(client, payload, state, update, lambda: None)
    assert error.value.code == "REQUEST_CONFLICT" and add_count(client) == 0


@pytest.mark.parametrize("native_part", ["queue", "history"])
def test_duplicate_native_matches_never_add_another_message(setup, native_part):
    client, payload, state, update, changes = setup
    if native_part == "queue":
        client.queue = [entry(payload, "native-1"), entry(payload, "native-2")]
    else:
        historical(client, payload, turn="one")
        historical(client, payload, turn="two")
    with pytest.raises(SessionError) as error:
        queue.deliver(client, payload, state, update, lambda: None)
    assert error.value.code == "QUEUE_MESSAGE_DUPLICATE" and add_count(client) == 0


@pytest.mark.parametrize("field,value", [("model", "gpt-6.2"), ("model", None), ("reasoningEffort", None), ("reasoningEffort", "high")])
def test_model_alias_or_missing_effort_preserves_unsent_state(setup, field, value):
    client, payload, state, update, changes = setup
    client.thread[field] = value
    with pytest.raises(SessionError) as error:
        queue.deliver(client, payload, state, update, lambda: None)
    assert error.value.code == "MODEL_UNAVAILABLE" and state["state"] == "prepared" and add_count(client) == 0


@pytest.mark.parametrize("scope", ["cwd", "thread", "project", "selection_project"])
def test_wrong_target_or_project_is_rejected(setup, scope):
    client, payload, state, update, changes = setup
    if scope == "cwd":
        client.thread["cwd"] = r"C:\other"
    elif scope == "thread":
        client.thread["id"] = "another"
    elif scope == "project":
        client.thread["projectId"] = "another"
    else:
        payload["selection"]["project_id"] = "another"
    with pytest.raises(SessionError) as error:
        queue.deliver(client, payload, state, update, lambda: None)
    assert error.value.code == "PROJECT_DENIED" and add_count(client) == 0


def test_authorization_is_rechecked_immediately_before_native_add(setup):
    client, payload, state, update, changes = setup
    checks = []

    def authorize():
        checks.append(True)
        if len(checks) == 2:
            raise SessionError("PROJECT_BINDING_CHANGED", "revoked")

    with pytest.raises(SessionError) as error:
        queue.deliver(client, payload, state, update, authorize)
    assert error.value.code == "PROJECT_BINDING_CHANGED" and state["state"] == "prepared" and add_count(client) == 0


def test_bad_ack_is_uncertain_and_cannot_be_replayed(setup):
    client, payload, state, update, changes = setup
    client.malformed_ack = True
    with pytest.raises(SessionError) as error:
        queue.deliver(client, payload, state, update, lambda: None)
    assert error.value.code == "APP_REQUEST_UNCERTAIN" and state["state"] == "delivery_uncertain"
    queue.deliver(client, payload, state, update, lambda: None)
    assert add_count(client) == 1 and state["state"] == "platform_queued"


def test_missing_original_time_blocks_history_and_submission(setup):
    client, payload, state, update, changes = setup
    state.pop("created_at")
    with pytest.raises(SessionError) as error:
        queue.deliver(client, payload, state, update, lambda: None)
    assert error.value.code == "QUEUE_RECONCILE_INCOMPLETE" and add_count(client) == 0


def test_exhausted_history_budget_preserves_original_state(setup, monkeypatch):
    client, payload, state, update, changes = setup
    monkeypatch.setattr(queue, "MAX_PAGES", 1)
    client.turns = [{"id": str(i), "status": "completed", "startedAt": STARTED + 1} for i in range(51)]
    with pytest.raises(SessionError) as error:
        queue.deliver(client, payload, state, update, lambda: None)
    assert error.value.code == "QUEUE_RECONCILE_INCOMPLETE" and state["state"] == "prepared" and add_count(client) == 0


def test_desktop_queue_discovery_failure_is_definitely_before_submission(setup, monkeypatch):
    client, payload, state, update, changes = setup
    original = client.call

    def call(method, params, timeout=20):
        if method == "thread/queue/list":
            raise SessionError("APP_RPC_REJECTED", "method unavailable")
        return original(method, params)

    monkeypatch.setattr(client, "call", call)
    with pytest.raises(SessionError) as error:
        queue.deliver(client, payload, state, update, lambda: None)
    assert error.value.code == "APP_DESKTOP_QUEUE_UNAVAILABLE" and state["state"] == "prepared" and add_count(client) == 0


def test_history_match_using_older_message_item_id_is_supported(setup):
    client, payload, state, update, changes = setup
    historical(client, payload, client_field="id")
    assert queue.reconcile(client, payload, state, update)
    assert state["turn_id"] == "accepted"


def test_correlated_turn_is_never_downgraded_or_requeued(setup):
    client, payload, state, update, changes = setup
    state.update(state="submitted", turn_id="accepted")
    assert queue.deliver(client, payload, state, update, lambda: None)
    assert client.calls == [] and changes == []


def test_explicit_other_existing_thread_in_same_project_is_supported(setup):
    client, payload, state, update, changes = setup
    payload["binding"]["default_thread_id"] = "different-primary"
    assert queue.deliver(client, payload, state, update, lambda: None)
    assert add_count(client) == 1 and state["state"] == "platform_queued"


def test_unknown_native_thread_status_does_not_enqueue(setup):
    client, payload, state, update, changes = setup
    client.thread["status"] = {"type": "systemError"}
    with pytest.raises(SessionError) as error:
        queue.deliver(client, payload, state, update, lambda: None)
    assert error.value.code == "APP_DESKTOP_QUEUE_UNAVAILABLE" and add_count(client) == 0


def test_history_wall_time_budget_preserves_unsent_state(setup, monkeypatch):
    client, payload, state, update, changes = setup
    monkeypatch.setattr(queue, "HISTORY_SECONDS", -1)
    with pytest.raises(SessionError) as error:
        queue.deliver(client, payload, state, update, lambda: None)
    assert error.value.code == "QUEUE_RECONCILE_INCOMPLETE" and state["state"] == "prepared" and add_count(client) == 0


def test_reconciliation_denies_thread_moved_to_another_project(setup):
    client, payload, state, update, changes = setup
    client.thread["projectId"] = "another"
    historical(client, payload)
    with pytest.raises(SessionError) as error:
        queue.reconcile(client, payload, state, update)
    assert error.value.code == "PROJECT_DENIED"
    assert not any(method in {"thread/queue/list", "thread/items/list"} for method, _ in client.calls)


def test_reconciliation_can_read_original_message_after_model_changes(setup):
    client, payload, state, update, changes = setup
    client.thread["model"] = "a-later-user-choice"
    historical(client, payload)
    assert queue.reconcile(client, payload, state, update)
    assert state["turn_id"] == "accepted" and add_count(client) == 0


def test_time_boundary_avoids_reading_all_older_turns_in_the_same_page(setup):
    client, payload, state, update, changes = setup
    client.turns = [{"id": str(i), "status": "completed", "startedAt": STARTED - 10 - i} for i in range(18)]
    assert not queue.reconcile(client, payload, state, update)
    assert len([method for method, _ in client.calls if method == "thread/items/list"]) == 1


def test_first_independent_ack_records_interface_only_and_unknown_visibility(setup):
    from paper_studio.codex_sessions.service import _public
    client, payload, state, update, _ = setup
    state['request_id'] = 'original'
    queue.deliver(client, payload, state, update, lambda: None)
    result = _public(state)
    observation = result['desktop_queue_reconciliation']
    assert observation['status'] == 'acknowledged'
    assert observation['observation_scope'] == 'current_official_client'
    assert observation['owner_queue_observed'] is False
    assert observation['queue_scan_complete'] is observation['history_scan_complete'] is False
    assert result['queue_add_acknowledged'] is True
    assert result['desktop_owner_receipt_confirmed'] is False
    assert result['execution_status'] == 'unknown'
    assert result['queue_reason'] == 'NATIVE_QUEUE_INTERFACE_ACK'
    assert 'queue/add 接口已返回 ACK' in result['guidance']
    assert '原桌面 owner 是否接收' in result['guidance']
    assert result['next_action'] == {'tool': 'paper_codex_reply', 'request_id': 'original'}


def test_old_ack_absent_from_complete_visible_scans_is_unknown_and_never_readded(setup):
    client, payload, state, update, _ = setup
    state.update(state='platform_queued', queued_submission_id='old-native', delivery_transport=queue.TRANSPORT)
    assert queue.reconcile(client, payload, state, update) is False
    assert state['state'] == 'platform_queued' and state['queued_submission_id'] == 'old-native'
    observation = state['desktop_queue_reconciliation']
    assert observation['status'] == 'not_visible'
    assert observation['queue_scan_complete'] is observation['history_scan_complete'] is True
    assert observation['owner_queue_observed'] is False
    assert queue.deliver(client, payload, state, update, lambda: None) is False
    assert add_count(client) == 0


def test_old_ack_current_visible_queue_is_a_different_observation_from_owner_receipt(setup):
    client, payload, state, update, _ = setup
    state.update(state='platform_queued', queued_submission_id='native-1')
    client.queue = [entry(payload)]
    assert queue.reconcile(client, payload, state, update)
    assert state['desktop_queue_reconciliation']['status'] == 'visible_in_queue'
    assert state['desktop_queue_reconciliation']['owner_queue_observed'] is False
    assert state['queue_reason'] == 'CURRENT_CLIENT_QUEUE_MATCH'
    assert add_count(client) == 0


@pytest.mark.parametrize('method', ['thread/queue/list', 'thread/turns/list'])
def test_old_ack_incomplete_scan_is_not_reported_as_complete_absence(setup, monkeypatch, method):
    client, payload, state, update, _ = setup
    state.update(state='platform_queued', queued_submission_id='native-1')
    call = client.call
    def incomplete(operation, params, **kw):
        if operation == method:
            raise SessionError('QUEUE_RECONCILE_INCOMPLETE', 'bounded scan')
        return call(operation, params, **kw)
    monkeypatch.setattr(client, 'call', incomplete)
    with pytest.raises(SessionError):
        queue.reconcile(client, payload, state, update)
    observation = state['desktop_queue_reconciliation']
    assert observation['status'] == 'scan_incomplete'
    assert observation['queue_scan_complete'] is (method != 'thread/queue/list')
    assert observation['history_scan_complete'] is False
    assert state['queued_submission_id'] == 'native-1' and add_count(client) == 0


@pytest.mark.parametrize('code,status', [('APP_OWNER_UNAVAILABLE','owner_unavailable'), ('APP_CONNECTION_CLOSED','read_unavailable')])
def test_failed_reads_distinguish_owner_unavailable_from_current_client_loss(setup, code, status):
    _, _, state, update, _ = setup
    state.update(state='platform_queued', queued_submission_id='native-1')
    error = SessionError(code, 'unavailable')
    assert queue.record_read_failure(state, update, error)
    assert state['desktop_queue_reconciliation']['status'] == status
    assert state['desktop_queue_reconciliation']['owner_queue_observed'] is False
    assert state['state'] == 'platform_queued' and state['queued_submission_id'] == 'native-1'


def test_old_ack_can_later_be_consumed_without_resubmitting(setup):
    client, payload, state, update, _ = setup
    state.update(state='platform_queued', queued_submission_id='native-1')
    assert queue.reconcile(client, payload, state, update) is False
    historical(client, payload, client_field='clientId')
    assert queue.reconcile(client, payload, state, update)
    assert state['turn_id'] == 'accepted' and state['desktop_queue_status'] == 'consumed'
    assert state['desktop_queue_reconciliation']['status'] == 'consumed' and add_count(client) == 0
