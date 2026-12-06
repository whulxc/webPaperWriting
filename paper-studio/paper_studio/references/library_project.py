"""Bind, refresh and query a project's shared literature from its working directory."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import sys
import tempfile
import time
from urllib.parse import urlsplit
import uuid

from paper_studio.bootstrap.workspace import (
    BootstrapError, _atomic, _json, _project_metadata, _read, no_links, relative,
)
from paper_studio.references.corpus import SCOPE_SCHEMA, canonical, require, scope_value
from paper_studio.security.policy import StudioError, load_config, select_project

POINTER = ".paper-literature.json"
BINDING = "paper-studio.project-literature.v1"
ERRORS = (BootstrapError, StudioError, OSError, ValueError, RuntimeError)


def path_value(value):
    return no_links(Path(value).expanduser().absolute())


def _knowledge_location(root, paper, contract):
    if paper is None:
        return no_links(root / "research-analysis" / "literature"), root / POINTER
    logical = contract.get("logical_paths", {})
    reference = relative(logical.get("references", "references"))
    readonly = [relative(p) for p in contract.get("readonly_scopes", [])]
    if any(Path(reference, "knowledge").is_relative_to(p) for p in readonly):
        reviews = relative(logical.get("reviews", "reviews"))
        allowed = [relative(p) for p in contract.get("writable_scopes", [])]
        require(any(Path(reviews, "literature-knowledge").is_relative_to(p) for p in allowed)
                and not any(Path(reviews, "literature-knowledge").is_relative_to(p) for p in readonly),
                "本篇参考文献目录只读，也没有可写的项目审阅目录。请提供已配对的可写知识目录。")
        return no_links(paper / reviews / "literature-knowledge"), paper / reviews / POINTER
    return no_links(paper / reference / "knowledge"), root / POINTER


def _read_marker(marker):
    pointer = _json(marker)
    if "project_root" not in pointer:
        return marker.parent, pointer
    candidate = path_value(pointer["project_root"])
    item = _json(path_value(pointer["state_root"]) / "binding.json")
    require(item.get("project_root") == str(candidate) and item.get("pointer_path") == str(marker),
            "当前工程的文献入口与登记位置不一致。")
    return candidate, pointer


def _locate(start):
    start = path_value(start or Path.cwd())
    for directory in (start, *start.parents):
        marker = directory / POINTER
        if marker.exists():
            return _read_marker(marker)
        paired = [p for p in (directory, directory / "PaperWriting", directory / "PaperWrite", directory / "paperwriting")
                  if (p / "PROJECT.yaml").is_file()]
        for paper in paired:
            metadata = _project_metadata(paper / "PROJECT.yaml")
            folder = relative(metadata.get("logical_paths", {}).get("reviews", "reviews"))
            alternate = paper / folder / POINTER
            if alternate.is_file():
                registered, pointer = _read_marker(alternate)
                require(registered == directory or registered == path_value(metadata["original_project_root"])
                        and directory == paper, "当前科研工程与已登记的写作目录不一致。")
                return registered, pointer
        contract = _project_metadata(directory / "PROJECT.yaml")
        origin = contract.get("original_project_root")
        if origin and contract.get("paper_writing_root") and path_value(contract["paper_writing_root"]) == directory:
            original = path_value(origin)
            if (original / POINTER).exists():
                pointer = _json(original / POINTER)
                registered = _json(path_value(pointer["state_root"]) / "binding.json")
                require(registered.get("paper_root") == str(directory), "写作目录与文献绑定不一致。")
                return original, pointer
        if (directory / ".git").exists():
            break
    raise ValueError("此工程尚未绑定文献库。请先运行 paper-literature bind，选择项目的 Zotero 集合或 Drive 文献目录。")


def _paper_context(root, requested):
    candidates = [path_value(requested)] if requested else [
        p for p in (root, root / "PaperWriting", root / "PaperWrite", root / "paperwriting", root / "paper-writing")
        if (p / "PROJECT_SETUP.json").is_file() or (p / "PROJECT.yaml").is_file()
        and (p != root or _project_metadata(p / "PROJECT.yaml").get("paper_writing_root"))
    ]
    candidates = list(dict.fromkeys(candidates))
    require(len(candidates) <= 1, "工程有多个写作目录，请通过 --paper-root 指定。")
    if not candidates:
        return None, {}, {}
    paper = path_value(candidates[0])
    require(paper.is_dir(), "指定写作目录不存在。")
    contract = _project_metadata(paper / "PROJECT.yaml")
    setup_path = paper / "PROJECT_SETUP.json"
    setup = _json(setup_path) if setup_path.exists() else {}
    for meta, source_key in ((contract, "original_project_root"), (setup, "project_root")):
        if meta.get(source_key):
            require(root in (path_value(meta[source_key]), paper), "写作目录属于另一科研工程。")
        if meta.get("paper_writing_root"):
            require(path_value(meta["paper_writing_root"]) == paper, "写作目录与配对记录不符。")
    require(paper == root or paper.is_relative_to(root) or
            any(m.get(k) and path_value(m[k]) == root for m, k in
                ((contract, "original_project_root"), (setup, "project_root"))), "外部写作目录需要现有工程配对记录。")
    return paper, contract, setup


def _source_id(value, kind):
    if "://" not in value:
        return value
    url = urlsplit(value)
    path = url.path.strip("/").split("/")
    if kind == "drive":
        require(url.scheme == "https" and url.hostname == "drive.google.com"
                and len(path) >= 2 and path[-2] == "folders", "请提供 Drive 文献文件夹链接或 ID。")
    else:
        require(((url.scheme == "https" and url.hostname in ("zotero.org", "www.zotero.org"))
                 or (url.scheme == "zotero" and url.netloc == "select"))
                and len(path) >= 2 and path[-2] == "collections" and "groups" not in path,
                "请提供当前 Zotero 个人库的集合键或集合链接。")
    return path[-1]


def _config_for(binding):
    name = binding.get("connection_config")
    if not name:
        return None
    cfg = select_project(load_config(name), binding["scope"]["project_id"])
    roots = {path_value(cfg["project_root"])}
    if cfg.get("research_project"):
        roots.add(path_value(cfg["research_project"]["root"]))
    require(path_value(binding["paper_root"] or binding["project_root"]) in roots,
            "连接的工程路径与文献库绑定不一致。")
    from paper_studio.binding import lifecycle
    require(lifecycle.describe_binding(cfg)["state"] != "unbound", "连接已经解绑，请先重新配对当前工程。")
    return cfg


def _default_state(project_id, cfg, settings):
    if cfg:
        return path_value(cfg["state_root"]) / "literature"
    data = settings.get("data_root")
    if isinstance(data, str) and Path(data).is_absolute():
        return path_value(data) / "literature"
    if os.environ.get("PAPER_LITERATURE_DATA_ROOT"):
        return path_value(os.environ["PAPER_LITERATURE_DATA_ROOT"]) / project_id / "literature"
    drive = Path("E:/") if os.name == "nt" else Path("/mnt") / "e"
    if (drive / "DATA").is_dir():
        return drive / "DATA" / project_id / "literature"
    raise ValueError("请用 --state-root 指定此项目的私有文献数据目录。")


def _write_once(path, value):
    if not path.exists():
        try:
            _atomic(path, canonical(value) + b"\n", exclusive=True)
            return
        except FileExistsError:
            pass
    require(_json(path) == value, "已有文献绑定不同。请从原绑定继续，或新建独立的项目文献库。")


def bind_project(root=None, *, project_id=None, paper_root=None, state_root=None, connection_config=None,
                 zotero_collections=None, drive_folders=None, publish=False, zotero_host=None,
                 fulltext_registry=None, share_excerpt_paper_ids=None, project_bibliography=None, connector_folder=None):
    root = path_value(root or Path.cwd())
    require(root.is_dir(), "工程目录不存在。")
    paper, contract, setup = _paper_context(root, paper_root)
    settings = _project_metadata(root / "project_config.yaml")
    config = connection_config or setup.get("connection_config")
    ids = {v for v in (project_id, contract.get("project_id"), setup.get("project_id"), settings.get("project_id")) if v}
    if not ids and config:
        ids.add(load_config(path_value(config))["project_id"])
    if not ids:
        ids.add(root.name)
    require(len(ids) == 1, "请提供与当前工程一致的 --project-id。")
    project_id = ids.pop()
    zkeys = zotero_collections if zotero_collections is not None else (
        [contract["zotero_collection_key"]] if contract.get("zotero_collection_key") else [])
    folders = drive_folders if drive_folders is not None else contract.get("drive_literature_folder_ids", [])
    binding = {"schema": BINDING, "scope": {"project_id": project_id}, "project_root": str(root),
               "paper_root": str(paper) if paper else None,
               "connection_config": str(path_value(config)) if config else None, "publish": bool(publish)}
    cfg = _config_for(binding)
    if drive_folders is None and not folders and cfg and (cfg.get("drive_source_sync") or {}).get("enabled"):
        from paper_studio.drive import source_sync
        from paper_studio.references.corpus_observe import _drive_client
        from paper_studio.references.library_publish import _references_folder
        _, folder = _references_folder(cfg, source_sync.config(cfg), _drive_client(cfg))
        folders = [folder]
    scope = scope_value({"schema": SCOPE_SCHEMA, "project_id": project_id, "project_revision": "library",
                         "zotero_collection_keys": [_source_id(v, "zotero") for v in zkeys],
                         "drive_folder_ids": [_source_id(v, "drive") for v in folders]})
    if (scope["drive_folder_ids"] or publish) and not connector_folder:
        require(config, "读取或发布 Drive 文献需要该项目已有的 --connection-config。")
    binding["scope"] = scope
    if connector_folder:
        folder = _source_id(connector_folder, "drive")
        require(re.fullmatch(r"[A-Za-z0-9_-]{1,200}", folder), "Drive 发布文件夹 ID 无效。")
        binding.update(connector_folder=folder, publish=True)
    if project_bibliography:
        bibliography = path_value(project_bibliography)
        require(bibliography.is_file() and (bibliography.is_relative_to(root) or paper and bibliography.is_relative_to(paper)),
                "只使用本工程已确定的书目文件作为共享集合的精确筛选条件。")
        binding["project_bibliography"] = str(bibliography)
    private = path_value(state_root or _default_state(project_id, cfg, settings))
    knowledge, marker = _knowledge_location(root, paper, contract)
    for original in [root, knowledge, *([paper] if paper else [])]:
        require(not private.is_relative_to(original) and not original.is_relative_to(private),
                "请把 --state-root 放在工程和写作目录之外，保存私有全文与检索缓存。")
    if fulltext_registry:
        binding["fulltext_registry"] = str(path_value(fulltext_registry))
    if zotero_host:
        require(zotero_host in ("auto", "native", "windows"), "未知 Zotero 宿主。")
        binding["zotero_host"] = zotero_host
    if share_excerpt_paper_ids:
        binding["share_excerpt_paper_ids"] = sorted(set(share_excerpt_paper_ids))
    binding.update(state_root=str(private), knowledge_root=str(knowledge))
    pointer = {"schema": BINDING, "project_id": project_id, "state_root": str(private),
               "owner_host": "windows" if os.name == "nt" else "posix",
               "wsl_distribution": os.environ.get("WSL_DISTRO_NAME")}
    if marker != root / POINTER:
        pointer["project_root"] = str(root)
        binding["pointer_path"] = str(marker)
    if marker.exists():
        existing = _json(marker)
        require(all(pointer.get(k) == v for k, v in existing.items())
                and {"schema", "project_id", "state_root"} <= set(existing), "当前工程已有另一文献库绑定。")
        pointer = existing
    private.mkdir(mode=0o700, parents=True, exist_ok=True)
    _write_once(private / "binding.json", binding)
    _write_once(marker, pointer)
    return {"status": "bound", "project_id": project_id, "scope": scope, "knowledge_root": str(knowledge),
            "private_state_root": str(private), "drive_publication_enabled": binding["publish"]}


def _bound(root=None):
    directory, pointer = _locate(root)
    require(pointer.get("schema") == BINDING, "文献库绑定文件格式无效。")
    private = path_value(pointer["state_root"])
    item = _json(private / "binding.json")
    require(item.get("schema") == BINDING and path_value(item["project_root"]) == directory
            and path_value(item["state_root"]) == private and item["scope"]["project_id"] == pointer["project_id"],
            "文献库工程、私有状态或目录绑定不一致。")
    scope_value(item["scope"])
    _config_for(item)
    return item


def extend_project(root=None, *, zotero_collections=None, drive_folders=None, connection_config=None, connector_folder=None,
                   publish=False, share_excerpt_paper_ids=None, **fixed):
    from paper_studio.references.library_store import library_lock
    require(not any(value for value in fixed.values()),
            "扩充来源时沿用项目身份、写作目录与私有目录。只需传新增的集合、文件夹或共享设置。")
    original = _bound(root)
    private = path_value(original["state_root"])
    with library_lock(private, ".project-sync.lock"):
        item = _bound(root)
        if connection_config:
            supplied = str(path_value(connection_config))
            require(item.get("connection_config") in (None, supplied), "切换到另一项目连接需要重新配对。")
            item["connection_config"] = supplied
        if connector_folder:
            folder = _source_id(connector_folder, "drive")
            require(re.fullmatch(r"[A-Za-z0-9_-]{1,200}", folder) and item.get("connector_folder") in (None, folder),
                    "不能把现有共享入口指向另一个 Drive 文件夹。")
            item.update(connector_folder=folder, publish=True)
        scope = item["scope"]
        updated = dict(scope)
        for key, values, kind in (("zotero_collection_keys", zotero_collections, "zotero"),
                                  ("drive_folder_ids", drive_folders, "drive")):
            updated[key] = sorted(set(scope[key]) | {_source_id(v, kind) for v in values or []})
        item["scope"] = scope_value(updated)
        item["publish"] = publish or item["publish"]
        require(item["connection_config"] or item.get("connector_folder") or not (item["publish"] or updated["drive_folder_ids"]),
                "添加 Drive 来源需要当前项目的 --connection-config。")
        _config_for(item)
        if share_excerpt_paper_ids:
            item["share_excerpt_paper_ids"] = sorted(set(item.get("share_excerpt_paper_ids", [])) |
                                                      set(share_excerpt_paper_ids))
        item["allow_scope_extension"] = True
        _atomic(private / "binding.json", canonical(item) + b"\n")
    return {"status": "bound", "project_id": scope["project_id"], "scope": item["scope"],
            "knowledge_root": item["knowledge_root"], "drive_publication_enabled": item["publish"]}


def _read_state(item):
    knowledge = path_value(item["knowledge_root"])
    private = path_value(item["state_root"])
    current = _json(knowledge / "CURRENT.json") if (knowledge / "CURRENT.json").exists() else {}
    shared = _json(private / "shared.json") if (private / "shared.json").exists() else {}
    for record in (current, shared):
        if record:
            require(record["project_id"] == item["scope"]["project_id"] and
                    re.fullmatch(r"v-[0-9a-f]{24}", record["version"]) and
                    re.fullmatch(r"[0-9a-f]{64}", record["manifest_sha256"]), "文献库版本记录无效。")
    version = current.get("version")
    matched = bool(version and shared.get("version") == version and
                   shared.get("manifest_sha256") == current.get("manifest_sha256"))
    return {"project_id": item["scope"]["project_id"], "scope": item["scope"], "knowledge_root": str(knowledge),
            "local_version": version, "local_manifest_sha256": current.get("manifest_sha256"),
            "local_entry": str(knowledge / "versions" / version / "START_HERE.md") if version else None,
            "private_state_root": str(private), "last_shared_version": shared.get("version"),
            "last_shared_manifest_sha256": shared.get("manifest_sha256"), "entry_url": shared.get("entry_url"),
            "stable_entry_url": shared.get("stable_entry_url"),
            "common_version": version if matched else None, "drive_publication_enabled": item["publish"]}


def _sync(item, additions=None, drive_listing=None):
    from paper_studio.references import library_sources, library_store
    from paper_studio.references.library_publish import publish_library
    private = path_value(item["state_root"])
    scope = item["scope"]
    with tempfile.TemporaryDirectory(prefix="observe-", dir=private) as work:
        if drive_listing is None:
            zrows, drows = library_sources.collect_sources(scope, item, Path(work))
        else:
            zrows, drows = library_sources.collect_sources(scope, item, Path(work), drive_listing=drive_listing)
    if item.get("project_bibliography"):
        from paper_studio.references.library_bibliography import filter_snapshot
        zrows = filter_snapshot(scope, item, zrows)
        if zrows is not None:
            _atomic(private / "bibliography-matches.json", canonical(zrows["project_bibliography_filter"]) + b"\n")
    result = library_store.refresh_library(item["knowledge_root"], scope, zotero_snapshot=zrows,
                                           drive_listing=drows, additions=additions,
                                           allow_scope_extension=item.get("allow_scope_extension", False))
    cloud = {"status": "local_only"}
    if item.get("connector_folder"):
        from paper_studio.references.library_connector import connector_plan
        cloud = connector_plan(scope, Path(result["version_dir"]), state_root=private / "connector-publication",
                               folder_id=item["connector_folder"])
        cloud["status"] = "connector_publication_required"
    elif item["publish"]:
        try:
            cloud = publish_library(item["connection_config"], scope, result["version_dir"],
                                    state_root=private / "drive-publication", authorized=True)
        except ERRORS as error:
            cloud = {"status": "drive_error", "error": str(error)}
        if cloud.get("sync_complete") and cloud.get("published_current") and cloud.get("status") == "synced":
            require(cloud["version"] == result["version"] and cloud["manifest_sha256"] == result["manifest_sha256"]
                    and cloud["project_id"] == scope["project_id"] and cloud.get("entry_url")
                    and cloud.get("bytes_readback_verified") is True and cloud.get("stable_entry_url")
                    and cloud.get("stable_version") == result["version"]
                    and cloud.get("stable_manifest_sha256") == result["manifest_sha256"], "Drive 版本回执不匹配。")
            shared = {key: cloud[key] for key in ("project_id", "version", "manifest_sha256", "entry_url", "entry_file_id")}
            if cloud.get("stable_entry_url"):
                shared["stable_entry_url"] = cloud["stable_entry_url"]
            _atomic(private / "shared.json", canonical(shared) + b"\n")
    state = _read_state(item)
    return {**state, "status": cloud["status"], "cloud": cloud, "observed_zotero": zrows is not None,
            "observed_drive": drows is not None, "added": result["added"], "unchanged": result["unchanged"],
            "conflict_count": len(result["conflicts"]), "excluded": result["excluded"]}, zrows, drows


def _terms(value):
    parts = re.findall(r"[a-z0-9]+|[\u3400-\u9fff]+", str(value).casefold())
    return {term for part in parts for term in (
        [part] if part.isascii() or len(part) < 2 else [part[i:i + 2] for i in range(len(part) - 1)]
    ) if len(term) > 1}


def _card_matches(directory, question, supplied, cards=None, tokenizer=_terms):
    from paper_studio.references.library_store import MAX_BYTES
    terms = tokenizer(question)
    matches = []
    if cards is None:
        cards = [json.loads(line) for line in _read(directory / "cards.jsonl", MAX_BYTES).decode("utf-8").splitlines()]
    for card in cards:
        if supplied and card["paper_id"] not in supplied:
            continue
        primary = " ".join([card["question"], *card.get("keywords", []), *card.get("sections", [])])
        relevance = 2 * len(terms & tokenizer(primary)) + len(terms & tokenizer(card["answer"]))
        if relevance:
            matches.append((relevance, card))
    matches.sort(key=lambda pair: (-pair[0], pair[1]["card_id"]))
    return matches


def _recall_terms(question):
    generic = {"what", "how", "does", "can", "the", "and", "for", "with", "this", "that", "which",
               "would", "should", "our", "from", "about", "into", "have", "has", "been",
               "如何", "怎么", "什么", "是否", "可以", "这个", "我们", "问题", "需要"}
    ratios = set(re.findall(r"\b[a-z][a-z0-9]*/[a-z][a-z0-9]*\b", str(question).casefold()))
    return (_terms(question) | ratios) - generic


def _recall_papers(catalog, question, supplied):
    from paper_studio.references.library_store import paper_sources
    terms = _recall_terms(question)
    literal = question.casefold()
    ranked = {}
    for paper in catalog["papers"]:
        if supplied and paper["paper_id"] not in supplied:
            continue
        keys = sorted({link["project_citation_key"] for link in catalog.get("citation_links", [])
                       if link["paper_id"] == paper["paper_id"]})
        if paper.get("project_citation_key"):
            keys = sorted(set(keys) | {paper["project_citation_key"]})
        sources = paper_sources(catalog, paper["paper_id"])
        identifiers = [paper["paper_id"], *keys, str(paper.get("doi") or "")]
        names, titles = set(), []
        words = [str(paper.get(key) or "") for key in ("paper_id", "citation", "doi", "stable_id")]
        words.extend(keys)
        for source in sources:
            words.extend(str(source.get(key) or "") for key in ("title", "name", "citationKey", "publicationTitle"))
            identifiers.append(str(source.get("citationKey") or ""))
            titles.append(str(source.get("title") or ""))
            for creator in source.get("creators", []):
                words.extend(str(creator.get(key) or "") for key in ("firstName", "lastName", "name"))
                name = str(creator.get("lastName") or creator.get("name") or "")
                if name.strip():
                    names.update(_recall_terms(name.split()[-1]))
        score = len(terms & _recall_terms(" ".join(words)))
        identity_match = bool(terms & names or any(value and value.casefold() in literal for value in [*identifiers, *titles]))
        ranked[paper["paper_id"]] = (score, {
            "paper_id": paper["paper_id"], "citation": paper["citation"], "doi": paper.get("doi"),
            "stable_id": paper.get("stable_id"), "project_citation_keys": keys,
            "reading_status": paper.get("status"), "metadata_status": paper.get("metadata_status"),
            "sources": sources, "identity_matched": identity_match,
        })
    return ranked


def _recall_card_level(card):
    locator = card["locator"]
    location = json.dumps(locator, ensure_ascii=False).casefold()
    if any(word in location for word in ("abstract", "摘要", "metadata", "题录")):
        return "abstract_or_metadata"
    if type(locator.get("pdf_page")) is int and locator["pdf_page"] > 0:
        return "fulltext"
    if locator.get("pdf_pages") and all(type(p) is int and p > 0 for p in locator["pdf_pages"]):
        return "fulltext"
    original = {"section", "sections", "page", "pages", "paragraph", "paragraphs",
                "table", "tables", "figure", "figures", "equation", "equations"}
    return "fulltext" if any(locator.get(key) for key in original) else "unverified_location"


def recall_project(root=None, *, question, limit=5, paper_ids=None):
    """Read existing, hash-checked knowledge without refreshing or writing state."""
    from paper_studio.references import library_store
    require(isinstance(question, str) and 0 < len(question.strip()) <= 8000, "请提供至多 8000 字的问题。")
    require(type(limit) is int and 1 <= limit <= 20, "知识卡返回数量须在 1 至 20 之间。")
    item = _bound(root)
    knowledge = path_value(item["knowledge_root"])
    pointer = knowledge / "CURRENT.json"
    before = _read(pointer, 65536) if pointer.exists() else None
    current, catalog, cards = library_store._load_current(knowledge)
    summary = _read_state(item)
    base = {**summary, "schema": "paper-studio.literature-recall.v1", "question": question,
            "read_only": True, "source_refresh": False, "network_requests": 0, "answer_model_requests": 0,
            "retrieval": "local_lexical_verified_cards",
            "matching_cards": [], "catalog_matches": [], "pending_cards": [],
            "gaps_entry": str(Path(summary["local_entry"]).with_name("GAPS.md")) if summary["local_entry"] else None}
    if current is None:
        require(before is None and summary["local_version"] is None and not pointer.exists() and _bound(root) == item,
                "当前知识版本在读取期间变化，请重新读取。")
        return {**base, "status": "knowledge_not_initialized", "query_status": "no_current_knowledge",
                "next_action": "此项目尚无已归纳版本。需要补料时，在本项目明确请求同步文献并整理知识卡。"}
    project_id = item["scope"]["project_id"]
    require(current["project_id"] == catalog.get("project_id") == project_id
            and catalog.get("schema") == library_store.SCHEMA, "当前知识内容属于另一项目或格式无效。")
    require(summary["local_version"] == current["version"]
            and summary["local_manifest_sha256"] == current["manifest_sha256"], "知识库正在更新，请重新读取当前版本。")
    saved_scope = catalog.get("scope")
    require(isinstance(saved_scope, dict) and saved_scope.get("project_id") == project_id,
            "知识库来源的项目身份不匹配。")
    for key in ("zotero_collection_keys", "drive_folder_ids"):
        require(isinstance(saved_scope.get(key), list) and set(saved_scope[key]) <= set(item["scope"][key]),
                "当前知识库包含未绑定的文献来源。")
    papers = catalog.get("papers")
    require(isinstance(papers, list) and all(isinstance(p, dict) and isinstance(p.get("paper_id"), str)
            and isinstance(p.get("citation"), str) for p in papers), "知识库文章目录格式无效。")
    paper_map = {p["paper_id"]: p for p in papers}
    require(len(paper_map) == len(papers), "知识库文献编号重复。")
    supplied = list(dict.fromkeys(paper_ids or []))
    require(len(supplied) <= 20 and set(supplied) <= set(paper_map), "指定的文献编号须属于本项目。")
    approved, pending, card_ids = [], [], set()
    for card in cards:
        require(isinstance(card, dict) and isinstance(card.get("card_id"), str)
                and card["card_id"] not in card_ids and card.get("paper_id") in paper_map,
                "知识卡身份或所属文献无效。")
        card_ids.add(card["card_id"])
        require(all(isinstance(card.get(key), str) and card[key].strip() for key in ("question", "answer", "verified_by"))
                and isinstance(card.get("locator"), dict) and card["locator"]
                and isinstance(card.get("source_sha256"), str) and re.fullmatch(r"[a-f0-9]{64}", card["source_sha256"]),
                "知识卡缺少原文位置、来源版本或核验记录。")
        paper = paper_map[card["paper_id"]]
        require(not paper.get("sha256") or paper["sha256"] == card["source_sha256"],
                "知识卡的原文版本与文章记录不一致。")
        level = _recall_card_level(card)
        status = card.get("claim_status", "verified")
        require(status in {"verified", "inference", "unverified"}, "知识卡核验状态无效。")
        (approved if status == "verified" and level == "fulltext" else pending).append(card)
    directory = knowledge / "versions" / current["version"]
    metadata = _recall_papers(catalog, question, supplied)
    scores = {card["card_id"]: score for score, card in _card_matches(
        directory, question, supplied, cards=approved, tokenizer=_recall_terms)}
    ranked = []
    for card in approved:
        if card["paper_id"] not in metadata:
            continue
        score = scores.get(card["card_id"], 0) + metadata[card["paper_id"]][0]
        if score:
            ranked.append((metadata[card["paper_id"]][1]["identity_matched"], score, card))
    ranked.sort(key=lambda row: (-row[0], -row[1], row[2]["card_id"]))
    base["matching_cards"] = [{**card, "evidence_level": "fulltext",
                               "source": metadata[card["paper_id"]][1]} for _, _, card in ranked[:limit]]
    base["catalog_matches"] = [record for score, record in sorted(
        metadata.values(), key=lambda row: (-row[1]["identity_matched"], -row[0], row[1]["paper_id"])) if score > 0][:limit]
    pending_scores = _card_matches(directory, question, supplied, cards=pending, tokenizer=_recall_terms)
    base["pending_cards"] = [{"card_id": card["card_id"], "paper_id": card["paper_id"],
                              "question": card["question"], "claim_status": card.get("claim_status", "verified"),
                              "locator": card["locator"], "evidence_level": _recall_card_level(card)}
                             for _, card in pending_scores[:limit]]
    require(((_read(pointer, 65536) if pointer.exists() else None) == before) and _bound(root) == item,
            "项目绑定或当前知识版本在读取期间变化，请重新读取。")
    return {**base, "status": "cards_found" if ranked else "no_matching_cards",
            "query_status": "cards_found" if ranked else "no_matching_cards",
            "verified_card_count": len(approved), "total_card_count": len(cards),
            "next_action": ("先用已核知识卡及其条件回答，涉及新用途或争议时回原文位置核对。"
                            if ranked else "当前已归纳卡没有匹配结论。可先看 GAPS.md，再明确提出补查问题。")}


def _select(catalog, question, supplied, matches=()):
    rows = catalog["papers"]
    if supplied:
        chosen = list(dict.fromkeys(supplied))
        require(len(chosen) <= 20 and set(chosen) <= {p["paper_id"] for p in rows},
                "所选 paper_id 须属于本项目，每次最多 20 篇。")
        return chosen
    terms = _terms(question)
    scores = {}
    for weight, card in matches:
        scores[card["paper_id"]] = max(weight, scores.get(card["paper_id"], 0))
    def score(paper):
        words = " ".join(str(paper.get(k, "")) for k in ("citation", "paper_id", "doi", "sections", "keywords"))
        return -len(terms & _terms(words)) - scores.get(paper["paper_id"], 0), paper["paper_id"]
    ranked = sorted(rows, key=score)
    if len(ranked) > 20:
        ranked = [p for p in ranked if score(p)[0] < 0]
        require(ranked, "项目有超过 20 篇文献，题名匹配不足。请从目录选择 --paper-id 或缩小问题。")
    return [p["paper_id"] for p in ranked[:20]]


def operate(root=None, *, question=None, paper_ids=None, additions=None, evidence_k=4, cards_only=False, drive_listing=None):
    from paper_studio.references import library_store
    item = _bound(root)
    private = Path(item["state_root"])
    with library_store.library_lock(private, ".project-sync.lock"):
        item = _bound(root)
        listing = None
        if item.get("connector_folder") and item["scope"]["drive_folder_ids"]:
            from paper_studio.references.library_observation import read_listing, request_listing
            if not drive_listing:
                return {**_read_state(item), **request_listing(item)}
            listing = read_listing(item, path_value(drive_listing))
        else:
            require(drive_listing is None, "当前连接自行读取 Drive，不能混用外部目录回执。")
        summary, zrows, drows = _sync(item, additions, listing)
        if question is None:
            return summary
        from paper_studio.references import corpus_runtime, library_sources
        require(isinstance(question, str) and question.strip(), "请提供检索问题。")
        directory = Path(summary["local_entry"]).parent
        catalog = json.loads(_read(directory / "catalog.json", library_store.MAX_BYTES))
        matches = _card_matches(directory, question, paper_ids)
        summary["matching_cards"] = [card for _, card in matches[:20]]
        if cards_only:
            return {**summary, "query_status": "cards_found" if matches else "no_matching_cards"}
        selected = _select(catalog, question, paper_ids, matches)
        if not selected:
            return {**summary, "query_status": "no_candidates", "selected_paper_ids": []}
        job = private / "questions" / uuid.uuid4().hex
        job.mkdir(parents=True, mode=0o700)
        prepared = library_sources.prepare_question_bundle(item["scope"], item, catalog, selected, job,
                                                            zotero_snapshot=zrows, drive_listing=drows)
        if not prepared["fulltext_count"]:
            return {**summary, "query_status": "no_verified_fulltext", "selected_paper_ids": selected,
                    "issues": prepared["issues"]}
        output = job / "evidence.json"
        receipt = corpus_runtime.query(prepared["bundle"], question, cache_dir=private / "paperqa-cache",
                                       output=output, evidence_k=evidence_k)
        return {**summary, "query_status": "evidence_found" if receipt["evidence"] else "no_evidence",
                "selected_paper_ids": prepared["selected_paper_ids"], "candidate_paper_ids": selected,
                "local_bundle": prepared["bundle"], "fulltext_count": prepared["fulltext_count"],
                "issues": prepared["issues"], "receipt": str(output), "evidence": receipt["evidence"]}


def _emit(value):
    print(json.dumps(value, ensure_ascii=False, indent=2), flush=True)


def _successful(result, query=False):
    current = result.get("status") == "local_only" or (
        result.get("status") == "synced" and result.get("common_version") == result.get("local_version"))
    return current and (not query or result.get("query_status") in {"cards_found", "evidence_found"})


def connector_publication(root, receipt_path, *, render=False):
    from paper_studio.references import library_connector, library_store
    item = _bound(root)
    require(item.get("connector_folder"), "该工程没有使用 Codex 的 Drive 文件夹绑定。")
    private = Path(item["state_root"])
    with library_store.library_lock(private, ".project-sync.lock"):
        state = _read_state(item)
        require(state["local_entry"], "请先同步本项目全部来源。")
        receipt = json.loads(_read(path_value(receipt_path), 32 * 1024 * 1024))
        options = {"state_root": private / "connector-publication", "folder_id": item["connector_folder"], "receipt": receipt}
        version_dir = Path(state["local_entry"]).parent
        if render:
            return library_connector.connector_render(item["scope"], version_dir, **options)
        cloud = library_connector.connector_confirm(item["scope"], version_dir, **options)
        require(cloud.get("status") == "synced" and cloud.get("sync_complete") and cloud.get("published_current")
                and cloud.get("bytes_readback_verified") and cloud["project_id"] == state["project_id"]
                and cloud["stable_version"] == cloud["version"] == state["local_version"]
                and cloud["stable_manifest_sha256"] == cloud["manifest_sha256"] == state["local_manifest_sha256"],
                "Drive 文件或长期导航的读回校验未完成。")
        shared = {key: cloud[key] for key in ("project_id", "version", "manifest_sha256", "entry_url",
                                               "entry_file_id", "stable_entry_url", "stable_entry_file_id")}
        _atomic(private / "shared.json", canonical(shared) + b"\n")
        return {**_read_state(item), "status": "synced", "cloud": cloud}


def _run(args):
    try:
        if args.command == "bind":
            fields = vars(args).copy()
            for key in ("command", "action_handler", "project_root"):
                fields.pop(key)
            handler = extend_project if fields.pop("extend") else bind_project
            _emit(handler(args.project_root, **fields))
            return 0
        if args.command == "status":
            _emit(_read_state(_bound(args.project_root)))
            return 0
        if args.command == "recall":
            _emit(recall_project(args.project_root, question=args.question, limit=args.limit, paper_ids=args.paper_ids))
            return 0
        if args.command in ("drive-render", "drive-confirm"):
            _emit(connector_publication(args.project_root, args.receipt, render=args.command == "drive-render"))
            return 0
        if args.command == "cache-drive":
            from paper_studio.references.library_drive_cache import cache_pdf
            _emit(cache_pdf(_bound(args.project_root), args.file_id, path_value(args.pdf)))
            return 0
        if args.command == "follow":
            require(args.interval >= 10, "复查间隔至少 10 秒。")
            if _bound(args.project_root).get("connector_folder"):
                _emit({"status": "codex_follow_required", "interval": args.interval,
                       "next_action": "在本次活动 Codex 会话定时执行完整同步，使用已连接的 Drive 同步和读回每个新版本。"})
                return 2
            while True:
                try:
                    _emit(operate(args.project_root))
                except ERRORS as error:
                    _emit({"status": "refresh_failed", "error": str(error)})
                time.sleep(args.interval)
        additions = getattr(args, "additions", None)
        value = json.loads(_read(path_value(additions), 16 * 1024 * 1024)) if additions else None
        result = operate(args.project_root, question=getattr(args, "question", None),
                         paper_ids=getattr(args, "paper_ids", None), additions=value,
                         evidence_k=getattr(args, "evidence_k", 4), cards_only=getattr(args, "cards_only", False),
                         drive_listing=getattr(args, "drive_listing", None))
        _emit(result)
        return 0 if _successful(result, args.command == "ask") else 1
    except KeyboardInterrupt:
        return 130
    except ERRORS as error:
        advice = getattr(error, "next_action", None)
        print(str(error) + (" " + advice if advice else ""), file=sys.stderr)
        return 1


def add_project_commands(commands):
    for name in ("bind", "sync", "status", "ask", "recall", "follow", "cache-drive", "drive-render", "drive-confirm"):
        sub = commands.add_parser(name)
        sub.add_argument("--project-root", type=Path, help="默认从当前工程目录定位已绑定的文献库")
        sub.set_defaults(action_handler=_run)
        if name == "bind":
            sub.add_argument("--extend", action="store_true", help="给现有项目追加新的来源范围或启用 Drive 共享")
            for flag in ("project-id", "paper-root", "state-root", "connection-config", "fulltext-registry"):
                sub.add_argument("--" + flag)
            sub.add_argument("--project-bibliography", help="按本篇 BibTeX 或书目索引精确筛选共享的 Zotero 来源")
            sub.add_argument("--connector-folder", help="使用当前 Codex 的 Drive 连接，指定可发布的项目文件夹 ID")
            sub.add_argument("--zotero-collection", dest="zotero_collections", action="append")
            sub.add_argument("--drive-folder", dest="drive_folders", action="append")
            sub.add_argument("--zotero-host", choices=("auto", "native", "windows"))
            sub.add_argument("--publish", action="store_true", help="每次同步时发布至本项目已配置的 Drive References")
            sub.add_argument("--share-excerpt-paper-id", dest="share_excerpt_paper_ids", action="append")
        if name == "sync":
            sub.add_argument("--additions", type=Path, help="本轮追加的已审核文献或知识卡 JSON")
        if name in ("sync", "ask"):
            sub.add_argument("--drive-listing", type=Path, help="当前 Codex 连接本轮读取的 Drive 目录回执")
        if name == "ask":
            sub.add_argument("--question", required=True)
            sub.add_argument("--paper-id", dest="paper_ids", action="append")
            sub.add_argument("--evidence-k", type=int, default=4)
            sub.add_argument("--cards-only", action="store_true", help="按问题查已整理知识卡与原文定位")
        if name == "recall":
            sub.add_argument("--question", required=True)
            sub.add_argument("--paper-id", dest="paper_ids", action="append")
            sub.add_argument("--limit", type=int, default=5, help="只读当前归纳，返回 1 至 20 张相关知识卡")
        if name == "follow":
            sub.add_argument("--interval", type=int, default=300, help="前台复查间隔（秒）")
        if name in ("drive-render", "drive-confirm"):
            sub.add_argument("--receipt", required=True, type=Path)
        if name == "cache-drive":
            sub.add_argument("--file-id", required=True)
            sub.add_argument("--pdf", required=True, type=Path)
