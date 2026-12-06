---
name: nature-figure
description: "Design, make, revise and audit scientific figures for Nature-family and IEEE papers. Supports Fig.1 overview schematics, editable SVG/PPTX methodology diagrams, localization and signal-processing illustrations, data plots, multi-panel experiment figures, captions, scientific-integrity checking, bilingual labels and figure-to-Results alignment. Trigger: 科研绘图、论文绘图、Nature Figure、Figure 1、方法示意图、实验图、可编辑 SVG、PPTX、论文图审查、figure redesign."
---

# Nature Figure for ChatGPT — Scientific Evidence → Figure Design → Editable Delivery

本目录的原创适配指南采用 Apache-2.0，完整条款见 [LICENSE](../../LICENSE)，第三方与来源边界见 [NOTICE](../../NOTICE) 及下列 provenance。

A custom ChatGPT adaptation inspired by open-source Nature figure design workflows. It is **not** the unmodified upstream skill and **not** official Springer Nature guidance; see [provenance](references/provenance.md). Do not claim installing this skill installs a plotting runtime, creates a new image-generation model, grants repository/Drive access, or changes an existing project.

## 0. Scientific figure contract

Every figure has one primary job: **make a defensible scientific relationship or result easier to understand**. Prefer scientific fidelity and legibility over decoration. Never fabricate a result, geometry, causal relation, component, data source, probability, uncertainty, baseline, timing, direction, citation or manuscript finding.

Before designing, derive from available paper/material:
- figure role: **problem/physical scene**, **method/architecture**, **mechanism/probabilistic inference**, **experimental evidence**, **graphical abstract**, or **illustrative concept**;
- one-sentence figure claim or reader question; exact input → operation/inference → output;
- verified source for every block, arrow, unit, dataset, metric and example;
- audience, journal, destination (initial-review vs production), format, and user-specified editable requirement;
- panel roles and the intended relationship with Abstract/Results.

If only a redesign is requested, reuse the already-known scope and preferences; do not force a confirmation gate. For major scientific ambiguities that affect correctness, state a focused assumption or ask for the single essential fact if no sound default is possible. For completed figures, prefer actual files and visual review over merely issuing prompts.

## 1. Task routing; read only relevant references

| Intent | Primary reference(s) |
|---|---|
| New Figure 1, overview, scene, architecture, expert tree, multimodal fusion | [schematic-design.md](references/schematic-design.md) + [scientific-brief.md](references/scientific-brief.md) |
| High-quality method schematic / visual-master reconstruction / native refinement | [scientific-visual-reconstruction.md](references/scientific-visual-reconstruction.md) (default for new architecture/overview schematics and author-approved visual masters; also read the applicable source and QA references) |
| PPTX/SVG source or vector redraw | [editable-production.md](references/editable-production.md) + [visual-system.md](references/visual-system.md) |
| Experiment figure, quantitative plot, raw datasets | [data-figures.md](references/data-figures.md) + [multi-panel-evidence.md](references/multi-panel-evidence.md) |
| Multiple panels / paper figure sequence | [multi-panel-evidence.md](references/multi-panel-evidence.md) + [writing-integration.md](references/writing-integration.md) |
| Figure critique or redesign | [quality-assurance.md](references/quality-assurance.md) + relevant design reference |
| Graphical abstract / AI concept image | [policies-and-integrity.md](references/policies-and-integrity.md) + [schematic-design.md](references/schematic-design.md) |
| Nature production specs, submission policy, AI use | [policies-and-integrity.md](references/policies-and-integrity.md) + official live journal instructions |
| Existing paper-editor project / version / bilingual TeX figure | [writing-integration.md](references/writing-integration.md) |

Review-only tasks do not require an output format or plotting backend selection. For figures generated from data, prefer the supplied plotting language; if none is specified, select an available reproducible path (typically Python/matplotlib for ChatGPT) rather than stopping on a generic Python-vs-R form. For diagrams where editable elements matter, prioritize vector drawing/PPTX, not a Python-vs-R plotting question.

## 2. Execution routes — do not substitute the wrong medium

### A — Editable vector method schematic / Fig. 1
For a high-quality scientific schematic or author-approved master, follow [Scientific Visual Reconstruction](references/scientific-visual-reconstruction.md) as the default elaborated workflow: science → references and concept → locked master → editable native reconstruction → actual rendering and local refinement → mathematical/scientific audit → same-source publication. Quantitative data figures remain on route B.

1. Write **claim → evidence units → visual hierarchy**. Map evidence source and output next to each expert/branch when they are the scientific core.
2. Choose **one primary visual grammar** (directed data flow, bifurcation, reasoning tree, contrast, mechanism, time/space relation); at most one small secondary grammar. Make scientific decisions visible, not decorative.
3. Draft a panel map: zones, reading order, input provenance, operations, result, edge semantics, important constraints. Reconcile this with the methods before drawing.
4. Build **native editable objects** in PowerPoint, or shapes/paths + live `<text>` in SVG. If a preview is generated by an image model, it remains a *concept reference*, never evidence of editability and not a substitute for the requested source.
5. Render real previews from the **actual final editable source**, verify text placement and all connectors, fix and rerender. Save/edit only in the authorized source/project.
6. Deliver source + preview + concise legend of semantics + scientific/visual audit status. A PPTX deliverable should show page previews in chat when supported and always provide a verified PPTX link. Keep the object count low enough for human editing.

### B — Quantitative data figure
1. Identify raw input and experiment unit (participant/session/facility/seed/fold), groups, denominator, comparison, aggregation, error definition, controls and caveats.
2. Select chart by analytic question, not aesthetics. Keep raw data and scripts; never invent observations or infer numerical uncertainty from screenshots.
3. Reproduce computation deterministically using available tools. If code/data is unavailable, produce an explicitly non-quantitative layout proposal instead of fabricated bars and P-values.
4. Export vector PDF/SVG for charts; embed raster images only for actual photographs, scans or inherently raster content. Verify fonts, dimensions, clipping and image integrity.
5. Make every panel interpretable with axes, units, N, uncertainty and caption where relevant; compare with manuscript numbers and baselines.

### C — AI-generated conceptual preview
Only generate an image when the user requests a rendered image or image editing. Establish it as **a non-evidentiary concept visualization**. Preserve scientific labels and method relationships; no invented numerical plot data. **Check target-journal policies first**: the current Nature figure guide prohibits generative AI in submitted research figures; do not market a generated image as Nature-compliant artwork. For an official figure, redraw it as authorized editable shapes from verified facts without tracing a third party's protected diagram.

### D — Read-only review
Return a prioritized diagnostic: **scientific misrepresentation**, **inference/geometry**, **visual hierarchy**, **type/size**, **palette/accessibility**, **caption and paper alignment**, **submission and editability**. Distinguish verified defects from recommendations. If no source file is available, say what cannot be verified. Never claim automated QA or compilation unless run.

## 3. Mandatory scientific safeguards

- **Arrows have semantics.** Distinguish data, conditioning, temporal sequence, physical motion, probability transition, optimization feedback and supervisory signal; draw no unspecified cross-links. Use consistent line styles and legend only if needed.
- **Experts must show inputs and outputs.** In a multimodal inference figure, each expert is associated with its actual observed features, class hypothesis and output. An expert icon with no evidence mapping is insufficient.
- **Geometry must be physically meaningful.** Do not imply that 6-axis IMU directly measures absolute height, that acoustics observes satellite-like signals, or that a probability is a measured quantity; label inferred quantities as estimates/posteriors when appropriate.
- **Evidence must be traceable.** Explicit visual numbers, uncertainty, baselines and sample sizes come from real data; do not manufacture statistically significant results.
- **Editing must be real.** An image pasted into PPTX or SVG is not an editable chart or method diagram. Distinguish native shape/text editability, plotting-code reproducibility, and image-only previews.
- **No silent source edits.** For projects, identify the exact manuscript version and project tool capability before writes. An installed figure skill does not grant access to WSL, tunnels, Drive or TeX automatically.

## 4. Visual checks and feedback loop

Use [visual-system](references/visual-system.md) and [quality-assurance](references/quality-assurance.md). Run at least two passes after rendering: (i) scientific semantics and evidence, (ii) physical-size legibility/alignment, connector collisions, panel order, accessible palette. For a highly visual Fig. 1, compare one dominant composition against one genuinely different alternative only when useful, not dozens of minor variants. Do not move unrelated objects in a local revision.

## 5. Delivery and integration

Deliver the requested artifact, not just a textual description. If the source cannot actually be created in the current host, explicitly say so and supply an implementable diagram specification instead. Never offer an invented link or claim that exported previews are from a source that was not rendered.

Use [writing-integration](references/writing-integration.md) for Nature Writing and the existing `paper-editor`. Writing chooses thesis and claims; this skill designs and validates figures; paper-editor retains project versioning, construction and authorized publication. User-requested deliverables (editable PPTX/SVG, figures, PDF, caption) stay synchronized but cannot bypass project approval or write restrictions.

Example triggers:
- “用 nature-figure 把 当前论文 Figure 1 做成双边界推断＋专家证据＋概率树的可编辑 PPTX，渲染后检查每个元素。”
- “审查 Fig. 4 实验误差棒、各组 N、坐标轴与 Results claim 是否匹配，保留原始数据。”
- “给出两版主构图，在我选定后制作原生 SVG，输出同源 PDF 预览。”
- “使用 Nature Writing 定 Figure story，Nature Figure 绘制，paper-editor 更新已核验的当前 TeX，发布审阅 PDF。”
