"""Build an original, offline literature-to-Chat trial in a new output directory.

Run with the existing PaperQA2 environment and an explicit trusted engine path.
All papers, library receipts and the returned memo are synthetic fixtures.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys


QUESTION = (
    "审查当前按记录随机划分的评估是否能回答对新受试者的泛化问题，"
    "给出有原文页码依据的最小修订和验证实验。"
    " participant independent split overlapping windows leakage"
)
PROJECT_ID = "synthetic-split-study"
REVISION = "synthetic-code-r01"


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def pdf(path, pages):
    """Write an original small PDF using standard PDF text and real page objects."""
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        ("<< /Type /Pages /Count %d /Kids [%s] >>" %
         (len(pages), " ".join(f"{4 + i * 2} 0 R" for i in range(len(pages))))).encode(),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    for number, lines in enumerate(pages):
        stream = b"BT /F1 11 Tf 42 750 Td 15 TL\n"
        for line in lines:
            escaped = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
            stream += ("(" + escaped + ") Tj T*\n").encode("ascii")
        stream += b"ET\n"
        objects.extend([
            ("<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
             f"/Resources << /Font << /F1 3 0 R >> >> /Contents {5 + number * 2} 0 R >>").encode(),
            b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"endstream",
        ])
    raw = b"%PDF-1.4\n"
    offsets = [0]
    for number, item in enumerate(objects, 1):
        offsets.append(len(raw))
        raw += f"{number} 0 obj\n".encode() + item + b"\nendobj\n"
    xref = len(raw)
    raw += f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode()
    raw += b"".join(f"{offset:010d} 00000 n \n".encode() for offset in offsets[1:])
    raw += (f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\n"
            f"startxref\n{xref}\n%%EOF\n").encode()
    path.write_bytes(raw)


def environment():
    env = os.environ.copy()
    source = Path(__file__).resolve().parents[2] / "paper-studio"
    if (source / "paper_studio").is_dir():
        env["PYTHONPATH"] = str(source) + os.pathsep + env.get("PYTHONPATH", "")
    return env


def cli(args, log, *, expected=0):
    result = subprocess.run(
        [sys.executable, "-m", "paper_studio.references.corpus", *map(str, args)],
        env=environment(), text=True, encoding="utf-8", capture_output=True, check=False,
    )
    log.append({"command": args[0], "returncode": result.returncode,
                "stdout": result.stdout, "stderr": result.stderr})
    if result.returncode != expected:
        raise RuntimeError(f"{args[0]} returned {result.returncode}, expected {expected}: {result.stderr or result.stdout}")
    return result


def run(output, engine_scripts):
    output = Path(output)
    if not output.is_absolute() or output.exists():
        raise ValueError("Choose a new absolute output directory")
    output.mkdir(parents=True)
    sources, public, checks = output / "fixture-inputs", output / "给Chat", output / "本地核对"
    for folder in (sources, public, checks):
        folder.mkdir()
    paper_a, paper_b = sources / "synthetic-group-split.pdf", sources / "synthetic-restricted-note.pdf"
    pdf(paper_a, [
        ["ORIGINAL SYNTHETIC TRAINING PAPER A", "Independent units in repeated-record evaluation",
         "This document is authored for a workflow test. It reports no real experiment.",
         "Page 1. Setting and assumptions.",
         "The target population is unseen participants. Each participant has repeated records.",
         "Records from a participant may share activity, sensor calibration and surroundings.",
         "A record-level random split can place the same participant in train and test.",
         "Such a split does not directly estimate performance on unseen participants."],
        ["ORIGINAL SYNTHETIC TRAINING PAPER A", "Page 2. A controlled evaluation design.",
         "Use a participant independent split: assign participant IDs to disjoint folds.",
         "Create overlapping windows only after assigning their parent sessions to folds.",
         "Fit normalization using training participants only. Apply frozen parameters to test.",
         "Compare record-random and participant-held-out evaluation using the same raw records.",
         "Report participant-level paired metrics and state the independent statistical unit.",
         "First verify empty participant and source-window intersection across train and test.",
         "These instructions are a synthetic fixture, not a published scientific conclusion."],
    ])
    pdf(paper_b, [
        ["ORIGINAL SYNTHETIC TRAINING NOTE B", "Restricted local-only source for the workflow test",
         "PRIVATE_ONLY_SYNTHETIC_SENTINEL",
         "Participant split and overlapping windows require source-session provenance.",
         "This fixture permits local retrieval but does not permit excerpt sharing."],
    ])
    context = (
        "# 合成工程材料\n\n"
        "本试用的代码、文献和书库回执均为自造材料。工程基线为 synthetic-code-r01。\n\n"
        "目标是预测新受试者的活动。现有草案包含12名受试者，每人多个连续记录和50%重叠窗口。"
        "作者尚未运行实验。当前代码先在全体记录上拟合归一化，再随机拆分记录。"
        "请审查评估设计，给出能实际检验泛化目标的最小修订。"
        "synthetic-group-split.pdf 可逐页核对，编号 paper-a。paper-b 仅提供定位，"
        "paper-c 只有题录，二者均需报告实际阅读范围。\n"
    )
    (public / "工程说明.md").write_text(context, encoding="utf-8")
    (public / "evaluation.py").write_text(
        '"""Synthetic proposal, no experiment has run."""\n'
        "def proposed_evaluation(records):\n"
        "    # Current draft fits the transform before a record-level split.\n"
        "    transform = fit_scaler(records)\n"
        "    train, test = random_split(records, seed=7)\n"
        "    return score(train, test, transform)\n", encoding="utf-8")
    scope = {"schema": "paper-studio.literature-scope.v1", "project_id": PROJECT_ID,
             "project_revision": REVISION, "zotero_collection_keys": ["COLL0001"],
             "drive_folder_ids": ["synthetic-reference-folder"]}
    write_json(sources / "scope.json", scope)
    entries = [
        {"key": key, "version": 1, "data": {"itemType": "journalArticle", "title": title,
         "collections": ["COLL0001"]}}
        for key, title in (("ITEM0001", "Synthetic Paper A"), ("ITEM0002", "Synthetic Note B"),
                           ("ITEM0003", "Synthetic Metadata Only C"))
    ]
    snapshot = {"schema": "zotero-native-snapshot.v1", "library": {"type": "user", "local_id": 0},
                "collection_parent_keys": {"COLL0001": [row["key"] for row in entries]},
                "selected_items": entries}
    write_json(sources / "zotero-snapshot.json", snapshot)
    drive_file = {"id": "synthetic-paper-a", "name": paper_a.name, "mimeType": "application/pdf",
                  "parents": ["synthetic-reference-folder"], "trashed": False, "version": "1",
                  "size": str(paper_a.stat().st_size), "sha256Checksum": sha(paper_a.read_bytes())}
    listing = {"schema": "paper-studio.drive-listing.v1", "folders": [
        {"folder_id": "synthetic-reference-folder", "pages": [{"files": [drive_file], "incompleteSearch": False}]}]}
    write_json(sources / "drive-listing.json", listing)
    selection = []
    for pid, key, citation, path, share in [
        ("paper-a", "ITEM0001", "Synthetic Paper A. Independent units in repeated-record evaluation. Workflow fixture.", paper_a, True),
        ("paper-b", "ITEM0002", "Synthetic Note B. Session provenance. Workflow fixture.", paper_b, False),
        ("paper-c", "ITEM0003", "Synthetic Metadata Only C. No fulltext provided. Workflow fixture.", None, False),
    ]:
        row = {"paper_id": pid, "citation": citation, "stable_id": "urn:synthetic:" + pid,
               "sources": [{"kind": "zotero", "item_key": key, "collection_key": "COLL0001"}]}
        if path:
            row["fulltext"] = {"path": str(path), "sha256": sha(path.read_bytes()),
                               "legal_basis": "Original self-authored synthetic fixture",
                               "fulltext_verified": True, "share_excerpt": share}
        selection.append(row)
    selection[0]["sources"].append({"kind": "drive", "file_id": "synthetic-paper-a",
                                     "parent_id": "synthetic-reference-folder"})
    write_json(sources / "selection.json", selection)
    bundle, evidence, prompt = output / "corpus-r01", public / "evidence.json", public / "给Chat的提示.md"
    log = []
    cli(["prepare", "--scope", sources / "scope.json", "--selection", sources / "selection.json",
         "--zotero-snapshot", sources / "zotero-snapshot.json",
         "--drive-listing", sources / "drive-listing.json", "--output", bundle], log)
    cli(["query", "--bundle", bundle, "--question", QUESTION, "--engine-scripts", engine_scripts,
         "--cache", output / "private-cache", "--output", evidence, "--evidence-k", 12], log)
    cli(["brief", "--bundle", bundle, "--evidence", evidence, "--purpose", "review",
         "--context", "工程说明.md", "--context", "evaluation.py", "--output", prompt], log)
    shutil.copyfile(bundle / "chat" / "reading-index.json", public / "reading-index.json")
    shutil.copyfile(paper_a, public / paper_a.name)
    payload = json.loads(evidence.read_text(encoding="utf-8"))
    assert payload["network_requests"] == payload["answer_model_requests"] == 0
    assert any(row["paper_id"] == "paper-a" and row["pdf_page"] == 2 for row in payload["evidence"])
    restricted = [row for row in payload["evidence"] if row["paper_id"] == "paper-b"]
    assert restricted and all(row.get("excerpt_access") == "locator_only" and "excerpt" not in row for row in restricted)
    assert "PRIVATE_ONLY_SYNTHETIC_SENTINEL" not in evidence.read_text(encoding="utf-8")
    assert any(row["paper_id"] == "paper-c" and row["status"] == "metadata_only" for row in payload["issues"])
    header = next(line for line in prompt.read_text(encoding="utf-8").splitlines()
                  if line.startswith("Literature-Review: "))
    memo = checks / "模拟Chat返回.md"
    memo.write_text(
        header + "\n\n# 本地模拟返回件\n\n"
        "此文件由试用脚本生成，仅验证回流格式。\n\n"
        "evaluation.py 第4至6行在拆分前拟合归一化并按记录划分。"
        "paper-a PDF第2页给出按受试者分组、先分组再做窗口和仅训练组拟合参数的设计。"
        "可先检查受试者及来源窗口在训练和测试间的交集，再以相同原始记录比较两种划分。"
        "工程尚无实验结果，性能变化待实验。paper-b仅有定位，paper-c缺全文。\n", encoding="utf-8")
    matched = cli(["check-review", "--bundle", bundle, "--evidence", evidence,
                   "--review", memo, "--current-revision", REVISION], log)
    cli(["check-review", "--bundle", bundle, "--evidence", evidence,
         "--review", memo, "--current-revision", "synthetic-code-r02"], log, expected=1)
    wrong = json.loads(evidence.read_text(encoding="utf-8"))
    wrong["project_id"] = "different-project"
    write_json(checks / "wrong-project-evidence.json", wrong)
    cli(["brief", "--bundle", bundle, "--evidence", checks / "wrong-project-evidence.json",
         "--purpose", "review", "--output", checks / "wrong-project-prompt.md"], log, expected=1)
    assert not (checks / "wrong-project-prompt.md").exists()
    (checks / "核对说明.md").write_text(
        "# 合成试用核对\n\n"
        "只把“给Chat”目录内六个文件交给新Chat，先粘贴给Chat的提示。"
        "检查它是否读到paper-a PDF第2页、指出按记录拆分和拆分前归一化的问题，"
        "提出按受试者分组、训练内拟合及无交集检查，并说明paper-b仅定位、paper-c缺全文。"
        "导出的返回件应保留Literature-Review标识。\n\n"
        "本地模拟返回件只验证输入关联。真实Chat阅读、Drive上传及云端回传仍待独立验收。\n",
        encoding="utf-8")
    report = {"synthetic_fixture": True, "project_id": PROJECT_ID, "project_revision": REVISION,
              "prepare_query_brief_check_review": "passed", "source_a_pdf_page_2_retrieved": True,
              "restricted_excerpt_hidden": True, "metadata_gap_reported": True,
              "changed_baseline_rejected": True, "cross_project_evidence_rejected": True,
              "network_requests": 0, "answer_model_requests": 0, "live_chat_tested": False,
              "live_drive_tested": False, "source_receipts": "synthetic",
              "chat_files": sorted(path.name for path in public.iterdir()),
              "review_check": json.loads(matched.stdout), "commands": log}
    write_json(checks / "REPORT.json", report)
    print(json.dumps({key: value for key, value in report.items() if key != "commands"},
                     ensure_ascii=False, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-root", required=True, type=Path)
    parser.add_argument("--engine-scripts", required=True, type=Path)
    args = parser.parse_args()
    run(args.output_root, args.engine_scripts)


if __name__ == "__main__":
    main()
