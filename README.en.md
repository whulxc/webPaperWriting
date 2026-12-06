# webPaperWriting

**Your experiments are done. Now let ChatGPT write from the evidence.**

“The proposed method showed an improvement.” Compared with what? By how much? Codex can gather the results table, figure sources, and references in your paper’s workspace. ChatGPT reads those same files as you revise. You can check a number against its source or open the diff to see exactly which sentence changed.

[Ask Codex to set it up](#ask-codex-to-set-it-up) · [Try the account-free demo](examples/quickstart/README.md) · [中文](README.md)

## One sentence you can check

![Three synthetic examples. Baseline mean accuracy is 74% and candidate mean accuracy is 78%, a four-percentage-point difference.](docs/media/writing-loop.svg)

The bundled example gives you three paired measurements. The result fits in one sentence. **Across the three synthetic samples, mean accuracy was 74% for the baseline and 78% for the candidate, a difference of four percentage points.** Run the local demo to see the rows in `materials/measurements.csv` and both language revisions in `review/changes.diff`.

## Ask Codex to set it up

Open Codex **in the research project where you ran the experiments** and paste this prompt.

```text
Set up webPaperWriting V2.0.0 in this research project.
Official repository: https://github.com/whulxc/webPaperWriting
Read its README.md, docs/AI_ONBOARDING.md, and docs/INSTALL.md.
Verify the release files against SHA256SUMS. Install in an isolated
Python environment and run the account-free demo first.
Reuse this project's manuscript and connection. Gather its results
tables, figure sources, and references in the paper workspace.
Tell me when I need to sign in or select a connection. Return the
paper directory, what you verified, and a handoff prompt for ChatGPT
that asks it to read a file from this project.
```

Complete the first pairing on a computer. Select the project's connection in ChatGPT, paste the handoff from Codex, and check that ChatGPT can identify the manuscript and read a file you recognize. [AI onboarding](docs/AI_ONBOARDING.md) · [Installation](docs/INSTALL.md)

## Ask ChatGPT for one edit

> Which manuscript revision and table are you reading? Find the least precise sentence in Results. Use that table to name the comparison and its size. Show me the original, your edit, and the source before applying it.

If an experiment is missing, ask the project's Codex to add the result. Once TeX builds and Google Drive are configured, keep the project service online to request a review PDF from your phone.

Prefer to try it locally first? Install the verified release in a Python 3.11+ environment, then follow the [two-command demo](examples/quickstart/README.md). It runs without a ChatGPT or Drive account. Look for `rev-002` and `match` for both manuscript languages.

[User guide](USER_GUIDE.md) · [Supported platforms](docs/COMPATIBILITY.md) · [V2.0.0 downloads](https://github.com/whulxc/webPaperWriting/releases/tag/V2.0.0) · [License and attribution](NOTICE)
