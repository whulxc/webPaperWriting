# Origin, License and Adaptation Notes

## 本次分发许可

本目录的原创适配文字按 Apache License, Version 2.0 提供。完整条款见 [LICENSE](../../../LICENSE)，适用范围和保留的第三方条款见 [NOTICE](../../../NOTICE)。以下来源及改编边界保持不变，不把第三方图像、论文原文或模板纳入本授权。

This package is a new, self-contained **ChatGPT-oriented adaptation**, not a byte-for-byte installation or full mirrored checkout of either repository. No external scripts or data collection services are installed.

Primary source of design ideas: Yuan1z0825, `nature-skills`, Apache-2.0, https://github.com/Yuan1z0825/nature-skills , especially `skills/nature-writing/SKILL.md` and `manifest.yaml`, reviewed 2026-11-15. The upstream work organizes by task/paper type/section/language/venue; it also depends on separate `nature-shared` references. This adaptation replaces that dependency with concise self-contained original instructions and does not copy all upstream references.

Additional conceptual inspiration: SyntaxSmith, `nature-writing-skill`, https://github.com/SyntaxSmith/nature-writing-skill , reviewed 2026-11-15. Its described Story Craft/Taste approach is summarized independently in this plugin; original corpus extracts, examples, and text are **not copied**. The upstream repository does not present a LICENSE file in the repository root at review time.

**Additional source in v0.2.0:** Michael Levin, *How I write papers*, December 10, 2023, https://thoughtforms.life/how-i-write-papers/ , inspected 2026-11-15. The blog explains top-down/breadth-first outlining, separating narrative design from prose, figure-title-first Results planning, the later composition of Introduction, and the funnel / reverse funnel / hourglass / spiral exposition analogies. The current page also refers to later downloadable Claude-generated teaching slides; their exact individual contents were **not independently inspected** and no copyrighted visuals were imported into this plugin. Levin presents a personal method rather than a journal requirement. All procedures in `top-down-figure-first.md` are new operational syntheses.

**Editorial figure checks used as reference, not redistributed content:** official Nature author guides, https://www.nature.com/nature/for-authors/formatting-guide and https://www.nature.com/nature/for-authors/initial-submission (visited 2026-11-15). These apply to their stated venue/stage; other journals require their own current standards.

All prose, blueprints, example paragraphs and analysis templates in v0.2.0 are newly authored. The added workflow is a synthesis of general scholarly writing principles and permitted analysis of user-supplied publications. No third-party paper text, figures, or graphical templates are bundled or licensed for reproduction. The Nature and Nature Portfolio names identify journals/styles descriptively; this tool is not endorsed by Springer Nature.

When asked to install the exact complete upstream repository (including all static references, templates and examples), handle that as a separate import task with source access, license review and its full dependency tree. Do not report this adaptation as an exact mirror.
