# Scientific and Visual QA — Render, Inspect, Repair, Repeat

Conduct QA on the **actual source-rendered figure**, not on the instructions used to create it. Preserve before/after views for a local revision when supported. An SVG/PPTX data file existing is not evidence of an acceptable render.

## Pass 1: scientific truth

- Object count and terminology match the method; no sensor, expert, label, sample or branch added only for symmetry.
- Arrows are correct (direction, type, sign, dependency). Is a dependency conditional? Does feedback really exist?
- Physical scene symbols are honest (units, coordinate axes, sensor positions, path delays, spatial bounds).
- Decision tree/probability diagram differentiates prior/likelihood/posterior; no invented probabilities or normalization rules.
- Numerical charts use actual source values, validated baselines, correct independent experimental units, uncertainty and axes.
- Caption correctly describes each panel; Fig. call-outs in the manuscript refer to depicted material.

## Pass 2: visual integrity

At **full figure size** and **final intended print/display size** verify:
- reading order, grouping, focus, whitespace and panel sizing;
- readable text, absence of glyph substitution and overflowing characters;
- boxes aligned to a shared coordinate system and repeated gutters consistent;
- all line endpoints intentional, no labels crossed by connectors, no false intersections;
- panel letters near plot area top-left, not floating separately;
- common y/x scale and plot-area alignment where comparison is intended;
- no hidden clipped figures, missing symbols, broken legend entries, decorative visual noise;
- colour-vision accessibility and sufficient contrast; if greyscale removes the distinctions, add shapes/styles/direct labels;
- final image/source fidelity: no incorrect crop, altered aspect, pasted raster masquerading as editable SVG/PPTX.

Do not shrink fonts indefinitely to fix density. Prefer shorter labels, larger hero panel, splitting panels or moving details to caption/Methods.

## Pass 3: mechanical verification when tools are available

- Inspect actual rendered PDF/SVG size and bbox; compare multi-panel plot-area rectangle coordinates (an alignment tolerance around 1–2 pt is useful for repeated rows, adapted to the layout).
- Detect text vs text/stroke collisions using parser/PDF geometry tools if available. If not run, mark as **not mechanically audited** rather than pass.
- Confirm PDF text selection and fonts/embedding where possible; inspect vector shapes separately from rasters.
- Confirm target format opens and roundtrips in the intended software when available; source corruption is a blocker.
- Re-render after every edit likely to change layout, including text, font, legend or size changes.

## Defect severity

- **Blocker:** false scientific claim, incorrect mathematical/physical relation, wrong numbers, crop hiding data, necessary components missing, false editability claim, journal policy conflict.
- **Major:** misleading hierarchy, arrow crossing labels, illegible final-size text, inconsistent axes/units/colour, unclear panel purpose.
- **Minor:** imprecise spacing, ornamental excess, suboptimal legend placement, cosmetic colour variation.

Report verdict per figure and actual checks performed. Never claim “Nature-ready” based only on one attractive preview; scientific, journal and export requirements are independent gates.

## A useful one-page report

`Figure / source path / revision` — `main claim` — `data verification` — `editable objects` — `render checked` — `scientific defects` — `visual defects` — `corrections` — `unverified boundaries` — `final file links`.


## Native PowerPoint render feedback

Apply [PowerPoint visual calibration](../../powerpoint-visual-calibration.md) when the source is an existing editable PPTX. Read the real native save/export receipt, inspect the requested slides and compare aligned renderings with the author master. Record full-image and region metrics together with actual visual review and local object changes. Use the author-approved composition to judge convergence.

## End-to-end figure evidence

The completion record binds the actual project/configuration, source data hashes, visual master, native object identities, exact local edit, build/dependency manifest, Windows PowerPoint save/export receipt, rendered previews, editable source and cloud file identities. A capability state, existing file or copied artifact is evidence only for its own step.

For data-bearing native paths, compare every native vertex or chart value with the frozen numerical source and its declared coordinate transform. Check physical/estimated markers independently. Every local revision verifies unchanged non-target objects and regions. Mathematical rich text requires run/baseline/notation inspection and a genuine PowerPoint render. Keep formulas editable and label the representation accurately.

Review a matched-size full figure, fixed regions, overlays, absolute differences and local enlargements. Record SSIM, RGB MAE/RMSE and non-target differences with their exact alignment and resolution. Scientific accuracy, mathematical correctness, readability and editability each have a distinct verdict; numerical similarity alone does not accept a figure.

Exercise successful transfer, unavailable or expired OAuth under the Desktop route, pending Drive synchronization, hash mismatch, repeated request, same-name conflict, inadequate permission, isolated build failure, restart recovery and cross-project isolation when changing those capabilities. Failure fixtures complement real source rendering and real cloud byte readback. The record distinguishes simulated faults from actual external conditions.

Complete LaTeX integration only within authorized manuscript candidates or a minimal independent integration build. Inspect the actual figure page, caption, subpanels and cross-references at journal scale. Keep author approval separate from engineering completion.
