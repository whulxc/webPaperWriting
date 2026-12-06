"""Regression for the native calibration math-run gate and isolated edits."""
from pathlib import Path
import copy
import sys
import unittest
import tempfile
import xml.etree.ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "paper-studio"))
from paper_studio.pptx.build import run_pptx
from paper_studio.pptx.calibration import local_operations
from paper_studio.pptx.document import apply_program, read_package, validate_program
from paper_studio.pptx.inventory import inspect_deck, inspect_shape

A = "http://schemas.openxmlformats.org/drawingml/2006/main"
BASE = {"type": "textbox", "name": "formula", "x": 5, "y": 4, "width": 70, "height": 18,
        "text": "tau\nsecond paragraph\nretained footer",
        "text_style": {"font_family": "Arial", "font_size": 12}}
RUNS = [{"text": "τ̂", "italic": True},
        {"text": "0", "font_size": 8, "baseline": -25000},
        {"text": " = α"},
        {"text": "2", "font_size": 8, "baseline": 30000},
        {"text": " + Δτ", "bold": True, "color": "336699", "font_family": "Cambria Math"}]


class MathematicalTextTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        self.snapshot = self.root / "snapshot"
        self.snapshot.mkdir(parents=True)
        run_pptx(self.snapshot, self.root / "baseline", {"action": "create", "deck": {"slides": [{
            "objects": [{"type": "group", "name": "group", "x": 5, "y": 10, "width": 160, "height": 40,
                         "children": [copy.deepcopy(BASE), {**BASE, "name": "sibling", "x": 90}]}]}]}},
                 {"pptx_job_root": str(self.root)})
        self.source = self.root / "baseline/deck.pptx"
        self.before = inspect_deck(self.source)
        self.target = inspect_shape(self.before, 1, shape_name="formula")["edit_target"]
        self.operation = {"op": "math_text", "target": self.target,
                          "paragraphs": [{"runs": copy.deepcopy(RUNS)}], "paragraph_index": 1}

    def test_native_math_runs_preserve_id_other_paragraphs_and_package(self):
        local_operations({"operations": [self.operation]})
        out = self.root / "candidate.pptx"
        receipt = apply_program(self.source, out, {"operations": [self.operation]}, native_only=True)
        after = inspect_deck(out)
        b = inspect_shape(self.before, 1, shape_name="formula")
        a = inspect_shape(after, 1, shape_name="formula")
        self.assertEqual(a["edit_target"], b["edit_target"])
        self.assertEqual(a["slide_id"], b["slide_id"])
        self.assertEqual(a["bbox_mm"], b["bbox_mm"])
        self.assertEqual(a["text"].split("\n"), ["tau", "τ̂0 = α2 + Δτ", "retained footer"])
        self.assertEqual(a["text_format"]["paragraphs"][0], b["text_format"]["paragraphs"][0])
        self.assertEqual(a["text_format"]["paragraphs"][2], b["text_format"]["paragraphs"][2])
        runs = a["text_format"]["paragraphs"][1]["runs"]
        self.assertEqual([r["properties"]["attributes"]["baseline"] for r in runs],
                         ["0", "-25000", "0", "30000", "0"])
        self.assertEqual(inspect_shape(after, 1, shape_name="sibling"),
                         inspect_shape(self.before, 1, shape_name="sibling"))
        _, oldparts = read_package(self.source)
        _, newparts = read_package(out)
        self.assertEqual(oldparts.keys(), newparts.keys())
        self.assertTrue(all(oldparts[k] == newparts[k] for k in oldparts if k != "ppt/slides/slide1.xml"))
        self.assertEqual(receipt["changes"][0]["mathematical_text"]["representation"], "editable_math_rich_text")

    def test_xml_space_on_native_text_is_allowed_and_references_remain_rejected(self):
        target = {**self.target, "path": "p:txBody/a:p[0]/a:r[0]"}
        xml = f'<a:r xmlns:a="{A}"><a:rPr baseline="-25000"/><a:t xml:space="preserve">τ 0</a:t></a:r>'
        program = {"operations": [{"op": "replace", "target": target, "xml": xml}]}
        validate_program(program)
        local_operations(program)
        apply_program(self.source, self.root / "xmlspace.pptx", program, native_only=True)
        for bad in (
                f'<a:t xmlns:a="{A}" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" r:embed="rId1"/>',
                f'<a:t xmlns:a="{A}" xml:space="bogus"/>',
                f'<a:blip xmlns:a="{A}"/>',
                f'<a:r xmlns:a="{A}"><a:extLst/></a:r>',
                '<m:oMath xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math"/>'):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    local_operations({"operations": [{"op": "replace", "target": target, "xml": bad}]})

    def test_content_validation_rejects_unsafe_or_unbounded_data_before_output(self):
        variants = [
            {"paragraphs": [{"runs": [{"text": "x", "xml": "<p:pic/>"}]}]},
            {"paragraphs": [{"runs": [{"text": "x", "baseline": 100001}]}]},
            {"paragraphs": [{"runs": [{"text": "x", "font_size": float("inf")}]}]},
            {"paragraphs": [{"runs": [{"text": "x\x00"}]}]},
            {"paragraphs": [{"runs": [{"text": "x", "bold": "true"}]}]},
            {"paragraphs": [{"runs": [{"text": "x", "color": "url(evil)"}]}]},
            {"paragraphs": [{"runs": [{"text": "x" * 20001}]}]},
            {"target": {"part": "ppt/slides/slide1.xml"}},
            {"target": {**self.target, "path": "p:nvSpPr"}},
            {"paragraph_index": -1},
        ]
        for changes in variants:
            op = {**self.operation, **changes}
            with self.subTest(changes=list(changes)):
                with self.assertRaises(ValueError):
                    validate_program({"operations": [op]})
        op = {**self.operation, "paragraph_index": 3}
        path = self.root / "badrange.pptx"
        with self.assertRaises(ValueError):
            apply_program(self.source, path, {"operations": [op]})
        self.assertFalse(path.exists())

    def test_calibration_rejects_math_shape_retargeting(self):
        op = {**self.operation, "target": {**self.target, "path": "p:spPr"}}
        with self.assertRaises(ValueError):
            local_operations({"operations": [op]})

if __name__ == "__main__":
    unittest.main()
