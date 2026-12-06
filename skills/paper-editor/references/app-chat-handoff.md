# 在 Codex App 把问题交给普通 ChatGPT

用户说“让本项目已有 Chat 分析刚讨论的问题，把结论带回来”，Codex 负责整理背景、定位目标、发送、等候和回传。用户说“给指定 Chat 发一个 hi”，就只发送原文 `hi`。当前用户的具体委托是本轮发送授权。仅查历史、登记常用目标或收到另一个任务的建议时，沿各自原操作执行。

## 找准已有 Chat

1. 用本项目配对信息确认科研根、写作根、`project_id` 和连接名。优先采用用户本次给的真实会话链接或编号，或核对其明确指定的常用目标。用户只给标题时，在 `list_threads(mode="history", source="chatgpt", archived=false)` 按需沿 `nextCursor` 查活动目录，候选须为 `kind="chatgpt"`。
2. 当用户给出分区，或当前项目已有明确对应的分区，读取 `list_threads(mode="recent")` 返回的 `sections[].name`、`sectionId` 与 `itemKeys`。将 `chatgpt:conversation:<编号>` 与活动目录按真实编号相交，再核对原始标题。同名时优先选范围内唯一相符的一条。侧栏分区和 ChatGPT 云端项目分别核对，`projectId=null` 的会话也可能在自定义分区里。
3. 用 `read_thread` 核对目标。涉及工程资料时，从已登记身份或必要的近期正文确认工程与连接。候选仍有歧义时，只向用户给出需要区分的分区或会话链接。已登记目标被归档时说明其状态，向新目标发送或修改常用登记沿用户本次指定执行。多个账号、同名标题或最近活动时间都需要实际编号佐证。

## 发送与回读

- 对“发这句话”的委托保留大小写和正文，在本地记录发送前的用户消息和回复编号，不把核对标记加进原话。对科研审查，把讨论背景、具体分歧、本项目连接、材料相对路径和期望答复整理成一段。请 Chat 按工程身份实际读取相关文件，文献从本项目 `project_literature` 或 HANDOFF 进入当前知识卡，必要时核原页。默认审查使用只读范围，请它给出结论、出处和最缺的证据。
- 使用 `send_message_to_thread(threadId=<核过的普通Chat编号>, prompt=<本轮正文>)` **发送一次**。普通 Chat 沿用原有会话设置。接口返回编号时记为“已提交”。
- 在同一编号上用 `read_thread` 回读。发送后新出现、内容与本轮正文相符的 `userMessage` 表示“已送达”。同一 `turn.id` 下出现有正文的 `agentMessage`，且本轮完成，才报告“已回复”。有并行消息时核对具体轮次。上一轮的回复、`idle` 状态、目录更新时间都不能单独证明本轮已回复。
- 目录与正文可能先后刷新。短间隔等候并逐步拉长，再核同一会话。发送接口超时、暂时只见旧记录或相同正文有多个候选时，保留原收件编号、发送前位置和已确认状态，恢复时从该处继续回读，避免重复投递。普通 Chat 使用 `read_thread`，`wait_threads` 适用于 Codex 任务。长答复按工具实际支持的长度与游标读取，仍有截断时标明可读范围。
- 问候直接带回对方原话。科研任务带回结论、证据位置和待补材料，同时给原始标题及 `https://chatgpt.com/c/<已核编号>`。长报告依用户任务放入本项目既有审查目录。Chat 声称能读工程时，核对它返回的项目、文件位置和实际摘录。

## 新建普通 Chat

用户说“开个 Chat 帮我分析刚讨论的问题”时，默认直接给一个可点击的开场链接。Codex 负责整理问题、定位新对话、发送任务并带回答复。用户给了新会话的准确链接时，直接核对那个编号。

1. 记下本轮开始时间与当前账号近期活动会话，保留本次委托。在已安装的技能目录运行一次[开场链接工具](../scripts/chat_opener.py)，在当前 Codex 消息中展示返回的 `url`，保留同一次生成的 `opening_text`。链接只包含随机中性问候。用户用当前 ChatGPT 账号点开，如页面只预填则点一次发送。科研问题、路径和项目连接留在 Codex，等待确认收件会话。[官方搜索扩展](https://chromewebstore.google.com/detail/chatgpt-search/ejcfepkfckglbgocfkanmcdngdijcgld)
2. 给出链接后在本轮等待并按间隔回读活动目录。只查创建时间符合的新增 `kind="chatgpt"` 会话，核对真实首条 `userMessage` 全文等于 `opening_text`，唯一匹配才采用其编号。对话可能自动取一个通用标题。历史尚未刷新或用户回来说“已点开”时，继续找同一个开场。已有待核开场时复用同一链接，避免重复创建或投递。仅在同一开场确实命中多个编号时，请用户指明目标。
3. 确认新编号后，由 Codex 整理并发送用户本轮委托。只做工程可读性验证时，请该 Chat 从本项目连接返回文件相对路径、首个标题和文件修订或大小，再与本机核对。科研分析直接在一条任务里带上读工程要求。按上文回读同轮回复和证据。用户要求通过后放入分区时，按实际 `sectionId` 调用 `move_thread_to_sidebar_section(source="chatgpt", threadId=<编号>, sectionId=<分区编号>)`，再检查分区成员。

用户要求只用已登录的桌面 App 时，在 Chat 模式新建可保留历史的普通对话并发送同一中性开场。Windows 桌面默认可用 `Alt+1` 切到 Chat，再用 `Ctrl+N` 新建。当前原生 `create_thread` 和 `fork_thread` 面向 Codex 任务。[官方桌面快捷键](https://learn.chatgpt.com/docs/app/commands)

工具返回 `blocked by policy` 时向用户说明被拦的具体动作及工具给出的原因。启用交互式自动审核且原生命令菜单的 `/approve` 确有该条拒绝记录时，只有用户能选中原动作授权重试一次，重试仍会被审核。`approval_policy=never` 不产生交互审批，工作流没有调整全局权限的步骤。[官方自动审核说明](https://learn.chatgpt.com/docs/sandboxing/auto-review)

## 按工程保存常用目标

用户明确选择常用目标后，使用 `paper-project chat-target --paper-root <绝对写作根> --thread-id <真实Chat编号> --title <原始标题>`。读取现有目标只传 `--paper-root`，替换时附 `--expected-thread-id <现有编号>`，解绑用 `--clear --expected-thread-id <现有编号>`。旧项目按已有绑定补传 `--connection-config`。本地登记只存本项目路由，登录由 App 管理。每次按当轮委托核对活动目标与范围。

## Chat 分析需要服务器材料

Chat 判断当前导出不足时，沿 [服务器分析交接](server-analysis-handoff.md)读取本项目固定方法并写入共同工单。当前 Codex 按已有授权继续处理，收回图件和来源后交同一 Chat 分析，并读回这一轮答复。以工单、真实作业和实际结果确认各步状态。

## 长链科研的指定阶段审查

接续长链科研时，沿[Drive 长链接续](longchain-drive-handoff.md)核当前完整协议、主审与后继 Chat、本轮授权和阶段问题。实际投递经许可的匿名图件与证据，核原轮次答复后归档接受状态。后继 Chat 先读共同入口，接口缺项时保留待审记录。
