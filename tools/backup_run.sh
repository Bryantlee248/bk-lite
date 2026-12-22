#!/usr/bin/env bash
# 数据库备份执行脚本（P2-10）
#
# 职责：一次完整备份 = 导出 -> 校验（可恢复性 + 清单）-> 保留策略清理 -> 异地副本
#
# 用法（在部署机/服务器上执行）：
#   DB_CONTAINER=poc-postgres DB_NAME=bklite DB_USER=postgres \
#   BACKUP_ROOT=/opt/poc-2026-12/backups \
#   OFFSITE_DIR=/mnt/backup-offsite \
#     bash tools/backup_run.sh
#
# 环境变量：
#   DB_CONTAINER   容器名（docker exec 路径；与 PSQL 二选一）
#   PSQL           psql 连接命令（无容器直连时使用）
#   DB_NAME        库名，默认 bklite
#   DB_USER        用户，默认 postgres
#   BACKUP_ROOT    备份根目录，默认 /opt/poc-2026-12/backups
#   OFFSITE_DIR    异地副本目录（可选；为空则跳过异地同步并在输出中标注）
#   KEEP_DAYS      保留天数，默认 7
#   KEEP_MIN       最少保留份数，默认 2（防止清理把最新备份删光）
#   SCRIPT_DIR     默认脚本所在目录（用于调用 backup_manifest.sh）
#
# 产出（每次一个时间戳目录）：
#   <BACKUP_ROOT>/<stamp>/{postgres.dump,counts.txt,sha256.txt,meta.txt}
#
# 退出码：0 成功；非 0 表示备份/校验失败（调用方应告警）。
set -uo pipefail

SCRIPT_DIR="${SCRIPT_DIR:-$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)}"
DB_NAME="${DB_NAME:-bklite}"
DB_USER="${DB_USER:-postgres}"
DB_CONTAINER="${DB_CONTAINER:-}"
BACKUP_ROOT="${BACKUP_ROOT:-/opt/poc-2026-12/backups}"
OFFSITE_DIR="${OFFSITE_DIR:-}"
KEEP_DAYS="${KEEP_DAYS:-7}"
KEEP_MIN="${KEEP_MIN:-2}"

log() { printf '[%s] %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$*"; }
die() { log "ERROR: $*" >&2; exit 1; }

stamp=$(date -u +%Y%m%dT%H%M%SZ)
dest="$BACKUP_ROOT/$stamp"
mkdir -p "$dest" || die "无法创建备份目录 $dest"
chmod 700 "$dest" 2>/dev/null || true

psql_exec() {
  if [[ -n "${PSQL:-}" ]]; then
    # shellcheck disable=SC2086
    $PSQL -t -A -v ON_ERROR_STOP=1 -c "$1"
  elif [[ -n "$DB_CONTAINER" ]]; then
    docker exec "$DB_CONTAINER" psql -U "$DB_USER" -d "$DB_NAME" -t -A -v ON_ERROR_STOP=1 -c "$1"
  else
    psql -U "$DB_USER" -d "$DB_NAME"    -v ON_ERROR_STOP=1 -c "$1"
  fi
}

# 1. 导出（pg_dump -Fc；容器内导出后拷出）
log "开始备份 $DB_NAME -> $dest"
if [[ -n "$DB_CONTAINER" ]]; then
  tmp="/tmp/backup-$stamp.dump"
  docker exec "$DB_CONTAINER" sh -lc "pg_dump -U '$DB_USER' -d '$DB_NAME' -Fc > '$tmp'" \
    || die "pg_dump 失败"
  docker cp "$DB_CONTAINER:$tmp" "$dest/postgres.dump" || die "docker cp 失败"
  docker exec "$DB_CONTAINER" rm -f "$tmp" || true
else
  pg_dump -U "$DB_USER" -d "$DB_NAME" -Fc -f "$dest/postgres.dump" || die "pg_dump 失败"
fi
chmod 600 "$dest/postgres.dump"

# 2. 校验一：归档可读（pg_restore --list 退出码 0）
if [[ -n "$DB_CONTAINER" ]]; then
  docker exec -i "$DB_CONTAINER" pg_restore --list < "$dest/postgres.dump" > /dev/null \
    || die "备份文件校验失败（pg_restore --list）"
else
  pg_restore --list "$dest/postgres.dump" > /dev/null \
    || die "备份文件校验失败（pg_restore --list）"
fi
log "校验通过：归档可读"

# 3. 校验二：生成 counts 清单（P2-9 脚本，按实际表）
if [[ -x "$SCRIPT_DIR/backup_manifest.sh" ]]; then
  bash "$SCRIPT_DIR/backup_manifest.sh" > "$dest/counts.txt" \
    || die "counts 清单生成失败"
  log "counts 清单已生成：$(wc -l < "$dest/counts.txt") 张表"
else
  log "WARN: 未找到 backup_manifest.sh，跳过 counts 清单"
fi

# 4. 校验三：sha256 与元数据
( cd "$dest" && sha256sum postgres.dump > sha256.txt ) || die "sha256 生成失败"
{
  printf 'stamp=%s\n' "$stamp"
  printf 'db_name=%s\n' "$DB_NAME"
  printf 'db_user=%s\n' "$DB_USER"
  printf 'size_bytes=%s\n' "$(stat -c %s "$dest/postgres.dump")"
  printf 'host=%s\n' "$(hostname)"
  printf 'offsite_dir=%s\n' "${OFFSITE_DIR:-<disabled>}"
} > "$dest/meta.txt"
log "sha256 与元数据已写入"

# 5. 异地副本（可选）
if [[ -n "$OFFSITE_DIR" ]]; then
  mkdir -p "$OFFSITE_DIR/$stamp" || die "无法创建异地目录 $OFFSITE_DIR/$stamp"
  chmod 700 "$OFFSITE_DIR/$stamp" 2>/dev/null || true
  cp -a "$dest/." "$OFFSITE_DIR/$stamp/" || die "异地拷贝失败"
  log "异地副本已写入 $OFFSITE_DIR/$stamp"
else
  log "WARN: 未配置 OFFSITE_DIR，本次未做异地副本（备份与数据库同机，单点风险仍在）"
fi

# 6. 保留策略：删除超过 KEEP_DAYS 的目录，但至少保留 KEEP_MIN 份最新
deleted=0
while IFS= read -r old; do
  [[ -z "$old" ]] && continue
  rm -rf -- "$old"
  deleted=$((deleted + 1))
done < <(find "$BACKUP_ROOT" -mindepth 1 -maxdepth 1 -type d -mtime +"$KEEP_DAYS" | sort | head -n -"$KEEP_MIN")
log "保留策略：删除 $deleted 个超过 ${KEEP_DAYS} 天的旧备份"

printf 'BACKUP_DIR=%s\n' "$dest"
log "备份完成"
