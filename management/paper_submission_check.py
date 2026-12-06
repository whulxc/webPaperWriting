"""Validate an author-selected submission and optionally write its exact members to a ZIP.

The selection is a project-local projection of the accepted submission list.
Draft builds remain available independently of submission checks.
"""
from __future__ import annotations

import argparse
from decimal import Decimal
import io
import json
from pathlib import Path, PurePosixPath
import re
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from paper_studio.bootstrap.handoff import SHA, verify_indexed_handoff
from paper_studio.bootstrap.workspace import (
    BootstrapError, _atomic, _private_name, _project_metadata, _read, digest, no_links, relative,
)

from paper_studio.references.zotero_bibtex import uncomment


SCHEMA = "paper-studio.submission-selection.v1"
MAX_MEMBER = 96 * 1024 * 1024
MAX_TOTAL = 256 * 1024 * 1024
CITATION = re.compile(
    r"\\(?:cite|citep|citet|citeauthor|citeyear|citenum|citealp|citealt|autocite|parencite|textcite|footcite|nocite|supercite|smartcite)"
    r"\*?(?:\s*\[[^\]]*\])*\s*\{([^}]+)\}", re.I
)
BIB_ENTRY = re.compile(r"(?:^|(?<=[})]))[ \t]*@(?!comment\b|string\b|preamble\b)[a-z]+\s*[\{(]\s*([^,\s]+)\s*,", re.I | re.M)
BIB_ITEM = re.compile(r"\\bibitem(?:\s*\[[^\]]*\])?\s*\{([^}]+)\}")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def member_path(value):
    name = relative(value)
    require(not any(_private_name(part) or part.startswith(".") for part in PurePosixPath(name).parts),
            "A private path appears in the selection")
    return name


NON_PROSE = re.compile(
    r"\\begin\{(comment|verbatim\*?|lstlisting|minted)\}.*?\\end\{\1\}", re.DOTALL
)


def manuscript_text(text):
    return NON_PROSE.sub("\n", uncomment(text))


NUMBER = re.compile(r"[+-]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][+-]?\d+)?")


def claim_matches(text, pattern, value):
    text = " ".join(text.split())
    pattern = " ".join(pattern.split())
    if isinstance(value, str):
        return text.count(pattern.replace("{value}", value)) == 1
    prefix, suffix = pattern.split("{value}")
    matcher = re.compile(re.escape(prefix) + "(" + NUMBER.pattern + r")(?!\d|[.,]\d)" + re.escape(suffix))
    observed = matcher.findall(text)
    return len(observed) == 1 and Decimal(observed[0]) == Decimal(str(value))


def compare_claim(paper, selection, texts, handoffs, claim):
    where = member_path(claim["manuscript"])
    pattern = claim["sentence"]
    require(where in texts and where.lower().endswith(".tex"), "Select the TeX member containing the claim")
    require(isinstance(pattern, str) and pattern.count("{value}") == 1 and pattern.replace("{value}", "").strip(),
            "Each checked sentence needs identifying text and one {value} marker")
    proof = (member_path(claim["handoff_path"]), claim["handoff_sha256"])
    require(isinstance(proof[1], str) and SHA.fullmatch(proof[1]), "Invalid handoff SHA-256")
    if proof not in handoffs:
        handoffs[proof] = verify_indexed_handoff(paper, selection["project_id"], *proof)
    evidence = next((item for item in handoffs[proof]["evidence"] if item["id"] == claim["evidence_id"]), None)
    require(evidence and evidence["kind"] in {"verified_experiment", "measured_fact"},
            "Use a measured fact or verified experiment from this project")
    index = claim.get("source_index", 0)
    require(type(index) is int and 0 <= index < len(evidence["sources"]), "Invalid source index")
    ref = evidence["sources"][index]
    value = json.loads(ref["excerpt"], parse_float=Decimal) if "json_pointer" in ref["locator"] else ref["excerpt"]
    require(type(value) in (str, int, Decimal) and str(value).strip(), "Choose a single frozen value")
    if not claim_matches(texts[where], pattern, value):
        return {"code": "claim_mismatch", "path": where, "evidence": evidence["id"],
                "expected_sentence": pattern.replace("{value}", str(value)),
                "source_path": ref["path"], "source_sha256": ref["source_sha256"]}
    return None


def compare_claims(paper, selection, texts):
    issues, handoffs = [], {}
    for index, claim in enumerate(selection.get("claims", [])):
        try:
            issue = compare_claim(paper, selection, texts, handoffs, claim)
        except (BootstrapError, OSError, KeyError, TypeError, ValueError) as error:
            details = claim if isinstance(claim, dict) else {}
            issue = {"code": "claim_evidence_unavailable", "claim_number": index + 1,
                     "path": details.get("manuscript"), "evidence": details.get("evidence_id"),
                     "handoff_path": details.get("handoff_path"), "reason": str(error)}
        if issue:
            issues.append(issue)
    return issues


def citation_issues(texts):
    cited, keys = set(), set()
    for name, text in texts.items():
        if name.lower().endswith(".bib"):
            keys.update(BIB_ENTRY.findall(uncomment(text)))
        else:
            keys.update(BIB_ITEM.findall(text))
            if name.lower().endswith(".bbl"):
                keys.update(re.findall(r"\\entry\s*\{([^}]+)\}\s*\{", text))
            for group in CITATION.findall(text):
                cited.update(key.strip() for key in group.split(","))
    cited.discard("*")
    missing = sorted(cited - keys)
    return len(cited), [{"code": "unresolved_literal_citations", "keys": missing}] if missing else []


def check(paper, selection_path, *, expected=None, output=None):
    paper = no_links(Path(paper))
    raw = _read(paper / member_path(selection_path), 2 * 1024 * 1024)
    checksum = digest(raw)
    require(expected is None or expected == checksum, "The selection changed after author review")
    if output is not None:
        require(expected == checksum, "Creating a ZIP requires the author's selected inventory hash")
        output = no_links(Path(output))
        require(output.suffix.lower() == ".zip" and output.parent.is_dir(), "Choose an absolute ZIP in an existing directory")
    selection = json.loads(raw)
    require(isinstance(selection, dict) and selection.get("schema") == SCHEMA, "Unsupported selection")
    project_id = _project_metadata(paper / "PROJECT.yaml").get("project_id")
    require(project_id and selection.get("project_id") == project_id, "Project identity differs from PROJECT.yaml")
    revision = selection.get("revision")
    require(isinstance(revision, str) and revision.strip(), "Specify the manuscript revision")
    members = selection.get("members")
    require(isinstance(members, list) and 0 < len(members) <= 2048, "Select between 1 and 2048 files")
    require(isinstance(selection.get("claims", []), list), "claims must be a list")
    names, sources, texts, issues = set(), set(), {}, []
    buffer = io.BytesIO()
    observed = total = 0
    with ZipFile(buffer, "w", compression=ZIP_DEFLATED) as archive:
        for member in members:
            source = member_path(member["path"])
            name = member_path(member.get("archive_path", source))
            require(isinstance(member.get("sha256"), str) and SHA.fullmatch(member["sha256"]), "Invalid member SHA-256")
            require(name.casefold() not in names and source not in sources, "Duplicated source or ZIP destination")
            require(output is None or output != paper / source, "Output ZIP also selected as input")
            names.add(name.casefold())
            sources.add(source)
            try:
                data = _read(paper / source, MAX_MEMBER)
            except FileNotFoundError:
                issues.append({"code": "missing_member", "path": source})
                continue
            total += len(data)
            observed += 1
            require(total <= MAX_TOTAL, "Selected package exceeds 256 MiB")
            if digest(data) != member["sha256"]:
                issues.append({"code": "member_changed", "path": source})
            if source.lower().endswith((".tex", ".bib", ".bbl")):
                try:
                    text = data.decode("utf-8-sig")
                except UnicodeDecodeError:
                    issues.append({"code": "text_encoding_unreadable", "path": source, "expected": "UTF-8"})
                else:
                    texts[source] = text if source.lower().endswith(".bib") else manuscript_text(text)
            if output is not None:
                info = ZipInfo(name, (1980, 1, 1, 0, 0, 0))
                info.compress_type = ZIP_DEFLATED
                info.create_system = 3
                info.external_attr = 0o100644 << 16
                archive.writestr(info, data)
    for name in names:
        require(not any(str(parent) in names for parent in PurePosixPath(name).parents),
                "A ZIP destination conflicts with another member's directory")
    cited, citation_errors = citation_issues(texts)
    issues.extend(citation_errors)
    issues.extend(compare_claims(paper, selection, texts))
    report = {"ok": not issues, "project_id": project_id, "revision": revision, "selection_sha256": checksum,
              "members_checked": observed, "bytes_checked": total, "literal_citation_keys_checked": cited,
              "selected_claim_count": len(selection.get("claims", [])), "sentence_support_review": "separate_author_review",
              "independent_compilation": "not_run", "dependency_closure": "requires_independent_build", "issues": issues}
    if issues:
        report["codex_prompt"] = (f"请在项目 {project_id} 为基稿 {revision} 核对以下投稿材料，"
                                  f"将证据和来源增量补回原 PaperWriting 并返回交接编号。{json.dumps(issues, ensure_ascii=False)}")
    elif output is not None:
        data = buffer.getvalue()
        reused = False
        try:
            _atomic(output, data, exclusive=True)
        except FileExistsError:
            require(_read(output, MAX_TOTAL + 4 * 1024 * 1024) == data, "A different ZIP already exists")
            reused = True
        report["zip"] = {"path": str(output), "sha256": digest(data), "reused": reused}
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--paper-root", type=Path, required=True)
    parser.add_argument("--selection", required=True, help="Project-relative author-selected JSON inventory")
    parser.add_argument("--expected-sha256", help="Inventory digest pinned by the author review or its handoff")
    parser.add_argument("--zip", type=Path, help="Optional absolute destination; a different existing ZIP is preserved")
    args = parser.parse_args(argv)
    try:
        report = check(args.paper_root, args.selection, expected=args.expected_sha256, output=args.zip)
    except (OSError, KeyError, TypeError, ValueError, BootstrapError) as error:
        report = {"ok": False, "error": str(error)}
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
