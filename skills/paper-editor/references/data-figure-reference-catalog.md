# 标准科研数据图形与误差表达参考库 v1.0

**用途**：给 Nature Figure、webPaperWriting 与各 PaperWriting 项目提供有据可查的数据图形选择规则。原始图源和本项目冻结结果优先于任何参考外观。核查日期：2026-11-16。

**基本原则**：先确定科学问题、变量、样本独立单位及缺失定义，再选择**已有统计学定义且有具体参考实例**的图形。以下来源按“同行评议论文中实际图号 / 官方统计与软件实例”分层；没有实际审读的图，不称为已审阅视觉范例。网站示例属于绘图规范参考，不代表在目标期刊中存在通用的版式强制规则。不得从屏幕截图反算精确实验数值。

## 一、常用图形选型（原理和真实案例配对）

| ID | 需要回答的问题 | 推荐标准形式 | 可核查的真实参考案例 | 关键数据 / 图形准则 | 不可替代之处及禁忌 |
| --- | --- | --- | --- | --- | --- |
| D01 | 对任意容忍误差 t，有多少样本满足要求？ | **ECDF / error-threshold success curve** | Matplotlib *Cumulative distributions*（官方 ECDF 和 ECCDF 实际图片与代码）：https://matplotlib.org/stable/gallery/statistics/histogram_cumulative.html； `Axes.ecdf` 接口 https://matplotlib.org/stable/api/_as_gen/matplotlib.pyplot.ecdf.html | 逐样本绝对误差；明确分母是有效返回数还是所有任务样本；标注阈值和单位；离散经验阶梯 | ECDF 分母可为 returned-only，也可在明确协议下包含未返回：两者结论不同。不可用均值/RMSE/P95 反推曲线。 |
| D02 | 大误差/超阈值尾部风险有多大？ | **ECCDF / CCDF / exceedance curve** | Matplotlib *Cumulative distributions*，官方 complementary=True 示例：https://matplotlib.org/stable/gallery/statistics/histogram_cumulative.html | 逐样本误差；y=Pr(E>t) 的分母/不返回政策明确；尾部用合适线性或 log-y | 不返回如果按失败计入，尾部不归零；不可把超阈值比例当作密度。 |
| D03 | P50、P90、P95 甚至 P99 的误差随分位数如何变化？ | **Percent-point / quantile curve**（分位值 vs p） | NIST *PERCENT POINT PLOT*（标准定义与示例语法）：https://www.itl.nist.gov/div898/software/dataplot/refman1/auxillar/perpoint.htm | 逐样本误差及分位数定义（不同 interpolation method 可能不同）；明确无返回是否排除；尾端不要误称不可观测为有限误差 | 与 Q–Q 不同：横轴是分位概率 p，而非另一组的分位值。 |
| D04 | 多个方法的中位数、IQR 与离群点？ | **Box-and-whisker plot** | NIST EDA *Box Plot* 样例机器能耗图：https://www.itl.nist.gov/div898/handbook/eda/section3/boxplot.htm | 原始分布；标注 whisker 定义、IQR、组别、样本量；跨组保持可比 y 轴 | 箱线图隐藏多峰，不能替代长尾 ECDF；默认箱须中位而非均值。 |
| D05 | 原始样本、密度、多峰性及总体分布？ | **Violin / raincloud (density + raw points + summary)** | Allen et al., *Raincloud plots*, Wellcome Open Research (2019/2021), DOI:10.12688/wellcomeopenres.15191.2，**Fig.1–4**（真实对照示例）：https://pmc.ncbi.nlm.nih.gov/articles/PMC6480976/ | 独立样本点、核密度设置/带宽与概括统计；小样本尽量画点 | 密度平滑会创造视觉上不存在的峰；同组多重复/强相关窗口会造成视觉误导。 |
| D06 | 误差频数/偏差方向/峰尾有什么形状？ | **Histogram / density histogram** | Matplotlib *Histograms* 官方图例（含 1D/2D 与密度）：https://matplotlib.org/stable/gallery/statistics/hist.html；Allen et al. **Fig.1C** 同页 | signed residual 要包含正负号；bin 和 density/频数必须说明；跨组统一 bin edges | histogram 受 bin 影响很大，不宜仅凭某一次分箱声称精确模态。 |
| D07 | 两组是否呈现不同的分布形状和尾部？ | **Two-sample Q–Q plot** | NIST EDA *Quantile–Quantile Plot*（实际示例和 45° 线）：https://www.itl.nist.gov/div898/handbook/eda/section3/qqplot.htm | 两组分位数对分位数，完整分布与单位；对角线仅比较相同分布 | Q–Q 不是“误差阈值成功率”，也不是 p→误差分位数曲线。 |
| D08 | 估计误差是否随真实量、预测值或 SNR 变化？ | **Signed residual vs fitted/condition scatter** | NIST *Are model residuals well-behaved?* 包含残差 vs 预测值真实示例：https://www.itl.nist.gov/div898/handbook/pri/section2/pri24.htm | signed residual，参考零线和范围；必要时分组、趋势/置信区间；横轴是实际分箱/条件 | 不能仅画绝对误差而声称识别系统性正负偏差；趋势平滑须有来源。 |
| D09 | 残差是否存在漂移、相关性、非正态或离群？ | **NIST 4-plot (run-sequence, lag, histogram, normal probability)** | NIST EDA *4-Plot*，网站附真实 2×2 实例：https://www.itl.nist.gov/div898/handbook/eda/section3/4plot.htm | residual 序列和采样顺序、滞后、频数、概率图；注明是否满足建模假设 | 是诊断图而非自动用于“主方法提升”主结论。 |
| D10 | 两种测量方法的系统偏差及一致性范围？ | **Bland–Altman mean–difference plot** | *Understanding Bland Altman analysis*, Biochem Med 2015, **Fig.6（LoA+CI）、Fig.7（百分比差）**：https://pmc.ncbi.nlm.nih.gov/articles/PMC4470095/；方法报告核查：https://pmc.ncbi.nlm.nih.gov/articles/PMC7278016/ | 对同一对象的成对连续测量；纵轴 A−B，横轴 (A+B)/2；偏差、limits of agreement 及假设 | 不是与真值比较的通用误差 CDF；不能把相关性或小均差当作“良好一致性”。 |
| D11 | 重复实验中效应量究竟改善多少？ | **Estimation plot / effect-size + CI** | Ho et al., *Moving beyond P values*, Nature Methods 16:565–566 (2019), DOI:10.1038/s41592-019-0470-3，**Fig.1**：https://www.nature.com/articles/s41592-019-0470-3 | 真实重复/配对样本及效应量定义；95% CI/重采样单位明确；推荐点+区间而非空柱 | CI 是估计不确定性，不是原始样本 SD 或 P95；不得用窗口级伪重复夸大精度。 |
| D12 | 多条件下均值/中位数及其区间随条件如何变化？ | **Point + interval / errorbar line** | Matplotlib 官方 `errorbar` 图例和实现：https://matplotlib.org/stable/plot_types/stats/errorbar_plot.html；Cumming et al. *Error bars in experimental biology* Fig/Table：https://pmc.ncbi.nlm.nih.gov/articles/PMC2064100/ | 先定义误差线是 SD/SEM/CI/percentile；明确 N、重复单位和横轴是否连续 | 不能把 STD/SEM/CI 混用，或把各组不独立数据当独立重复。 |
| D13 | 配对数据改善是否一致？ | **Paired raw points / connecting lines / paired-difference plot** | Weissgerber et al., *Beyond Bar and Line Graphs*, PLOS Biology 13:e1002128 (2015), DOI:10.1371/journal.pbio.1002128，**Fig.2（配对与原始数据展示问题）**：https://pmc.ncbi.nlm.nih.gov/articles/PMC4406565/ | 同一 participant/session/site/seed 的配对 ID；对应点连线、配对差异分布 | 不得将未配对的模型结果随意连接；配对线不是时序轨迹。 |
| D14 | 类别错误集中在什么类别之间？ | **Confusion matrix / heatmap** | scikit-learn 官方带归一化与非归一化对照的 ConfusionMatrixDisplay 示例：https://scikit-learn.org/dev/auto_examples/model_selection/plot_confusion_matrix.html | 类别顺序、真实/预测轴方向、每行分母、N 和宏/微平均口径；colorbar | 只能对同一真实样本的预测混淆作图；行归一化不可叫“每类精度”（可能是召回）。 |
| D15 | 模型概率 0.8 是否真代表约 80% 事件发生率？ | **Calibration curve / reliability diagram** | scikit-learn 官方 **Probability Calibration curves** 示例：https://scikit-learn.org/stable/auto_examples/calibration/plot_calibration_curve.html | 按预测概率分箱；x=平均预测概率，y=观测正例率；分箱样本数及 reliability 数据 | 不是分类准确率或 ROC 曲线，不应以 F1 代表概率校准。 |
| D16 | 分类阈值带来怎样的检出率/误报率权衡？ | **ROC, Precision–Recall or DET curve** | scikit-learn 官方可视化 API 及标准 Display 例子：https://scikit-learn.org/stable/visualizations.html | 评分/阈值序列、正负类定义与不平衡、分组独立单位；标明阈值或计算范围 | 曲线不能使用单一 operating point 虚构；极不平衡时优先同时核 PR 而非仅 ROC。 |
| D17 | 连续状态量在时间/空间上的误差如何累积？ | **Time-series error/residual plot**；地理轨迹为 **GT vs estimate** | NIST 4-Plot 中 **run-sequence** 样例：https://www.itl.nist.gov/div898/handbook/eda/section3/4plot.htm；Matplotlib 官方绘图库：https://matplotlib.org/stable/gallery/ | 原始/对齐时间戳或坐标，单位、重采样、误差向量与时间同步；空间 equal aspect ratio | 时间局部曲线不可冒充独立统计样本，不能以不等比例坐标夸大定位误差。 |
| D18 | 指标为少量精确值，图比表增加多少信息？ | **Table instead of plot**（必要时配结果分布图） | Weissgerber et al. *Beyond Bar and Line Graphs* **Fig.1/2** 关于相同摘要隐藏分布：https://pmc.ncbi.nlm.nih.gov/articles/PMC4406565/；Nature formatting guide：https://www.nature.com/nature/for-authors/formatting-guide | RMSE/P50/P95/返回数等精确值用表格；主图显示真实分布、配对或动态规律 | 不能用多柱、三栏摘要面板替代真正可用的误差数据分析。 |

## 二、优先级和来源质量

- `A`：同行评议论文的真实图号与说明，实际已从公开论文网页核查（如 Allen Fig.1–4、Weissgerber Fig.1/2、Ho Fig.1、Bland–Altman Fig.6/7）。
- `B`：官方统计机构或可执行绘图库**实际图示/官方代码**（如 NIST、Matplotlib、scikit-learn）。这可作为标准图形实现来源，但不是某个具体定位实验的证据。
- `C`：作者提出的科学图设计方案，只有类别和数学定义已经在 A/B 来源中被证明是成熟方法时才可列作项目候选；不能伪称已有论文证明该项目数据支持该图。
- 如果论文图号、可视图像或版权范围没有实际核查，应标注 `title/metadata only` 或 `visual not checked`，不得将它放进已核参考图册。
- 这些链接指向来源，不自动把第三方图像复制到用户的论文或插件包；有明确许可时可单独归档缩略图并保留来源和权限。

## 三、推荐的数据图选择流程

1. 写下唯一读者问题与需要支持的 claim，并登记目标实验/数据路径（如观测或模型预测、session/facility 等）。
2. 确定变量：绝对误差/有符号误差、连续/离散、配对/独立、分布/单值、时序/空间、是否含 no-return/failure/censoring。
3. 从本表选 1–2 个标准表现形式；打开每个候选的**实际来源链接和图例**，核对其轴、分母、统计单位和误差条含义与当前实验是否匹配。
4. 给出 `candidate → source id & exact figure/example → why fit → constraints → selected`，不能根据视觉新颖性改变数学统计对象。
5. 如果只有摘要指标，推荐表格而不是虚构 ECDF、雨云图或残差分布；实际绘制前必须有逐样本误差/预测数据。
6. 经 Nature Writing 确定 claim 与 Results 位置，Nature Figure 选择并制作图源，webPaperWriting/项目连接执行核对 TeX 排版、Figure Manifest 和真实 PDF 视觉审查。

## 四、拒绝和退回条件

- 不得“原创设计”一个没有数学定义、没有权威参考实例的新统计图形以满足美观；若真提出新的可视分析法，须在论文方法中说明数学定义、统计合理性和验证，不能静默当通用标准。
- 不从柱状图、截图、三点分位数或四舍五入指标反演 ECDF 或 confidence interval。
- 不把 no-return 当作 0m 误差，不删除失败样本而又宣称全体准确率；可将有限误差的 ECDF 与返回率分开，也可明确定义所有目标固定分母的 success curve。
- 不把 P95（原始误差分位数）当作 95% CI（估计值不确定性），不把 STD 当 SEM，也不把均值差当“一致性”。
- log x 不能含零或负值；单独解释零误差及阈值下界，不通过平滑假装原始 ECDF 连续。
- 按正确独立单位估计区间；2500 窗口不等于 2500 独立设施/用户。

## 五、记录模板

```yaml
chart_id: FIG04
scientific_question: 比较首径测距误差分布及未返回造成的全体成功率变化
plot_type: fixed_denominator_error_threshold_success
source_reference: D01 (Matplotlib ECDF example; adapted with explicit no-return denominator)
status: design_only
raw_data_path: null
raw_data_sha256: null
unit_of_analysis: positive_sample
intended_denominator: null  # 由实际数据确认
return_status_column: null
error_column: null
missingness_policy: no-return counts as failure for all finite thresholds
error_sign: absolute
x_axis: error tolerance, meters, log only for positive thresholds
y_axis: successful fraction of all eligible positive samples
plot_source_path: null
build_id: null
figure_manifest_path: null
reference_visual_inspected: true
statistical_review_status: pending
```

**版权说明**：本文只记录抽象分析与标准定义，链接回原始图文。不嵌入或重绘第三方研究图像为自己的实验结果。正式论文的图件来自用户实际数据及自主原生绘图源。
