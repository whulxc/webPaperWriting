# Figure-first storyboard — the evidence skeleton of a manuscript

Use this module when planning a whole paper, Results order, figures/panels, or caption structures. For actual creation/revision call `nature-figure` and preserve data, rendering and editable-source requirements; `nature-writing` chooses **what the evidence must establish**.

## New gate — standard and traceable data graphics (2026-11-16)

For every **quantitative plot** in a figure storyboard, identify the statistical question and **select a documented conventional chart, not an invented visual encoding**. Read Nature Figure's bundled `standard-data-figure-reference-catalog.md` (18 formats; see the bundled [catalog](../../nature-figure/references/standard-data-figure-reference-catalog.md)). Record in the Figure–Claim Ledger: `standard_chart_ID`, `peer-reviewed exact Figure number or official plotted example URL`, `source actually consulted`, `input per-sample fields`, `error denominator and missing/no-return policy`, `independent unit`, `estimated statistic/uncertainty`, and `reason this chart (instead of a table) answers the reader's question`. Do not claim reference figures were viewed if only metadata/text are available.

Priority for localization and GNSS/acoustic/IMU errors: absolute-error **ECDF** or fixed-denominator threshold-success curve to study accuracy and availability; **ECCDF** for exceedance tails; **quantile curve** for percentile-vs-error; **signed residual scatter** for bias; **Bland–Altman** for paired measurements' agreement; **box/violin/raincloud** for distribution shape; **point + defined CI** for repeated-study effects; and **tables** for only RMSE/P50/P95/return counts. These are distinct statistical questions, not interchangeable plot decorations. The reusable fixed-denominator [example](../../nature-figure/references/error-threshold-success-case.md) defines a possible treatment of failed returns. Treat it as a design specification until actual per-sample source data are verified. This new gate does not alter the existing Figure Manifest, TeX layout, or manuscript permissions.

## Build the Figure–Claim Ledger before illustration

| Field | Question to settle |
|---|---|
| Figure ID / working title | What *single* scientific conclusion or reader question does it address? Result titles should often use a claim + verb; Fig. 1 may describe the process or scene. |
| Results destination | Which subsection relies on this figure and where is it first mentioned? |
| Panel roles (a,b,c…) | Is each panel context, experimental design, primary evidence, ablation, generalization, or counterexample? |
| Data provenance | Which raw dataset/experiment, independent unit, sample size and splits produce it? |
| Comparison | Which baseline, condition, reference truth or theoretical bound is relevant and fair? |
| Statistics/uncertainty | What aggregation, spread, interval or significance analysis is justified? |
| Encodings | Why are diagram, line, grouped dots, CDF, box/violin, heatmap, scatter, timeline or table the clearest representation? For quantitative plots, attach a verifiable standardized case ID and source. |
| Interpretation limit | What *cannot* the panel prove? Is alternative explanation tested? |
| Caption | Are panel definitions, N, units, statistics, symbols and condition interpretable standalone? |
| Source/editability | Is it a conceptual sketch, verified plot script/data, editable SVG/PPTX, or raster photograph? |
| Main vs supplement | Is the figure decisive, explanatory, control, boundary, or peripheral? |
| Reference inspiration | Which verified article figure inspired an abstract design principle, and what was *not* copied? |

## Sequencing a paper's figures

1. **Orientation**: physical phenomenon, inference challenge or minimal concept/system map. For Fig. 1, show observed inputs and inferred outputs faithfully; do not present an unverified architecture as deployed.
2. **Key effect**: evidence for the central claim, with matched comparison where possible. Move the strongest credible finding early rather than burying it in a crowded appendix.
3. **Mechanism / necessity**: targeted ablations, controlled perturbations, identifiability analysis or mechanism tests—only where performed.
4. **Robustness / generality**: session, site, device, environment, scale and other held-out conditions with valid independence.
5. **Boundary / cost / deployment**: failure regimes, runtime/energy/memory, sensitivity or limitations needed to interpret practical significance.

This is a typical sequence, not a mandatory number/order. A claim-rich theory paper may need a different sequence. A paper with fewer figures is often stronger than one with redundant panels.

## Match display form to question

- Time/phase dynamics → time-series aligned to ground-truth events, annotated intervals and synchronization method.
- Method-vs-baseline distributions → ECDF or paired dots, with repeat definitions and matched test conditions.
- Changes across regimes → line/interaction plot with meaningful scales and uncertainty.
- Confusion among classes → confusion matrix with a clearly defined denominator, orientation and normalization.
- Attribution to components → controlled ablations; label if non-isolating.
- Spatial/mechanical inference → geometrically defensible diagram, distinguishing observed signals, priors and inferred states.
- Pipeline and probabilistic dependencies → editable directed graph with semantically distinct edges; no arbitrary connecting arrows.

Prevent misleading encodings: truncate scales only transparently, maintain comparable axes, avoid rainbow palettes when unnecessary, define uncertainty, distinguish per-window from per-subject/site performance, and ensure text/numbers agree with manuscript.

## Visual system from *verified* references

Analyze reference figures for **principles**: reading order; grouping; use of whitespace; typographic scale; limited, accessible palette; consistent panel labeling; legend proximity; color role vs category; use of annotation and arrows; plot density at journal size. Build a *new* system consistent across this manuscript. Do not trace third-party figures or insert them into a submission without appropriate rights. If a reference shows merely a decorative style but poor statistical reporting, reject that part.

Check the *current* target-journal specifications before promising publication compliance. Official Nature author guides (checked 2026-11-15):
- https://www.nature.com/nature/for-authors/formatting-guide/ — clarity, minimal unnecessary panels, self-contained legends, image integrity.
- https://www.nature.com/nature/for-authors/initial-submission — initial-figure and editable final-artwork guidance, font and palette examples.

These guidelines are examples for Nature, **not** hardcoded for Nature Machine Intelligence, Nature Communications or IEEE; the exact journal and submission stage decide. Figure-title claim style here is a writing heuristic, not an instruction to contradict the journal's legend style.

## Integrate with Results and execution

For every approved figure title, create a corresponding Results question and paragraph plan. The figure addresses the primary empirical question; the main text explains why the test was designed and what inference follows. A caption tells the reader what was displayed and under which conditions; it should not introduce an untested scientific conclusion. Figure 1 can precede Results as an explanatory map.

Deliver to `nature-figure` a concise *scientific drawing brief*: `claim; data provenance; verified inputs/outputs; panel roles; visual grammar; semantics; labels/units; contrasts/uncertainty; journal/format; reference-pattern citations; editability; failure conditions`. `paper-editor` then integrates validated source, figure labels, captions and build/preview into the exact verified version.

Two-pass validation on final renders: (1) **science**—no fabricated or mislabeled result, geometry, units, arrows, statistics or data splits; (2) **visual**—legibility at intended physical size, correct panel order, balanced layout, consistent labels/palette, no clipping/collisions. If the actual figure was not rendered or source unavailable, report the limitation rather than claiming QA passed.
