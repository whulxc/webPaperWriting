# 在 Chat 查看工程服务器

项目接入 web论文写作时，Codex 会沿工程已有的私有服务器登记核对专属目录。登记后，普通 Chat 可通过同一项目连接查看这些目录、训练日志和作业状态，新会话与续聊都能沿用。

## 在本机接入

先确认连接属于当前工程，再在 Codex 使用：

```text
paper-project server-bind --connection-config <本机连接配置> --project-id <本工程>
```

命令沿用已有私有登记。首次提供或修改范围时附 `--grant <本机范围登记文件>`，字段按当前命令帮助和工程实际路径填写；解除用 `--clear`。工程交接说明记录服务器用途、可读根别名和数据许可。SSH 凭据由本机连接管理。

已登记的专属根递归可读，日常查看无需逐文件批准。共享服务器按工程范围定位。受许可原始数据、封存材料及凭据的读取遵循原有项目边界。

## 在 Chat 使用

选择该工程连接，读取 `paper_project_context.server_read` 或 `paper_capabilities` 的服务器说明。用返回的工程身份、配置修订和根别名调用现有 `paper_read_files`。

| 想看什么 | `items[].path` |
| --- | --- |
| 可用服务器根 | `@server` |
| 本工程当前作业 | `@server/jobs` |
| 某个根里的目录 | `@server/list/<root>` |
| 指定文件的修订与大小 | `@server/stat/<root>/<path>` |
| 配置、正文或统计文件 | `@server/text/<root>/<path>` |
| 最新训练日志 | `@server/tail/<root>/<path>?limit=8192` |
| 许可二进制片段 | `@server/bytes/<root>/<path>` |
| 指定作业 | `@server/job/<job_id>` |
| 有收据的历史作业 | `@server/job/<job_id>/<root>/<submission.json相对路径>` |

路径从所选根开始，目录与大文件按响应的修订和 `next_offset` 分页。按本次 `observed_at` 判断信息时效。训练 epoch 和 loss 从训练记录读取，调度状态从作业查询取得。尚无实际观测的指标标记未知。

可直接对 Chat 说：

```text
看一下本工程服务器现在的训练情况，读取相关作业与最新训练日志，告诉我当前阶段、最近指标、报错和结果路径，并附查询时间。
```

需要从原始矩阵重新计算或绘图时，按工程已登记的服务器分析方法生成许可产物。[科研工程连接](RESEARCH_PROJECT.md) · [接入说明](AI_ONBOARDING.md)
