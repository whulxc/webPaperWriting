# 联合技能的实际来源与阅读入口

## 随包来源

本轮协议使用用户已拥有的 Nature Writing ChatGPT 改编版 0.2.1 和 Nature Figure ChatGPT 改编版 0.2.0。维护时已从原私有插件逐文件实际读回，与本机安装缓存的 27 个技能文件逐字节 SHA-256 一致。随包版保留两者的完整工作流、模块及来源说明，删除了原文中的私人 Drive 引用、工程身份、项目数字案例，并将示例中的视觉验收状态设为待核。模块名和文件名是资源身份，具体模型和数据事实始终从当前论文工程读取。

| 资源 | 每次实际读取的稳定入口 | 来源说明 |
| --- | --- | --- |
| Nature Writing 随包版 | [完整规则](nature-writing/RULEBOOK.md) 和下表对应模块 | [原改编来源](nature-writing/references/provenance.md) |
| Nature Figure 随包版 | [完整规则](nature-figure/RULEBOOK.md) 和与图型相符的模块 | [原改编来源](nature-figure/references/provenance.md) |
| Anti-Defensive Writing | [内置完整正文](anti-defensive-writing.md) | [随包许可](anti-defensive-writing-LICENSE.md) |
| Figure Panel Provenance 随包版 | [规则入口](figure-panel-provenance/RULEBOOK.md) 和 [完整子图规范](figure-panel-provenance/figure-subpanel-provenance.md) | 源自各原项目连接插件中的作者规则，本轮仅移除私人参考身份并重定位链接 |
| Academic Phrasebank | [章节入口地图](phrasebank-sections.md)，按当前任务实际访问官方对应网页 | University of Manchester 官方网站 |

Nature 两份规则是用户已安装的独立 ChatGPT 改编技能。其来源说明保留了创作与适配边界，具体期刊要求仍需核对目标期刊当期官方指南。原文证据、修订差异、原始与随包 SHA-256 由维护项目的发布回执保存。随包目录中的 RULEBOOK.md 保存完整技能入口内容，通过资源阅读加载，避免嵌套 SKILL.md 产生重复技能发现。

## Nature Writing 按任务增量读取

每轮科研文字任务先读完整规则，再选择当前章节需要的模块。一个段落的局部修改按该段功能选模块。

| 当前任务 | 必须结合的模块 |
| --- | --- |
| 全文起草、续写涉及整体主线或结构调整 | [科学主线](nature-writing/references/storycraft.md)、[从主线到图表与段落](nature-writing/references/top-down-figure-first.md)、[证据链](nature-writing/references/evidence-chain.md) |
| 摘要、引言、方法、结果、讨论或结论的起草与修改 | [章节工作法](nature-writing/references/section-playbooks.md)、[段落与句子](nature-writing/references/paragraph-sentence-blueprints.md) |
| 翻译、润色和表达衔接 | 上述章节与段落模块，加 [语言修订](nature-writing/references/language-taste.md) |
| 图注或图文对应 | [图表论证](nature-writing/references/figure-storyboard.md)、[证据链](nature-writing/references/evidence-chain.md)，并联读两项图件技能 |
| 返修与审稿意见回应 | 当前受影响章节模块、[证据链](nature-writing/references/evidence-chain.md)、[复核](nature-writing/references/review-protocol.md) |
| 作者提供范文供分析 | [范文分析](nature-writing/references/reference-paper-analysis.md)，并实际读取作者指定的范文 |
| 实际工程写入和交付 | [工程衔接](nature-writing/references/project-integration.md)，再按 paper-editor 当前项目流程执行 |

## 图件技能的两宿主读取

涉及科研绘图、改图、图表排版、图注和子图时，读取 Nature Figure 随包完整规则，再按其中路由读取 scientific-brief、data-figures、schematic-design、multi-panel-evidence、editable-production、quality-assurance 等适用模块。定量图的标准图型来源与数据条件见 [数据图形参考](nature-figure/references/standard-data-figure-reference-catalog.md)。有限返回的统计处理示例见 [通用阈值曲线案例](nature-figure/references/error-threshold-success-case.md)，实际分母与失败定义由当前工程确认。

Chat 在当前项目连接技能包中查找真实存在的 sibling 技能 figure-panel-provenance，读取其入口以及入口指向的完整子图规范。使用当前包内的路径解析相对引用。该入口未提供时，直接读取本页列出的随包 Figure Panel Provenance 两份完整文件。独立插件中的历史版式案例仅在当前作者明确采用且实际可读时使用。

Codex 先按当前会话真实技能目录定位 figure-panel-provenance。Windows 原生宿主可以读取当前已安装插件下的实际入口，WSL 宿主可以通过现有挂载读取同一原件。确认入口及其引用均可读后才采用其版本。当前环境缺少独立发现入口时，使用 paper-editor 随包版，按相对路径读取两份完整规则。该回退使 WSL 和新安装的 Codex 也能使用子图溯源规则。

## 读取状态与执行记录

本页记录维护时的来源核验。执行写作的那一轮仍需打开实际规则文件和对应网页，记录实际读取的资源、版本、章节及缺项。读取文件内容后才能记为已读。仅看到名称、描述或文件列表时，状态写为已发现或待读。

若技能入口或适用模块无法读取，报告具体资源和缺项，说明对当前工作的影响。官方 Phrasebank 网页无法读取时，可报告已完成的项目材料核对和其他技能读取，保留该网页为待读。可独立完成的已授权步骤照常推进，依赖缺失来源的审校在资料恢复后补做。任何返回结果都以实际已读材料和实际完成的编辑、构建及交付状态为准。
