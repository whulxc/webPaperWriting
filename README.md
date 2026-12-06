# webPaperWriting

**Codex 写论文不说人话？让 Chat 帮你。**

实验跑完了，图也画好了，结果段却只剩一句「所提方法取得了一定程度的提升」。和谁比？到底高了多少？

让 Codex 把结果表、图源和文献整理到这篇论文的工作区，再让 ChatGPT 读着同一份材料改稿。你可以指着一句话问「这个数字出自哪张表？」也可以打开改前改后的版本，自己决定用哪一句。

[让 Codex 帮我安装](#让-codex-帮你安装) · [先试无账号示例](examples/quickstart/README.md) · [English](README.en.md)

## 看它怎么改一句话

![写法示意。三个合成样本的平均准确率从 74% 升到 78%，相差 4 个百分点。](docs/media/writing-loop.svg)

把上图的结果写进论文，可以只用一句话。**在三个合成样本上，基线的平均准确率为 74%，候选方法为 78%，相差 4 个百分点。** 运行仓库示例后，打开 `materials/measurements.csv` 能核对三行数据，打开 `review/changes.diff` 能看到中英文稿各改了哪一句。

## 让 Codex 帮你安装

在**你平时做实验的那个工程**里打开 Codex，复制整段发送。路径和项目名都由它从当前工程确认。

```text
在当前科研工程接入 webPaperWriting V2.0.0。
官方仓库 https://github.com/whulxc/webPaperWriting
先读首页和 docs/AI_ONBOARDING.md、docs/INSTALL.md。
核对发行版 SHA256SUMS，在独立 Python 环境安装，跑通无账号示例。
复用本工程已有的稿件和连接，把实验表、图源与文献整理到论文工作区。
需要我登录或选连接时，告诉我该点哪里。最后给我论文目录、验证结果，
以及可直接贴给 Chat 的接管提示，让它读一份本项目文件确认连通。
```

首次配对时，在电脑上按提示选中本工程的连接。看到 Codex 给出的论文目录后，把它填好的接管提示贴到普通 ChatGPT。等 Chat 能说出稿件版本，并读回一份你认识的项目文件，就可以开始一起改稿了。[AI 接入步骤](docs/AI_ONBOARDING.md) · [手动安装与平台说明](docs/INSTALL.md)

## 安装后，给 Chat 的第一句话

> 先告诉我，你读到的是哪一版稿件、哪张结果表。找出结果段里最含糊的一句，对照那张表写清和谁比、差多少。把原句、改句和数据出处放在一起给我看，我看过再决定是否写进稿里。

有一组对比实验缺数据时，可以让项目 Codex 补进同一目录，然后回到这个 Chat 继续。想在手机上看这一版，先在电脑上配好 TeX 构建和 Google Drive，保持项目服务在线，再让 Chat「给我这一轮的审阅 PDF」。

## 想先试试？跑一次本地示例

准备 Python 3.11 或更新版本，在独立环境按[安装指南](docs/INSTALL.md)装好已核验的发行包。下面两行适用于 Linux、WSL2 和 macOS 终端。从一个可写目录运行，里面的 `paper-demo-first` 应是新目录。

```sh
paper-demo create --output-root "$PWD/paper-demo-first"
paper-demo inspect --project-root "$PWD/paper-demo-first"
```

查看输出中的 `rev-002` 和中英文源文件校验结果 `match`，再打开生成的 `DEMO_REPORT.md`。这个本地示例可以离线运行，无需 ChatGPT 或 Drive 账号。[Windows 路径与完整示例](examples/quickstart/README.md)

## 这篇论文接下来要做什么？

| 眼下遇到的问题 | 从哪里开始 |
| --- | --- |
| Chat 该从哪份旧稿接着写？ | [接手已有论文](USER_GUIDE.md)，先找到当前稿和作者已经定下的修改。 |
| 一句话缺文献支持 | [项目文献库](docs/LITERATURE_QUICKSTART.md)，从知识卡定位论文，再回原文核对。 |
| 结果有了，图还不知道怎么画 | [科研图件](docs/SCIENTIFIC_FIGURE_ARTIFACTS.md)，从要回答的问题和参考图出发，保留数据和可编辑图源。 |
| 缺一组实验或需要独立复核 | [分析当前工程](docs/RESEARCH_PROJECT.md)，把具体问题[交给配对的 Chat 或 Codex](docs/APP_CHAT_ROUTING.md)。 |
| 要投期刊、做返修或准备 Cover Letter | [写作与投稿流程](docs/WORKFLOW.md)，按期刊模板和本次投稿要求核对材料。 |

**平台和连接。** 真实工程通过 [WebCodex](https://github.com/yyjeqhc/webcodex) 连接。Windows、macOS 和 Linux 可运行本地 Python 示例。受控 TeX 构建在 Linux 或 WSL2 上运行，其他客户端可以连接 Linux 构建机。Zotero、Drive 和构建机都按项目需要配置。[平台支持和实测范围](docs/COMPATIBILITY.md)

源码、Python 安装包、独立写作技能和 `SHA256SUMS` 随 [V2.0.0 发行版](https://github.com/whulxc/webPaperWriting/releases/tag/V2.0.0) 提供。[变更记录](CHANGELOG.md) · [参与开发](CONTRIBUTING.md) · [安全反馈](SECURITY.md)

项目原创代码和自有写作、图件指南按 [Apache-2.0](LICENSE) 开源。第三方材料的条款与署名见 [NOTICE](NOTICE)。
