# webPaperWriting 公共仓库规则

本仓库包含公开实现和合成示例。先读 README、docs/AI_ONBOARDING.md 和本次涉及的模块。软件候选版本为 `0.9.0rc6`，技能使用自己的版本。`webcodex-paper-studio` 保留为既有运行标识。

Python 实现位于 paper-studio/paper_studio，命令入口位于 management，共享写作规则位于 skills/paper-editor。MCP 工具清单由实际 contracts 生成，运行时仍以 tools/list 和项目能力为准。

保留并发修改。示例和测试使用合成材料，凭证、项目私有配置、真实论文、全文、个人提示和生成输出保留在用户选择的工程或私有状态目录。原始数据和冻结结果按项目规则保护。

改变接口、打包资源或命令入口后执行相关验证，并从实际生成包在源码目录外验收。Windows 和 macOS 客户端使用文档记录的构建机路线。构建、文件交付、Chat 展示和作者接受分别记录真实结果。

用户说安装或配置时，先识别当前科研根和稿件身份，使用 paper-project 对应子命令和实时帮助。新 Chat 读短提示、项目交接、当前版本和作者决定。全文写作按 paper-editor 中的流程，局部修改按用户指定范围推进。
