"""
P2-9 回归：备份清单脚本按源库实际表名生成 counts，不再出现不存在的 cmdb_alert 记录。

用假 psql 桩模拟源库（含 3 张表），断言脚本输出的清单与源库表集合完全一致。
"""
import os
import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[4]
SCRIPT = REPO_ROOT / "tools" / "backup_manifest.sh"

FAKE_PSQL = r"""#!/usr/bin/env bash
# 假 psql：解析 -c 后的 SQL，按表返回固定计数
sql=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    -c) sql="$2"; shift 2 ;;
    *) shift ;;
  esac
done
case "$sql" in
  *information_schema.tables*)
    printf 'alerts_alert\ncmdb_operation\nsystem_mgmt_group\n'
    ;;
  *'FROM public."alerts_alert"'*)
    printf '494\n'
    ;;
  *'FROM public."cmdb_operation"'*)
    printf '12\n'
    ;;
  *'FROM public."system_mgmt_group"'*)
    printf '3\n'
    ;;
  *)
    echo "unexpected query: $sql" >&2
    exit 1
    ;;
esac
"""


@pytest.mark.skipif(shutil.which("bash") is None, reason="需要 bash 运行脚本")
def test_backup_manifest_lists_actual_tables_only(tmp_path):
    fake = tmp_path / "psql"
    fake.write_text(FAKE_PSQL, encoding="utf-8")
    fake.chmod(0o755)

    env = dict(os.environ)
    env["PSQL"] = str(fake)

    result = subprocess.run(
        ["bash", str(SCRIPT)],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    lines = [line for line in result.stdout.splitlines() if line.strip()]
    assert lines == [
        "alerts_alert|494",
        "cmdb_operation|12",
        "system_mgmt_group|3",
    ]
    # P2-9 核心断言：清单不包含源库不存在的表
    assert "cmdb_alert" not in result.stdout


@pytest.mark.skipif(shutil.which("bash") is None, reason="需要 bash 运行脚本")
def test_backup_manifest_fails_when_no_tables(tmp_path):
    """源库无表或连接异常时，脚本必须非 0 退出，不能产出空清单蒙混过关。"""
    fake = tmp_path / "psql"
    fake.write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")
    fake.chmod(0o755)

    env = dict(os.environ)
    env["PSQL"] = str(fake)

    result = subprocess.run(
        ["bash", str(SCRIPT)],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 2
    assert result.stdout.strip() == ""
