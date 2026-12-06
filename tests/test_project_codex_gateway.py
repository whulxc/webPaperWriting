"""Codex messages are visible actions bound to the selected project and revision."""
from unittest.mock import Mock

import pytest

from paper_studio.capabilities import admitted_tool_names, visible_tools
from paper_studio.codex_sessions import service
from paper_studio.codex_sessions.client import SessionError
from paper_studio.contracts import BY_NAME
from paper_studio.gateway.codex_sessions import NAMES, describe
from paper_studio.gateway.main import Gateway
from paper_studio.security.policy import StudioError

THREAD = "c01b70e8-348b-424b-ae1e-79df50e521ae"


@pytest.fixture
def gateway(tmp_path, monkeypatch):
    root = tmp_path / "project"
    root.mkdir()
    cfg = {"project_id":"study", "project_root":str(root), "state_root":str(tmp_path / "state"),
           "artifact_root":str(tmp_path / "artifact"), "_config_revision":"a"*64,
           "admission_profile":"paper-editor.v4", "codex_sessions":{"project_id":"study"},
           "admitted_tools":sorted(NAMES), "writable_roots":[], "readonly_roots":[]}
    g = Gateway(None)
    monkeypatch.setattr(g, "cfg", lambda: cfg)
    return g, cfg


def args(**overrides):
    return {"project_id":"study", "thread_id":THREAD, "request_id":"hello-once", "message":"hi",
            "authorized":True, "expected_config_revision":"a"*64, **overrides}


def test_catalog_and_message_risk_match_real_side_effects(gateway):
    _, cfg = gateway
    assert NAMES <= visible_tools(cfg) and NAMES <= admitted_tool_names(cfg)
    assert not NAMES.intersection(visible_tools({k:v for k,v in cfg.items() if k != "codex_sessions"}))
    assert not NAMES.intersection(admitted_tool_names(dict(cfg, admitted_tools=[])))
    send = BY_NAME["paper_codex_send"]
    assert send["annotations"]["readOnlyHint"] is False and send["annotations"]["openWorldHint"] is True
    assert "expected_config_revision" in send["inputSchema"]["required"]
    for name in NAMES - {"paper_codex_send"}:
        assert BY_NAME[name]["annotations"]["readOnlyHint"] is True


def test_gateway_roundtrip_uses_exact_named_thread_and_receipt(gateway, monkeypatch):
    g, cfg = gateway
    listing = Mock(return_value={"threads":[{"thread_id":THREAD, "title":"project main"}]})
    send = Mock(return_value={"state":"submitted", "turn_id":"unique-turn"})
    reply = Mock(return_value={"turn_id":"unique-turn", "assistant_text":"actual reply"})
    for name, mock in (("list_threads",listing),("send_message",send),("read_reply",reply)):
        monkeypatch.setattr(service,name,mock)
    assert g.call("paper_codex_threads", {"project_id":"study"})["threads"][0]["thread_id"] == THREAD
    assert g.call("paper_codex_send", args())["state"] == "submitted"
    send.assert_called_once_with(cfg, thread_id=THREAD, new=False, message="hi", request_id="hello-once")
    value = g.call("paper_codex_reply", {"project_id":"study", "request_id":"hello-once"})
    reply.assert_called_once_with(cfg, request_id="hello-once")
    assert value["assistant_text"] == "actual reply"


def test_described_ack_is_independent_interface_confirmation_not_owner_delivery(gateway):
    _, cfg = gateway
    value = describe(cfg)
    assert value['delivery_states']['platform_queued'] == 'official_queue_add_ack_original_desktop_owner_receipt_unverified'
    observations = value['desktop_queue_reconciliation']
    assert observations['observation_scope'] == 'current_official_client' and observations['owner_queue_observed'] is False
    assert {'not_visible','scan_incomplete','read_unavailable','owner_unavailable','consumed'} <= observations['statuses'].keys()
    assert '独立 stdio 的 ACK 不证明原桌面 owner 已收' in value['guidance']


@pytest.mark.parametrize("changes,code", [
    ({"authorized":False},"AUTHORIZATION_REQUIRED"), ({"project_id":"sibling"},"PROJECT_DENIED"),
    ({"expected_config_revision":"b"*64},"CONFIG_CHANGED"), ({"new":True},"INVALID_ARGUMENT"),
    ({"thread_id":"00000000-0000-0000-0000-00000000000Z"},"INVALID_ARGUMENT"),
    ({"request_id":"invalid / id"},"INVALID_ARGUMENT"), ({"message":" "},"INVALID_ARGUMENT"),
])
def test_bad_send_never_reaches_host(gateway, monkeypatch, changes, code):
    g, _ = gateway
    send = Mock()
    monkeypatch.setattr(service,"send_message", send)
    with pytest.raises(StudioError) as fault:
        g.call("paper_codex_send", args(**changes))
    assert fault.value.code == code
    send.assert_not_called()


def test_target_host_failure_remains_a_structured_tool_error(gateway, monkeypatch):
    g, _ = gateway
    monkeypatch.setattr(service,"send_message",Mock(side_effect=SessionError("THREAD_BUSY","Thread is active")))
    with pytest.raises(StudioError) as fault:
        g.call("paper_codex_send", args())
    assert fault.value.code == "THREAD_BUSY"


def test_primary_selection_is_discoverable_to_new_and_old_tool_schemas(gateway, monkeypatch):
    g, cfg = gateway
    cfg["codex_sessions"]["default_thread_id"] = THREAD
    primary = describe(cfg)["primary"]
    assert primary["thread_id"] == THREAD and primary["state"] == "configured"
    assert "main" in BY_NAME["paper_codex_send"]["inputSchema"]["properties"]
    send = Mock(return_value={"state":"prepared", "thread_id":THREAD})
    monkeypatch.setattr(service,"send_message",send)
    call = args(main=True)
    del call["thread_id"]
    g.call("paper_codex_send",call)
    send.assert_called_once_with(cfg,thread_id=None,new=False,main=True,message="hi",request_id="hello-once")


@pytest.mark.parametrize("changes,code", [({"main":True},"INVALID_ARGUMENT"), ({"new":True,"main":True},"INVALID_ARGUMENT"),
                                        ({"main":"true"},"SCHEMA_INVALID"), ({"new":"false"},"SCHEMA_INVALID")])
def test_conflicting_or_nonstrict_primary_selectors_never_reach_host(gateway, monkeypatch, changes, code):
    g, _ = gateway
    send = Mock()
    monkeypatch.setattr(service,"send_message",send)
    with pytest.raises(StudioError) as fault:
        g.call("paper_codex_send",args(**changes))
    assert fault.value.code == code
    send.assert_not_called()
