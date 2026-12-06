# Claim–Evidence Ledger and Scientific Consistency

Before substantial rewriting, construct a lightweight ledger. A claim may be scientific, methodological or interpretive. Bind it to actual support and to the conclusion it can justify. Prefer named baselines and comparability over unqualified "SOTA" claims.

| Claim | Status | Evidence pointer | Comparator | Metric/conditions | Uncertainty | Scope | Needed test |
|---|---|---|---|---|---|---|---|
| e.g., method handles reversed traversal | author claim | figure/table or not available | sequence-only model | users/devices/facilities | repeats/CI | seen vs unseen places | reverse-direction held-out test |

Status types: `verified in cited material`, `author-reported but not independently checked`, `planned`, `unsupported`, `contradicted`. Keep numerical values exactly as stated in the verified source, including direction, units, denominators, splits, error bars and exclusions. If results are missing, do not invent placeholders that appear as observed facts; use `[需补充数据]` or explanatory prose.

## Evidence checks tailored to AI/localization

- **Independent unit:** Distinguish windows vs trajectories vs users vs devices vs physical sites. Avoid segment-level leakage across train/test if all windows come from the same facility or session.
- **Baselines:** Compare at matched observations, sensor availability, annotations, data budget, inference latency and evaluation conditions; identify when some baseline cannot ingest the same evidence.
- **Ablation:** When attributing a gain to a component, verify component removal or targeted counterfactual. Improved overall metrics alone do not prove the claimed mechanism.
- **Generalization:** Distinguish unseen facility, device, carry location, user, phone position, walking direction and mobility mode. Report what has actually been tested.
- **Statistics:** Define sample, repeats, paired vs unpaired comparisons, uncertainty summary and confidence intervals when needed. "Significant" implies a justified statistical meaning.
- **Observability:** Do not imply an inertial-only height/vertical displacement is drift-free or directly observable merely because a scene classifier is accurate. Clearly separate learned state, dynamics prior, integrated estimate and independent measurement.
- **Claims with broad scope:** Words like universal, zero-shot, first, robust, fully autonomous, ground truth, unbiased, optimal and causal require specific evidence and definition.
- **Figure integrity:** Textual figures/plots and abstract must agree on data, axes, splits and comparison directions. Figure legends should support standalone interpretation.

## Minimal validation suggestion

For each material unsupported claim, propose a test with input, control, evaluation split, decision metric and failure criterion. Rank by whether removing the claim would alter the main contribution. If there is no evidence, a narrower statement can be more correct than a speculative extra experiment.
