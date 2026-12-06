# webPaperWriting

[简体中文](README.md) | [English](README.en.md)

![webPaperWriting](docs/media/cover-zh.png)

**Codex 写论文不说人话？让 Chat 帮你。**

让 Codex 做科研工程，让 ChatGPT 写论文。

[![License](https://img.shields.io/badge/License-Apache--2.0-blue.svg)](LICENSE)
[![Release](https://img.shields.io/github/v/release/whulxc/webPaperWriting)](https://github.com/whulxc/webPaperWriting/releases)
![Python](https://img.shields.io/badge/Python-3.11%2B-blue)
![Platform](https://img.shields.io/badge/Platform-Windows%20%7C%20Linux%20%7C%20macOS-06b6d4)

## 实验已经完成，论文为什么还像在提前答辩？

AI 已经能够辅助完成科研编程、数据分析和实验验证，但论文写作仍容易陷入过度防御性表达：

- 尽管取得了一定程度的提升……
- 但这并不意味着……
- 上述结果主要验证了方法的可行性……
- 仍需进一步研究……

科学论文需要准确报告研究发现，而不是在每个结论后面附加一段自我反驳。

**webPaperWriting** 是一个面向科研人员的开源科研写作工具，将 Codex 的工程执行能力与 ChatGPT 的科学讨论、专业写作及论文审阅能力相结合。

## 同一个实验，两种表达

**防御性写作**

> 尽管所提方法在宏平均 F1 和目标类别召回率上均取得了提升，但这并不意味着该方法在所有场景中均具有优势。因此，上述结果主要验证了方法在当前实验条件下的可行性。

**反防御写作**

> 与基线方法相比，所提方法同时提高了宏平均 F1 和目标类别召回率。

反防御写作不是夸大研究贡献，而是直接呈现实验发现，保留必要的科学边界。以上为写作风格示意。

## 从科研工程到完整论文

![科研协作工作流](docs/media/research-workflow.png)

Codex 整理实验代码、数据、结果表、图源和参考文献。

ChatGPT 读取同一科研工程中的材料，开展科学讨论、论文写作、翻译、审稿和返修。

研究依据、论文源码、可编辑图源及历次修改保留在工程中，支持跨会话接续。

## 核心能力

| 功能 | 科研应用 |
|---|---|
| 科学讨论 | 基于项目方法、实验与文献讨论创新点和科学问题 |
| 反防御写作 | 减少不必要的自我否定、过度限定和冗余解释 |
| 专业论文写作 | 结合 Nature Writing、学术短语库等写作资源 |
| 双语稿件 | 中英文撰写、翻译、润色、审稿及修改对照 |
| 科研图件 | 结合 Nature Figure 等规则制作科研图表，保留支持的可编辑图源 |
| 文献知识库 | 积累项目相关方法、实验依据、知识卡及原文出处 |
| 版本接续 | 关联论文版本与源文件，支持跨会话持续写作 |
| 在线审阅 | 配置构建与 Google Drive 后审阅对应版本 PDF |

<a name="让-codex-帮你安装"></a>

## 快速开始：将链接交给 Codex

无需提前研究复杂的安装配置。

在已有科研工程的 Codex 会话中发送：

> 请根据 https://github.com/whulxc/webPaperWriting 的正式发行版和安装文档，在当前科研工程中安装并接入 webPaperWriting。
>
> 自动检测操作系统、Python、CPU 架构、WSL 和已有工程连接，选择受支持的安装路线。
>
> 校验正式发行附件，在独立环境完成软件及写作技能配置，并先运行本地示例进行验收。
>
> 整理当前工程的实验数据、方法、图源、参考文献及已有论文，保留原有代码、数据和训练环境。
>
> 完成必要的项目授权与连接检查后，提供一段可直接发送给 ChatGPT 的项目接管提示。

### 跨平台接入

- Windows：本机工具及 WSL2。
- Linux：本机 Python 及隔离构建环境。
- macOS：本地兼容组件及按需连接 Linux 构建机。
- 远程服务器：复用已有科研工程及获准的远程执行环境。

由 AI 根据实际环境辅助安装。受控构建使用 x86_64 Linux 环境（含 WSL2），各平台的实测范围见[兼容性说明](docs/COMPATIBILITY.md)。

## 打开 ChatGPT，开始写论文

首次配对时，在电脑端选择本工程的 [WebCodex](https://github.com/yyjeqhc/webcodex) 连接，用接管提示读回一份已知项目文件。随后在该 ChatGPT 会话中发送：

> 使用 web论文写作，读取当前论文及实验材料。检查科学逻辑，减少不必要的防御性表达，准确呈现实验发现，并展示原文、修改后版本及其研究依据。

此后即可继续进行论文撰写、科研讨论、双语翻译、科研绘图和审稿返修。

## 本地体验

仓库提供无需账号的本地演示，可体验双语稿件、材料管理、版本检查和修改对照。

先按[安装指南](docs/INSTALL.md)在独立的 Python 3.11+ 环境安装[已核验的 V2.0.0 发行包](https://github.com/whulxc/webPaperWriting/releases/tag/V2.0.0)。在 Linux、WSL2 或 macOS 终端的可写目录中运行，`paper-demo-first` 应为新目录。

```sh
paper-demo create --output-root "$PWD/paper-demo-first"
paper-demo inspect --project-root "$PWD/paper-demo-first"
```

示例应显示中英文稿均为 `rev-002`、源文件校验为 `match`。[Windows 路径与完整快速入门示例](examples/quickstart/README.md)

## 使用文档

[安装指南](docs/INSTALL.md) · [AI 接入指南](docs/AI_ONBOARDING.md) · [写作工作流](docs/WORKFLOW.md) · [平台兼容性](docs/COMPATIBILITY.md)

[项目文献库](docs/LITERATURE_QUICKSTART.md) · [科研工程](docs/RESEARCH_PROJECT.md) · [科研图件](docs/SCIENTIFIC_FIGURE_ARTIFACTS.md) · [完整用户指南](USER_GUIDE.md) · [Chat 与 Codex 会话联络](docs/APP_CHAT_ROUTING.md)

[变更记录](CHANGELOG.md) · [参与开发](CONTRIBUTING.md) · [安全反馈](SECURITY.md)

## License

项目原创代码采用 [Apache-2.0](LICENSE) 开源协议，第三方组件及资源保留其[相应许可与归属声明](NOTICE)。

欢迎科研人员试用、反馈和参与项目建设。
