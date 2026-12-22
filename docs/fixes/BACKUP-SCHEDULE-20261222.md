# 备份定时化与异地副本配置（P2-10）

> 记录日期：2026-12-22 ｜ 对应缺陷：P2-10（备份为手工触发，无自动调度，RPO 不可控；无异地副本）
> 关联脚本：`tools/backup_run.sh`（执行）、`tools/backup_manifest.sh`（清单，P2-9）

## 一、结论

- 备份执行已脚本化：一次运行完成 **导出 → 可恢复性校验 → counts 清单 → sha256 元数据 → 异地副本 → 保留清理**；
- 定时调度由部署侧（cron / systemd timer）驱动，本仓库不修改服务器 crontab；
- 未配置 `OFFSITE_DIR` 时脚本会在输出中明确告警「本次未做异地副本」，不静默跳过。

## 二、脚本职责

| 步骤 | 内容 | 失败即中止 |
|---|---|---|
| 1 导出 | `pg_dump -Fc`（容器内导出后 `docker cp` 拷出） | 是 |
| 2 校验 | `pg_restore --list` 确认归档可读 | 是 |
| 3 清单 | 调 `backup_manifest.sh` 按实际表名生成 `counts.txt`（P2-9） | 是 |
| 4 元数据 | `sha256.txt` + `meta.txt`（stamp/db/size/host/offsite） | 是 |
| 5 异地 | `cp -a` 到 `OFFSITE_DIR/<stamp>/` | 是（配置了才执行） |
| 6 保留 | 删除超过 `KEEP_DAYS` 的目录，至少保留 `KEEP_MIN` 份 | 否 |

## 三、部署配置

### 3.1 一次性验证

```bash
DB_CONTAINER=poc-postgres DB_NAME=bklite DB_USER=postgres \
BACKUP_ROOT=/opt/poc-2026-12/backups \
OFFSITE_DIR=/mnt/backup-offsite \
  bash tools/backup_run.sh
```

预期输出包含 `BACKUP_DIR=...` 与 `备份完成`。

### 3.2 定时任务（部署侧）

```cron
# 每 6 小时全量备份，保留 7 天，至少保留 2 份
0 */6 * * * cd /opt/poc-2026-12/stack && DB_CONTAINER=poc-postgres DB_NAME=bklite DB_USER=postgres BACKUP_ROOT=/opt/poc-2026-12/backups OFFSITE_DIR=/mnt/backup-offsite bash tools/backup_run.sh >> /var/log/bk-backup.log 2>&1
```

systemd timer 等价写法：

```ini
# /etc/systemd/system/bk-backup.service
[Service]
Type=oneshot
Environment=DB_CONTAINER=poc-postgres DB_NAME=bklite DB_USER=postgres BACKUP_ROOT=/opt/poc-2026-12/backups OFFSITE_DIR=/mnt/backup-offsite
ExecStart=/bin/bash /opt/poc-2026-12/stack/tools/backup_run.sh

# /etc/systemd/system/bk-backup.timer
[Timer]
OnCalendar=*-*-* 00,06,12,18:00:00
Persistent=true

[Install]
WantedBy=timers.target
```

### 3.3 异地副本

- `OFFSITE_DIR` 指向异机挂载（NFS/SMB/对象存储同步目录均可）；
- 若暂无异机条件，**必须**在验收记录中保留「无异地副本」为未闭环风险（与 P2-10 原判定一致），不得写成已解决。

## 四、RPO 口径

- 未配置定时前：RPO = 距上次手工备份的时间间隔，**不可控**；
- 配置每 6 小时定时后：RPO ≤ 6 小时（按最近一次成功备份计）；
- RPO/RTO 目标值仍由采购人确认（方案稿 4.2 口径），本配置只提供技术能力，不替代目标值。

## 五、验证方式

1. `bash -n tools/backup_run.sh` 语法通过；
2. 无数据库环境下的桩测试：`server/apps/core/tests/test_backup_run_script.py`（假 pg_dump/pg_restore/psql）；
3. 服务器实测：执行 3.1 后检查 `BACKUP_DIR` 下四件套齐全，`sha256sum -c sha256.txt` 通过。
