# webPaperWriting

[English](README.en.md) · [中文](README.md) · [Download v2.0.0](https://github.com/whulxc/webPaperWriting/releases/tag/V2.0.0) · [Setup guide](docs/INSTALL.md)

**Ask ChatGPT to revise one sentence from your phone. Open the diff and see the data behind the edit.**

Codex gathers the experiment files in your research project. ChatGPT writes against that material. A configured build host and Google Drive deliver a PDF you can open on your phone. The editable manuscript, figures and revision history live with the project.

![A synthetic revision using three fixtures, comparing 74% with 78% and reporting a four-percentage-point gain.](docs/media/writing-loop.svg)

### Try it with one sentence

The included example calls a change from 74% to 78% a “4% improvement.” The revised English and Chinese text names the two means and the **four-percentage-point gain**. Open the three-row CSV and the diff to check the claim yourself. The local demo uses synthetic data and runs offline once dependencies are installed.

### Use your own manuscript

1. **Pair once, on a computer.** Open the research project in Codex and ask it to set up webPaperWriting, collect the materials and give you the handoff prompt. Connect your project, tunnel and optional Drive folder.
2. **Edit from Chat.** With the project service online, ask the connected Chat to revise just one sentence, preserve the numbers and citations, and show the change.
3. **Review the actual PDF.** On a project with a TeX build and Drive configured, ask for this revision’s PDF. Keep the source and figures in the project for the next round.

[Install and try the demo](docs/INSTALL.md) · [Set up with Codex](docs/AI_ONBOARDING.md) · [Platforms and validation scope](docs/COMPATIBILITY.md)

If it saves you a hunt through old drafts, give the project a star. If setup gets in your way, open an issue and tell us where.

**v2.0.0** ships a source archive, Python wheel, standalone writing skill and SHA-256 checksums. [Release assets](https://github.com/whulxc/webPaperWriting/releases/tag/V2.0.0) · [Full guide](USER_GUIDE.md) · [License and attribution](NOTICE)

## Give Codex this setup prompt

> Install webPaperWriting V2.0.0 from https://github.com/whulxc/webPaperWriting and verify its release checksums. Run paper-project setup in this research project, collect the experiment evidence, figure sources, references and author decisions in PaperWriting, reuse existing connections, and give me a short handoff prompt for ChatGPT.
