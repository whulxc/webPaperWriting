"""Retrieve page-bound candidate passages from one prepared literature bundle.

The caller selects a trusted PaperQA engine directory and its Python environment.
PDF parsing, sparse retrieval and cache preparation perform no network or model
requests. The small public receipt contains stable identities and PDF pages.
"""
from __future__ import annotations

import argparse
import asyncio
import importlib.util
import json
from pathlib import Path
import re
import sys

from paper_studio.bootstrap.workspace import _atomic, _read, digest, encoded, no_links
from paper_studio.references.corpus import corpus_digest

SCHEMA = "paper-studio.corpus-retrieval.v1"
PAPER_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}\Z")
SHA256 = re.compile(r"[a-f0-9]{64}\Z")
MAX_PDF = 30 * 1024 * 1024
MAX_PAGE_CACHE = 48 * 1024 * 1024
EXCERPT_CHARS = 600


class RetrievalError(ValueError):
    def __init__(self, code, message):
        self.code = code
        super().__init__(message)


def require(condition, message, code="CORPUS_INVALID"):
    if not condition:
        raise RetrievalError(code, message)


def load_inputs(bundle, path_mapper=None):
    index = json.loads(_read(bundle / "chat/reading-index.json", 16 * 1024 * 1024))
    rows = json.loads(_read(bundle / "local/selected-fulltexts.json", 16 * 1024 * 1024))
    require(isinstance(index, dict) and isinstance(rows, list), "Invalid corpus input objects")
    require(isinstance(index.get("project_id"), str) and index["project_id"], "Missing project identity")
    require(isinstance(index.get("project_revision"), str) and index["project_revision"], "Missing project revision")
    checksum = index.get("corpus_sha256")
    require(isinstance(checksum, str) and SHA256.fullmatch(checksum) and corpus_digest(index) == checksum,
            "Reading index identity changed", "INTEGRITY_MISMATCH")
    papers = index.get("papers")
    require(isinstance(papers, list) and 1 <= len(papers) <= 2000, "Select a bounded paper list")
    require(len(rows) <= 20, "Select at most twenty fulltexts per query bundle")
    public = {}
    for paper in papers:
        require(isinstance(paper, dict), "Invalid reading index paper")
        key = paper.get("paper_id")
        require(isinstance(key, str) and PAPER_ID.fullmatch(key) and key not in public,
                "Paper identities must be unique safe names")
        require(isinstance(paper.get("citation"), str) and paper["citation"], "Missing paper citation")
        require(paper.get("status") in {"metadata_only", "fulltext"}, "Unknown fulltext status")
        require(type(paper.get("share_excerpt", False)) is bool, "Excerpt permission must be true or false")
        public[key] = paper
    selected = {}
    for row in rows:
        require(isinstance(row, dict), "Invalid selected fulltext")
        key = row.get("paper_id")
        require(isinstance(key, str) and key not in selected and key in public, "Unknown or repeated fulltext identity")
        paper = public[key]
        require(paper["status"] == "fulltext", "Metadata-only record cannot supply fulltext")
        require(isinstance(row.get("sha256"), str) and SHA256.fullmatch(row["sha256"]), "Invalid fulltext SHA256")
        for field in ("citation", "sha256", "doi", "stable_id"):
            require(paper.get(field) == row.get(field), "Public and local fulltext identities differ", "INTEGRITY_MISMATCH")
        require(type(row.get("share_excerpt", False)) is bool
                and paper.get("share_excerpt", False) == row.get("share_excerpt", False),
                "Public and local excerpt permissions differ", "EXCERPT_SCOPE_MISMATCH")
        require(row.get("fulltext_verified") is True and row.get("legal_basis")
                and (row.get("doi") or row.get("stable_id")), "Fulltext needs verified identity and source basis")
        selected[key] = {**row, "path": path_mapper(row["path"])} if path_mapper else row
    require(set(selected) == {key for key, row in public.items() if row["status"] == "fulltext"},
            "Reading index and selected fulltext membership differ")
    return index, public, selected


def engine_module(engine_scripts):
    directory = no_links(Path(engine_scripts))
    path = directory / "paperqa_native.py"
    raw = _read(path, 2 * 1024 * 1024)
    name = "_paper_studio_corpus_engine_" + digest(raw)
    spec = importlib.util.spec_from_file_location(name, path)
    require(spec is not None and spec.loader is not None, "Trusted PaperQA engine is unavailable")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    require(all(callable(getattr(module, key, None)) for key in ("no_network", "prepare_cached_query")),
            "PaperQA engine needs offline native retrieval support")
    return module


class PageTextUnavailable(ValueError):
    def __init__(self, status, needed):
        self.status, self.needed = status, needed
        super().__init__(status)


def page_manifest(row, cache_dir):
    """Extract each actual PDF page once, then reuse its source-bound text."""
    from pypdf import PdfReader

    source = no_links(Path(row["path"]))
    require(source.suffix.lower() == ".pdf", "PDF page retrieval requires PDF input")
    raw = _read(source, MAX_PDF)
    require(digest(raw) == row["sha256"], "Selected fulltext bytes changed", "INTEGRITY_MISMATCH")
    cache = cache_dir / ("pages-" + row["sha256"] + "-" + row["paper_id"] + ".json")
    binding = cache.with_suffix(".binding.json")
    reused = cache.exists()
    if reused:
        cache_raw = _read(cache, MAX_PAGE_CACHE)
        identity = json.loads(_read(binding, 4096))
        require(identity == {"source_sha256": row["sha256"], "page_cache_sha256": digest(cache_raw)},
                "Cached page text changed", "INTEGRITY_MISMATCH")
        data = json.loads(cache_raw)
        require(data.get("paper_id") == row["paper_id"] and data.get("source_sha256") == row["sha256"],
                "Page cache source identity changed", "INTEGRITY_MISMATCH")
        pages = data.get("pages")
        require(isinstance(pages, list) and pages and len(pages) <= 1000, "Invalid page cache")
        require([p.get("pdf_page") for p in pages] == list(range(1, len(pages) + 1))
                and all(isinstance(p.get("text"), str) for p in pages), "Page cache needs real ordered PDF pages")
    else:
        import io
        from pypdf.errors import PdfReadError
        try:
            reader = PdfReader(io.BytesIO(raw), strict=False)
            if reader.is_encrypted:
                raise PageTextUnavailable("encrypted_pdf", "readable_authorized_PDF")
            if not 0 < len(reader.pages) <= 1000:
                raise PageTextUnavailable("unsupported_page_count", "PDF_within_page_limit")
            pages = [{"pdf_page": number, "text": page.extract_text() or ""}
                     for number, page in enumerate(reader.pages, 1)]
        except PdfReadError as error:
            raise PageTextUnavailable("unreadable_pdf", "readable_PDF") from error
        if not any(p["text"].strip() for p in pages):
            raise PageTextUnavailable("page_text_missing", "PDF_with_readable_text_or_verified_OCR")
        data = {"paper_id": row["paper_id"], "source_sha256": row["sha256"], "pages": pages}
        payload = encoded(data)
        require(len(payload) <= MAX_PAGE_CACHE, "Extracted page text exceeds cache limit")
        try:
            _atomic(cache, payload, exclusive=True)
        except FileExistsError:
            require(_read(cache, MAX_PAGE_CACHE) == payload, "Concurrent page cache differs")
        identity = {"source_sha256": row["sha256"], "page_cache_sha256": digest(payload)}
        try:
            _atomic(binding, encoded(identity), exclusive=True)
        except FileExistsError:
            require(json.loads(_read(binding, 4096)) == identity, "Concurrent page cache binding differs")
    require(digest(_read(source, MAX_PDF)) == row["sha256"], "Selected fulltext changed while parsing")
    return {**row, "page_cache_path": str(cache), "page_cache_sha256": digest(_read(cache, MAX_PAGE_CACHE)),
            "page_cache_shape": "single_object"}, reused


def query(bundle, question, *, engine_scripts, cache_dir, output, evidence_k=4, path_mapper=None):
    """Write and return a public, immutable receipt for one local sparse query."""
    bundle = no_links(Path(bundle))
    cache_dir = no_links(Path(cache_dir))
    output = no_links(Path(output))
    require(isinstance(question, str) and 0 < len(question.strip()) <= 8000, "Use a question of at most 8000 characters")
    require(type(evidence_k) is int and 1 <= evidence_k <= 20, "evidence_k must be between one and twenty")
    require(not output.exists(), "Choose a new output receipt", "OUTPUT_EXISTS")
    index, public, selected = load_inputs(bundle, path_mapper)
    protected = {bundle / "chat/reading-index.json", bundle / "local/selected-fulltexts.json"}
    protected.update(no_links(Path(row["path"])) for row in selected.values())
    require(output not in protected and cache_dir not in protected, "Output cannot replace a corpus input")
    require(not any(path.is_relative_to(cache_dir) for path in protected), "Cache must be separate from corpus inputs")
    require(not output.is_relative_to(bundle / "local"), "Public query receipt belongs outside local corpus metadata")
    for public_dir in (bundle / "chat", output.parent):
        require(not cache_dir.is_relative_to(public_dir) and not public_dir.is_relative_to(cache_dir),
                "Cache and public output directories must be separate", "CACHE_SCOPE_INVALID")
    cache_dir.mkdir(parents=True, exist_ok=True)
    issues = [{"paper_id": key, "status": "metadata_only", "needed": "verified_fulltext"}
              for key, row in public.items() if row["status"] == "metadata_only"]
    supported = []
    for key, row in selected.items():
        if Path(row["path"]).suffix.lower() != ".pdf":
            require(digest(_read(no_links(Path(row["path"])), MAX_PDF)) == row["sha256"],
                    "Selected fulltext bytes changed")
            issues.append({"paper_id": key, "status": "unsupported_page_locator", "needed": "PDF_with_verified_pages"})
        else:
            supported.append(row)
    report = {"schema": SCHEMA, "project_id": index["project_id"], "project_revision": index["project_revision"],
              "corpus_sha256": index["corpus_sha256"], "question": question, "retrieval": "local_sparse_PaperQA",
              "scientific_support_verified": False, "answer_model_requests": 0, "network_requests": 0,
              "evidence": [], "issues": issues,
              "next_step": "按本次 corpus_sha256 和 paper_id 读取原 PDF 的 pdf_page，核对上下文、版本和适用条件。"}
    if re.search(r"[\u3400-\u9fff]", question):
        report["query_hint"] = "本地检索按词语相关性排序。英文文献可在中文问题后补充英文术语，并核对遗漏。"
    if supported:
        native = engine_module(engine_scripts)
        with native.no_network() as outer:
            manifests, reused = [], 0
            for row in supported:
                try:
                    manifest, was_reused = page_manifest(row, cache_dir)
                except PageTextUnavailable as error:
                    issues.append({"paper_id": row["paper_id"], "status": error.status, "needed": error.needed})
                    continue
                manifests.append(manifest)
                reused += was_reused
            if manifests:
                prepared = asyncio.run(native.prepare_cached_query(
                    manifests, question, evidence_k=evidence_k, payload_dir=cache_dir / "native"))
                receipt = prepared.receipt()
                require(prepared.no_llm.calls == 0 and receipt.get("llm_calls_during_preparation") == 0
                        and outer["attempts"] == 0 and receipt.get("blocked_network_attempts") == 0,
                        "Offline retrieval boundary failed")
                for item in receipt["evidence"]:
                    key = item["paper_id"]
                    require(key in selected and type(item.get("pdf_page")) is int and item["pdf_page"] > 0,
                            "Retrieved evidence lacks its original PDF page")
                    entry = {"paper_id": key, "source_sha256": selected[key]["sha256"],
                             "pdf_page": item["pdf_page"], "chunk": item.get("chunk"),
                             "support_status": "retrieved_requires_verification", "excerpt_access": "locator_only"}
                    if selected[key].get("share_excerpt", False):
                        excerpt = item["verbatim_excerpt"][:EXCERPT_CHARS]
                        entry.update(citation=public[key]["citation"], chunk_sha256=item["chunk_sha256"],
                                     excerpt_access="allowed", excerpt=excerpt,
                                     excerpt_truncated=len(item["verbatim_excerpt"]) > len(excerpt))
                    report["evidence"].append(entry)
                report["engine_version"] = receipt["paperqa_version"]
                report["page_caches_reused"] = reused
                report["native_index_mode"] = receipt["index_mode"]
        for row in supported:
            require(digest(_read(no_links(Path(row["path"])), MAX_PDF)) == row["sha256"],
                    "Selected fulltext changed during query", "INTEGRITY_MISMATCH")
        require(corpus_digest(json.loads(_read(bundle / "chat/reading-index.json", 16 * 1024 * 1024)))
                == index["corpus_sha256"], "Corpus changed during query", "INTEGRITY_MISMATCH")
    report["status"] = "retrieved" if report["evidence"] else "fulltext_required"
    _atomic(output, encoded(report), exclusive=True)
    return report


def add_query_args(parser):
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--question", required=True)
    parser.add_argument("--engine-scripts")
    parser.add_argument("--engine-python")
    parser.add_argument("--runtime-config", type=Path)
    parser.add_argument("--cache", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--evidence-k", type=int, default=4)
    return parser


def error_details(error):
    """Return fixed diagnostic text without local paths, tokens or raw engine errors."""
    if isinstance(error, RetrievalError):
        actions = {
            "OUTPUT_EXISTS": "保留已有回执，为 --output 指定新的文件名。",
            "CACHE_SCOPE_INVALID": "将 --cache 放入 bundle/local/cache 或独立私有目录，与 chat 和 --output 所在目录分开。",
            "INTEGRITY_MISMATCH": "按当前源材料重新准备文献包；保留旧包与问题记录，核对相应文件和缓存身份。",
            "EXCERPT_SCOPE_MISMATCH": "在 prepare 中核对各篇 share_excerpt 的明确选择，重新生成一致的公开索引和本地清单。",
        }
        return {"code": error.code, "message": str(error),
                "next_action": actions.get(error.code, "核对本次语料清单、摘要许可与目录参数，再准备本次文献包。")}
    if isinstance(error, (ImportError, ModuleNotFoundError)):
        return {"code": "DEPENDENCY_UNAVAILABLE", "message": "PDF or PaperQA dependencies are unavailable.",
                "next_action": "使用已安装 PaperQA 和 pypdf 的独立环境运行，核对 --engine-scripts 指向的已核脚本。"}
    if isinstance(error, FileExistsError):
        return {"code": "OUTPUT_EXISTS", "message": "The output receipt already exists.",
                "next_action": "保留已有回执，为 --output 指定新的文件名。"}
    if isinstance(error, FileNotFoundError):
        return {"code": "INPUT_FILE_UNAVAILABLE", "message": "A selected input, cache binding or engine file is unavailable.",
                "next_action": "核对当前宿主是否能读取文献包、所选 PDF 和 --engine-scripts；页缓存与绑定文件需成套保留。"}
    if isinstance(error, json.JSONDecodeError):
        return {"code": "INPUT_JSON_INVALID", "message": "A corpus or cache JSON document is invalid.",
                "next_action": "重新核对相应文献包或缓存，保留源材料后生成新版本。"}
    engine_errors = {
        "PAPERQA_VERSION_MISMATCH": ("ENGINE_VERSION_MISMATCH", "Use the engine's pinned PaperQA environment."),
        "HASH_VERIFIED_CACHED_TOKENIZER_REQUIRED": ("TOKENIZER_UNAVAILABLE", "Use the engine's verified offline tokenizer cache."),
        "CACHED_NATIVE_INDEX_BINDING_CHANGED": ("INTEGRITY_MISMATCH", "The native cached index changed."),
    }
    if type(error) is ValueError and str(error) in engine_errors:
        code, message = engine_errors[str(error)]
        return {"code": code, "message": message,
                "next_action": "核对独立环境和离线资产，缓存变化时保留问题记录并为本次查询使用新的私有缓存目录。"}
    if isinstance(error, KeyError):
        return {"code": "CORPUS_FIELDS_MISSING", "message": "A required corpus input field is missing.",
                "next_action": "用本版本 prepare 入口重新生成选定文献包，并核对公开索引与本地清单。"}
    return {"code": "RETRIEVAL_FAILED", "message": "Offline corpus retrieval could not complete.",
            "next_action": "先核对本次文献包、PDF 可读性与独立 PaperQA 环境，保留失败回执后检查本地错误。"} 


def run_cli(args):
    try:
        from paper_studio.references import corpus_runtime
        result = corpus_runtime.query(
            args.bundle, args.question, engine_scripts=args.engine_scripts,
            engine_python=getattr(args, "engine_python", None),
            runtime_config=getattr(args, "runtime_config", None),
            cache_dir=args.cache, output=args.output, evidence_k=args.evidence_k)
    except Exception as error:
        details = error.as_dict() if isinstance(error, corpus_runtime.EngineError) else error_details(error)
        print(json.dumps({"ok": False, "error": details}, ensure_ascii=False))
        return 1
    print(json.dumps({"ok": True, "status": result["status"], "project_id": result["project_id"],
                      "evidence_count": len(result["evidence"])}, ensure_ascii=False))
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    add_query_args(parser)
    return run_cli(parser.parse_args(argv))


if __name__ == "__main__":
    raise SystemExit(main())



