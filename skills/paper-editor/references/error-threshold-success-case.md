# Fig.4 设计范例：有限返回条件下的误差阈值成功率曲线

**归类**：使用成熟的 *ECDF* / *non-exceedance curve* 表达，并显式纳入失败返回样本的固定分母。**它不是一种新发明的统计图型，也不等同于只在成功返回样本上计算的普通 ECDF。**

## 核心问题和标准定义

对于一组已定义的 N 个 eligible positive tests，每个样本 i 有 `returned_i` 和有返回时可计算的绝对测距误差 `abs_err_i`。对任意有限非负阈值 t：

`S(t) = (1/N) Σ_i 1[returned_i = true AND abs_err_i <= t]`。

- x：Absolute ranging-error threshold (m)；只在 t>0 时选用 log scale。
- y：Success fraction over all eligible positive samples，范围 [0,1]。
- 逐样本错峰也保留其**实际**绝对误差；`no-return` 在所有有限阈值上记为失败，不等于零误差，也不应静默删除。
- `S(t)` 是从 0 到 `#finite_returns/N` 的右连续非降阶梯函数；只有阈值覆盖了最大有限误差时，**所绘右端**才达到 `#finite_returns/N`。不应仅画到 P95 就声称末端等于返回率。
- 如果存在“错误返回但无法与真值对应”的特殊状态，需要先规定 eligible/success 规则，不能擅自按有限返回计成功。

## 数据要求

至少需要每种方法对同一冻结测试集合逐样本记录：sample_id, method, returned, abs_error_m（或 paired truth/estimate）；完整失败原因；测试集合 ID、重复独立单位、样本数、分割与权重口径。不同方法的 eligible_set 不同，不能无定义地使用同一分母。

引用者提供的 Fig.4 讨论曾提及 `N = 2500` 和 7 个方法，但本例**不把该数字当作已经从项目源文件验证**。必须在读取冻结数据和实际项目回执后填入 N、方法及返回数。若只有 RMSE/P50/P95/return-count，无法绘制此曲线，需退回获取逐样本记录。

## 可核查的参考来源

- Matplotlib 官方 `Cumulative distributions` 实例包含 ECDF 与 complementary ECDF 的图形、代码与阈值解释：https://matplotlib.org/stable/gallery/statistics/histogram_cumulative.html
- `Axes.ecdf` 文档明确指出无穷值样本保留，导致经验累积曲线有限端点不到 0/1；NaN 不是合法观测，应区分无返回与缺数据：https://matplotlib.org/stable/api/_as_gen/matplotlib.pyplot.ecdf.html
- Nature Methods/Ho 等的 Figure 1 强调将原始数据与估计效果区分；不要求把所有统计量都堆入 Fig.4：https://www.nature.com/articles/s41592-019-0470-3

## 提案的论文组织

- 论文主图：**一个有定义的固定分母阈值成功率曲线**，适用于多方法同源逐样本误差对照；主方法突出，其余用一致的可辨线型与颜色，交叉的曲线不能称全程支配。
- 独立表格：RMSE、median (P50)、P95、returned/eligible 与 no-return；对应统计口径在 caption/Methods 完整定义。
- Caption 草案（数据未核，勿写入正式论文）：*Success fraction versus absolute first-path ranging-error threshold over all eligible positive samples. Wrong-path returns contribute their measured absolute errors; no-return samples are unsuccessful at every finite threshold. Curves are computed from per-sample observations using one fixed denominator for each verified evaluation set.*
- 不增加三栏 RMSE/P50/P95 点估计主图来替代真实分布；只有逐样本记录齐全才进入作图。

## QA

验证每条曲线单调非降、y 在 [0,1]、右端与实际返回数一致（阈值已覆盖全部有限误差时），曲线 y(t) 与按阈值直接计数一致；不同方法的 x 阈值一致或可比；图例、log x 的正下界、zero error、右端最大误差和返回分母处理明确。图源、数据 hash、PNG/SVG/PDF、TeX 引用、构建与页图按 webPaperWriting 已有 Figure Manifest 规则记录。
