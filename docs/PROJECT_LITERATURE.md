# 让 Chat 按指定文献设计方法、审查科研工程

在科研工程的 Codex 里给一个**问题**和**来源范围**。例如，“请审查当前训练集和测试集的划分是否能检验跨地点泛化。只用我选的 Zotero 集合及 Drive 文件夹，整理材料给 Chat，审查意见回到本项目。”已有工程和文献绑定时，下一轮只需换问题。一个来源即可开始。

## 文献放在哪里

| 位置 | 长期保存的东西 | 本轮怎样用 |
| --- | --- | --- |
| Zotero | 正式题录、原有引用键、合法附件及阅读笔记。可把同一条目加入多个项目集合。 | Codex 读取明确选定的集合。多份附件时先核主文、补充材料和版本。按用途选出最接近的方法、可比基线、反例或边界条件。 |
| 已有 Drive 文献文件夹 | 作者已有的论文、报告或工作文档。 | 读取指定文件夹的直接子项，保留文件 ID、父目录和实际版本。仅存于 Drive 的论文可立即使用，之后按需补入 Zotero。 |
| 当前科研工程 | 实际代码、配置、数据口径及结果版本。已有论文时沿用 `PaperWriting/references/reference_index.json` 和 BibTeX 的引用键。 | Codex 准备可核对的工程材料，把本轮文献目录与代码或材料基线绑定。纯科研工程可以用已授权的 `research-analysis/`。 |
| 项目专属的本机数据目录 | 选文记录、获准的本地全文、PaperQA2 的逐页缓存和版本回执。 | 给 Chat 的目录只取本轮书目、问题、可分享的证据及按需提供的原件。 |
| 本项目的 Drive 交接目录 | 分轮保存可交付的材料和技术审查。 | 已绑定的 `References` 送出文献资料，`Reviews` 收回方法方案和审查意见，均按实际文件夹 ID 定位。 |

这样可以用 Zotero 维护一份题录，Drive 原件保留原位置。相同 PDF 在两个来源出现时收录两个来源身份、检索一次。同一 DOI 的预印本与期刊版有不同文件哈希时分别登记。引用键沿用项目已有值。[Zotero 集合与标签](https://www.zotero.org/support/collections_and_tags)

项目长期保留来源范围。假如集合已有两百篇，Codex 先按题录、关键词和已有阅读记录选出和本次问题最相关的全文，再运行逐页检索。复用上一轮核过的条目和页缓存，新增或换版时生成下一版清单。以前的审查继续指向当时使用的版本。

## 在工程里直接用

首次整理可以在当前工程的 Codex 中说“调用 web论文写作的文献管理归纳”。已有绑定时，这句话会先运行一次同步。可以接一句具体问题，例如“按方法和实验两节排列新文献，找出哪些研究使用按地点留出验证，再把原文核过的发现追加成卡”。

有了本项目知识库，日常直接讨论方法、实验设计或正文主张。Codex 先用只读 recall 查已有卡片，Chat 从本项目上下文或交接中找到当前版知识。需要补证据时再读原页，明确更新资料时执行同步。[可复制的首轮提示和普通问题示例](LITERATURE_QUICKSTART.md)

首次配对时，Codex 读取已有论文设置，缺哪个来源就向作者要哪个 Zotero 集合链接或 Drive 文献文件夹链接。沿用本项目的 Drive 连接及现有私有共享权限。需要子集合或子目录时把对应 ID 一并登记。将下例中的变量换成实际值后，仅需完成一次配对。

```sh
paper-literature bind --project-root "$PROJECT" --project-id "$ID" \
  --zotero-collection "$COLLECTION" --drive-folder "$FOLDER" \
  --state-root "$PRIVATE" --connection-config "$CONNECTION" --publish
```

在工程目录或其子目录内，Codex 可以直接执行以下操作。

| 用户想做什么 | 工程里的操作 |
| --- | --- |
| 整理一次，收录刚放入任一来源的文章 | `paper-literature sync` 每次重新读取已绑定的范围，返回新增论文、来源、卡片、冲突数和共同版本。 |
| 只看上次结果，找给 Chat 的链接 | `paper-literature status` 给出本地入口、上次远端核验的版本和链接。 |
| 查已归纳的知识 | `paper-literature recall --question "按地点留出"` 从当前版卡片的问题、关键词、论文章节和结论匹配，返回原有卡号、页码、适用条件及缺口。 |
| 找支持某一方法或审查意见的原文 | `paper-literature ask --question "held-out sites"` 先同步，按题录和已有卡片选文，再运行原页检索。可以重复传入 `--paper-id` 指定文章，单轮最多检索 20 篇已取得的全文。 |
| 新增另一个集合或文献文件夹 | 在原工程执行 `paper-literature bind --extend --drive-folder "$NEW_FOLDER"` 或 `--zotero-collection "$NEW_COLLECTION"`，再同步。历史版本保留原来的范围。 |
| 在持续收材料时自动收录 | `paper-literature follow` 在当前进程每五分钟复查一次。退出后，下次同步会补收新增材料。 |
| 把已读懂的证据加入知识库 | Codex 核对论文编号、版本和原页，用自己的话写知识卡，再运行 `paper-literature sync --additions cards.json`。已有卡发生变化会进入待复核清单。 |

本地写作工程从写作根的 `references/knowledge/CURRENT.json` 读取当前版本。使用自定义参考文献目录时遵循工程映射。纯科研工程默认用 `research-analysis/literature/CURRENT.json`。各版保留 `START_HERE.md`、`catalog.json`、`cards.jsonl`、`GAPS.md` 和逐文件校验清单。原论文保留在 Zotero 或 Drive；多个来源只在有可靠文件身份时合并。项目私有目录保存取得的全文、逐页检索缓存和问答回执。

Chat 已选择本项目连接时，从 `paper_project_context` 的 `project_literature` 读取当前知识入口。旧连接从本篇 HANDOFF 登记的入口接续。使用 Drive 的会话每轮刷新已核固定导航，再按本轮共同版本读卡片。Drive 的目标是本项目已有的 `References`。只有整版发布并读回核验后才给出本地和云端一致的 `common_version`。来源暂不可读时保留上一版。云端写入待完成时，本地新版本和上次已共享的版本分别列出。Chat 读取入口需要有本项目的 Drive 权限。

`paper-literature engine-status` 可以单独检查 PaperQA2 的实际加载。`ask` 返回原 PDF 的页码、文件哈希和私有证据回执。已核卡记录问题、结论、对应章节及条件，Chat 可直接引用或按需翻原文。引擎初次准备见[PaperQA2 安装与验收](PAPERQA_SETUP.md)。

### 已经把 Google Drive 接到 Codex 的工程

该工程若使用 Codex 的 Drive 账号连接，可在首次配对时用 `--connector-folder` 指定共享知识库的私有输出文件夹，用 `--drive-folder` 指定收新文章的来源文件夹。两者可以不同。Codex 在同一个会话完成目录读取、上传和云端核验。用户仍旧只说“调用 web论文写作的文献管理归纳”。

1. Codex 根据 `sync` 返回的本轮请求和文件夹 ID，逐页读取所有直接成员，交给 `sync --drive-listing`。新条目进入同一个项目目录。原项目共享多个方向的 Zotero 集合时，配对时可传 `--project-bibliography` 指向本篇实际 BibTeX 或书目索引，保留原稿引用键及待核清单。
2. Codex 按本地返回的计划在指定知识库文件夹上传或复用同字节成员，再用 Drive 读取真实文件 ID、完整文件字节及元数据。`drive-render` 生成可直接打开的导航，`drive-confirm` 核对整版及固定导航。成功后把 `stable_entry_url` 给 Chat。此方式需要活动的 Codex Drive 连接。已配置独立 OAuth 的工程可由命令直接完成上述云端操作。
3. 仅在 Drive 有全文时，Codex 读取指定文件，用 `cache-drive --file-id ID --pdf PATH` 保存到本项目的私有原文缓存，再用 `ask` 找原页。原文哈希和文件归属会再次核对。已绑定工程的参考文献区只读时，派生知识库会放入该篇可写审阅目录的 `literature-knowledge`。`status.local_entry` 给出实际位置。

## 日常协作

1. **本地 Codex 备料。** 根据问题读取当前工程，记下所审代码或材料的实际版本。若工作区有直接参与分析的未提交文件，将其实际字节哈希计入基线。首次确定 Zotero 集合链接和 Drive 文件夹链接，Codex 自行解析 ID、查归属、收完分页并挑选相关条目。需要子集合或子文件夹时显式登记。库里缺少的反例或基线列为待补。
2. **按问题选读法。** 熟悉的几篇文献可以让 Chat 按清单打开可访问的原件。需要跨篇比较时，由 Codex 在本机让 PaperQA2 从本轮选定的最多 20 篇全文里检索。Chat 收到论文编号、实际 PDF 页、原件哈希及允许分享的短摘录。页号从 PDF 的第 1 页计数，可能与期刊印刷页码不同。题录、无文本页和需另行获取的全文均保留具体缺项。
3. **Chat 做工程判断。** 在配对连接打开指定工程材料和文献，逐项说明工程现状、原文条件、推断及建议。例如某论文按地点留出测试，当前脚本按记录抽样。先分别定位论文页与脚本划分处，再判断这个差异是否影响本研究的泛化主张，最后给出能区分两种解释的实验。只读到题录时可以发现候选论文，实质判断需取得原文或可靠的作者核对记录。
4. **追问沿用同一库。** Chat 可以按已有链接或项目文件继续读原页。要重新检索时，把“当前项目、文献集版本、新问题或英文术语、缺少什么证据”发回原 Codex。换问法可复用已核 PDF 的页缓存。需要扩大来源范围时列出候选及原因，新增后冻结下一版。写每次查询各自的输出文件。
5. **收回审查并决定怎么用。** Chat 将带返回标识的 Markdown 保存到指定项目的 `Reviews`，返回实际文件 ID。Codex 取回，核工程基线、文献集和本次问题，回原页及工程位置复核。将意见标为采纳、待实验、需补文献或不适用，写明理由。采纳的文献支持关系可进入既有项目证据记录，引用键再用于论文。有工程改动时，按本次授权执行或提交供作者决定。

## Codex 如何执行

`paper-literature --help` 提供下列本地命令。本次维护源码包含此入口，使用已有归档包时先核其中是否列有该命令。下列路径、ID 和环境变量由 Codex 用该项目实际值填写。用户只提供问题和来源范围。

**取得有归属的题录。** `scope.json` 登记本次的 `project_id`、`project_revision`、`zotero_collection_keys`、`drive_folder_ids`，以及 `schema=paper-studio.literature-scope.v1`。余下材料放项目专属数据目录，该目录位于科研连接和 Drive 源同步的公开读取范围之外。

```sh
paper-literature observe-zotero --scope "$TASK/scope.json" --engine-scripts "$LIT_SCRIPTS" --output "$TASK/zotero.json"
paper-literature observe-drive --scope "$TASK/scope.json" --connection-config "$PROJECT_CONFIG" --output "$TASK/drive.json"
paper-literature prepare --scope "$TASK/scope.json" --selection "$TASK/selection.json" \
  --zotero-snapshot "$TASK/zotero.json" --drive-listing "$TASK/drive.json" --output "$TASK/r01"
```

只使用一个来源时，运行对应的观察命令，并只向 `prepare` 传该来源的回执。Zotero 观察命令在运行 Zotero 桌面端的宿主上执行，使用已安装的本地文献检索适配器，只读个人库的指定集合。群组库需要另外取得可核归属的受支持来源。Drive 观察需要同项目已配置且能看见所选文件夹的连接，也可由现有 Drive 工具定向查询并取得同格式的完整回执。只读一页搜索结果时应记为部分覆盖。[Zotero 本地读取接口](https://www.zotero.org/support/dev/web_api/v3/basics) · [Drive 文件清单](https://developers.google.com/workspace/drive/api/reference/rest/v3/files/list)

Codex 根据实际回执生成 `selection.json`。每条给出 `paper_id`、可读书目信息 `citation`、DOI 或稳定身份、已有项目引用键（如有）及来源。Zotero 来源登记集合和父条目 key。Drive 来源登记 file ID 和直接父目录。全文须先核题名、版本、可读性及合法来源，再登记实际本地路径、SHA-256 和 `fulltext_verified`。Google 原生文档先保存明确版本的获准导出件并记录原件 ID 与版本。输入为快捷方式时核实其实际目标及所属的获准目录。

本地可读且适合将短摘录交给 Chat 的全文可设 `fulltext.share_excerpt=true`。其余按页码定位，仅在当前账号获准打开原文时继续核对。源码里的[合成示例](../examples/literature_corpus/run.py)提供可执行的范围、清单和返回件样本。

当同一 Zotero 条目挂有多份附件，可以使用本机文献检索适配器按选定条目核其子附件。在已有附件回执时将 `attachment_key` 写入 Zotero 来源，以便区分主文、补充和不同版本。只有父条目时先核对本地全文与题录。Drive 二进制全文与来源回执的 SHA-256 或 MD5 相符后进入检索。

**原文少时直接交给 Chat。** 放入本项目已授权阅读位置的文件是 `chat/reading-index.json`、实际工程说明、可读的文献原件或私有文件链接，以及下面生成的提示。目录清单的条目也可能只有题录，应以实际可见内容为准。

```sh
paper-literature brief --bundle "$TASK/r01" --question "$QUESTION" --purpose method \
  --context research-analysis/engineering-handoff.md --output "$TASK/r01/chat/CHAT.md"
```

**跨篇找证据时先运行 PaperQA2。** 对已配对工程，直接使用 `ask`。对已经准备好的固定轮次，可以用同一个入口运行 `query`。软件会定位独立环境、分词资源和适配器。缓存放项目私有数据目录，`chat/` 保存本轮可交付结果。

```sh
paper-literature query --bundle "$TASK/r01" --question "$QUESTION" \
  --cache "$TASK/reading-cache" --output "$TASK/r01/chat/evidence-q1.json"
paper-literature brief --bundle "$TASK/r01" --evidence "$TASK/r01/chat/evidence-q1.json" \
  --purpose review --context research-analysis/engineering-handoff.md \
  --reviews-folder-id "$REVIEWS_ID" --output "$TASK/r01/chat/CHAT-q1.md"
```

本入口采用本地稀疏检索，按原文用语查找往往比只用中文转述更合适。它返回可核的候选页，适用条件、矛盾及证据是否支持工程判断由 Chat 和 Codex 回原文核实。扫描版可先取得经过核对且保留页映射的可读副本。独立的在线模型服务有其预算和授权，在本路径中无需配置。[PaperQA 官方项目](https://github.com/Future-House/paper-qa)

**交回本工程。** 工程与论文连接采用已启用的角色。论文或组合连接可用所登记的读文件入口，有合适权限时用 `paper_evidence_read` 读本项目 PDF 原页。单独的科研连接可以用 `research_read` 读工程和证据文本。Drive 上按选定的文件 ID 读原件。需要普通附件时，把相同的清单、证据、工程说明和获准原件附在 Chat 中。私有全文清单和缓存保留在本机。

将本轮可分享的文件放入现有论文写作根的 `references/<轮次>/` 或科研根已授权的 `research-analysis/<轮次>/`，在工程交接中记录实际位置。经项目源同步去 Drive 时，仅把对应的可交付文件加入原配置的同步清单。纯科研连接通过已有 Drive 连接或附件传递。给新 Chat 的短提示注明本轮入口及工程基线。

已有来源同步的连接用 `paper_source_sync(action="import_review", remote_file_id=..., destination=...)` 先预览，再按现有授权将文件创建到本项目的审查目录。当前自动导入需要 Drive 能核字节校验的文件。原生 Google Docs 的意见先导出为 Markdown 或文本并作为文件保存到同一 Reviews。只有普通 Drive 连接的工程可按实际文件 ID、父目录和文件版本下载，或从 Chat 收取同件附件，保存为新审查文件。[Google Drive 文件下载与文档导出](https://developers.google.com/workspace/drive/api/guides/manage-downloads)

```sh
paper-literature check-review --bundle "$TASK/r01" --evidence "$TASK/r01/chat/evidence-q1.json" \
  --review "$LOCAL_REVIEW" --current-revision "$CURRENT_ENGINEERING_REVISION"
```

直接阅读模式向 `check-review` 传原来的 `--question`。当前基线从项目重新读取。输出 `inputs_matched` 表示工程与文献交接身份对齐，报告内每个科学判断的核验仍记录在工程中。
