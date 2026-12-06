# Visual Design System for Scientific Figures

This is an adaptable house style, not a claim that a set of aesthetic choices is mandatory for all Nature journals.

## Geometry and hierarchy

Start with the expected printed width and panel count. Set canvas size in physical units (mm/inches) and test text at final display size. Use a consistent baseline grid and proportional gutters. Ensure every connector lands on a relevant source or target edge and never crosses text. Prefer quiet neutral containers and a single focus colour for the paper's contribution. Avoid gradients, drop shadows, decorative radiating lines, pseudo-3D, exaggerated icon styles, dark background unless scientific images require it, and every-panel-different colours.

Useful tiers for architecture drawings: primary mechanism (dominant), sensor/evidence cards (medium), supporting prior/constraints (muted). Use whitespace as separation, not empty decorative margins. Repeated items should be aligned and sized by semantic importance, with consistent edges and caption baselines.

## Colour semantics

- Categorical classes: an accessible discrete palette with more than hue alone distinguishing groups. A common starting point is Wong/Okabe–Ito (blue `#0072B2`, sky `#56B4E9`, orange `#E69F00`, green `#009E73`, vermilion `#D55E00`, purple `#CC79A7`, black `#000000`, yellow `#F0E442`), applied sparingly and tested on white.
- Magnitude/probability/range: sequential perceptually ordered palettes such as `viridis` or `cividis`; label endpoints and units.
- Positive/negative residual around a meaningful midpoint: diverging palette centered at that midpoint; show colourbar and zero.
- Do not use rainbow/jet for scientific magnitude. Do not rely solely on red vs green or on colour without text/shape/style distinctions.
- Same method/class must have the same colour across all figures; avoid new arbitrary colours per panel.
- Black/dark grey for high-contrast text; only lighter grey for genuinely secondary lines, never unreadable labels.

## Typography

Prefer Arial/Helvetica or a comparable legible sans for vector art; keep text live/editable and embed fonts when exporting PDFs, subject to actual technical support. For currently published Nature figure guide: panel letters are lowercase bold upright 8 pt, other figure labels usually 5–7 pt at **final print size**. These are production specs for applicable Nature figure workflows, not a fixed layout for an IEEE manuscript, web image or doctoral presentation. Do not shrink type to make a cramped figure fit; edit or split content.

Maintain a restrained hierarchy with distinct label roles. Avoid more than 2–3 font weights and 2–3 functional sizes for a schematic, except panel markers. Place multi-panel letters at a consistent top-left visual anchor. Use clear SI units, subscripts and mathematical glyphs; preserve formula symbols from the manuscript. Prefer sentence case in axes and labels and consistent notation across captions.

## Design pitfalls

- A title above every plot or thick outer frames crowding data; the caption can contain the figure title where journal conventions support it.
- Large legends repeated in every panel; use one compact shared legend or direct labels.
- Misaligned plot areas even when figure rectangles align; axes must line up after tick label extents.
- Repeated icons with different drawing styles or inconsistent physical meaning.
- Arrows crossing labels, lines ending in whitespace, and connector colour used decoratively.
- Small-looking charts that become unreadable when scaled down in manuscript PDF.

## Official references to verify at submission time

https://research-figure-guide.nature.com/figures/preparing-figures-our-specifications/
https://research-figure-guide.nature.com/figures/building-and-exporting-figure-panels/
https://www.nature.com/nature/for-authors/initial-submission
