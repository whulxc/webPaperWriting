# Top-down / Figure-first writing — paper architecture before prose

**Source:** Michael Levin, *How I write papers*, published 10 Dec 2023, https://thoughtforms.life/how-i-write-papers/ (checked 2026-11-15). This is an independently written, operational interpretation, not a reproduction. The article describes a *personal process*, not Nature policy. The blog later mentions Claude-made teaching slides; their individual page contents were not independently verified here and are not treated as authoritative.

## Separate two different kinds of decisions

**Design pass (macro → meso):** decide what the reader should understand and what warrants it. Work in layers: central scientific question → one-sentence take-home → claim map → results sequence → figures → sections → paragraph intent. At this stage, write short propositions and evidence pointers, not polished prose.

**Composition pass (meso → micro):** turn approved paragraph intents into sentences, add measured conditions, numbers, references and figures, fix transitions and terminology. Move backward to the design layer whenever new results or logical contradictions invalidate it; do not confuse “design first” with “never revise the structure.”

## Recommended sequence for an empirical or algorithmic research article

| Phase | Editorial decision | Concrete artifact | Release condition |
|---|---|---|---|
| 1. Scientific story | What is the precise problem and claim? | One-sentence thesis, claim graph, preliminary abstract | Main claim can be stated within observed/proposed scope |
| 2. Figure titles | What must readers believe, and what would convince them? | Figure-title sequence with verbs for result figures; Fig. 1 may be descriptive | Each title points to evidence or is explicitly marked planned |
| 3. Figure panels | What minimal observations justify every title? | Panel storyboard + test map | No panel is decorative or scientifically unsupported |
| 4. Results | Which question, experiment, finding and inference belong together? | Subsection outline aligned with figures | Text claims correspond to panels, comparators and statistics |
| 5. Methods | Could others repeat the key transformations and evaluation? | Reproducible method inventory | Inputs, assumptions, parameters, dataset and analysis defined |
| 6. Discussion | Why do results matter beyond the raw numbers? | Interpretation, alternative explanations, relation to literature, limits, next questions | Interpretation does not exceed evidence |
| 7. Introduction + abstract finalization | What gap will make this evidence feel necessary? | Introduction funnel, final abstract, title | The promised gap matches what Results actually address |

This is a **drafting workflow**. The published manuscript's ordering follows the specific journal and article type. For theory, resource, review or perspective work, replace “result figures” with the relevant argument or synthesis evidence rather than forcing an artificial experiment-first layout.

## Figure claim, result subsection and scientific proof

A result figure title should usually be an explicit testable proposition, not just a plot name: “The proposed model retains performance across unseen facilities” only when a held-out-facility evaluation exists. Do not choose that title for random-window splits. A method/scene Figure 1 can be descriptive: “System overview and observed modalities.”

Each Results subsection ordinarily contains:
1. **Question/uncertainty:** why this test exists.
2. **Experimental design:** compared conditions, unit of independence, evaluation rule.
3. **Observation:** actual numerical/visual result, with figure/panel pointer and uncertainty when relevant.
4. **Inference:** narrowly what the evidence supports.
5. **Boundary/bridge:** remaining condition, alternative cause or next question.

Do not repeat numbers in both the narrative and caption unless essential. Do not claim a mechanism was confirmed solely because a whole model improved.

## Reader-journey shapes

- **Introduction = conceptual funnel.** Establish background only as necessary, organize relevant prior work by capability or assumption, narrow to the unsolved problem, and state this study's testable response. Generic “recently gained attention” paragraphs are poor substitutes for a clear gap.
- **Discussion = reverse funnel.** Start with the established finding, interpret it, situate it among competing accounts, state precise limitations, then discuss field-level implications.
- **Abstract = hourglass.** Broad motive → exact gap → method and evidence → bounded importance. Actual journal word limits apply when publishing.
- **Spiral exposition.** When A/B/C depend on one another, introduce each briefly once (`a,b,c`) and then deepen in full (`A,B,C`). Avoid repeated full definitions.

## Anti-failure checks

- If an outline sentence cannot be supported by a method/result/citation, relabel it hypothesis or remove it.
- If two figures test the same claim, ask whether one belongs in Extended Data/supplement, subject to venue rules.
- If a figure supports several distinct conclusions, consider separating claims/subsections, not merely adding more panels.
- If a draft is repeatedly rewritten, inspect the claim map and evidence order before polishing individual sentences.
- If the project is only at proposal stage, produce **planned experiment titles**, not invented result statements.
