---
name: figure-panel-provenance
description: "为 web论文写作（webPaperWriting、paper-editor）提供科研图件/子图独立导出、LaTeX 图下注释和图源至 PDF 完整溯源的强制规则。凡用户要求创建、修改、排版、重编译或交付论文 Figure、子图、混淆矩阵、统计图、方法图、图注时自动使用；与项目连接共享。"
---

# web论文写作：子图与可追溯构建

凡涉及论文图件、子图、绘图源或在 TeX 中组图，**先读取并应用** [完整作者规则](figure-subpanel-provenance.md)，结合已有 `paper-editor` 项目/版本/构建/Drive 交付合同。此规则是新增图件规范，不替代 `paper-editor` 的工程权限和研究事实核验。

## 必须执行

- 子图 `(a)`、`(b)` 等分别保留 Python/Matplotlib 或可编辑 PPTX/TikZ 原件，独立导出每张 PNG（可附矢量 PDF/SVG），保留对应数据文件及 SHA-256。不能仅从历史合并图/截图反推实验数值。
- 不在任何子图图像内部添加整图标题、`(a)/(b)` 以及子图标题、`Accuracy: xx%` 等文字标题/说明。轴标签、图例、单位、色标与必要数据值可以保留。标题、子图字母和说明文字由 **LaTeX** 控制：**每个子图说明在其图片下方，整图 Caption 在全部子图下方**。
- 单栏/双栏、上下/左右布局在 TeX 调整，不为排版将多个独立图栅格合成一张。选择目标期刊兼容的一个子图宏包，勿同时加载 `subfig` 与 `subcaption`。
- 每幅图记录 Figure ID、Panel ID、原始数据和统计口径、脚本/PPTX 原件、导出 PNG/PDF/SVG、TeX 与 BibTeX 依赖、编译日志、完整源快照、构建 PDF 及逐页预览的路径/版本/哈希/发布状态，留存修订证据。

## 新增：数据图形的标准来源门槛

**凡涉及误差分布、方法比较、置信区间、时序误差、CDF/ECDF、Bland–Altman、残差、箱线/雨云、混淆矩阵、校准曲线等定量图，必须先读取** [数据图形参考库](../nature-figure/references/standard-data-figure-reference-catalog.md)，按图形 ID 找到真实同行评议论文 Fig. 编号或 NIST/Matplotlib/scikit-learn 官方实例，再判断当前原始数据能否支持这种表达。`no-return` / 错峰 / 异常返回的分母和误差口径不得默默变更。有限返回条件下的固定分母误差阈值成功率曲线见 [案例规范](../nature-figure/references/error-threshold-success-case.md)。

标准流程：`科学问题和统计对象 → 权威图形实例与参考页 → 逐样本数据及独立单位 → 选择图型 → 原生源绘制 → 误差/返回口径审计 → TeX 子图与图注 → PDF/Manifest 追溯`。不允许为了“更高级”而发明没有定义或没有可靠案例的普通统计可视化形式；没有逐样本数据时只能列设计方案，不得从摘要统计生成伪 ECDF、置信区间或密度。


如无法获取真实源码/冻结数据、无法生成文件或构建被阻塞，要准确报告已完成的部分和缺项，不用示意图或虚构构建收据替代。按详细规则中的 QA 与交付门槛验收。
