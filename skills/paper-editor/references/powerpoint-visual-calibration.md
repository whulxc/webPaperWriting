# PowerPoint 原生科研绘图与视觉校准

## 默认入口与作者母版

已有原生可编辑 PPTX 的科研框架图、系统架构图和方法示意图，默认从该文件做逐元素校准。定向读取当前项目、作者确认的设计母版、目标幻灯片和上轮候选。母版图片承担视觉对照角色，其来源、尺寸、裁切区域和 SHA-256 随任务记录。图中科学关系、指标与数据仍从项目证据取得。

沿当前连接调用 `paper_capabilities`，核对 `paper_pptx_edit` 的 `windows_render` 动作状态。配置可用、Windows COM 实际执行、作者视觉接受分别保留回执。真实 PowerPoint 渲染需要活动 Windows 用户桌面、Microsoft PowerPoint、可用 COM Automation 及已配置的工具链入口。缺少其中一项时定位实际失败，继续完成独立的对象检查或编辑准备。

## 当前打开稿与未保存修改

已有 PowerPoint 正在打开本稿时，核对 Presentation.FullName、实际页数及 Saved 状态，再决定本轮基线。用户要求基于当前打开稿接续且存在未保存编辑时，经已授权的原生应用用 SaveCopyAs 另存工作副本，记录来源和副本 SHA。工具未提供读取活动实例或安全另存能力时，明确缺项，请用户保存这一稿后继续。不要仅根据锁文件推断未保存内容。

每轮在新候选上编辑，保留 SmartArt、嵌入对象、原生组和连线身份。使用 python-pptx 等工具前核其是否完整保留本文件相关对象，无法保真的对象沿原生应用处理。PowerPoint 最终保存后重新读取字节 SHA、对象树及导出件，将最终保存回执与视觉检查绑定。中间 candidate 的哈希只能标记其当时文件。

## 读取对象并选择局部修改

先用 `paper_pptx_inspect(project_id, pptx_path, offset, limit)` 分页读取原生对象。记录 PPTX SHA、幻灯片号、对象 ID、名称及嵌套组关系。幻灯片从 1 开始编号，对象 ID 的身份范围包含其所属幻灯片。组内对象的局部坐标须结合组变换解释，修改后同时核对对象和组的几何。顺序索引与展示名称可用于查找，持续编辑以本轮检查返回的稳定身份为准。

`paper_pptx_edit` 的现有 `program.operations` 执行局部 OOXML 操作，`commands` 可用于当前版本已支持的语义操作。根据对象树精确定位变换、文字属性、填充、透明度、渐变节点、自由路径和连接线端点。保留相关对象 ID、嵌套关系及连接关系；修改范围覆盖本轮选定的属性。每轮以 `expected_revision` 绑定输入 PPTX SHA。

## 渲染、对照和下一轮

1. **取数并编辑。** `input_paths` 包含本轮 PPTX 和设计参照图；两者均属于当前项目允许输入。编辑通过现有工具提交，结果写入新构建。
2. **调用真实 PowerPoint。** 通过 `program.render` 指定幻灯片及 PNG 宽度。PowerPoint 实际打开候选、执行原生保存并导出 PNG/PDF。读回真实进程、COM、保存与导出回执。PDF 保留 PowerPoint 可导出的矢量对象，图中原有栅格资产按其实际类型留存。
3. **按相同画布比较。** 核对参照与渲染尺寸，查看叠加、绝对像素差、放大差异及局部并排图。裁切和等比例缩放必须显式给出并记录变换链。比较使用两个图像的像素坐标，允许在最终画布上指定 ROI。
4. **实际看图。** 通过当前连接支持的构建图像入口或项目既有 Drive 交付查看图片。工具成功、文件存在、SSIM 数值和作者视觉接受各有独立含义。SSIM 辅助识别位置、字体、比例、颜色和间距差异，局部图用于检查小文字与线端。
5. **另存候选再检查。** 用 `paper_build_artifact(action="copy_to_candidate")` 将该构建的 `deck.pptx` 复制到新的 `figures/candidates/<revision>/...`，读回新 SHA 和对象树。基于这版再做下一轮局部修改与真实渲染。每轮保留输入版本、操作、输出指纹、比较图及作者反馈。

已有幻灯片中禁止用一张整页位图覆盖或替换原生对象。禁止以重新生成整张幻灯片代替已请求的局部对象编辑。作者确认视觉母版后的细调继续沿同一对象树。

## 原工具上的请求形状

以下为请求模板，文件路径、幻灯片、区域和指纹取自本次实际检查。对于 `action="export"`，`program` 可仅有 `render`；编辑时可同时提供 `operations`。命令字段、允许输入和资源范围以实际服务 Schema 为准。

```json
{
  "project_id": "<actual_project_id>",
  "request_id": "<unique_request_id>",
  "action": "export",
  "pptx_path": "figures/candidates/rev01/architecture.pptx",
  "expected_revision": "<PPTX_SHA256>",
  "input_paths": [
    "figures/candidates/rev01/architecture.pptx",
    "figures/reference/approved.png"
  ],
  "program": {
    "render": {
      "slides": [1],
      "width_px": 1536,
      "comparison": {
        "reference_path": "figures/reference/approved.png",
        "reference_sha256": "<REFERENCE_SHA256>",
        "slide": 1,
        "alignment": {},
        "regions": [
          {"name": "module_label", "box": [120, 80, 240, 160]}
        ],
        "overlay_alpha": 0.5,
        "difference_gain": 4.0
      }
    }
  }
}
```

`alignment={}` 要求同尺寸。需要裁边时用 `reference_crop`、`render_crop`，每项为 `[x,y,width,height]` 整数像素。显式 `resize_render=true` 允许将渲染图等比例调整到参照尺寸，舍入容差最多一个像素。默认保留布局偏差，完整记录实际变换。ROI 的 `box` 使用最终对齐画布上的 `[x,y,width,height]`。

## 指标与回执

SSIM 使用 BT.601 亮度、11×11 Gaussian 窗、σ=1.5、总体协方差、数据范围 255、K1=0.01、K2=0.03，仅平均完整有效窗口。宽或高不足 11 像素的区域保留其他误差指标，并记录 SSIM 不可计算原因。图像按 EXIF 方向归正，透明度在白底合成，ICC 配置记录指纹。全图和 ROI 同时报 RGB MAE、RMSE、最大通道差与变化像素比例。

交付保留原生 PPTX、对象清单、局部修改记录、PowerPoint 保存及按页渲染回执、PNG/PDF、全图和局部对照、指标定义、输入输出 SHA-256 与候选历史。图件完成还需按最终稿件尺寸检查标签、箭头、组内间距与字体。详细面板和论文构建溯源沿 [Figure Panel Provenance](figure-panel-provenance/figure-subpanel-provenance.md) 执行。

## 完整对象与数学操作

使用 `paper_pptx_inspect` 返回的稳定 slide ID、shape ID 与 ancestor IDs 共同标识对象，记录嵌套组的局部坐标与全局坐标变换。位置、宽高、旋转、字体、字重、颜色、透明度、渐变、自由矢量路径、原生曲线采样点、连接线分别限定到本轮目标。纯布局微调保持数据顶点、物理标记及公式含义；有授权的科学修正记录修改依据和受影响的数学结构。

数学内容沿实际发现的 `math_text` 局部语义操作处理。使用同一文本框中的多文本段、真实 baseline 属性、字体和可编辑 Unicode 希腊字母及组合帽号，真实 PowerPoint 渲染后检查上下标、帽号、斜体、字重和基线。DrawingML 多段数学文本如实标为“可编辑数学富文本”。只有真实的原生公式对象才标为“原生公式”。需要结构变化时使用明确支持的局部文本结构操作并执行严格 XML 校验，保留对象身份；任意 XML、外部对象或位图替换不因数学内容获得准入。

## 每轮原生验收

每轮回执包含实际 PowerPoint 版本、COM 创建结果、进程身份、打开/保存/PNG/PDF 导出/关闭结果和输入输出 SHA-256。检查原生保存后的文件，确认 slide、shape 和祖先身份仍一致。对目标以外对象比较其语义 XML、几何、文字和连接关系，再用同尺寸前后渲染检查非目标区域。允许的 PowerPoint 自身标准化与目标属性变化分别列出。共享组变换、主题或字体导致的额外影响需要修正后重验。

局部校准把目标 ROI、全图和非目标区域同时保留。SSIM、RGB MAE/RMSE、叠加、差异和放大图辅助实际看图。使用作者认可的母版判断视觉收敛，真实实验采样点和科学语义另行逐项核对。验收状态分别记录为构建成功、原生保存/导出已验证、视觉已检查、科学已检查、云端字节已核和作者已接受。
