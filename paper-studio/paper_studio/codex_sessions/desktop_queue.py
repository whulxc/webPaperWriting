"""Correlate one authorised Desktop submission through the public native queue.

The native client message ID is a correlation field, not an idempotency key.
Only a definitely unsubmitted local request may issue queue/add. Reconciliation
reads both queue entries and persisted user messages before deciding anything.
"""
from datetime import datetime, timezone
import math
import time

from paper_studio.codex_sessions.client import SessionError

TRANSPORT = "desktop_queue"
MODEL = "gpt-6.2-astra"
EFFORT = "max"
MAX_PAGES = 20
PAGE_SIZE = 50
HISTORY_SECONDS = 20
UNSENT_STATES = frozenset({"prepared", "queued", "waiting_for_writer"})
UNAVAILABLE_READ_ERRORS = frozenset({"APP_OWNER_UNAVAILABLE", "APP_CONNECTION_CLOSED", "APP_SERVER_UNAVAILABLE",
                                     "APP_HOST_UNAVAILABLE", "APP_REQUEST_UNCERTAIN", "APP_WRITER_OWNED"})
INCOMPLETE_READ_ERRORS = frozenset({"QUEUE_RECONCILE_INCOMPLETE", "REPLY_INCOMPLETE", "APP_DESKTOP_QUEUE_UNAVAILABLE",
                                    "APP_RPC_REJECTED", "THREAD_BUSY", "THREAD_STATE_UNAVAILABLE"})


def has_acknowledgement(state):
    """Legacy accepted tickets remain acknowledged even when no longer visible."""
    return bool(state.get("queued_submission_id") or state.get("state") == "platform_queued")


def _observation(status, *, queue_complete=False, history_complete=False, error_code=None):
    return {"status": status, "queue_scan_complete": queue_complete, "history_scan_complete": history_complete,
            "history_scope": "since_original_request_created_at", "error_code": error_code,
            "observation_scope": "current_official_client", "owner_queue_observed": False,
            "observed_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}


def record_read_failure(state, update, error, *, queue_complete=False, history_complete=False):
    """Annotate an old ACK without changing its delivery protection or allowing send."""
    if (state.get("turn_id") or not has_acknowledgement(state)
            or error.code not in UNAVAILABLE_READ_ERRORS | INCOMPLETE_READ_ERRORS):
        return False
    status = ("owner_unavailable" if error.code == "APP_OWNER_UNAVAILABLE" else
              "read_unavailable" if error.code in UNAVAILABLE_READ_ERRORS else "scan_incomplete")
    update(state="platform_queued", desktop_queue_status="accepted_" + status,
           desktop_queue_reconciliation=_observation(status, queue_complete=queue_complete,
                                                     history_complete=history_complete, error_code=error.code),
           queue_reason=None, retry_after_seconds=None)
    error.details["queue_reconciliation_recorded"] = True
    return True


def _error(code, message, **details):
    return SessionError(code, message, delivery_transport=TRANSPORT, **details)


def _target(payload):
    binding, selection = payload["binding"], payload["selection"]
    target = selection.get("thread_id")
    if (selection.get("new") or not isinstance(target, str) or not target
            or selection.get("project_id") != binding.get("project_id")):
        raise _error("PROJECT_DENIED", "Desktop queue delivery requires a selected existing project thread")
    if not isinstance(payload.get("client_message_id"), str) or not payload["client_message_id"]:
        raise _error("REQUEST_INVALID", "The original client message identity is required")
    return target


class _HistoryClient:
    """Bound a whole reconciliation pass, including the existing item reader."""
    def __init__(self, client):
        self.client = client
        self.deadline = time.monotonic() + HISTORY_SECONDS

    def call(self, method, params):
        remaining = self.deadline - time.monotonic()
        if remaining <= 0:
            raise _error("QUEUE_RECONCILE_INCOMPLETE", "The native history read reached its wall-time budget", delivery_stage=method)
        return self.client.call(method, params, timeout=min(20, remaining))


def _text_matches(content, message):
    return (isinstance(content, list) and len(content) == 1
            and isinstance(content[0], dict) and content[0].get("type") == "text"
            and content[0].get("text") == message
            and not content[0].get("text_elements") and not content[0].get("textElements"))


def _pages(client, method, params):
    cursor, seen = None, set()
    for _ in range(MAX_PAGES):
        request = {**params, "limit": PAGE_SIZE}
        if cursor is not None:
            request["cursor"] = cursor
        page = client.call(method, request)
        if not isinstance(page, dict) or not isinstance(page.get("data"), list):
            raise _error("APP_DESKTOP_QUEUE_UNAVAILABLE", "The native read page is unavailable", delivery_stage=method)
        yield page["data"]
        cursor = page.get("nextCursor")
        if cursor is None:
            return
        if not isinstance(cursor, str) or not cursor or cursor in seen:
            raise _error("QUEUE_RECONCILE_INCOMPLETE", "The native pagination cursor is invalid", delivery_stage=method)
        seen.add(cursor)
    raise _error("QUEUE_RECONCILE_INCOMPLETE", "The native history exceeds the bounded reconciliation window", delivery_stage=method)


def _created_at(state):
    try:
        value = datetime.fromisoformat(state["created_at"].replace("Z", "+00:00"))
        if value.tzinfo is None:
            raise ValueError
        return value.timestamp() - 1
    except (KeyError, AttributeError, TypeError, ValueError) as error:
        raise _error("QUEUE_RECONCILE_INCOMPLETE", "The original request needs its timezone-qualified creation time") from error


def _history_matches(client, payload, state):
    from paper_studio.codex_sessions.service import _turn_items

    target, earliest = _target(payload), _created_at(state)
    client = _HistoryClient(client)
    matches, seen_turns = [], set()
    params = {"threadId": target, "sortDirection": "desc", "itemsView": "notLoaded"}
    for turns in _pages(client, "thread/turns/list", params):
        for turn in turns:
            if not isinstance(turn, dict) or not isinstance(turn.get("id"), str) or turn["id"] in seen_turns:
                raise _error("QUEUE_RECONCILE_INCOMPLETE", "A history page repeats or omits a turn identity")
            seen_turns.add(turn["id"])
            for item in _turn_items(client, target, turn["id"]):
                if item.get("type") == "userMessage" and payload["client_message_id"] in {item.get("clientId"), item.get("id")}:
                    if not _text_matches(item.get("content"), payload["selection"]["message"]):
                        raise _error("REQUEST_CONFLICT", "The native client message identity has different content")
                    matches.append(turn["id"])
            started = turn.get("startedAt")
            if isinstance(started, (int, float)) and not isinstance(started, bool) and math.isfinite(started) and started < earliest:
                return matches
    return matches


def _queue_matches(client, payload):
    matches = []
    for entries in _pages(client, "thread/queue/list", {"threadId": _target(payload)}):
        for entry in entries:
            if not isinstance(entry, dict):
                raise _error("APP_DESKTOP_QUEUE_UNAVAILABLE", "A native queue entry is malformed")
            if entry.get("clientUserMessageId") == payload["client_message_id"]:
                if not isinstance(entry.get("id"), str) or not entry["id"] or not _text_matches(entry.get("input"), payload["selection"]["message"]):
                    raise _error("REQUEST_CONFLICT", "The queued identity does not match the original message")
                matches.append(entry)
    return matches


def reconcile(client, payload, state, update):
    """Read native queue/history only; return whether the original message was found.

    A correlated turn is handed to service.read_reply for its normal exact-turn
    final verification. Queue absence alone is never evidence of failed delivery.
    """
    _target(payload)
    if state.get("turn_id"):
        return True
    queue_complete = False
    try:
        _require_identity(client, payload, require_model=False)
        queued = _queue_matches(client, payload)
        queue_complete = True
        historical = _history_matches(client, payload, state)
    except SessionError as error:
        record_read_failure(state, update, error, queue_complete=queue_complete)
        raise
    if len(queued) > 1 or len(historical) > 1:
        raise _error("QUEUE_MESSAGE_DUPLICATE", "The original message identity has multiple native matches")
    if queued and state.get("queued_submission_id") not in {None, queued[0]["id"]}:
        raise _error("QUEUE_MESSAGE_DUPLICATE", "The recorded native queue identity changed")
    if historical:
        update(state="submitted", turn_id=historical[0], delivery_transport=TRANSPORT,
               desktop_queue_status="consumed", last_error_kind=None,
               desktop_queue_reconciliation=_observation("consumed", queue_complete=True, history_complete=True),
               queue_reason=None, retry_after_seconds=None, error_code=None)
        return True
    if queued:
        update(state="platform_queued", queued_submission_id=queued[0]["id"],
               desktop_queue_status="accepted", last_error_kind=None,
               desktop_queue_reconciliation=_observation("visible_in_queue", queue_complete=True, history_complete=True),
               delivery_transport=TRANSPORT, queue_reason="CURRENT_CLIENT_QUEUE_MATCH",
               retry_after_seconds=None, error_code=None)
        return True
    if has_acknowledgement(state):
        update(state="platform_queued", desktop_queue_status="accepted_not_visible",
               desktop_queue_reconciliation=_observation("not_visible", queue_complete=True, history_complete=True),
               queue_reason=None, retry_after_seconds=None)
    return False


def _require_identity(client, payload, *, require_model=True):
    from paper_studio.codex_sessions.service import _matches_thread, _thread_summaries

    binding, target = payload["binding"], _target(payload)
    rows = [row for row in _thread_summaries(client, binding) if row["thread_id"] == target]
    thread = client.call("thread/read", {"threadId": target, "includeTurns": False}).get("thread")
    if len(rows) != 1 or not isinstance(thread, dict) or thread.get("id") != target or not _matches_thread(binding, thread):
        raise _error("PROJECT_DENIED", "The native thread is not an active thread in the selected project")
    if thread.get("status", {}).get("type") not in {"active", "idle", "notLoaded"}:
        raise _error("APP_DESKTOP_QUEUE_UNAVAILABLE", "The native thread has no confirmed queue-compatible state")
    if require_model and (thread.get("model") != MODEL or thread.get("reasoningEffort") != EFFORT):
        raise _error("MODEL_UNAVAILABLE", "The native primary did not confirm the registered model and effort")
    return thread


def deliver(client, payload, state, update, check_authorization):
    """Queue once using the existing Desktop configuration and an external grant.

    check_authorization() must raise on revoked or changed local authorisation.
    This module never changes a profile, resumes a thread, or calls queue/start.
    The caller holds the original request and target locks throughout delivery,
    and decides whether its current grant covers the primary or another selected
    thread in this project. Native project and cwd checks apply to either.
    """
    check_authorization()
    target = _target(payload)
    if state.get("turn_id"):
        return True
    try:
        _require_identity(client, payload)
        if reconcile(client, payload, state, update):
            return True
    except SessionError as error:
        if error.code in {"PROJECT_DENIED", "MODEL_UNAVAILABLE", "REQUEST_CONFLICT", "QUEUE_MESSAGE_DUPLICATE", "QUEUE_RECONCILE_INCOMPLETE"}:
            raise
        raise _error("APP_DESKTOP_QUEUE_UNAVAILABLE", "Native Desktop queue discovery could not be completed",
                     original_error_code=error.code, delivery_stage=error.details.get("delivery_stage", "queue/preflight")) from error
    if state.get("state") not in UNSENT_STATES or state.get("queued_submission_id"):
        return False
    check_authorization()
    update(state="delivery_uncertain", delivery_transport=TRANSPORT,
           last_delivery_stage="thread/queue/add", error_code=None,
           queue_reason=None, retry_after_seconds=None)
    if state.get("turn_id") or state.get("state") != "delivery_uncertain":
        return True
    response = client.call("thread/queue/add", {
        "threadId": target, "clientUserMessageId": payload["client_message_id"],
        "input": [{"type": "text", "text": payload["selection"]["message"], "text_elements": []}],
    })
    entry = response.get("queuedSubmission") if isinstance(response, dict) else None
    if (not isinstance(entry, dict) or not isinstance(entry.get("id"), str) or not entry["id"]
            or entry.get("clientUserMessageId") != payload["client_message_id"]
            or not _text_matches(entry.get("input"), payload["selection"]["message"])):
        raise _error("APP_REQUEST_UNCERTAIN", "The native queue response did not confirm the original message identity")
    update(state="platform_queued", queued_submission_id=entry["id"],
           desktop_queue_status="accepted", last_error_kind=None,
           desktop_queue_reconciliation=_observation("acknowledged"),
           delivery_transport=TRANSPORT, queue_reason="NATIVE_QUEUE_INTERFACE_ACK",
           retry_after_seconds=None, error_code=None)
    return True
