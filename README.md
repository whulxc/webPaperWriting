# webPaperWriting

[中文](README.md) · [English](README.en.md) · [下载 v2.0.0](https://github.com/whulxc/webPaperWriting/releases/tag/V2.0.0) · [安装指南](docs/INSTALL.md)

**Codex 写论文不说人话？让 ChatGPT 看着实验数据，把结果讲清楚。**

实验跑完了，结果段却只剩一句「所提方法取得了一定程度的提升」。读者最想问的两件事还空着。和谁比？到底高了多少？

webPaperWriting 让 Codex 把结果表、图源和参考文献整理到本篇的 `PaperWriting`。配对的 ChatGPT 能读同一份材料，按你的意思改正文。你随时可以追问「这句话依据哪张表」，也能在项目里看到这次具体改了哪一句。

![改句示意。三个合成样本的平均准确率从 74% 升到 78%，提高了 4 个百分点。](docs/media/writing-loop.svg)

### 让 Chat 改一句试试

> 对照结果表，重写结果段第二句。写清和谁比、差多少，保留样本数和单位。把改前改后放在一起。

拿仓库里的三个合成样本举例。初稿写「准确率提高了 4%」，表里的两个均值是 74% 和 78%。改成「在三个合成样本上，平均准确率从 74% 升到 78%，提高了 **4 个百分点**」，读者就能核对这句话。运行 `paper-demo` 后可打开 `materials/measurements.csv` 和 `review/changes.diff` 自己看。[运行无账号示例](examples/quickstart/README.md)

### 接上你自己的稿件

1. **在电脑的项目 Codex 里说**「启用 web论文写作，整理本篇的实验材料，给我 Chat 接管提示。」按提示把 ChatGPT 和自己的论文工程配对。
2. **在配对的 Chat 里点名一段**，告诉它读哪张表、改哪句话。缺一组实验时，也可以请项目 Codex 补齐材料。
3. **在手机上继续审**。保持项目服务在线，配好 TeX 构建和 Google Drive 后，在 Chat 里要「这一轮的审阅 PDF」，就能打开对应版本。

[安装指南](docs/INSTALL.md) · [让 Codex 帮你配置](docs/AI_ONBOARDING.md) · [适用平台](docs/COMPATIBILITY.md) · [v2.0.0 下载](https://github.com/whulxc/webPaperWriting/releases/tag/V2.0.0)

项目还提供[按工程审查代码与实验材料](docs/RESEARCH_PROJECT.md)、[整理项目文献](docs/LITERATURE_QUICKSTART.md)和[请本项目 Chat 或 Codex 协助](docs/APP_CHAT_ROUTING.md)的入口。

## 交给 Codex 的一句话

在要写论文的科研项目里打开 Codex，发送这一段。它会先检查已有配置，只引导你完成这个项目缺少的设置。

> 请从 https://github.com/whulxc/webPaperWriting 的 V2.0.0 发行版安装 web论文写作，并核对附件校验清单。在当前科研工程运行 paper-project setup，整理实验材料、图源、参考文献和作者决定到这篇稿件的 PaperWriting。复用已有连接，引导我完成缺少的隧道和可选 Google Drive 配置，最后给我一段可以直接贴到 Chat 的接管提示。

用户第一次需要选择项目、登录自己的服务，并在 Chat 中添加自己的项目连接。Codex 依据实际工具显示下一步。普通“继续写论文”“改图2”“构建 PDF”沿用已经核对的项目。

## 先试无账号示例

在解压源码的根目录创建 Python 3.11+ 环境并安装。可将下方的点替换为下载 wheel 的实际路径。

```text
python -m pip install .
paper-demo create --output-root /absolute/new/paper-demo
paper-demo inspect --project-root /absolute/new/paper-demo
paper-project --help
```

将示例输出路径改为自己的全新绝对路径。Windows 可使用自己选择的数据盘目录。打开生成目录内的 `DEMO_REPORT.md` 和 `review/changes.diff`，查看同一组数据对应的两次双语修订。反馈和作者接受均标为模拟。该示例验证材料接续，完整 PDF 构建另需配置 TeX 和构建机。[示例详情](examples/quickstart/README.md)

## 从材料到投稿

| 用户想做的事 | 工作流接续 |
| --- | --- |
| 开始一篇论文 | Codex 读取现有项目说明，归集方法、冻结结果、统计口径、可绘图数据、书目和作者决定，生成项目交接 |
| 在 Chat 开始写作 | 选择已配对的项目连接，粘贴短提示，Chat 核对本篇稿件、版本和下一项任务 |
| 不知道画什么图 | Chat 从论文问题提出重点图，展示实际看过的参考论文图号和来源，再用真实数据制作样图 |
| 需要补实验材料 | Chat 给可贴回项目 Codex 的补料提示，Codex 返回新增材料与交接编号，Chat 读取后继续 |
| 构建并看稿 | 本机工具编译所选稿，Drive 返回对应的私有链接，或由支持文件交付的 Chat 宿主展示该次构建的 PDF |
| 准备投稿 | 按作者确认的清单生成主稿、所需补充、Cover Letter 和最小独立编译包，核对引用、图源和文件身份 |

`PaperWriting` 是本稿的工作区。Google Drive 承接获准传递的文件，Zotero 管理文献题录和合法附件。各项服务按实际配置启用。论文版本、软件版本和技能版本各自记录。

## 连接、平台与交付

项目 MCP 连接使用用户安装的 [WebCodex](https://github.com/yyjeqhc/webcodex)。每篇稿件登记自己的项目身份、读写范围和构建入口。可配对、解绑和重绑，解绑保留论文与历史。需要查看配置和进度时运行 `paper-project status`，具体参数以 `--help` 为准。

Linux 或 WSL2 提供当前受控构建后端。Windows 可使用 WSL2，macOS 和其他客户端可连接 Linux 构建机。Python、技能与元数据操作有各平台的安装路径。跨平台原生 Office、真实 Chat 预览和账号连接的验收各自记录。[平台状态](docs/COMPATIBILITY.md)

Chat 交付链接来自本次工具回执。构建、桌面同步、云端文件核验和用户打开分别有状态。没有 Drive 的直接预览需在当前 Chat 宿主实测，失败时保留成品并说明具体恢复动作。

## 发行内容

源码、Python 安装包（wheel）、独立技能包和校验清单在[GitHub Releases](https://github.com/whulxc/webPaperWriting/releases/tag/V2.0.0)提供。源码含合成示例、配置模板和 MCP 工具清单。[变更记录](CHANGELOG.md) · [维护说明](CONTRIBUTING.md) · [安全说明](SECURITY.md)

项目原创代码和自有写作、图件指南按 [Apache-2.0](LICENSE) 开源。随包第三方内容保留各自的许可证与署名。[来源与许可](NOTICE)
