"""Shared Chat writing guidance; configuration discovery, never task authorization."""

CHAT_WRITING_GUIDANCE = (
    "当前 Chat 直接主笔完成写作、整稿翻译和审阅，按本工程实际权限读取、编辑、构建并交付材料。"
    "仅在作者明确委托 Codex 或已有专项授权时，按该次授权范围派发；"
    "缺工具或中文配方只补具体缺项，已投请求沿原号回读，不重投。"
)

SERVER_WRITING_INSTRUCTIONS = (
    CHAT_WRITING_GUIDANCE +
    "未安装skill时也先读paper_project_context.writing_workflow及paper_capabilities。"
    "实际读→编辑→配方/依赖→构建/回读→Drive路线以当前准入、tool_guidance和工具完整schema为准。"
    "中文先核已有获准的当前或候选配方；不能按引擎名推断字体/CJK支持，无单独zh目标不等于必须另建配方。"
)

WORKFLOW_TOOLS = (
    'paper_read_files', 'paper_edit_files', 'paper_build_plan', 'paper_tex_build_submit',
    'paper_build_status', 'paper_build_artifact', 'paper_pdf_review',
    'paper_publish_to_drive', 'paper_copy_to_drive_desktop', 'paper_drive_verify',
)


def describe(cfg, tools=None):
    """Reuse admitted public summaries; no filesystem probes, paths or grants."""
    if tools is None:
        from paper_studio.capabilities import tool_capability
        tools = [tool_capability(cfg, name) for name in WORKFLOW_TOOLS]
    rows = {row['name']: row for row in tools}
    route = [{'tool': name, 'status': rows.get(name, {}).get('status', 'not_configured')}
             for name in WORKFLOW_TOOLS]
    plan = rows.get('paper_build_plan', {})
    chinese = {'plan_status': plan.get('status', 'not_configured'), 'verification': 'not_probed',
               'guidance': '先查已准许的当前或候选配方及实际依赖；无独立zh目标不等于不能中文或必须新登记。'
                           '不能按引擎名判中文能力，字体/CJK/Unicode须经实际计划、构建及候选页中文字回读核验。'}
    if plan.get('status') == 'available':
        chinese['explicit_zh_declared'] = any(target.get('language') == 'zh' for target in plan.get('targets', []))
    return {
        'schema': 'paper-studio.chat-writing-route.v1', 'default_writer': 'current_chat',
        'guidance': CHAT_WRITING_GUIDANCE,
        'delegation': {'requires': 'explicit_author_delegation_or_existing_scoped_authorization',
                       'scope': 'only_the_authorized_task', 'keyword_filter': False,
                       'already_sent': {'tool': 'paper_codex_reply', 'identity': 'original_request_id', 'resubmit': False}},
        'route': route, 'chinese_recipe': chinese,
        'tool_parameters': '使用tools/list实际schema的全部必填字段及现有tool_guidance，不套用简化参数模板。'
                           '编辑用native read_revision；构建用当前计划expected_revision及input_sha256。',
        'missing_item': '保留Chat主笔，只处理具体缺工具/配方/依赖项；只读范围不写入、不借Codex绕权限。',
        'delivery': '按review_delivery及本连接实际准入交付；也可用当前Chat确已连接且能接收实际字节的Drive工具。'
                    '缺交付能力只报该缺项，不据此转交整稿；沿原有权限核文件身份和审阅链接。',
        'mistaken_handoff': '已误发只查原request_id并说明真实状态，不重投、不建替代工单，不把ACK当完成。',
    }
