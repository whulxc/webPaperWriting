# Paragraph and sentence architecture — from rhetorical job to real prose

This module helps plan each paragraph and **every sentence's argumentative function**, without mechanically forcing a fixed sentence count. Adapt length, voice, tense and density to genre, technical audience and publication venue.

## Paragraph contract

Before writing, create a row:

`Paragraph ID | section | reader's question | one-line paragraph claim | supporting evidence/citation/figure | sentence-move order | bridge into next paragraph | validity status`

A functioning paragraph normally (i) answers one reader question; (ii) gives its main point early enough to orient; (iii) supports it with relevant facts, logical reasoning, citations or results; (iv) ends with an interpretation, qualification or transition *when needed*. A paragraph may be short or technical; do not require every paragraph to end with a rhetorical flourish.

## Sentence-move vocabulary

| Move | Reader question | Useful content | Frequent mistake |
|---|---|---|---|
| Context | What is the relevant setting? | Domain, measurement, scale, problem condition | Excessive textbook background |
| Claim | What do we assert? | One specific, scoped proposition | Vague “novel/robust/efficient” adjectives |
| Known evidence | What is already established? | Cited mechanism or limitation, with appropriate attribution | Literature laundry list |
| Gap/tension | What is unresolved and under what assumptions? | Particular failure mode or incompatibility | Claiming nobody has studied an area without verification |
| Approach/design | What is done, and why? | Modeling decision, study intervention, condition | Treating model choice as empirical proof |
| Observation | What exactly happened? | Metric, unit, comparison, condition, uncertainty, panel | Reporting only “outperforms” without evidence |
| Inference | What follows from the observation? | Cautious, logically entailed meaning | Causality from association / untested ablation |
| Boundary | What does not follow? | Applicability, bias, failure regime | Blanket disclaimer disconnected from interpretation |
| Bridge | What reader question comes next? | Logical connection between paragraph jobs | “In addition” without a reason |

The paragraph's first sentence need not always be a broad topical sentence; start with a result or tension when that improves coherence. Vary sentence length, but move conditions and referents near the scientific claims they qualify.

## Section-level blueprints (adapt, never blindly copy)

### Introduction (often 3–6 argumentative movements, not a mandatory paragraph count)

- P1 **problem and stakes**: `setting → real scientific/technical requirement → why the outcome matters`.
- P2 **existing solution space**: `what competing approaches can measure or infer → where assumptions differ → achieved capability`.
- P3 **specific remaining gap**: `unresolved condition → consequence → why earlier approaches do not settle it`. Cite the most relevant work; avoid a straw man.
- P4 **insight and method**: `hypothesis/mechanistic idea → design principle → what is tested`.
- P5 **contribution and evidence preview**: `main finding/validated capability → decisive results → bounded importance`. A proposal substitutes planned tests rather than pretending results.

Use the problem's evidence and complexity to merge/split movements. When studying classic exemplar papers, preserve the *function* of their moves, not their exact phrasing or paragraph count.

### Methods

`Purpose/identifiability → observations/inputs → assumptions → transformation/model/algorithm → optimization/training/inference → implementation and evaluation definitions → known constraints.`

Each method paragraph should explicitly define objects, transformations or parameters at first necessary use. Link equations to measurable and inferred quantities; include units and notation where relevant. Use diagrams for genuine interaction patterns, not as a substitute for a missing mathematical definition.

### Results

`Question → test setup and comparator → observed quantity (fig + metric + unit) → interpretation → condition/next question.`

Often split design and numerical finding across paragraphs for readability. **Do not** present planned tests as observed results. An ablation can establish a component's contribution only to the extent that the contrast isolates it.

### Discussion

`What is established → why the evidence favors this explanation → relationship with strong alternatives → limits that affect inference → implications / tractable next tests.`

This may span several paragraphs and subsections. Keep the first paragraph synthetic rather than a list of every figure. Put limitations where readers need them; avoid gratuitous defensive language.

### Related work

Group by scientific problem, observation modality, assumptions, or mechanism—not by one paragraph per paper. Aim for `research family → representative capability → evidence/assumption difference → unresolved gap relevant to this manuscript`. No fabricated comparative superiority.

### Figure captions

`Short identifying title → panel-by-panel content (a,b,c) → conditions, N and experimental unit → axes/units/abbreviations → error bars and statistics → only the interpretation warranted by visible evidence.` For a schematic, define arrow and color semantics. The target journal's style controls what belongs in legends versus Methods.

## Original illustrative example (not a research result)

**Paragraph function:** introduce the need to distinguish pedestrian activity and moving-platform dynamics when using inertial observations. **Move sequence:** observable fact → ambiguity → proposed modeling separation → testable objective.

> A six-axis inertial sensor measures local acceleration and angular velocity, but these measurements do not by themselves label the source of motion. Similar transient responses may occur at pedestrian transitions and when entering moving infrastructure, creating ambiguity for state recognition. A modeling strategy is therefore to distinguish pedestrian activity from platform state and infer their transitions jointly. This design should be evaluated with event-aligned observations to determine whether it resolves transition ambiguity under the tested carrying conditions.

Here the last sentence **proposes a test**; it does not claim any unmeasured accuracy or identification ability. A manuscript results paragraph must replace such prospective language with verified evidence.

## Sentence audit — do this after scientific alignment

1. Is the grammatical subject the actual method, finding, dataset or quantity, rather than a vague “it/this/they”?
2. Is the main verb the scientific action (`measure`, `infer`, `compare`, `estimate`, `retain`) instead of an empty carrier (`conduct a study of`)?
3. Are conditions, uncertainty, comparison direction and denominator attached to the correct claim?
4. Does the sentence add a new logical move, or does it restate the previous sentence in different language?
5. Is the strongest warranted information near the end or otherwise emphasized clearly, without distortions?
6. Is each transition a real logical relation (cause, contrast, dependency, consequence), not habitual “Moreover/However”?
7. Is every certainty verb calibrated (`shows` for observed contrast, `suggests` for plausible interpretation, `may` for untested extrapolation)?
8. Could the paragraph be shortened without weakening a necessary scientific argument?

For a user-requested paragraph rewrite: identify its claim and evidence first, then deliver **the actual revised paragraph**, optionally with one-line reason. For a full-paper blueprint: provide paragraph-level rows for at least the essential Introduction and Results movements, and expand to sentence moves for priority passages.
