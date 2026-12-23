# 验收契约：需求派发台

来源：用户原话「开发一个需求统计和派发助手」与已确认蓝图（目标、输入、方式、交付、使用过程、体验、边界、验收项）。

## 主流程

1. **登记需求**：表单提交单条需求（标题必填；来源、类别、优先级、预估工时可选，默认其他/P2/0 小时），落库为「待派发」，返回编号 REQ-xxxx 并写入一条「登记」动态。
2. **导入清单**：上传或粘贴 TXT/MD（每行一条）、CSV（表头至少含「标题」，支持中文/英文别名）、JSON（数组或 `items` 数组）；合法行入库，非法行逐行返回行号与原因，部分成功不丢数据。
3. **统计数据**：实时聚合总数、四态分布、优先级分布、类别分布、待派发/进行中/已完成数、完成率、预估工时、成员负载（容量、在办、已完成、剩余）与近 7 天新增/完成趋势。
4. **团队成员**：添加成员（姓名唯一、专长、每周可承接量 1–20 默认 5），查看负载；成员有在办需求时不可移除。
5. **智能分析派发**：页面主操作启动宿主 Pilot Agent；Agent 用工具读取待派发需求、成员负载与统计，推理每条需求的优先级、负责人与理由，调用 `save_dispatch_plan` 保存为「待确认」方案；保存方案不改变任何需求。
6. **采纳派发**：用户逐条或全部采纳方案，需求变为「已派发」，负责人、建议优先级、派发理由与派发时间落库并写动态；重复采纳幂等。
7. **直接派发/改派**：对待派发需求派发负责人变为已派发；对已派发/处理中需求改派变为已派发并写「改派」动态；已完成需求拒绝改派。
8. **状态推进**：待派发 → 已派发 → 处理中 → 已完成；进入处理中/完成时写动态与完成时间；同状态重复调用幂等。
9. **页面与对话同源**：Dock 对话里的工具写操作与页面 REST 共用同一个 SQLite 存储；宿主递增 `dataRevision` 或切回页面时重新读取，页面显示变化。

## 异常情况

| 场景 | 预期行为 |
| --- | --- |
| 标题空白/全空格、超 200 字 | 400/422，中文原因，不落库；前端在字段下方提示并保留输入 |
| 类别/优先级非法、预估工时非数字或超出 0–200 | 422（REST）或 400，提示合法取值 |
| 导入内容为空、CSV 缺「标题」表头、JSON 解析失败或不是数组 | 400，中文原因 |
| 导入部分行非法（空标题、非法类别/优先级/工时） | 200，合法行入库，`failed` 逐行给 row 与 message |
| 添加重名成员 | 409，提示已存在同名成员 |
| 删除仍有已派发/处理中需求的成员 | 409，提示在办数量 |
| 派发给不存在的需求或成员 | 404 |
| 改派已完成需求 | 409 |
| 待派发需求直接进入处理中 | 409，提示先派发 |
| 已派发需求直接完成 | 409，提示先进入处理中 |
| 已完成需求再变更状态 | 409 |
| 同状态重复推进 / 同负责人重复派发 | 幂等成功，不重复写动态 |
| 保存方案引用不存在需求或成员 | 404，整批回滚 |
| 保存方案引用非待派发需求 | 409，整批回滚 |
| 保存方案同需求重复 | 400，整批回滚 |
| 采纳不存在的方案 | 404 |
| 采纳时指定条目不在方案中 | 400 |
| 采纳时需求已被他人派发/改状态，或成员已被移除 | 该条标记「已跳过」并给出原因，其余条目照常采纳 |
| 采纳已被新方案替代的旧方案 | 409，提示使用最新方案 |
| 页面读取 /stats、/requirements 等失败 | 错误条说明 + 重试按钮，已有内容不丢 |
| 智能分析失败、被取消或未产出新方案 | 保留原有需求与方案，提示失败可重试，并重新读取最新方案核对 |
| `isPreview` 为 true | 只渲染界面骨架/空态，不请求业务数据、不执行副作用 |

## 验收项与测试/检查映射

| 验收 id | 对应测试 / 检查 |
| --- | --- |
| ingest_batch | `check_add_requirements`；tests：`test_create_defaults`、`test_blank_title_rejected` |
| list_filter | `check_list_requirements`；tests：`test_list_filters_and_keyword` |
| stats_overview | `check_requirement_stats`；tests：`test_stats_distribution_and_workload` |
| member_add | `check_add_team_member`；tests：`test_member_add_duplicate` |
| member_roster | `check_list_team_members`；tests：`test_member_workload_and_delete_guard` |
| plan_save | `check_save_dispatch_plan`；tests：`test_save_plan_validations` |
| plan_apply | `check_apply_dispatch_plan`；tests：`test_apply_plan_idempotent_and_skip` |
| direct_dispatch | `check_dispatch_requirement`；tests：`test_dispatch_reassign_and_completed_guard` |
| status_flow | `check_update_requirement_status`；tests：`test_status_transitions` |
| import_route | tests：`test_import_txt_route`、`test_import_csv_partial_route`、`test_import_json_route`、`test_import_rejects_bad_files` |
| ai_analysis | render_partner_preview 智能分析场景 + Pilot 回执 + 方案落地核对 |
| ui_states | render_partner_preview：pageHealth、coverage、layout/interaction findings、宽/窄/深色截图 |
