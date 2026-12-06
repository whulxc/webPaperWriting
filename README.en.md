# webPaperWriting

[简体中文](README.md) | [English](README.en.md)

![webPaperWriting](docs/media/cover-en.png)

**Your experiments are done. Why does your paper sound like a rebuttal?**

Codex for research engineering. ChatGPT for scientific writing.

[![License](https://img.shields.io/badge/License-Apache--2.0-blue.svg)](LICENSE)
[![Release](https://img.shields.io/github/v/release/whulxc/webPaperWriting)](https://github.com/whulxc/webPaperWriting/releases)

## Scientific findings deserve clear writing

webPaperWriting is an open-source scientific writing project that connects Codex, ChatGPT, and the researcher's existing workspace.

Codex organizes research materials, experimental results, methods, figure sources, and references. ChatGPT uses the same evidence for scientific discussion, manuscript writing, translation, and revision.

## Same findings. Two writing styles.

**Defensive writing**

> Although the proposed method improves macro-F1 and target-class recall, these results do not necessarily imply superiority across all scenarios. They primarily demonstrate the feasibility of the proposed approach.

**Evidence-first writing**

> Compared with the baseline, the proposed method improves both macro-F1 and target-class recall.

The example illustrates how unnecessary defensive phrasing can be removed while preserving scientific meaning.

## Research workflow

![Research workflow](docs/media/research-workflow.png)

- Evidence-first scientific writing and anti-defensive editing.
- Project-grounded scientific discussion.
- Bilingual manuscripts and reviewable revisions.
- Scientific figures with supported editable sources.
- Project-specific literature knowledge libraries.
- Versioned manuscripts and configured online PDF review.

<a name="ask-codex-to-set-it-up"></a>

## Get started

Open the target research project in Codex and provide the following prompt:

> Install and configure webPaperWriting for the current research project using its official repository:
>
> https://github.com/whulxc/webPaperWriting
>
> Detect the operating system, Python environment, CPU architecture, available WSL environment, and existing project connections. Select a documented installation route.
>
> Verify the official release assets, install the software and writing skill in an isolated environment, and validate the local demo.
>
> Preserve existing research data, code, and environments. Complete the necessary project setup and return a ready-to-use ChatGPT handoff prompt.

Installation routes cover Windows, Linux, and macOS. Controlled builds use x86_64 Linux, including WSL2. The [compatibility guide](docs/COMPATIBILITY.md) records the validation scope for each platform.

For the account-free demo, install the [verified V2.0.0 release](https://github.com/whulxc/webPaperWriting/releases/tag/V2.0.0) in a Python 3.11+ environment and run the [two quickstart commands](examples/quickstart/README.md). For a real project, select its [WebCodex](https://github.com/yyjeqhc/webcodex) connection in ChatGPT on a computer and use the handoff prompt to read back one known file.

## Documentation

[Installation](docs/INSTALL.md) · [AI Onboarding](docs/AI_ONBOARDING.md) · [Quickstart](examples/quickstart/README.md) · [Workflow](docs/WORKFLOW.md) · [User guide](USER_GUIDE.md) · [Compatibility](docs/COMPATIBILITY.md)

## License

[Apache-2.0](LICENSE). Third-party components retain their [respective licenses and notices](NOTICE).

Contributions and feedback from the research community are welcome.
