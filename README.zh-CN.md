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

完整配置和投稿流程见[首页](README.md)和[用户指南](USER_GUIDE.md)。
