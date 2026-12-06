"""Round-trip a literature-assisted memo without changing the engineering checkout."""
import json

import pytest

from paper_studio.references.corpus import SCHEMA, corpus_digest, main
from paper_studio.references.corpus_handoff import HEADER


def setup_files(root):
    bundle = root / "r01"
    (bundle / "chat").mkdir(parents=True)
    paper = {"paper_id": "P1", "status": "fulltext", "sha256": "a" * 64}
    index = {"schema": SCHEMA, "project_id": "example", "project_revision": "input-r01", "papers": [paper]}
    index["corpus_sha256"] = corpus_digest(index)
    (bundle / "chat/reading-index.json").write_text(json.dumps(index), encoding="utf-8")
    evidence = {"schema": "paper-studio.corpus-retrieval.v1", "question": "哪些条件需要验证？",
                **{k: index[k] for k in ("project_id", "project_revision", "corpus_sha256")},
                "evidence": [{"paper_id": "P1", "source_sha256": paper["sha256"], "pdf_page": 2}]}
    path = bundle / "chat/evidence.json"
    path.write_text(json.dumps(evidence, ensure_ascii=False), encoding="utf-8")
    return bundle, path


@pytest.mark.parametrize("direct", [True, False])
def test_memo_handoff_checks_project_revision_and_question(tmp_path, direct):
    bundle, evidence = setup_files(tmp_path)
    source = ["--question", "这个方法的假设是什么？"] if direct else ["--evidence", str(evidence)]
    common = ["--bundle", str(bundle), *source]
    prompt = bundle / "chat/CHAT.md"
    assert main(["brief", *common, "--purpose", "method", "--context", "src/split.py",
                 "--reviews-folder-id", "review-folder", "--output", str(prompt)]) == 0
    content = prompt.read_text(encoding="utf-8")
    assert "src/split.py" in content and "review-folder" in content
    header = next(line for line in content.splitlines() if line.startswith(HEADER))
    received = tmp_path / "reply.md"
    received.write_text(header + "\n\n先核对 P1 的第 2 页与 src/split.py 的划分。", encoding="utf-8")
    verify = ["check-review", *common, "--review", str(received), "--current-revision"]
    assert main([*verify, "input-r01"]) == 0
    assert main([*verify, "input-r02"]) == 1
    if direct:
        assert main(["check-review", "--bundle", str(bundle), "--question", "另一个问题",
                     "--review", str(received), "--current-revision", "input-r01"]) == 1
    else:
        data = json.loads(evidence.read_text(encoding="utf-8"))
        data["question"] = "另一个问题"
        evidence.write_text(json.dumps(data), encoding="utf-8")
        assert main([*verify, "input-r01"]) == 1


@pytest.mark.parametrize("mismatch", ["project", "fulltext", "page", "unapproved_excerpt"])
def test_brief_rejects_mixed_inputs(tmp_path, mismatch):
    bundle, evidence = setup_files(tmp_path)
    data = json.loads(evidence.read_text(encoding="utf-8"))
    if mismatch == "project":
        data["project_id"] = "other"
    elif mismatch == "fulltext":
        data["evidence"][0]["source_sha256"] = "0" * 64
    elif mismatch == "page":
        data["evidence"][0]["pdf_page"] = 0
    else:
        data["evidence"][0].update(excerpt="private fixture text", excerpt_access="allowed")
    evidence.write_text(json.dumps(data), encoding="utf-8")
    prompt = tmp_path / "CHAT.md"
    assert main(["brief", "--bundle", str(bundle), "--evidence", str(evidence), "--purpose", "review",
                 "--output", str(prompt)]) == 1
    assert not prompt.exists()
