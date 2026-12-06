---
name: paper-editor
description: web论文写作（旧称 Chat论文写作，调用名 `paper-editor`）：在已绑定项目中，普通方法比较、科研假设、实验设计审查或论文写作问题需要文献依据时隐式使用，先查本项目当前知识卡及出处。用户要求文献管理归纳、同步文献、更新项目知识库或整理科研材料时，按实际绑定整理和增量同步。用户要求详细计划、预计耗时、GPU 等资源预估并放 Drive 交 Codex 时，按当前工程方案给作者实际审阅链接和可直接执行的 prompt，Codex 在现有授权内自主连续推进。用户制定、归档或接管跨阶段科研方案，或给出已绑定的长链 Drive 入口时，默认按 Drive 当前完整协议组织 Chat 科学审查、Codex 工程执行与授权服务器计算。用户在 Chat 查看本工程服务器训练、作业、日志或专属路径文件时，沿已登记的服务器只读入口直接查询并报告实际观测时间。用户在 Chat 说“让本工程的 Codex 帮我查一下”或“问本项目 Codex”时，按该次授权把当前具体问题与必要出处交给已绑定工程的主会话，实际投递并持续读回该轮 final。科研问题需要服务器原始记录或连续矩阵时，沿项目登记的方法交接请求、执行和回传。用户说“让本项目的 Chat 分析刚讨论的问题，把结果带回来”或要求给指定 Chat 发一句话时，Codex App 核对活动普通 ChatGPT 的编号与分区、投递一次并读回同一轮答复。用户说“开个 Chat 帮我分析”时默认给一个中性开场链接，用户点开后由 Codex 识别新对话并接续。在 Chat 写作会话中，继续写论文、修改摘要、翻译、双语审阅、润色、返修、排版及审阅件交付由当前 Chat 主笔，沿项目工具完成；Codex 仅接工程专项或作者明确点名的委托。写作联合 Nature Writing、Manchester Academic Phrasebank 和 Anti-Defensive Writing，图件及图注叠加 Nature Figure 与 Figure Panel Provenance。按真实宿主、已核项目及连接执行。
---

# web论文写作

技能版本 **0.9.33**；共享契约 **paper-editor.project.v1**。WSL 原生用户技能 `~/.agents/skills/paper-editor` 是本机 canonical source；webPaperWriting 管理工程的 `skills/paper-editor/` 保存核对后的分发源，继续由现有打包器生成 Windows Codex App/镜像和 ChatGPT 包并核对哈希。维护先改 WSL canonical，再同步已核分发源；已安装副本的独立修订先审查合并，不以旧安装标记覆盖用户修改。各副本中的 `.paper-editor-generated.json` 只是分发核对清单（记录与分发源一致的文件哈希），不改变 WSL 源的权威地位。Skill版本、Paper Studio版本、公共规范release和论文工作/构建版本分别记录，不因 Drive 中 `v2.0` 目录改名把本Skill改名为2.0。技能不产生新的云端、凭据、Zotero 或训练授权；用户已明确授权的目录归集、重命名和修复按原范围执行，不重复索取同一批准。

本包原创工作流指令及自有写作、图件适配指南按 Apache-2.0 提供，完整条款见 [LICENSE](LICENSE)，适用范围和第三方保留项见 [NOTICE](NOTICE)。Anti-Defensive Writing 及其他第三方材料保留原许可。

软件及工作流的英文名为 `webPaperWriting`，配套技能显示名为“web论文写作”，兼容用户沿用的“Chat论文写作”称呼。技能调用名 `paper-editor`、目录名、`paper-editor.project.v1` 契约和既有软件标识继续兼容。实际项目、Drive 目录与旧回执按其真实身份读取。

## 从实验材料接到写作

先按[作者决定与双端接续](references/author-decisions-and-handoff.md)读取当前稿、作者已确认的决定及最新增量交接。Codex 用已填好的短提示把本稿交给一个 Chat 连接；Chat 缺材料时给可原样发回 Codex 的补料提示。重点图主动提出科学问题和参考图，再由真实数据与本机可编辑源制作。期刊、范文、文献位置、双语审阅和投稿清单沿同一入口接续。完整行为回放见[合成回归案例](references/workflow-regression-cases.md)，实际模型与宿主执行后再报告通过情况。

## 在 Codex App 内委托 Chat

用户说“让本项目已有 Chat 分析刚才的问题”时，由 Codex 整理背景，核对活动对话和项目分区，发送一次并带回同一轮答复、工程依据与原对话链接。指定逐字发送时保留原话。用户说“开个 Chat 帮我分析”时，默认在当前 Codex 给一个可点击的中性开场链接。用户点开后，Codex 按首条消息找到新普通 Chat，交付问题并把同轮回复带回。用户指定只用桌面 App 时沿用该入口。详见[App 会话委托](references/app-chat-handoff.md)。

## 长链科研与 Drive 接续

用户制定、归档或接管跨阶段科研方案，或给出已绑定的长链 Drive 入口时，默认按[长链科研接续](references/longchain-drive-handoff.md)读取本项目 Drive CURRENT、HANDOFF 和指针指定的完整协议，核对原始 UTF-8 字节哈希。Chat 负责科学讨论、阶段取舍与独立审查，Codex 负责工程执行、验证与跨会话交接，大型服务器承担已授权计算。普通已授权开发连续推进，关键阶段沿指定 Chat 实际回读审查，方案换版保留历史并经读回核验后切换指针。交付简明结论、取舍、下一步及已核 Drive 入口。

详细 XXX 计划按[详细计划与资源模板](references/detailed-plan-template.md)列目标、阶段依赖、耗时与排队并发、GPU·h/CPU/RAM/存储、来源和校准，交实际 Drive PDF 审阅与同源协议/CURRENT/HANDOFF，以及填好真实项目、版本、校验和授权的 Codex prompt。常规阶段自动验收后连续推进，用户明确只要计划时完成交付并记录尚未启动。

## Chat 直接查看工程服务器

查看训练情况、运行状态或服务器文件时，按[服务器直接读取](references/server-read.md)先核当前项目的 `server_read` 登记。Chat 通过本连接 `paper_read_files` 的 `@server` 路径发现专属根，再读取实际作业、日志与文件；已登记范围递归可读，续聊和新会话沿用同一工程绑定。按本轮观测时间和原始证据说明训练进度。首次缺少范围时由本机 Codex 用 `paper-project server-bind` 补齐本工程连接。

## 服务器材料分析与回传

科研问题需要服务器上的连续记录或未导出的矩阵时，按[服务器分析交接](references/server-analysis-handoff.md)读取本项目登记的范围与固定方法。Chat 把请求写入共同工单，活跃 Codex 核验后执行并回传许可的派生图和出处，Chat 重新读取结果继续分析。待处理、已提交、已完成和图像已查看均按真实证据报告。

## 普通科研问题使用本项目知识

用户在已绑定项目中比较方法、讨论假设、审查实验设计或写论文，且本轮判断需要文献依据时，自动读取本项目已有知识。先沿[文献同步与知识接续](references/literature-sync.md)的普通使用入口定位当前版本，按问题查现有卡片、实际出处及对应工程位置，直接完成用户这次分析。既有卡片不足时再核原页或定向补查。建库、刷新来源和发布按用户本次明确的整理或同步意图进入。

Codex 优先运行只读 `paper-literature recall --question "<本轮问题>"`，取得本项目当前版本的相关知识卡和出处。旧环境尚无 recall 时，从 `paper-literature status` 或本项目已有入口取得知识库路径，重新读取 `CURRENT.json` 后按卡号、关键词和论文章节查阅。网页 Chat 从本项目连接的 `paper_project_context` 返回值中取 `project_literature`，旧连接按本篇 HANDOFF 中登记的知识入口接续。沿实际可用工具读取当前版本，引用时保留卡号、来源状态及真实原文位置。

## 文献管理归纳

用户在科研工程中说“调用web论文写作的文献管理归纳”“同步文献”或“更新项目知识库”时，按[文献同步与知识接续](references/literature-sync.md)执行当前项目的实际同步。先读已保存绑定，完整读取选定 Zotero 集合和 Drive 文件夹的新状态，追加新文献并保留已有知识卡，核验当前 PaperQA2 实际可调用。首次缺来源时复用项目现有连接并补最少绑定，之后同一触发语沿原范围更新。完成后交本地入口、实际知识库版本和已核 Drive `entry_url`；双端共同版本以云端 `status=synced` 及同版清单哈希为据。已有内容变化进入待复核记录，作者明确要求修正时再处理指定内容。本项目已有 Codex Drive 连接时，可直接按文献同步页的 connector 回执流程同步。共用 Zotero 集合按本篇书目筛选，受保护的 references 沿项目允许的 reviews 知识目录接续。

## Chat 与本项目 Codex 联络

用户说“让本工程的 Codex 帮我查一下”或“问本项目 Codex”时，按[项目 Codex 会话联络](references/project-codex-messages.md)整理当前具体问题与必要出处。这次明确委托就是单次发送授权，默认采用已绑定工程主会话，用户指定目标优先。先查稳定 request_id 的同号同轮，实际投递一次，处理中或暂空持续复查，取该轮实际 final 原文回传，默认只读并核 gpt-6.2-astra/max。

当前 Chat 缺工具时，自动沿原连接用只读 `paper_runtime_status()` 查询 `codex_tool_catalog.projects[]`，核目录状态与实际工具上下文，再按宿主真实能力重新发现、接续或临时跟进。目录观察、文件操作与正式消息投递分别使用各自准入，所需管理端单次人工动作按实际阻塞说明。

## 先读取连接的文件交付设置

科研方案、报告、论文、PPT 和文档默认交本项目 Drive 的实际 PDF 审阅副本，图件优先交同源 PNG，保留相关 PPTX/DOCX 等可编辑源。每次交付先读实时 `paper_project_context.review_delivery` 与 `paper_capabilities.review_delivery`，沿[文件交付策略](references/file-delivery-policy.md)核本轮项目、源/构建、文件 ID、版本、字节和现有权限。已开长会话通过这一实时入口接续最新规则。链接使用已核实际 ID 的 `https://drive.google.com/file/d/<file_id>/view?usp=drivesdk`，手机阅读状态按真实检查记录。

Google Docs/Slides 先导出本次完整 PDF 并实际上传，读回其独立 PDF 文件身份再交审阅链接。已有同源审阅副本核身份后复用，只交本轮相关版本。Drive 实际失败时，按宿主当前准入与真实文件可取得性降级至 Chat 附件或 sandbox。连接的 `chat_file_delivery`、工具批准和分享权限继续按实际设置执行。

受控论文主 PDF 沿项目已配置的 Desktop 路线调用 `paper_copy_to_drive_desktop(build_id, expected_sha256, version, language)`，再以 Chat 的 Drive 连接核远端文件。已有文件按准确 ID 取件，旧 Schema 兼容、独立 Publisher 和版本取件见完整策略。已核稿件的 `paper_version_derive(action="status",version=<父稿>,revision=<修订>)` 可定向取 `review_deliveries`，再核实际云端身份。

## 先选择宿主职责

以当前宿主及可用工具为依据，不以用户提到“Codex”“项目连接”或某个目录来猜。

| 当前宿主 | 主职责 | 入口 |
|---|---|---|
| Codex CLI/App，可实际访问本地工程与命令 | 真实材料整理、PaperWriting 初始化、连接核验及完整交付说明 | [Codex 材料入口](references/codex-bootstrap.md)，完成前必读 [Codex 交付](references/codex-delivery.md) |
| ChatGPT，通过用户选中的 WebCodex MCP 访问工程 | 科研写作、源图编辑、构建、PDF 视觉判断、受控发布 | [Chat 写作入口](references/chat-writing.md) |
| 宿主或工具不可确定 | 先列实际能力，澄清唯一缺失身份；继续可做的只读检查 | [项目契约](references/project-contract.md) |

Codex 负责把实验材料、科研主线、数据与图源、Zotero/BibTeX 和来源索引交入唯一 PaperWriting；Chat 使用这些已核材料完成写作、排版、审阅及获准交付。普通写作的执行归属、中文构建缺口及误发任务的接续按[当前 Chat 完成写作](references/chat-writing.md#当前-chat-完成写作)办理。每次科研论文起草、续写、翻译、润色、章节修改及返修，均先执行[统一科研论文写作协议](references/scientific-writing-protocol.md)，沿[联合技能原文与读取路径](references/nature-sources.md)实际联合读取 Nature Writing、[Anti-Defensive Writing 原文](references/anti-defensive-writing.md)和 [Manchester Academic Phrasebank 对应章节](references/phrasebank-sections.md)。图件、图表排版和图注自动叠加 Nature Figure 与 Figure Panel Provenance。会话接续见 [Chat 写作入口](references/chat-writing.md#普通-chat-的项目与写作风格)。Codex 材料交接和纯取件按各自入口执行。

Codex 已有跨项目科研政策由 `$research-preference-continuity` 维护，仅加载当前阶段；Python/跨宿主执行复用 `$local-research-toolchains`，文献检索与证据审查复用 `$literature-research`（旧 `$literature-zotero-research` 保留兼容）。本技能不复制它们的模型路由、训练和数据治理规则。ChatGPT 不假设能读取 Codex 本机技能或运行 shell。

## 日常改稿

根据用户指定位置、读者要看懂的问题与所需产物选择工作范围。每轮开始时按[统一协议](references/scientific-writing-protocol.md)读回当前项目最新材料交接、作者已确认意见、项目专属写作规则和目标稿源，核模型、数据集、实验版本及评价口径，定位本轮可替换的原文或图件。交付实际修改与必要检查。文字和图件的共同审美、各部分的职责及作者反馈沿用[论文表达与编辑验收](references/editorial-review.md)。纯取件按定向入口处理。

## 通用科研图件生产与原生重建

论文示意图、实验数据图和综合机制图默认执行 [Scientific Visual Reconstruction](references/nature-figure/references/scientific-visual-reconstruction.md)，根据图件的科学职责选择原生插画、真实数据曲线和可复现矢量绘图。沿当前已授权连接发现 project_id、冻结输入、隔离构建、PPTX 对象与数学编辑、Windows 真机渲染、视觉比较、Drive 双向传输和 LaTeX 集成能力。科学证据 → 参考图与视觉概念 → 作者母版 → 原生可编辑对象 → 真机渲染与局部校准 → 科学/数学核验 → 同源交付与论文集成，各步使用实际源与回执。已有母版或原生源从当前阶段接续。

真实数据图保留原始样本、变换与标记，插画保留示意身份。Python/SVG/TikZ/PPTX 构建只读已声明的工程相对输入，输出至受控构建目录；程序不依赖 Chat 临时容器路径。云端制作的 PPTX 按项目绑定、文件 ID 和 SHA-256 回收到新候选后再做对象校准。本地保存和导出经已绑定的 Drive Desktop 交付，完成云端身份与字节核验后给出链接。未同步、冲突、权限缺项和构建失败按真实状态处理。详见[能力发现](references/capability-discovery.md)、[文件交付](references/file-delivery-policy.md)与[变更记录](references/figure-production-changelog.md)。

## 原生科研框架图的视觉校准

已有原生可编辑 PPTX 时，默认执行[PowerPoint 原生视觉校准](references/powerpoint-visual-calibration.md)。沿现有对象树读取稳定 ID 和组内几何，局部编辑后用 Windows Microsoft PowerPoint 实际保存、导出指定页，再查看同尺寸叠加、差异与 ROI。每轮另存新候选并读回对象；科学关系、作者母版、实际渲染和视觉接受均保留来源。

## 全文工作流入口

全文创建、重大重构和需要重新设计科学主线的任务，先读取 [全文科研论文工作流](references/full-workflow.md)，再按 REVISION 或 REBUILD 选择入口。该流程使用阶段标签和交接文件，不创建新的运行时状态机。

- REVISION 以已核验版本为基线，保留可追溯历史，先形成修订蓝图再写入。
- REBUILD 以 PaperWriting 原始材料、实验结果、图源和文献证据为输入，不默认继承旧稿结构或贡献。
- 两种模式都先执行 RESEARCH_PREFLIGHT、EVIDENCE_AUDIT 和 STORY_BLUEPRINT，再进入图件、段落、正文、审查、构建和 Drive 交付。
- 轻量局部修订、定向取件和批注返修继续使用现有快速入口，不强制生成完整写作流程文件。

Codex 端使用现有 literature-research、Zotero 和项目索引准备证据。Codex 与 ChatGPT 执行论文写作时均按统一协议联合读取三项文字写作资源，并在图件任务叠加两项图件技能，按当前宿主实际入口读取。Nature Writing 决定图件要支撑的科学主张，Nature Figure 决定准确、清晰和可编辑的视觉表达。webPaperWriting 和所选项目连接负责项目身份、受控编辑、TeX 构建、PDF 审阅、版本和 Drive 交付。Chat 不假设能运行 Codex 的本地技能或 shell。

正式写作前优先建立项目内 WRITING_BRIEF.md。可直接复制 [WRITING_BRIEF 模板](references/writing-brief-template.md)，文献预研按 [RESEARCH_PREFLIGHT](references/research-preflight.md)。已有等价 Brief 时扩展原入口，不创建第二个权威文件。可直接发送的 ChatGPT 提示词见 [ChatGPT prompts](references/chat-prompts.md)。


## 每次新会话

若所选项目 App 附带本技能目录下的 `references/project-connection.md`，首次核对身份时参考其中登记用途，并以实际工具返回的 `project_id` 确认当前论文。该文件由项目 App 单独配置。没有该文件时按既有身份核验接续。

先按本次意图选择入口。**纯定向取件**：已有可信的所选项目绑定和明确版本/修订、语言、角色或图号时，直接按[精确目标取件](references/indexed-targets.md)读取；跳过宽泛 runtime、project inventory、目录遍历及 Drive search，不启动初始化、构建或发布。必要身份核验使用已有定点上下文及本次响应；只有身份缺失、过期或冲突时补最小验证。未启用的旧项目明确说明，不因技能升级假定生产已配置新索引。

初始化、材料整理、建立/变更绑定或需要全面写作上下文的任务，按以下步骤执行：

1. 明确当前项目、任务和既有授权。读项目权威入口及实际状态，不把交接建议视为新增授权。
2. 按实际工具发现 MCP：先用 `paper_runtime_status` 核实所选连接、Runner、发布版本和授权项目，再以真实 `project_id` 调用只读 `paper_capabilities` 与 `paper_project_context`。只使用该项目实际准入的工具和动作；`available` 仅表明配置前提，不替代真实执行验收。旧接口按实际 `runtime_status`、项目发现、`read_files` 接续。Host、Provider、Native 三种身份按 [能力发现](references/capability-discovery.md) 路由，不猜 ID/Schema，不以项目连接显示名或历史工具版本绑定项目。重连或配置变化后重新发现；连接不符只阻断依赖它的写入，本地仍可读取整理材料。
3. 按 [项目契约](references/project-contract.md) 定位 PROJECT、HANDOFF、状态和材料。新写作根默认 `<已核实工程根>/PaperWriting`；已有权威稿库通常原位映射。用户明确要求实体归集到工程下时，执行来源/依赖/哈希核对、历史保留和唯一主稿切换，不用“原位映射”否决已有授权。
4. 读取项目锁定的期刊、文章类型、官方规范、模板和版本哈希。只有选择云规范库的项目才核验 Drive 的 ACTIVE_LIBRARY.json 与 manifest；本地来源可独立接续。公共规则见[双库协作](references/dual-library.md)。
5. 完成已授权实际产物与验证；分别报告事实、构建、视觉、传输和接收状态。失败保留真实错误，不用模拟、文件存在或 exit 0 代替验收。
6. **Codex 初始化与材料整理交付必须向用户说明**：实际 PaperWriting 路径；科研主线、方法、设置与结果的材料简介；引用/Zotero/全文数量和位置；Tunnel/实际项目与权限；Drive 项目名称和路径；Chat 端要求与可直接发送的推荐提示词。按 [交付清单](references/codex-delivery.md) 填实际证据，未知明确列缺口，不能只说“整理好了”或只给文件链接。纯取件只交请求的目标与必要身份，不套用完整初始化清单。

同一会话后续“继续润色/优化图3/重新构建”沿用已确认项目；实际工具仍需宿主授权且入口可见。当前消息不可调用 MCP 时，重新选择同一连接，不声称已经执行。

## 项目写作与交付

Chat 展示和视觉审阅按[统一文件交付策略](references/file-delivery-policy.md)选择本轮同源 PDF/PNG 与所需可编辑原件。每次核实时 review_delivery、项目绑定、实际文件身份和权限，Drive 优先，失败时沿宿主已有准入交附件或 sandbox。构建、上传读回、页面查看和手机阅读分别记真实状态。

Chat 展示已上传的论文时，按[Drive 稿件展示格式](references/chat-writing.md#drive-稿件展示格式)给出版本状态和指向各份 PDF 的直达链接，标题写清语言、稿件类型与页数。已有对应文件时直接展示。需要生成对照稿时，按[轻量文字对照](references/review-confirmation.md)生成一份红色删除线、蓝色下划线的标记 TeX 并编译审阅 PDF，保留当前稿号。作者确认后按本轮要求保存工作修订，主版本升级和正式发布各自核对指令。需要逐项审批时再选已启用的结构化审阅工具。
每个项目由实验会话交付可核验材料，写作会话按目标范围修订。读取最新材料交接的来源、影响章节与前驱版本。章节稿保存双语正文、共同基线和变更对照。图件保留可编辑源与绘图数据。全稿、章节、单图应明确标注。
 
文字审阅选用 Drive 时展示本次已核验的审阅 PDF。本地 Codex 的文件管理与同步沿用本项目实际绑定的 Google Drive Desktop 目录，Chat 云端直接使用 Google Drive 插件；正式托管版本的归档与提升仍按该项目原有受控入口和用户指令执行，分别提供语言和范围正确的链接。用户明确选择无 Drive 的本地交付时，提供本机文件位置；Chat 文件交付按[文件交付策略](references/file-delivery-policy.md)执行。记录实际构建、接收和审阅的状态。完整操作见[章节与材料交接](references/section-workflow.md)及[交付说明](references/build-version-delivery.md)。

## 按需参考

- 本地材料与幂等初始化：[codex-bootstrap](references/codex-bootstrap.md)
- Codex 完成情况与科研材料简介：[codex-delivery](references/codex-delivery.md)
- 可直接填写的 Chat 交接提示词：[chat-handoff-template](references/chat-handoff-template.md)
- 每轮联合技能、项目证据接续与简短触发：[统一科研论文写作协议](references/scientific-writing-protocol.md)
- 按章节读取 Manchester 官方表达功能模块：[phrasebank-sections](references/phrasebank-sections.md)
- 写作、图件、审阅：[chat-writing](references/chat-writing.md)
- 统一工具、项目准入和调用身份：[capability-discovery](references/capability-discovery.md)
- 已知版本、语言和图号的只读取件及增量修订：[indexed-targets](references/indexed-targets.md)
- 身份、路径、状态：[project-contract](references/project-contract.md)
- 必需契约、推荐布局、文件职责与四类索引：[workspace-layout](references/workspace-layout.md)
- 实际 Tunnel 清单、凭据诊断与安全注册：[tunnel-management](references/tunnel-management.md)
- ACTIVE规范入口、双库与版本锁：[dual-library](references/dual-library.md)
- 源文件增量镜像及不可变版本：[drive-sync](references/drive-sync.md)
- 启用受管版本的项目（restore/revise/promote/activate，文献/支持文件依赖候选与增删图表）：[managed-versions](references/managed-versions.md)
- 文献索引、稳定引用键：[zotero](references/zotero.md)
- 事实/工程/视觉/交付门槛：[quality-gates](references/quality-gates.md)

科学数据和冻结历史只读。新项目的实体构建工件默认归入唯一 PaperWriting 的受保护 `builds/` 子树；历史外置布局及获准迁移按 [工程结构](references/workspace-layout.md) 处理。普通编辑不能改 builds/。未启用受管版本的项目持续编辑、不自动派生论文版本；单纯文字对照保留当前稿号；已启用批注确认且用户要求保存修订时再按确认项进版。仅使用旧受管流程时已发布版本整体冻结，按[受管版本](references/managed-versions.md)先 restore 新版本再编辑；`.bib`、支持文件和图表增删也在版本内经依赖候选与结构声明完成，不回到旧候选稿。任何目录权限都以真实服务配置为准，PROJECT 的声明不会自行授予权限。

