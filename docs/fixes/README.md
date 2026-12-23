# POC 缺陷修复清单

基于 POC 回归验证阶段（`统一智能运维平台建设方案/03_概念验证/`）记录的缺陷，本分支按
「可复现 bug + 上游 bug issue」口径修复，每项修复独立提交并附回归测试。

## 修复总览

| 编号 | 缺陷 | 现象 | 根因 | 修复 | 提交 |
|------|------|------|------|------|------|
| P2-3 | CMDB 审计镜像 outcome 恒为空 | `ChangeRecordMirrorOutbox` 落库后操作日志 `outcome` 为空串，审计记录无法区分成功/失败 | `_build_mirror_payload()` 未返回 `outcome` 键，下游 `_operation_log_from_payload` 读取 `item.get("outcome") or ""` 后归一化为空串 | 镜像路径只承载已完成的管理类变更，显式写入 `outcome="success"` | `bd4e7df15` |
| P1-5 | 创建用户缺省字段导致 500 | `POST /api/system_mgmt/user/create/` 只传 username/email/groups/roles 时返回 500 | `create_user` 直接下标取 `kwargs["lastName"]` / `kwargs["locale"]` / `kwargs["timezone"]`，缺键即 `KeyError` | 三字段改为 `kwargs.get()` 并给默认值（与 `import_users` 一致：`lastName` 回落 username、`locale=zh-Hans`、`timezone=Asia/Shanghai`） | `394dc72d4` |
| P1-8 | 登录 domain 不匹配无排障线索 | 同名但 domain 不同的账号被判为不存在，服务端无日志，排查困难 | 登录固定按 `domain='domain.com'` 查询，查不到直接返回通用提示 | 查不到用户时探测同名不同 domain 账号并记录 WARNING 日志；客户端提示保持通用，不暴露账号是否存在 | `9a7add214` |
| #4201 | Celery 默认 broker 指向不存在的 rabbitmq.lite | 漏配 `CELERY_BROKER_URL` 时静默尝试连接 `amqp://admin:password@rabbitmq.lite/`，任务投递超时难定位 | 默认值硬编码了 rabbitmq 地址，而实际部署栈（docker compose）使用 Redis | 默认值改为空串，漏配在启动阶段明确失败 | `3b6bc5e4d` |
| #7493 | 阈值告警自动恢复事件沿用触发值 | `process_matched_count` 告警触发后回落恢复，恢复事件 `MonitorEvent.value` 仍是触发值（如触发 9、恢复 8 却记 9） | `scanner._process_threshold_alerts` 已取得本轮正常样本 `info_events` 但未传入 `recover_threshold_alerts()`；`record_lifecycle_events` 写事件时 `value` 固定取 `alert.value` | 见下 | `a1b541f0a` |
| P1-6 | `start_pilot` 空 workflow 500 | 新建 bot 默认 `web_json={}`，`start_pilot` 调 `create_celery_task` 时直接 `work_data["nodes"]` → `KeyError('nodes')` | `create_celery_task` 对 `work_data` 直接下标取 `nodes`，未处理空 dict/None | 改为 `(work_data or {}).get("nodes") or []` 并过滤非 dict 节点 | 见本分支提交 |
| P2-11 | CMDB 操作 last_error 笼统包装 | 必填校验失败被记为「CMDB 图操作失败」，误导排障 | `_safe_error` 固定返回类名 + 固定文案，丢弃原始异常消息 | 透传原始异常消息（保留类名），敏感词脱敏为 `[REDACTED]`，超 500 字符截断；补 4 条回归测试 | `cfbc883d6` |
| P2-17 | 密码哈希长度不统一（78 vs 88） | 手动 `PBKDF2PasswordHasher().encode()` 与 `make_password()` 产物长度不同 | 缺陷记录称手动产物「无法通过校验」，实测两者均可校验，差异只在盐长度；真实风险是绕过统一入口 | 新增约定文档 `PASSWORD-HASH-CONVENTION-20261221.md` + 3 条回归测试（含静态禁令）；全部入口统一用 `make_password` | `2fbff3f51` |
| P2-9 | 备份清单记录不存在的 `cmdb_alert` | 备份集 counts 记录 `cmdb_alert|16`，源库无此表 | 清单生成逻辑不准确（疑似硬编码/中间态表名） | 新增 `tools/backup_manifest.sh`，按 information_schema 实际表名逐表计数，去除假记录；补 2 条回归测试 | `dcf7bb5af` |
| P2-12 | 必填校验返回 500 而非 400 | 字段缺失时返回 500，客户端无法区分输入错误与服务端故障 | `check_required_attr` 抛 `BaseAppException`（STATUS_CODE=500） | 改为抛 `ValidationAppException`（400），falkordb/neo4j 两实现同步；新增 2 条回归测试 | `d6243da7c` |
| P3-2 | 虚拟组织 hasAuth=true 但 role_ids=[] | 组织树节点 hasAuth 语义被误读为「有权限」 | `hasAuth` 实为「用户归属」；缺「是否有角色」字段 | 新增 `hasRole` 字段（`bool(role_ids)`），保留 hasAuth 原语义；补回归测试 | `46e0a7d0` |
| P2-10 | 备份手工触发、无异地副本 | 备份无定时，RPO 不可控；备份与库同机 | 无备份编排脚本与调度 | 新增 `tools/backup_run.sh`（导出/校验/清单/sha256/异地/保留）+ 调度文档；部署侧 cron/systemd 承载 | `92e7e27bb` |
| P2-18 | token usage 统计链路不一致 | Agent 层日志报 `missing_usage_calls=2`，`skillrequestlog` 却记 `total_tokens=2723` | Agent 层只累加 reported 调用、未上报记 0；skillrequestlog 只写 OpenAI 信封，无 `llm_call_count`/`usage_calls`/`missing_usage_calls`，且流式路径不记 usage | 新增 `summarize_usage_calls` 统一归一化；三条日志写入点同源写入调用明细；流式路径接入 accumulator；补 6 条回归测试 | `90bb42ae0` |
| P1-9 | 大工具结果中断流程、无清理机制 | `/large_tool_results/<id>` 转存后模型需多轮 `read_file` 才拿到关键行；`/tmp/opspilot-run-*` 仅靠 `PythonSandbox.close()` 清理，异常退出会残留 | 转存消息只带头尾 5 行预览；无残留目录 TTL/容量清理 | 新增 `LargeResultPagingMiddleware`（模型请求阶段自动附首页 1..N 行 + 下一页 offset/grep 指引，不改 state）；新增 `workspace_gc`（TTL 6h / 容量 512MiB 清理 `opspilot-run-*`，跳过活动工作区）；补 8 条回归测试 | `6c8a19770` |
| P1-10 | 助手响应 130 秒 | plan_step 106s、planning 23s，无法区分模型慢还是工具慢 | 阶段耗时日志 `plan_step`/`planned_summary`/`planned_run` 未记录模型调用耗时 | `TokenUsageAccumulator` 增加 `model_call_ms`，`TokenUsageTrackingMiddleware` 计时；三处 `deepagent_stage_timing` 补 `model_call_ms`；补 2 条回归测试 | `6c8a19770` |
| #7428 | Stargazer 采集中断、CPU 满核 | 健康检查与 SCP/VMware/OceanStor 采集接口持续超时，主线程占满一个 CPU 核，但容器显示运行正常 | `nats-py` 2.10.0 的 `Client._read_loop` 仅在 `is_connected` 为真时才检查 `at_eof()`；CONNECTING 状态下检查被跳过，`read()` 立即返回空 bytes 形成不让出事件循环的忙等 | 依赖升级为 `nats-py==2.12.0`（无条件检查 `at_eof()`），同步更新 `uv.lock` | `00b82ad94` |

## 各修复说明

### #7493 阈值告警自动恢复事件记录当轮实际值

- `recover_threshold_alerts(info_events=None)` 接收本轮正常样本。
- 新增 `_recovery_values_by_alert_id()`：按完整 `metric_instance_id` 把当轮样本值关联到待恢复告警
  （同轮多实例各取各的值；`value=0` 不丢弃；无样本的告警回退到告警原值）。
- `record_lifecycle_events(..., values_by_alert_id=None)` 支持按告警覆盖事件值；
  `MonitorAlert.value`（最高告警值）与 `MonitorAlert.content`（告警标题）保持触发历史不变。

验收对应：

- [x] `MonitorEvent.value` 与事件页记录恢复时实际计数值
- [x] 恢复样本为 0 时保留 0
- [x] 同轮恢复多个指标实例时各自记录当轮值
- [x] 告警标题与最高告警值保留触发历史

新增回归测试（`server/apps/monitor/tests/test_policy_scan_alert_detector.py`）：

- `test_recovered_event_uses_current_info_sample_value`
- `test_recovered_event_keeps_zero_sample_value`
- `test_recovered_events_use_each_metric_instance_value`
- `test_recovered_event_falls_back_to_alert_value_without_info_sample`

## 原判定不成立项（未改代码）

| 编号 | 原判定 | 复核结论 |
|------|--------|----------|
| P2-13 | `content_hash` 全空是缺陷 | 上游 `apps/cmdb/tests/test_instance_audit_log_write.py` 断言真实变更记录 `content_hash` 为空、仅核实记录有值，属设计语义（核实记录去重标识），非缺陷 |
| P2-15 | ShowField 为空导致实例创建不可用 | 正确 payload 为 `{"model_id": ..., "instance_info": {...}}`，空 ShowField 仍返回 200，非缺陷 |
| P2-14 | RBAC 无 API | API 存在，参数为 `group_ids` + `role_id`，原判定为参数名误判 |
| P2-6 | NATS 无容量上限 | 实际三层上限（`max_bytes` / `max_age` / `max_file_store`），仅 DLQ 流 `max_bytes=-1`，已补齐 |

## 上游 issue 处理状态

| Issue | 标题 | 状态 | 说明 |
|-------|------|------|------|
| #4201 | Celery broker 默认地址 | 已修复 | 见 `3b6bc5e4d` |
| #7493 | 阈值告警自动恢复事件沿用触发值 | 已修复 | 见 `a1b541f0a` |
| #7422 | 指标视图取消筛选未恢复全量 | 上游已修复 | 上游提交 `66875cdb5` 已修复，无需重复 |
| #7424 | OceanBase 多节点缺节点标签 | 已核实已修复 | `agents/stargazer/common/monitor_plugins/oceanbase/api.py` 的 `extra_dims()` 已带 `svr_ip` / `svr_port` |
| #7427 | 登录固定有效期不续期 | 已核实已修复 | 上游提交 `50e5fbcf3` 已落地控制台空闲超时 + `/core/api/login_session_heartbeat/` 心跳续期 |
| #7428 | NATS 客户端 EOF 空读阻塞事件循环 | 已修复 | `agents/stargazer` 依赖升级 `nats-py==2.12.0`（2.12.0 起 `_read_loop` 无条件检查 `at_eof()`），见 `00b82ad94` |
| #7426 | 删除自动发现实例后被重新创建 | 需复现 | 未在源码中定位到根因，待 POC 环境复测 |
| #7425 | Hardware Server asset.ip 历史补全 | 需数据验证 | 历史迁移路径需带真实 IPMI 配置数据验证 |
| #7423 | 平台基础信息注册及同模块数据权限 | 需复测 | 属权限模型改造，范围较大 |
| #7421 | 自定义菜单边界性缺陷 | 需产品定义 | 涉及菜单权限模型与默认落地页降级，超出「可复现 bug」口径 |
| #7316 | Sidecar 并发请求耗尽 PG 连接 | 需压测 | 属连接池/并发优化 |
| #7494 | 作业执行记录按入口返回 | 需产品定义 | 属交互体验/前端路由设计 |

## 验证方式

- 本地单测（SQLite + 假 MinIO，脚本 `tools/run_server_tests.sh`）：
  - `apps/cmdb/tests/test_change_record_mirror_service.py`（含新增 2 用例）
  - `apps/system_mgmt/tests/test_create_user_password_3466.py`（含新增 1 用例）
  - `apps/monitor/tests/test_policy_scan_alert_detector.py`（含新增 4 用例）
  - 相关回归：`test_alert_lifecycle_events.py`、`test_policy_multi_scan.py`、`test_policy_scan_scanner.py`、`test_login_idle_session_*.py`
- 结果：93 passed。

## 部署说明

见仓库根目录 `docs/fixes/DEPLOY.md`。

## 知识库同步（Obsidian）

- 项目总览与 SSoT 规则：`docs/fixes/GITHUB-PROJECT.md`（本仓库为唯一权威源）。
- Obsidian 镜像：`10_Project/统一智能运维平台建设方案/03_概念验证/BK-Lite-POC-GitHub仓库文档.md`（只作引用层，冲突以仓库为准）。
- 验证证据与用例矩阵仍以 Obsidian `03_概念验证/` 为准，不在本 README 复制。
- 相关 Obsidian 笔记：`00_项目导航与AI阅读指南`、`POC状态与证据索引`、`POC阶段验收与剩余验证矩阵-2026-12-11`、`POC有条件收口结论-2026-12-14`。
