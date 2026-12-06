# Reference-paper reverse engineering — learn design, not wording

Use when the author provides classic Nature/NMI/NC/IEEE/other exemplar papers, a DOI/URL, or a chosen reference-article group. The purpose is a *transferable rhetorical and visualization design profile*, not text imitation or accidental plagiarism.

## Inputs and source discipline

Prefer 2–5 closely related, high-quality examples with different functions: (1) scientific-contribution exemplar; (2) experiment/Results narrative exemplar; (3) Figure 1/visual-design exemplar; optionally (4) publication-venue match. Verify DOI, venue, genre and year. If only a title is supplied, locate and read the actual article before attributing any page, sentence or figure design to it. Source access may come from user files, authorized connector, official open full text or published figure/caption. Abstract-only access is not enough to characterize paragraph structure or figure panels.

For each paper create a provenance entry: `citation/DOI | source type (full HTML/PDF/abstract/caption) | pages/sections/figures actually inspected | accessible figures? | limitations`. Cite page, section, figure/panel or a short paraphrased pointer. Do not invent what unavailable panels depict. If user-provided PDFs contain figures, inspect their real pages, not only extracted text.

## Reverse engineer along five levels

1. **Paper level**: one-sentence science thesis; exact problem/gap; scientific mechanism; claim dependency graph; Results order; strongest evidence; role of Fig. 1; stated limitation. Count figures only from accessible source.
2. **Section level**: opening and closing move of each section; purpose of subsections; order of hypothesis, method, test and interpretation; when Methods are interleaved versus separate; how Discussion revisits the original problem.
3. **Paragraph level**: for each selected representative paragraph, annotate `reader question → topic/claim → evidence/citation → explanation → transition`; separate paragraph types (motivation, approach, result, comparison, limitation). Use short paraphrases, not transcription.
4. **Sentence level**: trace moves `context/gap/claim/method/observation/inference/boundary`; subject–verb design; given→new information order; contrast phrasing; qualifying conditions; verb certainty; numerical placement; information density. Avoid emulating a distinctive author's verbal tics or copying sentence structure wholesale.
5. **Figure level**: evidence hierarchy, visual grammar (pipeline, tree, temporal plot, physical scene, heatmap, paired comparisons), panel sequence, comparison encoding, axis/statistics, colors/typography, legends, how title and Results refer to panels. **Only** analyze the actual supplied rendered figures or trustworthy figure images.

## Transfer as a decision, not a template

Build a transfer matrix:

| Reference pattern | Why it works in its original evidence | Relevance to current study | Transfer decision | Necessary adaptation |
|---|---|---|---|---|
| Intro opens with scientific contradiction | Focuses on specific unresolved observation | Same kind of real contradiction exists? | `adapt` / `not fit` / `needs evidence` | Define a verified contrast in our domain |
| Fig. 2 uses aligned matched-condition pairs | Supports controlled comparison | Data and baselines matched? | `adapt if comparable` | Recreate from current data, use original aesthetics only as abstract guidance |

Apply separate ratings for **scientific match**, **narrative usefulness**, **figure suitability**, and **venue compatibility**. Prefer a good subject-matched experimental design over a visually striking but scientifically mismatched paper. Distinguish style preference from publisher requirements. Never replicate copyrighted diagrams or lengthy passages; use original analysis and figure assets from the author's data.

## Standard output when user supplies references

- **Source inventory** with actually inspected sections/panels and pointers.
- **Rhetorical fingerprint**: annotated paper→section→paragraph→sentence moves; 1–3 short original paraphrased examples per source.
- **Figure design fingerprint**: evidence-per-figure, panel logic, visual forms, caption practice, layout strengths and weaknesses.
- **Target-paper transfer plan**: proposed chapter sequence, paragraph functions, figure storyline and explicit deviations from each reference due to different claims/data.
- **Plagiarism / evidence safety audit**: copied phrasing, layout tracing, unjustified analogies, unsuitable comparisons, invented results, missing citation/access.

Do not output a generic “Nature style” card in place of examining a paper. When no concrete reference papers are supplied, give an explicit *general-principles profile* and state that source-specific mapping remains unavailable.
