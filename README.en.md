# webPaperWriting

[English](README.en.md) · [中文](README.md) · [Download v2.0.0](https://github.com/whulxc/webPaperWriting/releases/tag/V2.0.0) · [Setup guide](docs/INSTALL.md)

**Does your Codex draft read like an engineering report? Let ChatGPT write the Results paragraph with the data in front of it.**

“The proposed method showed an improvement.” Over which baseline? By how much? The answers are usually in a table that Codex already helped you produce.

webPaperWriting lets Codex collect the measurements, figure sources and references in the paper’s `PaperWriting` directory. Pair ChatGPT with that same project and ask it to revise a sentence. You can check the numbers against the table and open the diff to see exactly what changed.

![Illustrative edit using three synthetic fixtures. Mean accuracy goes from 74% to 78%, a gain of four percentage points.](docs/media/writing-loop.svg)

### Try one sentence

> Read the results table and rewrite the second Results sentence. Name the comparison, give the size of the change, and keep the sample count and units. Show me both versions.

The bundled example says accuracy “improved by 4%.” The three synthetic fixtures tell a more precise story. **Mean accuracy rose from 74% to 78%, a gain of four percentage points.** Run `paper-demo` to inspect the three rows in `materials/measurements.csv` and the bilingual revision in `review/changes.diff`. [Run the local demo](examples/quickstart/README.md)

### Use it with your own paper

1. **Pair the project on a computer.** In the project’s Codex session, ask it to collect the experimental evidence and give you a handoff prompt for ChatGPT.
2. **Pick the sentence.** Tell the paired Chat which table to read and which paragraph to revise. If the evidence is missing, ask the project’s Codex to fill that specific gap.
3. **Read the revision on your phone.** With the project service online and a TeX build and Google Drive configured, ask Chat for this revision’s review PDF.

[Installation](docs/INSTALL.md) · [Setup with Codex](docs/AI_ONBOARDING.md) · [Supported platforms](docs/COMPATIBILITY.md) · [Download v2.0.0](https://github.com/whulxc/webPaperWriting/releases/tag/V2.0.0)

## Give Codex this setup prompt

> Install webPaperWriting V2.0.0 from https://github.com/whulxc/webPaperWriting and verify its release checksums. Run paper-project setup in this research project, collect the experiment evidence, figure sources, references and author decisions in PaperWriting, reuse existing connections, and give me a short handoff prompt for ChatGPT.

[Full guide](USER_GUIDE.md) · [License and attribution](NOTICE)
