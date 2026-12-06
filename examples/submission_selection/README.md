# 从作者确认的文件清单生成最小投稿包

在论文的 Codex 会话里说“按当前已确认稿件准备投稿包”。Codex 从本稿的作者决定和已接受版本生成 `reviews/submission.json`，将源路径、ZIP 内路径和实测 SHA-256 列给作者。如果已确认的清单排除了补充材料，历史补充文件继续留在项目里。下面是一个主稿和书目的清单形状，SHA 字段填写实际文件的 64 位十六进制值。

```json
{
  "schema": "paper-studio.submission-selection.v1",
  "project_id": "synthetic-selection",
  "revision": "accepted-r2",
  "members": [
    {"path": "manuscript/main.tex", "archive_path": "main.tex", "sha256": "<main sha256>"},
    {"path": "references/example.bib", "sha256": "<bib sha256>"}
  ]
}
```

`path` 相对于已确认的 `PaperWriting`。可选的 `archive_path` 只改变包内路径，按主稿的图、书目和模板依赖填写。原样保留目录布局时可省略。清单及哈希可以由 Codex 直接生成，作者决定是否采用该版。先检查并读取确认清单的哈希。

```bash
paper-submission-check --paper-root /absolute/project/PaperWriting --selection reviews/submission.json
paper-submission-check --paper-root /absolute/project/PaperWriting --selection reviews/submission.json \
  --expected-sha256 <accepted-selection-sha256> --zip /absolute/output/submission.zip
```

需要核对关键实验数值时，在清单中加入可选的 `claims` 数组。使用项目已有材料交接返回的 `manifest_relative_path`、`material_revision` 和证据 ID。每一项指定需要核实的唯一原句，`{value}` 对应冻结交接的一个标量，可直接取预先按照论文统计口径生成的展示字段。两种语言各登记自己的句子。

```json
{"manuscript": "manuscript/main.tex", "sentence": "The frozen threshold was {value}.",
 "handoff_path": "materials/handoffs/accepted/manifest.json",
 "handoff_sha256": "<material_revision>", "evidence_id": "threshold", "source_index": 0}
```

CLI 核对项目、文件身份、已登记的数值句和所选 TeX 的常见字面引用键。正文换行及十进制末尾的零可以不同。比例转百分数或四舍五入取冻结交接中的展示字段。常见的 `\cite`、`\bibitem` 及 biblatex 的 `\entry` 按字面核对，自定义引用宏和多重引用命令由稿件的 BibTeX 或 Biber 实际编译核对。有缺项时返回给原 Codex 的补料提示。勘误后的材料生成新的确认清单。源件的字节一经核对即用于 ZIP，同名异内容的旧包会被保护。ZIP 记录 `dependency_closure=requires_independent_build`。最终另在干净目录解包，按该稿已登记的配方编译，核对模板、图源、子文件、参考文献与真实 PDF。文献的全文支持、作者采纳和期刊要求沿稿件的原有审阅记录核验。
