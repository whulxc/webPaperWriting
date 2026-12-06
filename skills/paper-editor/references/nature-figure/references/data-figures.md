# Data-driven Scientific Plots and Statistical Integrity

The chart type follows the variable, inferential question and unit of replication—not a fixed Nature aesthetic. A data source is mandatory for numerical chart creation; when absent, produce a non-quantitative template or concept and mark it as such.

## Required reference-first selection (2026-11-16 update)

**Mandatory for all quantitative result/error figures:** consult [Standard Data-Figure Reference Catalog](standard-data-figure-reference-catalog.md) before choosing or redesigning a chart. It contains 18 established representations, each with an actually verifiable peer-reviewed figure number or an official statistical/software example, mathematical/data expectations, failure and missingness policies, and a disallowed-substitution note. Check the actual citation/figure source rather than inventing a layout from memory. For error-threshold success curves with failed returns, use the separate [Fixed-Denominator Threshold Success Case](error-threshold-success-case.md) grounded in standard ECDF, and require real per-sample data before plotting. For standalone graphic source provenance, use the existing webPaperWriting `figure-panel-provenance` rules when present; this plugin does not silently alter a managed project.

**Before drawing**, record `scientific question -> selected standard chart ID -> verifiable paper Fig. or official example -> data fields and independent unit -> error/failure convention -> reason for adoption/rejection`. No unreferenced new statistical visual grammar for an ordinary plot. A new form, if truly needed, is a method contribution requiring explicit mathematical definition and validation—not an automatic pretty redesign. If only summary metrics exist, do not synthesize raw error distributions or CI bands.


## Choose charts

- Trend or response over ordered continuous x → line/scatter with observed x spacing; show per-run traces or uncertainty band as appropriate.
- Paired repeated measurements → paired points and connecting lines where the pairing is substantive; do not pretend independent observations.
- Small grouped comparison → points with intervals, not necessarily bars. For counts and totals, bars with meaningful zero can be appropriate.
- Distribution across cohorts → beeswarm/strip, box/violin, empirical cumulative distribution; disclose N and quantile/whisker definition. Small-N: show individual values when possible.
- Many models across datasets or facilities → heatmap, forest plot, paired differences, small multiples, or per-facility distributions; aggregate metric alone may hide deployment variation.
- Time-frequency GNSS/acoustic/IMU → spectrogram or correlation/likelihood surface with physically correct axes, units and colourbar, not arbitrary smooth art.
- Confusion matrices → percentages or counts with explicit denominators and colourbar; define row/column normalization.
- Geographic paths and positioning error → map/trajectory with scale/aspect, ground truth vs predicted, coordinate frame and source; do not distort geometry by unequal scaling without disclosure.

## Statistical contract

For each panel record: underlying `N` at the correct independent level; repeated seeds, subjects, facilities, sessions, or folds; comparison groups; estimator; aggregation; distribution of replicates; uncertainty indicator (SD, SEM, CI, quantiles) and its computation; statistical test and multiple-comparison treatment if claimed. A colour-coded significance mark without a test, correction and N has no scientific meaning. Do not infer P values or CI limits from a published chart's pixels.

Use repeated-run distributions and uncertainty when appropriate. Be careful with clustered and longitudinal data: treating thousands of IMU windows from a few facilities as independent facilities can exaggerate certainty. If the experimental unit is an event, facility, subject, or device, report it accurately. Distinguish random window splits from cross-facility/cross-user generalization. For experiments with a single outcome and no repeat measure, do not invent error bars just to look published.

## Processing and provenance

Preserve source files, scripts, seed/configuration, version hashes and output dimensions when the environment supports them. Keep axis labels and units in code as named constants. Check that plotting transformations (normalization, smoothing, interpolation, outlier removal, log axis) are intentional and labelled. Never alter data to make trend or ranking more attractive. For image panels, preserve raw image integrity and disclose adjustments permitted by the target journal.

Use a reproducible plotting backend actually available in the host: Python matplotlib, R ggplot2, or another verified one. Exports should include vector PDF/SVG and optionally a transparent/white PNG for preview (not replacing source). For Python, set PDF font embedding appropriately and inspect text, but do not claim the PDF is fully editable if labels have been outlined or rasterized.

## Relevance to localization/signal processing

Illustrate spatial and statistical error honestly: 2D plan coordinates vs relative 3D motion, trajectory alignments, floor segmentation, cross-device splits, SNR, multipath/noise regimes, confusion between motion modes, dwell/transition periods. When drawing acoustic or GNSS delay/Doppler surfaces, use actual sampled data and axis definitions. If demonstrating a conceptual operation without real data, label it an illustration and avoid quantitative ticks implying measured results.
