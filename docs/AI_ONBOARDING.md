# 给 Codex 和 Chat 的接入说明

在目标科研工程里打开 Codex，把下面的安装任务交给它。它先检查电脑和项目，再按实际环境安装、整理材料，最后给你一段 Chat 接管提示。

[先试无账号示例](#无账号合成演示) · [接入自己的科研工程](#给-codex-的首次安装任务) · [在 Chat 改第一段](#chat-首次接管)

正式发行版为[软件 2.0.0、写作技能 0.9.33](https://github.com/whulxc/webPaperWriting/releases/tag/V2.0.0)。首次登录、添加项目连接等账号操作由用户在自己的客户端完成，Codex 按当前步骤引导。[安装命令](INSTALL.md) · [支持的平台](COMPATIBILITY.md)

## 给 Codex 的首次安装任务

下面的提示可以直接粘贴到目标科研工程的 Codex 会话。

```text
请在当前科研工程中安装并接入 webPaperWriting（web论文写作）。

官方仓库 https://github.com/whulxc/webPaperWriting
先阅读 README.md、docs/INSTALL.md 和 docs/AI_ONBOARDING.md，使用正式发行版 V2.0.0，核对公开发行的软件和技能版本。

1. 读取当前工程的 AGENTS.md、项目记忆和交接。确认实际科研根、现有论文、操作系统、Python、WebCodex 和已配置连接，沿用本工程已有设置。
2. 从官方 Release 下载实际附件并核对 SHA-256。使用 Python 3.11+ 的独立环境安装工作流，保留科研项目原有计算环境。
3. 在独立的新目录运行 paper-demo create 和 paper-demo inspect，核对三次 MCP 消息交换、双语 rev-002、源文件哈希 match，再接入真实工程。
4. 整理方法说明、结果表、绘图数据、可编辑图源、文献和现稿，建立或接续本篇 PaperWriting。大数据和模型保留原位置并记录来源。
5. 根据实际路径运行 paper-project setup，复用已有 WebCodex、隧道和项目连接。按本篇需求补齐构建、文献及可选 Google Drive 交付。
6. 需要我登录、选择目录或在 Chat 添加连接时，明确告诉我当前要做的操作，完成后继续。

最后给我实际版本、科研根和 PaperWriting 路径、已完成的检查、待完成的连接步骤，以及可直接粘贴到 Chat 的短接管提示。
Chat 接通后，请让它通过本项目连接读取一份已知文件，核对项目 ID、文件位置和实际内容，再报告工程已连通。
```

## 无账号合成演示

先按[安装指南](INSTALL.md)安装软件，再在该环境中运行下面两条命令。将路径换成自己的全新绝对目录，父目录须已存在。

```sh
paper-demo create --output-root /absolute/new/synthetic-paper
paper-demo inspect --project-root /absolute/new/synthetic-paper
```

完成后打开输出目录里的 `DEMO_REPORT.md` 和 `review/changes.diff`。两种语言均应指向 `rev-002`，源文件状态均为 `match`。`inspect` 返回 `stdio_messages_verified=3` 和 `continuation.status=read`。示例中的三行数据、反馈和接受记录都是合成演示。

需要让本地 MCP 客户端读取示例时，按 [stdio-demo.json](../integrations/mcp/stdio-demo.json)配置以下命令及生成目录。

```sh
paper-demo serve --project-root /absolute/new/synthetic-paper
```

演示提供三项只读工具。连接自己的工程时继续下面的接入流程，并按 [stdio-project.json](../integrations/mcp/stdio-project.json)启动已配置的 Gateway。

## Codex 首次接入

先核对本篇的科研根、论文身份和现有稿。安装 wheel 后，仍可从配套源码查阅 MCP 模板、示例和指南。

1. 核对官方仓库、发行版本、校验和和当前宿主，安装用户选定的发行包。
2. Windows 首次 setup 先按实际 WSL 检查结果继续，采用返回的发行版、路径和命令。在选定 WSL 安装工作流后继续。Linux 和 macOS 按选定执行宿主继续。运行 `paper-project setup --project-root <实际科研根> --project-id <本篇ID>`，新建或沿用本篇的唯一写作根。私有状态目录由 `--state-root` 指定，已有实例使用 `--connection-config`。
3. 按返回的步骤核工具链、Runner、项目注册和隧道。需要登录或用户选择时只请求当前必要动作。没有完成云连接时保留实际状态。
4. 整理科研问题、方法、冻结设置与结果、可绘图数据、可编辑图源、书目及作者决定。大数据和权重保留来源路径。先前材料与当前实验不一致时给出具体缺项。
5. 选择性配置本篇私有 Drive 目录与 Zotero 集合。用户要求结合指定文献制定方法或做技术审查时，整理本篇工程基线和文献清单，生成已填好的 Chat 提示和审查返回标识。BibTeX 可独立接续。[指定文献分析流程](PROJECT_LITERATURE.md)
6. 提供已填好的短 Chat 提示，写明实际连接、稿件和下一任务。接管所需的长规则与证据留在项目入口。

`setup` 返回 `local_setup_prepared` 时，论文工作区和配置草案已经生成。随后按 `next_action` 完成服务、隧道及账号连接，再用 `paper-project status --paper-root <实际PaperWriting绝对路径> --probe` 查询当前进度。

接入完成时，给作者实际的 `project_id`、写作根、连接名和一份可读取的文件路径。请配对的 Chat 用项目工具读回该文件，并核对文件内容。需要 PDF 时，再分别完成实际编译和交付检查。

上游环境、首次隧道受保护授权和独立论文 Gateway 的最短示例见[安装接入](INSTALL.md#上游环境与论文网关的最短接入)。首次登记仅给本篇 PaperWriting，实际 tools/list 出现 paper_* 后再确认论文连接可用。

Chat 显示「服务器未能完成 MCP 设置」时，保留原表单的工程隧道和已登记的身份验证方式。Codex 先查这一轮请求是否到达，再沿该隧道实际启动的命令核对初始化、`tools/list` 和每个工具声明的界面模板。每个 `ui.resourceUri` 或 `openai/outputTemplate` 都应能由同一连接的 `resources/read` 读回。修复并复核原连接后，在 Chat 原表单点「创建为插件」。以该工程的普通 Chat 实际能调用 `paper_capabilities` 作为验收。

## Chat 首次接管

先在 Chat 中选中 Codex 给出的项目连接，再粘贴它填写好的接管信息。可以从修改一段结果开始。

> 使用 web论文写作，接续我已经配对的科研工程。先告诉我，你读到的是哪一版稿件、哪张结果表。找出结果段里最含糊的一句，对照那张表写清和谁比、差多少。把原句、改句和数据出处放在一起给我看，我看过再决定是否写进稿里。

先读 `paper_runtime_status` 返回的项目，再调用 `paper_capabilities` 和 `paper_project_context`。当前 Chat 按 `writing_workflow` 直接接手作者的写作、整稿翻译与审阅任务。已打开的 Chat 可重新查询这两个只读入口。读取最新交接、基稿与作者已确认的决定后，在本项目准入范围内写稿、编译和交付。[写稿与翻译](WORKFLOW.md#在当前-chat-完成写稿和翻译)

需要文献依据时，从 `paper_project_context` 的 `project_literature` 取本篇知识入口，读取当前版本的相关卡片及出处。工具尚无该字段时，沿本篇默认 HANDOFF 登记的入口继续。已有会话在下一轮知识任务开始时重新核 CURRENT 或 Drive 固定导航，按实际可见的本地版或共同版作答。

用实时 `tools/list` 发现签名。换绑可用的连接中，写入、构建和文件交付携带当前绑定版本。发生冲突时重新读取项目，核对实际差异。工具目录的静态快照位于 [tools.schema.json](../integrations/mcp/tools.schema.json)，项目权限仍以当前能力返回为准。

## 日常写作与补材料

“继续写论文”“改图2”“构建 PDF”沿用已核项目和作者授权。全文设计读写作 Brief、实际范文与证据，局部修改定位对应原文。关于三种角色的参考论文、图件视觉参考和文献支持范围，使用共享技能中的相应模块。

缺材料时输出一段可直接贴回 Codex 的消息，包含本篇身份和基稿、要支撑的句子或图、所需数据或来源、统计口径及希望交回的文件。Codex 补到同一工程并返回交接编号，Chat 读取该次增量继续写作。

## 配置可信构建入口

新工程先在本篇私有连接配置中按实际期刊模板登记可信的 `execution_policy.tex_targets` 或 `chapter_workflow`。明确入口文件、引擎、书目后端、依赖与输出根，再用实际 `paper_build_plan` 核对可用性。可参考随源码提供的 `examples/bilingual_sections/run.py`，其合成实例展示中英文模板、材料交接、可信构建与两次修订。将科研材料归集到 PaperWriting 后继续完成这一步，再向作者报告具备构建能力。

## 构建和打开 PDF

按当前构建计划提交实际源与依赖哈希，沿 build ID 查询终态。Drive 路线复用已核同一文件，或同步本次完成的 PDF 后核云端身份再给直达链接。

连接启用 `pdf_preview.allow_completed_builds` 且允许文件交付时，新稿预览使用实际返回的参数。例如下列值全部来自本次已核项目、绑定和构建。

```json
{
  "project_id": "my-paper",
  "expected_config_revision": "CURRENT_CONFIG_SHA256",
  "version": "review-r01",
  "build_ids": {"en": "CURRENT_COMPLETED_BUILD_ID"},
  "expected_sha256": {"en": "CURRENT_PRIMARY_PDF_SHA256"}
}
```

将这些参数传入实际 `paper_pdf_preview`。中文键为 `zh`，可只选一种语言或两种。只登记归档 `version/build_ids` 的已管理连接传 `project_id` 与当前 `expected_config_revision`，按配置选择归档。旧固定连接保留空参数 `{}` 入口。预览组件成功返回只说明组件已准备，真实 Chat 打开状态按实际记录。只允许 Drive 链接的连接沿用该配置。

## Codex App 委托普通 Chat

用户说“让本项目已有 Chat 分析刚才的问题，读工程，把依据带回来”时，按实际原生会话工具定位当前有效的普通 ChatGPT 对话，整理并发送本轮任务，持续回读同一轮回复，将结论、依据和原会话链接带回 Codex。指定原样发送的短消息沿用用户原文。同名会话结合分区和工程身份定位，仍不明确时才询问。

用户明确选择常用目标后，可用 `paper-project chat-target` 按工程保存真实编号。读工程使用本篇已配对连接，并核 Chat 实际读到的内容。用户说“开个 Chat 帮我分析”时，默认直接给中性开场链接，在同账号找到唯一的新对话后发送工程任务，等到同轮完成再带回答复。[App 会话委托](APP_CHAT_ROUTING.md)

## 按需要启用服务器与文献

用户要在 Chat 查看训练、运行或服务器文件时，先沿本工程已有私有登记绑定专属服务器根。当前工程的 `paper_project_context.server_read` 或 `paper_capabilities` 提供可读范围，Chat 通过现有 `paper_read_files` 的 `@server` 路径实时查询。已有绑定自动沿用，新会话按工程恢复。[服务器直接读取与首次登记](SERVER_READ.md)

用户说“调用 web论文写作的文献管理归纳”时，在当前工程执行 `paper-literature sync`。首次绑定时从现有工程配置取值，缺少的项目集合或文件夹才向作者询问。完成后给出本地知识库位置和版本，Chat 可沿已配对项目连接读取。已配 Drive 共享时，在实际读回核验后给出长期导航及共同版本。方法或审查需要原页时，使用 `paper-literature ask`。[文献同步与查证](PROJECT_LITERATURE.md)

项目已经有知识库时，普通方法、假设、实验设计审查和论文写作问题需要文献依据便先用只读 `paper-literature recall --question "<当前问题>"`。按返回的当前版本卡片和出处回答，证据不足再回原页核查。旧环境沿 `status → CURRENT.json → cards.jsonl` 接续。用户明确新增、整理或同步材料时进入刷新流程。[首次整理和普通问题示例](LITERATURE_QUICKSTART.md)

## 服务器数据补料

Chat 需要服务器上的连续记录或未导出材料时，先读当前项目上下文、HANDOFF 和 `reviews/server-analysis/README.md`。项目已登记固定方法后，Chat 可在同目录的唯一工单中写请求，活跃 Codex 用本项目适配器核验、提交和收回派生图与出处，Chat 再读同一份状态和结果。源码版本、数据许可、资源和图像预览按本项目实际登记验收。详细流程见[科研工程分析](RESEARCH_PROJECT.md#服务器数据补料)，共享技能的 `references/server-analysis-handoff.md` 提供双端操作规则。

新工程选择启用服务器补料时，Codex 完成固定方法登记，并在本项目 HANDOFF 加入上述 README 的相对入口和接单方式。存量工程由作者或本轮明确任务选择启用后，按同样步骤补齐。Chat 沿最新 HANDOFF 进入当前工单；初次部署是否可用以实际服务器请求和结果验收为据。

## 长链科研接续

制定、归档或接管跨阶段科研方案，或给出已绑定的长链 Drive 入口时，默认使用该项目长链流程，完整方案与版本留在稳定的 Drive 目录。Codex 先核原工程、当前作业、数据许可、预算和授权，在项目 HANDOFF 登记实际长链入口。已登记目录自动沿用，缺少或歧义时才补项目目录，日常改稿沿原入口。Chat 负责科学讨论、关键阶段取舍与独立审查，Codex 负责工程执行验证和跨会话交接，服务器执行获准计算。

新旧会话先读长链 CURRENT、HANDOFF 和 CURRENT 指定的完整协议，按原始 UTF-8 字节核 SHA-256。共享技能的 `scripts/longchain_check.py` 提供离线只读校验，普通 Chat 按其实际 Drive 工具取得完整原件和核验信息。进度更新沿原协议，科学方案改变新增版本；先保存收据、上传读回，再切 CURRENT。关键阶段真实投递指定 Chat 并核同轮答复，无接口时保留待审。交付结论、关键取舍、下一步、已核 Drive 链接和一句接管提示。[项目接续说明](RESEARCH_PROJECT.md#长链科研与-drive-共同入口)

Chat 先形成科学方案时，按已选项目的真实 Drive 目录归档完整协议、HANDOFF 与 CHANGELOG，读回原件后切 CURRENT，再提供已核链接和一句接管提示。Codex 接手后核索引与完整协议，执行、阶段审查和证据回传沿同一入口。已有协议支持仅状态更新。

## 详细计划的默认交付

用户说“整理详细的 XXX 计划”时，使用技能的 `references/detailed-plan-template.md`，列出阶段及总墙钟耗时、GPU·h、CPU、RAM、存储估算和依据。交付完整版本化协议、同内容 Drive PDF 的已核审阅链接和简短 Codex 执行提示。已授权执行连续推进，无需逐阶段用户审核；只要求计划时不启动任务。[计划与长链接管](WORKFLOW.md#详细计划与长链接管)

## 科研成果的在线审阅

每次交付从当前项目的 `paper_project_context.review_delivery` 和 `paper_capabilities.review_delivery` 读取实时规则，新旧长会话都沿这一入口接续。本轮结果默认交项目 Drive 的实际 PDF 审阅副本，图件优先同源 PNG，保留相关 PPTX/DOCX 等可编辑源。副本存在时先核项目、版本、类型、字节与父目录后复用，只交本轮相关版本。

Google Docs/Slides 先导出本次完整 PDF 并实际上传，读回其独立 PDF 文件身份后，给 `https://drive.google.com/file/d/<已核实际文件ID>/view?usp=drivesdk` 链接。交付前查询现有权限与当前账号可读性，权限调整按作者另行明确授权。手机连续滚动作为交付目标，未经手机亲测时标“手机阅读未实测”。

Drive 实际失败时，沿宿主当前真实可用且获准的 Chat 附件或 sandbox 通道交付同一文件。connector 的文件限制与宿主批准继续执行。链接、文件接收、逐页查看和用户打开分别记录。完整策略见配套技能 `references/file-delivery-policy.md`。

当前项目实际提供 `paper_project_context.codex_sessions` 时，Chat 可以按 `references/project-codex-messages.md` 发现绑定工程的真实 Codex 会话，依用户明确续发或新建指令投递并核目标轮次助手回复。


新工程或既有项目需要固定 Codex 主会话时，使用[主会话登记](PROJECT_CODEX.md)。按已核工程身份提供私有会话登记，Codex 可在 setup 一次接入。切换实例的工程通过原 profile 同步当前配置与项目清单。
