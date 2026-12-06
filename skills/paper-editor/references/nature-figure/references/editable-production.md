# Editable Vector Drawing and Production

The request's *required properties* determine the medium. Never substitute a raster illustration for a request for editable modules, vector paths, text or plots.

## Medium selection

| Need | Preferred source | Verification |
|---|---|---|
| Manuscript scientific schematic with live labels | Native SVG or vector authoring project | XML `<text>`, vector paths, named layers/groups, inspect in SVG editor |
| User-editable architecture/lecture/doctoral figure | PPTX native objects: shapes, connectors, text | PowerPoint can select/edit individual nodes, labels and arrows |
| Reproducible data-driven plot | Code + source data + vector PDF/SVG | Rerun code and compare numbers; not flattened |
| Photographic/instrument imagery | Original raster with separate vector overlays | Original image retained; scale bars/labels editable |
| Concept art for visual direction | Image-generation preview, if requested and permitted | Mark non-evidentiary concept; not a substitute for vector |

## Method schematic as SVG

Use a clear `viewBox` matching physical aspect; group elements semantically (`input`, `expert`, `inference`, `output`, panel groups) with stable IDs. Draw connectors as lines or paths with intentional arrowheads; keep labels as native text in an available font. Where arrows cross, route cleanly and consistently. Use borders only when they encode modules/groups, not for each label. Include an optional hidden/source comment with build metadata, not figures full of watermark text. Keep shapes within the canvas. If exporting to PDF, verify that fonts remain editable/embedded; no claim of full editability when paths were flattened.

Do not merely embed a PNG as an `<image>` spanning the SVG canvas. If intentional raster imagery is part of the science, distinguish that image layer from live annotations. Avoid external web font dependencies; built-in Arial/Helvetica or equivalent when available.

## Method schematic as PPTX

Build every module, arrow, icon and text label as an editable PowerPoint object if the user requests editable shapes. Group related items but preserve independent editability; keep groups reasonably shallow. Use actual connectors and arrange them so box motion does not invalidate line endpoints when supported by the chosen library. Make label locations stable and avoid automatic line wrapping in narrow nodes. Repeated cards use shared geometry and typography. Provide one slide for a one-figure deliverable unless panels or user brief require multiple slides; extra explanatory slides are not a substitute for the figure.

**Important:** An image inserted into PPTX is still an image, even if the containing PPTX is editable as a slide. An SVG inserted as a single object may not be decomposable into native shape elements in all PowerPoint versions. State exactly what is native and what remains a picture or grouped vector asset. Prefer actual native shapes for maximum editability.

## Export workflow

1. Generate source with a deterministic layout specification and stable figure/panel IDs.
2. Export a same-content preview from that actual source; never showcase a separate independently generated picture as if it is the PPTX rendering.
3. Verify every label, arrow route and panel boundary at final print/display size; check page/slide clipping, transparent backgrounds and font substitution.
4. Check semantic completeness against figure brief, mathematical notation and claim ledger.
5. Re-export PDF/PNG preview after edits; old previews are no longer valid.
6. Deliver source + visual preview + concise editability breakdown; if user requested a PPTX, embed page previews in conversation when possible, with a real verified PPTX link. Keep original version and revision changes explicit when working inside paper-editor.

If the assistant cannot build/verify this medium with the current tools, supply a detailed editable layout specification (dimensions, coordinates, labels, path semantics) and clearly state the missing deliverable rather than invent an editable file. The separate ChatGPT slides capability may assist PPTX creation when available; the figure skill supplies the design contract, not a new slide generation engine.


## Native PowerPoint visual calibration

For an existing native PPTX architecture or method figure, follow [the project tool calibration workflow](../../powerpoint-visual-calibration.md). Inspect stable shape IDs and nested groups, apply local native edits, open and save the candidate in Windows Microsoft PowerPoint, and compare its actual selected-slide PNG/PDF with the author-approved master. Review overlays, absolute differences and local regions before the next revision. Preserve each candidate and its input/output hashes. Keep native objects editable throughout the iteration.

## Public build contract and native roundtrip

For an authorized project, discover the selected connection's actual figure build and PPTX operations before choosing a request. Use Python, SVG, TikZ or native PPTX through the admitted engine. Python programs read only declared, project-relative staged inputs and write outputs beneath `PAPER_OUTPUT_DIR`. Record the reproducible dependency lock and actual environment versions for python-pptx, NumPy, Matplotlib, SciPy, Pandas and lxml when used. Do not assume libraries or mount paths from the Chat container exist in the isolated worker.

Retain complete logs, input hashes, the source program, data and an output manifest. A worker failure must expose its actual failure stage and readable stdout/stderr or an authorized log artifact. Keep the failed receipt when a repair creates another attempt. Preserve each independent subpanel and any untransformed native data required for later auditing.

Inspect stable slide/shape/ancestor identities before editing a PPTX. Support local text and style operations, nested transforms, gradients, native freeform paths and connectors through the operation actually returned by the live schema. Editable mathematical rich text uses distinct runs, true baseline properties and strict XML validation. Label it explicitly as rich text unless a native equation object was actually created and inspected.

Every accepted local change is opened and saved by Windows Microsoft PowerPoint, exported as PNG/PDF, inspected at final size, and compared with the prior native source and approved visual master. Retain the COM/process/version receipt and non-target object checks. Exported PDF vector content and retained raster scientific imagery are audited independently.

A cloud-created PPTX is recovered by the actual project binding, Drive file ID and SHA-256 into a new candidate. Completed PPTX/PDF/PNG/SVG/CSV/JSON/Python/TeX/ZIP artifacts use the common controlled Drive Desktop transport when configured. Cloud visibility and byte equality are checked after synchronization. The source and rendered files keep independent exact file IDs and hashes.
