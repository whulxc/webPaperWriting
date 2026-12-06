"""Project-bound Codex conversation tools exposed by a writing Gateway."""
from __future__ import annotations

import re
from uuid import UUID

from paper_studio.security.policy import fail

NAMES = frozenset({"paper_codex_threads", "paper_codex_send", "paper_codex_reply"})
MODEL = "gpt-6.2-astra"
EFFORT = "max"


def contracts(base):
    thread = {"type": "string", "minLength": 36, "maxLength": 36}
    ticket = {"type": "string", "minLength": 1, "maxLength": 64}
    return [
        base("paper_codex_threads", "List this project’s registered primary and local threads. Available with idle or notLoaded describes observed turn activity. Delivery requires a writer. Use the original request receipt for its actual delivery state.", {}, readonly=True),
        base("paper_codex_send",
             "Only for explicit author delegation to Codex or an already authorized scoped engineering/experiment task. Current Chat writes, revises and translates manuscripts directly by default; a missing tool/recipe is only a specific gap, not authorization to transfer all writing. Do not classify authorization from message keywords. "
             "Send one authorized message to the registered primary with main=true, another selected thread_id, or an explicitly requested new thread. "
             "Use the current config_revision and one request_id. Model is gpt-6.2-astra at max. queued reports the current queue_reason. "
             "waiting_for_writer means the desktop route is pending. Report queue_reason, desktop_queue_status and any observed owner_transport_status. "
             "platform_queued preserves an official queue/add interface ACK; independent stdio ACK does not confirm receipt by the original desktop owner. Inspect desktop_queue_reconciliation scope and coverage; only a turn_id identifies execution. Follow paper_codex_reply without resubmitting. "
             "A configured host resumes definitely unsent work after login. For manual fallback reuse the original only when reply reports resume_required. "
             "On an explicit same-request execution, a registered project can renew an unsent ticket's desktop permission or a confirmed pre-turn profile refusal. Historical blocked/THREAD_BUSY requires an explicit same-request retry. For delivery_uncertain use reply only.",
             {"thread_id": thread, "new": {"type": "boolean"}, "main": {"type": "boolean"}, "message": {"type": "string", "minLength": 1, "maxLength": 12000},
              "request_id": ticket, "authorized": {"type": "boolean"}}, ["request_id", "message", "authorized"]),
        base("paper_codex_reply",
             "Read delivery status and same-turn assistant text for the original request_id. For queued, waiting_for_writer and platform_queued follow this request. "
             "Use last_delivery_stage, last_error_kind and owner_transport_status to explain a delivery delay. A thread may be idle while its App owns the writer. "
             "An old queue/add ACK is historical. Current-client queue/history absence, incomplete scans and unavailable owner reads are separate observations; none confirms the original owner queue or authorizes resend. "
             "Only a submitted turn_id confirms delivery. For delivery_uncertain reconcile the same request. Only an explicit resume_required/next_action=paper_codex_send permits recovery of an undelivered worker with the original request.",
             {"request_id": ticket}, ["request_id"], readonly=True),
    ]


def describe(cfg=None):
    from paper_studio.codex_sessions.service import primary_binding
    binding = (cfg or {}).get("codex_sessions") or {}
    return {"schema": "paper-studio.codex-sessions.v1", "model": MODEL, "thinking": EFFORT,
            "list": "paper_codex_threads", "send": "paper_codex_send", "reply": "paper_codex_reply",
            "allow_new": binding.get("allow_new", False),
            "desktop_queue_policy": ((cfg or {}).get("codex_desktop_queue") or {}).get(
                "policy", binding.get("desktop_queue", "explicit_single_request_permission")),
            "primary": primary_binding(binding),
            "writing_route": {"default_writer": "current_chat", "ordinary_writing_delegated_automatically": False,
                              "delegation_requires": "explicit_author_delegation_or_existing_scoped_authorization",
                              "missing_recipe": "only_the_specific_authorized_engineering_gap",
                              "mistaken_existing_request": "read_original_request_id_without_resending"},
            "delivery_states": {"queued": "background_waiting_for_same_thread_not_delivered",
                                "waiting_for_writer": "app_writer_owned_original_request_waiting_for_delivery",
                                "platform_queued": "official_queue_add_ack_original_desktop_owner_receipt_unverified",
                                "submitted": "turn_id_confirms_delivery_not_computation",
                                "delivery_uncertain": "reconcile_same_request_without_resubmission"},
            "desktop_queue_reconciliation": {
                "observation_scope": "current_official_client", "owner_queue_observed": False,
                "statuses": {"acknowledged": "queue_add_interface_ack_visibility_pending",
                             "visible_in_queue": "matched_current_client_visible_queue_not_owner_confirmation",
                             "not_visible": "complete_current_client_queue_and_request_time_history_scans_no_match_execution_unknown",
                             "scan_incomplete": "bounded_or_partial_read_execution_unknown",
                             "read_unavailable": "current_read_connection_unavailable_execution_unknown",
                             "owner_unavailable": "owner_read_endpoint_unavailable_execution_unknown",
                             "consumed": "original_client_identity_and_body_correlated_to_turn"}},
            "follow_up": {"tool": "paper_codex_reply", "identity": "same_request_id",
                          "busy_action": "wait_for_background_delivery",
                          "resume_only_if_reply": {"dispatch_worker": "resume_required",
                                                   "next_action.tool": "paper_codex_send",
                                                   "reuse": "original_authorization_request_id_body_and_target",
                                                   "delivered_turn_resubmission": False},
                          "historical_thread_busy_retry": "explicit_same_request_original_authorized_body_only",
                          "hard_gateway_failure_queueable": False},
            "catalog_recovery": {"tool": "paper_runtime_status", "arguments": {},
                                 "projects_field": "codex_tool_catalog.projects",
                                 "project_id": binding.get("project_id")},
            "guidance": ("当前 Chat 默认亲自写作、修改和整稿翻译，先看 writing_workflow 的实际读、编辑、配方、构建与Drive路线。"
                         "仅作者明确委托Codex或已有专项授权时派该项；缺配方只补具体缺项，已误发沿原号回读不重投。"
                         "用户说“让本工程的 Codex 帮我查一下”时，使用 main=true，旧接口传 primary.thread_id。新建会话需要用户明确指定。"
                         "遇到旧工具目录，先用 paper_runtime_status 从本工程的原连接重新发现并接续。"
                         "available 或 notLoaded 描述查到的会话状态。投递进度以原 request_id 的 paper_codex_reply 为准。"
                         "queued 时按 queue_reason 说明等待原因。waiting_for_writer 时核对桌面权限、模型和实际写入权回执，原请求尚未送达。"
                         "platform_queued 只保留本机官方 queue/add 接口 ACK；独立 stdio 的 ACK 不证明原桌面 owner 已收。按 desktop_queue_reconciliation 的读取范围与覆盖情况说明，完整扫描未匹配、扫描未完成和原 owner 不可达分别报告。只查原请求，不能据未知重投。取得 turn_id 后核对该轮，科研启动情况另核。"
                         "回执明确要求 resume_required 时，沿原请求恢复后台。用户明确要求继续执行旧票时，用原请求号、正文及目标补记本工程已登记的执行许可。历史 blocked/THREAD_BUSY 需明确同号重试。"
                         "delivery_uncertain 只核原轮次。读取同轮 final 后将真实正文带回。")}


def dispatch(cfg, name, args):
    from paper_studio.codex_sessions.client import SessionError
    try:
        return _call(cfg, name, args)
    except SessionError as exc:
        fail(exc.code, str(exc))


def _call(cfg, name, args):
    from paper_studio.codex_sessions import service
    if not cfg.get("codex_sessions"):
        fail("CODEX_SESSIONS_UNBOUND", "This project has no registered Codex session connection")
    if name == "paper_codex_threads":
        return service.list_threads(cfg)
    ticket = args.get("request_id")
    if not isinstance(ticket, str) or re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", ticket) is None:
        fail("INVALID_ARGUMENT", "Use a stable request id of up to 64 alphanumeric, hyphen or underscore characters")
    if name == "paper_codex_reply":
        return service.read_reply(cfg, request_id=ticket)
    if name != "paper_codex_send" or args.get("authorized") is not True:
        fail("AUTHORIZATION_REQUIRED", "The user must explicitly authorize a visible message to the selected local task")
    new = args.get("new", False)
    main = args.get("main", False)
    target = args.get("thread_id")
    if type(new) is not bool or type(main) is not bool or int(new) + int(main) + int(target is not None) != 1:
        fail("INVALID_ARGUMENT", "Select main=true, an exact existing thread id, or an explicitly requested new Codex task")
    if target is not None:
        try:
            if str(UUID(target)) != target:
                raise ValueError
        except (ValueError, AttributeError, TypeError):
            fail("INVALID_ARGUMENT", "Select the exact thread id returned by this project's session listing")
    message = args["message"]
    if not message.strip() or "\x00" in message or len(message.encode("utf-8")) > 24000:
        fail("INVALID_ARGUMENT", "A bounded nonempty Codex message is required")
    options = {"main": True} if main else {}
    return service.send_message(cfg, thread_id=target, new=new, message=message, request_id=ticket, **options)
