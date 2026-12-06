# Story Craft — 从科学冲突到阅读路线

This is an original concise operational synthesis of publicly described Nature writing approaches; it is not a quotation of upstream corpus extracts.

## Select the argument before the writing

Answer in 1–2 sentences each: (1) why the question matters; (2) what measurable bottleneck persists; (3) why existing mechanisms fail under specific conditions; (4) what new inference or capability the work enables; (5) which decisive result demonstrates this; (6) what alternative explanation remains; (7) where the capability stops. The *scientific claim* must be more specific than "we designed a model".

Choose an evidence-compatible story shape, not a compulsory script:
- `bottleneck overcome`: an identified technical barrier is overcome with a decisive controlled comparison;
- `two-gap synthesis`: complementary observations/approaches jointly address a problem neither can solve alone; need ablations to show complementarity;
- `scale or regime`: capability changes across data volume, scale, SNR or deployment regime; need multi-scale measurements;
- `discovery funnel`: evidence progresses from screening through validation and mechanism;
- `human-anchored/benchmark`: a trusted benchmark or human task anchors claims; validate the evaluator itself;
- `trust bridge`: strong method results become credible through cross-condition tests and deployment constraints;
- `limit redrawn`: measurements establish a new meaningful boundary of a capability; articulate failed regimes too.

If the manuscript is a signal-processing or localization methods paper, frequently use `two-gap synthesis`, `bottleneck overcome` or `trust bridge`, but only if results support those choices.

## Scientific climax and Figure 1

Identify the one finding the reader must remember. A main result can be the climax; Fig. 1 may instead be a concise reader map. Choose a Fig. 1 function: illustrate the physical observability problem; express a falsifiable mechanism; give a minimal system-to-evidence map; or expose a principled evaluation design. Do not require the pipeline to contain everything. When reviewers ask "why these experts / what do they observe?", put each expert's evidence sources and output at the corresponding decision layer, not in an unconnected icon row.

For every Results subsection, write: `Question → Test → Observation → Inference → Boundary`. Progress from establishing a key result to mechanism/ablation, robustness/generalization and failure/limits as appropriate. Never reorder experiments to conceal a result that changes the central conclusion.

## Main text triage

Classify analyses into: `decisive`, `mechanism`, `necessary control`, `boundary`, `reproducibility`, `peripheral`. Put decisive claims and essential controls in main Results. Put procedures in Methods, numerical details in tables/captions/source data, and nonessential support in supplementary materials. Remove redundant explanations, not contradictory or negative data.

## Output when asked for story design

Produce (a) one-sentence thesis, (b) selected story shape and strongest empirical support, (c) a compact Results sequence, (d) the role of Fig. 1, (e) three possible reviewer challenges, (f) claim-to-evidence gaps and their minimal validation. Don't pretend planned validation already exists.
