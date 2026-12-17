# 部署与运维说明（BK-Lite 修复版）

本仓库是 BK-Lite 的 fork，在 `master` 基础上新增了一组缺陷修复（详见 `docs/fixes/README.md`），
未改动部署架构。本文档给出本地开发与生产（docker compose）部署步骤，以及本次修复涉及的
运维配置项默认行为。

---

## 1. 目录约定

| 路径 | 说明 |
|------|------|
| `server/` | Django + Celery 主服务 |
| `web/` | Next.js 前端控制台 |
| `agents/stargazer/` | 指标采集与落库服务 |
| `deploy/` | 子系统编排（APM 数据面、RUM、Workflow、K8s Collector 等） |
| `tools/run_server_tests.sh` | 本地单测启动脚本（SQLite，无需外部依赖） |

---

## 2. 方式一：官方一键安装（推荐）

```bash
curl -sSL https://bklite.ai/install.run | bash -
```

安装脚本会生成 `docker-compose.yml` 与 `.env` 并拉起 PostgreSQL、Redis、NATS、MinIO、
VictoriaMetrics 等依赖。**要使用本 fork 的修复，需要用自己构建的镜像替代上游镜像**：

```bash
git clone https://github.com/Bryantlee248/bk-lite.git
cd bk-lite
git checkout fix/poc-defects-and-bugs

# 构建 server / web 镜像（标签与上游版本保持一致，便于替换）
docker build -f server/support-files/release/Dockerfile -t <registry>/bk-lite-server:<tag> server/
docker build -f web/Dockerfile -t <registry>/bk-lite-web:<tag> web/
```

然后在 `.env` 里把对应服务的镜像 tag 指向新构建的镜像，再 `docker compose up -d`。

### 镜像构建依赖说明

- `server` 镜像基于 `ghcr.io/tencentblueking/bk-lite/server-base:latest`，构建参数
  `NEXUS_PYTHON_REPOSITY` 可指定内网 pip 源（见 `server/support-files/release/Dockerfile`）。
- `web` 镜像支持 `NEXUS_NODEJS_REPOSITY` 指定内网 npm 源，并固定使用 `pnpm@11.20.0`。
- 本次修复全部为源码级改动，不需要调整镜像构建参数或依赖版本。

---

## 3. 方式二：本地开发运行（不用 Docker）

```bash
# 后端
cd server
uv sync --all-groups && uv sync --all-extras   # 安装依赖
make migrate                                    # 建表
make dev                                        # uvicorn :8011

# 前端
cd web
pnpm install && pnpm dev                        # Next.js :3000，API 代理到 NEXTAPI_URL
```

需要先起 PostgreSQL（或 SQLite，但 SQLite 无法从零构建全部历史迁移，见
`server/Makefile` 的 `test-db-up` 注释）、Redis、NATS、MinIO；监控/日志模块还需要
VictoriaMetrics / VictoriaLogs。

### 3.1 本地单测（无需外部依赖）

```bash
bash tools/run_server_tests.sh apps/monitor/tests/test_policy_scan_alert_detector.py
bash tools/run_server_tests.sh apps/cmdb/tests/test_change_record_mirror_service.py
bash tools/run_server_tests.sh apps/system_mgmt/tests/test_create_user_password_3466.py
```

脚本已内置：SQLite 数据库、假 MinIO 凭据、DummyCache、`INSTALL_APPS` 裁剪（排除 opspilot/mlops
以避免拉入重型可选依赖）。需要跑 DB 相关的完整用例时用 `make test-db-up && make test-db`。

---

## 4. 依赖组件

| 组件 | 必需 | 用途 | 备注 |
|------|------|------|------|
| PostgreSQL 15+ | 是 | 主库 | `DB_ENGINE=postgresql` |
| Redis | 是（启用 Celery 时） | 缓存 + Celery broker/result | `REDIS_CACHE_URL`、`CELERY_BROKER_URL`、`CELERY_RESULT_BACKEND` |
| NATS（JetStream） | 是 | 监控 RPC、告警事件 | `NATS_SERVERS`、`NATS_NAMESPACE` |
| MinIO | 是 | 对象存储（原始数据/快照/附件） | `MINIO_*`（见 `server/config/components/minio.py`） |
| VictoriaMetrics | 监控模块启用时 | 指标存储 | 由监控模块配置注入 |
| VictoriaLogs | 日志模块启用时 | 日志存储 | `VICTORIALOGS_*` |

> PostgreSQL 是唯一被测试验证过的主库；SQLite 仅用于本地单测。

---

## 5. server 服务

`server/support-files/release/Dockerfile` 构建的镜像以 `startup.sh` 为 ENTRYPOINT，启动顺序固定：

```text
migrate → createcachetable → batch_init → collectstatic → supervisord
```

supervisord 负责拉起 `app`（uvicorn :8000）、`celery` 四池、`job_celery`、`workflow_worker`、
`nats` 订阅、`snmp_trap_bridge` 等进程（见 `server/support-files/release/supervisor/*.conf`）。

### 5.1 关键环境变量（以 `server/envs/.env.example` 为基准）

```dotenv
DEBUG=False
LOG_LEVEL=INFO
SECRET_KEY=<强随机字符串，必填>

DB_ENGINE=postgresql
DB_NAME=bklite
DB_USER=bklite
DB_PASSWORD=<强密码>
DB_HOST=postgres
DB_PORT=5432

REDIS_CACHE_URL=redis://redis:6379/0
ENABLE_CELERY=True
CELERY_BROKER_URL=redis://redis:6379/3
CELERY_RESULT_BACKEND=redis://redis:6379/4

NATS_SERVERS=nats://nats:4222
NATS_NAMESPACE=bklite

MINIO_ENDPOINT=minio:9000
MINIO_ACCESS_KEY=<key>
MINIO_SECRET_KEY=<secret>

# 多副本/滚动发布时：由独立 init 容器跑迁移与初始化，应用容器只起进程
# BK_SKIP_INIT=true
```

`ENABLE_CELERY=True` 时必须显式提供 `CELERY_BROKER_URL`。本 fork 已将其默认值从
`amqp://admin:password@rabbitmq.lite/` 改为空串（修复项 #4201）：漏配时 Celery 在启动阶段
直接报错，而不是静默连接一个不存在的 RabbitMQ。

### 5.2 web 服务

```bash
cd web && pnpm install && pnpm dev      # http://localhost:3000
```

`web/.env.local` 至少需要：

```dotenv
NEXTAPI_URL=http://bklite-server:8000   # 前端 SSR 访问后端；web/Dockerfile 里已通过 NEXTAPI_URL 写入 .env.local
```

> 生产构建：`docker build -f web/Dockerfile -t <tag> web/`，镜像内 `NEXTAPI_URL` 默认为
> `http://bklite-server:8000`，与 compose 服务名 `bklite-server` 对应。

---

## 6. 本次修复的运维配置项

| 编号 | 配置 / 开关 | 默认行为 | 修改方式 |
|------|------------|---------|---------|
| P2-3 | CMDB 审计 outcome | 镜像写入操作日志时 `outcome="success"` | 无需配置 |
| P1-5 | 创建用户缺省字段 | `lastName` 回落 `username`；`locale=zh-Hans`；`timezone=Asia/Shanghai` | 无需配置 |
| P1-8 | 登录 domain 校验 | 仅接受 `domain='domain.com'`；不匹配时记 WARNING 日志 | 日志级别 `LOG_LEVEL` |
| #4201 | `CELERY_BROKER_URL` | 默认空串（漏配启动即失败） | `.env` 注入 Redis 地址 |
| #7493 | 阈值告警自动恢复事件值 | 写入当轮正常样本值；无样本时回退告警原值 | 无需配置 |

以下两项属于**部署栈侧配置**，不是代码缺陷，本 fork 未修改（上游 compose 分发物不在仓库内），
需在自有编排文件中自行补齐：

| 编号 | 配置 | 建议值 | 修改方式 |
|------|------|-------|---------|
| P2-6 | NATS JetStream 容量 | DLQ 流 `max_bytes=512MB`（其他流既有 `max_bytes=512MB`、`max_age=24h`） | `nats.conf` 的 `jetstream` 段，或 `nats stream edit <name> --max-bytes 512MB` |
| P2-5 | 容器重启策略 | `restart: unless-stopped` | compose 服务定义 / `docker-compose.override.yaml` |

---

## 7. 升级与回滚

```bash
git fetch origin
git checkout fix/poc-defects-and-bugs
git pull
# 重新构建镜像 → 替换 tag → docker compose up -d --force-recreate
```

回滚：

```bash
git revert <commit>     # 单修复回滚（推荐，每修复一个独立 commit）
git checkout master     # 整体回到上游基线
```

本分支**不含数据库迁移**（未新增 `migrations/` 文件），回滚代码不会破坏数据结构。
