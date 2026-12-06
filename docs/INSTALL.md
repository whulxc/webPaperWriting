# 安装与连接

从 [GitHub V2.0.0](https://github.com/whulxc/webPaperWriting/releases/tag/V2.0.0) 下载 [Python wheel](https://github.com/whulxc/webPaperWriting/releases/download/V2.0.0/webpaperwriting-2.0.0-py3-none-any.whl) 或[完整源码](https://github.com/whulxc/webPaperWriting/releases/download/V2.0.0/webPaperWriting-2.0.0-source.tar.gz)。独立安装 Chat 技能时下载 [paper-editor 0.9.33](https://github.com/whulxc/webPaperWriting/releases/download/V2.0.0/paper-editor-0.9.33.zip)。[兼容范围](COMPATIBILITY.md) · [Codex 接入](AI_ONBOARDING.md)

同一版的三个附件与 [SHA256SUMS](https://github.com/whulxc/webPaperWriting/releases/download/V2.0.0/SHA256SUMS) 一起提供。先按文件名找出清单中的对应项，再计算已下载附件的 SHA-256 并逐字比对，通过后安装。Linux、WSL2 可用 `sha256sum <附件路径>`，macOS 可用 `shasum -a 256 <附件路径>`，PowerShell 可用 `Get-FileHash -Algorithm SHA256 -LiteralPath <附件路径>`。选择 wheel 时，也可从配套源码查阅 MCP 模板、合成示例及指南。

让 Codex 帮你接入项目时，可直接使用[首次安装任务](AI_ONBOARDING.md#给-codex-的首次安装任务)。下面的命令从已解压源码目录执行，先确认所选 Python 为 3.11+，并为工作流选择独立环境目录。已有 `.venv` 时先核对它的用途。

## Linux、WSL2 与 macOS 的 Python 安装

在已解压源码的根目录使用 Python 3.11+ 创建独立环境。

```sh
python3 -m venv .venv
.venv/bin/python -m pip install .
.venv/bin/paper-demo --help
.venv/bin/paper-project --help
```

使用 wheel 时将点替换为实际下载路径。macOS 的受控构建配置指向 Linux 构建机。WSL2 内使用该发行版的 Python 和 Linux 路径，执行项目及隔离构建的环境需要具备文档记录的 POSIX 能力。

## Windows PowerShell

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install .
.\.venv\Scripts\paper-demo.exe --help
.\.venv\Scripts\paper-project.exe --help
```

这些命令从当前解压目录执行。Windows 原生可跑合成演示、材料准备和技能包装。Windows 的 `paper-project setup` 默认先检查 WSL，按实际已安装的发行版返回路径映射和下一条命令。先在该 WSL 发行版安装工作流，再沿返回命令接续。可用 `--gateway-distribution` 选择实际发行版，`--gateway-executable` 指定其中已安装的 paper-project 绝对路径。只需 Windows 本地材料整理时显式使用 `--gateway-host local-materials`。已有 Windows 稿件元数据时先按返回提示审查宿主迁移。受控项目工具使用 WSL2 或 Linux，文件和可选 Office 操作由实际登记的宿主完成。

## 设置整个科研工程

可在项目根单独运行 `paper-project research-setup`，使 Chat 按目录和文件修订读写，并本地分析大文件，无需先建立论文。[科研工程分析与配方登记](RESEARCH_PROJECT.md)

## 设置自己的论文

下面命令中的路径由用户选择，均使用执行宿主可访问的绝对路径。状态目录用于私有连接配置，放在论文源码和公开仓库之外。

```sh
paper-project setup --project-root /absolute/research-project --project-id my-paper --state-root /absolute/private/paper-connection --connection-name "我的论文"
paper-project status --paper-root /absolute/research-project/PaperWriting --probe
```

已有实际实例时给 `setup --connection-config /absolute/private/instance.json`，沿用现有注册。新设置会建立论文入口、材料索引和候选配置，并检查已有工具链。候选配置中的上游项目注册、隧道及认证需要实际完成后才能成为在线连接。根据返回的当前步骤继续，重复运行会复用已确认状态。

需要中文稿时在构建机安装所用模板需要的 XeLaTeX、CTeX、字体及实际书目后端。`--texlive-root` 可登记已有 TeX Live 根。完整受控 worker 还需要 bubblewrap、用户级 systemd/cgroup 和完整 Python 前缀。依赖探测结果以 `status --probe` 为准。

使用实际期刊模板在私有配置登记可信 TeX 目标或章节工作流，核对引擎、书目、图件和字体。源码示例 `examples/bilingual_sections/run.py` 展示完整的合成配置与受控构建，可先以新输出目录验证本机后端，再登记真实稿件。接入后用 `paper_build_plan` 验证所选入口。

## 配对、解绑与重绑

在自己的 [WebCodex](https://github.com/yyjeqhc/webcodex) 安装中注册项目、允许根和可信 Provider。按实际支持的客户端建立项目 MCP 或隧道连接。Chat 首次添加并选择这条连接，核对返回的项目身份。现有活动 stdio 隧道继续使用原客户端。

```sh
paper-project bind --connection-config /absolute/private/instance.json --authorized
paper-project unbind --connection-config /absolute/private/instance.json --authorized
paper-project rebind --profile /absolute/private/rebind-profile.json --project-id next-paper --authorized
```

这些命令操作自己的已登记配置。运行前核对 `--help` 与 `status` 给出的实际参数。解绑保留稿件与历史，旧会话再写入时需要重新确认绑定版本。完整换绑沿现有事务记录支持恢复。忙碌或配置已变化时只处理受影响连接。

## 上游环境与论文网关的最短接入

以下命令形状已按 WebCodex 0.4.6 实际帮助核对。安装其他版本时先检查对应 `--help`，路径和 profile 名替换为用户实际值。

同机首次建立环境时，只注册本篇写作根。

```sh
webcodex environment configure --create --runner --project /absolute/research-project/PaperWriting
webcodex environment doctor
```

已有环境时复用它，将本篇写作根加入允许项目。

```sh
webcodex environment add-project /absolute/research-project/PaperWriting
webcodex environment doctor
```

已有与本篇网关匹配的隧道 profile 时，用原客户端检查状态。首次隧道使用官方的受保护输入或私有凭据文件完成授权。

```sh
webcodex environment configure-tunnel my-paper
webcodex environment tunnel-status my-paper
```

在该独立项目连接的受支持配置入口中，将 stdio 命令设为已安装的 `paper-gateway --config /absolute/private/instance.json`，使用该配置对应的 Runner、Native 注册、授权根和 Provider。通用启动参数示例见 [stdio-project.json](../integrations/mcp/stdio-project.json)。让本机或 Chat 实际发现 `paper_runtime_status`、`paper_capabilities` 等 `paper_*` 工具后，再在 Chat 添加并选择这条连接，核对返回的本篇项目 ID。上游默认 Native 工具表示上游已连通，论文 Gateway 的工具发现另行核验。每条活动 stdio 隧道沿用它的单个客户端。

## 可选 Drive 和文献接续

给本篇选择私有 Drive 文件夹，登记实际 folder ID，并核其父目录和权限。审阅稿使用本次构建与修订身份，归档版本从原回执定向取得。交付顺序为本机构建成功、复制或上传、同步完成、按准确 File ID 核父目录及内容哈希、最后给 Chat 链接。重复请求复用同一对象，同名异内容保留为冲突。

Drive API 或当前已授权连接器提供通用交付路线。Drive Desktop 辅助路线仅支持已登记并实核的库根，尚不承诺任意盘符自动探测；Publisher 使用本项目已有授权，文件交付沿本篇设置。[完整 Drive 交付规则](../skills/paper-editor/references/file-delivery-policy.md) · [Zotero 与项目引用](../skills/paper-editor/references/zotero.md)

## 安装写作技能

```sh
paper-skill --output /absolute/new/skill-package
```

Codex 安装输出中的完整 `paper-editor` 目录到它的原生用户技能目录。已存在同名技能时先核差异。Chat 使用同一来源生成的技能包，并选中自己的项目工具连接。技能包、项目工具、用户账号安装和新会话实际加载分别核验。

## 检查发行包

```sh
python -m management.public_source --output /absolute/new/webPaperWriting-source.tar.gz
python -m management.public_source --scan /absolute/webPaperWriting-source.tar.gz
```

输出父目录须已存在，目标使用全新的绝对文件路径。`--scan` 同样可检查 wheel 和技能 ZIP。构建实际发行资产时从导出的公开源码树执行，保证 wheel 与技能使用已去标识的公开字节。各发行附件的校验和见正式发行页，平台实测范围见[兼容说明](COMPATIBILITY.md)。


## 登记项目主会话

项目已有可核实的 Codex App 主会话时，安装后通过 `paper-project setup --codex-session-grant` 一次接入，已有项目用 `codex-bind` 和 `codex-status` 维护。实例切换工程沿原 profile 保存主会话设置。完整命令、一次性选择与 Windows 宿主接续见[项目主会话登记](PROJECT_CODEX.md)。

## Drive 接入的当前兼容范围

无账号合成示例不依赖 Drive、隧道或论文构建机。自己的工程在完成项目连接、TeX 构建机和获准 Drive 交付配置后，才可在手机 Chat 中取得这一版的在线审阅链接。

当前 Drive Desktop 辅助路线的库根识别尚未实现面向任意用户、任意盘符的通用登记。其他盘符或目录先使用本项目已经授权的 Drive API 或连接器交付；没有可用授权时，报告实际缺口，保留本地成果，不擅自改 Drive 根或共享权限。后续将是否新增通用根登记作为单独的兼容改造。

## 技能包取件

`paper-skill --output` 的 JSON 回执返回正式归档路径与 SHA-256；归档文件名含内容哈希且不会原地覆写。固定版本 ZIP 名保留为成功提交回执后尽力更新的兼容副本，不能作为正式文件身份。旧脚本可继续取兼容副本；需要可核版本或并发运行时，改从 `package-receipt.json`（App 模式为 `app-skill-package-receipt.json`）读取 `archive` 和 `sha256`。兼容副本被占用时原回执仍可用，重复同一命令可恢复该副本。
