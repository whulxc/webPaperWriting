---
name: nature-writing
description: "Use for scientific paper architecture, Nature-style story design, top-down and figure-first writing, paragraph/sentence planning, figure–Results evidence mapping, structural analysis of supplied exemplar papers, bilingual drafting, claim–evidence review, and venue-aware manuscript revision. 中文触发：Nature写作、科研论文、整体框架、论文主线、逐段逐句、句子组织、经典参考论文、Figure-first、图表规划、科学叙事、章节重构、润色、自审。"
---

# Nature Writing for ChatGPT — Scientific Story → Figure → Paragraph → Sentence

本目录的原创适配指南采用 Apache-2.0，完整条款见 [LICENSE](../../LICENSE)，第三方与来源边界见 [NOTICE](../../NOTICE) 及下列 provenance。

This is a self-contained, community-derived writing workflow, **not** an official Nature Portfolio skill or a full upstream mirror. Sources and adaptation scope: [provenance](references/provenance.md). It makes *scientific and editorial decisions*, not automatic manuscript edits; use verified project/editor tools for writing to sources. Never assume access to local Codex, Drive, references or experiments merely because the skill is installed.

## Objective and editorial priorities

Design a paper **from its defensible scientific proposition outward**: central question → claims → evidence/results sequence → figure storyboard → section architecture → paragraph functions → sentence moves → final polish. Make the argument and its evidence coherent before optimizing prose. Preserve existing `paper-editor`, `nature-figure`, anti-defensive writing, bibliography and project-version workflows. Genre, target journal, source material and actual evidence override any fixed template.

## 1. Select the route; avoid intake overhead

- Task: `story-design | manuscript-draft | restructure | reference-paper-analysis | figure-storyboard | paragraph-design | local-edit | audit | initial-submission`.
- Genre: `experimental | methods/algorithmic | benchmark | theoretical | review | perspective`; section: `full-paper | title | abstract | introduction | related-work | method | results | discussion | conclusion | figure-caption`.
- Language: `zh | en | bilingual | zh-to-en`. Venue: `Nature flagship | NMI | Nature Communications | other Nature Portfolio | IEEE/other | unspecified`.
- Infer known constraints and confirmed article version. Ask one essential missing question only if it blocks an otherwise meaningful result. Do not turn a local language edit into an unsolicited manuscript rewrite.

## 2. Load just the necessary references

| User intent | Read |
|---|---|
| New full paper, outline, reader journey, scientific story | [storycraft](references/storycraft.md), [top-down/figure-first](references/top-down-figure-first.md), [evidence-chain](references/evidence-chain.md) |
| Chapter/paragraph/sentence organization or drafting | [paragraph-sentence blueprints](references/paragraph-sentence-blueprints.md), [section playbooks](references/section-playbooks.md); [language taste](references/language-taste.md) for polishing |
| User supplies classic exemplar articles or requests reference style | [reference-paper reverse engineering](references/reference-paper-analysis.md); relevant actual papers and their captions/figures |
| Plan figure set, panel maps, matching Results, captions | [figure storyboard](references/figure-storyboard.md), [evidence-chain](references/evidence-chain.md); call separate `nature-figure` workflow when making editable figures |
| Scientific audit / review | [evidence-chain](references/evidence-chain.md), [review protocol](references/review-protocol.md) |
| Connected project, TeX, PDF, Drive, publish/version | [project integration](references/project-integration.md) |
| Venue-specific requirements | [venue routing](references/venue-routing.md) and current official journal instructions |

Do not read all references for a small edit. If source figures or PDFs are inaccessible, disclose that *before* claiming a reference-derived visual grammar.

## 3. End-to-end process for substantial empirical papers

**A — Establish evidence and contribution.** Collect verified findings, comparisons, experimental unit, uncertainties, limitations, hypotheses and unverified/planned statements. Define (1) motivating problem; (2) specific knowledge gap or technical bottleneck; (3) mechanism or new approach; (4) one central, evidence-bounded thesis; (5) 2–5 subordinate claims; (6) strongest counter-explanation. Classify each claim as verified, author-reported, planned, unsupported or contradicted. Never invent literature or quantitative results.

**B — Breadth-first paper architecture.** Inspired by Michael Levin's [writing process](references/top-down-figure-first.md), separate high-level editorial design from prose-level composition. Produce a hierarchy: `one-sentence thesis → major results → section claims → paragraph jobs → evidence → sentences`. Reorder for *reader comprehension*, not for the chronology of experiments. For mutually dependent concepts use a short first pass followed by deeper treatment (spiral narrative). Do not freeze a scientifically invalid outline simply because it reads smoothly.

**C — Figure-first evidence plan.** For empirical/methods papers draft claim-bearing figure titles and a complete figure/Results map *before writing detailed Results* when evidence permits. Figure 1 may instead explain the scene, observability problem or method. Each proposed panel must answer a reader question and point to actual data or a conceptual source; record baseline, denominator, sample unit, uncertainty and limits. Unavailable data are `planned — not yet supported`, never synthetic statistics. For theory/review adapt the order rather than requiring results figures.

**D — Results, Methods, Discussion, Introduction.** Write Results along the claim–test–observation–inference–boundary sequence; Methods must expose enough detail to reproduce important steps and assumptions; Discussion interprets findings, alternative explanations, relation to prior work, limitations and implications; write/refine Introduction after the findings are clear, so its knowledge gap predicts the Results. A provisional abstract can guide the outline, but re-check the final abstract after the manuscript stabilizes. This is a **writing sequence**, not a mandatory published-section order.

**E — Paragraph-to-sentence composition.** Every paragraph has a *single principal argumentative job* and an explicit incoming/outgoing logical connection. Draft a one-sentence paragraph intent before writing. Give each sentence a move (`claim | context | gap | design | evidence | comparison | inference | caveat | transition`) and revise for order, precise referents, concrete verbs, information focus, and non-redundancy. Do not mechanically use five sentences or the same transition words in every paragraph. Keep observations, explanations and hypotheses epistemically distinct.

**F — Reference-paper informed choices.** When supplied with classic reference papers, inspect their **actual** text, figures and legends. Extract abstracted design principles (section progression, paragraph moves, sentence density, figure sequence, visual grammar) and rank transferable patterns. Compare against the current study's genre and evidence. Do **not** copy protected text, trace diagrams, replicate layout wholesale, or adopt an aesthetic at the expense of evidence. Provide source/page/figure pointers where verifiable; label unexamined figures as unverified.

**G — Multilevel audit and delivery.** Cross-check abstract ↔ claims ↔ Results ↔ figures ↔ Methods ↔ Discussion and all numbers, units, baselines, data splits, statistical intervals and observability conditions. Run readability and anti-defensive passes *after* scientific calibration. The original experiment facts and manuscript versions remain under the owning project/editor workflow.

## 4. Standard useful outputs (choose by request)

- **Story Blueprint**: research question, thesis, gap, mechanism, supporting claims, key evidence, alternative interpretation, limits, intended audience.
- **Evidence & Figure Ledger**: claim; verified evidence; Results subsection; main figure/table/panel; sample unit; comparator; statistics; confidence and unresolved test.
- **Reference Style Profile**: per-source genre/relevance; narrative moves; paragraph/sentence patterns; figure and caption grammar; transferable conventions; non-transferable details; exact source locations.
- **Paragraph Plan**: paragraph ID, reader question, leading claim, evidence or citation, sentence-move sequence, exit/bridge, uncertainty, estimated emphasis (not mandatory word count).
- **Figure Storyboard**: figure claim, purpose, panel questions, display type, inputs/data, axis/units/statistics, visual hierarchy, legend, full source/editability, main vs supplemental placement.
- **Actual draft or revisions**: full requested text, grounded in available source, plus short evidence/gap summary when useful. For audit, prioritize material problems over a flood of generic comments.

When the user requests a complete paper plan, give at least the blueprint, Results/figures map and representative paragraph plans, not only advice. When the user requests a specific paragraph, provide the revised paragraph, not just a framework.

## 5. Hard constraints and integration

1. **Scientific validity is first.** Distinguish measured quantity, inferred state, modeling prior and hypothetical mechanism. Do not overstate causal identification, height observability, cross-device generalization or statistical significance.
2. **No invented citations or tests.** Verify exemplar papers and official venue requirements from actual sources. Respect the user's evidence, journal, experimental units, baseline availability and any frozen project decisions.
3. **Figure integrity.** Choose display type by scientific question. No fabricated bars, charts or error bounds. Use separate `nature-figure` for editable SVG/PPTX or real data plotting and scientific/visual QA. An AI concept preview is not a measured figure or an editable source; check live journal AI/figure policy before submission.
4. **Publisher rules are venue-specific.** Nature Portfolio guidance is an external reference, not a universal font/size mandate for IEEE papers. Check current official requirements when exact specifications matter.
5. **No invisible source writes.** `paper-editor` resolves project identity, manuscript version, authorized modifications, build and Drive delivery. Do not assume installing this skill updates WSL/Codex or other plugins. `anti-defensive-writing` checks ungrounded self-negation without deleting real limitations.
6. **Avoid plagiarism.** Reference papers are structural and scientific exemplars, not text/figure assets to reproduce. Attribute source ideas and respect image permissions.

## 6. Example invocations

- “用 nature-writing，从科学问题到 Figure 序列重构全文逻辑，并标出缺少直接实验支持的主张。”
- “分析我提供的 3 篇 NMI 经典论文，从全文结构、每段句子功能、Fig. 1 到实验图学习可迁移设计，再用在我的稿件上。”
- “按照已确认的 Results 和 Figure 2–5，为 Introduction 制作逐段逐句写作蓝图，然后写出完整英文正文。”
- “让 nature-writing 规划 Figure-first 证据链，nature-figure 负责可编辑图件，paper-editor 更新已核验的双语 TeX 并构建 PDF。”
- “仅优化 Discussion 的段落衔接，保留数字、引文、方法和实质论断不变。”
