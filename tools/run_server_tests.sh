#!/usr/bin/env bash
# 本地跑 bk-lite server 单测的最小环境（SQLite + DummyCache + 假 MinIO 凭据）
# 用法: bash /tmp/run_bktest.sh apps/monitor/tests/test_xxx.py
set -e
cd /d/Pi/bk-lite/server
export DB_ENGINE=sqlite
export DB_NAME=test.sqlite3
export ENABLE_CELERY=True
export CELERY_BROKER_URL=redis://localhost:6379/3
export CELERY_RESULT_BACKEND=redis://localhost:6379/4
export MINIO_ENDPOINT=minio:9000
export MINIO_ACCESS_KEY=testkey
export MINIO_SECRET_KEY=testsecret
export MINIO_USE_HTTPS=0
export SECRET_KEY=test
export UV_LINK_MODE=copy
export INSTALL_APPS="system_mgmt,alerts,console_mgmt,job_mgmt,log,monitor,node_mgmt,operation_analysis,cmdb,apm,workflow,module_link,base,core"
exec .venv/Scripts/python.exe -m pytest "$@" -p no:cacheprovider --no-cov -q --no-header -o addopts=""
