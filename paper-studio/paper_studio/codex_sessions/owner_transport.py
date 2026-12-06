"""Optional transport to the official, already-running local Codex App server."""
from contextlib import contextmanager

from paper_studio.codex_sessions.client import RpcClient, SessionError


def _require_loaded(client, thread_id):
    cursor = None
    seen = set()
    for _ in range(32):
        params = {"limit": 100}
        if cursor is not None:
            params["cursor"] = cursor
        page = client.call("thread/loaded/list", params)
        if not isinstance(page, dict) or not isinstance(page.get("data"), list):
            break
        if thread_id in page["data"]:
            return
        cursor = page.get("nextCursor")
        if not isinstance(cursor, str) or not cursor or cursor in seen:
            break
        seen.add(cursor)
    raise SessionError("APP_OWNER_UNAVAILABLE", "The official local control endpoint has not confirmed the selected loaded thread")


@contextmanager
def connect_owner(binding, thread_id):
    """Use the registered binary's default control endpoint without starting a daemon.

    RpcClient verifies the initialized platform and Codex home. Only discovery
    errors are translated here. Errors after yielding may describe a submitted
    turn and must retain their original delivery semantics.
    """
    client = None
    try:
        client = RpcClient(binding, owner_proxy=True)
        _require_loaded(client, thread_id)
    except (OSError, SessionError) as error:
        if client is not None:
            client.close()
        if isinstance(error, SessionError) and error.code not in {
            "APP_CONNECTION_CLOSED", "APP_REQUEST_UNCERTAIN", "APP_RPC_REJECTED",
            "APP_SERVER_UNAVAILABLE", "APP_OWNER_UNAVAILABLE",
        }:
            raise
        raise SessionError("APP_OWNER_UNAVAILABLE", "The registered local App server could not confirm an owner transport") from error
    try:
        yield client
    finally:
        client.close()
