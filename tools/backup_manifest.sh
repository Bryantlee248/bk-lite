#!/usr/bin/env bash
# 备份清单（counts）生成脚本
#
# 用途：备份完成后，按源库「实际存在」的 public 表逐表导出精确行数，
#       生成 counts.txt 作为恢复演练的比对基准。
#
# 背景（P2-9）：原 POC 演练备份集中的 counts.txt 记录了一条 `cmdb_alert|16`，
#       但源库与恢复库均无此表，属清单生成逻辑不准确（疑似硬编码或中间态表名）。
#       本脚本以 information_schema.tables 为唯一事实来源，不硬编码任何表名。
#
# 用法：
#   DB_CONTAINER=poc-postgres DB_NAME=bklite DB_USER=postgres \
#     bash tools/backup_manifest.sh > counts.txt
#
#   或在已有 psql 连接串的环境：
#   PSQL="psql -h 127.0.0.1 -U postgres -d bklite" bash tools/backup_manifest.sh > counts.txt
#
# 输出格式（与 POC 演练一致，每行一条）：
#   <table_name>|<row_count>
#
# 退出码：0 成功；非 0 表示数据库连接或查询失败（调用方应视为备份校验失败）。
set -euo pipefail

DB_NAME="${DB_NAME:-bklite}"
DB_USER="${DB_USER:-postgres}"
DB_CONTAINER="${DB_CONTAINER:-}"

psql_exec() {
  if [[ -n "${PSQL:-}" ]]; then
    # shellcheck disable=SC2086
    $PSQL -t -A -v ON_ERROR_STOP=1 -c "$1"
  elif [[ -n "$DB_CONTAINER" ]]; then
    docker exec "$DB_CONTAINER" psql -U "$DB_USER" -d "$DB_NAME" -t -A -v ON_ERROR_STOP=1 -c "$1"
  else
    psql -U "$DB_USER" -d "$DB_NAME" -t -A -v ON_ERROR_STOP=1 -c "$1"
  fi
}

# 1. 以 information_schema 为准，列出 public schema 下的真实基表（排除视图/分区子表）
TABLES_QUERY="SELECT table_name FROM information_schema.tables \
  WHERE table_schema = 'public' AND table_type = 'BASE TABLE' \
  ORDER BY table_name;"

mapfile -t TABLES < <(psql_exec "$TABLES_QUERY" | sed '/^$/d')

if [[ ${#TABLES[@]} -eq 0 ]]; then
  echo "backup_manifest: 未发现 public 基表，请检查 DB_NAME/DB_USER/连接参数" >&2
  exit 2
fi

# 2. 逐表精确计数（COUNT(*) 走真实扫描，不用统计估算值 reltuples）
for t in "${TABLES[@]}"; do
  # 表名来自 information_schema，仍做一次标识符白名单校验，防止拼 SQL 注入
  if [[ ! "$t" =~ ^[A-Za-z_][A-Za-z0-9_]*$ ]]; then
    echo "backup_manifest: 非法表名 '$t'" >&2
    exit 3
  fi
  count=$(psql_exec "SELECT count(*) FROM public.\"$t\";")
  printf '%s|%s\n' "$t" "$count"
done
