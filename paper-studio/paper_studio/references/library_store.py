"""Append-only project literature catalog with immutable local editions."""
from __future__ import annotations

from copy import deepcopy
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import tempfile

from paper_studio.bootstrap.workspace import _atomic, _read, no_links
from paper_studio.references.corpus import (
    canonical, doi, drive_rows, receipt_project, require, scope_value, source_value,
    text, zotero_rows,
)

SCHEMA = "paper-studio.literature-library.v1"
MANIFEST_SCHEMA = "paper-studio.literature-library-manifest.v1"
SHA = re.compile(r"[a-f0-9]{64}")
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}")
MAX_BYTES = 32 * 1024 * 1024
GENERATED_NAMES = {"reading-index.json", "manifest.json", "cards.jsonl", "current.json",
                   "start_here.md", "gaps.md"}
GENERATED_PATTERN = re.compile(r"knowledge-(?:[a-f0-9]{64}-|entry-[a-f0-9]{64}(?:[.]|$)|current-[a-f0-9]{24}[.]md$)")
SOURCE_FIELDS = {
    "zotero": ("kind", "item_key", "collection_key", "attachment_key"),
    "drive": ("kind", "file_id", "parent_id"),
}


@contextmanager
def library_lock(root, name=".library-refresh.lock"):
    """Hold an OS-managed process lock; a crashed process cannot leave it held."""
    root = no_links(Path(root))
    require(isinstance(name, str) and name not in {"", ".", ".."}
            and Path(name).name == name and "/" not in name and "\\" not in name,
            "Use a literal library lock filename")
    root.mkdir(parents=True, exist_ok=True)
    path = no_links(root / name)
    descriptor = os.open(path, os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0), 0o600)
    acquired = False
    try:
        info = os.fstat(descriptor)
        require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1, "Library lock must be a regular file")
        if os.name == "nt":
            import msvcrt
            if info.st_size == 0:
                os.write(descriptor, b"\0")
            os.lseek(descriptor, 0, os.SEEK_SET)
            try:
                msvcrt.locking(descriptor, msvcrt.LK_NBLCK, 1)
            except OSError as error:
                raise ValueError("Library lock is held by another active operation") from error
        else:
            import fcntl
            try:
                fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as error:
                raise ValueError("Library lock is held by another active operation") from error
        acquired = True
        yield
    finally:
        if acquired:
            if os.name == "nt":
                os.lseek(descriptor, 0, os.SEEK_SET)
                msvcrt.locking(descriptor, msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(descriptor, fcntl.LOCK_UN)
        os.close(descriptor)


def checksum(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def _scope_binding(scope):
    return {key: value for key, value in scope.items() if key != "project_revision"}


def _source_key(source):
    if source["kind"] == "zotero":
        return "zotero:user:0:" + source.get("attachment_key", source["item_key"])
    return "drive:" + source["file_id"]


def _selector(source):
    return {key: source[key] for key in SOURCE_FIELDS[source["kind"]] if key in source}


def _normal_doi(value):
    try:
        return doi(value or None)
    except ValueError:
        return None


def _observations(scope, snapshot, listing):
    """Require receipts for every bound root before constructing any edition."""
    roots = scope["zotero_collection_keys"]
    require(not roots or snapshot is not None, "Bound Zotero source is unavailable")
    require(not scope["drive_folder_ids"] or listing is not None, "Bound Drive source is unavailable")
    if snapshot is not None:
        receipt_project(snapshot, scope, "Zotero")
        require(snapshot.get("subtree_expansion") is not True, "Select explicit Zotero collections")
        require(snapshot.get("pagination_complete", True) is True, "Incomplete Zotero source")
        instance = snapshot.get("server_id_sha256")
        require(instance is None or isinstance(instance, str) and SHA.fullmatch(instance),
                "Invalid Zotero database instance identity")
    membership, items = zotero_rows(snapshot)
    require(not set(membership) - set(roots), "Zotero receipt contains an unbound collection")
    require(set(roots) <= set(membership), "A bound Zotero collection is missing")
    required_items = {key for root in roots for key in membership[root]}
    require(required_items <= set(items), "Zotero snapshot is missing selected collection items")
    require(not set(items) - required_items, "Zotero snapshot includes items outside selected collections")
    files = drive_rows(listing, scope)
    listed_folders = {folder["folder_id"] for folder in (listing or {}).get("folders", [])}
    require(set(scope["drive_folder_ids"]) == listed_folders, "A bound Drive folder is missing")
    observed, excluded = {}, []
    for key in sorted(required_items):
        item = items[key]
        data = item.get("data", {})
        require(type(item.get("version")) is int and item["version"] >= 0, "Zotero item version is missing")
        collections = sorted(root for root in roots if key in membership[root])
        identity = _normal_doi(data.get("DOI"))
        selected = {"kind": "zotero", "item_key": key, "collection_key": collections[0]}
        source = source_value(selected, scope, membership, items, files, identity)
        source["collection_keys"] = collections
        for field in ("date", "publicationTitle", "creators", "citationKey"):
            if field in data:
                source[field] = deepcopy(data[field])
        observed[_source_key(source)] = source
    for key, (parent, item) in sorted(files.items()):
        require(item.get("parents") == [parent] and item.get("trashed") is False,
                "Drive item is unavailable or outside its selected parent")
        mime = item.get("mimeType", "")
        filename = item.get("name", "")
        if (mime in {"application/vnd.google-apps.folder", "application/vnd.google-apps.shortcut"}
                or filename.casefold() in GENERATED_NAMES or GENERATED_PATTERN.match(filename.casefold())
                or Path(filename).suffix.lower() not in {".pdf", ".txt", ".html", ".htm", ".docx"}
                and mime != "application/vnd.google-apps.document"):
            excluded.append({"file_id": key, "reason": "non_literature_or_generated"})
            continue
        require(isinstance(filename, str) and filename, "Drive file name is missing")
        require(isinstance(item.get("version"), str) and item["version"].isdigit(), "Drive file version is missing")
        source = {"kind": "drive", "file_id": key, "parent_id": parent,
                  **{field: item[field] for field in (
                      "name", "mimeType", "version", "modifiedTime", "size", "sha256Checksum", "md5Checksum"
                  ) if field in item}}
        for field, pattern in (("sha256Checksum", SHA), ("md5Checksum", re.compile(r"[a-fA-F0-9]{32}"))):
            require(field not in source or isinstance(source[field], str) and pattern.fullmatch(source[field]),
                    "Drive checksum metadata is invalid")
        source["source_metadata_sha256"] = checksum(item)
        observed[_source_key(source)] = source
    return observed, membership, items, files, excluded


def paper_sources(catalog, paper_id):
    """Return all explicit source observations without changing stored papers."""
    rows = [paper for paper in catalog["papers"] if paper["paper_id"] == paper_id]
    require(len(rows) == 1, "Unknown or ambiguous paper identity")
    sources = {canonical(source): source for source in rows[0]["sources"]}
    for link in catalog.get("source_links", []):
        if link["paper_id"] == paper_id:
            sources[canonical(link["source"])] = link["source"]
    return [deepcopy(sources[key]) for key in sorted(sources)]


def _default_paper(source):
    key = _source_key(source)
    identity = source.get("doi")
    title = source.get("title") or source.get("name") or key
    citation = title
    if source["kind"] == "zotero":
        citation += (" (" + str(source["date"]) + ")") if source.get("date") else ""
    else:
        citation += " [Drive 文件题名，题录待核]"
    paper = {"paper_id": "paper-" + hashlib.sha256(key.encode()).hexdigest()[:20],
             "citation": citation, "doi": identity, "stable_id": key,
             "status": "metadata_only", "metadata_status": "observed_unverified",
             "sources": [deepcopy(source)]}
    if source.get("sha256Checksum"):
        paper["sha256"] = source["sha256Checksum"]
    return paper


def _link(paper_id, source):
    return {"paper_id": paper_id, "source_key": _source_key(source),
            "observation_sha256": checksum(source), "source": deepcopy(source)}


def _add_conflict(catalog, kind, **details):
    value = {"kind": kind, **details, "status": "requires_review"}
    value["conflict_id"] = "conflict-" + checksum(value)[:24]
    if not any(row["conflict_id"] == value["conflict_id"] for row in catalog["conflicts"]):
        catalog["conflicts"].append(value)


def _add_paper(catalog, paper):
    require(not any(row["paper_id"] == paper["paper_id"] for row in catalog["papers"]),
            "Paper identity collides with an existing record")
    catalog["papers"].append(paper)
    for source in paper["sources"]:
        catalog["source_links"].append(_link(paper["paper_id"], source))


def _observed_sources(catalog):
    result = {}
    for link in catalog["source_links"]:
        result.setdefault(link["source_key"], []).append(link)
    return result


def _ingest_observations(catalog, observed):
    links = _observed_sources(catalog)
    for key, source in sorted(observed.items()):
        known = links.get(key, [])
        if known:
            if not any(row["observation_sha256"] == checksum(source) for row in known):
                _add_conflict(catalog, "source_changed", source_key=key,
                              paper_ids=sorted({row["paper_id"] for row in known}),
                              observed=deepcopy(source))
            continue
        sha = source.get("sha256Checksum")
        candidates = [paper for paper in catalog["papers"] if sha and paper.get("sha256") == sha]
        identities = {paper.get("doi") for paper in candidates if paper.get("doi")}
        require(len(identities) <= 1, "The same source bytes have conflicting paper identities")
        if len(candidates) == 1:
            catalog["source_links"].append(_link(candidates[0]["paper_id"], source))
        else:
            _add_paper(catalog, _default_paper(source))
    for key, known in links.items():
        if key not in observed:
            _add_conflict(catalog, "source_not_in_current_listing", source_key=key,
                          paper_ids=sorted({row["paper_id"] for row in known}))


def _ingest_citation_links(catalog, snapshot):
    summary = (snapshot or {}).get("project_bibliography_filter")
    if summary is None:
        return
    from paper_studio.references.library_bibliography import FILTER_SCHEMA
    require(summary.get("schema") == FILTER_SCHEMA and summary.get("project_id") == catalog["project_id"]
            and isinstance(summary.get("bibliography_sha256"), str)
            and SHA.fullmatch(summary["bibliography_sha256"]) and isinstance(summary.get("matched"), list),
            "Invalid project bibliography correspondence")
    public_selection = {}
    for category in ("missing", "ambiguous"):
        records = summary.get(category, [])
        require(isinstance(records, list) and all(isinstance(row, dict)
                and isinstance(row.get("project_citation_key"), str) for row in records),
                "Invalid unresolved project bibliography records")
        public_selection[category] = sorted(
            [{key: row.get(key) for key in ("project_citation_key", "title", "year", "doi", "status")}
             for row in records], key=lambda row: row["project_citation_key"])
    public_selection["matched_reference_count"] = len(summary["matched"])
    public_selection["reference_count"] = (len(summary["matched"]) + len(public_selection["missing"])
                                             + len(public_selection["ambiguous"]))
    catalog["bibliography_selection"] = public_selection
    membership, items = zotero_rows(snapshot)
    members = {key for keys in membership.values() for key in keys}
    links = catalog.setdefault("citation_links", [])
    for row in summary["matched"]:
        require(isinstance(row, dict) and isinstance(row.get("project_citation_key"), str)
                and row["project_citation_key"].strip() and row.get("item_key") in members
                and row["item_key"] in items and row.get("match_basis") in {"doi", "title_year"},
                "Project citation correspondence is outside the selected source snapshot")
        for paper in catalog["papers"]:
            sources = [source for source in paper_sources(catalog, paper["paper_id"])
                       if source["kind"] == "zotero" and source["item_key"] == row["item_key"]]
            for source in sources:
                value = {"project_citation_key": row["project_citation_key"], "paper_id": paper["paper_id"],
                         "source_key": _source_key(source), "bibliography_sha256": summary["bibliography_sha256"],
                         "match_basis": row["match_basis"]}
                same = [link for link in links if all(link.get(field) == value[field] for field in
                        ("project_citation_key", "paper_id", "source_key"))]
                if same:
                    continue
                earlier = [link for link in links if link["project_citation_key"] == value["project_citation_key"]
                           and link["paper_id"] != value["paper_id"]]
                if earlier:
                    _add_conflict(catalog, "citation_key_reassignment_requested", proposed=value,
                                  existing_paper_ids=sorted({link["paper_id"] for link in earlier}))
                else:
                    links.append(value)


def _reviewed_paper(value, scope, membership, items, files, observed):
    require(isinstance(value, dict) and not set(value) - {
        "paper_id", "citation", "doi", "stable_id", "project_citation_key", "sources", "fulltext",
    }, "Unsupported reviewed paper fields")
    identity = _normal_doi(value.get("doi"))
    require(identity or value.get("stable_id"), "Reviewed paper requires a DOI or stable identity")
    require(isinstance(value.get("paper_id"), str) and NAME.fullmatch(value["paper_id"]), "Invalid paper ID")
    citation = text(value.get("citation"), "citation")
    selectors = value.get("sources")
    require(isinstance(selectors, list) and selectors, "Reviewed paper needs explicit sources")
    sources = [source_value(_selector(s), scope, membership, items, files, identity) for s in selectors]
    sources = [deepcopy(observed[_source_key(s)]) if _source_key(s) in observed else s for s in sources]
    require(all(_source_key(source) in observed or source.get("attachment_key") for source in sources),
            "Reviewed source is not in the selected source observations")
    result = {"paper_id": value["paper_id"], "citation": citation, "doi": identity,
              "stable_id": value.get("stable_id"), "status": "metadata_only",
              "metadata_status": "reviewed_selection", "sources": sources}
    if value.get("project_citation_key"):
        result["project_citation_key"] = text(value["project_citation_key"], "project_citation_key", 128)
    full = value.get("fulltext")
    if full is not None:
        require(isinstance(full, dict) and full.get("fulltext_verified") is True
                and full.get("legal_basis"), "Reviewed fulltext requires prior verification and source basis")
        require(type(full.get("share_excerpt", False)) is bool, "Invalid excerpt sharing choice")
        raw = _read(no_links(Path(full["path"])), 30 * 1024 * 1024)
        actual = hashlib.sha256(raw).hexdigest()
        require(full.get("sha256") == actual, "Reviewed fulltext changed")
        for source in sources:
            if source["kind"] == "drive":
                require(source.get("sha256Checksum") or source.get("md5Checksum"),
                        "Drive fulltext requires its observed server checksum")
                require(source.get("sha256Checksum", actual) == actual
                        and source.get("md5Checksum", hashlib.md5(raw).hexdigest()).lower() == hashlib.md5(raw).hexdigest(),
                        "Reviewed fulltext differs from the selected Drive version")
        result.update(status="fulltext", sha256=actual, fulltext_verified=True,
                      share_excerpt=full.get("share_excerpt", False))
    return result


def _ingest_additions(catalog, cards, additions, scope, membership, items, files, observed):
    if additions is None:
        return
    require(isinstance(additions, dict) and not set(additions) - {"papers", "cards"}, "Invalid library additions")
    for value in additions.get("papers", []):
        paper = _reviewed_paper(value, scope, membership, items, files, observed)
        existing = next((row for row in catalog["papers"] if row["paper_id"] == paper["paper_id"]), None)
        if existing:
            if existing != paper:
                _add_conflict(catalog, "paper_change_requested", paper_id=paper["paper_id"],
                              proposed=paper)
            continue
        known = _observed_sources(catalog)
        source_keys = [_source_key(source) for source in paper["sources"]]
        old_ids = {link["paper_id"] for key in source_keys for link in known.get(key, [])}
        if old_ids:
            _add_conflict(catalog, "source_already_catalogued", proposed_paper_id=paper["paper_id"],
                          existing_paper_ids=sorted(old_ids), proposed=paper)
            continue
        _add_paper(catalog, paper)
    allowed = {"card_id", "question", "answer", "paper_id", "locator", "source_sha256", "verified_by",
               "keywords", "sections", "conditions", "limitations", "claim_status", "share_excerpt"}
    for value in additions.get("cards", []):
        require(isinstance(value, dict) and not set(value) - allowed, "Unsupported knowledge card fields")
        card = deepcopy(value)
        require(isinstance(card.get("card_id"), str) and NAME.fullmatch(card["card_id"]), "Invalid card ID")
        for field in ("question", "answer", "verified_by"):
            text(card.get(field), field, 12000)
        paper = next((row for row in catalog["papers"] if row["paper_id"] == card.get("paper_id")), None)
        require(paper is not None, "Knowledge card references an unknown paper")
        require(isinstance(card.get("locator"), dict) and card["locator"], "Knowledge card needs an explicit original locator")
        if "pdf_page" in card["locator"]:
            require(type(card["locator"]["pdf_page"]) is int and card["locator"]["pdf_page"] > 0,
                    "Knowledge card PDF page must be a positive actual page")
        source_sha = card.get("source_sha256")
        require(isinstance(source_sha, str) and SHA.fullmatch(source_sha), "Knowledge card needs the reviewed source hash")
        require(not paper.get("sha256") or paper["sha256"] == source_sha, "Card source version differs from selected fulltext")
        for field in ("keywords", "sections"):
            require(field not in card or isinstance(card[field], list)
                    and all(isinstance(x, str) and x.strip() for x in card[field]), "Invalid knowledge card keyword or section")
        require(card.get("claim_status", "verified") in {"verified", "inference", "unverified"}, "Invalid card claim status")
        require("share_excerpt" not in card or type(card["share_excerpt"]) is bool, "Invalid card sharing flag")
        existing = next((row for row in cards if row["card_id"] == card["card_id"]), None)
        if existing is not None:
            if existing != card:
                _add_conflict(catalog, "card_change_requested", card_id=card["card_id"], proposed=card)
            continue
        cards.append(card)


def _entry(catalog, cards):
    lines = ["# 项目文献知识库", "", "项目 " + catalog["project_id"], "",
             "按文献编号查原件，按卡号和关键词读取已整理知识。", "",
             "| 文献编号 | 文章与阅读状态 | 原件入口 |", "| --- | --- | --- |"]
    for paper in catalog["papers"]:
        links = []
        for source in paper_sources(catalog, paper["paper_id"]):
            if source["kind"] == "drive":
                url = "https://drive.google.com/file/d/" + source["file_id"] + "/view"
            else:
                url = "zotero://select/library/items/" + source["item_key"]
            links.append("[" + source["kind"] + "](" + url + ")")
        title = paper["citation"].replace("|", "\\|").replace("\n", " ")
        keys = sorted({link["project_citation_key"] for link in catalog.get("citation_links", [])
                       if link["paper_id"] == paper["paper_id"]})
        if keys:
            title += " [" + ", ".join(keys) + "]"
        lines.append("| " + paper["paper_id"] + " | " + title + " · " + paper["status"] + " | " + " ".join(links) + " |")
    lines += ["", "## 知识卡", ""]
    if not cards:
        lines += ["本轮尚待按问题核原文并追加知识卡。"]
    for card in cards:
        lines += ["", "### " + card["card_id"] + " · " + card["question"], "", card["answer"], "",
                  "来源 " + card["paper_id"] + "，定位 " + json.dumps(card["locator"], ensure_ascii=False)]
        for field, label in (("sections", "论文章节"), ("keywords", "关键词"), ("conditions", "适用条件"),
                             ("limitations", "局限"), ("claim_status", "判断状态"),
                             ("verified_by", "核验记录"), ("source_sha256", "原件 SHA-256")):
            if field in card:
                value = card[field] if isinstance(card[field], str) else json.dumps(card[field], ensure_ascii=False)
                lines += ["", label + " " + value]
    lines += ["", "## 下一步", "", "查看 GAPS.md 处理缺全文、待提炼及来源变化。"]
    return "\n".join(lines) + "\n"


def _gaps(catalog, cards):
    covered = {card["paper_id"] for card in cards}
    lines = ["# 待补知识与来源核对", ""]
    selection = catalog.get("bibliography_selection")
    if selection is not None:
        lines += ["本稿书目 " + str(selection["reference_count"]) + " 条，当前所选范围已精确匹配 "
                  + str(selection["matched_reference_count"]) + " 条。", ""]
        for category, heading in (("missing", "当前所选范围未匹配的本稿题录"),
                                  ("ambiguous", "当前所选范围有歧义的本稿题录")):
            if selection[category]:
                lines += ["## " + heading, ""]
                for row in selection[category]:
                    title = str(row.get("title") or "题名待核").replace("\n", " ")
                    line = "- " + row["project_citation_key"] + " · " + title
                    if row.get("year"):
                        line += "（" + str(row["year"]) + "）"
                    if row.get("doi"):
                        line += " · DOI " + str(row["doi"])
                    lines.append(line)
                lines += [""]
        lines += ["## 已入库文献的知识提炼与来源核对", ""]
    pending_start = len(lines)
    for paper in catalog["papers"]:
        if paper["paper_id"] not in covered:
            lines.append("- " + paper["paper_id"] + " 需要按项目问题核对原文并提炼知识。")
    for conflict in catalog["conflicts"]:
        lines.append("- " + conflict["conflict_id"] + " · " + conflict["kind"] + "，保留既有内容，待复核当前来源。")
    if len(lines) == pending_start:
        lines.append("本次已整理条目均有知识卡。新的研究问题仍可提出文献缺口。")
    return "\n".join(lines) + "\n"


def _load_current(root):
    pointer = root / "CURRENT.json"
    if not pointer.exists():
        return None, None, None
    current = json.loads(_read(pointer, 65536))
    require(isinstance(current, dict) and current.get("schema") == "paper-studio.literature-library-current.v1"
            and re.fullmatch(r"v-[a-f0-9]{24}", current.get("version", "")), "Invalid library pointer")
    directory = no_links(root / "versions" / current["version"])
    raw = _read(directory / "manifest.json", MAX_BYTES)
    require(hashlib.sha256(raw).hexdigest() == current.get("manifest_sha256"), "Current manifest changed")
    manifest = json.loads(raw)
    require(manifest["version"] == current["version"] and manifest["project_id"] == current["project_id"], "Current library identity changed")
    members = {row["path"]: row for row in manifest["files"]}
    require(set(members) == {"catalog.json", "cards.jsonl", "START_HERE.md", "GAPS.md"}, "Library member list changed")
    content = checksum({"project_id": manifest["project_id"], "files": manifest["files"]})
    require(content == manifest.get("content_sha256") and manifest["version"] == "v-" + content[:24],
            "Library content identity changed")
    for name, record in members.items():
        data = _read(directory / name, MAX_BYTES)
        require(len(data) == record["bytes"] and hashlib.sha256(data).hexdigest() == record["sha256"], "Immutable library member changed")
    catalog = json.loads(_read(directory / "catalog.json", MAX_BYTES))
    cards = [json.loads(line) for line in _read(directory / "cards.jsonl", MAX_BYTES).decode().splitlines()]
    return current, catalog, cards


def refresh_library(root, scope, *, zotero_snapshot=None, drive_listing=None, additions=None, allow_scope_extension=False):
    """Append a complete source observation and reviewed additions as one edition."""
    root = no_links(Path(root))
    scope = scope_value(scope)
    observed, membership, items, files, excluded = _observations(scope, zotero_snapshot, drive_listing)
    root.mkdir(parents=True, exist_ok=True)
    with library_lock(root):
        current, catalog, cards = _load_current(root)
        binding = _scope_binding(scope)
        if catalog is None:
            catalog = {"schema": SCHEMA, "project_id": scope["project_id"], "scope": binding,
                       "papers": [], "source_links": [], "conflicts": []}
            cards = []
        previous = catalog["scope"]
        same_identity = all(previous[k] == binding[k] for k in ("project_id", "schema"))
        expanded = allow_scope_extension and same_identity and all(
            set(previous[k]) <= set(binding[k]) for k in ("zotero_collection_keys", "drive_folder_ids"))
        require(catalog["project_id"] == scope["project_id"] and (previous == binding or expanded),
                "Library is bound to a different project or source scope")
        catalog["scope"] = binding
        before = {key: len(catalog[key]) for key in ("papers", "source_links", "conflicts")}
        before["cards"] = len(cards)
        observed_instance = (zotero_snapshot or {}).get("server_id_sha256")
        recorded_instance = catalog.get("zotero_server_id_sha256")
        if recorded_instance is not None:
            require(observed_instance == recorded_instance,
                    "Zotero database instance changed or its identity is missing; retain the original library binding")
        elif observed_instance is not None:
            if any(source["kind"] == "zotero" for paper in catalog["papers"] for source in paper["sources"]):
                _add_conflict(catalog, "legacy_zotero_instance_unverified",
                              observed_server_id_sha256=observed_instance)
            catalog["zotero_server_id_sha256"] = observed_instance
        _ingest_additions(catalog, cards, additions, scope, membership, items, files, observed)
        _ingest_observations(catalog, observed)
        _ingest_citation_links(catalog, zotero_snapshot)
        payloads = {
            "catalog.json": canonical(catalog) + b"\n",
            "cards.jsonl": b"".join(canonical(card) + b"\n" for card in cards),
            "START_HERE.md": _entry(catalog, cards).encode("utf-8"),
            "GAPS.md": _gaps(catalog, cards).encode("utf-8"),
        }
        records = [{"path": name, "bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}
                   for name, raw in sorted(payloads.items())]
        content_sha = checksum({"project_id": scope["project_id"], "files": records})
        version = "v-" + content_sha[:24]
        added = {key: len(catalog[key]) - before[key] for key in ("papers", "source_links", "conflicts")}
        added["cards"] = len(cards) - before["cards"]
        added["sources"] = added.pop("source_links")
        directory = no_links(root / "versions" / version)
        if current and current["version"] == version:
            return {"project_id": scope["project_id"], "version": version, "version_dir": str(directory),
                    "manifest_sha256": current["manifest_sha256"], "added": added, "unchanged": True,
                    "conflicts": deepcopy(catalog["conflicts"]), "excluded": excluded, "cloud_status": "not_checked"}
        manifest = {"schema": MANIFEST_SCHEMA, "project_id": scope["project_id"],
                    "project_revision": scope["project_revision"], "version": version,
                    "content_sha256": content_sha, "files": records}
        payloads["manifest.json"] = canonical(manifest) + b"\n"
        manifest_sha = hashlib.sha256(payloads["manifest.json"]).hexdigest()
        versions = no_links(root / "versions")
        versions.mkdir(exist_ok=True)
        stage = Path(tempfile.mkdtemp(prefix=".library-stage-", dir=versions))
        try:
            for name, raw in payloads.items():
                require(len(raw) <= MAX_BYTES, "Library member exceeds bounded size")
                (stage / name).write_bytes(raw)
            if directory.exists():
                for name, raw in payloads.items():
                    require(_read(directory / name, MAX_BYTES) == raw, "Earlier edition differs; inspect interrupted refresh")
            else:
                os.rename(stage, directory)
            pointer = {"schema": "paper-studio.literature-library-current.v1", "project_id": scope["project_id"],
                       "version": version, "manifest_sha256": manifest_sha}
            _atomic(root / "CURRENT.json", canonical(pointer) + b"\n")
        finally:
            if stage.exists():
                shutil.rmtree(stage)
        return {"project_id": scope["project_id"], "version": version, "version_dir": str(directory),
                "manifest_sha256": manifest_sha, "added": added, "unchanged": False,
                "conflicts": deepcopy(catalog["conflicts"]), "excluded": excluded, "cloud_status": "not_checked"}
