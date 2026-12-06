"""Corpus receipt identity and actual offline native retrieval regression tests."""
import importlib.metadata
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from paper_studio.bootstrap.workspace import digest, encoded
from paper_studio.references import corpus_retrieve as retrieve

try:
    import pypdf
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject
except ImportError:
    pypdf = None


def pdf(path, pages):
    writer = pypdf.PdfWriter()
    font = DictionaryObject({NameObject("/Type"): NameObject("/Font"),
                             NameObject("/Subtype"): NameObject("/Type1"),
                             NameObject("/BaseFont"): NameObject("/Helvetica")})
    for text in pages:
        page = writer.add_blank_page(width=612, height=792)
        page[NameObject("/Resources")] = DictionaryObject({
            NameObject("/Font"): DictionaryObject({NameObject("/F1"): writer._add_object(font)})})
        stream = DecodedStreamObject()
        escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        stream.set_data(("BT /F1 12 Tf 50 740 Td (" + escaped + ") Tj ET").encode("ascii"))
        page[NameObject("/Contents")] = writer._add_object(stream)
    with path.open("wb") as output:
        writer.write(output)


@unittest.skipIf(pypdf is None, "pypdf is needed to create the synthetic PDF")
class CorpusRetrievalTests(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name).resolve()
        self.bundle = self.root / "bundle"
        (self.bundle / "chat").mkdir(parents=True)
        (self.bundle / "local").mkdir()
        self.source = self.root / "fixture.pdf"
        pdf(self.source, ["The beacon signal is blue. Timing uses a synthetic clock.",
                          "The reference experiment measures green lamps for a synthetic control."])
        self.row = {"paper_id": "P1", "citation": "Synthetic fixture, 2026",
                    "path": str(self.source), "sha256": digest(self.source.read_bytes()),
                    "doi": None, "stable_id": "synthetic:P1", "legal_basis": "locally generated fixture",
                    "fulltext_verified": True, "share_excerpt": True}
        self.paper = {key: self.row[key] for key in ("paper_id", "citation", "sha256", "doi", "stable_id", "share_excerpt")}
        self.paper["status"] = "fulltext"
        self.index = {"project_id": "synthetic-project", "project_revision": "r01", "papers": [self.paper]}
        self.save()
        self.cache = self.root / "cache"

    def save(self, rows=None):
        self.index["corpus_sha256"] = retrieve.corpus_digest(self.index)
        (self.bundle / "chat/reading-index.json").write_bytes(encoded(self.index))
        rows = [self.row] if rows is None else rows
        (self.bundle / "local/selected-fulltexts.json").write_bytes(encoded(rows))

    def query(self, output="result.json", **kwargs):
        return retrieve.query(self.bundle, "What color is the beacon signal?",
                              engine_scripts=self.root / "no-engine", cache_dir=self.cache,
                              output=self.root / 'public' / output, **kwargs)

    def test_metadata_only_writes_specific_gap_without_loading_engine(self):
        self.paper["status"] = "metadata_only"
        self.save(rows=[])
        result = self.query()
        self.assertEqual(result["status"], "fulltext_required")
        self.assertEqual(result["evidence"], [])
        self.assertEqual(result["issues"][0]["needed"], "verified_fulltext")
        self.assertFalse(result["scientific_support_verified"])
        self.assertNotIn(str(self.root), json.dumps(result))

    def test_membership_identity_and_root_digest_are_checked(self):
        for field, change in [("citation", "Different citation"), ("sha256", "0" * 64),
                              ("stable_id", "synthetic:other"), ("paper_id", "other")]:
            original = self.row[field]
            self.row[field] = change
            self.save()
            with self.assertRaises(ValueError):
                self.query()
            self.row[field] = original
        self.save()
        self.paper["citation"] = "Unregistered index edit"
        (self.bundle / "chat/reading-index.json").write_bytes(encoded(self.index))
        with self.assertRaisesRegex(ValueError, "identity changed"):
            self.query()

    def test_excerpt_permissions_must_match_and_default_to_locator_only(self):
        for invalid in (True, "true", 1):
            self.paper["share_excerpt"] = False
            self.row["share_excerpt"] = invalid
            self.save()
            with self.assertRaisesRegex(ValueError, "excerpt permissions differ"):
                self.query()
        self.row.pop("share_excerpt")
        self.paper.pop("share_excerpt")
        self.save()
        _, public, selected = retrieve.load_inputs(self.bundle)
        self.assertFalse(selected["P1"].get("share_excerpt", False))
        self.assertFalse(public["P1"].get("share_excerpt", False))

    def test_cli_error_details_are_actionable_and_never_replay_private_messages(self):
        details = retrieve.error_details(retrieve.RetrievalError("OUTPUT_EXISTS", "Choose a new output receipt"))
        self.assertEqual(details["code"], "OUTPUT_EXISTS")
        self.assertTrue(details["next_action"])
        details = retrieve.error_details(ValueError("private-folder/secret-source.pdf"))
        self.assertNotIn("private-folder", json.dumps(details))
        self.assertEqual(retrieve.error_details(ImportError("private dependency"))["code"], "DEPENDENCY_UNAVAILABLE")

    def test_txt_is_an_explicit_page_gap(self):
        text = self.root / "source.txt"
        text.write_text("A textual source without PDF page mapping.")
        self.row.update(path=str(text), sha256=digest(text.read_bytes()))
        self.paper["sha256"] = self.row["sha256"]
        self.save()
        result = self.query()
        self.assertEqual(result["status"], "fulltext_required")
        self.assertEqual(result["issues"][0]["status"], "unsupported_page_locator")

    def test_existing_receipt_and_input_cache_aliases_are_preserved(self):
        result = self.root / "public/result.json"
        result.parent.mkdir()
        result.write_bytes(b"existing author result")
        with self.assertRaisesRegex(ValueError, "new output"):
            self.query()
        self.assertEqual(result.read_bytes(), b"existing author result")
        with self.assertRaisesRegex(ValueError, "Cache must be separate"):
            retrieve.query(self.bundle, "Question", engine_scripts=self.root / "none",
                           cache_dir=self.root, output=self.root / "public/another.json")

    def test_cache_cannot_be_shipped_with_public_evidence(self):
        for cache in (self.bundle / "chat/cache", self.root / "public",
                      self.root / "public/nested-cache"):
            with self.assertRaisesRegex(ValueError, "public output directories"):
                retrieve.query(self.bundle, "question", engine_scripts=self.root / "none",
                               cache_dir=cache, output=self.root / "public/new.json")

    def test_scanned_and_encrypted_pdf_gaps_keep_other_papers(self):
        self.cache.mkdir()
        blank = self.root / "scan.pdf"
        writer = pypdf.PdfWriter()
        writer.add_blank_page(width=612, height=792)
        with blank.open("wb") as stream:
            writer.write(stream)
        row = {**self.row, "path": str(blank), "sha256": digest(blank.read_bytes())}
        with self.assertRaises(retrieve.PageTextUnavailable) as error:
            retrieve.page_manifest(row, self.cache)
        self.assertEqual(error.exception.status, "page_text_missing")
        encrypted = self.root / "encrypted.pdf"
        writer.encrypt("synthetic-password")
        with encrypted.open("wb") as stream:
            writer.write(stream)
        row = {**self.row, "path": str(encrypted), "sha256": digest(encrypted.read_bytes())}
        with self.assertRaises(retrieve.PageTextUnavailable) as error:
            retrieve.page_manifest(row, self.cache)
        self.assertEqual(error.exception.status, "encrypted_pdf")

    def test_page_cache_reuse_avoids_reparse_and_refuses_changed_text(self):
        self.cache.mkdir()
        manifest, reused = retrieve.page_manifest(self.row, self.cache)
        self.assertFalse(reused)
        with patch.object(pypdf, "PdfReader", side_effect=AssertionError("PDF reparse")):
            again, reused = retrieve.page_manifest(self.row, self.cache)
        self.assertTrue(reused)
        self.assertEqual(manifest["page_cache_sha256"], again["page_cache_sha256"])
        cache = Path(manifest["page_cache_path"])
        value = json.loads(cache.read_text())
        value["pages"][0]["text"] = "Altered page text"
        cache.write_bytes(encoded(value))
        with self.assertRaisesRegex(ValueError, "page text changed"):
            retrieve.page_manifest(self.row, self.cache)

    def test_changed_source_refuses_before_pdf_parser(self):
        self.cache.mkdir()
        self.source.write_bytes(self.source.read_bytes() + b"changed")
        with patch.object(pypdf, "PdfReader", side_effect=AssertionError("Wrong source parsed")):
            with self.assertRaisesRegex(ValueError, "bytes changed"):
                retrieve.page_manifest(self.row, self.cache)

    def native_scripts(self):
        scripts = os.environ.get("PAPERQA_ENGINE_SCRIPTS")
        if not scripts:
            self.skipTest("Set PAPERQA_ENGINE_SCRIPTS in the pinned PaperQA environment")
        try:
            importlib.metadata.version("paper-qa")
        except importlib.metadata.PackageNotFoundError:
            self.skipTest("Run this test in the installed PaperQA environment")
        return Path(scripts)

    def test_native_mixed_excerpt_permission_keeps_restricted_text_private(self):
        scripts = self.native_scripts()
        private = self.root / "private-source.pdf"
        marker = "Restricted synthetic violet observatory."
        pdf(private, [marker])
        restricted = {**self.row, "paper_id":"PRIVATE", "stable_id":"synthetic:private",
                      "citation":"Selected private fixture", "path":str(private),
                      "sha256":digest(private.read_bytes())}
        restricted.pop("share_excerpt")
        self.index["papers"].append({key:value for key,value in restricted.items()
                                     if key in self.paper} | {"status":"fulltext"})
        self.save([self.row, restricted])
        result = retrieve.query(self.bundle, "beacon observatory violet signal",
                                engine_scripts=scripts, cache_dir=self.cache,
                                output=self.root / "public/mixed.json", evidence_k=4)
        private_entries = [entry for entry in result["evidence"] if entry["paper_id"] == "PRIVATE"]
        allowed_entries = [entry for entry in result["evidence"] if entry["paper_id"] == "P1"]
        self.assertTrue(private_entries and allowed_entries)
        self.assertTrue(all(entry["excerpt_access"] == "locator_only" and "excerpt" not in entry
                            and "citation" not in entry for entry in private_entries))
        self.assertTrue(all(entry["excerpt_access"] == "allowed" and entry["excerpt"]
                            for entry in allowed_entries))
        self.assertNotIn(marker, json.dumps(result))
        self.assertEqual(result["network_requests"], 0)
        self.assertEqual(result["answer_model_requests"], 0)

    def test_native_retrieval_real_pdf_pages_no_network_or_model(self):
        scripts = self.native_scripts()
        rows = [self.row]
        for key, encrypted in (("P2", False), ("P3", True)):
            path = self.root / (key + ".pdf")
            writer = pypdf.PdfWriter()
            writer.add_blank_page(width=612, height=792)
            if encrypted:
                writer.encrypt("synthetic-password")
            with path.open("wb") as stream:
                writer.write(stream)
            row = {**self.row, "paper_id":key, "stable_id":"synthetic:"+key,
                   "path":str(path), "sha256":digest(path.read_bytes())}
            rows.append(row)
            self.index["papers"].append({key:value for key,value in row.items()
                                         if key in self.paper} | {"status":"fulltext"})
        self.save(rows)
        question = "信标是什么颜色？ beacon signal blue"
        first = retrieve.query(self.bundle, question, engine_scripts=Path(scripts),
                               cache_dir=self.cache, output=self.root / "public/first.json", evidence_k=2)
        second = retrieve.query(self.bundle, question, engine_scripts=Path(scripts),
                                cache_dir=self.cache, output=self.root / "public/second.json", evidence_k=2)
        self.assertEqual(first["status"], "retrieved")
        self.assertEqual(first["network_requests"], 0)
        self.assertEqual(first["answer_model_requests"], 0)
        self.assertEqual(first["engine_version"], "2026.8.12")
        self.assertEqual(second["page_caches_reused"], 1)
        self.assertEqual(second["native_index_mode"], "reloaded_native_2026_index")
        self.assertEqual(first["evidence"], second["evidence"])
        self.assertTrue(first["query_hint"])
        self.assertEqual({item["status"] for item in first["issues"]}, {"encrypted_pdf", "page_text_missing"})
        for entry in first["evidence"]:
            self.assertTrue(1 <= entry["pdf_page"] <= 2)
            actual = pypdf.PdfReader(self.source).pages[entry["pdf_page"] - 1].extract_text()
            self.assertIn(entry["excerpt"], actual)
            self.assertEqual(entry["source_sha256"], self.row["sha256"])
            self.assertLessEqual(len(entry["excerpt"]), retrieve.EXCERPT_CHARS)
        self.assertNotIn(str(self.root), json.dumps(first, ensure_ascii=False))


if __name__ == "__main__":
    unittest.main()


