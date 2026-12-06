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

完整接入、功能与发行说明见[首页](README.md)和[用户指南](USER_GUIDE.md)。
