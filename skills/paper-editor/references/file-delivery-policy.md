# 科研成果的在线审阅与文件交付

本文件是 web论文写作的统一文件交付规则。面向用户阅读的科研方案、报告、论文、演示文稿与文档优先交付本项目 Google Drive 上的实际 PDF 审阅副本，图件优先提供同源 PNG 预览，并保留相关可编辑源。交付范围取用户本次指定的版本、语言与材料。

## 当前规则与长会话接续

每次准备交付时，读取所选项目当前的 `paper_project_context.review_delivery` 与 `paper_capabilities.review_delivery`。契约 `paper-studio.review-delivery.v1` 的 `primary=google_drive_preview` 表示默认在线审阅路线，`fallback` 按实际返回的触发条件选择。新旧会话均取得本轮实时返回，核规则版本、项目身份、当前构建和可用工具，再执行交付。

`chat_file_delivery` 继续约束该连接的实际文件出口，具体工具按当前 Schema 与准入调用。旧连接缺少 `review_delivery` 时，使用本技能当前规则、项目既有交付绑定和实际可用工具，并记录实时字段缺项。技能更新与运行能力分别核验。已打开的长会话通过下一次实时 project_context 取得最新规则，按新规则接续本轮任务，先前执行证据保留原身份。

## 本次审阅副本与链接

用户要求看本次结果时，先核项目、版本、语言、源文件与成功构建，再选择或创建该结果的 PDF 审阅副本。已有副本与本次身份匹配时复用实际文件 ID，核对类型、字节数、可取得的 SHA-256、父目录和当前可读性。同名文件与历史构建按各自身份定位。交付只列本轮相关版本，历史稿件按用户指定取件。

链接统一使用 `https://drive.google.com/file/d/<已核实际文件ID>/view?usp=drivesdk`，其中 ID 取自已经上传并读回核验的目标文件。逐条核对链接指向该份 PDF 或 PNG 的实际 ID、MIME、版本和用途。Google Docs/Slides 的原生源与导出的 PDF 分别登记文件身份。

交付前查询实际权限和当前账号可读性，记录所见分享设置与核验范围。权限沿现有设置使用，变更权限按作者另行明确授权。账号能读、链接已创建、手机实际打开与手机连续滚动各有自己的证据。手机连续滚动是审阅交付目标，未经手机亲测时标为“手机阅读未实测”，并提供完整 PDF。PDF 页数、版式与实际检查页码从真实文件取得。

## 可编辑源、PNG 与 Google 原生文档

PPTX、DOCX、SVG、TeX 和其他可编辑源按原格式保存，和本次 PDF/PNG 建立同源版本关联。用户需要继续编辑时，一并交相关原件的实际入口。图件与页面预览优先使用经过实际渲染的 PNG，保留必要矢量源、独立子图和绘图数据，沿图源溯源规则核验。

Google Docs 或 Google Slides 作为源时，先用当前实际可用的导出能力取得本次完整 PDF，再将该 PDF 实际上传至本项目 Drive 目录，读回核对其独立文件 ID、`application/pdf`、大小和可取得的完整摘要，最后交 PDF 审阅链接。可编辑源继续保留其原生身份。导出与上传的实际成功回执共同支撑审阅副本。

专业工具的原生编辑、渲染、构建和已授权工件传输沿原接口执行。内部数据包、服务器原始数据、文献访问许可、冻结证据和专家审查输入包按各自协议管理。面向用户的审阅副本沿本文件交付。

## 目录与本次成品

Desktop 路线使用本项目已绑定且实际可达的同步根，Windows 盘符、macOS 目录和 Linux 构建机映射从当前配置取得。跨宿主目录不可达时定位实际映射问题，按已配置的受支持传输路径处理。

用户要求“构建 PDF”时先取得本次成功构建的 build_id、版本、语言、PDF SHA 和交付回执。回复给能打开的本次成品，显示论文名、版本、语言。同步仍在进行时继续跟踪同一文件，编译失败报告实际错误与当前产物状态。用户指定的历史 PDF 按其原身份取件。链接和预览入口使用工具返回值。构建完成、Chat 收到预览和用户实际打开分别记录。

## 论文 PDF 的默认交付

已有云端稿件优先按准确文件 ID 读取与核验。项目交付设置为 Desktop 时，“发布某版”“同步审阅稿”“展示正式归档版”均先沿用该项目的 Desktop 路线。已归档 PDF 从真实归档构建 ID、语言和主 PDF 哈希定向选择，复用其原字节与既有版本身份。需要交付本轮受控构建的新 PDF 时，Chat 先从 `paper_capabilities` 确认 Desktop 复制能力及本项目目录绑定，再调用 `paper_copy_to_drive_desktop(build_id, expected_sha256, version, language)`。参数来自实际构建回执与作者选定稿号。服务只处理本项目已完成构建的主 PDF，核对输入和 PDF 身份后复制到本项目实际绑定的 Google Drive Desktop 目录。同字节文件复用，目标存在异字节文件时返回冲突，按本轮稿号与实际回执处理。

Chat 用 Google Drive 插件按复制回执返回的项目文件夹定位该文件并等待桌面同步。已知文件 ID 时直接读回；新文件仅在已核项目文件夹及回执中的准确名称内查找。核对远端 ID、类型、大小、SHA256、父目录和实际权限与当前账号可读性后再交付链接。远端元数据没有 SHA256 时，可取得原始字节计算；未取得时准确记录校验缺项。本地复制、桌面同步、云端身份核实及页面审阅分别记录。

若当前 Chat 缓存的 Schema 尚未显示 `paper_copy_to_drive_desktop`，先读能力说明。能力已提供 Desktop 兼容方式且父文件夹已正确绑定时，可按现有 Schema 调用 `paper_publish_to_drive(review_pdf={build_id, sha256, language, project_folder_id, parent_id})` 的默认 Desktop 路线，再按复制回执用 Chat Drive 插件完成核验。兼容入口采用配置中已核的云端项目根，`parent_id` 与 `project_folder_id` 均为该项目根 ID；默认用 `build_id` 作为版本，也可用旧 `name` 的安全 PDF 文件名主体作为版本。标准落地名为 `{version}_{language}_{build_id}.pdf`，以实际复制回执为准。明确选择直连 Publisher 备用时，使用当前 Schema 支持的顶层 `transport="publisher"`。

若缓存 Schema 连 `review_pdf` 都未提供，而当前能力明确提供 Desktop URI 兼容，可沿已有 `version` 字段调用 `paper_publish_to_drive(version="paper-desktop://<build_id>/<lowercase_pdf_sha256>/<en|zh>/<ASCII-version>")`。版本为 1 至 64 个字符，以字母或数字起首，其后仅用字母、数字、点、下划线或短横线。该入口执行相同的项目目录、历史构建凭证及 PDF 哈希核验，按实际复制回执完成后续 Drive 同步核验。

本地 Codex 交付沿用相同的项目 Google Drive Desktop 目录，核对盘符及原有绑定，记录构建 ID、本地路径、大小和 SHA。每轮使用包含修订、语言和审阅范围的文件名。本地复制异常、同步等待或云端读取失败时，保留回执并检查同一对象，继续已授权修复。只有用户明确选择独立 Publisher API、整包 Publisher 发布或该项目已登记的 Publisher 交付流程时，才核对是否已有同一对象并提交对应任务。

本地 Publisher OAuth、Google Drive Desktop 与 Chat Google Drive 插件分别核验。Desktop 路线用本地复制和 Chat Drive 连接器验收；若误入 Publisher 后收到 invalid_grant，返回该项目配置的 Desktop 入口并继续同一份 PDF 交付。只有本轮明确选用 Publisher 时才处理其授权错误。授权恢复、账户切换和 scope 调整按用户具体指令执行。本节所述受控论文主 PDF 专用入口继续按原构建身份执行。PPTX、图件、数据和绘图源按下方通用科研工件传输规则，在实际启用的项目绑定与工具准入内执行。

## drive_links_only

该连接按其真实准入传递 Drive 链接与可读文本。受限连接的二进制、资源和预览动作继续由服务约束。文本读取、元数据查询、源编辑、受控本机渲染、`copy_to_candidate` 及已登记的 Desktop 复制按原权限执行，Chat 用真实 Drive 文件 ID 核验并展示。

Drive 不可用时，检查当前 Chat 或运行宿主是否已经具备独立且获准的附件或 sandbox 文件出口。文件通过该宿主实际取得或生成，并已完成字节核验时，可沿这一真实通道交付本轮相关文件。连接的文件传输限制继续生效。独立宿主出口也不可用时，报告本地产物、实际失败和待完成的交付入口，继续本轮获准恢复。

宿主的批准要求由宿主执行。实际工具与权限决定能采用的通道，交付规则本身不调整工具准入、凭据或分享权限。

## PDF 审阅与正式发布取件

用户要求看指定稿件时，先按项目、完整版本路径、修订、语言和主 PDF 哈希定向取现有审阅或发布回执。已有文件 ID 时，按该 ID 核对 Drive 元数据并复用链接。交付当前成功构建时，先核对构建 ID、语言及 PDF 身份，再按上节 Desktop 流程创建独立审阅副本并核实云端身份。历史 Publisher 或单文件入口的回执继续用于查找既有交付。用户明确选择独立 Publisher API 或整包 Publisher 发布时，按当前能力和真实归档标签调用获准 Publisher。已完成不可变归档的版本继续按本项目的交付设置展示 PDF。源文件已变化时核所选请求的版本身份。用户要当前稿时按授权重建，用户指定历史稿时沿其原回执读取。

当前受管稿件使用 `paper_version_derive(action="status",version=<父稿>,revision="rev-NNN")` 按索引取 `review_deliveries`。该取件查询须显式传入修订；只传父稿的普通 status 仍用于读取管理状态。结果中的 `remote_revalidated=false` 表示返回本地已核回执；给出链接前通过 Drive 连接器按返回的文件 ID、SHA、大小、父目录和实际权限与当前账号可读性实时核验。`review_deliveries.items[]` 内的 `current_inputs_verified` 说明各成品是否仍匹配当前源，所选历史审阅文件沿其原修订身份说明。索引缺项时报告缺项，保留已有准确回执，按同一构建和原参数调用 `review_pdf` 可幂等补登记。

正式发布时，已提升的修订也可用 `paper_publish_to_drive(version="<父稿>@rev-NNN")` 精确选择。`FORMAL_ARCHIVE_REQUIRED` 的 `discover` 给出父稿与修订的状态查询，`review` 给出单文件审阅入口，`formal` 给出获准正式提升所需的参数与证据。`VERSION_SELECTION_REQUIRED` 提示先选择父稿。沿错误返回的实际身份继续处理，并核对所选语言和稿件。

`rev-NNN` 是受管论文中的工作修订号。正式发布参数 `version` 使用现存不可变归档的真实标签；通过所选论文的版本状态与正式提升记录核实它对应的修订。用户明确要求正式发布时，按当前入口完成所需归档和发布，使用工具实际返回的标签。父稿路径、工作修订、构建 ID 和正式归档标签各自沿用真实记录，缺少映射时按完整父稿和修订定向查证。

收到 `Version not found` 或正式发布错误后，核实该次调用的参数和归档状态，同时检查所选稿件的审阅回执。审阅交付与正式归档分别按真实回执报告，已有匹配审阅链接时仍应提供。只有已核实的对应文件 ID、大小、SHA 和项目目录可作为交付依据；缺项时说明具体缺项并继续本轮已授权的修复。查询沿既有索引和准确 ID 进行。

## 兼容模式与 Drive 失败后的交付

普通交付优先使用已核 Drive 审阅链接。Drive 上传、同步、按 ID 读回或当前账号访问实际失败时，保存同一文件的版本、来源、错误与已完成状态，并检查宿主当前可用的 Chat 附件或 sandbox 通道。该通道已准入且文件真实可取得时，核字节、文件名、类型和 SHA 后交付本轮成果，并说明此次采用的通道。

`sandbox:` 链接仅指向该宿主实际保存、可供当前用户下载的文件，路径取自实际工具或真实输出。Windows/WSL 本地路径用于本机定位，转换为 sandbox 链接需要宿主真实接收文件。ResourceLink、预览组件、附件投递和用户打开分别按实际结果记录。

文件传输仍使用现有准入及批准流程。Drive 与宿主出口均不可用时，交付已完成的本地产物位置、具体缺口和恢复状态，保留工作成果。

## 通用科研工件的双向 Desktop 传输

图件工件使用与受控主 PDF 交付相同的工程绑定原则。先从当前 `paper_capabilities` 发现通用工件传输的真实 action、状态、支持类型、项目本地目录和 Drive 根。适用 PPTX、PDF、PNG、SVG、CSV、JSON、Python、TeX 与 ZIP 图件包。根目录来自已授权项目配置。文件名、版本、源文件哈希和当前工程身份随每次请求固定。

新 Schema 使用 `paper_artifact_transfer(project_id, action, path, expected_sha256, ...)`，action 为 `inspect`、`import`、`export`。可选 file_id、destination、version、filename、build_id 按该连接实际 Schema 与准入填写。inspect 针对准确 file_id、expected_sha256 与绑定 Drive 相对 path 检查同一云端源。新旧入口的三个动作都要求 expected_sha256。import 同时需要 expected_sha256 与新的 destination。export 的 path 指本项目成功 build_id 下的产物，或已授权候选文件，同时需要 expected_sha256 与 version；filename 可省略并沿用源 basename。

Chat 向本地候选回收时，先用自身已授权的 Drive 连接将制作源上传到当前项目云端目录，核实际 ID、父链、类型、大小及完整字节 SHA-256。import 使用准确 file_id 和 SHA，在绑定的 Drive Desktop 中查验同一云对象，受控复制到新的项目候选目录。尚未同步时保留等待状态，继续对账同一个文件；同名或同大小不能代替 ID 和哈希。

本地向 Chat 交付时，从本项目成功构建或已允许候选中选择源文件，核 SHA 后 export 到绑定的 Drive Desktop 版本目录。对相同请求与相同字节复用既有回执；目标已存在异字节内容返回冲突，以新的候选版本处理。保留历史文件，禁止以覆盖完成交付。Chat 按回执中的准确父目录、名称和 ID 读回云端文件；同步状态、云端身份和字节核验均完成后给出直达链接。

旧 Chat Schema 按本次能力发现返回的兼容契约，使用现有 `paper_pptx_edit` 的 `action="export"`，并在 `program.desktop_transfer` 传入同一 inspect/import/export 参数。顶层沿用真实 project_id 和稳定 request_id，内层不重复 project_id。新旧入口经过同一工程绑定、路径、格式、SHA 和冲突检查。能力未提供此兼容项时，刷新原连接的工具列表；不能猜新工具名或把参数塞入不支持的签名。

本地 Publisher 的 invalid_grant 只记录其独立授权失败。已绑定的 Desktop 工件传输继续核验与执行。用户明确要求备用 Publisher 时使用正式用户授权流程，保留平台批准和 scope 边界。正式稿件发布状态、候选图件云端交付与作者接受分别登记。

传输回执的 local_copy_verified 表示本地字节一致，source/destination.drivefs_identity_verified 表示绑定 DriveFS 元数据的对象身份。cloud_verified=false 与 cloud_status=pending 或 awaiting_remote_byte_verification 保留云端待核状态。Chat 随后实际读回准确云端 ID、父链与完整字节，另存云端核验回执。

## 无 Drive 的本次构建预览

连接允许宿主文件交付且当前能力返回相应契约时，选择本项目刚完成的单份或所需双语 PDF，核本轮构建 ID、PDF SHA 和绑定版本，使用工具实际返回的附件、sandbox 或预览身份。图件优先交实际 PNG，所需 PPTX/DOCX 等原件保留可编辑。已有预设归档按其真实契约取件。

首次接入可用合成论文验证真实普通 Chat 的本轮稿件接收、连续构建、失败构建和旧绑定拒绝。浏览器夹具、宿主接收、页面查看和手机阅读分别记实际证据。只有本机路径可用时，状态写“本机构建成功，Chat 文件交付待完成”，给出真实位置与恢复入口。
