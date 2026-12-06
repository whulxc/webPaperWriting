"""A new paper project explains project Codex handoff without replacing an author's notes."""
from paper_studio.bootstrap import initialize
from paper_studio.writing_route import CHAT_WRITING_GUIDANCE


def test_bootstrap_routes_chat_to_registered_main_and_preserves_human_files(tmp_path):
    root = tmp_path / "study"
    root.mkdir()
    initialize(str(root), "study")
    paper = root / "PaperWriting"
    for name in ("AGENTS.md", "HANDOFF.md", "CHAT_POLISH_PROMPT.md"):
        content = (paper / name).read_text(encoding="utf-8")
        assert CHAT_WRITING_GUIDANCE in content
        assert "让本工程的 Codex 帮我查一下" in content and "主会话" in content
        if name != "CHAT_POLISH_PROMPT.md":
            assert "primary.thread_id" in content and "paper_runtime_status()" in content
            assert "request_id" in content and "paper_codex_reply" in content
    (paper / "HANDOFF.md").write_text("作者维护的交接记录", encoding="utf-8")
    initialize(str(root), "study")
    assert (paper / "HANDOFF.md").read_text(encoding="utf-8") == "作者维护的交接记录"
