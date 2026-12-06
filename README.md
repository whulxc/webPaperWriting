# webPaperWriting

[中文](README.md) · [English](README.en.md) · [下载 v2.0.0](https://github.com/whulxc/webPaperWriting/releases/tag/V2.0.0) · [安装指南](docs/INSTALL.md)

**在手机上告诉 Chat「这句写得太虚」，回到项目里还能看见它改了哪一句、数字从哪来。**

webPaperWriting 把 ChatGPT 写作、Codex 和自己的论文工程接在一起。Codex 整理实验材料，Chat 根据这些材料写稿，你在 Google Drive 里打开这次生成的 PDF。稿件、图源和每轮修改都留在项目里。

![来自合成示例的改稿过程，三个样本的平均准确率从 74% 到 78%，正文据此写成提高了 4 个百分点。](docs/media/writing-loop.svg)

### 先试一次，只改一句话

示例稿把 74% 到 78% 写成了「提高了 4%」。在示例的两版中，第二版把结果写清楚了：**在三个合成样本上，平均准确率从 74% 提升到 78%，提高了 4 个百分点。** 你可以打开原始 CSV 和双语修改记录，亲自核这句话。示例可以离线运行，首次安装依赖可能需要联网。

### 把自己的论文接进来

1. **第一次用电脑配对。** 在科研项目的 Codex 里说「启用 web论文写作，整理本篇实验材料，给我 Chat 接管提示」。按引导连接你自己的工程、隧道和可选 Drive。
2. **在手机上改稿。** 工程服务在线时，在已连接项目的 Chat 里说「只改结果段第二句。保留数值、引用和图号，给我看改前改后」。
3. **读到这一版。** 项目配置了 TeX 构建与 Drive 后，在 Chat 里要「本轮审阅 PDF」。打开链接核对版本，再决定下一轮要改什么。

[安装和无账号示例](docs/INSTALL.md) · [让 Codex 帮你配置](docs/AI_ONBOARDING.md) · [适用平台与已测边界](docs/COMPATIBILITY.md)

如果这套方法能省你一次翻旧稿、找图源的工夫，欢迎点个 Star。也欢迎在 Issue 里告诉我们，你在哪一步卡住了。

**v2.0.0** 支持从实验材料整理、项目文献检索到双语修订与审阅 PDF 的完整写作流程。源码、Python 安装包、Chat 写作技能和 SHA-256 校验清单均可从[正式发行页](https://github.com/whulxc/webPaperWriting/releases/tag/V2.0.0)取得。

需要让 Chat 分析整个科研工程时，可独立授权工程根，分页读代码并在本地对大数据执行分析。工程可以包含既有论文目录。[科研工程分析](docs/RESEARCH_PROJECT.md)

项目文献整理一次后，日常直接问方法、实验设计或写作问题。Codex 和已配对的 Chat 按当前项目查已有知识卡，缺口再回原文核对。首次整理和日常使用的可复制示例见[项目知识入门](docs/LITERATURE_QUICKSTART.md)。

具备原生会话工具的 Codex App 可选择本篇已有的普通 ChatGPT 对话，记录本地联络目标；明确授权后按该目标交接材料。[App 会话联络](docs/APP_CHAT_ROUTING.md)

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
