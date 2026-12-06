# 登记本工程的 Codex 主会话

新工程接入时，Codex 可以在原私有连接中登记已经核实的 App 项目、科研目录和主会话。作者明确委托 Codex 核查或执行专项任务时，Chat 把该项委托发送给登记的主会话，按原请求读回答复。日常写作、整稿翻译和审阅由当前 Chat 通过工程工具完成。[写稿与翻译](WORKFLOW.md#在当前-chat-完成写稿和翻译)

## 一次接入

普通用户可直接对本地项目 Codex 说下面这句话。它会复用同工程已经核实的宿主与主编号，缺少登记时完成一次接入，歧义时给出一次选择。

```text
调用 web论文写作，为本工程登记已核的 Chat 连接与 Codex 主会话。复用已有同工程登记，多个候选时让我选一次，之后让我在 Chat 用自然语言委托本工程 Codex。
```

先由项目 Codex 核对官方 App 项目编号、实际科研目录和目标会话。私有登记文件沿用 `paper-studio.codex-sessions.v1`，包括本工程的 `project_id`、`app_project_id`、Windows 宿主程序与 `cwd`、私有状态目录。已经确认的主会话使用 `default_thread_id`。可选 `chat_app_id` 保存本连接的真实官方 App 编号，供受信任的目录刷新检查使用。

创建 Chat 端连接后，可从该连接实际工具的 `_meta.connector_id` 取得 `chat_app_id`。用这个编号在官方 `app/installed` 和 `app/read` 核对启用状态及三个 Codex 工具，再让原 Chat 调用 `paper_capabilities` 核对工程。旧工程若显示 `codex_tool_catalog.projects[].status=not_configured`，先按实际连接完成这项核验。补录目录编号前应保留现有桌面队列授权，并核对仍在处理的原票可以接续。

将该文件放在科研资料和论文可读目录之外。新工程正常接入可以同时登记。

```text
paper-project setup --project-root <科研根> --project-id <工程> --codex-session-grant <私有登记文件>
```

现有项目使用实际生效的连接。目录查询和自动选择都限定在登记的 App 项目和科研目录内。

```text
paper-project codex-bind --connection-config <原连接配置> --project-id <工程> --grant <私有登记文件> --discover
paper-project codex-status --connection-config <原连接配置> --project-id <工程> --probe
```

`--grant` 只登记宿主也可使用。App 暂时不可用时，保留已登记宿主和真实待核状态。离线材料清单、合成工程和未出现主会话的工程继续保持待选状态。

## 如何选定主会话

已有主会话优先保留。首次选择时，使用当前工程的实际会话目录。用户指定的完整标题或会话编号需要在该目录中匹配。唯一明确的主会话标题，或整个工程目录只有一个候选时，可以自动登记。多个候选返回一次性选择列表，按选定编号执行。

```text
paper-project codex-bind --connection-config <原连接配置> --project-id <工程> --thread-id <已核编号>
```

也可用 `--title <完整标题>` 选择工程内唯一匹配项。既有主会话忙碌时仍保留它的身份。已登记编号暂时未出现在目录时，状态会附候选，等待作者或项目 Codex 核实。

历史科研工作树的会话目录别名通过原私有登记中的 `thread_cwd_aliases` 提供。每一项关联真实会话编号、已核历史目录和同一 App 项目，按运行时验证规则使用。

## 实例切换与接续

使用项目切换配置的工程优先通过其原 `profile` 登记。它会同时更新当前实际连接和该工程的私有项目清单，切回此工程时恢复同一个主会话。

```text
paper-project codex-bind --profile <原实例profile> --project-id <当前生效工程> --grant <私有登记文件> --discover
paper-project codex-status --profile <原实例profile> --project-id <当前生效工程>
```

命令核对实例身份和当前生效工程。其他工程继续通过已有项目切换流程进入。保存过程有私有前后文件与恢复收据，主会话更换和解除均保留可复核记录。自动化脚本可带 `--expected-config-revision` 约束已读版本。

解除本工程的会话连接使用 `codex-bind --clear`，原服务器和稿件绑定继续各自维护。向已有会话发出消息仍以本轮用户委托为准。新建 Codex 会话沿用户明确指定执行。

## 忙时后台待投递与同号回读

本轮明确委托使用一个稳定的 `request_id`。已登记主会话忙碌时保留同一目标与原授权正文，按实际状态接续：

| 返回状态 | 真实含义 | Chat 的后续动作 |
| --- | --- | --- |
| `queued` | 中转在等待当前轮次结束或项目投递锁释放 | 按 `queue_reason` 说明具体原因，用同一请求号查询 |
| `waiting_for_writer` | 原请求正在等待可用的桌面投递路径 | 查看 `queue_reason`、`desktop_queue_status` 和 `owner_transport_status`，区分已观察到的写入权冲突、模型设置和队列连接状态 |
| `platform_queued` | 本机 `thread/queue/add` 已返回原消息的 `queued_submission_id`。原桌面是否接收、是否执行仍待核对 | 用原 `request_id` 调用 `paper_codex_reply`，读取本次队列与历史核对结果 |
| `submitted` 且有 `turn_id` | 已送达真实目标轮次 | 继续读取该轮实际 final；送达回执不表示科研计算已开始 |
| 历史 `blocked / THREAD_BUSY` | 旧票据因忙而阻塞，并不自动等于新排队 | 只有收到明确同号重试时，才复用该票据的原已授权正文；不生成新的请求号 |
| `delivery_uncertain` | 是否送达尚待核实 | 只查询同号请求与原轮次，不重新投递 |

`desktop_queue_reconciliation` 记录本次实际查到了什么。`visible_in_queue` 表示当前查询端仍看得到原条目。`not_visible` 表示当前查询端已读完可见队列和原请求以来的相关历史，两处都未匹配。`scan_incomplete` 表示本次读取未完成。原桌面连接不可用时，执行状态继续标为未知。只有原消息编号和正文关联到同一 `turn_id`，并从该轮读到最终回复，才能向用户转述回复原文。

会话目录的 `available` 表示读取时未发现活动轮次。`notLoaded` 表示查询程序尚未加载该会话。桌面可以在空闲时继续持有写入权。遇到这种情况，网关只尝试官方本机控制端点，并核对原工程、目标会话和已有权限。端点不可用或权限不匹配时，后台保留原请求，以较低频率再次尝试。取得 `turn_id` 后，Chat 沿同一请求号读回最终正文。

已配置登录恢复的工程会在 Windows 用户登录后自动接续确定尚未投递的签名请求。人工接续时，Chat 先查同号回执，只有 `dispatch_worker="resume_required"` 且 `next_action.tool="paper_codex_send"` 才沿原请求号、原正文和原目标恢复。进入桌面官方队列、取得轮次编号或送达情况不明后，继续查询同一票据。

队列只处理已获授权请求的暂时忙碌。网关硬失效不进入排队，保留真实错误和请求状态。原项目绑定、消息签名、权限、宿主审批与新建会话授权保持原规则。

## 桌面会话与执行权限

### 保持桌面主会话打开

原登记为只读、这次已获准使用同工程桌面权限时，工作流直接将原请求交给同一 Codex Home 的官方桌面队列。桌面打开并取消息后，沿该会话当时的权限执行。其他请求沿各自的登记配置投递。登记会话使用 `gpt-6.2-astra` 和 `max`。独立查询端未加载会话时，读到的是桌面最近持久化的模型设置；实际运行设置以目标轮次为准。网关核对目标、正文、客户端消息编号和项目授权，网络回包丢失后查询同一回执。

登记时按会话实际使用的宿主选择 `windows-app` 或 `wsl-app`。WSL 原生会话须使用所属发行版、当前 Linux 用户、区分大小写的项目路径、原 Codex Home 和已核对哈希的官方可执行文件。若同一目录有多个候选且主会话尚未确定，可先登记工程宿主，按用户明确点名的会话投递。

只允许某一张已登记原票使用该桌面权限时，在本地对原票执行下面的命令。它只登记这次许可。后台或已安装的登录恢复任务接续同一条票据。

```text
paper-project codex-authorize-desktop --connection-config <私有配置> --project-id <工程> --request-id <原请求号> --expected-config-revision <当前修订> --use-current-desktop-permissions
```

要长期允许本工程使用桌面会话已有的权限，可以在本机登记一次。主会话仍用 `main=true`，明确点名的同工程既有会话使用真实 `thread_id`。新建会话仍需用户明确要求。

```text
paper-project codex-bind --connection-config <私有配置> --project-id <工程> --expected-config-revision <当前修订> --desktop-queue use_current_desktop_profile
```

管理项目切换的实例可用原 `--profile` 替换 `--connection-config`。停用时选择 `--desktop-queue off`。每次用户明确委托都只针对本次目标。对旧票明确要求继续执行时，用同一请求号、原正文和原目标沿已登记的权限补记授权。单纯查询、服务重启和后台恢复只接续原有授权。

希望新工程也沿用该偏好的用户，可在负责项目登记的 WSL 主机运行 `paper-project codex-desktop-defaults --enable`。以后通过 `codex-bind` 或项目 setup 完成首次会话登记时，同时设置本工程桌面权限并登记登录恢复。通过 `--disable` 停用新工程默认值。已登记工程各自保存设置。

### 登录后自动接续

在 Windows 用发行包中的 `scripts/install-codex-recovery.ps1` 为已登记的工程安装当前用户登录任务。任务定期运行已安装的 WSL 命令 `paper-project codex-recover --connection-config <私有配置> --project-id <工程>`。它复核当前项目绑定、原签名和投递记录。对已送达、报送达不确定或取消绑定的请求，保留原状态。队列中没有可接续请求时会直接结束。

Windows 的正常命令会把已有 WSL 配置、私有登记路径和参数交给原 WSL 宿主。UNC 配置按其所属发行版定位。多发行版的共享盘配置可以附 `--gateway-distribution <原宿主>`。原宿主安装同版本的 `paper-project` 后即可沿用这些命令。

新工程 setup 沿原宿主预检返回可执行的接入步骤。完全使用 Windows 材料元数据时，先让项目 Codex 核实原 POSIX 连接及同一物理工程路径。

[项目接入](AI_ONBOARDING.md) · [已有 Chat 委托](APP_CHAT_ROUTING.md) · [服务器连接](SERVER_READ.md)
