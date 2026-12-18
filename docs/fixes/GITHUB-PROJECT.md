---
id: bklite-poc-github-project
type: 项目文档
status: 有效
as_of: 2026-12-18
updated: 2026-12-18
repo: https://github.com/Bryantlee248/bk-lite
branch: fix/poc-defects-and-bugs
base: TencentBlueKing/bk-lite@master (57a19386a)
tags: [GitHub, BK-Lite, POC, 缺陷修复]
---

# BK-Lite POC 修复项目 · GitHub 仓库文档

> 本文是 **POC 缺陷修复分支的唯一权威说明（Single Source of Truth）**：凡涉及本分支"改了什么、为什么改、怎么用、怎么验证、哪些结论不成立"，以本文及仓库 `docs/fixes/README.md` 为准；Obsidian 知识库中的验证证据、发现项只作为**证据引用层**，不重复定义本分支行为。

## 一、仓库位置与状态

| 项 | 值 |
|---|---|
| 仓库 | https://github.com/Bryantlee248/bk-lite （fork 自 `TencentBlueKing/bk-lite`） |
| 默认分支 | `master`（= 上游 `57a19386a`，未改动） |
| 工作分支 | `fix/poc-defects-and-bugs`，已推送 `myfork`（HEAD 以远端分支为准） |
| 本地克隆 | `D:/Pi/bk-lite`（`origin`=上游，`myfork`=fork） |
| 相对上游提交 | 6 项修复 + 文档/测试脚本 + 本系列文档（以 `git log origin/master..HEAD` 为准） |
| 改动文件 | 约 16 个，无数据库迁移（以 `git diff --stat origin/master..HEAD` 为准） |
| 文档落点 | `docs/fixes/README.md`（缺陷清单与判定）、`docs/fixes/DEPLOY.md`（部署运维）、本文 |

## 二、项目概述

BK-Lite 是 AI-First 的轻量运维平台（Django + Celery 后端、Next.js 控制台、Stargazer 采集器）。本 fork 在 `master` 之上**只做 POC 回归验证阶段暴露的可复现缺陷修复**，口径为「可复现 bug + 上游 bug issue」，每项修复独立提交并附回归测试，**不改变部署架构、不加迁移、不引入新依赖（仅 nats-py 升级）**。

## 三、目录结构（与本 fork 相关部分）

```
bk-lite/
├── docs/fixes/                 ← POC 专属文档
│   ├── README.md               ← 缺陷修复清单（SSoT 之一）
│   ├── DEPLOY.md               ← 部署与运维说明
│   └── GITHUB-PROJECT.md       ← 本文（项目总览与对齐基准）
├── server/                     ← Django + Celery 主服务
│   ├── apps/cmdb/utils/change_record.py         (P2-3)
│   ├── apps/system_mgmt/viewset/user_viewset.py (P1-5)
│   ├── apps/system_mgmt/nats/login.py           (P1-8)
│   ├── apps/monitor/services/alert_lifecycle_events.py (#7493)
│   ├── apps/monitor/tasks/services/policy_scan/alert_detector.py (#7493)
│   ├── config/components/celery.py              (#4201)
│   └── tests/...（3 个回归测试文件）
├── agents/stargazer/pyproject.toml              (#7428: nats-py==2.12.0)
├── tools/run_server_tests.sh                    ← 本地单测脚本
├── docs/adr/ docs/operations/ docs/design-docs/ ← 上游既有文档
└── web/ deploy/ agents/ ...                     ← 上游结构，未改
```

## 四、核心模块与本次修复

| 模块 | 修复编号 | 一句话 |
|---|---|---|
| CMDB 审计镜像 | P2-3 | `_build_mirror_payload` 补 `outcome='success'`，操作日志不再空 outcome |
| 系统管理-用户 | P1-5 | `create_user` 缺省字段兜底（`lastName`/`locale`/`timezone`），不再 KeyError 500 |
| 系统管理-登录 | P1-8 | 同名不同 domain 查不到时记 WARNING 日志；客户端提示保持通用 |
| Celery 配置 | #4201 | 默认 broker 由 `amqp://...rabbitmq.lite` 改为空串，漏配启动即失败 |
| 监控告警 | #7493 | 阈值告警恢复事件写当轮正常样本值，告警标题/最高值保留触发历史 |
| 采集器 Stargazer | #7428 | `nats-py` 2.10→2.12，修复 EOF 空读忙等导致采集接口超时/CPU 占满 |

**原判定不成立（未改代码）**：P2-13（`content_hash` 空为设计语义）、P2-15（ShowField 空不影响实例创建）、P2-14（RBAC API 存在，参数 `group_ids`+`role_id`）、P2-6（NATS 有三层上限，仅 DLQ 流已补 512MB）。

## 五、使用与配置

**部署**：`docs/fixes/DEPLOY.md` 为唯一操作口径，要点：
- 官方一键安装后需用自建镜像替换（server/web 构建命令见 DEPLOY §2）；
- 必须显式配置 `CELERY_BROKER_URL`（修复 #4201 后漏配直接启动失败）；
- 运维配置项（NATS DLQ `max_bytes=512MB`、容器 `restart: unless-stopped`）属部署栈侧，代码未改，需在自有编排补齐；
- 回滚：`git revert <commit>` 单修复回滚；`git checkout master` 整体回上游；无迁移，回滚不破坏数据。

**本地单测**（无外部依赖）：`bash tools/run_server_tests.sh <test_file>`；本次 3 个测试文件 + 相关回归 = 93 passed。

## 六、关键决策与约定

1. **修复口径**：只修"可复现 bug + 上游 issue"；需产品定义/需压测/需复测的 issue 不硬改（见 README "上游 issue 处理状态"表）。
2. **独立提交**：每项修复一个 commit + 回归测试，便于单点 revert。
3. **不暴露账号存在性**：P1-8 只加服务端日志，不改客户端通用错误消息。
4. **告警历史不变**： #7493 只改 `MonitorEvent.value`，`MonitorAlert.value/content` 保留触发历史。
5. **文档落点**：POC 专属内容只写 `docs/fixes/`，不动上游 `docs/adr` 等目录（上游已约束文档落点）。
6. **POC 运行时补丁与仓库修复分离**：POC 环境用 `sitecustomize.py` 运行时注入（P1–P8，见 `_workbuddy/30-*`），仓库分支是正式代码修复；两者编号对照：P1-5↔`394dc72d4`、P1-8↔`9a7add214`、P2-3↔`bd4e7df15`、P2-13 不成立、P2-5/P2-6 为部署侧、#4201/#7493/#7428 为仓库新增。

## 七、SSoT 范围与更新规则

**本文 + `docs/fixes/README.md` + `docs/fixes/DEPLOY.md` 共同构成 SSoT**，权威范围：
- 本分支的修复清单、根因、提交号、验证结论；
- 部署/配置/回滚步骤；
- "原判定不成立"项与上游 issue 状态。

**不属 SSoT 的内容**（仍以 Obsidian 为准）：
- POC 环境实测证据、用例矩阵（I-01~I-17）、发现项（`03_概念验证/`）；
- 采购/需求/方案评审材料（`01_原始资料`、`02_方案与评审`）；
- 服务器运维细节（`HANDOFF-*`、`SEC-AUDIT-*`）。

**更新规则**：
1. 代码修复变更 → 先改 `docs/fixes/README.md`，再改本文对照表；提交信息带缺陷编号。
2. 部署步骤变更 → 只改 `docs/fixes/DEPLOY.md`，本文只留指针。
3. Obsidian 侧只追加"验证结论引用"与链接，不复制 README 全文；发现与 README 冲突，以仓库为准并回写 README。
4. 每次同步在 Obsidian `知识库迭代队列` 记一行；仓库侧以 commit 为变更记录。

## 八、后续任务对齐要点

1. **以分支 `fix/poc-defects-and-bugs` 为执行基线**，不以 `master` 为准；
2. 新修复沿用「独立 commit + 回归测试 + README 表格登记」格式；
3. 缺陷编号沿用 P1-5 / P1-8 / P2-3 等 POC 编号，上游 issue 用 #号，二者在 README 对照；
4. 不修改上游 `docs/` 既有目录，POC 文档只落 `docs/fixes/`；
5. POC 环境运行时补丁（sitecustomize P1–P8）与仓库修复是两套机制，验证结论要注明是哪一套；
6. 涉及部署配置（NATS/restart）在 DEPLOY §6 登记，不写进代码修复表；
7. 遗留未修项（P1-9/P1-10/P1-6 等）与"需复现/需压测"issue 不擅自改，先对齐口径。
