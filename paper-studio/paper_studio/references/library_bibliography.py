"""Select project bibliography members from already scoped Zotero observations."""
from __future__ import annotations

from copy import deepcopy
import hashlib
import json
from pathlib import Path
import re

from paper_studio.bootstrap.workspace import _read, no_links
from paper_studio.references import corpus
from paper_studio.references.zotero_bibtex import doi_value, normalized, parse_bibtex

INDEX_SCHEMA = "paper-editor.reference-index.v1"
FILTER_SCHEMA = "paper-studio.project-bibliography-filter.v1"
MAX_BYTES = 8 * 1024 * 1024
MAX_REFERENCES = 5000
PROVENANCE_FIELDS = {
    "schema", "library", "project_id", "project_revision", "retrieved_at", "retrieved_at_exact_preflight",
    "status", "server_id_sha256", "scope_sha256", "library_writes", "full_library_items_inventory",
    "subtree_expansion", "source_read", "pagination_complete", "request_count",
}


def _year(value):
    match = re.search(r"(?<![0-9])((?:18|19|20|21)[0-9]{2})(?![0-9])", str(value or ""))
    return match[1] if match else None


def _doi(value, strict=False):
    cleaned = doi_value(value or "")
    if not cleaned:
        return None
    try:
        return corpus.doi(cleaned)
    except ValueError:
        if strict:
            raise ValueError("The selected project bibliography contains an invalid DOI")
        return None


def _reference(key, doi, metadata):
    corpus.require(isinstance(key, str) and key.strip(), "Each project reference needs its citation key")
    corpus.require(isinstance(metadata, dict), "Project bibliography metadata must be an object")
    title = metadata.get("title")
    corpus.require(title is None or isinstance(title, str), "Project reference title must be text")
    return {"project_citation_key": key, "doi": _doi(doi or metadata.get("doi"), strict=True),
            "title": title, "normalized_title": normalized(title or ""), "year": _year(metadata.get("year"))}


def load_bibliography(path, binding=None):
    """Read a current literal BibTeX file or the native project reference index."""
    path = no_links(Path(path))
    if binding:
        roots = [no_links(Path(binding[key])) for key in ("project_root", "paper_root") if binding.get(key)]
        corpus.require(roots and any(path.is_relative_to(root) for root in roots),
                       "Project bibliography must belong to the bound research or writing root")
    raw = _read(path, MAX_BYTES)
    if path.suffix.lower() == ".bib":
        entries = parse_bibtex(raw.decode("utf-8-sig"))
        references = [_reference(row["key"], row["fields"].get("doi"), row["fields"]) for row in entries]
        kind = "bibtex"
    else:
        value = json.loads(raw)
        corpus.require(isinstance(value, dict) and value.get("schema") == INDEX_SCHEMA
                       and isinstance(value.get("entries"), list), "Unsupported project reference index")
        if binding and value.get("project_id") is not None:
            corpus.require(value["project_id"] == binding["scope"]["project_id"],
                           "Project reference index belongs to another project")
        references = [_reference(row.get("project_citation_key"), row.get("doi"), row.get("metadata"))
                      for row in value["entries"]]
        kind = INDEX_SCHEMA
    corpus.require(0 < len(references) <= MAX_REFERENCES, "Select a bounded nonempty project bibliography")
    unique = {}
    for reference in references:
        key = reference["project_citation_key"]
        corpus.require(key not in unique or unique[key] == reference,
                       "One project citation key has conflicting bibliography entries")
        unique[key] = reference
    return {"kind": kind, "sha256": hashlib.sha256(raw).hexdigest(),
            "references": list(unique.values())}


def _matches(reference, items):
    doi = reference["doi"]
    by_doi = [key for key, item in items.items() if doi and _doi(item.get("data", {}).get("DOI")) == doi]
    if by_doi:
        return by_doi, "doi"
    title, year = reference["normalized_title"], reference["year"]
    if not title or not year:
        return [], "insufficient_identity"
    exact = []
    for key, item in items.items():
        data = item.get("data", {})
        # An explicitly different DOI signals a version or metadata conflict.
        if doi and data.get("DOI") and _doi(data.get("DOI")) != doi:
            continue
        if normalized(data.get("title") or "") == title and _year(data.get("date", data.get("year"))) == year:
            exact.append(key)
    return exact, "title_year"


def filter_snapshot(scope, binding, snapshot):
    """Intersect real collection membership with the current project's bibliography."""
    if not binding.get("project_bibliography"):
        return snapshot
    if snapshot is None:
        return None
    scope = corpus.scope_value(scope)
    corpus.receipt_project(snapshot, scope, "Zotero")
    corpus.require(snapshot.get("pagination_complete", True) is True, "Zotero snapshot is incomplete")
    membership, items = corpus.zotero_rows(snapshot)
    roots = set(scope["zotero_collection_keys"])
    corpus.require(set(membership) == roots, "Zotero bibliography selection needs every exact bound collection")
    member_keys = {key for members in membership.values() for key in members}
    corpus.require(member_keys <= set(items), "Zotero snapshot does not contain every observed member")
    corpus.require(set(items) <= member_keys, "Zotero snapshot contains items outside the selected collections")
    bibliography = load_bibliography(binding["project_bibliography"], binding)
    matched, ambiguous, missing, selected = [], [], [], set()
    for reference in bibliography["references"]:
        keys, basis = _matches(reference, items)
        record = {"project_citation_key": reference["project_citation_key"], "match_basis": basis,
                  "doi": reference["doi"], "title": reference["title"], "year": reference["year"]}
        if len(keys) == 1:
            selected.add(keys[0])
            matched.append({**record, "item_key": keys[0]})
        elif keys:
            ambiguous.append({**record, "candidate_item_keys": sorted(keys), "status": "manual_review_required"})
        else:
            missing.append({**record, "doi": reference["doi"], "title": reference["title"],
                            "year": reference["year"], "status": "not_found_in_observed_scope"})
    output = {key: deepcopy(snapshot[key]) for key in PROVENANCE_FIELDS if key in snapshot}
    output["collections"] = [deepcopy(row) for row in snapshot.get("collections", []) if row.get("key") in roots]
    output["collection_parent_keys"] = {
        root: [key for key in members if key in selected] for root, members in membership.items()}
    output["selected_items"] = [deepcopy(items[key]) for key in sorted(selected)]
    if "parent_keys" in snapshot:
        output["parent_keys"] = sorted(selected)
    output["project_bibliography_filter"] = {
        "schema": FILTER_SCHEMA, "project_id": scope["project_id"],
        "bibliography_kind": bibliography["kind"], "bibliography_sha256": bibliography["sha256"],
        "source_snapshot_sha256": hashlib.sha256(corpus.canonical(snapshot)).hexdigest(),
        "reference_count": len(bibliography["references"]), "selected_item_count": len(selected),
        "matched_reference_count": len(matched), "matched": matched, "ambiguous": ambiguous, "missing": missing,
        "filter_applied_after_complete_source_observation": True,
        "global_library_absence_verified": False,
    }
    return output
