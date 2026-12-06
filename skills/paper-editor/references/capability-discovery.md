# 统一工具与项目能力发现

一套 Paper Studio 实现可以服务多个独立连接。连接显示名、Runner `client_id`、Paper Studio `project_id`、Native项目ID和物理根分别核实；同名或旧记录不能代替当前身份。技能不保存用户的连接ID、凭据或项目白名单。

## 已有绑定的纯定向取件

已有可信的所选连接/项目上下文，且用户只请求明确版本、修订、语言、角色或图号时，直接用 [精确目标入口](indexed-targets.md)。不先调用宽泛 runtime、`paper_project_inventory`、目录遍历或 Drive search，也不先回顾所有论文版本。核本次返回的项目/配置身份、实际解析修订和目标SHA；身份缺失、过期或冲突才补定点验证。没有启用索引的旧工程报告 `INDEX_NOT_CONFIGURED` 或真实缺口，不把共享技能升级视作生产迁移或授权。

## 新绑定或全面上下文的只读发现顺序

1. 在用户已选择的连接实际调用 `paper_runtime_status`，读取发布/Native版本、Runner、配置身份及授权项目列表。
2. 对列表中的真实项目调用 `paper_capabilities`，再读 `paper_project_context`、PROJECT/HANDOFF/当前状态。最小参数形状为：

```json
{"project_id":"runtime返回且已核验的项目ID"}
```

3. 读取 `tools` 中每项的 `name`、`status`、`reason` 和 `route`；有动作级结果时继续核对当前 action。返回 `verification="configuration_only"` 时，`available` 仅说明配置前提满足，不证明桌面、网络、云端、编译或视觉已成功。
4. 当前宿主若未发现该工具，使用实际 `tool_manifest` 或可见的旧Native发现入口。只按当前返回的Schema调用；连接缓存缺新callable时刷新同一连接，不新建Tunnel或猜工具路由。

能力启用分层核对：先确认 Schema 已注册，再查连接工具准入、当前项目能力与路径范围，最后验证 Provider/Host、工具链和实际执行。`connection_tool_not_admitted` 表示连接准入不足，不等于 TeX 未安装或 Zotero 离线；`not_configured` 应继续定位项目构建配方、引用身份范围或本机连接前提。公共模板只提供可复用能力，不能把其他项目的路径、Collection、凭据或写入授权带到当前项目。Skill 本身不授予工具权限。

状态语义：`available` 为项目当前准入；`not_configured` 为缺少配置或前提；`permission_denied` 为该连接/项目不允许；`unsupported` 为实现明确不支持。状态和真实错误码分别记录，不静默改用其他项目。工具名称在共享源码中存在，不代表该项目具备其写权限。

## 三种调用身份

| 层 | 参数与发现 | 使用方法 |
|---|---|---|
| Host工具 | 统一 `paper_*` Schema及真实Paper Studio `project_id` | 使用直接callable，或当前Schema明确准许的 `call_runtime_tool` 路由 |
| Provider工具 | 先核Runner/provider/tool，再取得不透明binding | `plugin_tool(action="describe", ...)` 后 `action="call"` 只传本次binding与arguments；不要把binding当权限或改指向 |
| Native runtime | Native工具Schema及真实Native项目ID | `read_files`/`edit_project_files`/`project_artifact`等使用其Native `project`；不能用Paper Studio ID代替 |

Provider 精确调用形状：`describe` 使用 `action/runner/plugin/tool`；之后 `call` 的顶层只传 `action/binding/arguments`，不重复 `runner/plugin/tool`，包括不传这些键的 `null` 值。binding 使用本连接本次实际返回值，`arguments.project_id` 仍须为已核实项目。直接 callable 的签名落后于实时契约时，只按当前 `tool_manifest` 明确允许的正式 fallback 调用，不向旧签名强塞新版参数；Provider 管理动作未开放时的 `TOOL_DENIED` 不代表 Provider 离线。

Host `paper_capabilities`、`paper_build_plan`、`paper_source_sync` 等不能因为名字是 `paper_*` 就假装属于Provider。当前精确归属以 `route` 和工具发现为准；`route.host_only_actions` 列出的动作（如 `paper_build_artifact` 的 `image`/`export`）只能用 Host 直接工具，旧版本未返回该字段时同样按此处理。资源链接读取也受本连接已观察的工件身份约束。工具归属描述实际可调用能力。每次成果交付读取实时 `review_delivery` 和顶层 `chat_file_delivery`，按[统一文件交付策略](file-delivery-policy.md)优先交已核 Drive 审阅副本，Drive 失败时检查当前宿主获准附件或 sandbox 通道。Host/Provider、源文件实际可见性与 connector 文件出口分别核实，沿当前配置与工具批准执行。

论文 PDF 的 Desktop 交付先核 `paper_copy_to_drive_desktop` 的实际能力、项目目录与父文件夹绑定。旧 Chat Schema 缓存时，沿能力说明使用 `paper_publish_to_drive(review_pdf=...)` 的 Desktop 兼容路线。两种入口返回的本地复制回执均继续由 Chat Google Drive 插件核实远端对象；已归档版本也按其原构建和 PDF 身份使用此路线。独立 Publisher 授权检查只随本轮已明确选择的 Publisher 路线执行。具体步骤见[文件交付策略](file-delivery-policy.md#论文-pdf-的默认交付)。

配置变化、重连或换绑后重新发现，旧binding与旧revision不沿用。多个连接引用同一密钥存储不合并项目授权；读写根、构建目标、Zotero DOI/Collection、BibTeX写入、Drive项目目录和单篇导入分别以当前项目准入为准。

公共规范发布与论文项目写入是不同授权范围。双库管理入口若只在Codex管理CLI可用，ChatGPT先在实际能力中确认有无相应MCP；没有时提交带基线release/SHA的候选与核验信息，不能虚构工具名或把项目source_sync用作任意公共库写入。ACTIVE/manifest读取与公共规范发布权限分别核验，见[双库协作](dual-library.md)。

## 任务执行

正文写入前实际读取，使用最新numeric `read_revision`精确编辑并读回。构建前取得当前 `paper_build_plan` 的主稿SHA、依赖清单和预期输入快照；图件源只在已授权候选区执行。只读规划、写入、图件生成、TeX构建、版本保存和云端发布是独立动作，不由一次能力查询自动触发。

先查询已有任务和版本，避免重复构建/发布。客户端超时先按原任务ID和稳定request_id对账；支持恢复时按真实Schema关联原失败任务，保留旧终态/日志。未配置或无权限的能力报告明确缺口。正文/数据身份、构建完成、工件字节、云端身份、页面已审和作者接受分别留证。


## PowerPoint 原生渲染与视觉校准

科研框架图默认按[原生视觉校准](powerpoint-visual-calibration.md)接续现有可编辑 PPTX。先核 `paper_pptx_edit` 的 `windows_render` 动作，随后用真实 Windows PowerPoint 的打开、原生保存与选页导出回执证明执行。通过现有 `program.render` 请求高清 PNG、PDF 和参照图比较；配置状态与 COM 实际状态分别记录。配对输入的 PPTX 与参照图均进入 `input_paths`，使用实际 SHA。查看叠加和 ROI 后，将构建文件复制至新候选，再按稳定对象 ID 局部修改。

## 公共图件生产与缓存兼容

图件任务额外核查隔离 Python/SVG/TikZ 构建、原生 PPTX 创建/检查/编辑、数学富文本、Windows 原生渲染、视觉比较、工件 inspect/import/export、候选回收和 LaTeX 集成。使用实时返回的工具名、engine、操作字段、授权根、文件类型和失败码。项目连接连接共同遵循同一公共契约，具体项目配置决定实际状态。

`paper_figure_build` 的来源、冻结输入和输出清单由实际计划绑定。Python 依赖来自受控可复现环境；依赖缺失读取原构建日志后修复获准依赖集合。原生 PPTX 沿 `paper_pptx_edit` 和 `paper_pptx_inspect` 执行。数学编辑只有能力明确提供的 `math_text` 等局部操作可用，区分原生公式与可编辑 DrawingML 数学富文本。

新接口 `paper_artifact_transfer` 提供 inspect/import/export。旧 Chat 工具缓存可使用本次能力声明的 `paper_pptx_edit(action="export", program={"desktop_transfer": {...}})` 兼容入口，执行同一公共传输校验。主 PDF 的 `paper_copy_to_drive_desktop` 与旧 Publisher Desktop URI 继续沿各自已验证契约使用。只在真实 Schema 和能力返回支持时调用，保持原连接、project_id 和权限边界。

原生渲染的配置 available、一次 COM 执行成功、导出身份、视觉接受、云端同步和云端完整字节核验分别记录。同步等待、哈希不符、同名冲突、未授权路径、引擎缺失和构建失败都保留具体状态与修复建议，失败不能返回成功标记。服务重启后先用原 request_id、build_id 和输入 SHA 查回历史任务，避免重复执行或生成同名版本。

图件引擎按实时 Schema 选择 python、svg、tikz 或 pptx。旧客户端没有新 pptx 枚举时，可使用已准入 Python 生成原生 PPTX；两条路线使用同一受控依赖与 OOXML 校验。原生构建返回 not_rendered 或 windows_powerpoint_render_required 时，继续调用真实 Windows PowerPoint，保留两步各自回执。
