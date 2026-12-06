"""Bounded editable mathematical rich text in an existing native text body.

This writes DrawingML text runs with native superscript/subscript baselines.
It does not create an Office Math equation or convert TeX, and does not introduce
media, relationships, namespace directives, fields or executable objects.
"""
from __future__ import annotations

import math
import re

A = "http://schemas.openxmlformats.org/drawingml/2006/main"
XML = "http://www.w3.org/XML/1998/namespace"
FIELDS = {"text", "font_size", "font_family", "bold", "italic", "color", "baseline"}
MAX_TEXT = 20_000


def _xml_text(value):
    return isinstance(value, str) and all(
        c in "\t\r\n" or 0x20 <= ord(c) <= 0xD7FF
        or 0xE000 <= ord(c) <= 0xFFFD or 0x10000 <= ord(c) <= 0x10FFFF
        for c in value)


def validate_math_text(operation):
    """Validate all content before a source or candidate is touched."""
    target = operation["target"]
    if "part" in target or target.get("path", "") not in ("", ".", "p:txBody", "/p:txBody"):
        raise ValueError("math_text must address an existing shape or its p:txBody")
    paragraphs = operation.get("paragraphs")
    if not isinstance(paragraphs, list) or not 1 <= len(paragraphs) <= 100:
        raise ValueError("math_text requires 1..100 paragraphs")
    index = operation.get("paragraph_index")
    if index is not None and (type(index) is not int or not 0 <= index < 10000):
        raise ValueError("paragraph_index must be a nonnegative native paragraph index")
    count = 0
    for paragraph in paragraphs:
        if not isinstance(paragraph, dict) or set(paragraph) != {"runs"}:
            raise ValueError("Each math_text paragraph requires exactly runs")
        runs = paragraph["runs"]
        if not isinstance(runs, list) or not 1 <= len(runs) <= 256:
            raise ValueError("Each math_text paragraph requires 1..256 runs")
        for run in runs:
            if not isinstance(run, dict) or set(run) - FIELDS or not _xml_text(run.get("text")):
                raise ValueError("math_text runs accept bounded text and explicit native text styles")
            count += len(run["text"])
            if count > MAX_TEXT:
                raise ValueError("math_text exceeds the 20000-character budget")
            size = run.get("font_size", 12)
            if isinstance(size, bool) or not isinstance(size, (int, float)) or not math.isfinite(size) or not 1 <= size <= 400:
                raise ValueError("font_size must be finite points in 1..400")
            family = run.get("font_family", "Cambria Math")
            if not _xml_text(family) or not 1 <= len(family) <= 128 or any(ord(c) < 32 for c in family):
                raise ValueError("font_family must contain 1..128 visible XML characters")
            if any(type(run[k]) is not bool for k in ("bold", "italic") if k in run):
                raise ValueError("bold and italic must be boolean")
            if "color" in run and (not isinstance(run["color"], str) or not re.fullmatch("[0-9A-Fa-f]{6}", run["color"])):
                raise ValueError("color must be six hexadecimal RGB digits")
            if "baseline" in run and (type(run["baseline"]) is not int or not -100000 <= run["baseline"] <= 100000):
                raise ValueError("baseline must be a native integer in -100000..100000")


def _children(node):
    return [child for child in node.childNodes if child.nodeType == child.ELEMENT_NODE]


def _child(node, namespace, name):
    return next((n for n in _children(node) if n.namespaceURI == namespace and n.localName == name), None)


def apply_math_text(node, operation):
    """Replace specified paragraph content while retaining frame, IDs and style."""
    body = node if node.localName == "txBody" else next(
        (n for n in _children(node) if n.localName == "txBody"), None)
    if body is None:
        raise ValueError("math_text requires an existing native text body")
    paragraphs = [p for p in _children(body) if p.namespaceURI == A and p.localName == "p"]
    start = operation.get("paragraph_index")
    if start is not None and start + len(operation["paragraphs"]) > len(paragraphs):
        raise ValueError("math_text paragraph_index range exceeds existing paragraphs")
    replaced = paragraphs if start is None else paragraphs[start:start + len(operation["paragraphs"])]
    templates = replaced or [None]
    doc = body.ownerDocument

    def element(name):
        return doc.createElementNS(A, "a:" + name)

    new_paragraphs = []
    for index, spec in enumerate(operation["paragraphs"]):
        old = templates[min(index, len(templates) - 1)]
        paragraph = element("p")
        ppr = _child(old, A, "pPr") if old is not None else None
        endpr = _child(old, A, "endParaRPr") if old is not None else None
        template = old.getElementsByTagNameNS(A, "rPr")[0] if old is not None and old.getElementsByTagNameNS(A, "rPr") else None
        if ppr is not None:
            paragraph.appendChild(ppr.cloneNode(True))
        for spec_run in spec["runs"]:
            run, props = element("r"), template.cloneNode(True) if template is not None else element("rPr")
            # An omitted script returns to the baseline, preventing inheritance
            # from the source's first run from silently superscripting all text.
            props.setAttribute("baseline", str(spec_run.get("baseline", 0)))
            for key, attribute in (("font_size", "sz"), ("bold", "b"), ("italic", "i")):
                if key in spec_run:
                    value = round(spec_run[key] * 100) if key == "font_size" else int(spec_run[key])
                    props.setAttribute(attribute, str(value))
            if "font_family" in spec_run:
                for name in ("latin", "ea", "cs"):
                    font = _child(props, A, name)
                    if font is None:
                        font = element(name)
                        # Typeface nodes precede hyperlink and extension nodes.
                        order = {"latin": 0, "ea": 1, "cs": 2, "sym": 3, "hlinkClick": 4, "hlinkMouseOver": 5, "rtl": 6, "extLst": 7}
                        anchor = next((c for c in _children(props) if order.get(c.localName, -1) > order[name]), None)
                        props.insertBefore(font, anchor)
                    font.setAttribute("typeface", spec_run["font_family"])
            if "color" in spec_run:
                fill = element("solidFill")
                color = element("srgbClr")
                color.setAttribute("val", spec_run["color"].upper())
                fill.appendChild(color)
                old_fills = [c for c in _children(props) if c.localName in {"noFill", "solidFill", "gradFill", "blipFill", "pattFill", "grpFill"}]
                if old_fills:
                    props.replaceChild(fill, old_fills[0])
                    for other in old_fills[1:]:
                        props.removeChild(other)
                else:
                    # DrawingML CT_TextCharacterProperties element order.
                    anchor = next((c for c in _children(props) if c.localName not in {"ln"}), None)
                    props.insertBefore(fill, anchor)
            run.appendChild(props)
            text = element("t")
            text.setAttributeNS(XML, "xml:space", "preserve")
            text.appendChild(doc.createTextNode(spec_run["text"]))
            run.appendChild(text)
            paragraph.appendChild(run)
        if endpr is not None:
            paragraph.appendChild(endpr.cloneNode(True))
        new_paragraphs.append(paragraph)
    anchor = replaced[0] if replaced else None
    for paragraph in new_paragraphs:
        body.insertBefore(paragraph, anchor)
    for paragraph in replaced:
        body.removeChild(paragraph)
    return {"representation": "editable_math_rich_text", "office_math_equation": False,
            "paragraphs_written": len(new_paragraphs),
            "paragraph_index": start, "run_count": sum(len(p["runs"]) for p in operation["paragraphs"])}
