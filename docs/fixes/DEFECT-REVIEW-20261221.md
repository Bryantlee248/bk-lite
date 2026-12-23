---
id: aiops-t11-defect-review-20261221
type: 缺陷复核与排期
status: 定稿
as_of: 2026-12-21
related:
  - "[[TASKS]]"
  - "[[POC与方案设计差异评审-2026-12-21]]"
tags: [缺陷, T11, 排期, 统一智能运维平台]
---

# T11 缺陷清单逐条复核与排期（2026-12-21）

> 口径变更：本平台为团队在开源产品基础上自研，无独立产品方。原「待产品方」判定统一改为「团队自行评估 / 自行修复 / 列入后期」。
> 复核范围：T4 分诊遗留 11 项（P1-9、P1-10、P2-9、P2-10、P2-11、P2-12、P2-16、P2-17、P2-18、P3-1、P3-2）。P1-6 已修复（PR #13），不在此列。

## 一、复核总表

| 编号 | 缺陷 | 是否真实缺陷 | 团队可自行修复 | 排期 | 结论 |
|---|---|---|---|---|---|
| P1-9 | 大工具结果中断流程、无清理机制 | **是**（可用性缺陷，转存机制本身是设计） | **已修复**（12-23） | 12-23 完成 | 修复：大结果自动分页首页（LargeResultPagingMiddleware）+ 残留工作区 TTL/容量清理（workspace_gc），提交见 TASKS.md |
| P1-10 | 助手响应 130 秒 | **是**（性能问题，非单点 bug） | **部分可**（工具结果瘦身/缓存可优化，模型速度是主因） | 12-23 完成耗时拆解 | 已完成耗时拆解（plan_step/planned_summary/planned_run 补 model_call_ms）；模型侧速度另定 |
| P2-9 | 备份清单记录 `cmdb_alert` 表不存在 | **是**（清单脚本错误） | **已修复**（12-21） | 12-21 完成 | 修复：新增 tools/backup_manifest.sh 按实际表名生成，提交 dcf7bb5af |
| P2-10 | 备份手工触发无调度、无异地副本 | **是**（运维缺口，非代码 bug） | **已修复**（12-22） | 12-22 完成 | 修复：tools/backup_run.sh（导出/校验/清单/sha256/异地/保留）+ 调度文档，提交 92e7e27bb |
| P2-11 | `last_error` 笼统包装「CMDB 图操作失败」 | **是**（错误信息误导） | **已修复**（12-21） | 12-21 完成 | 修复：_safe_error 透传原始消息（脱敏+截断），提交 cfbc883d6 |
| P2-12 | 必填校验返回 500 而非 400 | **是**（状态码语义错误） | **已修复**（12-22） | 12-22 完成 | 修复：必填校验改抛 ValidationAppException（HTTP 400），提交 d6243da7c |
| P2-16 | 双用户表格式不一致、无同步 | **是**（历史设计问题） | **暂不可**（改数据模型，影响面大） | 列入后期 | 后期：数据模型统一改造，先文档化现状与禁止双写 |
| P2-17 | 密码哈希长度不统一（78 vs 88） | **部分成立**（盐长差异，均可校验通过） | **已修复**（12-21） | 12-21 完成 | 修复：约定文档 + 回归测试，提交 2fbff3f51 |
| P2-18 | token usage 统计链路不一致 | **是**（统计口径不一致） | **已修复**（12-22） | 12-22 完成 | 修复：统一统计出口（Agent 层与 skillrequestlog 同源），提交 90bb42ae0 |
| P3-1 | 采集路径无 operation 留痕 | **否**（设计如此，A4 结论） | 不建议改 | 列入后期 | 仅建议：文档说明采集路径不走 operation 表 |
| P3-2 | 虚拟组织 hasAuth=true 但无角色 | **是**（语义矛盾，低危） | **已修复**（12-22） | 12-22 完成 | 修复：新增 hasRole 字段区分归属与授权，提交 46e0a7d0 |

## 二、分档说明

### 第一档：本周修复（12-22～12-26，低风险快改）—— 12-21 提前完成
- **P2-11** 完成：`_safe_error` 返回类名 + 原始异常消息（敏感词脱敏、超 500 字符截断），新增 4 条回归测试；提交 `cfbc883d6`；
- **P2-17** 完成：统一密码哈希入口约定（新增 `PASSWORD-HASH-CONVENTION-20261221.md` + 3 条回归测试，含静态禁令）；实测两种哈希均可校验，差异仅在盐长度；提交 `2fbff3f51`；
- **P2-9** 完成：新增 `tools/backup_manifest.sh`，按 information_schema 实际表名生成 counts（不再硬编码 `cmdb_alert`），新增 2 条回归测试；提交 `dcf7bb5af`。

### 第二档：下周修复（12-29～01-02，中等改动）
- **P2-12** 完成：`check_required_attr` 改抛 `ValidationAppException`（400），falkordb/neo4j 两实现同步，新增 2 条回归测试；提交 `d6243da7c`；
- **P2-10** **已完成**：`tools/backup_run.sh` + `docs/fixes/BACKUP-SCHEDULE-20261222.md`；定时由部署侧 cron/systemd 承载；提交 `92e7e27bb`；
- **P3-2** 完成：保留 `hasAuth` 语义（归属），新增 `hasRole`（是否授权）；新增回归测试；提交 `46ea0a7d0`；

### 第三档：01-05～01-16（需设计/评估）
- **P2-18** 完成：新增 `summarize_usage_calls` 统一归一化字段（`token_usage.py`）；`get_chat_msg`、`_log_and_update_tokens_agui`、`_record_agent_token_usage` 的 `response_detail` 统一写入 `llm_call_count`/`missing_usage_calls`/`usage_calls`；OpenAI 流式路径（`sse_chat`）接入 `TokenUsageAccumulator` 并记录 usage；新增 6 条回归测试（`test_p2_18_token_usage_single_source.py`），提交 90bb42ae0；
- **P1-9** 完成：新增 `LargeResultPagingMiddleware`（模型请求阶段为 `/large_tool_results/` 转存结果自动附首页 1..N 行 + 下一页 offset/grep 指引，不改 state）；新增 `workspace_gc`（`opspilot-run-*` 残留目录按 TTL 默认 6h / 容量默认 512MiB 清理，跳过活动工作区，创建新工作区时节流触发）；`PythonSandbox` 接入登记/注销；新增 8 条回归测试（`test_p1_9_large_result_cleanup.py`）；提交见 TASKS.md；
- **P1-10** 完成耗时拆解：`TokenUsageAccumulator` 新增 `model_call_ms`，`TokenUsageTrackingMiddleware` 记录每次模型调用耗时；`plan_step` / `planned_summary` / `planned_run` 的 `deepagent_stage_timing` 日志补 `model_call_ms`（`duration_ms - model_call_ms` 即工具+调度耗时）；更新 `stage_timing.py` 运维检索说明；新增 2 条回归测试（`test_p1_10_stage_timing_model_ms.py`）；模型侧速度另行评估。

### 第四档：列入后期（暂不可修 / 不建议改）
- **P2-16** 双用户表格式不一致：数据模型改造，影响面大，列为后期架构项；当前先文档化现状并禁止双写。
- **P3-1** 采集路径无 operation 留痕：设计如此（A4 结论），不改代码，仅在文档说明。

## 三、对 T11 的影响

- T11 原为「C2/C3 缺陷单提交产品方并跟踪官方修复」；无产品方后，改为「团队自行修复排期」；
- 11 项中：**8 项可修**（第一/二/三档），**2 项列入后期**（P2-16、P3-1），**1 项部分可修**（P1-10）；
- 修复完成以「独立 commit + 回归测试 + 台账更新」为准，逐项回写本表与 TASKS.md。
