"""Static and simulation checks for the webPaperWriting full-paper workflow."""

from pathlib import Path
import re

SOURCE = Path(__file__).resolve().parents[1] / "skills" / "paper-editor"
REQUIRED_STAGES = [
    "PROJECT_VERIFY",
    "RESEARCH_PREFLIGHT",
    "EVIDENCE_AUDIT",
    "STORY_BLUEPRINT",
    "FIGURE_STORYBOARD",
    "PARAGRAPH_SENTENCE_PLAN",
    "MANUSCRIPT_WRITING",
    "SCIENTIFIC_AND_VISUAL_REVIEW",
    "TEX_BUILD",
    "DRIVE_REVIEW_AND_VERSION_DELIVERY",
]


def text(name):
    return (SOURCE / name).read_text(encoding="utf-8")


def test_full_workflow_and_modes_are_explicit():
    spec = text("references/full-workflow.md")
    modes = text("references/task-modes.md")
    for stage in REQUIRED_STAGES:
        assert stage in spec
    assert "### REVISION" in spec
    assert "### REBUILD" in spec
    assert "REVISION（全文修订）" in modes
    assert "REBUILD（原始材料重构）" in modes
    assert "不默认继承旧稿章节" in spec
    assert "不替代项目的 PROJECT_STATE.json" in spec


def test_research_preflight_and_writing_brief_have_required_boundaries():
    preflight = text("references/research-preflight.md")
    brief = text("references/writing-brief-template.md")
    for role in ["Scientific Story Reference", "Experimental Narrative Reference", "Scientific Figure Reference"]:
        assert role in preflight and role in brief
    for marker in ["metadata_only", "abstract_only", "full_text_partial", "figure_reviewed"]:
        assert marker in preflight
    for marker in ["project_id:", "mode: REVISION | REBUILD", "Figure–Claim–Results", "owner_decision_points"]:
        assert marker in brief
    assert "不复制原始实验数据" in brief


def test_chat_prompts_keep_host_boundaries_and_require_real_evidence():
    prompts = text("references/chat-prompts.md")
    assert "## Prompt A：REVISION" in prompts
    assert "## Prompt B：REBUILD" in prompts
    assert "Nature Writing" in prompts and "Nature Figure" in prompts
    assert "project_id" in prompts and "Drive" in prompts
    assert "不要把计划写成结果" in prompts
    assert "不要修改冻结数据" in prompts


def simulate(mode):
    spec = text("references/full-workflow.md")
    brief = text("references/writing-brief-template.md")
    assert mode in {"REVISION", "REBUILD"}
    if mode == "REVISION":
        assert "父稿" in spec and "旧版本保持可追溯" in spec
    else:
        assert "独立论文身份" in spec and "不默认继承旧稿章节" in spec
    assert all(stage in spec for stage in REQUIRED_STAGES)
    assert "mode: REVISION | REBUILD" in brief
    return {"mode": mode, "stages": len(REQUIRED_STAGES), "paper_created": False}


def test_revision_and_rebuild_simulation_are_non_mutating():
    assert simulate("REVISION") == {"mode": "REVISION", "stages": 10, "paper_created": False}
    assert simulate("REBUILD") == {"mode": "REBUILD", "stages": 10, "paper_created": False}


def test_skill_references_are_local_and_resolvable():
    skill = text("SKILL.md")
    for reference in [
        "references/full-workflow.md",
        "references/research-preflight.md",
        "references/writing-brief-template.md",
        "references/chat-prompts.md",
    ]:
        assert reference in skill
        assert (SOURCE / reference).is_file()
    for path in SOURCE.rglob("*.md"):
        for target in re.findall(r"\]\(([^)]+)\)", path.read_text(encoding="utf-8")):
            if "://" in target or target.startswith("#"):
                continue
            assert (path.parent / target.split("#", 1)[0]).resolve().is_file()


def test_app_chat_handoff_preserves_the_requested_surface_and_delivery_identity():
    handoff = globals()["text"]("references/app-chat-handoff.md")
    assert "references/app-chat-handoff.md" in globals()["text"]("SKILL.md")
    assert all(tool in handoff for tool in [
        "list_threads", "read_thread", "send_message_to_thread",
    ])
    assert 'source="chatgpt"' in handoff and 'kind="chatgpt"' in handoff

    native_roles = re.search(r"当前原生[^。]+Codex 任务", handoff)
    assert native_roles and all(
        tool in native_roles.group() for tool in ["create_thread", "fork_thread"]
    )
    new_chat = handoff.split("## 新建普通 Chat", 1)[1].split("## 按工程保存常用目标", 1)[0]
    assert "chat_opener.py" in new_chat and "中性" in new_chat
    assert "首条" in new_chat and "userMessage" in new_chat
    assert "全文等于" in new_chat and "opening_text" in new_chat
    assert "唯一匹配" in new_chat
    assert new_chat.index("确认新编号") < new_chat.index("发送用户本轮委托")
    assert "同轮回复" in new_chat
    assert "科研分析直接在一条任务里带上读工程要求" in new_chat

    delivery = handoff.split("## 发送与回读", 1)[1].split("## 新建普通 Chat", 1)[0]
    assert "发送一次" in delivery and "避免重复投递" in delivery
    assert "turn.id" in delivery and "agentMessage" in delivery
    assert "已提交" in delivery and "已送达" in delivery and "已回复" in delivery
    assert "wait_threads" in delivery and "Codex 任务" in delivery
    assert "具体委托是本轮发送授权" in handoff
    assert "用户明确选择常用目标后" in handoff
    assert "--expected-thread-id" in handoff


def test_server_analysis_handoff_keeps_project_registration_and_result_evidence():
    import json

    spec = globals()["text"]("references/server-analysis-handoff.md")
    assert "references/server-analysis-handoff.md" in globals()["text"]("SKILL.md")
    assert "server-analysis-handoff.md" in globals()["text"]("references/app-chat-handoff.md")
    assert "paper_project_context" in spec
    assert "reviews/server-analysis/README.md" in spec
    assert "reviews/server-analysis/<request_id>/request.json" in spec

    request_block = re.search(r"```json\n(.*?)\n```", spec, re.DOTALL)
    assert request_block
    request = json.loads(request_block.group(1))
    assert request["schema"] == "webpaperwriting.server-analysis.request.v1"
    assert set(request) == {"schema", "project_id", "request_id", "recipe", "parameters"}
    assert isinstance(request["parameters"], dict)
    assert all(action in spec for action in ["inspect", "submit", "collect"])
    assert all(name in spec for name in ["status.json", "summary.json", "figure.png"])
    assert "实际作业号" in spec and "SHA-256" in spec
    assert "重试先查原作业及输出" in spec
    assert "原始请求创建、作业提交、数值成功和图像可见" in spec
    assert "连续采样与积分时长分别核验" in spec
    assert "没有执行方接单时" in spec
    assert "paper_build_plan" in spec and 'paper_build_artifact(action="image")' in spec
    assert "project_id" in spec and "数据许可" in spec
