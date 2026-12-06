# web论文写作：多子图制作与全链路溯源规范（作者确认）


**默认强制适用范围：** 论文所有图件和子图的制作、改绘、组图、TeX 嵌入、BibTeX 和构建 PDF 审阅，无需作者每次重复说明。**冲突优先级：** 已核科学数据与作者明确决定、目标期刊官方规范 > 本规则 > 经核定的版式参考。

# webPaperWriting — figure/subpanel and complete source-provenance contract

**Priority:** User-approved default for future manuscripts. Publisher's official author instructions and scientific/data-integrity constraints take precedence when they conflict. Applies to Python plots, PPTX/diagrams, TikZ and other sources, in all languages.

## 1. Separation of concerns: data / subpanel / manuscript

- **Data layer:** Authoritatively pinned raw data and processed data; record source ID, origin, units, normalizations, cohort/weights and SHA-256. Never reconstruct numbers from a displayed PNG, screenshot, rounded legend, LaTeX caption or earlier generated figure when a frozen source is available.
- **Subpanel generation layer:** Every `(a)`, `(b)`, ... panel has an independently exported `PNG` (`figNN_a_<slug>.png`), and if possible `PDF`/`SVG` vector; keep its Python/Matplotlib program, editable PPTX, or other native source (not just rendering). One Python program may have separate targets per panel, but each panel must be independently exportable and audited. Maintain identical palettes, fonts, encodings, units and color limits when compared across panels.
- **Manuscript composition layer:** Do not embed the whole-figure title, subfigure letters, individual subcaptions or textual accuracy claims in the panel image. TeX owns `(a)`/`(b)`, subcaptions, the parent caption, `\label`, `\ref`, and horizontal/vertical order. **Every subcaption lies directly below its own panel; the overall figure caption lies below all panels.** Plot-contained axes, data labels, units, colorbars and essential legends remain allowed; their position should not conflict with TeX titles.

## 2. Figure composition in TeX

1. Plan Figure ID and independent panel IDs: e.g. `fig:FIG03`, `fig:FIG03-a`, `fig:FIG03-b`.
2. Choose current target's official `\documentclass` and its **one** supported subfigure package (`subfig` OR `subcaption`, or publisher native method); do not combine conflicting packages.
3. Within `figure` (one column) or `figure*` (two columns), `\includegraphics` each independent file, then its `\subfloat[...]`/`\caption` below. Place `\caption{...}`/`\label{fig:FIG03}` below the final subpanel. Use `\linewidth` or `\columnwidth`/`\textwidth` after testing actual column margins.
4. For vertical layout, explicit `\par` (or equivalent) separates panels; for horizontal layout, choose widths plus spacing. Never compose the final arrangement as one rasterized bitmap when independent panels can be used.
5. The caption explains experimental definition, axes/units, shared normalization, and important scope/support notes as necessary. Avoid repeating axis labels and avoid inferring statistics from the color map. Shared colorbar/categorical legends must be explained or easily interpretable.

## 3. Required persistent project layout (adapt to existing names; do not create duplicate source-of-truth)

```text
PaperWriting/
  manuscript/tex/paper_en.tex, paper_zh.tex, sections/...
  references/references.bib        # plus Zotero/source-mapping manifest
  figures/fig03/
    data/                            # frozen input links / snapshots / hashes
    src/                             # plot.py, editable .pptx, TikZ .tex, requirements
    exports/                         # fig03_a.png/pdf/svg and fig03_b.png/pdf/svg
    figure_manifest.json             # file inputs/outputs/versions/identities
    qa/                              # render previews, visual inspections, checks
  builds/<immutable-build-id>/
    source_snapshot_manifest.json, build.log, paper.pdf, page_previews/...
  reviews/ or versions/              # approved comparisons, signed-off manifests
```

Source/exports are **editable inputs/candidates**, immutable build records are **append-only outputs**. Existing projects may use different paths; retain their canonical source index and do not mass-move without explicit approval.

## 4. Minimum figure manifest (`figure_manifest.json`)

For every figure include at least these fields:

- `project_id`, `paper_version`, `figure_id`, `figure_caption_source`, `subpanels` with `panel_id`, `panel_label`, output paths, image hashes, generator/source hashes.
- Input source locations/identities (`file_id`, path, SHA-256, acquisition or freeze time, transform and normalization, class order, units). Cite experimental audit/source records; never equate a plotted percent with a newly estimated confidence interval.
- Generation environment: source language/tool and version, dependency lock, parameters, random seed when applicable, font fallback policy, DPI, vector export method; for PPTX, original native editable objects and native export identity.
- Layout bindings: TeX path and SHA, `\label` identifiers, `figure`/`figure*`, subcaption implementation, order and target placement, linked figures/tables and captions. If a bilingual manuscript shares panels, record both EN/ZH TeX bindings.
- Build binding: compiler/bibliography tool and options, exact TeX/BibTeX/style/class source SHA, dependency snapshot SHA, job/build ID, PDF SHA, page count, actual figure page, rendered preview checks, warnings, and publication/Drive file IDs where available.
- QA and state: numeric checks (row totals, coverage, source matching), text boundaries and font embedding, absence of rasterization when vector was promised, overfull boxes, cross references, user acceptance, Drive upload/readback and immutable archive status separately. State unavailable/unverified explicitly.

## 5. Rebuild and acceptance gates

1. **Source preflight:** determine current paper/fig version and frozen data hash; map all subpanels. Copy only allowed inputs; no silently updated external datasets or references.
2. **Independent panel rebuild:** regenerate every `PNG` individually from its source (plus vector exports where supported). Verify numerical identities, labels and color/normalization consistency. Store output hashes and plot previews.
3. **TeX integration:** update only figure composition and explanatory captions, preserving existing `\label`/BibTeX keys unless an explicit rename map is authorized. Record a minimal diff and before/after version relation.
4. **Bilingual builds:** compile actual EN/ZH manuscripts (only languages in scope), retaining the complete build logs and source dependency hashes. Distinguish `source_updated`, `build_completed`, `QA_completed`, `Drive_uploaded`, `Drive_readback_verified` and `formally_published`.
5. **PDF QA:** inspect real rendered pages containing the figure; check caption/subcaption positions (below), adjacent text, clipping, legibility at journal column size, page count, fonts, crossrefs, and image quality. Render overall page preview and check both panels, not merely the standalone PNG.
6. **Versioning/Drive:** preserve the previous frozen manuscript and source. Publish a new identity with exact File IDs and checksums. A historical layout-reference ZIP remains a reference artifact; it is not used to overwrite a venue's official template or already released paper.

## 6. Default prompt behavior

On any future request such as “make Figure 3,” “modify subfigure labels,” or “insert figure into paper,” apply this workflow automatically without waiting for repeated instructions. Ask only for truly missing experimental inputs. Deliver separate panel PNGs plus source/vector versions and the assembled PDF, when those are part of the requested output. Keep all figure titles and subcaptions in LaTeX below the associated figures.

## Public production and native calibration trace

For figures combining measured data and illustrations, bind each data-bearing object to the frozen numerical array, transform and marker definition. Bind illustration objects to the approved master and schematic meaning. Record stable slide/shape/ancestor identities, local edits and non-target object checks.

Each revision links the input native SHA-256, operation, saved native SHA-256, actual Windows PowerPoint version/process/COM receipt, PNG/PDF exports, fixed comparison regions and visual review. Preserve independent subpanels, source code, native source, dependency lock, input arrays and all failed build identities. Editable mathematical rich text and native equation objects retain their actual representation labels.

Drive Desktop ingress and egress record the project binding, exact file ID and parent, complete-byte hash, version, conflict outcome and repeat-request behavior. Manuscript integration records the authorized candidate, actual LaTeX build and figure page separately from cloud delivery and author acceptance.
