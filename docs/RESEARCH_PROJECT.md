# 科研工程分析

在本地 Codex 打开研究工程后，可以把整个工程作为一个独立的 Chat 工具范围。科研根可以只有代码和数据，也可以包含已经受控的论文目录。这个模块从 `0.9.0rc2` 提供。数据和程序留在自己的构建机；Chat 请求某一页目录、某一段方法代码、一个本地作业或一小片结果。

## 一次登记，按项目接入

在装有候选 wheel 的 Linux 或 WSL 2 中，把下面的科研根与私有配置目录换成自己的绝对路径。私有状态目录放在科研工程之外。项目根从实际 Codex 工作区取得。示例中的分析连接独立工作，无需创建论文目录。

```sh
paper-project research-setup --project-root /absolute/research-project \
  --project-id my-study --state-root /absolute/private/research-connection
```

使用登记回执里的实际配置路径绑定，并作为受支持 MCP 客户端的 stdio 命令。下面将该路径写作 `/absolute/private/research-connection/research-connection.json`。

```sh
paper-project bind --connection-config /absolute/private/research-connection/research-connection.json --authorized
paper-gateway --config /absolute/private/research-connection/research-connection.json
```

本地 MCP 客户端可以直接启动这个进程。要在普通 ChatGPT 使用，另将该项目的网关接入自己的隧道并在 Chat 中选择该连接。用户在同一台电脑上可以给不同科研项目建立各自的连接。恢复会话先查 `paper_runtime_status` 和 `paper_capabilities`，后者返回项目 ID、当前配置修订、能读写的范围和已登记的方法。[论文项目和上游连接安装说明](INSTALL.md)

已有论文连接时，给 `research-setup` 提供同一项目的 `--connection-config`、明确的科研根和 `--authorized --expected-config-revision <当前配置哈希>`，可在同一连接使用论文工具和科研工具。已有工具名单的连接由本机明确增列所需的 `--admit-tool`。嵌套的 `PaperWriting` 或既有论文绑定沿用专用论文工具；在纯科研连接中，遇到论文目录会给出导航。工程内的原始数据和冻结结果可用于分析，保留只读。项目凭据、其他已绑定工程及本机私有状态不在科研工具的读取范围。

默认可读取工程内获准的普通文件，只向 `research-analysis/` 写入。可重复设置 `--writable-root` 指定实际方法/分析目录、`--readonly-root` 指定冻结目录，`--read-only` 关闭项目文件写入。科研作业使用独立私有状态保存回执。从 Windows 运行登记命令时，工具先检查 WSL 2 环境，给出映射实际工程路径的后续命令。安装了多个发行版时，可用 `--gateway-distribution Ubuntu` 选择已安装网关的发行版。登记和后续作业都在选定的 WSL 中执行。

## 在 Chat 里怎样用

需要文献辅助方法设计或审查时，给本地 Codex 一个具体问题和选定的 Zotero 集合或 Drive 文件夹。Codex 配好本次阅读材料，Chat 按指定版本的工程和原文给出方案，结果回到同项目的 Reviews。纯科研工程也可使用。[指定文献分析流程](PROJECT_LITERATURE.md)

| 说法 | 实际操作 |
| --- | --- |
| “列出数据目录里有哪些 TSV，定位计算误差的方法。” | `research_list` 在指定目录按名称筛选并分页。用 `research_read` 的 `stat` 取元数据和修订，`text` 按 UTF-8 字节段阅读，`find` 找指定文件内的字面量并返回位置。对文件分页时沿回执的 `next_offset` 和同一修订继续。 |
| “只改分析说明的这两行。” | `research_write` 对已读基线按 UTF-8 字节范围做 `patch`；新文件用 `expected_revision=absent`。旧基线会被拒绝。一次写调用为小补丁，文本文件整体上限 1 MiB。 |
| “按列汇总整份 CSV，给出有效值、缺失数和平均值。” | 先取得文件修订，再通过 `research_analyze` 提交 `csv_summary`，TSV 可指定制表符。用 `research_job_status` 查询同一作业。逐行在本机计算有效数和均值、最小/最大、样本标准差等；保留源大小、完整 SHA-256、行覆盖范围和列选择。需要单独校验大文件可选 `hash`。 |
| “用项目已登记的方法构建一个结果图或统计表。” | 提交 `operation=recipe` 和能力清单中的方法名，按作业号看状态。编译机使用锁定的脚本和数据快照执行，返回摘要、成品大小和 SHA-256。允许直接文件交付的连接可用 `research_job_artifact` 按块接收并验总哈希。在仅 Drive 交付的论文连接中可看作业摘要，二进制分片交付遵循连接策略。 |

目录按层浏览，可按名称筛选。返回 `next_cursor` 时可在同一网关进程继续翻页；筛选较稀疏的名称时，即使当前页为空也要检查游标。游标闲置 5 分钟或网关重启后，从该目录重新开始。要定位已知相对路径，可以直接请求该文件。

科研模块的调用携带 `project_id`。受管绑定的请求使用该配置的 `expected_config_revision`；写入和提交作业还核对文件的 `expected_revision`。文件修订是快速识别磁盘变化的标识，整文件 SHA-256 来自本机实际读取。重复查询沿用原作业号；提交时重用 `request_id` 仅可复用相同任务。

## 一个连接承载多个项目时的只读审查

从 `0.9.0rc13` 起，维护者可在已有连接的附加项目 `projects[]` 中设置该项目的 `admitted_tools`。例如，源码审查可仅选 `research_list`、`research_read` 和 `paper_read_files`。配置和运行状态的发现工具始终可用。连接本身设有明确工具上限时，超出上限的附加配置会被拒绝。原主项目继续使用自己的配置。独立连接仍使用上文的 `research-setup` 流程。

给审查项目分配独立的工程、状态、工件目录和项目编号，并将论文和科研可写目录列表都设为空。Chat 每次先以该编号调用 `paper_capabilities`，然后用返回的配置修订查询目录和源码。若旧会话只显示 `paper_read_files`，在论文根与科研根相同、该附加项目明确准入两种读取工具时，可以沿本工具的原参数按行读取科研文本。返回的文件身份用于核对审查引文。若需审查含多个工程材料的维护仓，可在本机生成专属只读副本，保留与维护源可核对的文件清单。

## 登记自己的分析程序

本地登记时可加 `--recipe metrics=methods/metrics.py`。程序需使用 `--input` 接收一个数据文件，使用 `--output` 接收产物目录。在该目录写 `summary.json`，内容为至多 32 KiB 的 UTF-8 JSON 对象；其中数值须为有限值，可同时写出统计表或图片。工具登记实际脚本的 SHA-256，改写脚本后需在本机重新登记。此版配方接收单脚本和单输入文件；复杂多文件工程可先整理为一个受控入口及一个数据包，按项目实际依赖配置已安装的 Python 环境。

自定义配方复用 Linux/WSL 的隔离构建后端，需要 bubblewrap、用户级 systemd/cgroup 和完整的 Python 前缀。运行时给脚本挂载已核输入快照和私有输出目录。默认单配方输入预算是 1 GiB，管理员可在该配方设置 `max_input_bytes`；这属于本地磁盘、时间和资源预算。内置 CSV/哈希任务流式读取输入，具有单独的运行预算，超出时返回具体原因。

## 10 MiB 对什么有影响

当前核对的 WebCodex Native `0.4.6` 把 10 MiB 用于整体工件接口的一个文件。该版本 MCP 网关对一次工具调用的参数与普通结果另有约 64 KiB、512 KiB 的预算。授权目录大小和本机可分析的文件大小与这些消息预算分开计算。本模块控制单次参数在 60 KiB 内，文本每次至多读 64 KiB，成品每次传至多 32 KiB 原始字节。大输入在本机处理；需要经隧道传送整个大成品时，仍需考虑分片次数、总传输量和客户端的独立限制。[Native 工件定义](https://github.com/yyjeqhc/webcodex/blob/5072608fe74b2bfa6e8f208515c04242f475582f/src/tool_runtime/files/artifacts.rs#L3) · [MCP 网关预算](https://github.com/yyjeqhc/webcodex/blob/5072608fe74b2bfa6e8f208515c04242f475582f/crates/webcodex-core/src/mcp_gateway.rs#L20)

## 服务器数据补料

用户在 Chat 审查本地科研工程时，可能需要服务器上的连续记录和许可范围内的派生图。先由当前项目 Codex 在 `PaperWriting/reviews/server-analysis/README.md` 登记固定方法、参数、数据范围、资源预算、版本要求、实际执行端和产物预览工具。可按项目已有权威根映射为 `reviews/server-analysis/`，Chat 沿实际连接读取。

Chat 从 `paper_project_context` 核当前项目后，通过已准入的文件工具建立 `reviews/server-analysis/<request_id>/request.json`。请求含 `schema=webpaperwriting.server-analysis.request.v1`、`project_id`、`request_id`、`recipe` 和 `parameters`。方法与参数采用本项目登记的 Schema。活跃 Codex 用固定适配器的 `inspect`、`submit` 和 `collect` 处理同一请求，记录实际作业号与输入身份，并核回传文件哈希。请求重试先查原运行，避免重复提交。

Codex 将 `status.json`、许可的 `summary.json` 和 `figure.png` 写回同一工单，Chat 重新读取后继续分析。完成依据包括实际终态、数据范围、源采样步长、绘图聚合和产物哈希。创建工单只表示待处理，当前须有 Codex 或项目实际执行方接单。原始记录按数据许可留在处理端，连续毫秒采样按时间戳核验。

图像可经当前项目原生工具查看。已准入单页 TeX 构建和原生页图时，可在审阅目录引用已核 PNG，确认可信构建依赖并等待实际构建完成，再用 `paper_build_artifact(action="image")` 读取页图。其余项目沿既有文件交付设置接续。具体命令、资源与可信源码由每个科研工程登记，既有本地隔离配方保持其网络与执行权限。

## 长链科研与 Drive 共同入口

制定、归档或接管跨阶段科研方案，或给出已绑定的长链 Drive 入口时，默认接续本项目长链流程。已登记目录自动沿用，缺少或歧义时补项目目录，日常改稿沿原入口。在稳定 Drive 目录保存 `CURRENT.json`、`HANDOFF.md`、`LONGCHAIN_PROTOCOL_vX.Y.Z.md`、`CHANGELOG.md`，执行时追加 `DECISION_LOG.md`、阶段报告和运行收据。长链 CURRENT 使用 `research.longchain.current.v1`，记录项目、`protocol_version`、`protocol_file`、原始 UTF-8 字节 `protocol_sha256`、`updated_date`、`status` 和 `current_phase`。既有领域、预算和审查字段保留。论文、文献和图件的 CURRENT 各按原目录与 Schema 读取。

新旧会话先核项目，读取 CURRENT 与 HANDOFF，再完整读取所指协议并验证原字节摘要。本机可在当前工具链运行配套技能的 `scripts/longchain_check.py --root <项目长链绝对目录> --project-id <本项目ID> --include-protocol`。协议为 HTTPS 链接时，用 `--protocol-file <已下载的项目内相对路径>` 校验实际取得的完整原字节，工具拒绝越界文件。普通 Chat 沿其 Drive 工具获取当前入口与原件，分别记录完整阅读和字节核验状态。

Chat 承担科学讨论和关键阶段独立审查，Codex 落实工程方案、验证结果和会话交接，已登记服务器承担获准计算。首次接续核当前作业、资源、预算、授权和盲测边界，普通已授权开发继续。关键节点沿已授权的主审 Chat 或后继 Chat 投递许可的匿名图与问题，回读同一轮答复并归档。接口缺项保留待审，协议中依赖审查的步骤按实际状态接续。

进度变化更新入口、HANDOFF 和阶段收据，科学方案变化新增协议版本并保留旧文件。先保存收据，上传方案与交接记录并读回核验，最后按实际修订切换 CURRENT。冲突时重读、合并，重入时先查原作业与原消息。对话交付简明结论、关键取舍、下一步、已核 Drive 链接和接管提示，完整方案留在共同入口。
