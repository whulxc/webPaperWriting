# 部署兼容与验收范围

本页对应 [webPaperWriting V2.0.0](https://github.com/whulxc/webPaperWriting/releases/tag/V2.0.0)。项目服务、宿主能力和文件交付可以分别核验。发布附件提供源码、wheel、独立技能包和 SHA-256 校验清单。

| 使用环境 | 可配置的部署路线 | 验收依据 |
| --- | --- | --- |
| Linux | CLI、材料归集、技能、POSIX Gateway，受控 TeX 与图件 worker | 合成回归、隔离执行和打包检查 |
| WSL2 | 在选定 Linux 发行版运行 Gateway 和受控 worker，Windows 访问实际项目产物 | 现有安装、双语示例、受控构建和合成工程升级回滚已经验证 |
| Windows 原生 | CLI、合成演示、材料准备与技能，项目执行连接 WSL2 或 Linux | 已验证原生 wheel 安装、双语合成示例和技能打包，受保护文件操作使用 POSIX 后端 |
| macOS | CLI、技能和 POSIX Gateway，受控 worker 连接 Linux 构建机 | 兼容代码和合成平台边界检查，当前没有该宿主的真机验收 |
| 其他架构 | 客户端按实际 Python 与上游支持配置，当前构建配方使用 x86_64 Linux 主机 | 未取得相应架构的受控 worker 实测 |

平台无关的 wheel 表示 Python 源码与资源可分发。受保护文件操作仍要求 POSIX 文件语义，受控构建仍要求 Linux 隔离能力。Windows 和 WSL 路径由各自执行宿主解析。

## 构建机检查

Python 3.11+、完整 Python 前缀、bubblewrap、用户级 systemd/cgroup、Linux namespace 和可信构建配方按实际状态检查。TeX 探测覆盖所选引擎、中文稿需要的 CTeX 与字体、模板使用的书目后端。缺依赖时给出具体缺项和对应宿主的下一步。

PowerPoint 原生保存与渲染需要 Windows 上实际安装的 Microsoft PowerPoint。未配置该后端时保留可编辑源和真实能力状态。

## Chat 与文件交付

| 路线 | 完成条件 |
| --- | --- |
| Drive | 成功构建、同步完成、精确文件身份及内容校验通过，Chat 返回该份已核 PDF/PNG 的实际 Drive 审阅链接并记录现有权限 |
| 无 Drive 预览 | 当前项目和绑定版本匹配，成功构建的 PDF 哈希匹配，当前普通 Chat 实际显示并打开相应成品 |
| 浏览器夹具 | 证明预览协议、分片校验和渲染等代码路径，真实 Chat 的可用性仍需另外记录 |

宿主的首次账号授权、连接权限与逐件文件审批按实际行为执行。软件记录审批次数和用户操作次数。端点掉线、同步中、构建失败与已打开各有独立状态。

本机技能更新、项目网关部署、已安装 Chat 插件更新和普通 Chat 实际读取分别记录。Codex 的只读 recall 使用已绑定的本地知识版本。网页 Chat 的知识发现依赖当前连接实际返回的项目上下文或本篇 HANDOFF；Drive 入口以实际读回确认的共同版本为准。

## Codex App 原生会话联络

本版提供本地目标登记 CLI。列出、读取和发送普通 ChatGPT 对话取决于当前 App 实际暴露的原生工具，发送还须有明确授权。纯 CLI 安装不会凭空获得这些工具。包内合成检查验证项目隔离、目标身份保护与本机命令入口；真实账号消息和网页表现另记验收，不能据本地登记成功推断消息已发送。[使用说明](APP_CHAT_ROUTING.md)

## 发行验收记录

安装、双语合成示例和技能打包已分别在 Windows 和 WSL 验证。Windows、Linux 和 macOS 的 GitHub Actions 运行同一组离线合成检查。实体手机首次接入、真实账号和 macOS 原生论文构建需按实际宿主验证。上游连接器的支持范围见 [WebCodex 官方说明](https://github.com/yyjeqhc/webcodex)。

## 当前交付规则与宿主边界

运行端的 `review_delivery` 使用 `paper-studio.review-delivery.v1`，默认 `primary=google_drive_preview`。交付前从当前项目上下文与能力返回读取，文件出口仍由 `chat_file_delivery` 和工具准入控制。Google 原生文档导出并上传独立 PDF，PNG 预览与可编辑原件各保留实际身份。已开会话下一轮获取实时规则后接续。

Drive 不可用时，Chat 或 sandbox 宿主须已获准且真实取得文件，才能交附件或实际下载入口。仅有 Windows/WSL 本地路径时记录本机成功及交付缺口。权限查询、云端读回、宿主接收、页面查看与手机阅读按实际证据分别验收。

## Drive 接入的当前兼容范围

无账号合成示例不依赖 Drive、隧道或论文构建机。自己的工程在完成项目连接、TeX 构建机和获准 Drive 交付配置后，才可在手机 Chat 中取得这一版的在线审阅链接。

当前 Drive Desktop 辅助路线的库根识别尚未实现面向任意用户、任意盘符的通用登记。其他盘符或目录先使用本项目已经授权的 Drive API 或连接器交付；没有可用授权时，报告实际缺口，保留本地成果，不擅自改 Drive 根或共享权限。后续将是否新增通用根登记作为单独的兼容改造。
