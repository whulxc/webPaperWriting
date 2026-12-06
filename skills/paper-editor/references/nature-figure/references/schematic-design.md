# Scientific Schematics, Figure 1 and Inference Architectures

## Composition selection

Choose a **dominant reading pattern** and, only when necessary, one supplemental pattern:

1. **Input-to-result pipeline**: useful for a sequence of signal transformations, encoder/inference/output. Directionality is monotonic; distinguish observation, latent representation and output.
2. **Physical scene → inference**: use a small spatial example to define sensors, observability bottleneck, states, and how measurements are related. Abstract details do not replace actual geometry.
3. **Two-branch synthesis**: modalities or condition-specific experts feed one defined fusion relation; show where branches share a representation and what remains separate.
4. **Decision tree / Bayesian posterior**: observed evidence influences explicitly labelled hypotheses, with conditional probabilities and aggregation. Avoid decorative branching without mathematical meaning.
5. **Old-versus-new / failure-versus-recovery**: show a scientifically valid contrast only with evidence; do not invent quantitative gaps.
6. **Timeline/event sequence**: show onset/transition/steady interval/termination when temporal relations matter; distinguish fixed sampling from variable event duration.

**Decisive constraint:** if adding a component does not change the reader's understanding of the figure-level scientific claim, remove it or move it to a detail panel. Do not build a cloud of input icons without connecting them to the expert or inference they inform.

## Visual grammar

- Main scientific path: single visual reading direction; state it via placement and a few arrows, not an explanatory paragraph.
- A hierarchy needs three levels at most: **observables → inference mechanism → hypothesis/result** (or another paper-grounded hierarchy).
- Use stable meanings: solid = information/data dependency; dashed = optional/uncertain/feedback (choose exactly one meaning); dotted = secondary constraint or consistency check. Document meanings if >1 edge type.
- Repetition: represent as small stacks or N symbol, not dozens of duplicated icons.
- Keep labels short (noun + one technical verb or state). Long equations belong to Methods unless the equation is the visual point.
- Embed one concrete evidence object per major modality (e.g. spectrogram-like trace for acoustics, RSSI sequence for Wi-Fi, time-series for IMU) **only if the method actually uses it**. Such miniature examples are schematic, labelled illustrative, not synthetic quantitative data passed off as results.
- A probability tree must distinguish prior, likelihood and posterior and use valid notation: if weights are shown, define what is normalized, and never invent numbers to fill branches.
- Complex physical configurations may use a small illustrative scene, but labels/arrows and inferred quantities should remain editable.

## Multimodal expert inference — useful for multimodal Fig. 1

This is an **illustrative design grammar**, not a claim about the installed project's specific method. Confirm experts and outputs from the actual manuscript.

Recommended high-level arrangement:

`observations` → `attribute extraction / evidence preparation` → **`expert layer`** → **`two inference boundaries`** → `posterior hypotheses / spatial interpretation`.

The expert layer must make visible, for each expert:
- its source modality (GNSS, Wi-Fi/BLE, active acoustic, ambient audio, other — only where used);
- the observed evidence/feature actually consumed;
- the scientific attribute or distribution it returns;
- its role downstream (direct likelihood, constraint, prior, class prototype, conditional selector).

Two-boundary layouts:
- **Boundary 1** separates physical observations from learned or inferred spatial attributes. The physical evidence stays visually attached to its source.
- **Boundary 2** separates attribute evidence from hypotheses/decisions (for example morphology and function). Draw the actual information dependencies: whether one posterior conditions on the other, whether experts are combined, or whether there is a shared latent representation must be verified from method details.
- The tree is not a general flowchart: use branching only for true candidate-hypothesis structure. Use geometry or annotation to distinguish class proposals from probabilistic scores.

Suggested Fig.1 alternatives for high-level comparison:
- **A: evidence-rich** — small per-modality evidence cards before experts, a clear middle inference backbone, a compact output tree.
- **B: inference-led** — a central two-stage probabilistic inference axis and fewer expert cards, with inputs placed as evidence attached to each expert.

If both alternatives look sparse, reduce unused whitespace by tightening meaningful links, not by adding extra modules. If too dense, reduce captions or split physical illustration from algorithm logic into panels a/b. Resist diagram versions that grow complexity while weakening the main claim.

## Specialized physics checks

- GNSS: distinguish signal acquisition/correlation/TOA/Doppler from absolute position outputs; no implied indoor direct satellite visibility without measurements.
- Acoustics: distinguish emitted chirps/echoes/ambient audio, and delay/range/inference stages; acoustic rays, path lengths and multipath are scientific symbols, not decorations.
- IMU: label accelerometer/gyroscope and estimated state; 6-axis sensors do not directly observe absolute altitude.
- Wi-Fi/BLE: distinguish RSSI, CSI and sequence descriptors; visual trajectory continuity does not prove identity.
- Vertical transit: indicate human motion, platform motion, enter/exit and constant-velocity ambiguity separately when central to the model.

## Fast design acceptance

A reader should answer, in 5–10 seconds: (1) what is observed, (2) which new mechanism matters, (3) what result is inferred. After 30 seconds the reader should understand which input supports which expert and what arrows mean. If they cannot, restructure before polishing colours.
