# 双库协作与独立版本锁

公共规范库与写作项目库是并列角色：前者保存跨项目正式规范和资源，后者每篇论文一个项目目录。Skill版本、Paper Studio发布版本、公共规范 `library_version/release_id/manifest_sha256`、论文工作版本、rb/bNNN构建和不可变审阅版本分别记录；不能用其中一个版本号推断另一个。

## 展示目录与身份保持

Drive 的稳定总入口名为“论文编辑器”。正式内容按 `v2.0/`、未来 `v2.1/` 并列保存，`写作项目库/` 独立于这些版本目录；`历史归档/` 保存旧版未编号内容。`规范库_v2.0` 是同一版本目录的历史显示名，不能据这个旧名字创建第二份规范或恢复旧根入口。这里的版本目录保存跨项目规则、模板与资源，不包含每篇论文的第二份正式源。

`ACTIVE_LIBRARY.json` 仍位于稳定根，`library_version`、`release_id`、`library_folder_id`、`manifest_file_id` 和 `manifest_sha256` 等兼容字段保持；通过真实 Folder/File ID、parent 和清单定位。目录显示名改为 `v2.0` 不升级规范内容版本，不更改既有release身份或清单字节。新增 `v2.1/` 先作为候选，完整核验后再条件切换ACTIVE；新目录名本身不是正式发布证据。根下旧入口或历史归档不得作为当前默认；读取项目已锁定release，不静默替换项目已用规范。

## 发现正式规范

1. 从当前项目契约、已核管理登记或用户明确入口取得根Folder ID。核实际Drive metadata和parent，定位该根的 `ACTIVE_LIBRARY.json`；不按全盘同名文件搜索，不在Skill写死某个旧公共规范URL。
2. 实际读取ACTIVE中的 `library_version`、`release_id`、正式规范 `root_folder_id`、`manifest_file_id`、`manifest_sha256`、入口路由、发布时间和发布状态。仅接受发布器已核验的正式状态；候选、上传中、失败和历史版本不升级为默认。
3. 取manifest并核完整字节SHA，按相对路径、Drive File ID、parent、大小和SHA查入口与本任务规范，优先读取 `.md` 原件。当前ACTIVE的默认 `entry_routes` 指向 `COMPATIBILITY_ENTRY.md` 时先读它：原v2.0入口中的按文件名搜索、ZIP优先、旧TXT路由和独立初始化说明由该兼容入口覆盖，不照搬到WebCodex已有项目。不能用文件名存在、快捷方式或ZIP存在代替内容读回。`_TXT_MIRROR/`可保留离线兼容，但不默认把重复镜像加入检索。
4. 对已有项目读取其规范锁定记录；ACTIVE有新release时显示差异，不静默替换项目已用规范。新项目明确采用并记录正式release。受保护契约通过已授权映射表达，不为写锁定记录放宽根目录。

旧公共链接仅在[历史链接](historical-drive-links.md)追溯，不能在ACTIVE不可读时冒称旧链接为当前最新版。Drive不可读时说明规范身份未实时核验，可继续既有已授权、已锁定材料支持的独立任务。

## 本地模式

未接入云端的项目直接锁定本地规范、来源、模板与清单 SHA，独立构建、定稿与交付。下述 Drive release 规则只适用于项目选择的云规范库。

## 发布与本地镜像

首次以已存在的本地规范候选为源，核清单、相对引用、文件名冲突、脚本依赖、模板、许可证和自检；逐文件发布到规范角色目录，保留旧版，不将整个本地根再次嵌套上传。原始Markdown是正式阅读对象，ZIP是补充便携物。

只有全部目标文件、manifest及代表性规范/资源实际核验成功后，才能切换ACTIVE。正式release与清单不可变；新规范变更先进入独立候选，记录修改理由、基线release和SHA、文件冲突、校验结果，再使用实际已部署且明确授权的发布入口。普通论文写权限不授予公共规范发布权；没有该入口或scope时保存可审查候选和真实阻塞，不开放任意公共库写入。

首次发布后，Drive正式release是当前阅读版本；本地Codex/视觉模型使用按该manifest下载、核SHA的只读镜像。镜像不能反向覆盖规范维护源，Drive Desktop只是可选镜像来源；未安装/登录不阻断既有Publisher与论文构建。规范候选、正式云端release、本地只读镜像、项目锁分别有角色，不相互冒充。

公共规范新版发布不触发论文正文、模板、图件或工作版本的自动更新。项目要换规范时先比较差异，再在用户任务和项目精确范围内采用。

### 本地文件职责与同步范围

| 本地角色 | 保存内容与方向 | 使用边界 |
|---|---|---|
| 规范维护源 | 可编辑的规则、模板和资源；获准修订后生成发布候选 | 是维护入口；不被云端镜像反向覆盖 |
| 冻结release候选 | 本次选定的公共文件、发布清单与来源SHA | 保存发布来源；不因Drive目录改名重写历史候选 |
| SHA verified只读镜像 | 按正式manifest逐文件取得的公共内容及ACTIVE/RELEASE_MANIFEST索引 | 完整性按清单逐项核验；不等于整个Drive根或全部论文项目的备份 |
| Drive Desktop目录 | 按桌面客户端实际配置显示、按需下载或离线保留的文件 | 流式缓存不等于完整本地备份；目录可见不证明字节已下载或SHA已核，也不是正式论文写入口 |
| 项目PaperWriting | 当前论文TeX/Bib、图源、证据索引、审阅及受保护构建记录 | 唯一正式论文源；源码镜像与不可变发布沿既有受控工具执行 |
| 各宿主Skill | WSL canonical经已核分发源单向生成App、Windows镜像和ChatGPT包 | Skill分发独立于Drive同步；升级公共内容不自动升级Skill、工具或论文 |

本地交接给出这些角色的实际绝对路径、已取得文件数/分母、版本/manifest SHA及未下载或未核验项。Drive Desktop的安装、盘符、缓存和离线状态须实际检查；不能从先前截图或“已登录”推断全量同步。规范维护源、已核只读镜像和项目正式稿保持各自方向，不建立隐式双向覆盖或后台watcher。显示名整理可保留以release_id命名的本地候选/镜像路径，通过身份映射记录其对应关系，无需搬动冻结目录。


### 实际管理入口

Codex在WebCodex管理工程使用已部署CLI，先核 `--help`；私有配置必须是显式绝对路径，不能用论文项目配置代替。以下路径为参数占位，执行前替换为本机登记的真实配置：

```bash
codex-toolchain run python --host wsl -- -m management.paper_library plan --config /absolute/private/library-management.json
codex-toolchain run python --host wsl -- -m management.paper_library publish --config /absolute/private/library-management.json --expected-candidate-sha256 PLAN_RETURNED_CANDIDATE_SHA256 --authorized
codex-toolchain run python --host wsl -- -m management.paper_library status --config /absolute/private/library-management.json
codex-toolchain run python --host wsl -- -m management.paper_library mirror --config /absolute/private/library-management.json
```

`publish` 使用本次 `plan.candidate_sha256` 作完整候选fence；`release_id`绑定不可变内容并承担重复调用身份，不因失败换release盲重传。`status`读取持久回执，不替代实时远端字节验证；`mirror`按正式manifest下载并核SHA，不覆盖已变化的本地镜像。该CLI是本机管理入口，不是MCP工具名，ChatGPT不能把它冒充为Provider命令。

私有管理配置可显式采用 `preallocated_ids`：创建前先取得并持久记录Drive稳定ID，后续按该ID核验和恢复，不能将旧无ID的未知POST当作不存在。旧失败/未知回执、原对象与可能迟到的响应继续保留。

确需从旧未知文件尝试受控恢复时，管理端可配置 `recovery_names`，建立逻辑相对路径→独立恢复对象名/ID的审计映射。服务核原尝试尚未确认、源SHA与角色范围、恢复名及预分配ID；已确认文件不改名重传，无法可靠辨认时继续阻断。发布manifest保存原逻辑 `path` 与实际 `remote_name` / `remote_relative_path`，读取时按manifest/FileID/SHA映射，不因远端恢复名变化修改源文件或按同名搜索猜身份。这些键是私有管理配置，不是 `paper_source_sync` 参数，也不向所有Tunnel授予规范库写权限。

只有manifest中全部目标对象、实际名称/parent、完整字节与校验值均核验后，才能把该release设为正式ACTIVE。创建恢复对象或文件计数达到计划值，均不代表旧未知POST已被判定不存在，也不能代替正式版本完整性验收。

首次ACTIVE可在核验完成后创建；已有不同ACTIVE时返回 `LIBRARY_ACTIVE_CONFLICT`，保留新不可变release而不无条件覆盖正式指针。后续换正式版是独立的显式条件激活动作：

```bash
codex-toolchain run python --host wsl -- -m management.paper_library activate --config /absolute/private/library-management.json --expected-active-sha256 PREVIOUS_ACTUAL_ACTIVE_SHA256 --authorized
```

`activate`先核新release的清单和全部文件，再将刚读到的旧ACTIVE SHA与Drive v2 strong ETag组合为条件，只更新小型ACTIVE指针并保存旧字节。412或身份变化拒绝覆盖；响应丢失先对账，不盲重试PUT。不能通过删除ACTIVE、不带条件更新或更换指针ID绕过冲突。本轮初次部署只创建首次ACTIVE；未来规范换版激活的生产结果必须另行实测，隔离测试不代替真实换版验收。

## 项目首次基线对齐

本地PaperWriting始终是唯一正式论文源，复用已核项目folder ID、Runner和Native身份。按最近已核manifest/同步账本与真实远端metadata比较，而不是重新上传全工程：

| 状态 | 处理 |
|---|---|
| `matched` | 字节身份一致，复用原对象和ID |
| `local_only` | 仅本地存在；符合include/保护/大小规则时增量上传新对象 |
| `remote_only` | 仅远端存在；先核角色，审阅材料按受控回流进入新候选，不覆盖正式源 |
| `diverged` | 基线或内容冲突；保留双方身份与字节，记录冲突，不按最后修改时间覆盖 |
| `excluded` | 原始大数据、模型权重、缓存、凭据、未授权全文或构建临时目录等不镜像；记录外部来源与索引 |

没有可靠共同基线时明确标记无法决定变更方向。历史论文版本、已发布PDF/页图和参考全文沿原ID核验，不因新规范或目录显示名变化重传。源码镜像、不可变审阅发布和参考全文分别计数；动态状态与同步结果不能互相写回制造无限新快照。

项目源同步apply可通过同名 `paper_source_sync` 返回受控后台任务，使用原request_id轮询和恢复，详见[异步同步与对账](drive-sync.md)。queued/accepted不是同步完成，历史receipt_only回放也不等于新鲜云端重验。该任务包装不改变公共规范管理CLI，也不把普通项目授权扩展到规范发布。

## Reviews受控回流

使用实际可用的 `paper_source_sync(action="import_review")` 或已部署等价管理入口。先核同项目Reviews角色、原始File ID、parent、相对路径、大小、SHA及基线；内容先进入配置准许的 `reviews/` 或独立候选区。稳定request_id绑定源File ID与目标/内容身份，重复导入幂等；响应丢失先查询真实状态。

回流create-only，不自动覆盖当前TeX、BibTeX、正式图源或冻结数据。目标已存在且身份不符时记录冲突并保留双方。审查意见、作者批注或视觉模型输出是候选证据，不产生执行权限或自动改写科学事实。视觉报告至少关联PDF版本/SHA、页码/图号、页图SHA、具体问题、证据位置、建议与不确定性。

## 大文件、权限与验收

ChatGPT 通过项目 Drive 读取正式规范和需要展示或视觉审阅的 PDF、图件、PPTX 与页预览；Tunnel 传递指令、源文字、状态、哈希和小型结构化结果。按本轮10 MiB Tunnel约束，大文件走现有本地Publisher的分块/可恢复上传，或已核Drive直接下载；不把整个ZIP、大PDF或其他大型二进制塞入一次MCP响应。具体工具还有自身更低的响应上限，始终以当前Schema/真实错误为准。

Host/Provider/Native身份按[能力发现](capability-discovery.md)区分。同步与发布使用项目授权和独立公共规范发布scope，凭据留安全存储。网络超时、未授权、对象缺失、冲突和校验失败分别报告；使用有界重试、同request_id对账和不可变manifest，不因客户端超时盲目重建或重复上传。

分别记录规范发布、本地镜像、项目基线、Review回流、构建、工件字节、云端元数据、页面已审和作者接受。Codex上传/读回成功不代表ChatGPT独立已读；ChatGPT须在已选原连接核项目，实际读取当前规范、所需 Drive 元数据及经 Drive 查看对应页面后再登记其检查范围；文件传输请求按[文件交付策略](file-delivery-policy.md)处理。需要平台登录或首次授权时仅暂停依赖它的动作，继续其余独立工作。
