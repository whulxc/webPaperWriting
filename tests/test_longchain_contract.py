"""Executable checks for the portable long-chain pointer and handoff contract."""
import hashlib
import json
from pathlib import Path
import runpy

import pytest


SKILL = Path(__file__).resolve().parents[1] / "skills/paper-editor"
SCRIPT = runpy.run_path(str(SKILL / "scripts/longchain_check.py"))
validate = SCRIPT["validate"]
LongchainError = SCRIPT["LongchainError"]


@pytest.fixture
def chain(tmp_path):
    protocol = b"# Protocol v1.0.0\n\nUTF-8 evidence.\n"
    (tmp_path / "LONGCHAIN_PROTOCOL_v1.0.0.md").write_bytes(protocol)
    (tmp_path / "HANDOFF.md").write_text("# Handoff\n")
    (tmp_path / "CHANGELOG.md").write_text("# Changes\n")
    current = {
        "schema": "research.longchain.current.v1",
        "project_id": "example-study",
        "project_name": "Example Study",
        "protocol_version": "v1.0.0",
        "updated_date": "2026-12-05",
        "protocol_file": "LONGCHAIN_PROTOCOL_v1.0.0.md",
        "protocol_sha256": hashlib.sha256(protocol).hexdigest(),
        "handoff_file": "HANDOFF.md",
        "changelog_file": "CHANGELOG.md",
        "status": "archived_pending_codex_preflight",
        "current_phase": "phase_00_pending",
        "execution_started_by_this_delivery": False,
        "budget_requires_live_authorization_check": True,
        "domain_extension": {"retained": True},
    }
    write_current(tmp_path, current)
    return tmp_path, current


def write_current(root, current):
    (root / "CURRENT.json").write_text(json.dumps(current, ensure_ascii=False) + "\n")


def test_complete_protocol_and_unknown_fields_are_preserved_without_writes(chain):
    root, current = chain
    before = {p.name: p.read_bytes() for p in root.iterdir()}
    result = validate(root, "example-study", include_protocol=True)
    assert result["current"] == current
    assert result["protocol_text"] == before[current["protocol_file"]].decode("utf-8")
    assert result["protocol_utf8_bytes"] == len(before[current["protocol_file"]])
    assert {p.name: p.read_bytes() for p in root.iterdir()} == before


def test_status_updates_do_not_revise_protocol(chain):
    root, current = chain
    old = validate(root, "example-study")
    protocol = (root / current["protocol_file"]).read_bytes()
    current.update(status="development_running", current_phase="phase_01")
    write_current(root, current)
    new = validate(root, "example-study")
    assert old["current_sha256"] != new["current_sha256"]
    assert old["protocol_sha256"] == new["protocol_sha256"]
    assert (root / current["protocol_file"]).read_bytes() == protocol
    assert new["current"]["domain_extension"] == {"retained": True}


def test_protocol_switch_keeps_previous_bytes(chain):
    root, current = chain
    previous = (root / current["protocol_file"]).read_bytes()
    next_protocol = b"# Protocol v1.1.0\n\nAccepted scientific revision.\n"
    next_name = "LONGCHAIN_PROTOCOL_v1.1.0.md"
    (root / next_name).write_bytes(next_protocol)
    current.update(
        protocol_version="v1.1.0",
        protocol_file=next_name,
        protocol_sha256=hashlib.sha256(next_protocol).hexdigest(),
    )
    write_current(root, current)
    result = validate(root, "example-study")
    assert result["local_protocol_file"] == next_name
    assert (root / "LONGCHAIN_PROTOCOL_v1.0.0.md").read_bytes() == previous


def test_hash_checks_original_utf8_bytes_and_line_endings(chain):
    root, current = chain
    protocol = "# 中文协议\n\n完整原字节。\n".encode("utf-8")
    (root / current["protocol_file"]).write_bytes(protocol)
    with pytest.raises(LongchainError, match="SHA-256 mismatch"):
        validate(root, "example-study")
    current["protocol_sha256"] = hashlib.sha256(protocol).hexdigest()
    write_current(root, current)
    assert validate(root, "example-study")["protocol_utf8_bytes"] == len(protocol)
    (root / current["protocol_file"]).write_bytes(protocol.replace(b"\n", b"\r\n"))
    with pytest.raises(LongchainError, match="SHA-256 mismatch"):
        validate(root, "example-study")


@pytest.mark.parametrize("value", [
    "../outside.md", "/absolute/outside.md", "sub/../../outside.md",
    "sub\\..\\outside.md", "file:///absolute/outside.md",
])
def test_declared_paths_cannot_escape_project(chain, value):
    root, current = chain
    current["protocol_file"] = value
    write_current(root, current)
    with pytest.raises(LongchainError):
        validate(root, "example-study")


def test_downloaded_link_is_checked_inside_project(chain):
    root, current = chain
    local_file = current["protocol_file"]
    current["protocol_file"] = "https://example.org/project/protocol"
    write_current(root, current)
    with pytest.raises(LongchainError, match="Download"):
        validate(root, "example-study")
    result = validate(root, "example-study", protocol_file=local_file)
    assert result["current"]["protocol_file"] == current["protocol_file"]
    assert result["local_protocol_file"] == local_file
    with pytest.raises(LongchainError):
        validate(root, "example-study", protocol_file="../other.md")


def test_symlink_and_stale_current_revision_are_rejected(chain):
    root, current = chain
    checked = validate(root, "example-study")
    current["next_action"] = "Read latest evidence"
    write_current(root, current)
    with pytest.raises(LongchainError, match="CURRENT changed"):
        validate(root, "example-study", expected_current_sha256=checked["current_sha256"])
    (root / "linked.md").symlink_to(root / current["protocol_file"])
    with pytest.raises(LongchainError, match="symbolic link"):
        validate(root, "example-study", protocol_file="linked.md")


@pytest.mark.parametrize("field,value", [
    ("schema", "other.current.v1"),
    ("project_id", "another-project"),
    ("protocol_version", "1.0.0"),
    ("updated_date", "2026-99-99"),
    ("protocol_sha256", "not-a-hash"),
    ("status", ""),
    ("handoff_file", "../outside.md"),
])
def test_pointer_contract_rejects_wrong_identity_or_invalid_fields(chain, field, value):
    root, current = chain
    current[field] = value
    write_current(root, current)
    with pytest.raises(LongchainError):
        validate(root, "example-study")


def test_duplicate_keys_and_nonfinite_json_are_rejected(chain):
    root, current = chain
    encoded = json.dumps(current)
    (root / "CURRENT.json").write_text(encoded[:-1] + ', "status": "other"}')
    with pytest.raises(LongchainError, match="Duplicate"):
        validate(root, "example-study")
    (root / "CURRENT.json").write_text(encoded[:-1] + ', "budget": NaN}')
    with pytest.raises(LongchainError, match="Nonfinite"):
        validate(root, "example-study")


def test_roles_phase_reviews_and_pointer_publication_have_explicit_evidence():
    reference = (SKILL / "references/longchain-drive-handoff.md").read_text()
    assert "Chat 负责科学讨论" in reference
    assert "Codex 负责工程执行" in reference
    assert "大型服务器承担获准计算" in reference
    assert "CURRENT 与 HANDOFF" in reference and "完整读取" in reference
    assert "原始字节哈希" in reference
    assert "review_chat_primary" in reference and "review_chat_fallback" in reference
    assert "同一" in reference and "turn.id" in reference
    assert "待审" in reference and "已有授权" in reference
    assert "先保存实际运行与审查收据" in reference
    assert reference.index("读回完整内容并验哈希") < reference.index("使用当前修订更新 CURRENT")
    assert "科学方案变化新增" in reference and "保留旧协议" in reference
    assert "文献知识库和图件目录各自的 CURRENT" in reference
    assert "只有片段或转换后的文档内容时" in reference


def test_cli_reports_verified_full_protocol_and_failure_without_mutation(chain):
    import subprocess
    import sys

    root, current = chain
    command = [
        sys.executable, "-B", str(SKILL / "scripts/longchain_check.py"),
        "--root", str(root), "--project-id", "example-study", "--include-protocol",
    ]
    success = subprocess.run(command, capture_output=True, text=True)
    assert success.returncode == 0
    result = json.loads(success.stdout)
    assert result["ok"] is True
    assert result["protocol_text"] == (root / current["protocol_file"]).read_text()
    (root / current["protocol_file"]).write_bytes(b"changed")
    failure = subprocess.run(command, capture_output=True, text=True)
    assert failure.returncode == 1 and failure.stdout == ""
    assert json.loads(failure.stderr)["ok"] is False
    assert "SHA-256 mismatch" in failure.stderr


def test_chat_archives_full_plan_before_codex_reacquires_current_protocol():
    reference = (SKILL / "references/longchain-drive-handoff.md").read_text()
    outgoing = reference.split("## Chat 形成新方案并交给 Codex", 1)[1].split("## 更新与发布顺序", 1)[0]
    assert "已选项目" in outgoing and "实际 Drive 长链目录" in outgoing
    assert "完整协议、HANDOFF 与 CHANGELOG" in outgoing
    assert "读回这些实际文件并切换 CURRENT" in outgoing
    assert "已核 Drive 链接和一句接管提示" in outgoing
    assert "Codex 收到该入口后重新核项目与当前协议" in outgoing
    assert "仅有状态变化" in outgoing and "同一协议版本" in outgoing


def test_cross_phase_work_defaults_to_the_existing_longchain_entry():
    reference = (SKILL / "references/longchain-drive-handoff.md").read_text()
    skill = (SKILL / "SKILL.md").read_text()
    assert "制定、归档或接管跨阶段科研方案" in reference
    assert "给出已绑定的长链 Drive 入口" in reference
    assert "默认使用本流程" in reference
    assert "已登记目录自动沿用" in reference
    assert "缺少或歧义时补项目目录" in reference
    assert "日常改稿沿原入口" in reference
    assert "制定、归档或接管跨阶段科研方案" in skill



@pytest.mark.parametrize("resources, expected_runs, expected_gpu_hours", [
    (dict(configuration_count=2, seed_count=3, repeat_count=2,
          gpus_per_run=2, gpu_wall_hours_per_run=1.5), 12, 36),
    (dict(configuration_count=1, seed_count=3, repeat_count=1,
          gpus_per_run=0, gpu_wall_hours_per_run=0), 3, 0),
    (dict(configuration_count=4, seed_count=1, repeat_count=1,
          gpus_per_run=1, gpu_wall_hours_per_run=0.25), 4, 1),
])
def test_detailed_plan_gpu_hours_formula_counts_cards_seeds_and_repeats_once(
        resources, expected_runs, expected_gpu_hours):
    import re

    template = (SKILL / "references/detailed-plan-template.md").read_text()
    formula = re.search(r"```python\n(.*?)\n```", template, re.DOTALL)
    assert formula
    values = dict(resources)
    exec(compile(formula.group(1), "detailed-plan-formula", "exec"),
         {"__builtins__": {}}, values)
    assert values["run_count"] == expected_runs
    assert values["gpu_hours_total"] == expected_gpu_hours


def test_detailed_plan_covers_stage_wallclock_and_resource_calibration():
    template = (SKILL / "references/detailed-plan-template.md").read_text()
    for field in [
        "计划编制与预检", "输入与依赖", "自动验收、科学审查节点", "停止条件",
        "主动工作经过时间", "预计排队", "并发与共享资源假设", "总墙钟",
        "关键路径", "GPU 型号", "每次卡数", "每次占卡经过时间",
        "CPU 核数", "峰值 RAM", "新增存储/峰值存储",
        "未知", "假设", "预估来源", "不确定性", "校准", "可选成本",
    ]:
        assert field in template
    assert "没有 GPU 的阶段，卡数、占卡时长与 GPU·h 均为 0" in template


def test_detailed_plan_keeps_legacy_contract_and_authorized_autonomy():
    reference = (SKILL / "references/longchain-drive-handoff.md").read_text()
    section = reference.split("## 详细计划、耗时与资源交付", 1)[1].split("## 一句接管提示", 1)[0]
    assert "research.longchain.current.v1" in section
    assert "旧目录沿原位映射接续" in section
    assert "无需逐阶段用户审核" in section
    assert "自动验收、科学审查和执行授权分别记录" in section
    assert "明确授权已覆盖时直接接续" in reference
    assert "用户明确只要计划时" in section and "执行尚未启动" in section
    assert "全量训练、测试揭盲等动作按本项目实际冻结协议" in reference


def test_plan_review_link_and_codex_execution_prompt_share_real_protocol_identity():
    template = (SKILL / "references/detailed-plan-template.md").read_text()
    assert "file-delivery-policy.md" in template
    assert "CURRENT 与 HANDOFF" in template and "完整原字节 SHA-256" in template
    assert "实际导出、上传、读回后的独立 PDF" in template
    assert "view?usp=drivesdk" in template
    assert "作者 PDF 链接用于在线阅读，Codex prompt 用于执行交接" in template
    prompt = template.split("## 可直接交给 Codex 的 prompt", 1)[1]
    for field in [
        "真实 project_id", "实际工程根", "实际 Drive 长链目录",
        "完整 UTF-8 字节 SHA-256", "已确认授权", "硬预算",
        "立即自主推进", "无需逐阶段用户审核", "执行尚未启动",
        "额外费用、实验或揭盲授权", "写回同一项目",
    ]:
        assert field in prompt
    assert "detailed-plan-template.md" in (SKILL / "SKILL.md").read_text()
