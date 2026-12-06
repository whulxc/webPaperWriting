# Use Together with the Existing paper-editor / ChatGPT Workspace

This plugin adds *writing decisions* only. It does not replace the user's installed `paper-editor` connection to their PaperWriting projects, the `anti-defensive-writing` skill, Drive publishing, TeX building or version management.

When the user supplies a verified project ID and asks to work in it, follow `paper-editor` for identity (`paper_runtime_status`, project context, version/handoff), permissions, source retrieval, write steps, build/preview and link delivery. It is wrong to guess the current project from prior chats or from a tunnel's display name. For revisions use the confirmed version; do not claim installation of this writing plugin updates an old local WSL skill or pushes to other tunnels automatically.

Suggested sequence for a substantial manuscript revision: (1) `paper-editor` verifies exact project+version and retrieves original bilingual source/figures; (2) nature-writing audits story, claims and evidence; (3) deliver a revision proposal or make the authorized changes; (4) run anti-defensive wording and scientific QA; (5) `paper-editor` builds/checks and publishes through its configured permitted channel; (6) report actual version and deliverables.

For ordinary chat text rewriting, work directly from the text provided; do not invoke project tooling needlessly. For bibliography/recent Nature guidelines, use current, verified sources. Do not depend on shell, local drives or file paths that ChatGPT cannot access.
