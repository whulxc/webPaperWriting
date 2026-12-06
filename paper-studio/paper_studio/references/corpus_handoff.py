"""Hand a grounded engineering question to Chat and reconcile the returned memo."""
from __future__ import annotations

import json
from pathlib import Path
import re
import sys

from paper_studio.bootstrap.workspace import BootstrapError, _atomic, _read, digest, no_links, relative
from paper_studio.references.corpus import SCHEMA, corpus_digest


HEADER = "Literature-Review: "
DRIVE_ID = re.compile(r"[A-Za-z0-9_-]{1,200}")
TASKS = {
    "method": "给出可实施的方法方案，说明哪项假设依赖文献、现有工程能否满足条件，以及能区分候选方法的最小实验。",
    "review": "按影响程度给出具体审查发现。逐项指出工程位置、文献依据、可能的反例，以及能验证该判断的修改或实验。",
}


def _bound_inputs(bundle, evidence_path, question):
    index = json.loads(_read(no_links(Path(bundle)) / "chat" / "reading-index.json", 16 * 1024 * 1024))
    if index.get("schema") != SCHEMA or corpus_digest(index) != index.get("corpus_sha256"):
        raise ValueError("Reading index does not match its recorded corpus digest")
    binding = {key: index[key] for key in ("project_id", "project_revision", "corpus_sha256")}
    if evidence_path is None:
        if not isinstance(question, str) or not 1 <= len(question.strip()) <= 8000:
            raise ValueError("Supply the direct reading question or a retrieval receipt")
        question = question.strip()
        binding["question_sha256"] = digest(question.encode("utf-8"))
        return binding, question
    if question is not None:
        raise ValueError("Choose one question source")
    raw = _read(no_links(Path(evidence_path)), 2 * 1024 * 1024)
    evidence = json.loads(raw)
    if evidence.get("schema") != "paper-studio.corpus-retrieval.v1":
        raise ValueError("Use a project corpus retrieval receipt")
    if any(evidence.get(key) != value for key, value in binding.items()):
        raise ValueError("Evidence belongs to another project, revision or corpus")
    papers = {p["paper_id"]: p for p in index["papers"]}
    for hit in evidence["evidence"]:
        paper = papers.get(hit["paper_id"])
        if (not paper or paper["status"] != "fulltext" or paper["sha256"] != hit["source_sha256"]
                or type(hit["pdf_page"]) is not int or hit["pdf_page"] < 1):
            raise ValueError("Evidence locator or selected paper version does not match the reading index")
        if ("excerpt" in hit or hit.get("excerpt_access") == "allowed") and (
                paper.get("share_excerpt") is not True or hit.get("excerpt_access") != "allowed"):
            raise ValueError("Evidence includes an excerpt outside this paper's recorded sharing choice")
    binding["evidence_sha256"] = digest(raw)
    return binding, evidence["question"]


def _context_label(value):
    if value.startswith("drive:"):
        if not DRIVE_ID.fullmatch(value[6:]):
            raise ValueError("Use drive:<file ID> for a supplied project context file")
        return value
    return relative(value)


def brief(bundle, evidence_path=None, *, question=None, purpose, context, reviews_folder_id, output):
    binding, question = _bound_inputs(bundle, evidence_path, question)
    output = no_links(Path(output))
    sources = "、".join(_context_label(value) for value in context) or "本次交接的工程说明和输入版本"
    if reviews_folder_id and not DRIVE_ID.fullmatch(reviews_folder_id):
        raise ValueError("Invalid Reviews folder ID")
    references = ("本轮 reading-index.json 和 " + Path(evidence_path).name if evidence_path
                  else "本轮 reading-index.json，按其中的身份打开已获准访问的文献原件")
    destination = (f"将 .md 保存到本项目已核实的 Drive Reviews 文件夹（ID {reviews_folder_id}），返回文件 ID。"
                   if reviews_folder_id else "返回可下载的 .md，或依当前工程交接写入已配对的 Reviews 文件夹并给出文件 ID。")
    result = (
        f"请为项目 {binding['project_id']} 的工程基线 {binding['project_revision']} "
        f"开展{'方法设计' if purpose == 'method' else '技术审查'}。\n\n"
        f"本轮问题是「{question}」。\n\n"
        f"先读工程材料 {sources}、{references}。"
        "说明实际读到了哪些材料。描述工程现状时指出文件和位置。援引文献时给出文献编号、"
        "已核对的原 PDF 页码和适用条件。区分作者的结果、你对本工程的推断和建议。"
        "遇到只有题录的条目、无法核对的页或反例，列明所需材料。"
        "优先在当前文献集追问，扩库需求另列。\n\n"
        f"{TASKS[purpose]}\n\n"
        f"{destination}在返回的 Markdown 第一行原样写入下列标识，再写分析正文。\n\n"
        "```text\n" + HEADER + json.dumps(binding, ensure_ascii=False, sort_keys=True) + "\n```\n"
    )
    _atomic(output, result.encode("utf-8"), exclusive=True)
    return {"project_id": binding["project_id"], "prompt": str(output), "purpose": purpose}


def check_review(bundle, evidence_path, review_path, current_revision, *, question=None):
    binding, _ = _bound_inputs(bundle, evidence_path, question)
    raw = _read(no_links(Path(review_path)), 2 * 1024 * 1024)
    lines = raw.decode("utf-8-sig").strip().splitlines()
    if not lines or not lines[0].startswith(HEADER) or not any(line.strip() for line in lines[1:]):
        raise ValueError("Return a Markdown memo with its Literature-Review header and analysis")
    if json.loads(lines[0][len(HEADER):]) != binding:
        raise ValueError("Returned memo does not match this project, corpus and question receipt")
    if current_revision != binding["project_revision"]:
        raise ValueError("Engineering baseline changed; reconcile the review against the current checkout")
    return {**binding, "status": "inputs_matched", "review_sha256": digest(raw),
            "next_step": "核对引用原页和工程位置，记录采纳、待实验或退回补查的意见。"}


def _run(args):
    try:
        if args.command == "brief":
            result = brief(args.bundle, args.evidence, question=args.question, purpose=args.purpose, context=args.context,
                           reviews_folder_id=args.reviews_folder_id, output=args.output)
        else:
            result = check_review(args.bundle, args.evidence, args.review, args.current_revision, question=args.question)
    except (BootstrapError, OSError, KeyError, TypeError, ValueError) as error:
        print(str(error), file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def add_handoff_commands(commands):
    handoff = commands.add_parser("brief", help="生成本轮 Chat 方法设计或技术审查提示")
    intake = commands.add_parser("check-review", help="核对审查返回件与当前工程、文献及问题的版本")
    for parser in (handoff, intake):
        parser.set_defaults(action_handler=_run)
        parser.add_argument("--bundle", required=True, type=Path)
        source = parser.add_mutually_exclusive_group(required=True)
        source.add_argument("--evidence", type=Path, help="本轮 PaperQA2 页码检索回执")
        source.add_argument("--question", help="交由 Chat 在指定库直接阅读的问题")
    handoff.add_argument("--purpose", required=True, choices=tuple(TASKS))
    handoff.add_argument("--context", action="append", default=[], help="工程相对路径或 drive:<File ID>，可重复")
    handoff.add_argument("--reviews-folder-id", help="已核实的本项目 Drive Reviews 文件夹 ID")
    handoff.add_argument("--output", required=True, type=Path)
    intake.add_argument("--review", required=True, type=Path)
    intake.add_argument("--current-revision", required=True, help="从当前工程重新取得的真实基线")
