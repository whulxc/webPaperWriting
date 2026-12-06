import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from zipfile import ZipFile

from management.paper_submission_check import SCHEMA, check
from paper_studio.bootstrap.handoff import INPUT_SCHEMA, create_handoff
from paper_studio.bootstrap.workspace import BootstrapError, digest, encoded, initialize


class SubmissionSelectionTests(TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name).resolve()
        self.paper = self.root / "PaperWriting"
        self.project = "synthetic-selection"
        initialize(project_root=self.root, paper_root=self.paper, project_id=self.project,
                   project_name="Synthetic submission", target_venue="Synthetic")
        self.main = self.paper / "manuscript" / "main.tex"
        self.main.parent.mkdir(exist_ok=True)
        self.main.write_text(r"The frozen threshold was 3. See \cite{fixture}.", encoding="utf-8")
        self.bib = self.paper / "references" / "example.bib"
        self.bib.parent.mkdir(exist_ok=True)
        self.bib.write_text("@misc{fixture, title={Synthetic fixture}}\n", encoding="utf-8")
        (self.paper / "old-supplement.tex").write_text("Retired appendix")
        frozen = self.root / "result.json"
        frozen.write_bytes(encoded({"threshold": 3}))
        self.spec = {"schema": INPUT_SCHEMA, "project_id": self.project, "change_id": "accepted",
                     "title": "Frozen synthetic threshold", "summary": "Synthetic workflow fixture",
                     "sources": [{"path": "result.json", "sha256": digest(frozen.read_bytes()), "role": "experiment_summary"}],
                     "evidence": [{"id": "threshold", "kind": "verified_experiment", "statement": "Frozen value",
                                   "sources": [{"path": "result.json", "locator": {"json_pointer": "/threshold"}}]}],
                     "impacts": {"claims": [], "figures": [], "sections": []}}
        receipt = create_handoff(project_root=self.root, paper_root=self.paper, project_id=self.project,
                                 spec=self.spec, expected_previous="absent")
        self.selection = {"schema": SCHEMA, "project_id": self.project, "revision": "accepted-r2",
                          "members": [{"path": "manuscript/main.tex", "archive_path": "main.tex", "sha256": digest(self.main.read_bytes())},
                                      {"path": "references/example.bib", "sha256": digest(self.bib.read_bytes())}],
                          "claims": [{"manuscript": "manuscript/main.tex", "sentence": "The frozen threshold was {value}.",
                                      "handoff_path": receipt["manifest_relative_path"],
                                      "handoff_sha256": receipt["material_revision"], "evidence_id": "threshold"}]}
        self.output = self.root / "accepted.zip"

    def save(self):
        raw = encoded(self.selection)
        (self.paper / "selection.json").write_bytes(raw)
        return digest(raw)

    def archive(self):
        return check(self.paper, "selection.json", expected=self.save(), output=self.output)

    def test_author_list_excludes_retired_supplement_retry_reuses_same_bytes(self):
        report = self.archive()
        self.assertTrue(report["ok"])
        self.assertFalse(report["zip"]["reused"])
        self.assertEqual(report["literal_citation_keys_checked"], 1)
        with ZipFile(self.output) as package:
            self.assertEqual(package.namelist(), ["main.tex", "references/example.bib"])
            self.assertEqual(package.read("main.tex"), self.main.read_bytes())
        self.assertTrue(self.archive()["zip"]["reused"])

    def test_replacing_author_list_requires_another_pin(self):
        original = self.save()
        old = self.paper / "old-supplement.tex"
        self.selection["members"].append({"path": old.name, "sha256": digest(old.read_bytes())})
        self.save()
        with self.assertRaisesRegex(ValueError, "changed after"):
            check(self.paper, "selection.json", expected=original, output=self.output)
        self.assertFalse(self.output.exists())

    def test_current_code_value_cannot_replace_frozen_experiment(self):
        self.main.write_text(r"The frozen threshold was 2. See \cite{fixture}.", encoding="utf-8")
        self.selection["members"][0]["sha256"] = digest(self.main.read_bytes())
        result = self.archive()
        self.assertEqual(result["issues"][0]["code"], "claim_mismatch")
        self.assertIn("accepted-r2", result["codex_prompt"])
        self.assertFalse(self.output.exists())
        self.assertIn("was 2", self.main.read_text())

    def test_comment_or_example_cannot_supply_a_frozen_sentence(self):
        self.main.write_text(
            "The frozen threshold was 2.\n% The frozen threshold was 3.\n"
            "\\begin{verbatim}\nThe frozen threshold was 3.\n\\end{verbatim}\n",
            encoding="utf-8",
        )
        self.selection["members"][0]["sha256"] = digest(self.main.read_bytes())
        self.assertEqual(self.archive()["issues"][0]["code"], "claim_mismatch")
        self.assertFalse(self.output.exists())

    def test_commented_duplicate_and_escaped_percent_in_prose(self):
        self.main.write_text(
            r"100\% observed. The frozen threshold was 3. \\% The frozen threshold was 3." "\n"
            r"% Another note with \cite{omitted}." "\n" r"See \citeauthor{second}.",
            encoding="utf-8",
        )
        self.bib.write_text("@misc{fixture,title={One}} @misc{second,title={Two}}\n", encoding="utf-8")
        for member, path in zip(self.selection["members"], (self.main, self.bib)):
            member["sha256"] = digest(path.read_bytes())
        result = self.archive()
        self.assertTrue(result["ok"], result["issues"])
        self.assertEqual(result["literal_citation_keys_checked"], 1)

    def test_fabricated_key_and_stale_member_do_not_publish(self):
        self.save()
        self.main.write_text(r"The frozen threshold was 3. See \citep[cf.][]{unknown}. % \cite{ignore}", encoding="utf-8")
        result = check(self.paper, "selection.json")
        self.assertEqual([issue["code"] for issue in result["issues"]], ["member_changed", "unresolved_literal_citations"])
        self.assertEqual(result["issues"][-1]["keys"], ["unknown"])

    def test_mismatched_project_and_nonfrozen_proof(self):
        self.selection["project_id"] = "another-paper"
        with self.assertRaisesRegex(ValueError, "Project identity"):
            self.archive()
        self.selection["project_id"] = self.project
        self.selection["claims"][0]["handoff_sha256"] = "0" * 64
        result = self.archive()
        self.assertEqual(result["issues"][0]["code"], "claim_evidence_unavailable")
        self.assertIn("threshold", result["codex_prompt"])
        self.assertFalse(self.output.exists())

    def test_archive_paths_and_existing_output_are_protected(self):
        self.selection["members"][1]["archive_path"] = "MAIN.TEX"
        with self.assertRaisesRegex(ValueError, "Duplicated"):
            self.archive()
        self.selection["members"][1]["archive_path"] = "../other.bib"
        with self.assertRaises(BootstrapError):
            self.archive()
        self.selection["members"][1]["archive_path"] = "example.bib"
        self.output.write_bytes(b"Existing user output")
        with self.assertRaisesRegex(ValueError, "different ZIP"):
            self.archive()
        self.assertEqual(self.output.read_bytes(), b"Existing user output")

    def test_missing_proof_preserves_citation_and_encoding_diagnostics(self):
        claim = self.selection["claims"][0]
        claim["evidence_id"] = "pending-decision"
        self.bib.write_bytes(b"@article{bad,\xff}")
        result = self.archive()
        codes = {issue["code"] for issue in result["issues"]}
        self.assertTrue({"member_changed", "text_encoding_unreadable", "unresolved_literal_citations",
                         "claim_evidence_unavailable"} <= codes)
        self.assertIn("pending-decision", result["codex_prompt"])
        self.assertFalse(self.output.exists())

    def test_display_precision_soft_wrap_and_supported_biblatex_key(self):
        from decimal import Decimal
        from management.paper_submission_check import claim_matches, citation_issues
        self.assertTrue(claim_matches("The score\n was 0.950.", "The score was {value}.", Decimal("0.95")))
        self.assertFalse(claim_matches("The score was 3.1.", "The score was {value}.", 3))
        self.assertFalse(claim_matches("The score was 95%.", "The score was {value}%.", Decimal("0.95")))
        self.assertFalse(claim_matches("The score was 3. The score was 2.", "The score was {value}.", 3))
        self.assertEqual(citation_issues({"main.tex": r"\Citet{x} \citenum{x}",
                                          "main.bbl": r"\entry{x}{article}{}"}), (1, []))

    def test_archiving_requires_accepted_inventory_hash(self):
        self.save()
        with self.assertRaisesRegex(ValueError, "author"):
            check(self.paper, "selection.json", output=self.output)
