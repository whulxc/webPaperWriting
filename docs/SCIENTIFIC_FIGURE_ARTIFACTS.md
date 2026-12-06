# 通用科研图件与工件交付

在当前项目调用 `paper_capabilities`，读取所选连接的作用域、动作状态、配置修订和软件发行身份。构建从明确授权的项目相对路径取快照。使用 `paper_figure_build` 的 Python、SVG、TikZ、PPTX 引擎，或通过 `paper_pptx_edit` 创建可编辑原生对象。新 Python 图源从环境变量 `PAPER_INPUT_DIR` 定位输入，在 `PAPER_OUTPUT_DIR` 写出生成物。Python 依赖随该构建的运行时清单复核。保留输入数据、源码、输出清单和分面。

从 `paper_pptx_inspect` 读取幻灯片身份、对象 ID 和祖先链。使用受限 DrawingML `math_text` 编辑数学富文本，各 run 保留字体、基线及其他受支持属性。参考图先登记用途和指纹。将其作为授权构建输入，通过 `program.render` 让 Windows PowerPoint 打开、保存并导出选定页。复核 PowerPoint 实际运行回执、编辑对象、真值和选区内外像素变化，再选择下一轮的独立候选。提交作者确认时附 PPTX、矢量 PDF、高清 PNG、图源与各子图。LaTeX 使用矢量 PDF 及独立图注，在工程已有可信编译目标里复核图号和成品页。

## 精确身份的双向传输

当前项目的 `drive_desktop` 包含 Windows 目录和准确云端项目文件夹 ID。公共端点 `paper_artifact_transfer` 的每次调用附上项目、动作、相对路径与预期 SHA-256。

- `inspect` 与 `import` 接收绑定项目目录内的源相对路径与准确 `file_id`。导入时用 `destination` 指向本项目授权的新候选文件。已有候选仅在字节相同时复用。
- `export` 读取本项目候选，或用 `build_id` 和工件路径读取已完成构建的产物。指定版本目录 `version`，可给同扩展名的 `filename`。旧版本和同名异内容文件受到保护。
- 本地候选范围由项目配置决定。通常在已授权图件或审阅写域内使用字面 `candidates` 子目录。历史工程若已明确将 `execution_policy.figure_root` 登记为专用 `web_candidates` 根，直接采用该根与实际目录写域的交集，例如配置根 `figures/web_candidates` 与写域 `figures/web_candidates/working` 的交集。能力查询分别给出 `configured_candidate_directories` 与需要候选组件的作用域。普通图件根、整个审阅区和稿源目录仍遵循候选路径门禁；只读范围、路径检查与原 Office/SVG 安全验证逐次执行。单个文件写授权不会被扩展成目录写授权。已存在的 `R24.6` 等含点目录按工程根内的真实目录类型识别，并执行无链接路径检查；尚未创建的文件式写域保持保守处理。
- 收到 `pending` 时保留收据，待同步后用相同请求复核。DriveFS 返回文件 ID 后，通过 Chat 自己的 Google Drive 连接核对父目录链、文件 ID 和实际下载内容的 SHA-256，再交付云端链接。
- 旧工具 Schema 使用 `paper_pptx_edit(action="export",request_id=...,program={"desktop_transfer":{...}})`。里面只放同一动作的工件参数。项目身份和配置修订沿用外层，权限检查与新入口相同。
- 原先 `paper_copy_to_drive_desktop` 和已绑定的 PDF 兼容入口继续工作。单独选择 Publisher 的任务沿其用户授权流程处理 OAuth 状态。

新实例从 `instances/instance.template.json` 继承公共图件能力。管理者按其授权登记每个工程的编辑目录、只读资料、Drive Desktop 目录及云文件夹 ID。Windows 渲染在受控工具链和活动用户桌面可用时运行。现有显式工具上限继续生效。缺少配置或授权时由能力查询与具体动作返回可定位状态。

## 完成构建的读回

从当前项目的 `paper_build_status` 读取作业结果。新作业在发布清单中记录工件数量、文件和目录的实际写回方式以及只读保护结果。再用 `paper_build_artifact` 按清单路径读取并比较 SHA-256。重试应使用原始输入身份与配置修订。归档里出现 `ARTIFACT_TAMPERED` 时，保留该作业及原始记录，使用同一冻结输入另建候选，并分别记录两次作业身份。
