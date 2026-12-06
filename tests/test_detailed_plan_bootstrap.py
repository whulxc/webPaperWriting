"""Detailed-plan preferences are available at normal bootstrap without changing manual notes."""
from paper_studio.bootstrap import initialize


def test_new_project_routes_detailed_plans_and_keeps_execution_authorization(tmp_path):
    root = tmp_path / "plan-study"
    root.mkdir()
    result = initialize(str(root), "plan-study")
    assert result["cloud_operations"] == 0
    assert result["registration_performed"] is False
    for name in ("AGENTS.md", "HANDOFF.md", "CHAT_POLISH_PROMPT.md"):
        text = (root / "PaperWriting" / name).read_text(encoding="utf-8")
        for expected in ("references/detailed-plan-template.md", "references/longchain-drive-handoff.md",
                         "逐阶段和总计", "墙钟", "GPU·h", "CPU", "RAM", "存储", "估算及依据",
                         "同内容", "Drive PDF", "已核真实链接", "简短执行提示", "既有授权范围",
                         "无需逐阶段", "仅要求计划", "不启动作业"):
            assert expected in text, (name, expected)
    handoff = (root / "PaperWriting" / "HANDOFF.md").read_text(encoding="utf-8")
    assert "Codex 执行时自行核对原始来源" in handoff
    assert "写入正式稿的结论保留原有人工核对要求" in handoff


def test_repeat_bootstrap_preserves_existing_author_notes_byte_for_byte(tmp_path):
    root = tmp_path / "manual-study"
    root.mkdir()
    initialize(str(root), "manual-study")
    paper = root / "PaperWriting"
    originals = {name: ("作者手写 " + name + "\r\n保留原历史协议入口\r\n").encode("utf-8")
                 for name in ("AGENTS.md", "HANDOFF.md", "CHAT_POLISH_PROMPT.md")}
    for name, content in originals.items():
        (paper / name).write_bytes(content)
    result = initialize(str(root), "manual-study")
    for name, content in originals.items():
        assert (paper / name).read_bytes() == content
        assert name in result["preserved"]
