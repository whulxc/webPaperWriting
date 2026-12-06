# Multi-panel Evidence Architecture

Plan the manuscript's figure progression in the same direction as its scientific argument. A panel is useful only if it contributes a distinguishable inference step. A figure often answers one Results-level question; a group of figures escalates from showing the problem to evidence of method benefit and the limits of that benefit.

## Panel ledger

Before producing a quantitative composite, draft:

| Panel | Scientific question | Evidence role | Input data and unit | Comparator/condition | Unique inference |
|---|---|---|---|---|---|
| a | ... | Setup / design | ... | ... | ... |
| b | ... | Decisive result | ... | ... | ... |
| c | ... | Ablation or counterexample | ... | ... | ... |
| d | ... | Robustness/boundary | ... | ... | ... |

Possible inferential roles: setup, representative example, primary quantitative test, credible baseline, ablation, distribution of effect, stratification/generalization, orthogonal check, stress test, failure boundary, mechanism. Avoid panels that all show essentially the same performance ordering under different charts.

**Hierarchy:** one visually primary panel (the key finding), supporting controls readable but quieter, consistent colour semantics, comparable axes and shared definitions. Two same-width panels should share plot-area dimensions if they invite direct comparison; a hero panel may be larger with a purposeful reason. Align labelled subfigures and gutters at final physical size.

**Scope:** main figures carry decisive scientific content and necessary controls; supplementary figures can expand repeated parameter grids, full per-class confusion, alternative metrics and implementation detail. Do not conceal contradictory evidence or a limitation that changes the main claim. If a single panel proves a separate major insight, consider a separate figure rather than adding a disconnected dashboard item.

**Visual QA:** after actual render, inspect each panel individually and in full arrangement. Verify that paired panels preserve same axis scales, markers, sample definitions and nonmanipulated limits; that N and CI definitions are reported; and that letter anchors and plot areas are aligned. An alignment measurement tool is useful when available but is not itself proof of semantic integrity.

## Caption-to-Results bridge

Each figure has a caption title communicating its role, followed by panel-by-panel descriptions of what is displayed, conditions, symbols, uncertainty and N. Results text should explain the inference supported by the figure, rather than transcribe every legend item. The Figure 1 caption should explain notation and high-level flow; it should not assert test results absent from the panels.
